"""
Closing the books. Month end (FIN-F23): what must and should be done before a month is closed, and accruals or prepayments that
undo themselves on the first day of the next month. Year end (FIN-F24): provisions for bills still arriving up to the state's
cut-off, then a close that one person asks for and another approves, which moves each fund's income and expenditure into its
municipal fund balance, closes the last month and carries the open orders into the next year. Balances need no separate opening
entry: the ledger carries them forward.

Where offices keep their own accounts, each office's income and expenditure moves to the municipal fund in that office's accounts,
and the close keeps what each office owed the others: the amounts eliminated to make the city's accounts.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, reversed_lines
from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAccrual, FinBankAccount, FinBill, FinBillLine, FinCarryForward, FinCommitment, FinFund, FinPeriod,
    FinReconciliation, FinSourceLink, FinVendor, FinVoucher, FinVoucherLine, FinYear, FinYearClose,
)
from app.db.fin_office_models import FinCloseOffice, FinLineCode
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import AccrualIn, CloseSetupIn, OptionalRemark, ProvisionIn, ReasonBody, YearCloseIn
from .budget import billed_against
from .codes import by_office, offices
from .common import FinContext, audit, fin_context, get_setting, next_number, set_setting
from .liabilities import not_valued
from .masters import module_balance_heads
from .posting import begin_date
from .sources import MODULES
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS, _lines_of, new_voucher, submit_voucher, write_to_books

router = APIRouter()
ZERO = Decimal("0.00")
DAY = datetime.timedelta(days=1)
LIVE = ("DRAFT", "SUBMITTED", "POSTED", "REJECTED")


def _date(value: datetime.date) -> str:
    return value.strftime("%d %b %Y")


def _month(code: str) -> str:
    return datetime.datetime.strptime(code, "%Y-%m").strftime("%B %Y")


async def _year(db: AsyncSession, ctx: FinContext, year_id: str) -> FinYear:
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == year_id))
    if year is None:
        raise not_found("This financial year was not found.")
    return year


async def _next_year(db: AsyncSession, year: FinYear) -> Optional[FinYear]:
    return await db.scalar(select(FinYear).where(FinYear.tenant_id == year.tenant_id, FinYear.start_date == year.end_date + DAY))


async def year_closed(db: AsyncSession, year_id: str) -> bool:
    return bool(await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == year_id, FinYearClose.status == "CLOSED").limit(1)))


# ------------------------------------------------------------------------------------------------
# The checks before a month is closed
# ------------------------------------------------------------------------------------------------

def _check(key: str, label: str, ok: bool, blocking: bool, detail: str = "", count: int = 0, section: str = "") -> Dict:
    return {"key": key, "label": label, "ok": ok, "blocking": blocking, "detail": "" if ok else detail, "count": 0 if ok else count,
            "section": section}


async def unreconciled(db: AsyncSession, ctx: FinContext, start: datetime.date, end: datetime.date) -> List[str]:
    """Bank accounts that had entries between the dates and have no approved reconciliation reaching the last of them."""
    out = []
    banks = (await db.execute(select(FinBankAccount, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinBankAccount.account_head_id)
                              .where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.is_active.is_(True)))).all()
    for bank, head in banks:
        moved = await db.scalar(select(FinVoucherLine.id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id).where(
            FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == head.id, FinVoucher.status == "POSTED",
            FinVoucher.voucher_date >= start, FinVoucher.voucher_date <= end).limit(1))
        if not moved:
            continue
        if not await db.scalar(select(FinReconciliation.id).where(
                FinReconciliation.tenant_id == ctx.tenant_id, FinReconciliation.bank_account_id == bank.id,
                FinReconciliation.status == "APPROVED", FinReconciliation.as_of >= end).limit(1)):
            out.append(head.name)
    return out


async def month_checks(db: AsyncSession, ctx: FinContext, period: FinPeriod) -> List[Dict]:
    year = await db.scalar(select(FinYear).where(FinYear.id == period.year_id))
    dated = (FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.voucher_date >= period.start_date, FinVoucher.voucher_date <= period.end_date)

    async def vouchers(*statuses) -> int:
        return await db.scalar(select(func.count(FinVoucher.id)).where(*dated, FinVoucher.status.in_(statuses))) or 0

    earlier = await db.scalar(select(FinPeriod.month).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN",
                                                            FinPeriod.end_date < period.start_date).order_by(FinPeriod.start_date).limit(1))
    waiting, drafts = await vouchers("SUBMITTED"), await vouchers("DRAFT", "REJECTED")
    missing = await unreconciled(db, ctx, period.start_date, period.end_date)
    required = bool(await get_setting(db, ctx.tenant_id, "closing.requireReconciliation"))
    out = [
        _check("ENDED", "The month has ended", period.end_date < today(), True, f"It runs until {_date(period.end_date)}."),
        _check("EARLIER", "Earlier months are closed", not earlier, True, f"{_month(earlier) if earlier else ''} is still open.", 1, "years"),
        _check("APPROVALS", "No vouchers are waiting for approval", not waiting, True,
               f"{waiting} voucher(s) dated in this month are waiting. Approve or reject them.", waiting, "approvals"),
        _check("RECONCILIATION", "Bank accounts are reconciled to the month end", not missing, required,
               "Not yet reconciled: " + ", ".join(missing) + ".", len(missing), "reconciliation"),
    ]
    if period.end_date == year.end_date:
        out.append(_check("YEAR_END", "The last month of the year", False, True, "It is closed by the year-end close, not on its own.", 0, "closing"))
    pending = 0
    begin = await begin_date(db, ctx.tenant_id)
    if begin:
        for module in MODULES.values():
            if await module.linked(db, ctx.tenant_id):
                pending += await module.pending_count(db, ctx.tenant_id, begin)
    suspense = await db.scalar(select(func.count(FinSourceLink.id)).where(
        FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.suspense_json.isnot(None), FinSourceLink.suspense_cleared_by.is_(None),
        FinSourceLink.entry_date <= period.end_date)) or 0
    bills = await db.scalar(select(func.count(FinBill.id)).where(
        FinBill.tenant_id == ctx.tenant_id, FinBill.status.in_(("DRAFT", "SUBMITTED", "RETURNED")),
        FinBill.invoice_date >= period.start_date, FinBill.invoice_date <= period.end_date)) or 0
    out += [
        _check("DRAFTS", "No unfinished vouchers are dated in the month", not drafts, False,
               f"{drafts} draft or returned voucher(s). Once the month is closed they need another date.", drafts, "vouchers"),
        _check("POSTINGS", "Module money is posted", not pending, False, f"{pending} module record(s) are waiting to post.", pending, "postings"),
        _check("SUSPENSE", "Nothing is waiting in suspense", not suspense, False, f"{suspense} record(s) have no account yet.", suspense, "postings"),
        _check("BILLS", "Bills dated in the month are passed", not bills, False,
               f"{bills} bill(s) are not passed. Record an accrual for expense that belongs to this month.", bills, "bills"),
    ]
    return out


async def _period(db: AsyncSession, ctx: FinContext, period_id: str) -> FinPeriod:
    row = await db.scalar(select(FinPeriod).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.id == period_id))
    if row is None:
        raise not_found("This month was not found.")
    return row


@router.get("/closing/months/{period_id}")
async def month(period_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("close.view")
    period = await _period(db, ctx, period_id)
    checks = await month_checks(db, ctx, period)
    blocked = any(c["blocking"] and not c["ok"] for c in checks)
    return {"id": period.id, "month": period.month, "startDate": period.start_date, "endDate": period.end_date, "status": period.status,
            "changedBy": period.changed_by, "changedAt": period.changed_at, "reason": period.change_reason, "checks": checks,
            "canClose": period.status == "OPEN" and not blocked and ctx.can("period.close"),
            "canReopen": period.status == "CLOSED" and ctx.can("period.reopen") and not await year_closed(db, period.year_id)}


# ------------------------------------------------------------------------------------------------
# Closing rules
# ------------------------------------------------------------------------------------------------

async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    head_id = await get_setting(db, ctx.tenant_id, "closing.provisionHeadId")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == head_id)) if head_id else None
    return {"requireReconciliation": bool(await get_setting(db, ctx.tenant_id, "closing.requireReconciliation")),
            "billCutoff": await get_setting(db, ctx.tenant_id, "closing.billCutoff"),
            "provisionHead": {"id": head.id, "code": head.code, "name": head.name} if head else None}


@router.get("/closing/setup")
async def closing_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("close.view")
    return await _setup(db, ctx)


@router.put("/closing/setup")
async def change_closing_setup(payload: CloseSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("period.close")
    month_no, day_no = (int(x) for x in payload.bill_cutoff.split("-"))
    try:
        datetime.date(2027, month_no, day_no)
    except ValueError:
        raise bad_request("That day does not exist.")
    if payload.provision_head_id:
        head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id,
                                                            FinAccountHead.id == payload.provision_head_id))
        if head is None or head.head_type != "LIABILITY" or not head.is_posting or not head.is_active:
            raise bad_request("Provisions are held in a liability account that takes entries.")
    before = await _setup(db, ctx)
    for key, value in (("closing.requireReconciliation", payload.require_reconciliation), ("closing.billCutoff", payload.bill_cutoff),
                       ("closing.provisionHeadId", payload.provision_head_id)):
        set_setting(db, ctx.tenant_id, key, value, ctx.username, payload.reason)
    audit(db, ctx, "CLOSING_RULES_CHANGED", "settings", None, before, payload.model_dump())
    await db.commit()
    return await _setup(db, ctx)


# ------------------------------------------------------------------------------------------------
# Accruals, prepayments and provisions: entries that undo themselves
# ------------------------------------------------------------------------------------------------

async def make_accrual(db: AsyncSession, ctx: FinContext, *, voucher_date: datetime.date, fund_id: str, narration: str, lines: List[Dict],
                       reference: Optional[str], kind: str, source_key: str, bill_id: Optional[str] = None) -> FinVoucher:
    """A journal sent for approval that reverses on the first day of the next month once approved. The caller commits."""
    following = (voucher_date.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    if following > today():
        raise bad_request("Accruals are recorded once the month has ended, so that they can be reversed on the first day of the next one.")
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(
        FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id.in_([x["account_head_id"] for x in lines])))).scalars().all()}
    held = set((await db.execute(module_balance_heads(ctx.tenant_id))).scalars().all())
    for line in lines:
        head = heads.get(line["account_head_id"])
        if head is not None and head.kind in CASH_KINDS:
            raise bad_request("An accrual moves no money, so it cannot use a cash or bank account.")
        if head is not None and head.id in held:
            raise bad_request(f"{head.name} holds a module's balances, so it is filled by module postings only.")
    voucher = await new_voucher(db, ctx, voucher_type="JOURNAL", fund_id=fund_id, voucher_date=voucher_date, narration=narration,
                                reference=reference, source_module="ACCRUAL", source_key=source_key, lines=lines)
    await submit_voucher(db, ctx, voucher)
    db.add(FinAccrual(tenant_id=ctx.tenant_id, voucher_id=voucher.id, kind=kind, bill_id=bill_id, reverse_on=following))
    await db.flush()
    return voucher


@router.post("/closing/accruals", status_code=201)
async def create_accrual(payload: AccrualIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    voucher = await make_accrual(db, ctx, voucher_date=payload.voucher_date, fund_id=payload.fund_id, narration=payload.narration,
                                 reference=payload.reference, kind="ACCRUAL",
                                 source_key=f"ACCRUAL:{await next_number(db, ctx.tenant_id, 'accrual')}",
                                 lines=[line.model_dump() for line in payload.lines])
    await db.commit()
    return {"voucherId": voucher.id, "number": voucher.draft_no}


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    """The second half of an accrual: approved together with the first, it posts on the first day of the next month."""
    row = await db.scalar(select(FinAccrual).where(FinAccrual.tenant_id == ctx.tenant_id, FinAccrual.voucher_id == voucher.id,
                                                   FinAccrual.reversal_voucher_id.is_(None)))
    if row is None:
        return
    reversal = await new_voucher(db, ctx, voucher_type="JOURNAL", fund_id=voucher.fund_id, voucher_date=row.reverse_on,
                                 narration=f"Reversal of {voucher.voucher_no} at the start of the next month: {voucher.narration}"[:1000],
                                 reference=voucher.voucher_no, reversal_of_id=voucher.id, source_module="ACCRUAL",
                                 source_key=f"ACCRUAL-REV:{voucher.id}", lines=reversed_lines(await _lines_of(db, voucher.id)))
    reversal.prepared_by, reversal.submitted_at = voucher.prepared_by, voucher.submitted_at
    row.reversal_voucher_id = reversal.id
    await write_to_books(db, ctx, reversal, voucher.decided_by)


async def _closing_guard(db: AsyncSession, ctx: FinContext, original: FinVoucher) -> Optional[str]:
    if original.voucher_type == "CLOSING":
        return "This is a year-end closing entry. Reopen the year under Month and year close instead."
    return None


POSTED_HOOKS.append(_on_posted)
REVERSAL_GUARDS.append(_closing_guard)


@router.get("/closing/accruals")
async def list_accruals(search: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("close.view")
    stmt = (select(FinAccrual, FinVoucher, FinBill.bill_no).join(FinVoucher, FinVoucher.id == FinAccrual.voucher_id)
            .outerjoin(FinBill, FinBill.id == FinAccrual.bill_id)
            .where(FinAccrual.tenant_id == ctx.tenant_id, FinVoucher.status != "DISCARDED"))
    if kind:
        stmt = stmt.where(FinAccrual.kind == kind)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVoucher.narration.ilike(like), FinVoucher.voucher_no.ilike(like), FinVoucher.draft_no.ilike(like),
                              FinBill.bill_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date.desc(), FinVoucher.prepared_at.desc()), skip, limit)
    items = []
    for accrual, voucher, bill_no in rows:
        reversal = await db.scalar(select(FinVoucher).where(FinVoucher.id == accrual.reversal_voucher_id)) if accrual.reversal_voucher_id else None
        items.append({"id": accrual.id, "kind": accrual.kind, "voucherId": voucher.id, "number": voucher.voucher_no or voucher.draft_no,
                      "voucherDate": voucher.voucher_date, "narration": voucher.narration, "total": float(voucher.total), "status": voucher.status,
                      "reverseOn": accrual.reverse_on, "billNo": bill_no,
                      "reversal": {"id": reversal.id, "number": reversal.voucher_no} if reversal else None})
    return page(items, total, skip, limit)


async def _cutoff(db: AsyncSession, ctx: FinContext, year: FinYear) -> datetime.date:
    month_no, day_no = (int(x) for x in (await get_setting(db, ctx.tenant_id, "closing.billCutoff")).split("-"))
    try:
        found = datetime.date(year.end_date.year, month_no, day_no)
    except ValueError:  # 29 February in a short year
        found = datetime.date(year.end_date.year, month_no, 28)
    return found if found > year.end_date else found.replace(year=found.year + 1)


def _provision_candidates(ctx: FinContext, year: FinYear, cutoff: datetime.date):
    """Bills of the year that its books do not carry: dated in it, received by the cut-off, and not passed before it ended."""
    in_books = exists().where(FinVoucher.id == FinBill.voucher_id, FinVoucher.voucher_date <= year.end_date)
    provided = exists().where(and_(FinAccrual.bill_id == FinBill.id, FinAccrual.voucher_id == FinVoucher.id, FinVoucher.status.in_(LIVE)))
    return (select(FinBill, FinVendor.name).join(FinVendor, FinVendor.id == FinBill.vendor_id)
            .where(FinBill.tenant_id == ctx.tenant_id, FinBill.status.in_(("DRAFT", "SUBMITTED", "RETURNED", "PASSED")),
                   FinBill.invoice_date >= year.start_date, FinBill.invoice_date <= year.end_date, FinBill.received_date <= cutoff,
                   ~in_books, ~provided))


@router.get("/closing/years/{year_id}/provisions")
async def provision_candidates(year_id: str, search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                               limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context),
                               db: AsyncSession = Depends(get_read_db)):
    ctx.require("close.view")
    year = await _year(db, ctx, year_id)
    stmt = _provision_candidates(ctx, year, await _cutoff(db, ctx, year))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBill.bill_no.ilike(like), FinBill.invoice_no.ilike(like), FinBill.narration.ilike(like), FinVendor.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinBill.invoice_date, FinBill.bill_no), skip, limit)
    return page([{"id": b.id, "billNo": b.bill_no, "vendorName": name, "narration": b.narration, "invoiceDate": b.invoice_date,
                  "receivedDate": b.received_date, "amount": float(b.gross), "status": b.status} for b, name in rows], total, skip, limit)


@router.post("/closing/years/{year_id}/provisions", status_code=201)
async def make_provisions(year_id: str, payload: ProvisionIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """One journal per bill, dated the last day of the year and reversed on the first day of the next."""
    ctx.require("voucher.prepare")
    year = await _year(db, ctx, year_id)
    if today() <= year.end_date:
        raise bad_request(f"Provisions are made after the year ends on {_date(year.end_date)}.")
    head_id = await get_setting(db, ctx.tenant_id, "closing.provisionHeadId")
    if not head_id:
        raise bad_request("Choose the account that holds provisions first, under Closing rules.")
    found = {b.id: (b, name) for b, name in (await db.execute(
        _provision_candidates(ctx, year, await _cutoff(db, ctx, year)).where(FinBill.id.in_(payload.bill_ids)))).all()}
    if any(i not in found for i in payload.bill_ids):
        raise conflict("One of these bills already has a provision or no longer needs one. Refresh the list.")
    made = []
    for bill_id in dict.fromkeys(payload.bill_ids):
        bill, vendor = found[bill_id]
        charged = (await db.execute(select(FinBillLine).where(FinBillLine.bill_id == bill.id))).scalars().all()
        owed: Dict[str, Decimal] = {}
        lines = []
        for x in charged:
            lines.append({"account_head_id": x.account_head_id, "function_id": x.function_id, "ward_id": x.ward_id, "debit": x.amount,
                          "credit": ZERO, "narration": None})
            owed[x.function_id] = owed.get(x.function_id, ZERO) + x.amount
        lines += [{"account_head_id": head_id, "function_id": function, "ward_id": None, "debit": ZERO, "credit": amount, "narration": None}
                  for function, amount in owed.items()]
        voucher = await make_accrual(db, ctx, voucher_date=year.end_date, fund_id=bill.fund_id, reference=bill.bill_no, kind="PROVISION",
                                     bill_id=bill.id, source_key=f"PROVISION:{bill.id}:{await next_number(db, ctx.tenant_id, 'provision')}",
                                     narration=f"Provision for bill {bill.bill_no} of {vendor}: {bill.narration}"[:1000], lines=lines)
        made.append(voucher.draft_no)
    await db.commit()
    return {"made": len(made), "numbers": made}


# ------------------------------------------------------------------------------------------------
# The year-end close
# ------------------------------------------------------------------------------------------------

async def _result_balances(db: AsyncSession, ctx: FinContext, year: FinYear):
    """(fund id, head id, function id, office id) -> debits less credits still standing on income and expenditure at the end of the year."""
    L, V = FinVoucherLine, FinVoucher
    rows = await db.execute(select(V.fund_id, L.account_head_id, L.function_id, FinLineCode.office_id, FinAccountHead.head_type, func.sum(L.debit - L.credit))
                            .join(V, V.id == L.voucher_id).join(FinAccountHead, FinAccountHead.id == L.account_head_id)
                            .outerjoin(FinLineCode, FinLineCode.voucher_line_id == L.id)
                            .where(L.tenant_id == ctx.tenant_id, V.status == "POSTED", V.voucher_date <= year.end_date,
                                   FinAccountHead.head_type.in_(("INCOME", "EXPENSE")))
                            .group_by(V.fund_id, L.account_head_id, L.function_id, FinLineCode.office_id, FinAccountHead.head_type))
    return [(fund, head, function, office, kind, money(net or 0)) for fund, head, function, office, kind, net in rows.all() if money(net or 0) != 0]


async def year_figures(db: AsyncSession, ctx: FinContext, year: FinYear) -> List[Dict]:
    funds = {f.id: f for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id))).scalars().all()}
    totals: Dict[str, Dict[str, Decimal]] = {}
    for fund, _, _, _, kind, net in await _result_balances(db, ctx, year):
        row = totals.setdefault(fund, {"INCOME": ZERO, "EXPENSE": ZERO})
        row[kind] += -net if kind == "INCOME" else net
    return [{"fundId": f, "fundCode": funds[f].code, "fundName": funds[f].name, "income": float(t["INCOME"]), "expense": float(t["EXPENSE"]),
             "surplus": float(t["INCOME"] - t["EXPENSE"])} for f, t in sorted(totals.items(), key=lambda x: funds[x[0]].code)]


async def office_figures(db: AsyncSession, ctx: FinContext, year: FinYear) -> List[Dict]:
    """What each office earned and spent in the year and how it stands with the others at the end; nothing where offices keep no accounts."""
    known = await offices(db, ctx.tenant_id)
    if known.head is None or not known.used_on(year.end_date):
        return []
    kinds = dict((await db.execute(select(FinAccountHead.id, FinAccountHead.head_type).where(FinAccountHead.tenant_id == ctx.tenant_id))).all())
    found = {o.id: {"id": o.id, "name": o.name, "isHead": o.is_head, "income": ZERO, "expense": ZERO, "withOthers": ZERO}
             for o in sorted(known.by_id.values(), key=lambda o: (not o.is_head, o.code))}
    for office, head, net in await by_office(db, ctx.tenant_id, FinVoucher.voucher_date <= year.end_date):
        row = found[office or known.head.id]
        row["withOthers"] -= net
        if kinds[head] == "INCOME":
            row["income"] -= net
        elif kinds[head] == "EXPENSE":
            row["expense"] += net
    return [{**r, "income": float(r["income"]), "expense": float(r["expense"]), "withOthers": float(r["withOthers"])} for r in found.values()]


async def _kept_offices(db: AsyncSession, close: FinYearClose) -> List[Dict]:
    return [{"id": o.office_id, "name": o.office_name, "income": float(o.income), "expense": float(o.expense), "withOthers": float(o.with_others)}
            for o in (await db.execute(select(FinCloseOffice).where(FinCloseOffice.year_close_id == close.id)
                                       .order_by(FinCloseOffice.office_name))).scalars().all()]


async def _municipal_head(db: AsyncSession, ctx: FinContext) -> Optional[FinAccountHead]:
    return await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.kind == "MUNICIPAL_FUND",
                                                        FinAccountHead.is_posting.is_(True), FinAccountHead.is_active.is_(True))
                           .order_by(FinAccountHead.code).limit(1))


async def year_checks(db: AsyncSession, ctx: FinContext, year: FinYear) -> List[Dict]:
    cutoff = await _cutoff(db, ctx, year)
    periods = (await db.execute(select(FinPeriod).where(FinPeriod.year_id == year.id).order_by(FinPeriod.start_date))).scalars().all()
    still_open = [p.month for p in periods[:-1] if p.status == "OPEN"]
    waiting = await db.scalar(select(func.count(FinVoucher.id)).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "SUBMITTED",
        FinVoucher.voucher_date >= year.start_date, FinVoucher.voucher_date <= year.end_date)) or 0
    previous = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.end_date == year.start_date - DAY))
    bills = await db.scalar(select(func.count()).select_from(_provision_candidates(ctx, year, cutoff).subquery())) or 0
    missing = await unreconciled(db, ctx, year.start_date, year.end_date)
    required = bool(await get_setting(db, ctx.tenant_id, "closing.requireReconciliation"))
    unvalued = await not_valued(db, ctx.tenant_id, year.end_date)
    between = [o["withOthers"] for o in await office_figures(db, ctx, year)]
    return ([] if not between else [
        _check("OFFICES", f"The accounts of the {len(between)} offices cancel out", sum((money(v) for v in between), ZERO) == ZERO, True,
               "What the offices owe each other does not add up to nothing.", 1, "consolidation")]) + [
        _check("ENDED", "The year has ended", today() > year.end_date, True, f"It runs until {_date(year.end_date)}."),
        _check("PREVIOUS", "The year before is closed", previous is None or await year_closed(db, previous.id), True,
               f"{previous.code if previous else ''} is not closed.", 1),
        _check("MONTHS", "Every month before the last is closed", not still_open, True, "Still open: " + ", ".join(_month(m) for m in still_open) + ".",
               len(still_open), "closing"),
        _check("APPROVALS", "No vouchers are waiting for approval", not waiting, True,
               f"{waiting} voucher(s) dated in the year are waiting, provisions included.", waiting, "approvals"),
        _check("NEXT", "The next year is open", await _next_year(db, year) is not None, True, "Open it under Setup, Financial years.", 1, "years"),
        _check("MUNICIPAL", "There is a municipal fund account", await _municipal_head(db, ctx) is not None, True,
               "Mark one account in the chart as the municipal fund balance.", 1, "chart"),
        _check("RECONCILIATION", "Bank accounts are reconciled to the year end", not missing, required,
               "Not yet reconciled: " + ", ".join(missing) + ".", len(missing), "reconciliation"),
        _check("CUTOFF", f"The cut-off for bills of the year has passed ({_date(cutoff)})", today() > cutoff, False,
               "Bills of the year may still arrive."),
        _check("PROVISIONS", "Bills of the year are all in its books", not bills, False,
               f"{bills} bill(s) are not in its books yet." if today() <= year.end_date else f"{bills} bill(s) need a provision.",
               bills, "closing" if today() > year.end_date else "bills"),
        _check("STAFF", "Pension and leave are valued at the year end", not unvalued, False,
               "Not yet valued: " + ", ".join(unvalued) + ".", len(unvalued), "staff-liabilities"),
    ]


def _close_dict(ctx: FinContext, c: FinYearClose) -> Dict:
    mine = c.prepared_by == ctx.username
    waiting = c.status == "PREPARED"
    return {"id": c.id, "status": c.status, "note": c.note, "figures": loads(c.figures_json, []), "preparedBy": c.prepared_by,
            "preparedAt": c.prepared_at, "decidedBy": c.decided_by, "decidedAt": c.decided_at, "remark": c.remark,
            "canApprove": waiting and ctx.can("yearclose.approve") and not mine,
            "canReject": waiting and (mine or ctx.can("yearclose.approve")),
            "canReopen": c.status == "CLOSED" and ctx.can("period.reopen"),
            "blocker": "You asked for this, so someone else approves it." if waiting and mine and ctx.can("yearclose.approve") else None}


async def year_view(db: AsyncSession, ctx: FinContext, year: FinYear) -> Dict:
    close = await db.scalar(select(FinYearClose).where(FinYearClose.tenant_id == ctx.tenant_id, FinYearClose.year_id == year.id)
                            .order_by(FinYearClose.prepared_at.desc()).limit(1))
    closed = close is not None and close.status == "CLOSED"
    checks = [] if closed else await year_checks(db, ctx, year)
    blocked = any(c["blocking"] and not c["ok"] for c in checks)
    orders = (await db.execute(select(func.count(FinCommitment.id)).where(
        FinCommitment.tenant_id == ctx.tenant_id, FinCommitment.year_id == year.id, FinCommitment.status == "OPEN"))).scalar() or 0
    carried = 0
    if closed:
        carried = await db.scalar(select(func.count(FinCarryForward.id)).where(FinCarryForward.year_close_id == close.id)) or 0
    return {"id": year.id, "code": year.code, "startDate": year.start_date, "endDate": year.end_date, "closed": closed,
            "billCutoff": await _cutoff(db, ctx, year), "checks": checks,
            "figures": loads(close.figures_json, []) if closed else await year_figures(db, ctx, year),
            "offices": await _kept_offices(db, close) if closed else await office_figures(db, ctx, year),
            "openOrders": orders, "carriedOrders": carried, "close": _close_dict(ctx, close) if close else None,
            "canPrepare": ctx.can("yearclose.prepare") and not blocked and (close is None or close.status in ("REJECTED", "REOPENED"))}


@router.get("/closing/years/{year_id}")
async def get_year(year_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("close.view")
    return await year_view(db, ctx, await _year(db, ctx, year_id))


@router.post("/closing/years/{year_id}/close", status_code=201)
async def prepare_close(year_id: str, payload: YearCloseIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("yearclose.prepare")
    year = await _year(db, ctx, year_id)
    if await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == year.id, FinYearClose.status.in_(("PREPARED", "CLOSED"))).limit(1)):
        raise conflict("A close of this year is already waiting or done.")
    failed = [c for c in await year_checks(db, ctx, year) if c["blocking"] and not c["ok"]]
    if failed:
        raise conflict(f"The year cannot be closed yet. {failed[0]['label']}: {failed[0]['detail']}")
    row = FinYearClose(tenant_id=ctx.tenant_id, year_id=year.id, figures_json=dumps(await year_figures(db, ctx, year)), note=payload.note,
                       prepared_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "YEAR_CLOSE_ASKED", "year", year.id)
    await db.commit()
    return await year_view(db, ctx, year)


async def _close_row(db: AsyncSession, ctx: FinContext, close_id: str) -> FinYearClose:
    row = await db.scalar(select(FinYearClose).where(FinYearClose.tenant_id == ctx.tenant_id, FinYearClose.id == close_id).with_for_update())
    if row is None:
        raise not_found("This year-end close was not found.")
    return row


async def _last_month(db: AsyncSession, year: FinYear) -> FinPeriod:
    return await db.scalar(select(FinPeriod).where(FinPeriod.year_id == year.id, FinPeriod.end_date == year.end_date).with_for_update())


async def approve_close(db: AsyncSession, ctx: FinContext, row: FinYearClose, remark: Optional[str] = None) -> FinYear:
    if row.status != "PREPARED":
        raise conflict("This close is not waiting for approval.")
    if row.prepared_by == ctx.username:
        raise forbidden("You asked for this close, so someone else approves it.")
    year = await _year(db, ctx, row.year_id)
    failed = [c for c in await year_checks(db, ctx, year) if c["blocking"] and not c["ok"]]
    if failed:
        raise conflict(f"The year cannot be closed yet. {failed[0]['label']}: {failed[0]['detail']}")
    if loads(row.figures_json, []) != await year_figures(db, ctx, year):
        raise conflict("The books have changed since this close was asked for. Send it back and ask again.")
    for o in await office_figures(db, ctx, year):
        db.add(FinCloseOffice(tenant_id=ctx.tenant_id, year_close_id=row.id, office_id=o["id"], office_name=o["name"], income=money(o["income"]),
                              expense=money(o["expense"]), with_others=money(o["withOthers"])))
    municipal = await _municipal_head(db, ctx)
    balances = await _result_balances(db, ctx, year)
    for fund_id in sorted({b[0] for b in balances}):
        lines, moved = [], {}
        for _, head, function, office, _, net in (b for b in balances if b[0] == fund_id):
            lines.append({"account_head_id": head, "function_id": function, "ward_id": None, "debit": -net if net < 0 else ZERO,
                          "credit": net if net > 0 else ZERO, "narration": None, "office_id": office, "coded": True})
            moved[(function, office)] = moved.get((function, office), ZERO) + net
        lines += [{"account_head_id": municipal.id, "function_id": function, "ward_id": None, "debit": net if net > 0 else ZERO,
                   "credit": -net if net < 0 else ZERO, "narration": None, "office_id": office, "coded": True}
                  for (function, office), net in moved.items() if net != 0]
        voucher = await new_voucher(db, ctx, voucher_type="CLOSING", fund_id=fund_id, voucher_date=year.end_date,
                                    narration=f"Year-end close {year.code}: income and expenditure moved to the municipal fund",
                                    source_module="CLOSING", source_key=f"CLOSE:{row.id}:{fund_id}", lines=lines)
        voucher.prepared_by, voucher.submitted_at = row.prepared_by, row.prepared_at
        await write_to_books(db, ctx, voucher, ctx.username, remark)
    last = await _last_month(db, year)
    last.status, last.changed_by, last.changed_at, last.change_reason = "CLOSED", ctx.username, utcnow(), f"Year-end close {year.code}"
    following = await _next_year(db, year)
    used = await billed_against(db, ctx.tenant_id)
    for order in (await db.execute(select(FinCommitment).where(
            FinCommitment.tenant_id == ctx.tenant_id, FinCommitment.year_id == year.id, FinCommitment.status == "OPEN"))).scalars().all():
        db.add(FinCarryForward(tenant_id=ctx.tenant_id, year_close_id=row.id, commitment_id=order.id, from_year_id=year.id,
                               to_year_id=following.id, remaining=max(money(order.amount - used.get(order.id, ZERO)), ZERO)))
        order.year_id = following.id
    row.status, row.decided_by, row.decided_at, row.remark = "CLOSED", ctx.username, utcnow(), remark
    audit(db, ctx, "YEAR_CLOSED", "year", year.id, None, {"code": year.code})
    await db.flush()
    return year


@router.post("/closing/year-closes/{close_id}/approve")
async def approve_year_close(close_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context),
                             db: AsyncSession = Depends(get_write_db)):
    ctx.require("yearclose.approve")
    year = await approve_close(db, ctx, await _close_row(db, ctx, close_id), payload.remark)
    await db.commit()
    return await year_view(db, ctx, year)


@router.post("/closing/year-closes/{close_id}/reject")
async def reject_year_close(close_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    row = await _close_row(db, ctx, close_id)
    if row.status != "PREPARED":
        raise conflict("This close is not waiting for approval.")
    if row.prepared_by != ctx.username:
        ctx.require("yearclose.approve")
    row.status, row.decided_by, row.decided_at, row.remark = "REJECTED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "YEAR_CLOSE_SENT_BACK", "year", row.year_id, None, {"reason": payload.reason})
    await db.commit()
    return await year_view(db, ctx, await _year(db, ctx, row.year_id))


@router.post("/closing/year-closes/{close_id}/reopen")
async def reopen_year(close_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The commissioner opens a closed year again: its closing entries are reversed and the carried orders come back."""
    ctx.require("period.reopen")
    row = await _close_row(db, ctx, close_id)
    if row.status != "CLOSED":
        raise conflict("This year is not closed.")
    year = await _year(db, ctx, row.year_id)
    later = await db.scalar(select(FinPeriod.month).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "CLOSED",
                                                          FinPeriod.start_date > year.end_date).order_by(FinPeriod.start_date.desc()).limit(1))
    if later:
        raise conflict(f"Reopen the later months first: {later} is closed.")
    last = await _last_month(db, year)
    last.status, last.changed_by, last.changed_at, last.change_reason = "OPEN", ctx.username, utcnow(), payload.reason
    await db.flush()
    closings = (await db.execute(select(FinVoucher).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.source_key.like(f"CLOSE:{row.id}:%"), FinVoucher.reversed_by_id.is_(None)))).scalars().all()
    for original in closings:
        reversal = await new_voucher(db, ctx, voucher_type="CLOSING", fund_id=original.fund_id, voucher_date=year.end_date,
                                     narration=f"Year {year.code} reopened, {original.voucher_no} reversed: {payload.reason}"[:1000],
                                     reference=original.voucher_no, reversal_of_id=original.id, source_module="CLOSING",
                                     source_key=f"CLOSE-REV:{original.id}", lines=reversed_lines(await _lines_of(db, original.id)))
        reversal.prepared_by = original.prepared_by
        await write_to_books(db, ctx, reversal, ctx.username, payload.reason)
    for carried in (await db.execute(select(FinCarryForward).where(FinCarryForward.year_close_id == row.id))).scalars().all():
        order = await db.scalar(select(FinCommitment).where(FinCommitment.id == carried.commitment_id))
        if order.year_id == carried.to_year_id:
            order.year_id = carried.from_year_id
    row.status, row.decided_by, row.decided_at, row.remark = "REOPENED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "YEAR_REOPENED", "year", year.id, None, {"reason": payload.reason})
    await db.commit()
    return await year_view(db, ctx, year)
