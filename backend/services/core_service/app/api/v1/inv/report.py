"""The report (SRS INV-FR-017): what the stock is worth, what ran out, what does not move, how requests were met, buying by route, fuel, checks and disposal, for some months."""
import datetime
from collections import defaultdict
from decimal import Decimal
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, add_months, fuel_more, fuel_use, money, qty
from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, local_day, today
from app.db.inv_buy_models import InvOrder, InvReceipt
from app.db.inv_care_models import InvCount, InvCountLine, InvDisposal, InvDisposalLine, InvFuelFill, InvVehicle
from app.db.inv_models import InvItem, InvMove, InvRequest, InvRequestLine
from app.db.session import get_read_db

from .common import InvContext, departments, get_setting, inv_context, named, stores_of
from .counts import due_items
from .disposal import WAYS
from .finance import agreement
from .fuel import used_by
from .items import USED, idle_sql, rows_of, store_value
from .ledger import check
from .orders import late_sql
from .purchase import rule_of

router = APIRouter()
MOST_MONTHS = 24
INSIDE = ("SENT", "ARRIVED", "SHELF", "LOCK")  # these move stock about; the city holds as much as before


def percent(part: Any, whole: Any) -> Optional[int]:
    return round(Decimal(part) * 100 / Decimal(whole)) if whole else None


def days_without(steps: Sequence[Tuple[datetime.date, Decimal]], first: datetime.date, last: datetime.date) -> int:
    """Days from first to last on which the day ended with none. `steps`: what came or went on each day, in order; days before the first of them do not count."""
    held, out, since = NIL, 0, None
    for on, much in steps:
        if since is not None and on > since:
            out += max((min(on, last + datetime.timedelta(days=1)) - max(since, first)).days, 0)
        held = qty(held + much)
        since = on if held <= 0 else None
    if since is not None:
        out += max((last - max(since, first)).days + 1, 0)
    return out


async def _stock(db: AsyncSession, ctx: InvContext, first: datetime.date, last: datetime.date, months: List[datetime.date]) -> Dict[str, Any]:
    """Worth now and at the end of each month, what was bought and given, what ran out and what does not move."""
    t, M, I = ctx.tenant_id, InvMove, InvItem
    items = {i.id: i for i in (await db.execute(select(I).where(I.tenant_id == t))).scalars().all()}
    moves = (await db.execute(select(M.item_id, M.moved_on, M.kind, M.department, func.sum(M.quantity), func.sum(M.value)).where(M.tenant_id == t, M.kind.not_in(INSIDE), M.moved_on <= last)
                              .group_by(M.item_id, M.moved_on, M.kind, M.department).order_by(M.moved_on))).all()
    change: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    bought: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    given: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_department: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    steps: Dict[str, Dict[datetime.date, Decimal]] = defaultdict(lambda: defaultdict(lambda: NIL))
    before = ZERO
    for item_id, on, kind, department, n, value in moves:
        steps[item_id][on] += qty(n)
        if on < first:
            before += money(value)
            continue
        month = f"{on:%Y-%m}"
        change[month] += money(value)
        if kind == "RECEIPT":
            bought[month] += money(value)
        elif kind in USED:
            given[month] -= money(value)
            by_department[department or ""] -= money(value)
    rows, worth = [], before
    for m in months:
        key = f"{m:%Y-%m}"
        worth += change[key]
        rows.append({"month": key, "text": f"{m:%b %Y}", "bought": bought[key], "given": given[key], "worth": worth})

    kinds, stores, deps = await get_setting(db, t, "categories"), await stores_of(db, t), {d["code"]: d["name"] for d in await departments(db, ctx)}
    by_kind: Dict[str, List[Any]] = defaultdict(lambda: [ZERO, 0])
    for i in items.values():
        if i.held_qty > 0:
            by_kind[i.category][0] += money(i.held_value)
            by_kind[i.category][1] += 1
    lying = await store_value(db, t)
    now = {r["code"]: r for r in await rows_of(db, ctx, [i for i in items.values() if i.is_active and (i.min_qty or i.reorder_qty)])}
    out = []
    for i in items.values():
        if i.code not in now:
            continue
        # None: it has never been in stock, so there are no days to count
        gone = days_without(sorted(steps[i.id].items()), first, last) if i.id in steps else None
        if gone or now[i.code]["standing"] == "OUT":
            out.append({"code": i.code, "name": i.name, "need": i.need, "days": gone, "outNow": now[i.code]["standing"] == "OUT", "onOrder": now[i.code]["onOrder"], "unit": i.unit})
    after = (await get_setting(db, t, "days"))["slowAfter"]
    slow = (await db.execute(select(I).where(I.tenant_id == t, I.is_active.is_(True), idle_sql(today() - datetime.timedelta(days=after))).order_by(I.held_value.desc(), I.name))).scalars().all()
    given_last = dict((await db.execute(select(M.item_id, func.max(M.moved_on)).where(M.item_id.in_([i.id for i in slow] or [""]), M.kind == "ISSUE").group_by(M.item_id))).all())
    total = sum((money(i.held_value) for i in items.values()), ZERO)
    return {
        "months": rows,
        "value": {"now": total, "items": sum(1 for i in items.values() if i.held_qty > 0), "atStart": before, "given": sum(given.values(), ZERO), "bought": sum(bought.values(), ZERO),
                  "byKind": sorted(({"code": k, "name": (named(kinds, k) or {}).get("name") or k, "value": v, "items": n} for k, (v, n) in by_kind.items()), key=lambda x: -x["value"]),
                  "byStore": sorted(({"code": stores[s].code if s else "", "name": stores[s].name if s else "On the way between stores", "value": v} for s, v in lying.items() if v), key=lambda x: -x["value"]),
                  "byDepartment": sorted(({"code": k, "name": deps.get(k) or k or "Not said", "value": v} for k, v in by_department.items() if v), key=lambda x: -x["value"])},
        "out": {"now": sum(1 for x in out if x["outNow"]), "vitalNow": sum(1 for x in out if x["outNow"] and x["need"] == "V"), "ranOut": sum(1 for x in out if x["days"]), "watched": len(now),
                "items": sorted(out, key=lambda x: (not x["outNow"], "VED".find(x["need"]), -(x["days"] or 0), x["name"]))[:10]},
        "slow": {"after": after, "count": len(slow), "value": sum((money(i.held_value) for i in slow), ZERO),
                 "items": [{"code": i.code, "name": i.name, "held": i.held_qty, "unit": i.unit, "value": i.held_value, "lastGiven": given_last.get(i.id)} for i in slow[:6]]},
    }


