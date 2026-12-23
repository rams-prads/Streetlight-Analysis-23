"""
A signed-in person's own pages: the accounts that are theirs, what each owes, and everything they have asked for. An account is theirs when it is on a
property or licence already listed under their sign-in, or when they gave its number and mobile.
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found, page, paginate, today
from app.core.uch_calc import ZERO
from app.db.ptx_models import PtxCitizenLink
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlCitizenLink
from app.db.uch_models import UchBill, UchConcession, UchDispute, UchFine, UchMissedDay, UchNotice, UchPickup, UchReceipt, UchUser, UchUserLink
from app.db.uch_place_models import UchBooking, UchCommittee, UchParkAction, UchParkLeaseMonth, UchParkPass, UchParkPlace, UchParkTicket, UchRoadEvent, UchSpace
from app.schemas.uch import LinkIn
from .billing import bill_dict, ledger_rows, together
from .common import UchContext, audit, balances, get_setting, local_now, note, owed, owed_by, uch_context, wards_of
from .fines import fine_dict, pickup_dict
from .money import KINDS, receipt_dict
from .parking import action_dict, inside_now, pass_dict, ticket_dict
from .rates import categories
from .recovery import concession_dict, concessions_of
from .roads import committee_dict, event_dict
from .spaces import booking_dict
from .users import month_now, user_dict

router = APIRouter()


async def users_of(db: AsyncSession, tenant_id: str, username: str) -> List[UchUser]:
    """Accounts linked by hand, on their own property in Property Tax, or for their licence in Trade Licences."""
    linked = select(UchUserLink.user_id).where(UchUserLink.tenant_id == tenant_id, UchUserLink.username == username)
    homes = select(PtxCitizenLink.property_id).where(PtxCitizenLink.tenant_id == tenant_id, PtxCitizenLink.username == username, PtxCitizenLink.relation == "OWN")
    trades = select(TrlCitizenLink.establishment_id).where(TrlCitizenLink.tenant_id == tenant_id, TrlCitizenLink.username == username)
    return list((await db.execute(select(UchUser).where(UchUser.tenant_id == tenant_id, or_(
        UchUser.id.in_(linked), (UchUser.source == "PROPERTY") & UchUser.source_id.in_(homes), (UchUser.source == "TRADE") & UchUser.source_id.in_(trades))).order_by(UchUser.user_no))).scalars().all())


async def my_users(db: AsyncSession, ctx: UchContext) -> List[UchUser]:
    if "mine" not in ctx.extra:
        ctx.extra["mine"] = await users_of(db, ctx.tenant_id, ctx.username)
    return ctx.extra["mine"]


async def my_vehicles(db: AsyncSession, ctx: UchContext) -> List[str]:
    """Vehicles this person has bought a ticket or pass for."""
    found = set()
    for table in (UchParkTicket, UchParkPass):
        found |= set((await db.execute(select(table.vehicle_no).where(table.tenant_id == ctx.tenant_id, table.username == ctx.username))).scalars().all())
    return sorted(found)


async def is_mine(db: AsyncSession, ctx: UchContext, ref_type: str, ref_no: str) -> bool:
    table, column, *_ = KINDS[ref_type]
    obj = await db.scalar(select(table).where(table.tenant_id == ctx.tenant_id, column == ref_no))
    if obj is None:
        return False
    if ref_type == "LEASE":
        return (await db.get(UchParkPlace, obj.place_id)).contractor_username == ctx.username
    if ref_type == "USER":
        return obj.id in {u.id for u in await my_users(db, ctx)}
    if ref_type == "FINE":
        return obj.user_id is not None and obj.user_id in {u.id for u in await my_users(db, ctx)}
    if ref_type == "ACTION":
        return obj.vehicle_no in await my_vehicles(db, ctx)
    return obj.username == ctx.username


@router.post("/mine/link", status_code=201)
async def link(p: LinkIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("portal.use")
    u = await db.scalar(select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.user_no == p.user_no.strip().upper()))
    if u is None or not u.mobile or u.mobile[-10:] != p.mobile[-10:]:
        raise bad_request("The account number and mobile do not match our records.")
    if u.id in {x.id for x in await my_users(db, ctx)}:
        return {"userNo": u.user_no, "message": "This account is already in your list."}
    db.add(UchUserLink(tenant_id=ctx.tenant_id, username=ctx.username, user_id=u.id))
    note(db, ctx, "USER", u.user_no, "Added to a citizen's sign-in", public=False)
    audit(db, ctx, "ACCOUNT_LINKED", "user", u.user_no)
    await db.commit()
    return {"userNo": u.user_no, "message": f"{u.name} is added to your list."}


async def _accounts(db: AsyncSession, ctx: UchContext) -> List[Dict[str, Any]]:
    users = await my_users(db, ctx)
    names, wards, due = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "USER", [u.user_no for u in users])
    last: Dict[str, UchBill] = {}
    for b in (await db.execute(select(UchBill).where(UchBill.tenant_id == ctx.tenant_id, UchBill.user_id.in_([u.id for u in users] or [""])).order_by(UchBill.period_from))).scalars().all():
        last[b.user_id] = b
    return [{**user_dict(u, names, wards, due.get(u.user_no, ZERO)), "lastBill": bill_dict(last[u.id], u, names, wards) if u.id in last else None} for u in users]


@router.get("/mine/home")
async def home(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What waits for this person first, then their accounts."""
    ctx.require("portal.use")
    accounts, waiting = await _accounts(db, ctx), []

    def add(kind: str, no: str, title: str, amount: Any, by: Any, pay: bool = True) -> None:
        waiting.append({"refType": kind, "refNo": no, "title": title, "amount": amount, "by": by, "pay": pay})
    for a in accounts:
        if a["due"] > 0:
            add("USER", a["userNo"], a["name"], a["due"], a["lastBill"]["dueDate"] if a["lastBill"] else None)
    ids, vehicles = [u.id for u in await my_users(db, ctx)], await my_vehicles(db, ctx)

    async def mine(table, *where) -> List[Any]:
        return list((await db.execute(select(table).where(table.tenant_id == ctx.tenant_id, *where))).scalars().all())
    for f in await mine(UchFine, UchFine.user_id.in_(ids or [""]), UchFine.state == "DUE"):
        add("FINE", f.fine_no, f"Fine: {f.offence.lower()}", f.amount, f.pay_by)
    for b in await mine(UchBooking, UchBooking.username == ctx.username, UchBooking.state == "CONFIRMED"):
        add("BOOKING", b.booking_no, b.title, b.charge + b.cleaning + b.gst + b.deposit, b.pay_by)
    for b in await mine(UchBooking, UchBooking.username == ctx.username, UchBooking.state == "ASKED", UchBooking.needs_police.is_(True), UchBooking.police_no.is_(None)):
        add("BOOKING", b.booking_no, f"Add the police permission for {b.title}", None, b.decide_by, False)
    for e in await mine(UchRoadEvent, UchRoadEvent.username == ctx.username, UchRoadEvent.state == "AGREED"):
        add("EVENT", e.event_no, e.title, e.fee - e.concession + e.gst + e.deposit, e.starts_at)
    for x in await mine(UchParkPass, UchParkPass.username == ctx.username, UchParkPass.state == "TO_PAY"):
        add("PASS", x.pass_no, f"Parking pass for {x.vehicle_no}", x.amount + x.gst, x.valid_from)
    for k in await mine(UchPickup, UchPickup.username == ctx.username, UchPickup.state == "ASKED"):
        add("PICKUP", k.pickup_no, "Waste pickup", k.charge + k.gst, k.pickup_on)
    for a in await mine(UchParkAction, UchParkAction.vehicle_no.in_(vehicles or [""]), UchParkAction.state == "DUE"):
        add("ACTION", a.action_no, f"{a.vehicle_no}: {a.reason.lower()}", a.amount, None)
    # damage beyond a deposit is still paid on the booking's or permit's own number
    for table, kind, number in ((UchBooking, "BOOKING", "booking_no"), (UchRoadEvent, "EVENT", "event_no")):
        rows = await mine(table, table.username == ctx.username, table.state == "CLOSED", table.damage > 0)
        due = await owed_by(db, ctx.tenant_id, kind, [getattr(r, number) for r in rows])
        for r in rows:
            if due.get(getattr(r, number), ZERO) > 0:
                add(kind, getattr(r, number), f"Damage after {r.title}", due[getattr(r, number)], None)
    now, parking = local_now(), await get_setting(db, ctx.tenant_id, "parking")
    inside = []
    for t in await mine(UchParkTicket, UchParkTicket.username == ctx.username, UchParkTicket.state == "IN"):
        inside.append(ticket_dict(t, await db.get(UchParkPlace, t.place_id), parking, None, now))
    coming = [{"kind": "BOOKING", "no": b.booking_no, "title": b.title, "startsAt": b.starts_at} for b in await mine(UchBooking, UchBooking.username == ctx.username, UchBooking.state == "BOOKED", UchBooking.ends_at > now)]
    coming += [{"kind": "EVENT", "no": e.event_no, "title": e.title, "startsAt": e.starts_at} for e in await mine(UchRoadEvent, UchRoadEvent.username == ctx.username, UchRoadEvent.state == "PERMITTED", UchRoadEvent.ends_at > now)]
    return {"accounts": accounts, "waiting": waiting, "parked": inside, "coming": sorted(coming, key=lambda x: x["startsAt"]), "facts": await _facts(db, ctx)}


