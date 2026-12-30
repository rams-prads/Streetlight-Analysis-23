"""
Budget (FIN-F04) and budget control (FIN-F05). Estimates go from the department to the Standing Committee and the Council;
the approved version is in force until a revised one replaces it. Every order and bill is checked against what is left:
estimate, plus or minus re-appropriations, less spent, set aside on orders and waiting on bills.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import budget_available
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBill, FinBillLine, FinBudget, FinBudgetLine, FinCommitment, FinFunction, FinFund, FinHeadMap,
    FinReappropriation, FinVendor, FinVoucher, FinVoucherLine, FinYear,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import (
    BudgetCreate, BudgetImport, BudgetLineIn, CommitmentIn, OptionalRemark, ReappropriationIn, ReasonBody, ResolutionIn,
)
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number, read_csv
from .masters import spendable_heads
from .vendors import active_vendor

router = APIRouter()
ZERO = Decimal("0.00")
OPEN_STATES = ("DRAFT", "SUBMITTED", "COMMITTEE")
Key = Tuple[str, str, str]  # fund, account head, function


# ------------------------------------------------------------------------------------------------
# Where a budget line stands
# ------------------------------------------------------------------------------------------------

async def year_of(db: AsyncSession, tenant_id: str, day: Optional[datetime.date] = None) -> FinYear:
    day = day or today()
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == tenant_id, FinYear.start_date <= day, FinYear.end_date >= day))
    if year is None:
        raise bad_request(f"No financial year covers {day.strftime('%d %b %Y')}. Open the year under Setup, Financial years.")
    return year


async def in_force(db: AsyncSession, tenant_id: str, year_id: str) -> Optional[FinBudget]:
    return await db.scalar(select(FinBudget).where(FinBudget.tenant_id == tenant_id, FinBudget.year_id == year_id,
                                                   FinBudget.status == "APPROVED").order_by(FinBudget.version.desc()).limit(1))


async def _actuals(db: AsyncSession, tenant_id: str, year: FinYear) -> Dict[Key, Decimal]:
    """Debits less credits posted in the year; opening balances and year-end closing entries are not spending."""
    L, V = FinVoucherLine, FinVoucher
    rows = await db.execute(select(V.fund_id, L.account_head_id, L.function_id, func.sum(L.debit - L.credit))
                            .join(V, V.id == L.voucher_id)
                            .where(L.tenant_id == tenant_id, V.status == "POSTED", V.voucher_type.notin_(("OPENING", "CLOSING")),
                                   V.voucher_date >= year.start_date, V.voucher_date <= year.end_date)
                            .group_by(V.fund_id, L.account_head_id, L.function_id))
    return {(f, h, n): money(a or 0) for f, h, n, a in rows.all()}


async def billed_against(db: AsyncSession, tenant_id: str, exclude_bill: Optional[str] = None) -> Dict[str, Decimal]:
    """commitment id -> value of the bills using it that are waiting or passed."""
    stmt = select(FinBill.commitment_id, func.sum(FinBill.gross)).where(
        FinBill.tenant_id == tenant_id, FinBill.commitment_id.isnot(None), FinBill.status.in_(("SUBMITTED", "PASSED")))
    if exclude_bill:
        stmt = stmt.where(FinBill.id != exclude_bill)
    return {c: money(a or 0) for c, a in (await db.execute(stmt.group_by(FinBill.commitment_id))).all()}


async def position(db: AsyncSession, tenant_id: str, year: FinYear, exclude_bill: Optional[str] = None) -> Dict[Key, Dict[str, Decimal]]:
    """Every budget line of the year that has an estimate, a movement, spending, an order or a waiting bill."""
    out: Dict[Key, Dict[str, Decimal]] = {}

    def row(key: Key) -> Dict[str, Decimal]:
        return out.setdefault(key, {"budget": ZERO, "moved": ZERO, "actual": ZERO, "committed": ZERO, "pending": ZERO})

    budget = await in_force(db, tenant_id, year.id)
    if budget:
        for line in (await db.execute(select(FinBudgetLine).where(FinBudgetLine.budget_id == budget.id))).scalars().all():
            row((line.fund_id, line.account_head_id, line.function_id))["budget"] += line.amount
        moves = (await db.execute(select(FinReappropriation).where(FinReappropriation.budget_id == budget.id,
                                                                   FinReappropriation.status == "APPROVED"))).scalars().all()
        for m in moves:
            row((m.fund_id, m.from_head_id, m.from_function_id))["moved"] -= m.amount
            row((m.fund_id, m.to_head_id, m.to_function_id))["moved"] += m.amount
    used = await billed_against(db, tenant_id, exclude_bill)
    for c in (await db.execute(select(FinCommitment).where(FinCommitment.tenant_id == tenant_id, FinCommitment.year_id == year.id,
                                                           FinCommitment.status == "OPEN"))).scalars().all():
        row((c.fund_id, c.account_head_id, c.function_id))["committed"] += max(money(c.amount - used.get(c.id, ZERO)), ZERO)
    stmt = (select(FinBill.fund_id, FinBillLine.account_head_id, FinBillLine.function_id, func.sum(FinBillLine.amount))
            .join(FinBill, FinBill.id == FinBillLine.bill_id)
            .where(FinBill.tenant_id == tenant_id, FinBill.status == "SUBMITTED"))
    if exclude_bill:
        stmt = stmt.where(FinBill.id != exclude_bill)
    for fund, head, function, amount in (await db.execute(stmt.group_by(FinBill.fund_id, FinBillLine.account_head_id, FinBillLine.function_id))).all():
        row((fund, head, function))["pending"] += money(amount or 0)
    actuals = await _actuals(db, tenant_id, year)
    for key, amount in actuals.items():
        if key in out:
            out[key]["actual"] = amount
    for values in out.values():
        values["available"] = budget_available(values["budget"], values["moved"], values["actual"], values["committed"], values["pending"])
    return out


async def shortfalls(db: AsyncSession, ctx: FinContext, wanted: Dict[Key, Decimal], exclude_bill: Optional[str] = None) -> List[Dict]:
    """For each budget line asked for: what is free, and by how much the request is more than that."""
    year = await year_of(db, ctx.tenant_id)
    state = await position(db, ctx.tenant_id, year, exclude_bill)
    actuals = None
    out = []
    for key, amount in wanted.items():
        values = state.get(key)
        if values is None:  # nothing budgeted: whatever has been spent there already counts against it
            actuals = actuals if actuals is not None else await _actuals(db, ctx.tenant_id, year)
            free = -actuals.get(key, ZERO)
        else:
            free = values["available"]
        head = await db.scalar(select(FinAccountHead).where(FinAccountHead.id == key[1]))
        function = await db.scalar(select(FinFunction).where(FinFunction.id == key[2]))
        out.append({"accountCode": head.code, "accountName": head.name, "functionName": function.name, "wanted": float(amount),
                    "available": float(free), "short": float(max(money(amount - free), ZERO))})
    return out


async def enforce(db: AsyncSession, ctx: FinContext, wanted: Dict[Key, Decimal], reason: Optional[str], *, deciding: bool,
                  exclude_bill: Optional[str] = None) -> bool:
    """
    Refuses spending beyond the budget, or under ESCALATE lets it through with a reason; whoever finally allows it needs
    `budget.override`. `deciding` is that final step. Returns True when the budget was exceeded.
    """
    mode = await get_setting(db, ctx.tenant_id, "budget.overspend")
    if mode == "OFF" or not wanted:
        return False
    over = [s for s in await shortfalls(db, ctx, wanted, exclude_bill) if s["short"] > 0]
    if not over:
        return False
    year = await year_of(db, ctx.tenant_id)
    first = over[0]
    text = (f"Not enough budget: {first['accountName']} ({first['functionName']}) has ₹{first['available']:,.2f} free "
            f"and needs ₹{first['wanted']:,.2f}.")
    if await in_force(db, ctx.tenant_id, year.id) is None:
        text = f"No budget is approved for {year.code}, so nothing is free to spend."
    if mode == "BLOCK":
        raise bad_request(text + " Move budget to it (re-appropriation) or approve a revised budget.")
    if not (reason or "").strip():
        raise bad_request(text + " Say why it should still go ahead; the commissioner decides.")
    if deciding and not ctx.can("budget.override"):
        raise forbidden(text + " Only the commissioner can allow spending beyond the budget.")
    return True


# ------------------------------------------------------------------------------------------------
# Budget versions
# ------------------------------------------------------------------------------------------------

async def _budget(db: AsyncSession, ctx: FinContext, budget_id: str, lock: bool = False) -> FinBudget:
    stmt = select(FinBudget).where(FinBudget.tenant_id == ctx.tenant_id, FinBudget.id == budget_id)
    if lock:
        stmt = stmt.with_for_update()
    budget = await db.scalar(stmt)
    if budget is None:
        raise not_found("This budget was not found.")
    return budget


async def _budget_dict(db: AsyncSession, ctx: FinContext, b: FinBudget) -> Dict:
    year = await db.scalar(select(FinYear).where(FinYear.id == b.year_id))
    totals = dict((await db.execute(
        select(FinAccountHead.head_type, func.sum(FinBudgetLine.amount)).join(FinAccountHead, FinAccountHead.id == FinBudgetLine.account_head_id)
        .where(FinBudgetLine.budget_id == b.id).group_by(FinAccountHead.head_type))).all())
    lines = await db.scalar(select(func.count(FinBudgetLine.id)).where(FinBudgetLine.budget_id == b.id)) or 0
    mine = b.prepared_by == ctx.username
    decide = ctx.can("budget.approve") and not mine
    return {"id": b.id, "yearId": b.year_id, "yearCode": year.code, "version": b.version, "kind": b.kind, "status": b.status,
            "lines": lines, "income": float(totals.get("INCOME") or 0), "expenditure": float(totals.get("EXPENSE") or 0),
            "capital": float(totals.get("ASSET") or 0), "preparedBy": b.prepared_by, "submittedAt": b.submitted_at,
            "committeeRef": b.committee_ref, "committeeDate": b.committee_date, "committeeBy": b.committee_by,
            "councilRef": b.council_ref, "councilDate": b.council_date, "councilBy": b.council_by, "remark": b.remark,
            "can": {"edit": b.status == "DRAFT" and ctx.can("budget.prepare"),
                    "submit": b.status == "DRAFT" and ctx.can("budget.prepare") and lines > 0,
                    "committee": b.status == "SUBMITTED" and decide, "council": b.status == "COMMITTEE" and decide,
                    "sendBack": b.status in ("SUBMITTED", "COMMITTEE") and decide},
            "blocker": "You prepared these estimates, so someone else records the approvals."
            if mine and ctx.can("budget.approve") and b.status in ("SUBMITTED", "COMMITTEE") else None}


@router.get("/budgets")
async def list_budgets(search: Optional[str] = Query(None), year_id: Optional[str] = Query(None, alias="yearId"),
                       skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    stmt = select(FinBudget).join(FinYear, FinYear.id == FinBudget.year_id).where(FinBudget.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinYear.code.ilike(like), FinBudget.committee_ref.ilike(like), FinBudget.council_ref.ilike(like)))
    if year_id:
        stmt = stmt.where(FinBudget.year_id == year_id)
    rows, total = await paginate(db, stmt.order_by(FinYear.start_date.desc(), FinBudget.version.desc()), skip, limit)
    return page([await _budget_dict(db, ctx, r[0]) for r in rows], total, skip, limit)


@router.get("/budgets/{budget_id}")
async def get_budget(budget_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    return await _budget_dict(db, ctx, await _budget(db, ctx, budget_id))


@router.post("/budgets", status_code=201)
async def start_budget(payload: BudgetCreate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The year's first estimates, or a revision that starts from the budget in force (with its re-appropriations)."""
    ctx.require("budget.prepare")
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == payload.year_id))
    if year is None:
        raise bad_request("Choose a financial year.")
    if await db.scalar(select(FinBudget.id).where(FinBudget.tenant_id == ctx.tenant_id, FinBudget.year_id == year.id,
                                                  FinBudget.status.in_(OPEN_STATES)).limit(1)):
        raise conflict(f"Estimates for {year.code} are already being prepared or approved. Finish those first.")
    version = (await db.scalar(select(func.max(FinBudget.version)).where(FinBudget.tenant_id == ctx.tenant_id, FinBudget.year_id == year.id)) or 0) + 1
    current = await in_force(db, ctx.tenant_id, year.id)
    budget = FinBudget(tenant_id=ctx.tenant_id, year_id=year.id, version=version, kind="REVISED" if current else "ORIGINAL",
                       prepared_by=ctx.username)
    db.add(budget)
    await db.flush()
    if current:
        for key, values in (await position(db, ctx.tenant_id, year)).items():
            amount = values["budget"] + values["moved"]
            if amount:
                db.add(FinBudgetLine(tenant_id=ctx.tenant_id, budget_id=budget.id, fund_id=key[0], account_head_id=key[1],
                                     function_id=key[2], amount=amount))
    audit(db, ctx, "BUDGET_STARTED", "budget", budget.id, None, {"year": year.code, "kind": budget.kind})
    await db.commit()
    return await _budget_dict(db, ctx, budget)