async def _requests(db: AsyncSession, ctx: InvContext, begin: datetime.datetime, end: datetime.datetime) -> Dict[str, Any]:
    """Of what was asked for in these months: how much was given, in how many days, and by the day it was needed."""
    R, L, day = InvRequest, InvRequestLine, today()
    rows = (await db.execute(select(R).where(R.tenant_id == ctx.tenant_id, R.asked_at >= begin, R.asked_at < end))).scalars().all()
    names = {d["code"]: d["name"] for d in await departments(db, ctx)}
    lines = dict((i, (n, full)) for i, n, full in (await db.execute(select(L.request_id, func.count(L.id), func.sum(case((L.given >= L.asked, 1), else_=0))).join(R, R.id == L.request_id).where(
        R.tenant_id == ctx.tenant_id, R.asked_at >= begin, R.asked_at < end, R.state == "GIVEN").group_by(L.request_id))).all())
    by: Dict[str, Dict[str, int]] = defaultdict(lambda: {"asked": 0, "given": 0, "inTime": 0, "late": 0, "waiting": 0})
    took: List[int] = []
    for r in rows:
        b = by[r.department]
        b["asked"] += 1
        if r.state == "GIVEN":
            closed = local_day(r.closed_at)
            took.append((closed - local_day(r.asked_at)).days)
            b["given"] += 1
            b["inTime" if closed <= r.needed_by else "late"] += 1
        elif r.state not in ("REFUSED", "CANCELLED"):
            b["waiting"] += 1
            b["late"] += r.needed_by < day
    s = {k: sum(b[k] for b in by.values()) for k in ("asked", "given", "inTime", "late", "waiting")}
    return {**s, "refused": sum(r.state == "REFUSED" for r in rows), "inTimePercent": percent(s["inTime"], s["inTime"] + s["late"]), "days": median(took) if took else None,
            "fullPercent": percent(sum(f for _, f in lines.values()), sum(n for n, _ in lines.values())),
            "departments": sorted(({"code": k, "name": names.get(k, k), **b, "percent": percent(b["inTime"], b["inTime"] + b["late"])} for k, b in by.items()), key=lambda x: (x["percent"] if x["percent"] is not None else 101, x["name"]))}


