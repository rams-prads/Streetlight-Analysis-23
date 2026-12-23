"""
Booking parks, grounds and halls (SRS UCH-FR-017): the calendar, the price, the decision within the days the city allows, payment, the check
afterwards with photos, and the deposit given back or used for damage. A regular group holds the same hours for a month with one pass.
"""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today, utcnow
from app.core.uch_calc import ZERO, money, month_end, space_charge, inr
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchLedger
from app.db.uch_place_models import UchBooking, UchSpace, UchSpaceClosed
from app.schemas.uch import BookingAsk, BookingIn, DecideIn, InspectIn, PoliceIn, ReasonIn, SpaceClosedIn, SpaceIn
from .common import (
    Ref, UchContext, audit, balances, charge_once, day_text, get_setting, history, local_now, named, new_doc_no, note, owed, owed_by, post, tax_for, tell, uch_context, ward_number, ward_or_refuse, wards_of, span_text, when_text,
)
from .money import give_back, hold_deposit, load
from .uploads import keep_papers, papers_of

router = APIRouter()
HOLDS = ("ASKED", "CONFIRMED", "BOOKED", "CLOSED")  # what takes room in the calendar
BOOKING_TEXT = {"ASKED": "Waiting for a decision", "CONFIRMED": "To be paid", "BOOKED": "Booked", "REFUSED": "Refused", "CANCELLED": "Cancelled", "CLOSED": "Finished"}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


# ------------------------------------------------------------------------------------------------
# Money shared by bookings, permits and pickups
# ------------------------------------------------------------------------------------------------

async def call_off(db: AsyncSession, ctx: UchContext, ref: Ref, percent: Any, text: str) -> Decimal:
    """
    Takes back what was charged. Nothing paid yet: all of it goes. Paid: `percent` of the charge and all of the deposit are paid back.
    Returns what will be paid back.
    """
    bal = await balances(db, ctx.tenant_id, ref.type, ref.no)
    held, unpaid = -bal.get("DEPOSIT", ZERO), max(bal.get("FEE", ZERO), ZERO)
    paid = await db.scalar(select(func.sum(UchLedger.amount)).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == ref.type, UchLedger.ref_no == ref.no, UchLedger.txn_type == "PAYMENT")) or 0
    share = Decimal("100") if unpaid or not paid else Decimal(str(percent))
    charged = (await db.execute(select(UchLedger.component, func.sum(UchLedger.amount)).where(
        UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == ref.type, UchLedger.ref_no == ref.no, UchLedger.bucket == "FEE", UchLedger.txn_type.in_(["FEE", "DEMAND_REVISION"])).group_by(UchLedger.component))).all()
    for component, amount in charged:
        if component == "DEPOSIT" and not unpaid:
            continue  # the deposit is given back from what is held
        await post(db, ctx, ref, "DEMAND_REVISION", component, "FEE", -money(money(amount) * share / 100), narration=text)
    back = ZERO
    over = -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get("FEE", ZERO)
    if over > 0:
        back += await give_back(db, ctx, ref, "FEE", over, text)
    if held > 0:
        back += await give_back(db, ctx, ref, "DEPOSIT", held, f"{text}: deposit")
    return back


async def settle_deposit(db: AsyncSession, ctx: UchContext, ref: Ref, damage: Any, what: str) -> Tuple[Decimal, Decimal, Optional[str]]:
    """After the check: damage comes out of the deposit, the rest goes back, and more damage than that becomes a case. (back, still owed, case)"""
    from .recovery import open_case
    damage, held = money(damage), -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get("DEPOSIT", ZERO)
    case, back, left = None, ZERO, ZERO
    if damage > 0:
        await post(db, ctx, ref, "FEE", "DAMAGE", "FEE", damage, narration=f"Damage found: {what}")
        used = min(damage, held)
        await post(db, ctx, ref, "TRANSFER", "DEPOSIT", "DEPOSIT", used, narration="Deposit used for damage")
        await post(db, ctx, ref, "TRANSFER", "DAMAGE", "FEE", -used, narration="Paid from the deposit")
        held, left = held - used, damage - used
        if left > 0:
            case = (await open_case(db, ctx, ref, "DAMAGE", left, f"Damage beyond the deposit: {what}")).case_no
    if held > 0:
        back = await give_back(db, ctx, ref, "DEPOSIT", held, "Deposit given back after the check")
    return back, left, case


async def _owed(db: AsyncSession, ctx: UchContext, ref: Ref) -> Decimal:
    return max(owed(await balances(db, ctx.tenant_id, ref.type, ref.no)), ZERO)