@router.get("/budgets/{budget_id}/lines")
async def budget_lines(budget_id: str, search: Optional[str] = Query(None), fund_id: Optional[str] = Query(None, alias="fundId"),
                       head_type: Optional[str] = Query(None, alias="headType"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    budget = await _budget(db, ctx, budget_id)
    year = await db.scalar(select(FinYear).where(FinYear.id == budget.year_id))
    before = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.end_date < year.start_date)
                             .order_by(FinYear.end_date.desc()).limit(1))
    stmt = (select(FinBudgetLine, FinAccountHead, FinFunction, FinFund)
            .join(FinAccountHead, FinAccountHead.id == FinBudgetLine.account_head_id)
            .join(FinFunction, FinFunction.id == FinBudgetLine.function_id)
            .join(FinFund, FinFund.id == FinBudgetLine.fund_id).where(FinBudgetLine.budget_id == budget.id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAccountHead.code.ilike(like), FinAccountHead.name.ilike(like), FinFunction.name.ilike(like)))
    if fund_id:
        stmt = stmt.where(FinBudgetLine.fund_id == fund_id)
    if head_type:
        stmt = stmt.where(FinAccountHead.head_type == head_type)
    rows, total = await paginate(db, stmt.order_by(FinFund.code, FinAccountHead.code, FinFunction.code), skip, limit)
    actual = await _actuals(db, ctx.tenant_id, year)
    last = await _actuals(db, ctx.tenant_id, before) if before else {}

    def shown(head, value):  # income is a credit: show it as a positive figure
        return float(-value if head.head_type == "INCOME" else value)

    items = []
    for line, head, function, fund in rows:
        key = (line.fund_id, line.account_head_id, line.function_id)
        items.append({"id": line.id, "fundId": fund.id, "fundCode": fund.code, "fundName": fund.name, "accountHeadId": head.id,
                      "accountCode": head.code, "accountName": head.name, "headType": head.head_type, "functionId": function.id,
                      "functionName": function.name, "amount": float(line.amount), "note": line.note,
                      "actualSoFar": shown(head, actual.get(key, ZERO)), "lastYear": shown(head, last.get(key, ZERO)) if before else None})
    return page(items, total, skip, limit)