async def _buying(db: AsyncSession, ctx: InvContext, first: datetime.date, last: datetime.date) -> Dict[str, Any]:
    t, O, R = ctx.tenant_id, InvOrder, InvReceipt
    rules = (await get_setting(db, t, "buying"))["rules"]
    routes, gem, total, orders = [], ZERO, ZERO, 0
    for route, n, value in (await db.execute(select(O.route, func.count(O.id), func.sum(O.amount)).where(O.tenant_id == t, O.ordered_on >= first, O.ordered_on <= last, O.state != "CANCELLED").group_by(O.route))).all():
        rule = rule_of(rules, route)
        routes.append({"code": route, "name": rule["name"], "gem": bool(rule.get("gem")), "orders": n, "value": money(value)})
        total, orders = total + money(value), orders + n
        gem += money(value) if rule.get("gem") else ZERO
    came, late, penalty = (await db.execute(select(func.count(R.id), func.sum(case((R.late_days > 0, 1), else_=0)), func.sum(R.penalty)).where(
        R.tenant_id == t, R.state == "INSPECTED", R.came_on >= first, R.came_on <= last))).one()
    return {"orders": orders, "value": total, "gemValue": gem, "gemPercent": percent(gem, total), "routes": sorted(routes, key=lambda x: -x["value"]), "deliveries": came or 0, "lateDeliveries": int(late or 0),
            "onTimePercent": percent((came or 0) - int(late or 0), came), "penalty": money(penalty or 0), "lateNow": await db.scalar(select(func.count(O.id)).where(O.tenant_id == t, late_sql())) or 0}


async def _fuel(db: AsyncSession, ctx: InvContext, first: datetime.date, last: datetime.date) -> Dict[str, Any]:
    t, V, F = ctx.tenant_id, InvVehicle, InvFuelFill
    use = await used_by(db, t, first, last)
    marked = dict((await db.execute(select(F.vehicle_id, func.count(F.id)).where(F.tenant_id == t, F.state == "ODD").group_by(F.vehicle_id))).all())
    vehicles, extra = [], Decimal(0)
    for v in (await db.execute(select(V).where(V.tenant_id == t, V.id.in_(list(use) or [""])))).scalars().all():
        u = use[v.id]
        more = fuel_more(v.meter, u["run"], u["burnt"], v.normal)
        if more and more > 0:
            extra += u["burnt"] - u["burnt"] / (1 + more / 100)
        vehicles.append({"regNo": v.reg_no, "name": v.name, "meter": v.meter, "normal": v.normal, "perLitre": fuel_use(v.meter, u["run"], u["burnt"]), "offPercent": more, "litres": u["litres"], "amount": u["amount"], "odd": marked.get(v.id, 0)})
    looked = await db.scalar(select(func.count(F.id)).where(F.tenant_id == t, F.state == "LOOKED", F.filled_on >= first, F.filled_on <= last)) or 0
    return {"litres": qty(sum((u["litres"] for u in use.values()), NIL)), "amount": sum((u["amount"] for u in use.values()), ZERO), "extraLitres": qty(extra), "toLookInto": sum(marked.values()), "lookedInto": looked,
            "offBy": (await get_setting(db, t, "fuel"))["offByPercent"], "vehicles": sorted(vehicles, key=lambda x: (x["offPercent"] is None, -(x["offPercent"] or 0), x["regNo"]))}


