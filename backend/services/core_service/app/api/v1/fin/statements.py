"""
Financial statements from the ledger (FIN-F25): income and expenditure, balance sheet, receipts and payments, and cash flow, for
one fund or all of them, beside the year before. Accounts are totalled under their major group in the chart, and each group
opens into its accounts, which serve as the schedules.

The layouts follow the sample chart; the state manual's own formats are still to be supplied.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, NamedTuple, Optional, Set

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, not_found, today
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinFund, FinVoucher, FinVoucherLine, FinYear, FinYearClose
from app.db.fin_office_models import FinOffice
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import CashFlowSetupIn, NotesIn
from .codes import in_office, office_of
from .common import FinContext, audit, csv_response, fin_context, get_setting, set_setting

router = APIRouter()
ZERO = Decimal("0.00")
DAY = datetime.timedelta(days=1)
TITLES = {"income-expenditure": "Income and expenditure statement", "balance-sheet": "Balance sheet",
          "receipts-payments": "Receipts and payments account", "cash-flow": "Cash flow statement"}
NOT_BUSINESS = ("OPENING", "CLOSING")  # entries that carry balances, not money earned, spent, received or paid


def _date(value: datetime.date) -> str:
    return value.strftime("%d %b %Y")


class Chart:
    def __init__(self, heads: List[FinAccountHead]):
        self.by_id = {h.id: h for h in heads}
        self.by_code = {h.code: h for h in heads}

    def ancestors(self, head: FinAccountHead) -> List[str]:
        codes, current = [], head
        while current is not None and current.code not in codes:
            codes.append(current.code)
            current = self.by_code.get(current.parent_code or "")
        return codes

    def group(self, head: FinAccountHead) -> FinAccountHead:
        return self.by_code[self.ancestors(head)[-1]]


async def _chart(db: AsyncSession, ctx: FinContext) -> Chart:
    return Chart(list((await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()))


class Scope(NamedTuple):
    """Which part of the city's books a statement is of: one fund or all of them, one office or all of them."""
    fund_id: Optional[str] = None
    office: Optional[FinOffice] = None


