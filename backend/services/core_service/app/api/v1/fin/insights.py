"""
Finance dashboard and Financial Health Index (FIN-F30). Every figure is read from posted vouchers, the registers and the
modules' own subledgers as they stand today. The index scores each indicator between a floor and a target and takes the
weighted average of those that have data; the indicators, weights and limits are the city's setting. A snapshot is kept each
night so that movement can be shown. The Citizen Happiness Index shown beside it belongs to Module 3, which is not built.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, GROUPS, health_band, health_index, indicator_score
from app.core.module_kit import bad_request, dumps, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinBill, FinFunction, FinGrant, FinGstFiling, FinHealthSnapshot, FinLoan, FinPaymentItem, FinPeriod, FinPublication, FinTaxInvoice,
    FinVoucher, FinVoucherLine, FinYear,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import IndicatorsIn
from . import bonds, budget, grants, treasury
from .common import FinContext, audit, csv_response, fin_context, get_setting, set_setting
from .links import ZERO, state_of, vouchers_by_id
from .payments import WAITING
from .publication import code_back, current_code
from .sources import MODULES
from .statements import _chart, _groups, _nets, _within

router = APIRouter()
YEAR = datetime.timedelta(days=365)
UNITS = {"PERCENT": "%", "TIMES": "times", "MONTHS": "months"}
MODULE_DUES = ("PENALTY", "FEE", "ARREAR", "CURRENT")
KIND_LABELS = {"CASH": "Cash in hand", "CHEQUES": "Cheques in hand", "BANK": "At banks", "GATEWAY": "With payment gateways"}


def _under(chart, values: Dict[str, Decimal], codes) -> Decimal:
    """The part of some account amounts that falls under any of the given account or group codes."""
    wanted = set(codes or [])
    return sum((v for h, v in values.items() if wanted & set(chart.ancestors(chart.by_id[h]))), ZERO)


def _of(chart, nets: Dict[str, Decimal], head_type: str) -> Dict[str, Decimal]:
    sign = -1 if head_type == "INCOME" else 1
    return {h: sign * v for h, v in nets.items() if chart.by_id[h].head_type == head_type}


def _percent(part, whole) -> Optional[float]:
    return round(float(part / whole * 100), 1) if whole and whole > 0 else None


async def collections(db: AsyncSession, tenant_id: str, start: datetime.date, end: datetime.date) -> List[Dict]:
    """Per module: what was owed at the start, what was billed since, what came in, and the share collected."""
    out = []
    for module in MODULES.values():
        L = module.ledger

        async def total(*conditions) -> Decimal:
            return money(await db.scalar(select(func.coalesce(func.sum(L.amount), 0)).where(L.tenant_id == tenant_id, *conditions)) or 0)

        owed = await total(L.entry_date < start, L.bucket.in_(MODULE_DUES))
        billed = await total(L.entry_date >= start, L.entry_date <= end, L.txn_type.in_(GROUPS["BILLING"]))
        collected = -await total(L.entry_date >= start, L.entry_date <= end, L.txn_type == "PAYMENT")
        base = max(owed, ZERO) + billed
        share = _percent(collected, base)
        out.append({"module": module.code, "name": module.name, "dueAtStart": owed, "billed": billed, "collected": collected,
                    "efficiency": None if share is None else min(share, 100.0)})
    return out


async def _unpaid_bills(db: AsyncSession, tenant_id: str, as_of: datetime.date) -> Dict:
    taken = select(FinPaymentItem.ref_id).where(FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind == "BILL",
                                                FinPaymentItem.status == "PAID")
    rows = (await db.execute(select(FinBill.net, FinBill.received_date).where(
        FinBill.tenant_id == tenant_id, FinBill.status.in_(("SUBMITTED", "PASSED")), FinBill.net > 0, FinBill.id.notin_(taken)))).all()
    buckets = [["Up to 30 days", 0, 30], ["31 to 60 days", 31, 60], ["61 to 90 days", 61, 90], ["Over 90 days", 91, 100000]]
    out = []
    for label, low, high in buckets:
        mine = [net for net, received in rows if low <= max((as_of - received).days, 0) <= high]
        out.append({"label": label, "count": len(mine), "amount": sum(mine, ZERO)})
    return {"count": len(rows), "total": sum((net for net, _ in rows), ZERO), "buckets": out}


async def _debt(db: AsyncSession, ctx: FinContext, as_of: datetime.date) -> Dict:
    loans = (await db.execute(select(FinLoan).where(FinLoan.tenant_id == ctx.tenant_id))).scalars().all()
    dues, items, vouchers = await treasury._loan_parts(db, ctx.tenant_id, loans)
    paid = {(i.ref_id, i.kind) for i in items if i.status == "PAID"}
    outstanding, service = ZERO, ZERO
    for loan in loans:
        figures = treasury._loan_figures(loan, dues, items, vouchers)
        if figures["state"] != "posted":
            continue
        outstanding += figures["outstanding"]
        for d in dues:
            if d.loan_id == loan.id and d.due_on <= as_of + YEAR:
                service += (ZERO if (d.id, "LOANPRIN") in paid else d.principal) + (ZERO if (d.id, "LOANINT") in paid else d.interest)
    issued = await bonds.debt(db, ctx.tenant_id, as_of)
    return {"loans": outstanding, "bonds": issued["outstanding"], "serviceNextYear": service + issued["service"]}


async def _compliance(db: AsyncSession, ctx: FinContext, as_of: datetime.date) -> Dict:
    first = await db.scalar(select(func.min(FinTaxInvoice.invoice_date)).where(FinTaxInvoice.tenant_id == ctx.tenant_id))
    unfiled: List[str] = []
    if first:
        filings = (await db.execute(select(FinGstFiling).where(FinGstFiling.tenant_id == ctx.tenant_id))).scalars().all()
        vouchers = await vouchers_by_id(db, [f.voucher_id for f in filings])
        filed = {f.month for f in filings if state_of(vouchers.get(f.voucher_id)) != "gone"}
        month = first.replace(day=1)
        while month < as_of.replace(day=1):
            if month.strftime("%Y-%m") not in filed:
                unfiled.append(month.strftime("%Y-%m"))
            month = (month + datetime.timedelta(days=32)).replace(day=1)

    async def waiting(kind) -> Decimal:
        rows, _ = await WAITING[kind](db, ctx, None, None, 0, 1000)
        return sum((money(x["amount"]) for x in rows), ZERO)

    late = as_of - datetime.timedelta(days=7)
    open_months = (await db.execute(select(FinPeriod.month).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN",
                                                                  FinPeriod.end_date <= late).order_by(FinPeriod.month))).scalars().all()
    return {"gstMonthsNotFiled": unfiled, "gstToPay": await waiting("GSTTAX"), "deductionsToRemit": await waiting("DEDUCTION"),
            "payrollDeductionsToRemit": await waiting("PAYDED"), "monthsNotClosed": list(open_months)}


async def figures(db: AsyncSession, ctx: FinContext, as_of: Optional[datetime.date] = None) -> Dict:
    as_of = as_of or today()
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= as_of, FinYear.end_date >= as_of))
    if year is None:
        raise bad_request("Open a financial year first, under Setup, Financial years.")
    setup = await get_setting(db, ctx.tenant_id, "oversight.setup")
    chart = await _chart(db, ctx)

    # ---- income and spending: this year to date, and the last twelve months of whatever the books hold ----------
    this_year = await _nets(db, ctx, None, *_within(year.start_date, as_of))
    twelve = await _nets(db, ctx, None, *_within(as_of - YEAR + datetime.timedelta(days=1), as_of))
    income, expense = _of(chart, twelve, "INCOME"), _of(chart, twelve, "EXPENSE")
    total_income, total_expense = sum(income.values(), ZERO), sum(expense.values(), ZERO)
    depreciation, interest = _under(chart, expense, setup.get("depreciation")), _under(chart, expense, setup.get("interest"))
    own = total_income - _under(chart, income, setup.get("nonOwnIncome"))
    first = await db.scalar(select(func.min(FinVoucher.voucher_date)).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.voucher_type.notin_(("OPENING", "CLOSING"))))
    since = max(first or as_of, as_of - YEAR + datetime.timedelta(days=1))
    months = Decimal(max(round((as_of - since).days / 30.4, 1), 1.0)).quantize(Decimal("0.1"))

    ytd_income = _of(chart, this_year, "INCOME")
    ytd_own = {h: v for h, v in ytd_income.items() if not set(setup.get("nonOwnIncome") or []) & set(chart.ancestors(chart.by_id[h]))}
    previous = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.end_date == year.start_date - datetime.timedelta(days=1)))
    last_own = None
    if previous:
        then = _of(chart, await _nets(db, ctx, None, *_within(previous.start_date, as_of - YEAR)), "INCOME")
        if then:
            last_own = sum(then.values(), ZERO) - _under(chart, then, setup.get("nonOwnIncome"))

    by_function = (await db.execute(
        select(FinFunction.name, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
        .join(FinVoucherLine, FinVoucherLine.function_id == FinFunction.id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", *_within(year.start_date, as_of),
               FinVoucherLine.account_head_id.in_(list(_of(chart, this_year, "EXPENSE")) or [""]))
        .group_by(FinFunction.name))).all()

    # ---- cash ---------------------------------------------------------------------------------------------------
    held = await _nets(db, ctx, None, FinVoucher.voucher_date <= as_of)
    cash: Dict[str, Decimal] = {}
    for head_id, value in held.items():
        kind = chart.by_id[head_id].kind
        if kind in CASH_KINDS:
            cash[kind] = cash.get(kind, ZERO) + value
    cash_total = sum(cash.values(), ZERO)

    # ---- budget -------------------------------------------------------------------------------------------------
    state = await budget.position(db, ctx.tenant_id, year)
    functions = {f.id: f.name for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id))).scalars().all()}
    lines: Dict[str, Dict] = {}
    for (_, head_id, function_id), v in state.items():
        if chart.by_id[head_id].head_type == "INCOME":
            continue
        row = lines.setdefault(function_id, {"name": functions[function_id], "budget": ZERO, "actual": ZERO, "spokenFor": ZERO})
        row["budget"] += v["budget"] + v["moved"]
        row["actual"] += v["actual"]
        row["spokenFor"] += v["committed"] + v["pending"]
    for row in lines.values():
        row["usedPercent"] = _percent(row["actual"] + row["spokenFor"], row["budget"])
    budgeted = sum((r["budget"] for r in lines.values()), ZERO)
    spent = sum((r["actual"] for r in lines.values()), ZERO)
    elapsed = Decimal((as_of - year.start_date).days + 1) / Decimal("365")

    money_in = await collections(db, ctx.tenant_id, year.start_date, as_of)
    bills = await _unpaid_bills(db, ctx.tenant_id, as_of)
    debt = await _debt(db, ctx, as_of)
    annual_surplus = (total_income - (total_expense - interest - depreciation)) * Decimal("12") / months
    cover = (round(float(max(annual_surplus, ZERO) / debt["serviceNextYear"]), 2) if debt["serviceNextYear"] > 0 else None)

    all_grants = (await db.execute(select(FinGrant).where(FinGrant.tenant_id == ctx.tenant_id, FinGrant.status == "ACTIVE"))).scalars().all()
    releases, uses, vouchers = await grants._parts(db, [g.id for g in all_grants])
    parts = [grants._figures(g, releases, uses, vouchers) for g in all_grants]
    released, used = sum((p["released"] for p in parts), ZERO), sum((p["used"] for p in parts), ZERO)

    published = {(p.year_code, p.kind) for p in (await db.execute(select(FinPublication).where(
        FinPublication.tenant_id == ctx.tenant_id, FinPublication.status == "PUBLISHED"))).scalars().all()}
    now = current_code()
    timeliness = 50 * ((code_back(now, 1), "PROVISIONAL") in published) + 50 * ((code_back(now, 2), "AUDITED") in published)

    spending = total_expense - depreciation
    base = sum((max(c["dueAtStart"], ZERO) + c["billed"] for c in money_in), ZERO)
    collected = sum((c["collected"] for c in money_in), ZERO)
    share = _percent(collected, base)
    values = {
        "OWN_SOURCE": _percent(own, total_income),
        "COLLECTION": None if share is None else min(share, 100.0),
        "OPERATING": _percent(spending, total_income),
        "DSCR": cover,
        "LIQUIDITY": round(float(cash_total / (spending / months)), 1) if spending > 0 else None,
        "BILLS": _percent(bills["buckets"][-1]["amount"], bills["total"]) if bills["total"] else 0.0,
        "BUDGET": _percent(spent, budgeted * elapsed) if budgeted else None,
        "ACCOUNTS": float(timeliness),
    }
    return {
        "asOf": as_of, "yearCode": year.code, "monthsOfBooks": float(months), "values": values,
        "cash": {"total": cash_total, "kinds": [{"name": KIND_LABELS[k], "amount": cash[k]} for k in CASH_KINDS if k in cash]},
        "income": {"total": total_income, "own": own, "expenditure": total_expense},
        "ownSource": {"thisYear": sum(ytd_own.values(), ZERO), "lastYearSamePeriod": last_own,
                      "groups": [{"name": g["name"], "amount": g["current"]} for g in _groups(chart, ytd_own, {})]},
        "collections": money_in,
        "budgetByFunction": sorted(lines.values(), key=lambda r: r["name"]),
        "budget": {"budgeted": budgeted, "spent": spent},
        "expenditureByFunction": sorted(({"name": n, "amount": money(a or 0)} for n, a in by_function), key=lambda r: -r["amount"]),
        "bills": bills,
        "grants": {"released": released, "used": used, "unspent": released - used,
                   "lapsed": sum(1 for g in all_grants if g.valid_until and g.valid_until < as_of)},
        "compliance": await _compliance(db, ctx, as_of),
        "debt": {**debt, "surplusForService": annual_surplus, "cover": cover},
    }


async def health(db: AsyncSession, ctx: FinContext, values: Dict) -> Dict:
    indicators = []
    for x in await get_setting(db, ctx.tenant_id, "oversight.health"):
        value = values.get(x["code"])
        indicators.append({**x, "unit": UNITS.get(x["unit"], x["unit"]), "value": value, "score": indicator_score(value, x["floor"], x["target"])})
    score = health_index(indicators)
    return {"score": score, "band": health_band(score), "indicators": indicators,
            "counted": sum(1 for i in indicators if i["score"] is not None)}


def _numbers(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers(v) for v in value]
    return value


async def dashboard_data(db: AsyncSession, ctx: FinContext) -> Dict:
    data = await figures(db, ctx)
    result = await health(db, ctx, data.pop("values"))
    trend = (await db.execute(select(FinHealthSnapshot).where(FinHealthSnapshot.tenant_id == ctx.tenant_id)
                              .order_by(FinHealthSnapshot.day.desc()).limit(30))).scalars().all()
    return {**_numbers(data), "health": {**result, "trend": [{"day": s.day, "score": float(s.score)} for s in reversed(trend)]},
            "happiness": None, "sample": await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE",
            "can": {"setup": ctx.can("insights.setup")}}


@router.get("/insights")
async def insights(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """One city's financial position today. Its lists are short and fixed, by kind, module and function."""
    ctx.require("insights.view")
    return await dashboard_data(db, ctx)