async def _facts(db: AsyncSession, ctx: UchContext) -> Dict[str, Any]:
    """One live fact for each service: bays free now where the city itself counts them, places to book, and the next pickup of theirs."""
    t = ctx.tenant_id
    lots = (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == t, UchParkPlace.is_active.is_(True), UchParkPlace.run_by == "CITY"))).scalars().all()
    taken = await inside_now(db, t)
    free = [max(sum(p.bays.values()) - sum(taken.get(p.id, {}).values()), 0) for p in lots]
    return {"freeBays": sum(free), "freePlaces": sum(1 for n in free if n), "spaces": await db.scalar(select(func.count()).select_from(UchSpace).where(UchSpace.tenant_id == t, UchSpace.is_active.is_(True))) or 0,
            "nextPickup": await db.scalar(select(func.min(UchPickup.pickup_on)).where(UchPickup.tenant_id == t, UchPickup.username == ctx.username, UchPickup.state == "READY", UchPickup.pickup_on >= today()))}


@router.get("/mine/accounts/{no}")
async def account(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """One account: this month's charge and how it is worked out, bills, receipts, missed days, concessions and disputes."""
    ctx.require("portal.use")
    u = next((x for x in await my_users(db, ctx) if x.user_no == no.upper()), None)
    if u is None:
        raise not_found(f"Account {no} was not found.")
    names, wards, tenant = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id), ctx.tenant_id

    async def last(table, order, count: int, *where) -> List[Any]:
        return list((await db.execute(select(table).where(table.tenant_id == tenant, *where).order_by(order.desc()).limit(count))).scalars().all())
    kinds, steps = (await get_setting(db, tenant, "disputes"))["kinds"], {s["code"]: s["name"] for s in (await get_setting(db, tenant, "recovery"))["steps"]}
    offered = [k for k in (await get_setting(db, tenant, "concessions"))["kinds"] if u.category_code in names and names[u.category_code].grp in k["groups"]]
    waiting = await last(UchConcession, UchConcession.asked_at, 3, UchConcession.user_id == u.id, UchConcession.state.in_(["ASKED", "REFUSED"]))
    return {
        **user_dict(u, names, wards, max(owed(await balances(db, tenant, "USER", u.user_no)), ZERO)), "month": await month_now(db, tenant, u),
        "bills": [bill_dict(b, u, names, wards) for b in await last(UchBill, UchBill.period_from, 12, UchBill.user_id == u.id)],
        "receipts": [receipt_dict(r) for r in await last(UchReceipt, UchReceipt.created_at, 12, UchReceipt.ref_type == "USER", UchReceipt.ref_no == u.user_no)],
        "statement": await ledger_rows(db, tenant, "USER", u.user_no), "together": await together(db, tenant, u.property_id),
        "missedDays": [{"missedOn": m.missed_on, "reason": m.reason} for m in await last(UchMissedDay, UchMissedDay.missed_on, 31, UchMissedDay.ward_id == u.ward_id, or_(UchMissedDay.user_id.is_(None), UchMissedDay.user_id == u.id))],
        "notices": [{"noticeNo": n.notice_no, "stepText": steps.get(n.step, n.step), "amount": n.amount, "answerBy": n.answer_by, "sentAt": n.sent_at} for n in await last(UchNotice, UchNotice.sent_at, 5, UchNotice.user_id == u.id)],
        "concessions": [concession_dict(c, u, wards) for c in await concessions_of(db, tenant, [u.id])] + [concession_dict(c, u, wards) for c in waiting], "concessionKinds": offered,
        "disputes": [{"disputeNo": d.dispute_no, "about": next((k["name"] for k in kinds if k["code"] == d.work_code), d.work_code), "state": d.state, "answer": d.answer, "dueAt": d.due_at, "createdAt": d.created_at}
                     for d in await last(UchDispute, UchDispute.created_at, 5, UchDispute.user_id == u.id)],
        "fines": [fine_dict(f, wards) for f in await last(UchFine, UchFine.issued_at, 5, UchFine.user_id == u.id)],
    }