def refund_percent(steps: List[Dict], starts_at: datetime.datetime) -> int:
    days = (starts_at.date() - local_now().date()).days
    return next((int(s["refundPercent"]) for s in sorted(steps, key=lambda s: -int(s["daysBefore"])) if days >= int(s["daysBefore"])), 0)


# ------------------------------------------------------------------------------------------------
# The places
# ------------------------------------------------------------------------------------------------

def space_dict(s: UchSpace, kinds: List[Dict], purposes: List[Dict], wards: Dict) -> Dict:
    k = named(kinds, s.kind)
    can = [{**p, "hour": money(s.rates[p["code"]].get("hour") or 0), "day": money(s.rates[p["code"]].get("day") or 0)} for p in purposes if p["code"] in s.rates]
    return {"code": s.code, "name": s.name, "kind": s.kind, "kindText": k["name"] if k else s.kind, "kindTextTe": k.get("nameTe") if k else None, "wardId": s.ward_id, "wardNumber": ward_number(wards, s.ward_id), "address": s.address, "latitude": s.latitude, "longitude": s.longitude,
            "areaSqm": s.area_sqm, "capacity": s.capacity, "opens": s.opens, "closes": s.closes, "purposes": can, "rates": s.rates, "deposit": s.deposit, "cleaning": s.cleaning, "groupMonth": s.group_month, "conditions": s.conditions,
            "isActive": s.is_active}


async def _space(db: AsyncSession, tenant_id: str, code: str) -> UchSpace:
    s = await db.scalar(select(UchSpace).where(UchSpace.tenant_id == tenant_id, UchSpace.code == (code or "").upper()))
    if s is None:
        raise not_found("This place was not found.")
    return s


@router.get("/spaces")
async def list_spaces(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), ward: Optional[str] = Query(None), purpose: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("spaces.view", "portal.use")
    stmt = select(UchSpace).where(UchSpace.tenant_id == ctx.tenant_id)
    if ctx.is_citizen:
        stmt = stmt.where(UchSpace.is_active.is_(True))
    if kind:
        stmt = stmt.where(UchSpace.kind == kind.upper())
    if ward:
        stmt = stmt.where(UchSpace.ward_id == ward)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(*[c.ilike(like) for c in (UchSpace.code, UchSpace.name, UchSpace.address)]))
    rules, wards = await get_setting(db, ctx.tenant_id, "spaces"), await wards_of(db, ctx.tenant_id)
    if purpose:  # rates are kept as a document, so the few places a city has are read and sorted here
        every = [s for s in (await db.execute(stmt.order_by(UchSpace.name))).scalars().all() if purpose.upper() in s.rates]
        return page([space_dict(s, rules["kinds"], rules["purposes"], wards) for s in every[skip:skip + limit]], len(every), skip, limit)
    rows, total = await paginate(db, stmt.order_by(UchSpace.name), skip, limit)
    return page([space_dict(s, rules["kinds"], rules["purposes"], wards) for s, in rows], total, skip, limit)


