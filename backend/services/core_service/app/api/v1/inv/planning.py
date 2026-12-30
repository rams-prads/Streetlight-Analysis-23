"""When to buy, how much, and the year's buying plan by department and budget head (SRS INV-FR-003)."""
import datetime
from collections import defaultdict
from decimal import ROUND_UP, Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, abc, lasts_days, levels, money, qty, qty_text, with_gst
from app.core.module_kit import bad_request, conflict, counted, not_found, page, today, utcnow
from app.db.inv_buy_models import InvOrder, InvOrderLine, InvPlan, InvPlanLine, InvPurchase, InvPurchaseLine, InvReceipt, InvReceiptLine
from app.db.inv_models import InvItem, InvMove, InvRequest, InvRequestLine
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import DecideIn, LevelsIn, PlanIn, PlanLineIn

from .common import ADMIN, COMMISSIONER, InvContext, audit, departments, forbidden, get_setting, history, inv_context, items_of, named, note, people
from .finance import accounts_for, budget_on, fund_and_function, is_on
from .items import USED, on_order, standing, unit_cost, use_a_day
from .ledger import free_total, lock_items, numbered
from .suppliers import contracts_for

router = APIRouter()
IN_HAND = ("DRAFT", "ASKED", "APPROVED")  # purchases that have not become an order yet
WHOLE = Decimal(1)


async def active_items(db: AsyncSession, tenant_id: str, search: Optional[str] = None) -> List[InvItem]:
    rows = (await db.execute(select(InvItem).where(InvItem.tenant_id == tenant_id, InvItem.is_active.is_(True)).order_by(InvItem.name, InvItem.code))).scalars().all()
    word = (search or "").strip().lower()
    return [i for i in rows if word in f"{i.code} {i.name} {i.gem_category or ''}".lower()] if word else list(rows)


async def being_bought(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, Decimal]:
    """What purchases still being prepared or approved ask for."""
    P, X = InvPurchase, InvPurchaseLine
    rows = (await db.execute(select(X.item_id, func.sum(X.quantity)).join(P, P.id == X.purchase_id).where(P.tenant_id == tenant_id, P.state.in_(IN_HAND), X.item_id.in_(list(ids) or [""])).group_by(X.item_id))).all()
    return {i: qty(n) for i, n in rows}


async def waiting_for(db: AsyncSession, tenant_id: str) -> Dict[str, Tuple[Decimal, int]]:
    """item -> how much approved requests wait for, and how many of them."""
    R, X = InvRequest, InvRequestLine
    rows = (await db.execute(select(X.item_id, func.sum(X.to_buy), func.count(func.distinct(R.id))).join(R, R.id == X.request_id)
                             .where(R.tenant_id == tenant_id, R.state.in_(("WAITING", "PART")), X.to_buy > 0).group_by(X.item_id))).all()
    return {i: (qty(n), c) for i, n, c in rows}