def _posted(ctx: FinContext, scope: Optional[Scope]) -> List:
    out = [FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED"]
    if scope and scope.fund_id:
        out.append(FinVoucher.fund_id == scope.fund_id)
    return out + in_office(scope.office if scope else None)


async def _nets(db: AsyncSession, ctx: FinContext, scope: Optional[Scope], *conditions) -> Dict[str, Decimal]:
    """account id -> debits less credits."""
    rows = await db.execute(select(FinVoucherLine.account_head_id, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
                            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                            .where(*_posted(ctx, scope), *conditions).group_by(FinVoucherLine.account_head_id))
    return {head: money(net or 0) for head, net in rows.all()}


def _within(start: datetime.date, end: datetime.date) -> List:
    return [FinVoucher.voucher_date >= start, FinVoucher.voucher_date <= end, FinVoucher.voucher_type.notin_(NOT_BUSINESS)]


def _opening(start: datetime.date):
    """What a year starting on `start` opens with: everything before it and the opening balances voucher dated on it."""
    return or_(FinVoucher.voucher_date < start, and_(FinVoucher.voucher_type == "OPENING", FinVoucher.voucher_date == start))


def _groups(chart: Chart, current: Dict[str, Decimal], previous: Dict[str, Decimal]) -> List[Dict]:
    """Amounts by account, gathered under major groups. Accounts that are nil in both columns are left out."""
    found: Dict[str, Dict] = {}
    for head_id in set(current) | set(previous):
        now, before = current.get(head_id, ZERO), previous.get(head_id, ZERO)
        if now == 0 and before == 0:
            continue
        head = chart.by_id[head_id]
        group = chart.group(head)
        row = found.setdefault(group.code, {"code": group.code, "name": group.name, "current": ZERO, "previous": ZERO, "accounts": []})
        row["current"] += now
        row["previous"] += before
        row["accounts"].append({"id": head.id, "code": head.code, "name": head.name, "current": now, "previous": before})
    for row in found.values():
        row["accounts"].sort(key=lambda a: a["code"])
    return [found[code] for code in sorted(found)]


def _total(label: str, rows: List[Dict], strong: bool = False) -> Dict:
    return {"label": label, "current": sum((r["current"] for r in rows), ZERO), "previous": sum((r["previous"] for r in rows), ZERO),
            "strong": strong}


def _line(label: str, current: Decimal, previous: Decimal, strong: bool = False) -> Dict:
    return {"label": label, "current": current, "previous": previous, "strong": strong}


def _section(key: str, label: str, rows: List[Dict], total_label: str) -> Dict:
    return {"key": key, "label": label, "rows": rows, "total": _total(total_label, rows)}


def _row(code: str, name: str, current: Decimal, previous: Decimal, accounts: Optional[List[Dict]] = None) -> Dict:
    return {"code": code, "name": name, "current": current, "previous": previous, "accounts": accounts or []}


# ------------------------------------------------------------------------------------------------
# The four statements
# ------------------------------------------------------------------------------------------------

async def _income(db, ctx, chart, scope, start, end) -> Dict[str, Dict[str, Decimal]]:
    nets = await _nets(db, ctx, scope, *_within(start, end))
    return {"INCOME": {h: -v for h, v in nets.items() if chart.by_id[h].head_type == "INCOME"},
            "EXPENSE": {h: v for h, v in nets.items() if chart.by_id[h].head_type == "EXPENSE"}}


def _sum(values: Dict[str, Decimal]) -> Decimal:
    return sum(values.values(), ZERO)


async def income_expenditure(db, ctx, chart, scope, period, before) -> Dict:
    now = await _income(db, ctx, chart, scope, *period)
    then = await _income(db, ctx, chart, scope, *before) if before else {"INCOME": {}, "EXPENSE": {}}
    income = _section("INCOME", "Income", _groups(chart, now["INCOME"], then["INCOME"]), "Total income")
    expense = _section("EXPENSE", "Expenditure", _groups(chart, now["EXPENSE"], then["EXPENSE"]), "Total expenditure")
    result = _line("Surplus (or deficit, if negative)", _sum(now["INCOME"]) - _sum(now["EXPENSE"]),
                   _sum(then["INCOME"]) - _sum(then["EXPENSE"]), True)
    return {"sections": [income, expense], "totals": [result], "check": None}


async def _position(db, ctx, chart, scope, condition):
    nets = await _nets(db, ctx, scope, condition)
    assets = {h: v for h, v in nets.items() if chart.by_id[h].head_type == "ASSET"}
    owed = {h: -v for h, v in nets.items() if chart.by_id[h].head_type == "LIABILITY"}
    surplus = -sum((v for h, v in nets.items() if chart.by_id[h].head_type in ("INCOME", "EXPENSE")), ZERO)
    return owed, assets, surplus


async def balance_sheet(db, ctx, chart, scope, period, before) -> Dict:
    owed, assets, surplus = await _position(db, ctx, chart, scope, FinVoucher.voucher_date <= period[1])
    owed_then, assets_then, surplus_then = await _position(db, ctx, chart, scope, _opening(period[0]))
    liabilities = _groups(chart, owed, owed_then)
    if surplus or surplus_then:
        liabilities.append(_row("", "Surplus or deficit not yet moved to the municipal fund", surplus, surplus_then))
    holdings = _groups(chart, assets, assets_then)
    if scope and scope.office:
        # what the other offices put in, or took out: the city's own accounts have no such line
        with_others, with_then = _sum(assets) - _sum(owed) - surplus, _sum(assets_then) - _sum(owed_then) - surplus_then
        if with_others > 0 or with_then > 0:
            liabilities.append(_row("", "Owed to the other offices", max(with_others, ZERO), max(with_then, ZERO)))
        if with_others < 0 or with_then < 0:
            holdings.append(_row("", "Owed by the other offices", max(-with_others, ZERO), max(-with_then, ZERO)))
    left = _section("LIABILITY", "Municipal fund and liabilities", liabilities, "Total fund and liabilities")
    right = _section("ASSET", "Assets", holdings, "Total assets")
    agrees = left["total"]["current"] == right["total"]["current"] and left["total"]["previous"] == right["total"]["previous"]
    return {"sections": [left, right], "totals": [],
            "check": {"ok": agrees, "text": "The two sides agree" if agrees else "The two sides do not agree"}}


def _cash_ids(chart: Chart) -> List[str]:
    return [h.id for h in chart.by_id.values() if h.kind in CASH_KINDS]


async def _cash(db, ctx, chart, scope, condition) -> Decimal:
    nets = await _nets(db, ctx, scope, condition, FinVoucherLine.account_head_id.in_(_cash_ids(chart) or [""]))
    return _sum(nets)


async def _flows(db, ctx, chart, scope, period):
    """Money received and paid, under the account on the other side of each entry that touched cash or a bank."""
    cash = _cash_ids(chart) or [""]
    with_cash = (select(FinVoucherLine.voucher_id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                 .where(*_posted(ctx, scope), *_within(*period), FinVoucherLine.account_head_id.in_(cash)))
    rows = await db.execute(select(FinVoucherLine.account_head_id, func.sum(FinVoucherLine.credit), func.sum(FinVoucherLine.debit))
                            .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.voucher_id.in_(with_cash),
                                   FinVoucherLine.account_head_id.notin_(cash), *in_office(scope.office if scope else None))
                            .group_by(FinVoucherLine.account_head_id))
    received, paid = {}, {}
    for head, credit, debit in rows.all():
        received[head], paid[head] = money(credit or 0), money(debit or 0)
    came = went = ZERO
    if scope and scope.office:  # money this office took in or paid out for another
        left = await db.execute(select(func.sum(FinVoucherLine.debit - FinVoucherLine.credit)).where(
            FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.voucher_id.in_(with_cash), *in_office(scope.office))
            .group_by(FinVoucherLine.voucher_id))
        for value in (money(x or 0) for x in left.scalars().all()):
            came, went = came + max(value, ZERO), went + max(-value, ZERO)
    return received, paid, came, went


async def receipts_payments(db, ctx, chart, scope, period, before) -> Dict:
    received, paid, came, went = await _flows(db, ctx, chart, scope, period)
    received_then, paid_then, came_then, went_then = await _flows(db, ctx, chart, scope, before) if before else ({}, {}, ZERO, ZERO)
    opening = await _cash(db, ctx, chart, scope, _opening(period[0]))
    closing = await _cash(db, ctx, chart, scope, FinVoucher.voucher_date <= period[1])
    opening_then = await _cash(db, ctx, chart, scope, _opening(before[0])) if before else ZERO
    closing_then = await _cash(db, ctx, chart, scope, FinVoucher.voucher_date <= before[1]) if before else ZERO
    money_in, money_out = _groups(chart, received, received_then), _groups(chart, paid, paid_then)
    if came or came_then:
        money_in.append(_row("", "Received for the other offices", came, came_then))
    if went or went_then:
        money_out.append(_row("", "Paid for the other offices", went, went_then))
    receipts = _section("RECEIPTS", "Receipts", money_in, "Total receipts")
    payments = _section("PAYMENTS", "Payments", money_out, "Total payments")
    agrees = opening + receipts["total"]["current"] - payments["total"]["current"] == closing
    head = _section("OPENING", "Cash and bank at the start", [_row("", "Cash, cheques in hand, bank and gateway", opening, opening_then)],
                    "Opening balance")
    return {"sections": [head, receipts, payments], "totals": [_line("Cash and bank at the end", closing, closing_then, True)],
            "check": {"ok": agrees, "text": "Opening plus receipts less payments gives the closing balance" if agrees
                      else "The closing balance does not follow from the receipts and payments"}}


async def _cash_flow(db, ctx, chart, scope, period, classes: Dict[str, Set[str]]):
    nets = await _nets(db, ctx, scope, *_within(*period))
    surplus = -sum((v for h, v in nets.items() if chart.by_id[h].head_type in ("INCOME", "EXPENSE")), ZERO)
    non_cash = sum((v for h, v in nets.items() if classes["nonCash"] & set(chart.ancestors(chart.by_id[h]))), ZERO)
    buckets: Dict[str, Dict[str, Decimal]] = {"operating": {}, "investing": {}, "financing": {}}
    for head_id, value in nets.items():
        head = chart.by_id[head_id]
        if head.head_type not in ("ASSET", "LIABILITY") or head.kind in CASH_KINDS:
            continue
        codes = set(chart.ancestors(head))
        key = "investing" if codes & classes["investing"] else "financing" if codes & classes["financing"] else "operating"
        buckets[key][head_id] = -value  # money tied up in an asset, or raised through a liability
    return surplus, non_cash, buckets, _sum(nets) if scope and scope.office else ZERO


async def cash_flow(db, ctx, chart, scope, period, before) -> Dict:
    setup = await get_setting(db, ctx.tenant_id, "statements.cashFlow")
    classes = {key: set(setup.get(key) or []) for key in ("investing", "financing", "nonCash")}
    empty = (ZERO, ZERO, {"operating": {}, "investing": {}, "financing": {}}, ZERO)
    surplus, non_cash, now, others = await _cash_flow(db, ctx, chart, scope, period, classes)
    surplus_then, non_cash_then, then, others_then = await _cash_flow(db, ctx, chart, scope, before, classes) if before else empty
    operating = [_row("", "Surplus or deficit for the period", surplus, surplus_then)]
    if non_cash or non_cash_then:
        operating.append(_row("", "Add: charges that moved no money", non_cash, non_cash_then))
    operating += [{**g, "name": f"Change in {g['name'][:1].lower()}{g['name'][1:]}"} for g in _groups(chart, now["operating"], then["operating"])]
    if others or others_then:
        operating.append(_row("", "Change in the account with the other offices", others, others_then))
    investing = [{**g, "name": f"Change in {g['name'][:1].lower()}{g['name'][1:]}"} for g in _groups(chart, now["investing"], then["investing"])]
    if non_cash or non_cash_then:
        investing.append(_row("", "Less: charges that moved no money", -non_cash, -non_cash_then))
    financing = [{**g, "name": f"Change in {g['name'][:1].lower()}{g['name'][1:]}"} for g in _groups(chart, now["financing"], then["financing"])]
    sections = [_section("OPERATING", "From running the city", operating, "Cash from running the city"),
                _section("INVESTING", "From assets and investments", investing, "Cash from assets and investments"),
                _section("FINANCING", "From grants and borrowing", financing, "Cash from grants and borrowing")]
    change = _total("Change in cash and bank", [s["total"] for s in sections], True)
    opening = await _cash(db, ctx, chart, scope, _opening(period[0]))
    closing = await _cash(db, ctx, chart, scope, FinVoucher.voucher_date <= period[1])
    opening_then = await _cash(db, ctx, chart, scope, _opening(before[0])) if before else ZERO
    closing_then = await _cash(db, ctx, chart, scope, FinVoucher.voucher_date <= before[1]) if before else ZERO
    agrees = opening + change["current"] == closing
    warning = None if classes["investing"] or classes["financing"] else (
        "No accounts are marked as investing or financing yet, so everything shows as running the city.")
    return {"sections": sections, "warning": warning,
            "totals": [change, _line("Cash and bank at the start", opening, opening_then), _line("Cash and bank at the end", closing, closing_then, True)],
            "check": {"ok": agrees, "text": "The change agrees with the cash and bank balances" if agrees
                      else "The change does not agree with the cash and bank balances"}}


BUILDERS = {"income-expenditure": income_expenditure, "balance-sheet": balance_sheet, "receipts-payments": receipts_payments,
            "cash-flow": cash_flow}


def _numbers(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers(v) for v in value]
    return value


async def build(db: AsyncSession, ctx: FinContext, kind: str, year_id: Optional[str], fund_id: Optional[str],
                office_id: Optional[str] = None) -> Dict:
    ctx.require("statements.view")
    if kind not in BUILDERS:
        raise not_found("There is no such statement.")
    now = today()
    stmt = select(FinYear).where(FinYear.tenant_id == ctx.tenant_id)
    stmt = stmt.where(FinYear.id == year_id) if year_id else stmt.where(FinYear.start_date <= now, FinYear.end_date >= now)
    year = await db.scalar(stmt)
    if year is None:
        raise bad_request("Open a financial year first, under Setup, Financial years.")
    if year.start_date > now:
        raise bad_request(f"{year.code} has not started.")
    fund = None
    if fund_id:
        fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == fund_id))
        if fund is None:
            raise bad_request("Choose a fund.")
    previous = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.end_date == year.start_date - DAY))
    period = (year.start_date, min(year.end_date, now))
    before = (previous.start_date, previous.end_date) if previous else None
    chart = await _chart(db, ctx)
    office = await office_of(db, ctx.tenant_id, office_id)
    body = await BUILDERS[kind](db, ctx, chart, Scope(fund_id or None, office), period, before)
    closed = bool(await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == year.id, FinYearClose.status == "CLOSED").limit(1)))
    point = kind == "balance-sheet"
    columns = [f"At {_date(period[1])}" if point else f"{year.code}" + ("" if period[1] == year.end_date else f" to {_date(period[1])}"),
               (f"At the start, {_date(year.start_date)}" if point else previous.code if previous else "Year before")]
    notes = (await get_setting(db, ctx.tenant_id, "statements.notes")).get(year.code, "")
    return {"kind": kind, "title": TITLES[kind], "yearId": year.id, "yearCode": year.code, "from": period[0], "to": period[1],
            "fundName": fund.name if fund else "All funds together", "officeName": office.name if office else None, "closed": closed, "columns": columns,
            "hasPrevious": point or previous is not None, "notes": notes, "warning": None,
            "sample": await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE", **_numbers(body)}


# ------------------------------------------------------------------------------------------------
# Setup and notes (before the statement routes, which would otherwise take their paths)
# ------------------------------------------------------------------------------------------------

async def _cash_flow_setup(db: AsyncSession, ctx: FinContext) -> Dict:
    setup = await get_setting(db, ctx.tenant_id, "statements.cashFlow")
    chart = await _chart(db, ctx)

    def named(codes):
        return [{"code": c, "name": chart.by_code[c].name} for c in codes if c in chart.by_code]

    return {key: named(setup.get(key) or []) for key in ("investing", "financing", "nonCash")}


@router.get("/statements/setup")
async def statement_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("statements.view")
    return await _cash_flow_setup(db, ctx)


@router.put("/statements/setup")
async def change_statement_setup(payload: CashFlowSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Which accounts or groups count as investing, as financing, and as charges that move no money."""
    ctx.require("statements.manage")
    chart = await _chart(db, ctx)
    value = {"investing": payload.investing, "financing": payload.financing, "nonCash": payload.non_cash}
    for key, codes in value.items():
        wanted = ("EXPENSE",) if key == "nonCash" else ("ASSET", "LIABILITY")
        for code in codes:
            head = chart.by_code.get(code)
            if head is None or head.head_type not in wanted:
                raise bad_request(f"{code} is not an account that can be listed under {'charges without money' if key == 'nonCash' else key}.")
    if set(payload.investing) & set(payload.financing):
        raise bad_request("An account cannot be both investing and financing.")
    before = await get_setting(db, ctx.tenant_id, "statements.cashFlow")
    set_setting(db, ctx.tenant_id, "statements.cashFlow", value, ctx.username, "Cash flow classification changed")
    audit(db, ctx, "CASH_FLOW_SETUP", "settings", None, before, value)
    await db.commit()
    return await _cash_flow_setup(db, ctx)


@router.put("/statements/notes")
async def change_notes(payload: NotesIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("statements.manage")
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == payload.year_id))
    if year is None:
        raise bad_request("Choose a financial year.")
    notes = await get_setting(db, ctx.tenant_id, "statements.notes")
    set_setting(db, ctx.tenant_id, "statements.notes", {**notes, year.code: payload.text}, ctx.username, f"Notes for {year.code}")
    audit(db, ctx, "STATEMENT_NOTES", "year", year.id)
    await db.commit()
    return {"yearId": year.id, "text": payload.text}


@router.get("/statements/{kind}")
async def statement(kind: str, year_id: Optional[str] = Query(None, alias="yearId"), fund_id: Optional[str] = Query(None, alias="fundId"),
                    office_id: Optional[str] = Query(None, alias="officeId"),
                    ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    return await build(db, ctx, kind, year_id, fund_id, office_id)


@router.get("/statements/{kind}/export")
async def export_statement(kind: str, year_id: Optional[str] = Query(None, alias="yearId"), fund_id: Optional[str] = Query(None, alias="fundId"),
                    office_id: Optional[str] = Query(None, alias="officeId"),
                           ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    s = await build(db, ctx, kind, year_id, fund_id, office_id)
    notes = (["SAMPLE CHART - not the city's official chart of accounts"] if s["sample"] else []) + [
        f"{s['title']}, {s['yearCode']}, {s['fundName']}" + (f", {s['officeName']}" if s["officeName"] else ""), f"From {s['from']} to {s['to']}",
        "Closed accounts" if s["closed"] else "Provisional: the year is not closed"]
    body: List[List] = []

    def put(code, name, row):
        body.append([code, name, f"{row['current']:.2f}", f"{row['previous']:.2f}"])

    for section in s["sections"]:
        body.append(["", section["label"].upper(), "", ""])
        for row in section["rows"]:
            put(row["code"], row["name"], row)
            for account in row["accounts"]:
                put(account["code"], "    " + account["name"], account)
        put("", section["total"]["label"], section["total"])
    for total in s["totals"]:
        put("", total["label"], total)
    if s["notes"]:
        body += [["", "", "", ""], ["", "NOTES", "", ""]] + [["", line, "", ""] for line in s["notes"].splitlines()]
    return csv_response(f"{kind}-{s['yearCode']}.csv", ["code", "particulars", s["columns"][0], s["columns"][1]], body, notes)