@router.get("/mine/{what}")
async def my_list(what: str, search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`what`: bookings, permits, passes, tickets, pickups, fines, parking-fines or committees."""
    ctx.require("portal.use")
    tenant, wards = ctx.tenant_id, await wards_of(db, ctx.tenant_id)
    ids = [u.id for u in await my_users(db, ctx)]
    tables = {
        "bookings": (UchBooking, UchBooking.username == ctx.username, UchBooking.created_at, (UchBooking.booking_no, UchBooking.title), "BOOKING"),
        "permits": (UchRoadEvent, UchRoadEvent.username == ctx.username, UchRoadEvent.created_at, (UchRoadEvent.event_no, UchRoadEvent.title, UchRoadEvent.place), "EVENT"),
        "passes": (UchParkPass, UchParkPass.username == ctx.username, UchParkPass.created_at, (UchParkPass.pass_no, UchParkPass.vehicle_no), "PASS"),
        "tickets": (UchParkTicket, UchParkTicket.username == ctx.username, UchParkTicket.entered_at, (UchParkTicket.ticket_no, UchParkTicket.vehicle_no), "TICKET"),
        "pickups": (UchPickup, UchPickup.username == ctx.username, UchPickup.created_at, (UchPickup.pickup_no, UchPickup.address), "PICKUP"),
        "fines": (UchFine, UchFine.user_id.in_(ids or [""]), UchFine.issued_at, (UchFine.fine_no, UchFine.offence), "FINE"),
        "parking-fines": (UchParkAction, UchParkAction.vehicle_no.in_(await my_vehicles(db, ctx) or [""]), UchParkAction.done_at, (UchParkAction.action_no, UchParkAction.vehicle_no), "ACTION"),
        "committees": (UchCommittee, UchCommittee.username == ctx.username, UchCommittee.created_at, (UchCommittee.permit_no, UchCommittee.name), None),
    }
    if what not in tables:
        raise not_found("This list was not found.")
    table, own, order, texts, ref_type = tables[what]
    stmt = select(table).where(table.tenant_id == tenant, own)
    if search and search.strip():
        stmt = stmt.where(or_(*[c.ilike(f"%{search.strip()}%") for c in texts]))
    rows, total = await paginate(db, stmt.order_by(order.desc(), table.id), skip, limit)
    items = [x for x, in rows]
    column = KINDS[ref_type][1].key if ref_type else None
    due = await owed_by(db, tenant, ref_type, [getattr(x, column) for x in items]) if ref_type else {}

    def left(x) -> Any:
        return max(due.get(getattr(x, column), ZERO), ZERO)
    if what == "bookings":
        purposes = (await get_setting(db, tenant, "spaces"))["purposes"]
        out = [booking_dict(b, await db.get(UchSpace, b.space_id), purposes, wards, left(b)) for b in items]
    elif what in ("permits", "committees"):
        rules = await get_setting(db, tenant, "roads")
        out = [event_dict(e, rules, wards, left(e)) if what == "permits" else committee_dict(e, rules, wards, True) for e in items]
    elif what in ("passes", "tickets", "parking-fines"):
        rules = await get_setting(db, tenant, "parking")
        out = [action_dict(x, rules, wards, left(x)) if what == "parking-fines" else pass_dict(x, await db.get(UchParkPlace, x.place_id), rules, wards, left(x)) if what == "passes"
               else ticket_dict(x, await db.get(UchParkPlace, x.place_id), rules, left(x)) for x in items]
    elif what == "pickups":
        kinds = (await get_setting(db, tenant, "pickup"))["kinds"]
        out = [pickup_dict(x, wards, kinds, left(x)) for x in items]
    else:
        kinds = (await get_setting(db, tenant, "fines"))["kinds"]
        out = [{**fine_dict(x, wards, kinds), "due": left(x)} for x in items]
    return {**page(out, total, skip, limit), "asOf": today()}


async def lease_dues(db: AsyncSession, ctx: UchContext) -> List[Dict[str, Any]]:
    """What a parking contractor owes, for their home page."""
    rows = (await db.execute(select(UchParkLeaseMonth, UchParkPlace).join(UchParkPlace, UchParkPlace.id == UchParkLeaseMonth.place_id).where(
        UchParkLeaseMonth.tenant_id == ctx.tenant_id, UchParkPlace.contractor_username == ctx.username).order_by(UchParkLeaseMonth.month))).all()
    due = await owed_by(db, ctx.tenant_id, "LEASE", [m.lease_bill_no for m, _ in rows])
    return [{"leaseBillNo": m.lease_bill_no, "placeName": p.name, "month": m.month, "due": due[m.lease_bill_no], "dueDate": m.due_date} for m, p in rows if due.get(m.lease_bill_no, ZERO) > 0]
