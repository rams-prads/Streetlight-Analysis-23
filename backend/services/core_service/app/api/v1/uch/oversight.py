"""
The officers' home page, the report (SRS UCH-FR-022), what the forms need, the city's settings, and the job that runs every night.
"""
import datetime
from collections import defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, dumps, loads, not_found, page, today
from app.core.uch_calc import ZERO, add_months, money, month_end, month_start, months_between
from app.db.ptx_models import PtxFloor, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchAdjustment, UchBill, UchConcession, UchDayClose, UchFine, UchLedger, UchMismatch, UchMissedDay, UchPickup, UchRate, UchReceipt, UchSetting, UchUser, UchWaste
from app.db.uch_place_models import UchBooking, UchCommittee, UchOrder, UchParkAction, UchParkLeaseMonth, UchParkPass, UchParkPlace, UchParkReturn, UchRoadEvent, UchSpace
from app.schemas.uch import SettingIn
from .citizen import lease_dues
from .common import DEFAULT_SETTINGS, UchContext, audit, day_text, get_setting, local_now, uch_context, wards_of
from .fines import move_unpaid_fines
from .parking import inside_now, parking_sums
from .rates import categories
from .recovery import _overdue, climb, end_old_concessions, recovery_sums, send_notices
from .roads import event_sums, lapse_events
from .spaces import release_unpaid
from .users import sync_users
from .vendors import vending_sums

router = APIRouter()


async def _count(db: AsyncSession, table: Any, *where: Any) -> int:
    return await db.scalar(select(func.count()).select_from(table).where(*where)) or 0


async def _paid_in(db: AsyncSession, tenant_id: str, *where: Any) -> Any:
    return money(await db.scalar(select(func.sum(UchReceipt.amount)).where(UchReceipt.tenant_id == tenant_id, UchReceipt.status == "VALID", *where)) or 0)


# ------------------------------------------------------------------------------------------------
# Home
# ------------------------------------------------------------------------------------------------