@router.put("/spaces/{code}")
async def save_space(code: str, p: SpaceIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("spaces.manage")
    rules = await get_setting(db, ctx.tenant_id, "spaces")
    if named(rules["kinds"], p.kind) is None:
        raise bad_request("Choose the kind of place from the list.")
    if not p.rates or any(named(rules["purposes"], c) is None for c in p.rates):
        raise bad_request("Give a price for at least one purpose from the list.")
    await ward_or_refuse(db, ctx, p.ward_id)
    s = await db.scalar(select(UchSpace).where(UchSpace.tenant_id == ctx.tenant_id, UchSpace.code == code.upper()).with_for_update())
    new = s is None
    if new:
        s = UchSpace(tenant_id=ctx.tenant_id, code=p.code)
        db.add(s)
    elif p.code != s.code:
        raise bad_request("The code of a place stays the same.")
    old = None if new else {"rates": s.rates, "deposit": s.deposit, "isActive": s.is_active}
    for key, value in p.model_dump(exclude={"code", "rates"}).items():
        setattr(s, key, value)
    s.rates = {c: {"hour": str(r.hour), "day": str(r.day)} for c, r in p.rates.items()}
    s.updated_by = ctx.username
    audit(db, ctx, "SPACE_ADDED" if new else "SPACE_CHANGED", "space", s.code, old, p.model_dump())
    await db.commit()
    return {"code": s.code, "message": f"{s.name} {'added' if new else 'saved'}."}


@router.post("/spaces/{code}/closed", status_code=201)
async def close_days(code: str, p: SpaceClosedIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("spaces.manage")
    s = await _space(db, ctx.tenant_id, code)
    begin, end = datetime.datetime.combine(p.from_date, datetime.time()), datetime.datetime.combine(p.to_date + datetime.timedelta(days=1), datetime.time())
    taken = [b for b, a, z in await _taken(db, s, begin, end) if b.state in ("CONFIRMED", "BOOKED")]
    if taken:
        raise conflict(f"{taken[0].booking_no} ({taken[0].title}) is booked on these days. Cancel it first.")
    db.add(UchSpaceClosed(tenant_id=ctx.tenant_id, space_id=s.id, from_date=p.from_date, to_date=p.to_date, reason=p.reason, created_by=ctx.username))
    audit(db, ctx, "SPACE_CLOSED", "space", s.code, None, p.model_dump())
    await db.commit()
    return {"message": f"{s.name} cannot be booked from {day_text(p.from_date)} to {day_text(p.to_date)}."}


# ------------------------------------------------------------------------------------------------
# The calendar
# ------------------------------------------------------------------------------------------------

def _at(day: datetime.date, clock: str) -> datetime.datetime:
    return datetime.datetime.combine(day, datetime.time.fromisoformat(clock))


def spans(starts_at: datetime.datetime, ends_at: datetime.datetime, weekdays: Optional[str], pass_month: Optional[str]) -> List[Tuple[datetime.datetime, datetime.datetime]]:
    """The hours a booking holds: one stretch, or the same hours on some days of a month."""
    if not pass_month:
        return [(starts_at, ends_at)]
    days, day, out = {int(d) for d in (weekdays or "").split(",") if d}, starts_at.date(), []
    while day <= ends_at.date():
        if day.isoweekday() in days:
            out.append((datetime.datetime.combine(day, starts_at.time()), datetime.datetime.combine(day, ends_at.time())))
        day += datetime.timedelta(days=1)
    return out


async def _taken(db: AsyncSession, s: UchSpace, begin: datetime.datetime, end: datetime.datetime, but: Optional[str] = None) -> List[Tuple[UchBooking, datetime.datetime, datetime.datetime]]:
    rows = (await db.execute(select(UchBooking).where(UchBooking.space_id == s.id, UchBooking.state.in_(HOLDS), UchBooking.starts_at < end, UchBooking.ends_at > begin).order_by(UchBooking.starts_at))).scalars().all()
    return [(b, a, z) for b in rows if b.id != but for a, z in spans(b.starts_at, b.ends_at, b.weekdays, b.pass_month) if a < end and z > begin]


async def _why_not(db: AsyncSession, s: UchSpace, wanted: List[Tuple[datetime.datetime, datetime.datetime]], share: int, but: Optional[str] = None) -> Optional[str]:
    """What stands in the way of these hours, or None."""
    begin, end = wanted[0][0], wanted[-1][1]
    for c in (await db.execute(select(UchSpaceClosed).where(UchSpaceClosed.space_id == s.id, UchSpaceClosed.from_date <= end.date(), UchSpaceClosed.to_date >= begin.date()))).scalars().all():
        if any(a.date() <= c.to_date and z.date() >= c.from_date for a, z in wanted):
            return f"It is closed from {day_text(c.from_date)} to {day_text(c.to_date)}: {c.reason}."
    taken = await _taken(db, s, begin, end, but)
    for a, z in wanted:
        inside = [(max(x, a), min(y, z), b.share_percent) for b, x, y in taken if x < z and y > a]
        for moment in {x for x, _, _ in inside}:  # the fullest moment is one where some booking begins
            if share + sum(p for x, y, p in inside if x <= moment < y) > 100:
                return f"It is already taken on {when_text(moment)}." + (" Ask for a smaller part of it, or another time." if share > 25 else " Choose another time.")
    return None


@router.get("/spaces/{code}")
async def one_space(code: str, month: Optional[datetime.date] = Query(None), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """A place with its calendar for a month. A citizen sees what is taken, not by whom."""
    ctx.require("spaces.view", "portal.use")
    s, rules = await _space(db, ctx.tenant_id, code), await get_setting(db, ctx.tenant_id, "spaces")
    first = (month or local_now().date()).replace(day=1)
    begin, end = datetime.datetime.combine(first, datetime.time()), datetime.datetime.combine(month_end(first) + datetime.timedelta(days=1), datetime.time())
    public = not ctx.can("spaces.view")
    held = [{"startsAt": a, "endsAt": z, "sharePercent": b.share_percent, "state": b.state, **({} if public else {"bookingNo": b.booking_no, "title": b.title})} for b, a, z in await _taken(db, s, begin, end)]
    closed = (await db.execute(select(UchSpaceClosed).where(UchSpaceClosed.space_id == s.id, UchSpaceClosed.from_date < end.date(), UchSpaceClosed.to_date >= first).order_by(UchSpaceClosed.from_date))).scalars().all()
    return {**space_dict(s, rules["kinds"], rules["purposes"], await wards_of(db, ctx.tenant_id)), "month": first, "taken": sorted(held, key=lambda x: x["startsAt"]),
            "closed": [{"fromDate": c.from_date, "toDate": c.to_date, "reason": c.reason} for c in closed],
            "aheadDays": rules["aheadDays"], "leadDays": rules["leadDays"], "policeOver": rules["policeOver"], "decideDays": rules["decideDays"], "payHours": rules["payHours"], "cancel": rules["cancel"]}


# ------------------------------------------------------------------------------------------------
# Asking for a booking
# ------------------------------------------------------------------------------------------------

async def _on_the_road(db: AsyncSession, tenant_id: str, s: UchSpace, times: List[Tuple[datetime.datetime, datetime.datetime]], public: bool) -> List[Dict]:
    """Road events and dug-up roads near the place at these times: something to know, not a reason to refuse."""
    from .roads import clashes_at_place  # roads.py reads the bookings from this file
    return await clashes_at_place(db, tenant_id, (s.latitude, s.longitude), times, public) if s.latitude is not None and times else []


async def _price(db: AsyncSession, ctx: UchContext, s: UchSpace, p: BookingAsk) -> Dict[str, Any]:
    rate = s.rates.get(p.purpose)
    if rate is None:
        raise bad_request("This place is not let for that purpose.")
    if p.pass_month:
        if not s.group_month:
            raise bad_request("This place has no monthly pass for groups.")
        net, words, cleaning, deposit = money(s.group_month), f"One month's pass, {inr(s.group_month)}", ZERO, ZERO
    else:
        net, words = space_charge(rate, Decimal(str((p.ends_at - p.starts_at).total_seconds())) / 3600, p.share_percent)
        cleaning, deposit = money(s.cleaning), money(s.deposit)
    net, gst = await tax_for(db, ctx, "SPACE", net + cleaning)
    return {"charge": net - cleaning, "cleaning": cleaning, "gst": gst, "deposit": deposit, "total": net + gst + deposit, "working": words}


async def _when(db: AsyncSession, s: UchSpace, p: BookingAsk, rules: Dict) -> Tuple[datetime.datetime, datetime.datetime, Optional[str]]:
    """The first and last moment asked for, checked against the place's hours and how far ahead the city books."""
    now, weekdays = local_now(), None
    if p.pass_month:
        first = datetime.date.fromisoformat(f"{p.pass_month}-01")
        starts, ends, weekdays = _at(max(first, now.date() + datetime.timedelta(days=1)), p.from_time), _at(month_end(first), p.to_time), ",".join(str(d) for d in p.weekdays)
        if ends <= now or not spans(starts, ends, weekdays, p.pass_month):
            raise bad_request("None of these days is left in the month. Choose a later month.")
    else:
        starts, ends = p.starts_at, p.ends_at
    if starts.date() < now.date() + datetime.timedelta(days=int(rules["leadDays"])):
        raise bad_request(f"Book at least {rules['leadDays']} {'day' if int(rules['leadDays']) == 1 else 'days'} ahead.")
    if starts.date() > now.date() + datetime.timedelta(days=int(rules["aheadDays"])):
        raise bad_request(f"Bookings open {rules['aheadDays']} days ahead.")
    if (ends - starts).days > 31:
        raise bad_request("A booking is for a month at most.")
    if f"{starts:%H:%M}" < s.opens or f"{ends:%H:%M}" > s.closes or f"{starts:%H:%M}" >= s.closes or f"{ends:%H:%M}" <= s.opens:
        raise bad_request(f"It is open from {s.opens} to {s.closes}.")
    return starts, ends, weekdays


@router.post("/bookings/price")
async def ask(p: BookingAsk, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Is it free, and what does it cost."""
    ctx.require("spaces.view", "portal.use")
    s, rules = await _space(db, ctx.tenant_id, p.space_code), await get_setting(db, ctx.tenant_id, "spaces")
    price = await _price(db, ctx, s, p)
    starts, ends, weekdays = await _when(db, s, p, rules)
    times = spans(starts, ends, weekdays, p.pass_month)
    problem = await _why_not(db, s, times, p.share_percent)
    return {**price, "free": problem is None, "problem": problem, "warnings": [x["text"] for x in await _on_the_road(db, ctx.tenant_id, s, times, not ctx.can("spaces.view"))], "days": len(times) if p.pass_month else None, "conditions": s.conditions, "policeOver": rules["policeOver"]}


@router.post("/bookings", status_code=201)
async def book(p: BookingIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("spaces.manage", "portal.use")
    if not p.agrees:
        raise bad_request("Read the conditions and agree to them first.")
    s, rules = await _space(db, ctx.tenant_id, p.space_code), await get_setting(db, ctx.tenant_id, "spaces")
    if not s.is_active:
        raise bad_request("This place cannot be booked now.")
    await db.execute(select(UchSpace.id).where(UchSpace.id == s.id).with_for_update())  # two people asking at once are taken one after the other
    room = s.capacity * p.share_percent // 100
    if p.guests > room:
        raise bad_request(f"It holds {room} people{'' if p.share_percent == 100 else ' in the part you chose'}.")
    price = await _price(db, ctx, s, p)
    starts, ends, weekdays = await _when(db, s, p, rules)
    problem = await _why_not(db, s, spans(starts, ends, weekdays, p.pass_month), p.share_percent)
    if problem:
        raise conflict(problem)
    b = UchBooking(tenant_id=ctx.tenant_id, booking_no=await new_doc_no(db, ctx.tenant_id, "UBK", "booking"), space_id=s.id, ward_id=s.ward_id, purpose=p.purpose, title=p.title, organiser=p.organiser, mobile=p.mobile,
                   username=ctx.username if ctx.is_citizen else None, guests=p.guests, share_percent=p.share_percent, starts_at=starts, ends_at=ends, weekdays=weekdays, pass_month=p.pass_month, charge=price["charge"],
                   cleaning=price["cleaning"], gst=price["gst"], deposit=price["deposit"], police_no=p.police_no, needs_police=p.guests > int(rules["policeOver"]), conditions=s.conditions,
                   decide_by=today() + datetime.timedelta(days=int(rules["decideDays"])), created_by=ctx.username)
    db.add(b)
    keep_papers(db, ctx, "BOOKING", b.booking_no, p.files, "PAPER", "Paper sent with the request")
    note(db, ctx, "BOOKING", b.booking_no, f"Asked for {s.name}, {_when_words(b)}")
    await tell(db, ctx.tenant_id, b.mobile, "BOOKING_ASKED", f"Booking {b.booking_no} for {s.name}, {_when_words(b)}, is received. You will hear by {day_text(b.decide_by)}.",
               f"{s.name} బుకింగ్ {b.booking_no} అందింది. {day_text(b.decide_by)} లోగా తెలియజేస్తాము.", ref=("BOOKING", b.booking_no), once=f"booking:{b.booking_no}")
    audit(db, ctx, "BOOKING_ASKED", "booking", b.booking_no, None, p.model_dump())
    await db.commit()
    return {"bookingNo": b.booking_no, "message": f"Request {b.booking_no} sent. You will hear by {day_text(b.decide_by)}." + (" Add the police permission number before then." if b.needs_police and not b.police_no else "")}


def _when_words(b: UchBooking) -> str:
    if b.pass_month:
        days = ", ".join(DAY_NAMES[int(d) - 1] for d in b.weekdays.split(","))
        return f"{b.starts_at:%B %Y}, {days}, {b.starts_at:%H:%M} to {b.ends_at:%H:%M}"
    return span_text(b.starts_at, b.ends_at)


def booking_dict(b: UchBooking, s: UchSpace, purposes: List[Dict], wards: Dict, due: Any = None) -> Dict:
    k, waiting = named(purposes, b.purpose), b.state == "ASKED"
    return {"bookingNo": b.booking_no, "spaceCode": s.code, "spaceName": s.name, "address": s.address, "latitude": s.latitude, "longitude": s.longitude, "wardNumber": ward_number(wards, b.ward_id), "purpose": b.purpose,
            "purposeText": k["name"] if k else b.purpose, "purposeTextTe": k["nameTe"] if k else None, "title": b.title, "organiser": b.organiser, "mobile": b.mobile, "guests": b.guests, "sharePercent": b.share_percent,
            "startsAt": b.starts_at, "endsAt": b.ends_at, "whenText": _when_words(b), "isPass": bool(b.pass_month), "charge": b.charge, "cleaning": b.cleaning, "gst": b.gst, "deposit": b.deposit,
            "total": b.charge + b.cleaning + b.gst + b.deposit, "due": due, "policeNo": b.police_no, "needsPolice": b.needs_police, "conditions": b.conditions, "state": b.state, "stateText": BOOKING_TEXT[b.state], "decideBy": b.decide_by,
            "late": waiting and b.decide_by < today(), "payBy": b.pay_by, "decidedBy": b.decided_by, "decidedAt": b.decided_at, "note": b.note, "toInspect": b.state == "BOOKED" and b.ends_at <= local_now(),
            "inspectedAt": b.inspected_at, "inspectionNote": b.inspection_note, "damage": b.damage, "createdAt": b.created_at}


@router.get("/bookings")
async def list_bookings(state: Optional[str] = Query(None), search: Optional[str] = Query(None), space: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`state`: ASKED, CONFIRMED (to be paid), COMING, CHECK (over, to be inspected), DONE (finished, refused or cancelled)."""
    ctx.require("spaces.view")
    now = local_now()
    base = select(UchBooking, UchSpace).join(UchSpace, UchSpace.id == UchBooking.space_id).where(UchBooking.tenant_id == ctx.tenant_id, ctx.in_scope(UchBooking.ward_id))
    if space:
        base = base.where(UchSpace.code == space.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchBooking.booking_no, UchBooking.title, UchBooking.organiser, UchBooking.mobile, UchSpace.name)]))
    booked = UchBooking.state == "BOOKED"
    tests = {"ASKED": UchBooking.state == "ASKED", "CONFIRMED": UchBooking.state == "CONFIRMED", "COMING": booked & (UchBooking.ends_at > now), "CHECK": booked & (UchBooking.ends_at <= now),
             "DONE": UchBooking.state.in_(["CLOSED", "REFUSED", "CANCELLED"])}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(UchBooking.id).subquery())) for k, t in tests.items()}
    order = [UchBooking.decide_by] if state == "ASKED" else [UchBooking.starts_at.desc()] if state in (None, "DONE") else [UchBooking.starts_at]
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(*order, UchBooking.booking_no), skip, limit)
    purposes, wards, due = (await get_setting(db, ctx.tenant_id, "spaces"))["purposes"], await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "BOOKING", [b.booking_no for b, _ in rows])
    return {**page([booking_dict(b, s, purposes, wards, due.get(b.booking_no, ZERO)) for b, s in rows], total, skip, limit), "counts": counts}


