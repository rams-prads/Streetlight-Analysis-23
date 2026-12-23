"""
Bills (SRS UCH-FR-004 to 007): each user's charge for a month, a quarter or a year, less the days waste was not collected and any concession, with
what was owed before and the late fee. Each part is posted to the ledger, from where Finance takes it (I-09).
"""
import csv
import datetime
import io
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today
from app.core.uch_calc import HALF_PAISA, CYCLES, ZERO, add_months, document_code, gst_on, missed_rebate, money, month_charge, month_end, month_start, months_between, period_of, period_text, inr
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchBill, UchConcession, UchDispute, UchLedger, UchMissedDay, UchUser, UchWaste
from app.schemas.uch import BillRunIn, MissedFileIn, MissedIn
from .common import UchContext, audit, balances, day_text, get_setting, owed, owed_by, post, take_numbers, tell, uch_context, user_ref, ward_number, ward_or_refuse, wards_of
from .rates import approved_rates, categories, rate_on, rate_values, sizes
from .users import find_user, sync_users, user_dict
from .vendors import vendor_fees

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# Days waste was not collected (I-06)
# ------------------------------------------------------------------------------------------------

async def _add_missed(db: AsyncSession, ctx: UchContext, ward_id: str, user_id: Optional[str], days: List[datetime.date], reason: str, source: str) -> int:
    known = set((await db.execute(select(UchMissedDay.missed_on).where(UchMissedDay.tenant_id == ctx.tenant_id, UchMissedDay.ward_id == ward_id, UchMissedDay.user_id == user_id if user_id else UchMissedDay.user_id.is_(None),
                                                                     UchMissedDay.missed_on.in_(days)))).scalars().all())
    for day in days:
        if day not in known:
            db.add(UchMissedDay(tenant_id=ctx.tenant_id, ward_id=ward_id, user_id=user_id, missed_on=day, reason=reason, source=source, recorded_by=ctx.username))
            known.add(day)
    await db.flush()
    return len(set(days))