async def _draft(db: AsyncSession, ctx: FinContext, budget_id: str) -> FinBudget:
    ctx.require("budget.prepare")
    budget = await _budget(db, ctx, budget_id, lock=True)
    if budget.status != "DRAFT":
        raise conflict("Only estimates still being prepared can be changed.")
    return budget


async def put_line(db: AsyncSession, ctx: FinContext, budget: FinBudget, fund_id: str, head: FinAccountHead, function_id: str,
                   amount, note: Optional[str] = None) -> None:
    line = await db.scalar(select(FinBudgetLine).where(FinBudgetLine.budget_id == budget.id, FinBudgetLine.fund_id == fund_id,
                                                       FinBudgetLine.account_head_id == head.id, FinBudgetLine.function_id == function_id))
    if line is None:
        db.add(FinBudgetLine(tenant_id=ctx.tenant_id, budget_id=budget.id, fund_id=fund_id, account_head_id=head.id, function_id=function_id,
                             amount=money(amount), note=note or None))
    else:
        line.amount, line.note = money(amount), note or None
    await db.flush()


async def _budget_head(db: AsyncSession, ctx: FinContext, head_id: str) -> FinAccountHead:
    head = await db.scalar(select(FinAccountHead).where(
        FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == head_id, FinAccountHead.is_posting.is_(True),
        FinAccountHead.is_active.is_(True), or_(FinAccountHead.head_type == "INCOME", spendable_heads())))
    if head is None:
        raise bad_request("Budget lines are for income, expenditure or capital accounts that are in use.")
    return head