@router.get("/to-buy")
async def to_buy(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What requests wait for, and what has come down to its reorder level, less what is on its way. Requests that wait come first, then vital items."""
    ctx.require("buy.view")
    items = await active_items(db, ctx.tenant_id, search)
    ids = [i.id for i in items]
    free, coming, asked, waits = await free_total(db, ctx.tenant_id, ids), await on_order(db, ctx.tenant_id, ids), await being_bought(db, ctx.tenant_id, ids), await waiting_for(db, ctx.tenant_id)
    found, tools = [], await numbered(db, ctx.tenant_id, ids)
    for i in items:
        there = free[i.id] + tools.get(i.id, NIL) + coming.get(i.id, NIL) + asked.get(i.id, NIL) - waits.get(i.id, (NIL, 0))[0]
        low = bool(i.reorder_qty) and there <= i.reorder_qty
        need = max(i.max_qty or i.reorder_qty, i.reorder_qty) - there if low else -there
        if need > 0:
            found.append((i, need.quantize(WHOLE, rounding=ROUND_UP) if low else need))
    found.sort(key=lambda r: (r[0].id not in waits, "VED".index(r[0].need), free[r[0].id] / r[0].reorder_qty if r[0].reorder_qty else 0, r[0].name))
    shown = found[skip:skip + limit]
    agreed, rate = await contracts_for(db, ctx.tenant_id, [i.id for i, _ in shown]), await use_a_day(db, ctx.tenant_id, [i for i, _ in shown])
    out, total = [], ZERO
    for i, need in shown:
        c, v = agreed.get(i.id, [(None, None)])[0]
        price = with_gst(c.rate, c.gst_percent, 1) if c else money(i.rate) or unit_cost(i)
        out.append({"code": i.code, "name": i.name, "unit": i.unit, "category": i.category, "need": i.need, "free": free[i.id], "onOrder": coming.get(i.id, NIL), "beingBought": asked.get(i.id, NIL),
                    "waiting": waits.get(i.id, (NIL, 0))[0], "requests": waits.get(i.id, (NIL, 0))[1], "reorderQty": i.reorder_qty, "maxQty": i.max_qty, "standing": standing(i, free[i.id] + tools.get(i.id, NIL), coming.get(i.id, NIL)),
                    "lastsDays": lasts_days(free[i.id], rate[i.id]), "suggested": qty(need), "price": price, "value": money(price * need), "onGem": bool(i.gem_category),
                    "contract": {"contractNo": c.contract_no, "vendorName": v.name, "validTo": c.valid_to} if c else None})
    for i, need in found:
        total += money((money(i.rate) or unit_cost(i)) * need)
    return {**page(out, len(found), skip, limit), "value": total, "waitingItems": sum(1 for i, _ in found if i.id in waits)}


# ------------------------------------------------------------------------------------------------
# Levels
# ------------------------------------------------------------------------------------------------

async def real_lead(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, int]:
    """Days from order to delivery, the average of the last five."""
    O, R, X = InvOrder, InvReceipt, InvReceiptLine
    days: Dict[str, List[int]] = defaultdict(list)
    for item, ordered, came in (await db.execute(select(X.item_id, O.ordered_on, R.came_on).join(R, R.id == X.receipt_id).join(O, O.id == R.order_id)
                                                 .where(X.tenant_id == tenant_id, X.item_id.in_(list(ids) or [""]), R.state == "INSPECTED").order_by(R.came_on.desc()))).all():
        if len(days[item]) < 5:
            days[item].append((came - ordered).days)
    return {i: -(-sum(n) // len(n)) for i, n in days.items()}


async def worked_out(db: AsyncSession, ctx: InvContext, items: Sequence[InvItem]) -> List[Dict[str, Any]]:
    t, ids = ctx.tenant_id, [i.id for i in items]
    rule, cut = await get_setting(db, t, "days"), await get_setting(db, t, "abc")
    rate, lead = await use_a_day(db, t, items), await real_lead(db, t, ids)
    spent = dict((await db.execute(select(InvMove.item_id, -func.sum(InvMove.value)).where(InvMove.tenant_id == t, InvMove.kind.in_(USED), InvMove.moved_on >= today() - datetime.timedelta(days=365)).group_by(InvMove.item_id))).all())
    everything = (await db.execute(select(InvItem.id).where(InvItem.tenant_id == t, InvItem.is_active.is_(True)))).scalars().all()
    rank = abc({i: max(money(spent.get(i, 0)), ZERO) for i in everything}, cut["a"], cut["b"])
    out = []
    for i in items:
        days = lead.get(i.id, i.lead_days)
        new = levels(rate[i.id], days, rule["safetyVital"] if i.need == "V" else rule["safety"], rule["orderCovers"])
        now = {"min": qty(i.min_qty), "reorder": qty(i.reorder_qty), "max": qty(i.max_qty)}
        # a tenth more or less is not worth changing
        far = rate[i.id] > 0 and any(abs(new[k] - now[k]) > max(now[k] / 10, Decimal(1)) for k in new)
        out.append({"code": i.code, "name": i.name, "unit": i.unit, "need": i.need, "rank": rank.get(i.id, "C"), "spent": max(money(spent.get(i.id, 0)), ZERO), "aMonth": qty(rate[i.id] * 30), "leadDays": days,
                    "leadIsReal": i.id in lead, "now": now, "new": new if rate[i.id] > 0 else None, "change": far, "levelsOn": i.levels_on})
    return out


@router.get("/levels")
async def list_levels(search: Optional[str] = Query(None), view: str = Query("change"), rank: Optional[str] = Query(None), need: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """The levels as they are, and as the use of the item and its delivery time say they should be; with its rank by money and by need."""
    ctx.require("buy.view")
    rows = await worked_out(db, ctx, await active_items(db, ctx.tenant_id, search))
    grid = {f"{a}{v}": sum(1 for r in rows if (r["rank"], r["need"]) == (a, v)) for a in "ABC" for v in "VED"}
    counts = {"change": sum(1 for r in rows if r["change"]), "all": len(rows)}
    rows = [r for r in rows if (view != "change" or r["change"]) and (not rank or r["rank"] == rank.upper()) and (not need or r["need"] == need.upper())]
    rows.sort(key=lambda r: ("ABC".index(r["rank"]), "VED".index(r["need"]), -r["spent"], r["name"]))
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "counts": counts, "grid": grid, "rules": {k: (await get_setting(db, ctx.tenant_id, "days"))[k] for k in ("useLooksBack", "safety", "safetyVital", "orderCovers")}}


async def set_levels(db: AsyncSession, ctx: InvContext, p: LevelsIn) -> int:
    codes = {x.item.strip().upper(): x for x in p.levels}
    ids = dict((await db.execute(select(InvItem.code, InvItem.id).where(InvItem.tenant_id == ctx.tenant_id, InvItem.code.in_(codes)))).all())
    if set(ids) != set(codes):
        raise bad_request(f"Item {sorted(set(codes) - set(ids))[0]} was not found.")
    for item in (await lock_items(db, ctx, ids.values())).values():
        x = codes[item.code]
        old = {"min": item.min_qty, "reorder": item.reorder_qty, "max": item.max_qty}
        item.min_qty, item.reorder_qty, item.max_qty, item.levels_on = qty(x.min_qty), qty(x.reorder_qty), qty(x.max_qty), today()
        audit(db, ctx, "LEVELS_SET", "item", item.code, old, {"min": x.min_qty, "reorder": x.reorder_qty, "max": x.max_qty})
        note(db, ctx, "ITEM", item.code, "Levels set from use and delivery time")
    await db.flush()
    return len(codes)


@router.post("/levels")
async def change_levels(p: LevelsIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("items.manage")
    n = await set_levels(db, ctx, p)
    await db.commit()
    return {"message": f"Levels set for {counted(n, 'item')}."}


# ------------------------------------------------------------------------------------------------
# The year's plan
# ------------------------------------------------------------------------------------------------

def year_code(day: datetime.date) -> str:
    y = day.year if day.month >= 4 else day.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def year_days(code: str) -> Tuple[datetime.date, datetime.date]:
    y = int(code[:4])
    if int(code[5:]) != (y + 1) % 100:
        raise bad_request("Give the year as 2026-27.")
    return datetime.date(y, 4, 1), datetime.date(y + 1, 3, 31)


async def load_plan(db: AsyncSession, ctx: InvContext, year: str, lock: bool = False) -> InvPlan:
    stmt = select(InvPlan).where(InvPlan.tenant_id == ctx.tenant_id, InvPlan.year == year)
    row = await db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise not_found(f"There is no buying plan for {year} yet.")
    return row


async def make_plan(db: AsyncSession, ctx: InvContext, p: PlanIn) -> InvPlan:
    """A year's need of each item for each department, at the rate it is used now."""
    if year_days(p.year)[1] < today():
        raise bad_request("That year is over.")
    t = ctx.tenant_id
    plan = await db.scalar(select(InvPlan).where(InvPlan.tenant_id == t, InvPlan.year == p.year).with_for_update())
    if plan is not None and plan.state != "DRAFT":
        raise conflict(f"The plan for {p.year} is {'approved' if plan.state == 'APPROVED' else 'waiting for approval'} already.")
    if plan is None:
        plan = InvPlan(tenant_id=t, year=p.year, made_by=ctx.username)
        db.add(plan)
        await db.flush()
    plan.growth_percent, plan.made_by, plan.made_at = p.growth_percent, ctx.username, utcnow()
    await db.execute(delete(InvPlanLine).where(InvPlanLine.plan_id == plan.id))
    since, M = today() - datetime.timedelta(days=364), InvMove
    first = await db.scalar(select(func.min(M.moved_on)).where(M.tenant_id == t)) or today()
    days = max(min((today() - first).days + 1, 365), 30)
    items = {i.id: i for i in await active_items(db, t)}
    known = {x["code"]: x for x in await departments(db, ctx)}
    n = 0
    for item_id, department, used in (await db.execute(select(M.item_id, M.department, -func.sum(M.quantity)).where(M.tenant_id == t, M.kind.in_(USED), M.moved_on >= since).group_by(M.item_id, M.department))).all():
        if item_id not in items or department not in known or used <= 0:
            continue
        item, a_year = items[item_id], Decimal(used) * 365 / days
        _, use = await accounts_for(db, ctx, item.category)
        wanted = (a_year * (100 + p.growth_percent) / 100).quantize(WHOLE, rounding=ROUND_UP)
        db.add(InvPlanLine(tenant_id=t, plan_id=plan.id, department=department, item_id=item_id, used=qty(a_year.quantize(WHOLE, rounding=ROUND_UP)), quantity=qty(wanted), rate=money(item.rate) or unit_cost(item),
                           head_code=use.code if use else None, function_code=known[department].get("function") or None))
        n += 1
    if not n:
        raise bad_request("Nothing has been given out yet, so there is no use to plan from. Add the items by hand once the stores have run for a while.")
    audit(db, ctx, "PLAN_MADE", "plan", p.year, None, {"items": n, "growth": p.growth_percent})
    note(db, ctx, "PLAN", p.year, f"Worked out from {counted(days, 'day')} of use" + (f", with {qty_text(p.growth_percent)}% more" if p.growth_percent > 0 else f", with {-p.growth_percent:g}% less" if p.growth_percent < 0 else ""))
    await db.flush()
    return plan


async def ordered_in(db: AsyncSession, tenant_id: str, year: str) -> Dict[str, Tuple[Decimal, Decimal]]:
    """item -> quantity and value ordered in a year."""
    a, b = year_days(year)
    O, X = InvOrder, InvOrderLine
    rows = (await db.execute(select(X.item_id, func.sum(X.quantity), func.sum(X.amount)).join(O, O.id == X.order_id).where(O.tenant_id == tenant_id, O.state != "CANCELLED", O.ordered_on >= a, O.ordered_on <= b)
                             .group_by(X.item_id))).all()
    return {i: (qty(n), money(v)) for i, n, v in rows}


def may_decide_plan(ctx: InvContext, plan: InvPlan) -> bool:
    return plan.state == "SENT" and plan.made_by != ctx.username and bool(ctx.roles & (COMMISSIONER | ADMIN))


@router.get("/plans")
async def list_plans(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    stmt = select(InvPlan).where(InvPlan.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(InvPlan.year.ilike(f"%{search.strip()}%"))
    rows = (await db.execute(stmt.order_by(InvPlan.year.desc()))).scalars().all()
    worth = dict((await db.execute(select(InvPlanLine.plan_id, func.sum(InvPlanLine.quantity * InvPlanLine.rate)).where(InvPlanLine.tenant_id == ctx.tenant_id).group_by(InvPlanLine.plan_id))).all())
    now = year_code(today())
    ahead = f"{int(now[:4]) + 1}-{(int(now[:4]) + 2) % 100:02d}"
    return {**page([{"year": p.year, "state": p.state, "value": money(worth.get(p.id, 0))} for p in rows[skip:skip + limit]], len(rows), skip, limit), "years": [now, ahead]}


@router.post("/plans", status_code=201)
async def start_plan(p: PlanIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    plan = await make_plan(db, ctx, p)
    await db.commit()
    return {"year": plan.year, "message": f"The plan for {plan.year} is worked out from what was used. Check the quantities, then send it for approval."}


@router.get("/plans/{year}")
async def get_plan(year: str, search: Optional[str] = Query(None), department: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context),
                   db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    plan, t = await load_plan(db, ctx, year), ctx.tenant_id
    lines = (await db.execute(select(InvPlanLine).where(InvPlanLine.plan_id == plan.id))).scalars().all()
    items, known, ordered = await items_of(db, t, [x.item_id for x in lines]), await departments(db, ctx), await ordered_in(db, t, year)
    by: Dict[Tuple[str, Optional[str], Optional[str]], Decimal] = defaultdict(lambda: ZERO)
    for x in lines:
        by[(x.department, x.head_code, x.function_code)] += money(x.quantity * x.rate)
    from .finance import function_by_code, head_by_code
    groups = []
    for (dep, head, function), value in sorted(by.items(), key=lambda kv: -kv[1]):
        h, f = await head_by_code(db, t, head), await function_by_code(db, t, function)
        groups.append({"department": dep, "departmentName": (named(known, dep) or {}).get("name") or dep, "head": f"{h.code} {h.name}" if h else None, "function": f.name if f else None, "value": value})
    word = (search or "").strip().lower()
    shown = sorted((x for x in lines if (not department or x.department == department) and word in f"{items[x.item_id].code} {items[x.item_id].name}".lower()), key=lambda x: (-(x.quantity * x.rate), items[x.item_id].name, x.department))
    money_for = None
    if await is_on(db, ctx):
        fund, function = await fund_and_function(db, ctx)
        stock, _ = await accounts_for(db, ctx, "")
        if fund and function and stock:
            money_for = await budget_on(db, ctx, fund, stock, function, year)
    names = await people(db, [plan.made_by, plan.decided_by])
    in_plan = {x.item_id for x in lines}
    return {
        **page([{"department": x.department, "departmentName": (named(known, x.department) or {}).get("name") or x.department, "code": items[x.item_id].code, "name": items[x.item_id].name, "unit": items[x.item_id].unit, "used": x.used,
                 "quantity": x.quantity, "rate": x.rate, "value": money(x.quantity * x.rate), "ordered": ordered.get(x.item_id, (NIL, ZERO))[0], "note": x.note} for x in shown[skip:skip + limit]], len(shown), skip, limit),
        "year": plan.year, "state": plan.state, "growthPercent": plan.growth_percent, "value": sum(by.values(), ZERO), "groups": groups, "ordered": sum((v for i, (_, v) in ordered.items() if i in in_plan), ZERO),
        "outside": sum((v for i, (_, v) in ordered.items() if i not in in_plan), ZERO), "budget": money_for, "madeBy": names.get(plan.made_by), "madeAt": plan.made_at, "sentAt": plan.sent_at, "decidedBy": names.get(plan.decided_by or ""),
        "decidedAt": plan.decided_at, "decideNote": plan.decide_note, "history": await history(db, t, "PLAN", plan.year),
        "can": {"change": plan.state == "DRAFT" and ctx.can("buy.manage"), "decide": may_decide_plan(ctx, plan)},
    }


@router.put("/plans/{year}/lines")
async def change_plan_line(year: str, p: PlanLineIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """A quantity of nothing takes the item out of the plan."""
    from .common import load_item
    ctx.require("buy.manage")
    plan, item, dep = await load_plan(db, ctx, year, lock=True), await load_item(db, ctx, p.item), named(await departments(db, ctx), p.department)
    if plan.state != "DRAFT":
        raise conflict("This plan has been sent. It can be changed only if it is sent back.")
    if dep is None:
        raise bad_request("Choose the department from the list.")
    row = await db.scalar(select(InvPlanLine).where(InvPlanLine.plan_id == plan.id, InvPlanLine.department == p.department, InvPlanLine.item_id == item.id))
    if row is None:
        _, use = await accounts_for(db, ctx, item.category)
        row = InvPlanLine(tenant_id=ctx.tenant_id, plan_id=plan.id, department=p.department, item_id=item.id, used=NIL, quantity=NIL, rate=money(item.rate) or unit_cost(item), head_code=use.code if use else None,
                          function_code=dep.get("function") or None)
        db.add(row)
    if p.quantity == 0:
        await db.delete(row) if row.id else db.expunge(row)
    else:
        row.quantity, row.note = qty(p.quantity), p.note
    await db.commit()
    return {"message": f"{item.name} for {dep['name']}: {'taken out of the plan' if p.quantity == 0 else 'saved'}."}


@router.post("/plans/{year}/send")
async def send_plan(year: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    plan = await load_plan(db, ctx, year, lock=True)
    if plan.state != "DRAFT":
        raise conflict("This plan has been sent already.")
    if not await db.scalar(select(InvPlanLine.id).where(InvPlanLine.plan_id == plan.id).limit(1)):
        raise bad_request("There is nothing in the plan yet.")
    plan.state, plan.sent_at, plan.made_by = "SENT", utcnow(), ctx.username
    audit(db, ctx, "PLAN_SENT", "plan", year)
    note(db, ctx, "PLAN", year, "Sent to the Commissioner")
    await db.commit()
    return {"message": f"The plan for {year} is with the Commissioner."}


@router.post("/plans/{year}/decide")
async def decide_plan(year: str, p: DecideIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.approve")
    plan = await load_plan(db, ctx, year, lock=True)
    ctx.not_own(plan.made_by, "made this plan")
    if plan.state != "SENT":
        raise conflict("This plan is not waiting for a decision.")
    if not may_decide_plan(ctx, plan):
        raise forbidden("The Commissioner decides on the year’s plan.")
    plan.state, plan.decided_by, plan.decided_at, plan.decide_note = "APPROVED" if p.approve else "DRAFT", ctx.username, utcnow(), p.note
    audit(db, ctx, "PLAN_DECIDED", "plan", year, None, {"approve": p.approve, "note": p.note})
    note(db, ctx, "PLAN", year, "Approved" if p.approve else f"Sent back: {p.note}")
    await db.commit()
    return {"message": f"The plan for {year} is {'approved' if p.approve else 'sent back'}."}