async def _booking(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> Tuple[Ref, UchBooking, UchSpace]:
    ref, b = await load(db, ctx.tenant_id, "BOOKING", no, lock)
    if not ctx.can("spaces.view") and b.username != ctx.username:
        raise not_found(f"Booking {no} was not found.")
    return ref, b, await db.get(UchSpace, b.space_id)


@router.get("/bookings/{no}")
async def one_booking(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("spaces.view", "portal.use")
    ref, b, s = await _booking(db, ctx, no)
    rules, public = await get_setting(db, ctx.tenant_id, "spaces"), not ctx.can("spaces.view")
    out = booking_dict(b, s, rules["purposes"], await wards_of(db, ctx.tenant_id), await _owed(db, ctx, ref))
    out["papers"], out["history"] = await papers_of(db, ctx.tenant_id, "BOOKING", b.booking_no), await history(db, ctx.tenant_id, "BOOKING", b.booking_no, public)
    out["refundPercent"] = refund_percent(rules["cancel"], b.starts_at) if b.state == "BOOKED" else None
    out["canCancel"] = b.state in ("ASKED", "CONFIRMED") or (b.state == "BOOKED" and b.starts_at > local_now())
    if b.state in ("ASKED", "CONFIRMED", "BOOKED") and b.ends_at > local_now():
        out["clashes"] = await _on_the_road(db, ctx.tenant_id, s, spans(b.starts_at, b.ends_at, b.weekdays, b.pass_month), public)
    if b.state == "ASKED" and not public:
        out["problem"] = await _why_not(db, s, spans(b.starts_at, b.ends_at, b.weekdays, b.pass_month), b.share_percent, b.id)
    return out


@router.post("/bookings/{no}/police")
async def police(no: str, p: PoliceIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("spaces.manage", "portal.use")
    _, b, _ = await _booking(db, ctx, no, lock=True)
    if b.state not in ("ASKED", "CONFIRMED", "BOOKED"):
        raise bad_request("This booking is over.")
    b.police_no = p.police_no
    keep_papers(db, ctx, "BOOKING", b.booking_no, p.files, "POLICE", "Police permission")
    note(db, ctx, "BOOKING", b.booking_no, f"Police permission {p.police_no} added")
    audit(db, ctx, "BOOKING_POLICE", "booking", b.booking_no, None, {"policeNo": p.police_no})
    await db.commit()
    return {"message": "Police permission saved."}


@router.post("/bookings/{no}/decide")
async def decide(no: str, p: DecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bookings.decide")
    ref, b, s = await _booking(db, ctx, no, lock=True)
    if b.state != "ASKED":
        raise bad_request(f"This is already {BOOKING_TEXT[b.state].lower()}.")
    if p.approve and b.needs_police and not b.police_no:
        raise bad_request("More people are expected than may gather without the police. Add the police permission number first.")
    if p.approve and b.starts_at <= local_now():
        raise bad_request("The time asked for has gone. Refuse it with a word of explanation.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    b.decided_by, b.decided_at, b.note = ctx.username, utcnow(), p.note
    total = b.charge + b.cleaning + b.gst + b.deposit
    if not p.approve:
        b.state = "REFUSED"
        en, te = f"Booking {no} is not given: {p.note}", f"బుకింగ్ {no} మంజూరు కాలేదు: {p.note}"
    else:
        hours = int((await get_setting(db, ctx.tenant_id, "spaces"))["payHours"])
        await charge_once(db, ctx, ref, "SPACE_CHARGE", b.charge + b.cleaning, gst=b.gst, deposit=b.deposit, text=f"{s.name}, {_when_words(b)}"[:200])
        b.state, b.pay_by = "CONFIRMED", min(local_now() + datetime.timedelta(hours=hours), b.starts_at)
        en, te = f"Booking {no} for {s.name} is confirmed. Pay Rs {total} by {when_text(b.pay_by)} to keep it.", f"{s.name} బుకింగ్ {no} నిర్ధారించబడింది. {when_text(b.pay_by)} లోగా రూ. {total} చెల్లించండి."
        if total == 0:
            await booking_paid(db, ctx, ref, b)
            en, te = f"Booking {no} for {s.name}, {_when_words(b)}, is made.", f"{s.name} బుకింగ్ {no} పూర్తయింది."
    note(db, ctx, "BOOKING", no, f"Refused: {p.note}" if not p.approve else f"Confirmed. {inr(total)} to be paid by {when_text(b.pay_by)}")
    await tell(db, ctx.tenant_id, b.mobile, "BOOKING_DECIDED", en, te, ref=("BOOKING", no), once=f"booking-decided:{no}")
    audit(db, ctx, f"BOOKING_{b.state}", "booking", no, None, {"note": p.note})
    await db.commit()
    return {"message": f"Booking {'confirmed. The organiser is asked to pay' if p.approve and total else 'made' if p.approve else 'refused'}."}


async def booking_paid(db: AsyncSession, ctx: UchContext, ref: Ref, b: UchBooking) -> None:
    """Paid: the place is theirs, the deposit is held, and the waste of a big gathering is fetched the day after."""
    from .fines import make_pickup
    b.state = "BOOKED"
    await hold_deposit(db, ctx, ref, b.deposit)
    note(db, ctx, "BOOKING", b.booking_no, "Booked")
    if b.cleaning > 0:
        s = await db.get(UchSpace, b.space_id)
        await make_pickup(db, ctx, kind="EVENT", name=b.organiser, mobile=b.mobile, address=f"{s.name}, {s.address}", ward_id=s.ward_id, quantity=Decimal(b.guests), on=b.ends_at.date() + datetime.timedelta(days=1), lat=s.latitude, lng=s.longitude,
                          note_=b.title, for_type="BOOKING", for_no=b.booking_no, free=True)


async def drop_work(db: AsyncSession, ctx: UchContext, ref_type: str, ref_no: str) -> None:
    """Pickups and work orders of something that will not happen."""
    from app.db.uch_models import UchPickup
    from app.db.uch_place_models import UchOrder
    for k in (await db.execute(select(UchPickup).where(UchPickup.tenant_id == ctx.tenant_id, UchPickup.for_no == ref_no, UchPickup.state == "READY"))).scalars().all():
        k.state = "CANCELLED"
    for o in (await db.execute(select(UchOrder).where(UchOrder.tenant_id == ctx.tenant_id, UchOrder.ref_type == ref_type, UchOrder.ref_no == ref_no, UchOrder.state == "ASKED"))).scalars().all():
        o.state = "CANCELLED"


@router.post("/bookings/{no}/cancel")
async def cancel(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """By the organiser, with the refund the days left allow; by the city, with all of it."""
    ctx.require("bookings.decide", "portal.use")
    ref, b, s = await _booking(db, ctx, no, lock=True)
    if b.state not in ("ASKED", "CONFIRMED", "BOOKED") or (b.state == "BOOKED" and b.starts_at <= local_now()):
        raise bad_request("This booking can no longer be cancelled.")
    percent = 100 if ctx.can("bookings.decide") else refund_percent((await get_setting(db, ctx.tenant_id, "spaces"))["cancel"], b.starts_at)
    back = await call_off(db, ctx, ref, percent, "Booking cancelled")
    b.state, b.note = "CANCELLED", p.reason
    await drop_work(db, ctx, "BOOKING", no)
    note(db, ctx, "BOOKING", no, f"Cancelled: {p.reason}" + (f". {inr(back)} will be paid back" if back else ""))
    await tell(db, ctx.tenant_id, b.mobile, "BOOKING_CANCELLED", f"Booking {no} for {s.name} is cancelled." + (f" Rs {back} will be paid back." if back else ""), f"{s.name} బుకింగ్ {no} రద్దు చేయబడింది.", ref=("BOOKING", no), once=f"booking-cancelled:{no}")
    audit(db, ctx, "BOOKING_CANCELLED", "booking", no, None, {"reason": p.reason, "refund": back})
    await db.commit()
    return {"message": "Booking cancelled." + (f" {inr(back)} will be paid back." if back else "")}


@router.post("/bookings/{no}/inspect")
async def inspect(no: str, p: InspectIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """After it is over: photos, what was damaged, and the deposit settled."""
    ctx.require("bookings.inspect")
    ref, b, s = await _booking(db, ctx, no, lock=True)
    if b.state != "BOOKED" or b.ends_at > local_now():
        raise bad_request("It is checked once it is over.")
    keep_papers(db, ctx, "BOOKING", no, p.photos, "INSPECTION", "After the event")
    back, left, case = await settle_deposit(db, ctx, ref, p.damage, s.name)
    b.state, b.damage, b.inspection_note, b.inspected_by, b.inspected_at = "CLOSED", p.damage, p.note, ctx.username, utcnow()
    said = settled_text(back, left, case)
    note(db, ctx, "BOOKING", no, f"Checked: {p.note}. {said}")
    await tell(db, ctx.tenant_id, b.mobile, "BOOKING_CLOSED", f"{s.name} was checked after booking {no}. {said}", f"బుకింగ్ {no} తర్వాత {s.name} తనిఖీ పూర్తయింది. రూ. {back} తిరిగి చెల్లించబడుతుంది.", ref=("BOOKING", no), once=f"booking-closed:{no}")
    audit(db, ctx, "BOOKING_INSPECTED", "booking", no, None, p.model_dump())
    await db.commit()
    return {"message": said}


def settled_text(back: Decimal, left: Decimal, case: Optional[str]) -> str:
    if case:
        return f"The damage is more than the deposit. {inr(left)} is still to be paid, case {case}."
    return f"{inr(back)} of the deposit will be paid back." if back else "Nothing is to be paid back."


async def release_unpaid(db: AsyncSession, ctx: UchContext) -> int:
    """Confirmed but not paid in time: the place is free again. Asked for and never decided: it lapses once the time has come."""
    now, count = local_now(), 0
    for b in (await db.execute(select(UchBooking).where(UchBooking.tenant_id == ctx.tenant_id, or_((UchBooking.state == "CONFIRMED") & (UchBooking.pay_by < now), (UchBooking.state == "ASKED") & (UchBooking.starts_at < now))))).scalars().all():
        ref, _ = await load(db, ctx.tenant_id, "BOOKING", b.booking_no)
        why = "Not paid in time" if b.state == "CONFIRMED" else "Not decided before the time asked for"
        await call_off(db, ctx, ref, 100, why)
        b.state, b.note = "CANCELLED", why
        note(db, ctx, "BOOKING", b.booking_no, f"Cancelled: {why.lower()}")
        await tell(db, ctx.tenant_id, b.mobile, "BOOKING_LAPSED", f"Booking {b.booking_no} is cancelled: {why.lower()}.", f"బుకింగ్ {b.booking_no} రద్దు చేయబడింది.", ref=("BOOKING", b.booking_no), once=f"booking-lapsed:{b.booking_no}")
        count += 1
    return count


async def bookings_near(db: AsyncSession, tenant_id: str, begin: datetime.datetime, end: datetime.datetime) -> List[Tuple[UchBooking, UchSpace, datetime.datetime]]:
    """What is on in the city's places at a time, for the clash check of a road permit."""
    rows = (await db.execute(select(UchBooking, UchSpace).join(UchSpace, UchSpace.id == UchBooking.space_id).where(
        UchBooking.tenant_id == tenant_id, UchBooking.state.in_(["CONFIRMED", "BOOKED"]), UchBooking.starts_at < end, UchBooking.ends_at > begin))).all()
    out: Dict[str, Tuple[UchBooking, UchSpace, datetime.datetime]] = defaultdict(tuple)
    for b, s in rows:
        for a, z in spans(b.starts_at, b.ends_at, b.weekdays, b.pass_month):
            if a < end and z > begin and b.id not in out:
                out[b.id] = (b, s, a)
    return list(out.values())