async def _check_fund_function(db: AsyncSession, ctx: FinContext, fund_id: str, function_id: str) -> None:
    if not await db.scalar(select(FinFund.id).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == fund_id, FinFund.is_active.is_(True))):
        raise bad_request("Choose a fund that is in use.")
    if not await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == ctx.tenant_id, FinFunction.id == function_id,
                                                        FinFunction.is_active.is_(True))):
        raise bad_request("Choose a function that is in use.")


@router.post("/budgets/{budget_id}/lines")
async def save_line(budget_id: str, payload: BudgetLineIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _draft(db, ctx, budget_id)
    await _check_fund_function(db, ctx, payload.fund_id, payload.function_id)
    head = await _budget_head(db, ctx, payload.account_head_id)
    await put_line(db, ctx, budget, payload.fund_id, head, payload.function_id, payload.amount, payload.note)
    audit(db, ctx, "BUDGET_LINE", "budget", budget.id, None, {"account": head.code, "amount": float(payload.amount)})
    await db.commit()
    return await _budget_dict(db, ctx, budget)


@router.delete("/budgets/{budget_id}/lines/{line_id}")
async def remove_line(budget_id: str, line_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _draft(db, ctx, budget_id)
    await db.execute(delete(FinBudgetLine).where(FinBudgetLine.budget_id == budget.id, FinBudgetLine.id == line_id))
    await db.commit()
    return await _budget_dict(db, ctx, budget)


@router.post("/budgets/{budget_id}/import")
async def import_lines(budget_id: str, payload: BudgetImport, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Department estimates from a spreadsheet. All rows are accepted or none."""
    budget = await _draft(db, ctx, budget_id)
    try:
        rows = read_csv(payload.csv, ["fund", "code", "function", "amount"])
    except ValueError as exc:
        raise bad_request(str(exc))
    funds = {f.code: f.id for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.is_active.is_(True)))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id))).scalars().all()}
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(
        FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.is_posting.is_(True), FinAccountHead.is_active.is_(True),
        or_(FinAccountHead.head_type == "INCOME", spendable_heads())))).scalars().all()}
    good, errors = [], []
    for number, r in enumerate(rows, start=2):
        try:
            amount = money(r.get("amount", "").replace(",", "") or 0)
        except (ArithmeticError, ValueError):
            amount = None
        fund, head, function = funds.get(r.get("fund", "").upper()), heads.get(r.get("code", "")), functions.get(r.get("function", "").upper())
        problem = ("the amount must be a number of zero or more" if amount is None or amount < 0 else
                   f"fund {r.get('fund') or '(blank)'} was not found" if fund is None else
                   f"account {r.get('code') or '(blank)'} is not a budget account" if head is None else
                   f"function {r.get('function') or '(blank)'} was not found" if function is None else None)
        if problem:
            errors.append(f"Row {number}: {problem}.")
        else:
            good.append((fund, head, function, amount))
    if errors:
        more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
        raise bad_request("Nothing was loaded. " + " ".join(errors[:10]) + more)
    for fund, head, function, amount in good:
        await put_line(db, ctx, budget, fund, head, function, amount)
    audit(db, ctx, "BUDGET_IMPORTED", "budget", budget.id, None, {"rows": len(good)})
    await db.commit()
    return {**await _budget_dict(db, ctx, budget), "loaded": len(good)}


@router.post("/budgets/{budget_id}/projections")
async def add_projections(budget_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Adds a revenue line for each income account Property Tax and Water post to, at what the books hold for the year so far."""
    budget = await _draft(db, ctx, budget_id)
    year = await db.scalar(select(FinYear).where(FinYear.id == budget.year_id))
    actual = await _actuals(db, ctx.tenant_id, year)
    income = {h.id: h for h in (await db.execute(
        select(FinAccountHead).join(FinHeadMap, FinHeadMap.account_head_id == FinAccountHead.id)
        .where(FinHeadMap.tenant_id == ctx.tenant_id, FinAccountHead.head_type == "INCOME", FinAccountHead.is_active.is_(True)))).scalars().all()}
    have = {(x.fund_id, x.account_head_id, x.function_id) for x in
            (await db.execute(select(FinBudgetLine).where(FinBudgetLine.budget_id == budget.id))).scalars().all()}
    added = 0
    for (fund, head_id, function), value in actual.items():
        if head_id in income and (fund, head_id, function) not in have and value < 0:
            await put_line(db, ctx, budget, fund, income[head_id], function, -value, f"From module income in {year.code} so far")
            added += 1
    audit(db, ctx, "BUDGET_PROJECTIONS", "budget", budget.id, None, {"added": added})
    await db.commit()
    return {**await _budget_dict(db, ctx, budget), "loaded": added}


@router.post("/budgets/{budget_id}/submit")
async def submit_budget(budget_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _draft(db, ctx, budget_id)
    if not await db.scalar(select(FinBudgetLine.id).where(FinBudgetLine.budget_id == budget.id).limit(1)):
        raise bad_request("Add the estimates first.")
    budget.status, budget.submitted_at, budget.remark = "SUBMITTED", utcnow(), None
    audit(db, ctx, "BUDGET_SENT", "budget", budget.id)
    await db.commit()
    return await _budget_dict(db, ctx, budget)


async def _deciding(db: AsyncSession, ctx: FinContext, budget_id: str, expected: Tuple[str, ...]) -> FinBudget:
    ctx.require("budget.approve")
    budget = await _budget(db, ctx, budget_id, lock=True)
    if budget.status not in expected:
        raise conflict("These estimates are not waiting for that step.")
    if budget.prepared_by == ctx.username:
        raise forbidden("You prepared these estimates, so someone else records the approvals.")
    return budget


@router.post("/budgets/{budget_id}/committee")
async def committee_approval(budget_id: str, payload: ResolutionIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _deciding(db, ctx, budget_id, ("SUBMITTED",))
    if payload.date > today():
        raise bad_request("The resolution cannot be dated in the future.")
    budget.status, budget.committee_ref, budget.committee_date, budget.committee_by = "COMMITTEE", payload.reference, payload.date, ctx.username
    audit(db, ctx, "BUDGET_COMMITTEE", "budget", budget.id, None, {"resolution": payload.reference})
    await db.commit()
    return await _budget_dict(db, ctx, budget)


@router.post("/budgets/{budget_id}/council")
async def council_approval(budget_id: str, payload: ResolutionIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _deciding(db, ctx, budget_id, ("COMMITTEE",))
    if payload.date > today() or payload.date < budget.committee_date:
        raise bad_request("Date the Council resolution between the Standing Committee's and today.")
    previous = await in_force(db, ctx.tenant_id, budget.year_id)
    waiting = previous and await db.scalar(select(func.count(FinReappropriation.id)).where(
        FinReappropriation.budget_id == previous.id, FinReappropriation.status == "SUBMITTED"))
    if waiting:
        raise conflict("Decide the waiting re-appropriations before the revised budget replaces the one in force.")
    if previous:
        previous.status = "SUPERSEDED"
    budget.status, budget.council_ref, budget.council_date, budget.council_by = "APPROVED", payload.reference, payload.date, ctx.username
    audit(db, ctx, "BUDGET_APPROVED", "budget", budget.id, None, {"resolution": payload.reference})
    await db.commit()
    return await _budget_dict(db, ctx, budget)


@router.post("/budgets/{budget_id}/send-back")
async def send_back(budget_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    budget = await _deciding(db, ctx, budget_id, ("SUBMITTED", "COMMITTEE"))
    budget.status, budget.remark = "DRAFT", payload.reason
    budget.committee_ref = budget.committee_date = budget.committee_by = None
    audit(db, ctx, "BUDGET_SENT_BACK", "budget", budget.id, None, {"reason": payload.reason})
    await db.commit()
    return await _budget_dict(db, ctx, budget)


# ------------------------------------------------------------------------------------------------
# Budget against spending
# ------------------------------------------------------------------------------------------------

async def _position_rows(db: AsyncSession, ctx: FinContext, year_id: Optional[str], fund_id: Optional[str], search: Optional[str]):
    year = (await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == year_id))) if year_id else None
    year = year or await year_of(db, ctx.tenant_id)
    state = await position(db, ctx.tenant_id, year)
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()}
    functions = {f.id: f for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id))).scalars().all()}
    funds = {f.id: f for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id))).scalars().all()}
    for key, amount in (await _actuals(db, ctx.tenant_id, year)).items():
        if key not in state and heads[key[1]].head_type == "EXPENSE" and amount:  # spending nobody budgeted for still shows
            state[key] = {"budget": ZERO, "moved": ZERO, "actual": amount, "committed": ZERO, "pending": ZERO, "available": -amount}
    needle = (search or "").strip().lower()
    rows = []
    for (fund, head_id, function), v in state.items():
        head = heads[head_id]
        if head.head_type == "INCOME" or (fund_id and fund != fund_id):
            continue
        if needle and needle not in f"{head.code} {head.name} {functions[function].name}".lower():
            continue
        allotted = v["budget"] + v["moved"]
        spoken_for = v["actual"] + v["committed"] + v["pending"]
        rows.append({"fundId": fund, "fundCode": funds[fund].code, "accountHeadId": head_id, "accountCode": head.code, "accountName": head.name,
                     "functionId": function, "functionName": functions[function].name, "budget": float(v["budget"]), "moved": float(v["moved"]),
                     "actual": float(v["actual"]), "committed": float(v["committed"]), "pending": float(v["pending"]),
                     "available": float(v["available"]),
                     "usedPercent": round(float(spoken_for / allotted * 100), 1) if allotted > 0 else None})
    rows.sort(key=lambda r: (r["fundCode"], r["accountCode"], r["functionName"]))
    return year, rows