@router.get("/home")
async def home(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What waits for this person, the late ones counted, with the page each opens; then the money so far this month."""
    ctx.require("home.view", "fines.view", "parking.view", "parking.contract")
    t, day, now = ctx.tenant_id, today(), local_now()
    queues: List[Dict[str, Any]] = []

    async def add(permission: str, key: str, state: Optional[str], one: str, many: str, table: Any, *where: Any, late: Any = None) -> None:
        if not ctx.can(permission):
            return
        ward = [ctx.in_scope(table.ward_id)] if ctx.ward_ids is not None and hasattr(table, "ward_id") else []
        count = await _count(db, table, table.tenant_id == t, *ward, *where)
        if count:
            queues.append({"page": key, "state": state, "text": one if count == 1 else many, "count": count, "late": await _count(db, table, table.tenant_id == t, *ward, *where, late) if late is not None else 0})
    await add("rates.approve", "rates", "PROPOSED", "new rate to approve", "new rates to approve", UchRate, UchRate.status == "PROPOSED")
    await add("adjust.approve", "changes", "ASKED", "write-off, refund or cancelled receipt to approve", "write-offs, refunds and cancelled receipts to approve", UchAdjustment, UchAdjustment.state == "ASKED")
    await add("bookings.decide", "bookings", "ASKED", "booking to decide", "bookings to decide", UchBooking, UchBooking.state == "ASKED", late=UchBooking.decide_by < day)
    await add("events.decide", "events", "ASKED", "road permit to decide", "road permits to decide", UchRoadEvent, UchRoadEvent.state == "ASKED", late=UchRoadEvent.decide_by < day)
    await add("events.decide", "committees", "ASKED", "committee site to check", "committee sites to check", UchCommittee, UchCommittee.state == "ASKED")
    await add("concession.decide", "concessions", "ASKED", "concession to decide", "concessions to decide", UchConcession, UchConcession.state == "ASKED", late=UchConcession.decide_by < day)
    await add("parking.manage", "passes", "ASKED", "resident's parking permit to decide", "residents' parking permits to decide", UchParkPass, UchParkPass.state == "ASKED")
    if ctx.can("dispute.decide"):
        sums = await recovery_sums(db, t)
        if sums["disputes"]:
            queues.append({"page": "disputes", "state": "OPEN", "text": "dispute to answer" if sums["disputes"] == 1 else "disputes to answer", "count": sums["disputes"], "late": sums["disputesLate"]})
    late_accounts: Optional[List[Dict[str, Any]]] = None
    if ctx.can("recovery.manage"):
        late = late_accounts = await _overdue(db, ctx)
        for state, key, one, many in (("READY", "ready", "account to send a notice to", "accounts to send a notice to"), ("CASE", "forCase", "account to open a case for", "accounts to open a case for")):
            count = sum(1 for x in late if x[key])
            if count:
                queues.append({"page": "overdue", "state": state, "text": one if count == 1 else many, "count": count, "late": 0})
    await add("bookings.inspect", "bookings", "CHECK", "place to check after a booking", "places to check after a booking", UchBooking, UchBooking.state == "BOOKED", UchBooking.ends_at <= now, late=UchBooking.ends_at < now - datetime.timedelta(days=2))
    await add("events.inspect", "events", "CHECK", "road to check after an event", "roads to check after an event", UchRoadEvent, UchRoadEvent.state == "PERMITTED", UchRoadEvent.ends_at <= now, late=UchRoadEvent.ends_at < now - datetime.timedelta(days=2))
    await add("orders.do", "orders", "ASKED", "job for a road event", "jobs for road events", UchOrder, UchOrder.state == "ASKED", *([] if ctx.can("events.view") else [UchOrder.department == "SANITATION"]), late=UchOrder.due_on < day)
    await add("pickups.do", "pickups", "READY", "pickup to make", "pickups to make", UchPickup, UchPickup.state == "READY", late=UchPickup.pickup_on < day)
    await add("bulk.manage", "bulk", "FOUND", "big generator to register", "big generators to register", UchWaste, UchWaste.state == "FOUND", late=UchWaste.register_by < day)
    await add("bulk.manage", "bulk", "CHECK", "big generator to check", "big generators to check", UchWaste, UchWaste.state == "REGISTERED", UchWaste.check_by <= day)
    await add("bulk.manage", "differences", "OPEN", "declaration to look into", "declarations to look into", UchMismatch, UchMismatch.state == "OPEN")
    await add("parking.enforce", "parking-fines", "RELEASE", "vehicle to give back", "vehicles to give back", UchParkAction, UchParkAction.kind != "FINE", UchParkAction.state.in_(["PAID", "REMOVED"]))
    await add("dayclose.verify", "day-close", "SUBMITTED", "collector's day to check", "collectors' days to check", UchDayClose, UchDayClose.status == "SUBMITTED")
    if ctx.can("parking.manage"):
        last = f"{add_months(month_start(day), -1):%Y-%m}"
        closed = select(UchParkLeaseMonth.place_id).where(UchParkLeaseMonth.tenant_id == t, UchParkLeaseMonth.month == last)
        before = datetime.datetime.combine(month_start(day), datetime.time())
        await add("parking.manage", "leases", last, "contractor's month to close", "contractors' months to close", UchParkPlace, UchParkPlace.run_by == "CONTRACTOR", UchParkPlace.is_active.is_(True), UchParkPlace.created_at < before, UchParkPlace.id.notin_(closed))
    out: Dict[str, Any] = {"queues": sorted(queues, key=lambda q: -q["late"]), "today": {"received": await _paid_in(db, t, UchReceipt.receipt_date == day, *([] if ctx.can("money.view") else [UchReceipt.collected_by == ctx.username])),
                                                                                       "receipts": await _count(db, UchReceipt, UchReceipt.tenant_id == t, UchReceipt.status == "VALID", UchReceipt.receipt_date == day, *([] if ctx.can("money.view") else [UchReceipt.collected_by == ctx.username]))}}
    if ctx.can("money.view"):
        out["month"] = {"received": await _paid_in(db, t, UchReceipt.receipt_date >= month_start(day)), "billed": money(await db.scalar(select(func.sum(UchBill.current)).where(UchBill.tenant_id == t, UchBill.period_from <= day, UchBill.period_to >= month_start(day))) or 0),
                        "bills": await _count(db, UchBill, UchBill.tenant_id == t, UchBill.period_from <= day, UchBill.period_to >= month_start(day)), "accounts": await _count(db, UchUser, UchUser.tenant_id == t, UchUser.status == "ACTIVE", UchUser.cycle != "DAILY")}
        since = day - datetime.timedelta(days=29)
        got = {on: (n, money(v)) for on, n, v in (await db.execute(select(UchReceipt.receipt_date, func.count(), func.sum(UchReceipt.amount)).where(
            UchReceipt.tenant_id == t, UchReceipt.status == "VALID", UchReceipt.receipt_date >= since, UchReceipt.receipt_date <= day).group_by(UchReceipt.receipt_date))).all()}
        out["daily"] = [{"day": d, "receipts": got.get(d, (0, ZERO))[0], "received": got.get(d, (0, ZERO))[1]} for d in (since + datetime.timedelta(days=i) for i in range(30))]
    if ctx.can("bills.view") and ctx.can("home.view"):
        if late_accounts is None:
            late_accounts = await _overdue(db, ctx)
        out["overdue"] = {"accounts": len(late_accounts), "amount": money(sum((x["owed"] for x in late_accounts), ZERO)), "longestDays": max((x["days"] for x in late_accounts), default=0)}
    if ctx.can("parking.view"):
        out["parking"] = await parking_sums(db, t, month_start(day))
        inside, wards = await inside_now(db, t), await wards_of(db, t)
        out["places"] = [{"code": p.code, "name": p.name, "wardNumber": wards[p.ward_id].ward_number if p.ward_id in wards else None, "latitude": p.latitude, "longitude": p.longitude, "geometry": p.geometry, "runBy": p.run_by,
                          "bays": sum(p.bays.values()), "taken": sum(inside.get(p.id, {}).values()) if p.run_by == "CITY" else None}
                         for p in (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == t, UchParkPlace.is_active.is_(True)).order_by(UchParkPlace.name))).scalars().all()]
    if ctx.can("spaces.view"):
        out["coming"] = await _coming(db, t, now)
    if ctx.can("parking.contract") and not ctx.can("parking.view"):
        lots = (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == t, UchParkPlace.contractor_username == ctx.username).order_by(UchParkPlace.name))).scalars().all()
        sent = {p for p in (await db.execute(select(UchParkReturn.place_id).where(UchParkReturn.tenant_id == t, UchParkReturn.return_date == day - datetime.timedelta(days=1)))).scalars().all()}
        out["contractor"] = {"lots": [{"code": p.code, "name": p.name, "leaseNo": p.lease_no, "leaseTo": p.lease_to, "leaseMonth": p.lease_month, "sharePercent": p.share_percent, "sentYesterday": p.id in sent} for p in lots], "dues": await lease_dues(db, ctx)}
    return out


async def _coming(db: AsyncSession, tenant_id: str, now: datetime.datetime) -> List[Dict[str, Any]]:
    """Bookings and road events of the next fourteen days, with where each is."""
    end = now + datetime.timedelta(days=14)
    rows = [{"page": "bookings", "no": b.booking_no, "title": b.title, "place": s.name, "startsAt": b.starts_at, "endsAt": b.ends_at, "people": b.guests, "latitude": s.latitude, "longitude": s.longitude, "geometry": None} for b, s in (await db.execute(
        select(UchBooking, UchSpace).join(UchSpace, UchSpace.id == UchBooking.space_id).where(UchBooking.tenant_id == tenant_id, UchBooking.state == "BOOKED", UchBooking.pass_month.is_(None), UchBooking.starts_at < end, UchBooking.ends_at > now))).all()]
    rows += [{"page": "events", "no": e.event_no, "title": e.title, "place": e.place, "startsAt": e.starts_at, "endsAt": e.ends_at, "people": e.crowd, "latitude": None, "longitude": None, "geometry": e.geometry} for e in (await db.execute(
        select(UchRoadEvent).where(UchRoadEvent.tenant_id == tenant_id, UchRoadEvent.state == "PERMITTED", UchRoadEvent.starts_at < end, UchRoadEvent.ends_at > now))).scalars().all()]
    return sorted(rows, key=lambda r: r["startsAt"])[:12]


# ------------------------------------------------------------------------------------------------
# The report
# ------------------------------------------------------------------------------------------------

def _percent(part: Any, whole: Any) -> Optional[int]:
    return round(float(part) * 100 / float(whole)) if whole else None


@router.get("/report")
async def report(from_month: Optional[datetime.date] = Query(None, alias="fromMonth"), to_month: Optional[datetime.date] = Query(None, alias="toMonth"), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """The indicators of UCH-FR-022 for some months, by month and by ward. The default is this financial year so far, from the first month that has bills."""
    ctx.require("home.view")
    t, day = ctx.tenant_id, today()
    year = datetime.date(day.year if day.month >= 4 else day.year - 1, 4, 1)
    if from_month is None:
        begun = await db.scalar(select(func.min(UchBill.period_from)).where(UchBill.tenant_id == t, UchBill.period_from <= day))
        year = max(year, month_start(begun)) if begun else month_start(day)
    first, last = month_start(from_month or year), month_end(to_month or day)
    if last < first or len(months_between(first, last)) > 24:
        raise bad_request("Choose up to 24 months, the first before the last.")
    names, wards = await categories(db, t), await wards_of(db, t)
    group = {c.code: c.grp for c in names.values()}

    users = (await db.execute(select(UchUser.id, UchUser.source, UchUser.property_id, UchUser.category_code, UchUser.ward_id).where(UchUser.tenant_id == t, UchUser.status == "ACTIVE"))).all()
    bills = (await db.execute(select(UchBill.user_id, UchBill.ward_id, UchBill.period_from, UchBill.period_to, UchBill.current, UchBill.rebate).where(UchBill.tenant_id == t, UchBill.period_from <= last, UchBill.period_to >= first))).all()
    latest = min(last, day)
    billed_now = {b.user_id for b in bills if b.period_from <= latest <= b.period_to}
    homes = [u for u in users if group.get(u.category_code) == "HOME"]
    # a home is an active building with somebody living in it; it is reached when its own account has a bill for now
    lived_in = set((await db.execute(select(PtxFloor.property_id).join(PtxProperty, PtxProperty.id == PtxFloor.property_id).where(
        PtxFloor.tenant_id == t, PtxFloor.is_current.is_(True), PtxFloor.usage_code == "RESIDENTIAL", PtxProperty.status == "ACTIVE", PtxProperty.property_type == "BUILT"))).scalars().all())
    reached = {u.property_id for u in users if u.source == "PROPERTY" and u.id in billed_now} & lived_in

    paid = (await db.execute(select(UchLedger.ward_id, UchLedger.entry_date, UchLedger.ref_type, UchLedger.component, func.sum(UchLedger.amount)).where(
        UchLedger.tenant_id == t, UchLedger.txn_type == "PAYMENT", UchLedger.entry_date >= first, UchLedger.entry_date <= last).group_by(UchLedger.ward_id, UchLedger.entry_date, UchLedger.ref_type, UchLedger.component))).all()
    charged = (await db.execute(select(UchLedger.ward_id, UchLedger.entry_date, func.sum(UchLedger.amount)).where(
        UchLedger.tenant_id == t, UchLedger.txn_type.in_(["DEMAND", "PENALTY"]), UchLedger.ref_type == "USER", UchLedger.entry_date >= first, UchLedger.entry_date <= last).group_by(UchLedger.ward_id, UchLedger.entry_date))).all()
    opening = money(await db.scalar(select(func.sum(UchLedger.amount)).where(UchLedger.tenant_id == t, UchLedger.ref_type == "USER", UchLedger.bucket.notin_(["DEPOSIT", "ADVANCE"]), UchLedger.entry_date < first)) or 0)
    months, by_ward = {f"{m:%Y-%m}": {"month": f"{m:%Y-%m}", "text": f"{m:%b %Y}", "billed": ZERO, "received": ZERO} for m in months_between(first, last)}, defaultdict(lambda: {"billed": ZERO, "received": ZERO})
    kinds: Dict[str, Any] = defaultdict(lambda: ZERO)
    for w, on, amount in charged:
        months[f"{on:%Y-%m}"]["billed"] += money(amount)
        by_ward[w]["billed"] += money(amount)
    for w, on, ref_type, component, amount in paid:
        kinds["DEPOSIT" if component == "DEPOSIT" else "VENDING" if component == "VENDING_FEE" else "FINE" if component == "SPOT_FINE" else ref_type] -= money(amount)
        if ref_type == "USER":
            months[f"{on:%Y-%m}"]["received"] -= money(amount)
            by_ward[w]["received"] -= money(amount)
    billed, received = sum((m["billed"] for m in months.values()), ZERO), sum((m["received"] for m in months.values()), ZERO)

    accounts, serving = defaultdict(int), defaultdict(int)
    for u in homes:
        accounts[u.ward_id] += 1
        serving[u.ward_id] += u.id in billed_now
    missed = dict((await db.execute(select(UchMissedDay.ward_id, func.count(func.distinct(UchMissedDay.missed_on))).where(UchMissedDay.tenant_id == t, UchMissedDay.user_id.is_(None), UchMissedDay.missed_on >= first, UchMissedDay.missed_on <= last).group_by(UchMissedDay.ward_id))).all())

    waste = (await db.execute(select(UchWaste).join(UchUser, UchUser.id == UchWaste.user_id).where(UchWaste.tenant_id == t, UchUser.status == "ACTIVE", UchWaste.state != "NOT_BULK", or_(UchWaste.is_bulk.is_(True), UchWaste.state == "FOUND")))).scalars().all()
    registered = [w for w in waste if w.state == "REGISTERED"]
    fines = (await db.execute(select(UchFine.offence, UchFine.state, func.count(), func.sum(UchFine.amount)).where(UchFine.tenant_id == t, UchFine.issued_on >= first, UchFine.issued_on <= last, UchFine.state != "REMOVED").group_by(UchFine.offence, UchFine.state))).all()
    offences: Dict[str, Dict[str, Any]] = {}
    for offence, state, n, amount in fines:
        o = offences.setdefault(offence, {"offence": offence, "count": 0, "amount": ZERO, "paid": 0})
        o["count"], o["amount"], o["paid"] = o["count"] + n, o["amount"] + money(amount), o["paid"] + (n if state == "PAID" else 0)

    begin, end = datetime.datetime.combine(first, datetime.time()), datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time())
    stay = [u for u in users if group.get(u.category_code) == "STAY"]
    booked = (await db.execute(select(UchSpace.name, func.count(), func.sum(UchBooking.guests)).join(UchBooking, UchBooking.space_id == UchSpace.id).where(
        UchBooking.tenant_id == t, UchBooking.state.in_(["BOOKED", "CLOSED"]), UchBooking.starts_at >= begin, UchBooking.starts_at < end).group_by(UchSpace.name).order_by(func.count().desc(), UchSpace.name))).all()
    vending = {"charged": ZERO, "received": ZERO}
    for m in months_between(first, min(last, day)):
        x = await vending_sums(db, t, min(month_end(m), day))
        vending = {k: vending[k] + x[k] for k in vending}
    texts = {"USER": "Waste charges", "VENDING": "Street vending fees", "FINE": "Spot fines", "PICKUP": "Pickups", "BOOKING": "Parks, grounds and halls", "TICKET": "Parking tickets", "PASS": "Parking passes", "ACTION": "Parking fines and towing",
             "LEASE": "Parking contractors", "EVENT": "Road permits", "DEPOSIT": "Deposits held, to be given back"}
    return {
        "from": first, "to": last,
        "homes": {"inPropertyTax": len(lived_in), "accounts": len(homes), "billed": len(reached), "percent": _percent(len(reached), len(lived_in))},
        "money": {"arrears": opening, "billed": billed, "received": received, "efficiency": _percent(received, opening + billed), "left": opening + billed - received, "rebates": money(sum((b.rebate for b in bills if first <= b.period_from), ZERO))},
        "months": [{**m, "percent": _percent(m["received"], m["billed"])} for m in months.values()], "bySource": sorted([{"code": k, "name": texts.get(k, k), "amount": v} for k, v in kinds.items() if v], key=lambda x: -x["amount"]),
        "wards": [{"wardNumber": w.ward_number, "wardName": w.ward_name, "accounts": accounts[w.id], "billedHomes": serving[w.id], "missedDays": missed.get(w.id, 0), **by_ward[w.id], "percent": _percent(by_ward[w.id]["received"], by_ward[w.id]["billed"])} for w in wards.values()],
        "bulk": {"found": len(waste), "registered": len(registered), "comply": sum(1 for w in registered if w.complies), "fail": sum(1 for w in registered if w.complies is False), "notChecked": sum(1 for w in registered if w.complies is None),
                 "processing": sum(1 for w in registered if w.processing != "NONE"), "kgPerDay": sum((w.daily_kg for w in registered), ZERO)},
        "fines": {"count": sum(o["count"] for o in offences.values()), "amount": sum((o["amount"] for o in offences.values()), ZERO), "kinds": sorted(offences.values(), key=lambda o: -o["count"])},
        "stay": {"accounts": len(stay), "billed": sum(1 for u in stay if u.id in billed_now), "differences": await _count(db, UchMismatch, UchMismatch.tenant_id == t, UchMismatch.state == "OPEN")},
        "vending": vending, "bookings": {"count": sum(n for _, n, _ in booked), "places": [{"name": name, "count": n, "guests": int(guests or 0)} for name, n, guests in booked]},
        "parking": await parking_sums(db, t, first), "events": await event_sums(db, t, first),
    }


# ------------------------------------------------------------------------------------------------
# Lists for the forms
# ------------------------------------------------------------------------------------------------

@router.get("/options")
async def options(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """The city's own lists behind every form, and what this person may do."""
    from .common import PERMISSIONS
    t = ctx.tenant_id
    got = {key: await get_setting(db, t, key) for key in ("billing", "collect", "concessions", "disputes", "fines", "pickup", "spaces", "parking", "roads", "departments")}
    out = {
        "can": sorted(p for p in PERMISSIONS if ctx.can(p)), "username": ctx.username,
        "wards": [{"id": w.id, "number": w.ward_number, "name": w.ward_name} for w in (await wards_of(db, t)).values() if ctx.ward_ids is None or w.id in ctx.ward_ids],
        "categories": [{"code": c.code, "name": c.name_en, "nameTe": c.name_te, "grp": c.grp} for c in (await categories(db, t)).values() if c.is_active],
        "cycles": got["billing"]["cycles"], "collect": got["collect"], "concessionKinds": got["concessions"]["kinds"], "disputeKinds": got["disputes"]["kinds"], "offences": got["fines"]["kinds"], "pickupKinds": got["pickup"]["kinds"], "pickupLeadDays": got["pickup"]["leadDays"],
        "spaceKinds": got["spaces"]["kinds"], "purposes": got["spaces"]["purposes"], "policeOver": got["spaces"]["policeOver"], "bookLeadDays": got["spaces"]["leadDays"], "bookAheadDays": got["spaces"]["aheadDays"],
        "vehicles": got["parking"]["classes"], "parkingZones": got["parking"]["zones"], "parkingKinds": got["parking"]["kinds"], "parkingFines": got["parking"]["fines"], "eventKinds": got["roads"]["kinds"], "eventLeadDays": got["roads"]["leadDays"],
        "largeCrowd": got["roads"]["largeCrowd"], "committeeYears": got["roads"]["committeeYears"], "roadConditions": got["roads"]["conditions"], "departments": got["departments"],
    }
    if ctx.can("spaces.view") or ctx.is_citizen:
        out["spaces"] = [{"code": s.code, "name": s.name} for s in (await db.execute(select(UchSpace).where(UchSpace.tenant_id == t, UchSpace.is_active.is_(True)).order_by(UchSpace.name))).scalars().all()]
    return out


# ------------------------------------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------------------------------------

SETTING_TEXT = {
    "integrationLinks": ("Links with other modules", "Which registers this module reads"), "accountHeads": ("Account codes", "The code each kind of money is posted under; Finance maps them to its chart"),
    "categoryRules": ("What each unit and trade is billed as", "How a property's use or a licence's trade becomes a kind of user"), "bulk": ("Big generators", "The size from which somebody has to register, and how often they are checked"),
    "billing": ("Bills", "Days to pay, and how often bills go"), "missedRebate": ("Rebate for missed collection", "Days not collected before money is taken off"), "lateFee": ("Late fee", "Percent a month on what is overdue"),
    "combinedBill": ("One bill for the property", "Show these charges with property tax and water"), "chequeReturnCharge": ("Returned cheque", "Charge for a cheque the bank returns"), "gst": ("GST", "Rate for each kind of charge"),
    "collect": ("Ways to pay", "What is taken at the door, the counter and the parking lot"), "recovery": ("Reminders and notices", "When each goes, and the days to answer"), "concessions": ("Concessions", "Who gets one, how much and for how long"),
    "disputes": ("Disputes", "What can be disputed and the days to decide"), "fines": ("Spot fines", "What is fined, and how much the first, second and later times"), "pickup": ("Pickups", "What is fetched on request and its price"),
    "vending": ("Street vending fees", "By kind of vendor and zone"), "spaces": ("Bookings", "Kinds of place and purpose, days ahead, cancelling"), "parking": ("Parking", "Vehicles, zones, peak hours, fines and towing"),
    "roads": ("Road permits", "Fees, deposits, departments asked and conditions"), "departments": ("Departments", "Who does the work an event needs"), "orders": ("Work for each kind of event", "What each department is asked for"),
}
OPEN_MAPS = {"departments", "orders", "categoryRules"}  # the city adds its own keys to these


def _same_shape(like: Any, value: Any, at: str, free: bool = False) -> None:
    """A new value has to look like the one it replaces, so that nothing that reads it can fail."""
    def wrong(what: str) -> None:
        raise bad_request(f"{at}: {what}")
    if isinstance(like, bool):
        if not isinstance(value, bool):
            wrong("choose yes or no.")
    elif isinstance(like, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            wrong("give a number, 0 or more.")
        if "ercent" in at and value > 100:
            wrong("a percent is 100 at most.")
    elif isinstance(like, str):
        if not isinstance(value, str) or not value.strip():
            wrong("this cannot be empty.")
    elif isinstance(like, dict):
        if not isinstance(value, dict):
            wrong("this has the wrong form.")
        for key, sub in like.items():
            if key in value:
                _same_shape(sub, value[key], f"{at}, {key}", free)
            elif not free:
                wrong(f"{key} is missing.")
        for key in value:
            if key not in like and like:
                _same_shape(next(iter(like.values())), value[key], f"{at}, {key}", True) if free else None
    elif isinstance(like, list):
        if not isinstance(value, list):
            wrong("give a list.")
        if like and not value and not at.endswith(", peaks"):  # a city may have no busy hours
            wrong("the list cannot be empty.")
        codes = [x.get("code") for x in value if isinstance(x, dict) and "code" in x]
        if len(codes) != len(set(codes)):
            wrong("each code can be used once.")
        for i, x in enumerate(value):
            if like:
                shape = like[0]
                if isinstance(shape, dict) and isinstance(x, dict):  # rows of a list may leave out what the first row happens to have
                    if "code" in shape and not (x.get("code") and x.get("name")):
                        wrong(f"row {i + 1} needs a code and a name.")
                    known = {k: v for row in like for k, v in row.items()}
                    for k, v in x.items():
                        if k in known and v is not None:
                            _same_shape(known[k], v, f"{at}, row {i + 1}, {k}", free)
                else:
                    _same_shape(shape, x, f"{at}, row {i + 1}", free)


@router.get("/settings")
async def list_settings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("settings.view")
    word = (search or "").strip().lower()
    keys = [k for k in DEFAULT_SETTINGS if word in f"{k} {' '.join(SETTING_TEXT[k])}".lower()]
    rows = (await db.execute(select(UchSetting).where(UchSetting.tenant_id == ctx.tenant_id).order_by(UchSetting.effective_from.desc(), UchSetting.created_at.desc()))).scalars().all()
    past: Dict[str, List[UchSetting]] = defaultdict(list)
    for r in rows:
        past[r.key].append(r)
    items = [{"key": k, "name": SETTING_TEXT[k][0], "about": SETTING_TEXT[k][1], "value": await get_setting(db, ctx.tenant_id, k), "isDefault": not past[k],
              "versions": [{"value": loads(r.value_json, None), "effectiveFrom": r.effective_from, "reason": r.reason, "createdBy": r.created_by, "createdAt": r.created_at} for r in past[k][:10]]} for k in keys[skip:skip + limit]]
    return page(items, len(keys), skip, limit)


@router.put("/settings/{key}")
async def change_setting(key: str, p: SettingIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """A new version from a day; older ones are kept, so a past bill can still be explained."""
    ctx.require("settings.manage")
    if key not in DEFAULT_SETTINGS:
        raise not_found("This setting was not found.")
    start = p.effective_from or today()
    if start < today():
        raise bad_request("A setting changes from today or later.")
    _same_shape(DEFAULT_SETTINGS[key], p.value, SETTING_TEXT[key][0], key in OPEN_MAPS)
    old = await get_setting(db, ctx.tenant_id, key, start)
    if old == p.value:
        raise bad_request("Nothing was changed.")
    db.add(UchSetting(tenant_id=ctx.tenant_id, key=key, value_json=dumps(p.value), effective_from=start, reason=p.reason, created_by=ctx.username))
    audit(db, ctx, "SETTING_CHANGED", "setting", key, old, {"value": p.value, "effectiveFrom": start, "reason": p.reason})
    await db.commit()
    return {"message": f"{SETTING_TEXT[key][0]} saved, from {day_text(start)}."}


# ------------------------------------------------------------------------------------------------
# Every night
# ------------------------------------------------------------------------------------------------

async def daily(db: AsyncSession, ctx: UchContext) -> Dict[str, Any]:
    """Accounts brought up to date with the registers, reminders sent, and whatever ran out of time closed. Notices after the first are an officer's to send."""
    out: Dict[str, Any] = {"asOf": today(), "accounts": await sync_users(db, ctx)}
    await db.commit()
    out["finesAdded"] = await move_unpaid_fines(db, ctx)
    out["concessionsEnded"] = await end_old_concessions(db, ctx)
    out["disputesRaised"] = await climb(db, ctx)
    out["bookingsLapsed"] = await release_unpaid(db, ctx)
    out["permitsLapsed"] = await lapse_events(db, ctx)
    await db.commit()
    first = ((await get_setting(db, ctx.tenant_id, "recovery"))["steps"] or [{}])[0].get("code")
    out["reminders"] = await send_notices(db, ctx, [x for x in await _overdue(db, ctx) if x["ready"] and x["step"]["code"] == first])
    audit(db, ctx, "DAILY_JOBS_RUN", "job", None, None, out)
    await db.commit()
    return out


@router.post("/jobs/daily")
async def run_daily(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("recovery.manage")
    return await daily(db, ctx)
