"""
The books, read from posted vouchers only: ledger of an account, cash and bank accounts, trial balance, and the staff home
figures (FIN-F22 books core, F30 first slice).
"""
import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, balance_side
from app.core.module_kit import bad_request, not_found, page, paginate, today
from app.core.ptx_calc import financial_year_start, money
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAuditPara, FinBankMatch, FinBill, FinBudget, FinFunction, FinFund, FinGrantCertificate,
    FinPayment, FinPaymentItem, FinPayrollRun, FinPeriod, FinPublication, FinReappropriation, FinReconciliation, FinSourceLink,
    FinStatementLine, FinVendor, FinVoucher, FinVoucherLine, FinYear, FinYearClose,
)
from app.db.fin_office_models import FinOffice, FinStaffClaim
from app.db.session import get_read_db
from .codes import in_office, office_of
from .common import FinContext, csv_response, fin_context, get_setting
from .posting import begin_date
from .sources import MODULES

router = APIRouter()


def _posted(ctx: FinContext, fund_id: Optional[str], office: Optional[FinOffice] = None):
    """The conditions every figure in the books shares."""
    conditions = [FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED"]
    if fund_id:
        conditions.append(FinVoucher.fund_id == fund_id)
    return conditions + in_office(office)


async def _net(db: AsyncSession, *conditions):
    """Debits minus credits over posted lines."""
    value = await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id).where(*conditions))
    return money(value or 0)


async def _sample_note(db: AsyncSession, ctx: FinContext):
    return ["SAMPLE CHART - not the city's official chart of accounts"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else []


def _opens(start: datetime.date):
    """What a period starting on `start` opens with: everything before it, and the opening balances voucher, which is dated on the
    first day of the year but is not that day's business."""
    return or_(FinVoucher.voucher_date < start, and_(FinVoucher.voucher_type == "OPENING", FinVoucher.voucher_date == start))


def _period(date_from: Optional[datetime.date], date_to: Optional[datetime.date]):
    date_to = date_to or today()
    date_from = date_from or financial_year_start(date_to)
    if date_from > date_to:
        raise bad_request("The 'from' date must be on or before the 'to' date.")
    return date_from, date_to


async def _ledger(db: AsyncSession, ctx: FinContext, head_id: str, date_from, date_to, fund_id: Optional[str], search: Optional[str],
                  office_id: Optional[str] = None):
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == head_id))
    if head is None:
        raise not_found("This account was not found.")
    ctx.require("cashbook.view" if head.kind in CASH_KINDS else "books.view")
    date_from, date_to = _period(date_from, date_to)
    base = _posted(ctx, fund_id, await office_of(db, ctx.tenant_id, office_id)) + [FinVoucherLine.account_head_id == head.id]
    opening = await _net(db, *base, _opens(date_from))
    in_period = base + [~_opens(date_from), FinVoucher.voucher_date <= date_to]
    totals = (await db.execute(select(func.coalesce(func.sum(FinVoucherLine.debit), 0), func.coalesce(func.sum(FinVoucherLine.credit), 0))
                               .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id).where(*in_period))).one()
    order = (FinVoucher.voucher_date, FinVoucher.voucher_no, FinVoucherLine.line_no)
    # the running balance is worked out over the whole period first, so searching or paging never changes it
    running = (select(FinVoucher.id.label("voucher_id"), FinVoucher.voucher_no, FinVoucher.voucher_date, FinVoucher.voucher_type,
                      FinVoucher.narration, FinVoucher.reference, FinVoucherLine.narration.label("line_narration"), FinVoucherLine.line_no,
                      FinVoucherLine.debit, FinVoucherLine.credit, FinFund.code.label("fund_code"), FinFunction.name.label("function_name"),
                      func.sum(FinVoucherLine.debit - FinVoucherLine.credit).over(order_by=order).label("movement"))
               .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
               .join(FinFund, FinFund.id == FinVoucher.fund_id)
               .join(FinFunction, FinFunction.id == FinVoucherLine.function_id)
               .where(*in_period)).subquery()
    stmt = select(running)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(running.c.voucher_no.ilike(like), running.c.narration.ilike(like), running.c.line_narration.ilike(like),
                              running.c.reference.ilike(like)))
    stmt = stmt.order_by(running.c.voucher_date, running.c.voucher_no, running.c.line_no)
    debit, credit = money(totals[0]), money(totals[1])
    summary = {"head": {"id": head.id, "code": head.code, "name": head.name, "headType": head.head_type, "kind": head.kind},
               "from": date_from, "to": date_to, "opening": balance_side(opening), "debit": float(debit), "credit": float(credit),
               "closing": balance_side(opening + debit - credit)}

    def row(r):
        return {"voucherId": r.voucher_id, "voucherNo": r.voucher_no, "voucherDate": r.voucher_date, "voucherType": r.voucher_type,
                "narration": r.line_narration or r.narration, "reference": r.reference, "fundCode": r.fund_code,
                "functionName": r.function_name, "debit": float(r.debit), "credit": float(r.credit),
                "balance": balance_side(opening + money(r.movement or 0))}

    return stmt, summary, row