@router.get("/budget/position")
async def budget_position(search: Optional[str] = Query(None), year_id: Optional[str] = Query(None, alias="yearId"),
                          fund_id: Optional[str] = Query(None, alias="fundId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    year, rows = await _position_rows(db, ctx, year_id, fund_id, search)
    totals = {k: round(sum(r[k] for r in rows), 2) for k in ("budget", "moved", "actual", "committed", "pending", "available")}
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "totals": totals, "yearId": year.id, "yearCode": year.code,
            "inForce": await in_force(db, ctx.tenant_id, year.id) is not None, "overspend": await get_setting(db, ctx.tenant_id, "budget.overspend")}


@router.get("/budget/position/export")
async def export_position(year_id: Optional[str] = Query(None, alias="yearId"), fund_id: Optional[str] = Query(None, alias="fundId"),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    year, rows = await _position_rows(db, ctx, year_id, fund_id, None)
    notes = ["SAMPLE CHART - not the city's official chart of accounts"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else []
    return csv_response(f"budget-position-{year.code}.csv",
                        ["fund", "code", "account", "function", "budget", "moved", "spent", "on orders", "on waiting bills", "free"],
                        [[r["fundCode"], r["accountCode"], r["accountName"], r["functionName"], r["budget"], r["moved"], r["actual"],
                          r["committed"], r["pending"], r["available"]] for r in rows], notes)


# ------------------------------------------------------------------------------------------------
# Re-appropriation
# ------------------------------------------------------------------------------------------------

async def _move_dicts(db: AsyncSession, ctx: FinContext, moves) -> List[Dict]:
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()}
    functions = {f.id: f.name for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id))).scalars().all()}
    funds = {f.id: f.code for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id))).scalars().all()}
    return [{"id": m.id, "number": m.number, "fundCode": funds[m.fund_id],
             "from": f"{heads[m.from_head_id].code} {heads[m.from_head_id].name} · {functions[m.from_function_id]}",
             "to": f"{heads[m.to_head_id].code} {heads[m.to_head_id].name} · {functions[m.to_function_id]}",
             "amount": float(m.amount), "reason": m.reason, "status": m.status, "requestedBy": m.requested_by, "decidedBy": m.decided_by,
             "decidedAt": m.decided_at, "remark": m.remark,
             "canDecide": m.status == "SUBMITTED" and ctx.can("budget.approve") and m.requested_by != ctx.username} for m in moves]