async def _checks(db: AsyncSession, ctx: InvContext, begin: datetime.datetime, end: datetime.datetime) -> Dict[str, Any]:
    """The yearly check of each store, and how far the counts of these months agreed with the books."""
    t, C, X, day = ctx.tenant_id, InvCount, InvCountLine, today()
    year = datetime.date(day.year if day.month >= 4 else day.year - 1, 4, 1)
    done = {s: local_day(at) for s, at in (await db.execute(select(C.store_id, func.max(C.handed_in_at)).where(C.tenant_id == t, C.kind == "YEARLY", C.state == "DONE").group_by(C.store_id))).all()}
    due = await due_items(db, ctx)
    lines, differ, value = (await db.execute(select(func.count(X.id), func.sum(case((X.difference != 0, 1), else_=0)), func.sum(X.est_value)).join(C, C.id == X.count_id).where(
        C.tenant_id == t, C.handed_in_at >= begin, C.handed_in_at < end, C.state.in_(("COUNTED", "SETTLING", "DONE")), X.counted.is_not(None)))).one()
    stores = [{"code": s.code, "name": s.name, "yearlyOn": done.get(s.id), "thisYear": bool(done.get(s.id) and done[s.id] >= year), "due": len(due.get(s.id, []))} for s in (await stores_of(db, t)).values() if s.is_active]
    return {"stores": sorted(stores, key=lambda s: (s["thisYear"], s["name"])), "checked": sum(s["thisYear"] for s in stores), "lines": lines or 0, "differ": int(differ or 0),
            "agreePercent": percent((lines or 0) - int(differ or 0), lines), "difference": money(value or 0), "open": await db.scalar(select(func.count(C.id)).where(C.tenant_id == t, C.state.in_(("OPEN", "COUNTED", "SETTLING")))) or 0,
            "late": await db.scalar(select(func.count(C.id)).where(C.tenant_id == t, C.state == "OPEN", C.due_on < day)) or 0}


async def _disposal(db: AsyncSession, ctx: InvContext, first: datetime.date, last: datetime.date) -> Dict[str, Any]:
    t, D, L = ctx.tenant_id, InvDisposal, InvDisposalLine
    rows = (await db.execute(select(D.way, func.count(func.distinct(D.id)), func.sum(L.sold_for), func.sum(func.coalesce(L.cost, L.book_value))).join(L, L.disposal_id == D.id).where(
        D.tenant_id == t, D.state == "DONE", D.left_on >= first, D.left_on <= last).group_by(D.way))).all()
    ways = [{"code": w, "name": WAYS[w], "count": n, "earned": money(e or 0), "worth": money(b or 0)} for w, n, e, b in rows]
    waiting = {s: n for s, n in (await db.execute(select(D.state, func.count(D.id)).where(D.tenant_id == t, D.state.in_(("ASKED", "APPROVED", "SOLD"))).group_by(D.state))).all()}
    return {"count": sum(w["count"] for w in ways), "earned": sum((w["earned"] for w in ways), ZERO), "worth": sum((w["worth"] for w in ways), ZERO), "ways": sorted(ways, key=lambda w: -w["earned"]),
            "beforeBoard": waiting.get("ASKED", 0), "toSell": waiting.get("APPROVED", 0), "toLeave": waiting.get("SOLD", 0)}


@router.get("/report")
async def report(from_month: Optional[datetime.date] = Query(None, alias="fromMonth"), to_month: Optional[datetime.date] = Query(None, alias="toMonth"), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """The default is this financial year so far, from the first month the stores have anything recorded."""
    ctx.require("report.view")
    ctx.require("value.view")
    day = today()
    if from_month is None:
        begun = await db.scalar(select(func.min(InvMove.moved_on)).where(InvMove.tenant_id == ctx.tenant_id))
        from_month = min(max(datetime.date(day.year if day.month >= 4 else day.year - 1, 4, 1), begun or day), to_month or day)
    first, last = from_month.replace(day=1), min(add_months((to_month or day).replace(day=1), 1) - datetime.timedelta(days=1), day)
    if first > day:
        raise bad_request("Choose months up to this one.")
    months, at = [], first
    while at <= last and len(months) <= MOST_MONTHS:
        months.append(at)
        at = add_months(at, 1)
    if not months or len(months) > MOST_MONTHS:
        raise bad_request(f"Choose up to {MOST_MONTHS} months, the first before the last.")
    midnight = datetime.time()
    begin, end = datetime.datetime.combine(first, midnight) - BUSINESS_UTC_OFFSET, datetime.datetime.combine(last + datetime.timedelta(days=1), midnight) - BUSINESS_UTC_OFFSET
    return {"from": first, "to": last, **await _stock(db, ctx, first, last, months), "requests": await _requests(db, ctx, begin, end), "buying": await _buying(db, ctx, first, last), "fuel": await _fuel(db, ctx, first, last),
            "checks": await _checks(db, ctx, begin, end), "disposal": await _disposal(db, ctx, first, last), "wrong": await check(db, ctx.tenant_id),
            "finance": await agreement(db, ctx)}