@router.get("/books/ledger")
async def ledger(head_id: str = Query(..., alias="headId"), date_from: Optional[datetime.date] = Query(None, alias="from"),
                 date_to: Optional[datetime.date] = Query(None, alias="to"), fund_id: Optional[str] = Query(None, alias="fundId"), office_id: Optional[str] = Query(None, alias="officeId"),
                 search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                 ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    stmt, summary, row = await _ledger(db, ctx, head_id, date_from, date_to, fund_id, search, office_id)
    rows, total = await paginate(db, stmt, skip, limit)
    return {**page([row(r) for r in rows], total, skip, limit), "summary": summary}


@router.get("/books/ledger/line")
async def ledger_line(head_id: str = Query(..., alias="headId"), date_from: Optional[datetime.date] = Query(None, alias="from"),
                      date_to: Optional[datetime.date] = Query(None, alias="to"), fund_id: Optional[str] = Query(None, alias="fundId"), office_id: Optional[str] = Query(None, alias="officeId"),
                      ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The account's balance at the end of each day of the period (debit minus credit), for the line above its ledger."""
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == head_id))
    if head is None:
        raise not_found("This account was not found.")
    ctx.require("cashbook.view" if head.kind in CASH_KINDS else "books.view")
    date_from, date_to = _period(date_from, date_to)
    if (date_to - date_from).days > 800:
        raise bad_request("Choose a period of two years or less.")
    base = _posted(ctx, fund_id, await office_of(db, ctx.tenant_id, office_id)) + [FinVoucherLine.account_head_id == head.id]
    balance = await _net(db, *base, _opens(date_from))
    moves = dict((await db.execute(select(FinVoucher.voucher_date, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
                                   .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                   .where(*base, ~_opens(date_from), FinVoucher.voucher_date <= date_to)
                                   .group_by(FinVoucher.voucher_date))).all())
    points, day = [], date_from
    while day <= date_to:
        balance += money(moves.get(day) or 0)
        points.append([day, float(balance)])
        day += datetime.timedelta(days=1)
    return {"from": date_from, "to": date_to, "headType": head.head_type, "points": points}


@router.get("/books/ledger/export")
async def export_ledger(head_id: str = Query(..., alias="headId"), date_from: Optional[datetime.date] = Query(None, alias="from"),
                        date_to: Optional[datetime.date] = Query(None, alias="to"), fund_id: Optional[str] = Query(None, alias="fundId"), office_id: Optional[str] = Query(None, alias="officeId"),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    stmt, summary, row = await _ledger(db, ctx, head_id, date_from, date_to, fund_id, None, office_id)
    rows = [row(r) for r in (await db.execute(stmt)).all()]
    head, office = summary["head"], await office_of(db, ctx.tenant_id, office_id)
    notes = await _sample_note(db, ctx) + [
        f"Ledger of {head['code']} {head['name']}, {summary['from']} to {summary['to']}" + (f", {office.name} only" if office else ""),
        f"Opening balance {summary['opening']['amount']:.2f} {summary['opening']['side']}; "
        f"closing balance {summary['closing']['amount']:.2f} {summary['closing']['side']}"]
    return csv_response(f"ledger-{head['code']}.csv", ["date", "voucher", "fund", "function", "details", "reference", "debit", "credit", "balance", "drCr"],
                        [[r["voucherDate"], r["voucherNo"], r["fundCode"], r["functionName"], r["narration"], r["reference"] or "",
                          f"{r['debit']:.2f}", f"{r['credit']:.2f}", f"{r['balance']['amount']:.2f}", r["balance"]["side"]] for r in rows], notes)


@router.get("/books/cash-accounts")
async def cash_accounts(search: Optional[str] = Query(None), as_of: Optional[datetime.date] = Query(None, alias="asOf"),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Cash, cheques in hand, bank and gateway accounts with what each holds: the front page of the cash and bank book."""
    ctx.require("cashbook.view")
    as_of = as_of or today()
    stmt = select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.kind.in_(CASH_KINDS),
                                        FinAccountHead.is_posting.is_(True), FinAccountHead.is_active.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAccountHead.code.ilike(like), FinAccountHead.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinAccountHead.code), skip, limit)
    items = []
    for (h,) in rows:
        held = await _net(db, *_posted(ctx, None), FinVoucherLine.account_head_id == h.id, FinVoucher.voucher_date <= as_of)
        items.append({"id": h.id, "code": h.code, "name": h.name, "kind": h.kind, "balance": balance_side(held)})
    everything = await _net_cash(db, ctx, as_of)
    return {**page(items, total, skip, limit), "asOf": as_of, "totalHeld": balance_side(everything)}


async def _net_cash(db: AsyncSession, ctx: FinContext, as_of: datetime.date):
    value = await db.scalar(
        select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
        .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
        .where(*_posted(ctx, None), FinAccountHead.kind.in_(CASH_KINDS), FinVoucher.voucher_date <= as_of))
    return money(value or 0)


def _trial(ctx: FinContext, as_of: datetime.date, fund_id: Optional[str], include_closing: bool = True, office: Optional[FinOffice] = None):
    start = financial_year_start(as_of)
    before = _opens(start)
    # without the year's own closing entry, income and expenditure show as they stood before the year-end close
    closing = [] if include_closing else [or_(FinVoucher.voucher_type != "CLOSING", FinVoucher.voucher_date < start)]
    return (select(FinVoucherLine.account_head_id.label("head_id"),
                   func.sum(case((before, FinVoucherLine.debit - FinVoucherLine.credit), else_=0)).label("opening"),
                   func.sum(case((before, 0), else_=FinVoucherLine.debit)).label("debit"),
                   func.sum(case((before, 0), else_=FinVoucherLine.credit)).label("credit"),
                   func.sum(FinVoucherLine.debit - FinVoucherLine.credit).label("closing"))
            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .where(*_posted(ctx, fund_id, office), FinVoucher.voucher_date <= as_of, *closing)
            .group_by(FinVoucherLine.account_head_id)).subquery(), start


async def _trial_rows(db: AsyncSession, ctx: FinContext, as_of, fund_id, search, head_type, include_closing=True, office_id=None):
    ctx.require("books.view")
    as_of = as_of or today()
    office = await office_of(db, ctx.tenant_id, office_id)
    sums, start = _trial(ctx, as_of, fund_id, include_closing, office)
    stmt = select(FinAccountHead, sums.c.opening, sums.c.debit, sums.c.credit, sums.c.closing).join(sums, sums.c.head_id == FinAccountHead.id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAccountHead.code.ilike(like), FinAccountHead.name.ilike(like)))
    if head_type:
        stmt = stmt.where(FinAccountHead.head_type == head_type)
    # the totals always cover the whole trial balance, whatever is being searched: the two sides must agree
    closing = sums.c.closing
    totals = (await db.execute(select(
        func.coalesce(func.sum(sums.c.debit), 0), func.coalesce(func.sum(sums.c.credit), 0),
        func.coalesce(func.sum(case((closing > 0, closing), else_=0)), 0),
        func.coalesce(func.sum(case((closing < 0, -closing), else_=0)), 0)))).one()
    # each kind of account, with its accounts and their net balance (debit minus credit), for the tabs above the table
    kinds = (await db.execute(select(FinAccountHead.head_type, func.count(FinAccountHead.id), func.coalesce(func.sum(closing), 0))
                              .join(sums, sums.c.head_id == FinAccountHead.id).group_by(FinAccountHead.head_type))).all()
    debit, credit, closing_debit, closing_credit = (money(t) for t in totals)
    between = None
    if office is not None:
        # an office's own lines differ by what it owes, or is owed by, the other offices: its account with them closes the gap
        moved, stands = credit - debit, closing_credit - closing_debit
        between = {"officeName": office.name, "debit": float(max(moved, 0)), "credit": float(max(-moved, 0)),
                   "opening": balance_side(stands - moved), "closing": balance_side(stands)}
        debit, credit = debit + max(moved, 0), credit + max(-moved, 0)
        closing_debit, closing_credit = closing_debit + max(stands, 0), closing_credit + max(-stands, 0)
    summary = {"asOf": as_of, "from": start, "debit": float(debit), "credit": float(credit),
               "closingDebit": float(closing_debit), "closingCredit": float(closing_credit),
               "balanced": closing_debit == closing_credit, "withOffices": between,
               "byType": [{"headType": k, "accounts": n, "net": float(money(v))} for k, n, v in kinds]}

    def row(r):
        head = r[0]
        return {"headId": head.id, "code": head.code, "name": head.name, "headType": head.head_type, "kind": head.kind,
                "opening": balance_side(money(r.opening or 0)), "debit": float(money(r.debit or 0)), "credit": float(money(r.credit or 0)),
                "closing": balance_side(money(r.closing or 0))}

    return stmt.order_by(FinAccountHead.code), summary, row


@router.get("/books/trial-balance")
async def trial_balance(as_of: Optional[datetime.date] = Query(None, alias="asOf"), fund_id: Optional[str] = Query(None, alias="fundId"), office_id: Optional[str] = Query(None, alias="officeId"),
                        search: Optional[str] = Query(None), head_type: Optional[str] = Query(None, alias="headType"),
                        include_closing: bool = Query(True, alias="includeClosing"), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    stmt, summary, row = await _trial_rows(db, ctx, as_of, fund_id, search, head_type, include_closing, office_id)
    rows, total = await paginate(db, stmt, skip, limit)
    return {**page([row(r) for r in rows], total, skip, limit), "summary": summary}


@router.get("/books/trial-balance/export")
async def export_trial_balance(as_of: Optional[datetime.date] = Query(None, alias="asOf"), fund_id: Optional[str] = Query(None, alias="fundId"), office_id: Optional[str] = Query(None, alias="officeId"),
                               include_closing: bool = Query(True, alias="includeClosing"),
                               ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    stmt, summary, row = await _trial_rows(db, ctx, as_of, fund_id, None, None, include_closing, office_id)
    rows = [row(r) for r in (await db.execute(stmt)).all()]
    notes = await _sample_note(db, ctx) + [f"Trial balance from {summary['from']} to {summary['asOf']}"]
    body = [[r["code"], r["name"], r["headType"], f"{r['opening']['amount']:.2f}", r["opening"]["side"], f"{r['debit']:.2f}", f"{r['credit']:.2f}",
             f"{r['closing']['amount']:.2f}", r["closing"]["side"]] for r in rows]
    between = summary["withOffices"]
    if between:
        notes.append(f"Accounts of {between['officeName']} only")
        body.append(["", "Account with the other offices", "", f"{between['opening']['amount']:.2f}", between["opening"]["side"], f"{between['debit']:.2f}",
                     f"{between['credit']:.2f}", f"{between['closing']['amount']:.2f}", between["closing"]["side"]])
    body.append(["", "TOTAL", "", "", "", f"{summary['debit']:.2f}", f"{summary['credit']:.2f}",
                 f"{summary['closingDebit']:.2f} Dr / {summary['closingCredit']:.2f} Cr", ""])
    return csv_response("trial-balance.csv", ["code", "account", "type", "opening", "drCr", "debit", "credit", "closing", "drCr"], body, notes)


async def _outgoing(db: AsyncSession, ctx: FinContext):
    """Money going out that is waiting for this person."""
    async def count(model, *conditions) -> int:
        return await db.scalar(select(func.count(model.id)).where(model.tenant_id == ctx.tenant_id, *conditions)) or 0

    out = {}
    if ctx.can("bills.pass"):
        out["billsToPass"] = await count(FinBill, FinBill.status == "SUBMITTED", FinBill.prepared_by != ctx.username)
    if ctx.can("bills.prepare"):
        out["billsReturned"] = await count(FinBill, FinBill.status == "RETURNED", FinBill.prepared_by == ctx.username)
    if ctx.can("payments.prepare"):
        taken = select(FinPaymentItem.ref_id).where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "BILL",
                                                    FinPaymentItem.status.in_(("PENDING", "PAID")))
        out["billsToPay"] = await count(FinBill, FinBill.status == "PASSED", FinBill.net > 0, FinBill.id.notin_(taken))
    if ctx.can("payments.approve"):
        out["paymentsToApprove"] = await count(FinPayment, FinPayment.status == "PREPARED", FinPayment.prepared_by != ctx.username)
    if ctx.can("payments.record"):
        out["paymentsAtBank"] = await count(FinPayment, FinPayment.status == "APPROVED")
    if ctx.can("vendors.verify"):
        out["payeesToVerify"] = await count(FinVendor, FinVendor.status == "PENDING", FinVendor.changed_by != ctx.username)
    if ctx.can("advances.approve"):
        out["advancesToApprove"] = await count(FinAdvance, FinAdvance.status == "REQUESTED", FinAdvance.requested_by != ctx.username)
    if ctx.can("budget.approve"):
        out["budgetsToApprove"] = await count(FinBudget, FinBudget.status.in_(("SUBMITTED", "COMMITTEE")), FinBudget.prepared_by != ctx.username)
        out["movesToApprove"] = await count(FinReappropriation, FinReappropriation.status == "SUBMITTED",
                                            FinReappropriation.requested_by != ctx.username)
    return out


async def _closing(db: AsyncSession, ctx: FinContext):
    """Reconciliation and closing work waiting for this person."""
    async def count(model, *conditions) -> int:
        return await db.scalar(select(func.count(model.id)).where(model.tenant_id == ctx.tenant_id, *conditions)) or 0

    out = {}
    if ctx.can("reconcile.prepare"):
        out["statementLinesToMatch"] = await count(FinStatementLine, ~exists().where(FinBankMatch.statement_line_id == FinStatementLine.id))
    if ctx.can("reconcile.approve"):
        out["reconciliationsToApprove"] = await count(FinReconciliation, FinReconciliation.status == "PREPARED",
                                                      FinReconciliation.prepared_by != ctx.username)
    if ctx.can("yearclose.approve"):
        out["yearClosesToApprove"] = await count(FinYearClose, FinYearClose.status == "PREPARED", FinYearClose.prepared_by != ctx.username)
    if ctx.can("payroll.pass"):
        out["payrollToPass"] = await count(FinPayrollRun, FinPayrollRun.status == "SUBMITTED", FinPayrollRun.loaded_by != ctx.username)
        out["staffClaimsToApprove"] = await count(FinStaffClaim, FinStaffClaim.status == "REQUESTED", FinStaffClaim.requested_by != ctx.username)
    if ctx.can("audit.reply"):
        mine = [FinAuditPara.status == "OPEN"] + ([] if ctx.can("audit.viewAll") else [FinAuditPara.assigned_to == ctx.username])
        out["auditToAnswer"] = await count(FinAuditPara, *mine)
    if ctx.can("audit.close"):
        out["auditRepliesToReview"] = await count(FinAuditPara, FinAuditPara.status == "REPLIED")
    if ctx.can("publication.publish"):
        out["accountsToPublish"] = await count(FinPublication, FinPublication.status == "PREPARED", FinPublication.prepared_by != ctx.username)
    if ctx.can("grants.certify"):
        out["certificatesToApprove"] = await count(FinGrantCertificate, FinGrantCertificate.status == "PREPARED",
                                                   FinGrantCertificate.prepared_by != ctx.username)
    return out


@router.get("/dashboard")
async def dashboard(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The work waiting for this person, the money held, and whether the books are set up."""
    ctx.require("masters.view")
    now = today()
    tenant = FinVoucher.tenant_id == ctx.tenant_id

    async def count(*conditions) -> int:
        return await db.scalar(select(func.count(FinVoucher.id)).where(tenant, *conditions)) or 0

    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= now, FinYear.end_date >= now))
    opening = 0
    if year:
        opening = await count(FinVoucher.voucher_type == "OPENING", FinVoucher.status == "POSTED", FinVoucher.voucher_date == year.start_date,
                              FinVoucher.reversed_by_id.is_(None), FinVoucher.reversal_of_id.is_(None))
    heads = await db.scalar(select(func.count(FinAccountHead.id)).where(FinAccountHead.tenant_id == ctx.tenant_id)) or 0
    out = {"today": now, "chartSource": await get_setting(db, ctx.tenant_id, "chart.source"),
           "setup": {"hasChart": heads > 0, "yearCode": year.code if year else None, "openingPosted": opening > 0}}
    if ctx.can("voucher.view"):
        mine = FinVoucher.prepared_by == ctx.username
        out["work"] = {
            "toApprove": await count(FinVoucher.status == "SUBMITTED", ~mine) if ctx.can("voucher.approve") else 0,
            "mySent": await count(FinVoucher.status == "SUBMITTED", mine),
            "myDrafts": await count(FinVoucher.status == "DRAFT", mine),
            "myRejected": await count(FinVoucher.status == "REJECTED", mine),
        }
    if ctx.can("period.close"):
        late = now - datetime.timedelta(days=7)  # a month should be closed by the 7th of the next one (FIN-F23)
        out["monthsToClose"] = list((await db.execute(select(FinPeriod.month).where(
            FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN", FinPeriod.end_date <= late)
            .order_by(FinPeriod.month))).scalars().all())
    incoming = {}
    begin = await begin_date(db, ctx.tenant_id)
    if begin and ctx.can("postings.run"):
        waiting = 0
        for module in MODULES.values():
            if await module.linked(db, ctx.tenant_id):
                waiting += await module.pending_count(db, ctx.tenant_id, begin)
        incoming["toPost"] = waiting
    if ctx.can("postings.view"):
        incoming["suspense"] = await db.scalar(select(func.count(FinSourceLink.id)).where(
            FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.suspense_json.isnot(None), FinSourceLink.suspense_cleared_by.is_(None))) or 0
    for permission, key in (("banking.prepare", "closesToBank"), ("banking.confirm", "depositsToConfirm")):
        if not ctx.can(permission):
            continue
        total = 0
        for module in MODULES.values():
            D, M = module.day_close, module.remittance
            stmt = (select(func.count(D.id)).where(D.tenant_id == ctx.tenant_id, D.status == "VERIFIED", D.remittance_id.is_(None))
                    if key == "closesToBank" else
                    select(func.count(M.id)).where(M.tenant_id == ctx.tenant_id, M.status == "SUBMITTED", M.prepared_by != ctx.username))
            total += await db.scalar(stmt) or 0
        incoming[key] = total
    out["incoming"] = incoming
    out["outgoing"] = await _outgoing(db, ctx)
    out["closing"] = await _closing(db, ctx)
    if ctx.can("cashbook.view"):
        month_start = now.replace(day=1)
        flows = (await db.execute(
            select(func.coalesce(func.sum(FinVoucherLine.debit), 0), func.coalesce(func.sum(FinVoucherLine.credit), 0))
            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
            .where(*_posted(ctx, None), FinAccountHead.kind.in_(CASH_KINDS), FinVoucher.voucher_type.notin_(("CONTRA", "OPENING")),
                   FinVoucher.voucher_date >= month_start, FinVoucher.voucher_date <= now))).one()
        out["money"] = {"held": float(await _net_cash(db, ctx, now)), "receivedThisMonth": float(money(flows[0])),
                        "paidThisMonth": float(money(flows[1]))}
    return out