@router.post("/missed-days", status_code=201)
async def record_missed(p: MissedIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("service.record")
    if p.to_date > today():
        raise bad_request("Record days that have gone.")
    days = [p.from_date + datetime.timedelta(days=i) for i in range((p.to_date - p.from_date).days + 1)]
    if p.user_no:
        u = await find_user(db, ctx, p.user_no)
        await _add_missed(db, ctx, u.ward_id, u.id, days, p.reason, "OFFICE")
        who = u.name
    else:
        w = await ward_or_refuse(db, ctx, p.ward_id)
        await _add_missed(db, ctx, w.id, None, days, p.reason, "OFFICE")
        who = f"ward {w.ward_number}"
    audit(db, ctx, "MISSED_DAYS", "service", p.user_no or p.ward_id, None, p.model_dump())
    await db.commit()
    return {"message": f"{len(days)} {'day' if len(days) == 1 else 'days'} without collection recorded for {who}. The next bill takes them off."}


@router.post("/missed-days/file", status_code=201)
async def missed_file(p: MissedFileIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """The collection contractor's list, until Solid Waste sends it: date, ward number or account number, reason."""
    ctx.require("service.record")
    wards = {str(w.ward_number): w.id for w in (await wards_of(db, ctx.tenant_id)).values()}
    users = {u.user_no: u for u in (await db.execute(select(UchUser).where(UchUser.tenant_id == ctx.tenant_id))).scalars().all()}
    good, wrong = [], []
    for i, row in enumerate(csv.reader(io.StringIO(p.text)), start=1):
        cells = [c.strip() for c in row]
        if not any(cells) or (i == 1 and cells[0].lower() == "date"):
            continue
        try:
            day = datetime.date.fromisoformat(cells[0])
            who, reason = cells[1].upper().replace("WARD", "").strip(), cells[2] if len(cells) > 2 and cells[2] else "Not collected"
        except (ValueError, IndexError):
            wrong.append({"line": i, "problem": "Write the date as 2026-12-31, then the ward or account."})
            continue
        if day > today():
            wrong.append({"line": i, "problem": "This day has not come yet."})
        elif who in wards:
            good.append((wards[who], None, day, reason))
        elif who in users:
            good.append((users[who].ward_id, users[who].id, day, reason))
        else:
            wrong.append({"line": i, "problem": f"{cells[1]} is not a ward or an account."})
    if wrong:  # all or nothing, so a corrected file can simply be sent again
        return {"added": 0, "problems": wrong[:50], "message": f"Nothing was added. {len(wrong)} {'line needs' if len(wrong) == 1 else 'lines need'} correcting."}
    for ward_id, user_id, day, reason in good:
        await _add_missed(db, ctx, ward_id, user_id, [day], reason, "FILE")
    audit(db, ctx, "MISSED_DAYS_FILE", "service", None, None, {"lines": len(good)})
    await db.commit()
    return {"added": len(good), "problems": [], "message": f"{len(good)} {'line' if len(good) == 1 else 'lines'} added."}


@router.get("/missed-days")
async def list_missed(search: Optional[str] = Query(None), ward: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                      db: AsyncSession = Depends(get_read_db)):
    ctx.require("service.record", "bills.view")
    stmt = select(UchMissedDay, UchUser).outerjoin(UchUser, UchUser.id == UchMissedDay.user_id).where(UchMissedDay.tenant_id == ctx.tenant_id, ctx.in_scope(UchMissedDay.ward_id))
    if ward:
        stmt = stmt.where(UchMissedDay.ward_id == ward)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(UchMissedDay.reason.ilike(like), UchUser.user_no.ilike(like), UchUser.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(UchMissedDay.missed_on.desc(), UchMissedDay.id), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return page([{"id": m.id, "missedOn": m.missed_on, "wardNumber": ward_number(wards, m.ward_id), "userNo": u.user_no if u else None, "name": u.name if u else None, "reason": m.reason, "source": m.source,
                  "recordedBy": m.recorded_by, "createdAt": m.created_at} for m, u in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Raising the bills
# ------------------------------------------------------------------------------------------------

class _Facts:
    """Everything a run needs, read once."""

    def __init__(self) -> None:
        self.rates: Dict[str, Any] = {}
        self.missed: Dict[str, Set[datetime.date]] = defaultdict(set)
        self.concessions: Dict[str, List[UchConcession]] = defaultdict(list)
        self.waste: Dict[str, UchWaste] = {}
        self.fees: Dict[str, Dict] = {}
        self.owed: Dict[str, Dict[str, Decimal]] = defaultdict(dict)
        self.last_due: Dict[str, datetime.date] = {}
        self.disputed: Dict[str, Decimal] = defaultdict(lambda: ZERO)
        self.settings: Dict[str, Any] = {}


async def _facts(db: AsyncSession, tenant_id: str, users: List[UchUser], first: datetime.date, last: datetime.date) -> _Facts:
    f, ids = _Facts(), [u.id for u in users]
    f.rates = await approved_rates(db, tenant_id)
    for m in (await db.execute(select(UchMissedDay).where(UchMissedDay.tenant_id == tenant_id, UchMissedDay.missed_on >= first, UchMissedDay.missed_on <= last))).scalars().all():
        f.missed[m.user_id or m.ward_id].add(m.missed_on)
    for c in (await db.execute(select(UchConcession).where(UchConcession.tenant_id == tenant_id, UchConcession.state == "GIVEN", UchConcession.valid_to >= first, UchConcession.valid_from <= last))).scalars().all():
        f.concessions[c.user_id].append(c)
    f.waste = {w.user_id: w for w in (await db.execute(select(UchWaste).where(UchWaste.tenant_id == tenant_id))).scalars().all()}
    f.fees = await vendor_fees(db, tenant_id, users)
    wanted = set(ids)
    for uid, bucket, amount in (await db.execute(select(UchLedger.user_id, UchLedger.bucket, func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.ref_type == "USER").group_by(UchLedger.user_id, UchLedger.bucket))).all():
        if uid in wanted:
            f.owed[uid][bucket] = money(amount)
    f.last_due = dict((await db.execute(select(UchBill.user_id, func.max(UchBill.due_date)).where(UchBill.tenant_id == tenant_id).group_by(UchBill.user_id))).all())
    for uid, amount in (await db.execute(select(UchDispute.user_id, func.sum(UchDispute.amount)).where(UchDispute.tenant_id == tenant_id, UchDispute.ref_type == "USER", UchDispute.state.in_(["OPEN", "WORKING"])).group_by(UchDispute.user_id))).all():
        f.disputed[uid] = money(amount)
    for key in ("missedRebate", "lateFee", "billing", "gst", "bulk"):
        f.settings[key] = await get_setting(db, tenant_id, key, last)
    return f


def work_out(u: UchUser, f: _Facts, first: datetime.date, last: datetime.date) -> Tuple[Optional[Dict[str, Any]], str]:
    """One user's charge for a period, or why it cannot be worked out."""
    size = sizes(u)
    waste = f.waste.get(u.id)
    if waste is not None and waste.is_bulk and waste.state == "REGISTERED" and not f.settings["bulk"].get("chargeProcessed"):
        size["KG"] = max((waste.daily_kg or 0) - (waste.processed_kg or 0), 0)  # what is handled on site is not collected
    gross = rebate = concession = ZERO
    missed_days, words = 0, ""
    end = min(last, u.closed_on) if u.closed_on else last
    for m in months_between(first, last):
        m_end = month_end(m)
        begin, finish = max(m, u.start_on), min(m_end, end)
        if begin > finish:
            continue
        if u.source == "VENDOR":
            fee = f.fees.get(u.id) or {}
            charge, words = fee.get("amount"), fee.get("working") or "the fee for this kind of vendor"
        else:
            rate = rate_on(f.rates, u.category_code, m)
            if rate is None:
                return None, "No rate is approved for this kind of user"
            values = rate_values(rate)
            by = values["slab_by"] if values["basis"] == "SLAB" else values["basis"]
            if by == "KG" and size.get("KG") is not None and size["KG"] == 0:
                charge, words = ZERO, "All of its waste is handled on site"
            else:
                charge, words = month_charge(values, size)
        if charge is None:
            return None, f"We do not know {words}"
        days, served = m_end.day, (finish - begin).days + 1
        part = money(charge * served / days) if served < days else money(charge)
        lost = {d for d in f.missed.get(u.ward_id, set()) | f.missed.get(u.id, set()) if begin <= d <= finish} if u.source != "VENDOR" else set()
        off = missed_rebate(part, served, len(lost), f.settings["missedRebate"])
        given = max((c.percent for c in f.concessions.get(u.id, []) if c.valid_from <= finish and c.valid_to >= begin), default=ZERO)
        less = money((part - off) * given / 100)
        gross, rebate, concession, missed_days = gross + part, rebate + off, concession + less, missed_days + len(lost)
    net, gst = gst_on(f.settings["gst"].get("VENDING" if u.source == "VENDOR" else "WASTE") or {}, gross - rebate - concession)
    return {"gross": gross, "rebate": rebate, "concession": concession, "missed": missed_days, "gst": gst, "current": net + gst, "working": words[:240]}, ""


async def raise_bill(db: AsyncSession, ctx: UchContext, u: UchUser, f: _Facts, first: datetime.date, last: datetime.date, x: Dict[str, Any], bill_no: str) -> UchBill:
    """Moves what was owed to arrears, adds the late fee, posts the new charge and keeps the bill."""
    ref, bal, day = user_ref(u), dict(f.owed.get(u.id, {})), today()
    old = bal.get("CURRENT", ZERO)
    if old:
        await post(db, ctx, ref, "ROLLOVER", "WASTE_CHARGE" if u.source != "VENDOR" else "VENDING_FEE", "CURRENT", -old, narration="Earlier bill moved to arrears")
        await post(db, ctx, ref, "ROLLOVER", "WASTE_CHARGE" if u.source != "VENDOR" else "VENDING_FEE", "ARREAR", old, narration="Earlier bill moved to arrears")
        bal["ARREAR"], bal["CURRENT"] = bal.get("ARREAR", ZERO) + old, ZERO
    late = f.settings["lateFee"]
    grace = datetime.timedelta(days=int(late.get("graceDays") or 0))
    overdue = bal.get("ARREAR", ZERO) if u.id in f.last_due and f.last_due[u.id] + grace < day else bal.get("ARREAR", ZERO) - old
    overdue = max(overdue - f.disputed[u.id], ZERO)
    fee = money(overdue * Decimal(str(late.get("percentPerMonth") or 0)) / 100 * max(CYCLES[u.cycle], 1))
    if fee > 0:
        await post(db, ctx, ref, "INTEREST", "LATE_FEE", "PENALTY", fee, narration=f"Late fee on {inr(overdue)}")
        bal["PENALTY"] = bal.get("PENALTY", ZERO) + fee
    main = "VENDING_FEE" if u.source == "VENDOR" else "WASTE_CHARGE"
    text = f"Bill {bill_no}, {period_text(first, last)}"
    await post(db, ctx, ref, "DEMAND", main, "CURRENT", x["gross"], narration=text, reference=bill_no)
    await post(db, ctx, ref, "REBATE", "MISSED_REBATE", "CURRENT", -x["rebate"], narration=f"{x['missed']} days without collection", reference=bill_no)
    await post(db, ctx, ref, "REBATE", "CONCESSION", "CURRENT", -x["concession"], narration="Concession", reference=bill_no)
    await post(db, ctx, ref, "DEMAND", "GST", "CURRENT", x["gst"], narration=f"GST: {text}", reference=bill_no)
    advance = max(-bal.get("ADVANCE", ZERO), ZERO)
    used = min(advance, x["current"])
    if used > 0:
        await post(db, ctx, ref, "TRANSFER", "ADVANCE", "ADVANCE", used, narration="Money paid ahead, used for this bill", reference=bill_no)
        await post(db, ctx, ref, "TRANSFER", main, "CURRENT", -used, narration="Money paid ahead, used for this bill", reference=bill_no)
    arrears = bal.get("ARREAR", ZERO) + bal.get("FEE", ZERO)
    total = x["current"] + arrears + bal.get("PENALTY", ZERO) - used
    due_date = day + datetime.timedelta(days=int(f.settings["billing"]["dueDays"]))
    b = UchBill(tenant_id=ctx.tenant_id, bill_no=bill_no, user_id=u.id, ward_id=u.ward_id, period_from=first, period_to=last, category_code=u.category_code, working=x["working"], gross=x["gross"], missed_days=x["missed"],
                rebate=x["rebate"], concession=x["concession"], gst=x["gst"], current=x["current"], arrears=arrears, penalty=bal.get("PENALTY", ZERO), advance=used, total=total, due_date=due_date, created_by=ctx.username)
    db.add(b)
    u.billed_to = last
    if total > 0:
        await tell(db, ctx.tenant_id, u.mobile, "BILL", f"User charges for {u.user_no}, {period_text(first, last)}: Rs {total} to pay by {day_text(due_date)}. Bill {bill_no}.",
                   f"{u.user_no} వినియోగ రుసుము: రూ. {total}, {day_text(due_date)} లోగా చెల్లించండి. బిల్లు {bill_no}.", ref=("USER", u.user_no), once=f"bill:{bill_no}", first=True)
    return b


async def run_bills(db: AsyncSession, ctx: UchContext, day: datetime.date, ward_id: Optional[str] = None, preview: bool = False) -> Dict[str, Any]:
    """
    Raises the bills of the periods that include `day` and have begun, for everyone not billed for them yet. Quarterly and yearly users are billed for the
    whole period at its start. Does not commit.
    """
    if not preview:
        await sync_users(db, ctx)
    stmt = select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.status == "ACTIVE", UchUser.cycle != "DAILY")
    if ward_id:
        stmt = stmt.where(UchUser.ward_id == ward_id)
    users = list((await db.execute(stmt.order_by(UchUser.user_no))).scalars().all())
    first = min((period_of(u.cycle, day)[0] for u in users), default=day)
    last = max((period_of(u.cycle, day)[1] for u in users), default=day)
    f = await _facts(db, ctx.tenant_id, users, first, last)
    done = set((await db.execute(select(UchBill.user_id, UchBill.period_from).where(UchBill.tenant_id == ctx.tenant_id, UchBill.period_from >= first))).tuples().all())
    ready, skipped = [], defaultdict(list)
    for u in users:
        a, b = period_of(u.cycle, day)
        if (u.id, a) in done or u.start_on > b or (u.billed_to and u.billed_to >= b):
            continue
        x, why = work_out(u, f, a, b)
        if x is None:
            skipped[why].append(u.user_no)
        else:
            ready.append((u, a, b, x))
    if not preview and ready:
        number = await take_numbers(db, ctx.tenant_id, "bill", len(ready))
        for i, (u, a, b, x) in enumerate(ready):
            await raise_bill(db, ctx, u, f, a, b, x, f"UBL-{ctx.tenant_id}-{a:%Y%m}-{number + i:06d}")
        await db.flush()
    return {"bills": len(ready), "amount": money(sum((x["current"] for *_, x in ready), ZERO)), "rebates": money(sum((x["rebate"] for *_, x in ready), ZERO)),
            "concessions": money(sum((x["concession"] for *_, x in ready), ZERO)), "skipped": [{"reason": why, "count": len(nos), "examples": nos[:5]} for why, nos in skipped.items()]}


@router.post("/bills/run", status_code=201)
async def bill_run(p: BillRunIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.run")
    if p.period > month_end(today()):
        raise bad_request("Bills are raised for this month or an earlier one.")
    if p.period < add_months(today().replace(day=1), -12):
        raise bad_request("Bills can go back a year at most.")
    if p.ward_id:
        await ward_or_refuse(db, ctx, p.ward_id)
    out = await run_bills(db, ctx, p.period, p.ward_id, p.preview)
    if not p.preview:
        if not out["bills"] and not out["skipped"]:
            await db.commit()
            raise conflict("Everybody is already billed for this month.")
        audit(db, ctx, "BILLS_RUN", "bills", f"{p.period:%Y-%m}", None, out)
        await db.commit()
    return {**out, "message": f"{out['bills']} {'bill' if out['bills'] == 1 else 'bills'} {'would be' if p.preview else ''} raised for {inr(out['amount'])}.".replace("  ", " ")}


def bill_dict(b: UchBill, u: UchUser, names: Dict, wards: Dict, owed_now: Any = None) -> Dict:
    c = names.get(b.category_code)
    left = min(max(owed_now, ZERO), b.total) if owed_now is not None else None
    return {"billNo": b.bill_no, "userNo": u.user_no, "name": u.name, "address": u.address, "mobile": u.mobile, "wardNumber": ward_number(wards, b.ward_id), "upin": u.upin, "licenceNo": u.licence_no,
            "categoryName": c.name_en if c else b.category_code, "categoryNameTe": c.name_te if c else b.category_code, "periodFrom": b.period_from, "periodTo": b.period_to, "periodText": period_text(b.period_from, b.period_to),
            "working": b.working, "gross": b.gross, "missedDays": b.missed_days, "rebate": b.rebate, "concession": b.concession, "gst": b.gst, "current": b.current, "arrears": b.arrears, "penalty": b.penalty, "advance": b.advance,
            "total": b.total, "dueDate": b.due_date, "createdAt": b.created_at, "owedNow": left, "isLatest": u.billed_to == b.period_to, "verificationCode": document_code("BILL", b.bill_no, b.total)}


@router.get("/bills")
async def list_bills(search: Optional[str] = Query(None), month: Optional[datetime.date] = Query(None), ward: Optional[str] = Query(None), category: Optional[str] = Query(None), state: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`state` looks at the latest bills: UNPAID, LATE (past its last day, or still holding money from an earlier bill, as payments go to the oldest first) or PAID."""
    ctx.require("bills.view")
    base = select(UchBill, UchUser).join(UchUser, UchUser.id == UchBill.user_id).where(UchBill.tenant_id == ctx.tenant_id, ctx.in_scope(UchBill.ward_id))
    if month:
        base = base.where(UchBill.period_from <= month, UchBill.period_to >= month)
    if ward:
        base = base.where(UchBill.ward_id == ward)
    if category:
        base = base.where(UchBill.category_code == category)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchBill.bill_no, UchUser.user_no, UchUser.name, UchUser.mobile, UchUser.address, UchUser.upin, UchUser.licence_no)]))
    sums = select(UchLedger.user_id, func.sum(UchLedger.amount).label("owed")).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT").group_by(UchLedger.user_id).having(func.sum(UchLedger.amount) > HALF_PAISA).subquery()
    base = base.outerjoin(sums, sums.c.user_id == UchUser.id)
    latest = UchBill.period_to == UchUser.billed_to
    tests = {"UNPAID": latest & sums.c.owed.isnot(None), "LATE": latest & sums.c.owed.isnot(None) & ((UchBill.due_date < today()) | (sums.c.owed > UchBill.current + HALF_PAISA)), "PAID": latest & sums.c.owed.is_(None)}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(UchBill.id).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchBill.period_from.desc(), UchBill.bill_no.desc()), skip, limit)
    names, wards, now = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "USER", [u.user_no for _, u in rows])
    return {**page([bill_dict(b, u, names, wards, now.get(u.user_no, ZERO)) for b, u in rows], total, skip, limit), "counts": counts}


async def one_bill(db: AsyncSession, tenant_id: str, no: str) -> Tuple[UchBill, UchUser]:
    row = (await db.execute(select(UchBill, UchUser).join(UchUser, UchUser.id == UchBill.user_id).where(UchBill.tenant_id == tenant_id, UchBill.bill_no == no))).first()
    if row is None:
        raise not_found(f"Bill {no} was not found.")
    return row


async def full_bill(db: AsyncSession, tenant_id: str, b: UchBill, u: UchUser) -> Dict:
    """A bill to print, with the rest of the property's dues when the city sends one bill for all (UCH-FR-007)."""
    out = bill_dict(b, u, await categories(db, tenant_id), await wards_of(db, tenant_id), owed(await balances(db, tenant_id, "USER", u.user_no)))
    out["together"] = await together(db, tenant_id, u.property_id) if (await get_setting(db, tenant_id, "combinedBill")).get("enabled") else None
    return out


@router.get("/bills/{no}")
async def get_bill(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    b, u = await one_bill(db, ctx.tenant_id, no)
    if ctx.can("bills.view"):
        ctx.ensure_scope(b.ward_id)
    else:
        ctx.require("portal.use")
        from .citizen import my_users
        if u.id not in {x.id for x in await my_users(db, ctx)}:
            raise not_found(f"Bill {no} was not found.")
    return await full_bill(db, ctx.tenant_id, b, u)


# ------------------------------------------------------------------------------------------------
# One bill for the property (UCH-FR-007, I-27)
# ------------------------------------------------------------------------------------------------

async def on_property(db: AsyncSession, tenant_id: str, property_id: str) -> List[Dict[str, Any]]:
    """The user charge accounts on a property and what each owes, for Water's combined bill."""
    users = (await db.execute(select(UchUser).where(UchUser.tenant_id == tenant_id, UchUser.property_id == property_id, UchUser.status == "ACTIVE").order_by(UchUser.user_no))).scalars().all()
    due, names = await owed_by(db, tenant_id, "USER", [u.user_no for u in users]), await categories(db, tenant_id)
    return [{"userNo": u.user_no, "name": u.name, "categoryName": names[u.category_code].name_en if u.category_code in names else u.category_code, "due": due.get(u.user_no, ZERO)} for u in users]


async def together(db: AsyncSession, tenant_id: str, property_id: Optional[str]) -> Optional[Dict[str, Any]]:
    from app.api.v1.water.spot import combined
    prop = await db.get(PtxProperty, property_id) if property_id else None
    return await combined(db, tenant_id, prop) if prop is not None and prop.tenant_id == tenant_id else None


async def ledger_rows(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> List[Dict]:
    """The account's statement, oldest first, with the running balance. Moves between parts of the balance cancel out and are left out."""
    rows = (await db.execute(select(UchLedger).where(UchLedger.tenant_id == tenant_id, UchLedger.ref_type == ref_type, UchLedger.ref_no == ref_no, or_(UchLedger.txn_type.notin_(["ROLLOVER", "TRANSFER"]), UchLedger.component == "SPOT_FINE"), UchLedger.bucket != "DEPOSIT")
                             .order_by(UchLedger.entry_date, UchLedger.created_at, UchLedger.id))).scalars().all()
    out, running = [], ZERO
    for r in rows:
        running += money(r.amount)
        out.append({"date": r.entry_date, "text": r.narration or r.component.replace("_", " ").capitalize(), "amount": r.amount, "balance": running, "reference": r.reference_no})
    return out


@router.get("/users/{no}/statement")
async def statement(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("users.view")
    u = await find_user(db, ctx, no)
    return {"user": user_dict(u, await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)), "rows": await ledger_rows(db, ctx.tenant_id, "USER", u.user_no),
            "months": await _year_of(db, ctx.tenant_id, u.id)}


async def _year_of(db: AsyncSession, tenant_id: str, user_id: str) -> List[Dict]:
    """What was billed and what was paid in each of the last twelve months, this one last. Arrears brought forward are not billed twice."""
    this = month_start(today())
    out = {f"{m:%Y-%m}": {"month": m, "billed": ZERO, "paid": ZERO} for m in (add_months(this, i - 11) for i in range(12))}
    for on, kind, amount in (await db.execute(select(UchLedger.entry_date, UchLedger.txn_type, UchLedger.amount).where(UchLedger.tenant_id == tenant_id, UchLedger.user_id == user_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT",
                                                                                                                     UchLedger.entry_date >= add_months(this, -11), UchLedger.txn_type.in_(["DEMAND", "REBATE", "INTEREST", "PAYMENT"])))).all():
        m = out.get(f"{on:%Y-%m}")
        if m:
            m["paid" if kind == "PAYMENT" else "billed"] += -money(amount) if kind == "PAYMENT" else money(amount)
    return list(out.values())