@router.get("/insights/export")
async def export_insights(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("insights.view")
    d = await dashboard_data(db, ctx)
    h = d["health"]
    body = [["Financial Health Index", "", h["score"] if h["score"] is not None else "", "of 100"]]
    body += [["Indicator", i["label"], "" if i["value"] is None else i["value"], f"{i['unit']}; score {i['score'] if i['score'] is not None else 'no data'}"]
             for i in h["indicators"]]
    body += [["Cash and bank", k["name"], f"{k['amount']:.2f}", ""] for k in d["cash"]["kinds"]]
    body += [["Budget by function", r["name"], f"{r['actual']:.2f}", f"of {r['budget']:.2f}"] for r in d["budgetByFunction"]]
    body += [["Collection", c["name"], f"{c['collected']:.2f}", f"billed {c['billed']:.2f}, owed at start {c['dueAtStart']:.2f}"]
             for c in d["collections"]]
    body += [["Unpaid bills", b["label"], f"{b['amount']:.2f}", f"{b['count']} bills"] for b in d["bills"]["buckets"]]
    body += [["Grants", "Unspent", f"{d['grants']['unspent']:.2f}", ""],
             ["Debt", "Loans outstanding", f"{d['debt']['loans']:.2f}", ""], ["Debt", "Bonds outstanding", f"{d['debt']['bonds']:.2f}", ""],
             ["Debt", "Due in the next year", f"{d['debt']['serviceNextYear']:.2f}", ""]]
    notes = (["SAMPLE CHART - not the city's official books"] if d["sample"] else []) + [f"Financial position at {d['asOf']}"]
    return csv_response(f"financial-health-{d['asOf']}.csv", ["section", "item", "value", "note"], body, notes)


@router.put("/insights/indicators")
async def change_indicators(payload: IndicatorsIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Weights, floors and targets of the indicators the city uses."""
    ctx.require("insights.setup")
    current = await get_setting(db, ctx.tenant_id, "oversight.health")
    given = {x.code: x for x in payload.indicators}
    unknown = set(given) - {x["code"] for x in current}
    if unknown:
        raise bad_request(f"There is no indicator {', '.join(sorted(unknown))}.")
    updated = []
    for x in current:
        g = given.get(x["code"])
        if g and g.floor == g.target:
            raise bad_request(f"{x['label']}: the floor and the target must differ.")
        updated.append({**x, "weight": g.weight, "floor": float(g.floor), "target": float(g.target)} if g else x)
    if not any(x["weight"] for x in updated):
        raise bad_request("At least one indicator needs a weight.")
    set_setting(db, ctx.tenant_id, "oversight.health", updated, ctx.username, "Financial health indicators changed")
    audit(db, ctx, "HEALTH_INDICATORS", "settings", None, current, updated)
    await db.commit()
    return await health(db, ctx, (await figures(db, ctx))["values"])


async def take_snapshot(db: AsyncSession, ctx: FinContext) -> Optional[int]:
    """Keeps today's index, replacing an earlier one of the same day. Nothing is kept when no indicator has data."""
    data = await figures(db, ctx)
    result = await health(db, ctx, data["values"])
    if result["score"] is None:
        return None
    row = await db.scalar(select(FinHealthSnapshot).where(FinHealthSnapshot.tenant_id == ctx.tenant_id, FinHealthSnapshot.day == today()))
    if row is None:
        row = FinHealthSnapshot(tenant_id=ctx.tenant_id, day=today())
        db.add(row)
    row.score, row.figures_json = result["score"], dumps(_numbers(result["indicators"]))
    await db.flush()
    return result["score"]