@router.get("/reappropriations")
async def list_moves(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                     limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    stmt = select(FinReappropriation).where(FinReappropriation.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinReappropriation.number.ilike(like), FinReappropriation.reason.ilike(like)))
    if status:
        stmt = stmt.where(FinReappropriation.status == status)
    rows, total = await paginate(db, stmt.order_by(FinReappropriation.created_at.desc()), skip, limit)
    return page(await _move_dicts(db, ctx, [r[0] for r in rows]), total, skip, limit)


async def _free(db: AsyncSession, ctx: FinContext, key: Key) -> Decimal:
    state = await position(db, ctx.tenant_id, await year_of(db, ctx.tenant_id))
    return state.get(key, {}).get("available", ZERO)


@router.post("/reappropriations", status_code=201)
async def request_move(payload: ReappropriationIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("budget.prepare")
    year = await year_of(db, ctx.tenant_id)
    budget = await in_force(db, ctx.tenant_id, year.id)
    if budget is None:
        raise bad_request(f"No budget is approved for {year.code} yet.")
    if (payload.from_head_id, payload.from_function_id) == (payload.to_head_id, payload.to_function_id):
        raise bad_request("Move the money to a different line.")
    await _check_fund_function(db, ctx, payload.fund_id, payload.from_function_id)
    await _check_fund_function(db, ctx, payload.fund_id, payload.to_function_id)
    for head_id in (payload.from_head_id, payload.to_head_id):
        if (await _budget_head(db, ctx, head_id)).head_type == "INCOME":
            raise bad_request("Budget moves between expenditure or capital lines.")
    free = await _free(db, ctx, (payload.fund_id, payload.from_head_id, payload.from_function_id))
    if money(payload.amount) > free:
        raise bad_request(f"Only ₹{max(free, ZERO):,.2f} is free on the line you are moving from.")
    move = FinReappropriation(tenant_id=ctx.tenant_id, budget_id=budget.id, number=f"RA-{await next_number(db, ctx.tenant_id, 'reappropriation'):05d}",
                              fund_id=payload.fund_id, from_head_id=payload.from_head_id, from_function_id=payload.from_function_id,
                              to_head_id=payload.to_head_id, to_function_id=payload.to_function_id, amount=money(payload.amount),
                              reason=payload.reason, requested_by=ctx.username)
    db.add(move)
    await db.flush()
    audit(db, ctx, "REAPPROPRIATION_ASKED", "reappropriation", move.id, None, {"number": move.number, "amount": float(move.amount)})
    await db.commit()
    return (await _move_dicts(db, ctx, [move]))[0]


async def _decide_move(db: AsyncSession, ctx: FinContext, move_id: str, status: str, remark: Optional[str]) -> Dict:
    ctx.require("budget.approve")
    move = await db.scalar(select(FinReappropriation).where(FinReappropriation.tenant_id == ctx.tenant_id, FinReappropriation.id == move_id)
                           .with_for_update())
    if move is None:
        raise not_found("This re-appropriation was not found.")
    if move.status != "SUBMITTED":
        raise conflict("This re-appropriation has already been decided.")
    if move.requested_by == ctx.username:
        raise forbidden("You asked for this move, so someone else must decide it.")
    if status == "APPROVED":
        year = await year_of(db, ctx.tenant_id)
        budget = await in_force(db, ctx.tenant_id, year.id)
        if budget is None or budget.id != move.budget_id:
            raise conflict("The budget this move was asked against is no longer in force. Reject it and ask again.")
        free = await _free(db, ctx, (move.fund_id, move.from_head_id, move.from_function_id))
        if move.amount > free:
            raise conflict(f"Only ₹{max(free, ZERO):,.2f} is now free on the line it moves from.")
    move.status, move.decided_by, move.decided_at, move.remark = status, ctx.username, utcnow(), remark
    audit(db, ctx, f"REAPPROPRIATION_{status}", "reappropriation", move.id, None, {"remark": remark})
    await db.commit()
    return (await _move_dicts(db, ctx, [move]))[0]


@router.post("/reappropriations/{move_id}/approve")
async def approve_move(move_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    return await _decide_move(db, ctx, move_id, "APPROVED", payload.remark)


@router.post("/reappropriations/{move_id}/reject")
async def reject_move(move_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    return await _decide_move(db, ctx, move_id, "REJECTED", payload.reason)


# ------------------------------------------------------------------------------------------------
# Commitments: orders and sanctions that set budget aside
# ------------------------------------------------------------------------------------------------

async def commitment_dicts(db: AsyncSession, ctx: FinContext, rows) -> List[Dict]:
    used = await billed_against(db, ctx.tenant_id)
    out = []
    for c, vendor, head, function, fund in rows:
        billed = used.get(c.id, ZERO)
        out.append({"id": c.id, "number": c.number, "kind": c.kind, "reference": c.reference, "vendorId": vendor.id, "vendorName": vendor.name,
                    "fundId": fund.id, "fundCode": fund.code, "accountHeadId": head.id, "accountCode": head.code, "accountName": head.name,
                    "functionId": function.id, "functionName": function.name, "amount": float(c.amount), "billed": float(billed),
                    "remaining": float(max(money(c.amount - billed), ZERO)) if c.status == "OPEN" else 0.0, "orderDate": c.order_date,
                    "description": c.description, "status": c.status, "closeReason": c.close_reason, "overBudgetReason": c.over_budget_reason,
                    "createdBy": c.created_by})
    return out


def commitment_query(ctx: FinContext):
    return (select(FinCommitment, FinVendor, FinAccountHead, FinFunction, FinFund)
            .join(FinVendor, FinVendor.id == FinCommitment.vendor_id)
            .join(FinAccountHead, FinAccountHead.id == FinCommitment.account_head_id)
            .join(FinFunction, FinFunction.id == FinCommitment.function_id)
            .join(FinFund, FinFund.id == FinCommitment.fund_id)
            .where(FinCommitment.tenant_id == ctx.tenant_id))


@router.get("/commitments")
async def list_commitments(search: Optional[str] = Query(None), status: Optional[str] = Query(None),
                           vendor_id: Optional[str] = Query(None, alias="vendorId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                           ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("budget.view")
    stmt = commitment_query(ctx)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinCommitment.number.ilike(like), FinCommitment.reference.ilike(like), FinCommitment.description.ilike(like),
                              FinVendor.name.ilike(like)))
    if status:
        stmt = stmt.where(FinCommitment.status == status)
    if vendor_id:
        stmt = stmt.where(FinCommitment.vendor_id == vendor_id)
    rows, total = await paginate(db, stmt.order_by(FinCommitment.order_date.desc(), FinCommitment.number.desc()), skip, limit)
    return page(await commitment_dicts(db, ctx, rows), total, skip, limit)


async def make_commitment(db: AsyncSession, ctx: FinContext, payload: CommitmentIn) -> FinCommitment:
    year = await year_of(db, ctx.tenant_id)
    if payload.order_date > today() or payload.order_date < year.start_date:
        raise bad_request(f"Date the order within {year.code}, no later than today.")
    vendor = await active_vendor(db, ctx, payload.vendor_id)
    await _check_fund_function(db, ctx, payload.fund_id, payload.function_id)
    head = await _budget_head(db, ctx, payload.account_head_id)
    if head.head_type == "INCOME":
        raise bad_request("An order is charged to an expenditure or capital account.")
    over = await enforce(db, ctx, {(payload.fund_id, head.id, payload.function_id): money(payload.amount)}, payload.over_budget_reason,
                         deciding=True)
    commitment = FinCommitment(tenant_id=ctx.tenant_id, number=f"COM-{await next_number(db, ctx.tenant_id, 'commitment'):05d}",
                               kind=payload.kind, reference=payload.reference, vendor_id=vendor.id, year_id=year.id, fund_id=payload.fund_id,
                               account_head_id=head.id, function_id=payload.function_id, amount=money(payload.amount),
                               order_date=payload.order_date, description=payload.description,
                               over_budget_reason=payload.over_budget_reason if over else None, created_by=ctx.username)
    db.add(commitment)
    await db.flush()
    audit(db, ctx, "COMMITMENT_ADDED", "commitment", commitment.id, None, {"number": commitment.number, "amount": float(commitment.amount)})
    return commitment


@router.post("/commitments", status_code=201)
async def add_commitment(payload: CommitmentIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Recording an order sets budget aside at once; it is refused when the line has not enough left."""
    ctx.require("commitments.manage")
    commitment = await make_commitment(db, ctx, payload)
    await db.commit()
    rows = (await db.execute(commitment_query(ctx).where(FinCommitment.id == commitment.id))).all()
    return (await commitment_dicts(db, ctx, rows))[0]


async def release_commitment(db: AsyncSession, ctx: FinContext, commitment_id: str, reason: str) -> bool:
    """Lets go of what the bills have not used. False while a bill against the order still waits to be passed."""
    c = await db.scalar(select(FinCommitment).where(FinCommitment.tenant_id == ctx.tenant_id, FinCommitment.id == commitment_id).with_for_update())
    if c is None:
        raise not_found("This order was not found.")
    if c.status != "OPEN":
        return True
    if await db.scalar(select(FinBill.id).where(FinBill.commitment_id == c.id, FinBill.status == "SUBMITTED").limit(1)):
        return False
    c.status, c.close_reason = "CLOSED", reason
    audit(db, ctx, "COMMITMENT_CLOSED", "commitment", c.id, None, {"reason": reason})
    await db.flush()
    return True


@router.post("/commitments/{commitment_id}/close")
async def close_commitment(commitment_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Releases whatever the bills have not used: the order is complete, cancelled or reduced."""
    ctx.require("commitments.manage")
    if await db.scalar(select(FinCommitment.status).where(FinCommitment.tenant_id == ctx.tenant_id, FinCommitment.id == commitment_id)) == "CLOSED":
        raise conflict("This order is already closed.")
    if not await release_commitment(db, ctx, commitment_id, payload.reason):
        raise conflict("A bill against this order is waiting to be passed. Decide it first.")
    await db.commit()
    rows = (await db.execute(commitment_query(ctx).where(FinCommitment.id == commitment_id))).all()
    return (await commitment_dicts(db, ctx, rows))[0]
