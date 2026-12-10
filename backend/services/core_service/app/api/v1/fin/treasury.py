"""
Borrowings and investments (FIN-F17): loan and investment registers, repayment and interest schedules, repayments through
payment orders, money received back on investments, and interest accrued at a month end (undone on the 1st of the next).
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import interest_between, loan_schedule
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinFund, FinInvestment, FinInvestmentReceipt, FinLoan, FinLoanDue, FinPaymentItem, FinVoucher,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import DateIn, InvestmentIn, InvestmentReceiptIn, LoanIn, TreasurySetupIn
from .closing import make_accrual
from .common import FinContext, audit, fin_context, next_number, set_setting
from .links import (
    ZERO, bank_of, entry, fund_of, function_of, head_of, named, propose, setup_head, setup_view, state_of, vouchers_by_id, voucher_ref,
)
from .payments import STILL_PAYABLE, WAITING, _like, _taken
from .vouchers import REVERSAL_GUARDS

router = APIRouter()
SETUP_KEYS = ("interestPayableHeadId", "interestReceivableHeadId")
DUE_AHEAD = datetime.timedelta(days=30)  # an instalment can be put on a payment order a month before it falls due


@router.get("/treasury/setup")
async def treasury_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("treasury.view")
    return await setup_view(db, ctx, "treasury.setup", SETUP_KEYS)


@router.put("/treasury/setup")
async def save_treasury_setup(payload: TreasurySetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("treasury.manage")
    await head_of(db, ctx, payload.interest_payable_head_id, "the account for interest owed", "LIABILITY")
    await head_of(db, ctx, payload.interest_receivable_head_id, "the account for interest earned and not received", "ASSET")
    set_setting(db, ctx.tenant_id, "treasury.setup", payload.model_dump(by_alias=True), ctx.username, "Interest accounts changed")
    await db.commit()
    return await setup_view(db, ctx, "treasury.setup", SETUP_KEYS)


# ------------------------------------------------------------------------------------------------
# Loans
# ------------------------------------------------------------------------------------------------

async def _loan_parts(db: AsyncSession, tenant_id: str, loans: List[FinLoan]):
    dues = (await db.execute(select(FinLoanDue).where(FinLoanDue.loan_id.in_([x.id for x in loans] or [""]))
                             .order_by(FinLoanDue.number))).scalars().all()
    items = (await db.execute(select(FinPaymentItem).where(
        FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind.in_(("LOANPRIN", "LOANINT")),
        FinPaymentItem.ref_id.in_([d.id for d in dues] or [""])))).scalars().all()
    return dues, items, await vouchers_by_id(db, [x.voucher_id for x in loans])


def _loan_figures(loan: FinLoan, dues, items, vouchers) -> Dict:
    mine = [d for d in dues if d.loan_id == loan.id]
    paid = {(i.ref_id, i.kind) for i in items if i.status == "PAID"}
    repaid = sum((d.principal for d in mine if (d.id, "LOANPRIN") in paid), ZERO)
    interest = sum((d.interest for d in mine if (d.id, "LOANINT") in paid), ZERO)
    open_dues = [d for d in mine if (d.id, "LOANPRIN") not in paid or ((d.id, "LOANINT") not in paid and d.interest > 0)]
    state = state_of(vouchers.get(loan.voucher_id))
    return {"repaid": repaid, "interestPaid": interest, "outstanding": loan.principal - repaid if state == "posted" else ZERO,
            "state": state, "nextDue": open_dues[0].due_on if open_dues and state == "posted" else None,
            "overdue": sum(1 for d in open_dues if d.due_on < today()) if state == "posted" else 0}


def _loan_row(loan: FinLoan, fund: FinFund, f: Dict) -> Dict:
    return {"id": loan.id, "loanNo": loan.loan_no, "lender": loan.lender, "sanctionRef": loan.sanction_ref, "fundCode": fund.code,
            "principal": float(loan.principal), "rate": float(loan.rate), "drawnOn": loan.drawn_on, "outstanding": float(f["outstanding"]),
            "repaid": float(f["repaid"]), "interestPaid": float(f["interestPaid"]), "state": f["state"], "nextDue": f["nextDue"],
            "overdue": f["overdue"]}


@router.get("/loans")
async def list_loans(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("treasury.view")
    stmt = select(FinLoan, FinFund).join(FinFund, FinFund.id == FinLoan.fund_id).where(FinLoan.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinLoan.loan_no.ilike(like), FinLoan.lender.ilike(like), FinLoan.sanction_ref.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinLoan.loan_no), skip, limit)
    parts = await _loan_parts(db, ctx.tenant_id, [x for x, _ in rows])
    return page([_loan_row(x, f, _loan_figures(x, *parts)) for x, f in rows], total, skip, limit)


async def _loan(db: AsyncSession, ctx: FinContext, loan_id: str) -> FinLoan:
    row = await db.scalar(select(FinLoan).where(FinLoan.tenant_id == ctx.tenant_id, FinLoan.id == loan_id))
    if row is None:
        raise not_found("This loan was not found.")
    return row


async def loan_detail(db: AsyncSession, ctx: FinContext, loan: FinLoan) -> Dict:
    fund = await db.scalar(select(FinFund).where(FinFund.id == loan.fund_id))
    dues, items, vouchers = await _loan_parts(db, ctx.tenant_id, [loan])
    status = {}
    for i in items:
        if i.status in ("PAID", "PENDING") or (i.ref_id, i.kind) not in status:
            status[(i.ref_id, i.kind)] = i.status
    heads = await named(db, FinAccountHead, [loan.loan_head_id, loan.interest_head_id])
    return {**_loan_row(loan, fund, _loan_figures(loan, dues, items, vouchers)),
            "loanAccount": f"{heads[loan.loan_head_id].code} {heads[loan.loan_head_id].name}",
            "interestAccount": f"{heads[loan.interest_head_id].code} {heads[loan.interest_head_id].name}",
            "voucher": voucher_ref(vouchers.get(loan.voucher_id)),
            "schedule": [{"id": d.id, "number": d.number, "dueOn": d.due_on, "principal": float(d.principal), "interest": float(d.interest),
                          "principalStatus": status.get((d.id, "LOANPRIN")), "interestStatus": status.get((d.id, "LOANINT"))} for d in dues]}


@router.get("/loans/{loan_id}")
async def get_loan(loan_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("treasury.view")
    return await loan_detail(db, ctx, await _loan(db, ctx, loan_id))


async def add_loan(db: AsyncSession, ctx: FinContext, p: LoanIn) -> FinLoan:
    await fund_of(db, ctx, p.fund_id)
    await function_of(db, ctx, p.function_id)
    await head_of(db, ctx, p.loan_head_id, "the loan liability account", "LIABILITY")
    await head_of(db, ctx, p.interest_head_id, "the interest expense account", "EXPENSE")
    if p.drawn_on > today() or p.first_due <= p.drawn_on:
        raise bad_request("The loan is drawn by today and first repaid after that.")
    loan = FinLoan(tenant_id=ctx.tenant_id, loan_no=f"LN-{await next_number(db, ctx.tenant_id, 'loan'):05d}", created_by=ctx.username,
                   **p.model_dump(include={"lender", "sanction_ref", "fund_id", "function_id", "loan_head_id", "interest_head_id", "principal",
                                           "rate", "drawn_on"}))
    db.add(loan)
    await db.flush()
    if p.bank_account_id:
        bank = await bank_of(db, ctx, p.bank_account_id, p.fund_id)
        voucher = await propose(db, ctx, source="TREASURY", kind="RECEIPT", fund_id=p.fund_id, when=p.drawn_on, reference=p.sanction_ref,
                                narration=f"Loan {loan.loan_no} from {p.lender}",
                                lines=[entry(bank.account_head_id, p.function_id, debit=p.principal),
                                       entry(p.loan_head_id, p.function_id, credit=p.principal)])
        loan.voucher_id = voucher.id
    for row in loan_schedule(p.principal, p.rate, p.drawn_on, p.instalments, p.every_months, p.first_due):
        db.add(FinLoanDue(tenant_id=ctx.tenant_id, loan_id=loan.id, **row))
    audit(db, ctx, "LOAN_RECORDED", "loan", loan.id, None, {"loanNo": loan.loan_no, "principal": float(loan.principal)})
    await db.flush()
    return loan


@router.post("/loans", status_code=201)
async def create_loan(payload: LoanIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("treasury.manage")
    loan = await add_loan(db, ctx, payload)
    await db.commit()
    return await loan_detail(db, ctx, loan)


async def _dues_waiting(kind, db, ctx, search, ids, skip, limit):
    amount = FinLoanDue.principal if kind == "LOANPRIN" else FinLoanDue.interest
    reversing = select(FinVoucher.reversal_of_id).where(FinVoucher.reversal_of_id.isnot(None), FinVoucher.status.in_(("DRAFT", "SUBMITTED")))
    posted = select(FinVoucher.id).where(FinVoucher.status == "POSTED", FinVoucher.reversed_by_id.is_(None), FinVoucher.id.notin_(reversing))
    stmt = (select(FinLoanDue, FinLoan, FinFund).join(FinLoan, FinLoan.id == FinLoanDue.loan_id).join(FinFund, FinFund.id == FinLoan.fund_id)
            .where(FinLoanDue.tenant_id == ctx.tenant_id, amount > 0, FinLoanDue.due_on <= today() + DUE_AHEAD,
                   or_(FinLoan.voucher_id.is_(None), FinLoan.voucher_id.in_(posted)), FinLoanDue.id.notin_(_taken(ctx, kind))))
    if ids is not None:
        stmt = stmt.where(FinLoanDue.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinLoan.loan_no.ilike(_like(search)), FinLoan.lender.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinLoanDue.due_on, FinLoan.loan_no), skip, limit)
    what = "Repayment" if kind == "LOANPRIN" else "Interest"
    return [{"kind": kind, "refId": d.id, "reference": f"{loan.loan_no} #{d.number}", "payee": loan.lender,
             "detail": f"{what} due {d.due_on.strftime('%d %b %Y')}", "amount": float(d.principal if kind == "LOANPRIN" else d.interest),
             "date": d.due_on, "fund": fund, "headId": loan.loan_head_id if kind == "LOANPRIN" else loan.interest_head_id,
             "functionId": loan.function_id, "vendor": None, "named": True, "challan": True} for d, loan, fund in rows], total


async def _principal_waiting(db, ctx, search, ids, skip, limit):
    return await _dues_waiting("LOANPRIN", db, ctx, search, ids, skip, limit)


async def _interest_waiting(db, ctx, search, ids, skip, limit):
    return await _dues_waiting("LOANINT", db, ctx, search, ids, skip, limit)


async def _still(db, ctx, item) -> Optional[str]:
    loan = await db.scalar(select(FinLoan).join(FinLoanDue, FinLoanDue.loan_id == FinLoan.id).where(FinLoanDue.id == item.ref_id))
    voucher = (await vouchers_by_id(db, [loan.voucher_id])).get(loan.voucher_id)
    return None if state_of(voucher) == "posted" else f"{item.reference}: the loan is no longer in the books."


WAITING["LOANPRIN"], WAITING["LOANINT"] = _principal_waiting, _interest_waiting
STILL_PAYABLE["LOANPRIN"] = STILL_PAYABLE["LOANINT"] = _still


# ------------------------------------------------------------------------------------------------
# Investments
# ------------------------------------------------------------------------------------------------

async def _investment_parts(db: AsyncSession, rows: List[FinInvestment]):
    receipts = (await db.execute(select(FinInvestmentReceipt).where(FinInvestmentReceipt.investment_id.in_([x.id for x in rows] or [""]))
                                 .order_by(FinInvestmentReceipt.received_on))).scalars().all()
    return receipts, await vouchers_by_id(db, [x.voucher_id for x in rows] + [r.voucher_id for r in receipts])


def _investment_row(x: FinInvestment, fund: FinFund, receipts, vouchers) -> Dict:
    mine = [r for r in receipts if r.investment_id == x.id]
    counted = [r for r in mine if state_of(vouchers.get(r.voucher_id)) == "posted"]
    state = state_of(vouchers.get(x.voucher_id))
    back = sum((r.principal for r in counted), ZERO)
    held = x.amount - back if state == "posted" else ZERO
    return {"id": x.id, "investmentNo": x.investment_no, "institution": x.institution, "reference": x.reference, "fundCode": fund.code,
            "amount": float(x.amount), "rate": float(x.rate), "investedOn": x.invested_on, "maturesOn": x.matures_on, "held": float(held),
            "interestReceived": float(sum((r.interest for r in counted), ZERO)), "state": state,
            "matured": held > 0 and x.matures_on <= today(), "waiting": any(state_of(vouchers.get(r.voucher_id)) == "waiting" for r in mine)}


@router.get("/investments")
async def list_investments(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                           ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("treasury.view")
    stmt = select(FinInvestment, FinFund).join(FinFund, FinFund.id == FinInvestment.fund_id).where(FinInvestment.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinInvestment.investment_no.ilike(like), FinInvestment.institution.ilike(like), FinInvestment.reference.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinInvestment.matures_on, FinInvestment.investment_no), skip, limit)
    receipts, vouchers = await _investment_parts(db, [x for x, _ in rows])
    return page([_investment_row(x, f, receipts, vouchers) for x, f in rows], total, skip, limit)


async def _investment(db: AsyncSession, ctx: FinContext, investment_id: str, lock: bool = False) -> FinInvestment:
    stmt = select(FinInvestment).where(FinInvestment.tenant_id == ctx.tenant_id, FinInvestment.id == investment_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This investment was not found.")
    return row


async def investment_detail(db: AsyncSession, ctx: FinContext, x: FinInvestment) -> Dict:
    fund = await db.scalar(select(FinFund).where(FinFund.id == x.fund_id))
    receipts, vouchers = await _investment_parts(db, [x])
    row = _investment_row(x, fund, receipts, vouchers)
    return {**row, "voucher": voucher_ref(vouchers.get(x.voucher_id)),
            "receipts": [{"date": r.received_on, "principal": float(r.principal), "interest": float(r.interest),
                          "voucher": voucher_ref(vouchers.get(r.voucher_id)), "state": state_of(vouchers.get(r.voucher_id))} for r in receipts],
            "can": {"receive": row["state"] == "posted" and not row["waiting"] and row["held"] > 0 and ctx.can("treasury.manage")}}


@router.get("/investments/{investment_id}")
async def get_investment(investment_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("treasury.view")
    return await investment_detail(db, ctx, await _investment(db, ctx, investment_id))


async def add_investment(db: AsyncSession, ctx: FinContext, p: InvestmentIn) -> FinInvestment:
    bank = await bank_of(db, ctx, p.bank_account_id)
    await function_of(db, ctx, p.function_id)
    await head_of(db, ctx, p.head_id, "the investment account", "ASSET")
    await head_of(db, ctx, p.income_head_id, "the interest income account", "INCOME")
    if p.invested_on > today() or p.matures_on <= p.invested_on:
        raise bad_request("Money is invested by today and matures after that.")
    row = FinInvestment(tenant_id=ctx.tenant_id, investment_no=f"INV-{await next_number(db, ctx.tenant_id, 'investment'):05d}",
                        fund_id=bank.fund_id, created_by=ctx.username,
                        **p.model_dump(include={"institution", "reference", "function_id", "head_id", "income_head_id", "amount", "rate",
                                                "invested_on", "matures_on"}))
    db.add(row)
    await db.flush()
    if not p.already_in_books:
        voucher = await propose(db, ctx, source="TREASURY", kind="PAYMENT", fund_id=bank.fund_id, when=p.invested_on, reference=p.reference,
                                narration=f"Investment {row.investment_no} with {p.institution}",
                                lines=[entry(p.head_id, p.function_id, debit=p.amount), entry(bank.account_head_id, p.function_id, credit=p.amount)])
        row.voucher_id = voucher.id
    audit(db, ctx, "INVESTMENT_RECORDED", "investment", row.id, None, {"no": row.investment_no, "amount": float(row.amount)})
    await db.flush()
    return row


@router.post("/investments", status_code=201)
async def create_investment(payload: InvestmentIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("treasury.manage")
    row = await add_investment(db, ctx, payload)
    await db.commit()
    return await investment_detail(db, ctx, row)


@router.post("/investments/{investment_id}/receipts", status_code=201)
async def receive(investment_id: str, payload: InvestmentReceiptIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Interest received, and principal back at maturity or earlier."""
    ctx.require("treasury.manage")
    row = await _investment(db, ctx, investment_id, lock=True)
    receipts, vouchers = await _investment_parts(db, [row])
    fund = await db.scalar(select(FinFund).where(FinFund.id == row.fund_id))
    now = _investment_row(row, fund, receipts, vouchers)
    if now["state"] != "posted" or now["waiting"]:
        raise conflict("A voucher of this investment is waiting for approval.")
    principal, interest = money(payload.principal), money(payload.interest)
    if principal + interest <= 0:
        raise bad_request("Give the principal or the interest received.")
    if principal > money(now["held"]):
        raise bad_request(f"Only ₹{now['held']:,.2f} is still invested.")
    if payload.received_on < row.invested_on or payload.received_on > today():
        raise bad_request("Money is received while invested, up to today.")
    bank = await bank_of(db, ctx, payload.bank_account_id, row.fund_id)
    voucher = await propose(db, ctx, source="TREASURY", kind="RECEIPT", fund_id=row.fund_id, when=payload.received_on, reference=row.reference,
                            narration=f"Received on investment {row.investment_no} with {row.institution}",
                            lines=[entry(bank.account_head_id, row.function_id, debit=principal + interest),
                                   entry(row.head_id, row.function_id, credit=principal),
                                   entry(row.income_head_id, row.function_id, credit=interest)])
    db.add(FinInvestmentReceipt(tenant_id=ctx.tenant_id, investment_id=row.id, received_on=payload.received_on, principal=principal,
                                interest=interest, voucher_id=voucher.id, created_by=ctx.username))
    audit(db, ctx, "INVESTMENT_RECEIPT", "investment", row.id, None, {"principal": float(principal), "interest": float(interest)})
    await db.commit()
    return await investment_detail(db, ctx, row)


# ------------------------------------------------------------------------------------------------
# Interest accrued at a month end
# ------------------------------------------------------------------------------------------------

async def accrue_interest(db: AsyncSession, ctx: FinContext, on: datetime.date) -> List[FinVoucher]:
    """Interest earned and owed up to a month end and not yet paid or received. Each voucher is undone on the 1st."""
    if on >= today() or (on + datetime.timedelta(days=1)).day != 1:
        raise bad_request("Interest is accrued on the last day of a month that has ended.")
    if await db.scalar(select(FinVoucher.id).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.source_key.like(f"INTEREST:{on}:%"),
                                                   FinVoucher.status.in_(("DRAFT", "SUBMITTED", "POSTED", "REJECTED")),
                                                   FinVoucher.reversed_by_id.is_(None)).limit(1)):
        raise conflict("Interest is already accrued for that date.")
    by_fund: Dict[str, Dict] = {}

    def add(fund_id, head_id, function_id, amount):
        grouped = by_fund.setdefault(fund_id, {})
        grouped[(head_id, function_id)] = grouped.get((head_id, function_id), ZERO) + amount

    loans = (await db.execute(select(FinLoan).where(FinLoan.tenant_id == ctx.tenant_id, FinLoan.drawn_on <= on))).scalars().all()
    dues, items, vouchers = await _loan_parts(db, ctx.tenant_id, loans)
    paid = {(i.ref_id, i.kind) for i in items if i.status == "PAID" and i.paid_on and i.paid_on <= on}
    payable = None
    for loan in loans:
        if state_of(vouchers.get(loan.voucher_id)) != "posted":
            continue
        mine = [d for d in dues if d.loan_id == loan.id]
        # instalments of interest already due and unpaid, then what has run since the last due date
        owed = sum((d.interest for d in mine if d.due_on <= on and (d.id, "LOANINT") not in paid), ZERO)
        since = max([d.due_on for d in mine if d.due_on <= on], default=loan.drawn_on)
        outstanding = loan.principal - sum((d.principal for d in mine if d.due_on <= since), ZERO)
        amount = owed + interest_between(outstanding, loan.rate, since, on)
        if amount > 0:
            payable = payable or await setup_head(db, ctx, "treasury.setup", "interestPayableHeadId", "the interest accounts",
                                                  "Loans and investments, Setup")
            add(loan.fund_id, loan.interest_head_id, loan.function_id, amount)
            add(loan.fund_id, payable, loan.function_id, -amount)
    investments = (await db.execute(select(FinInvestment).where(FinInvestment.tenant_id == ctx.tenant_id, FinInvestment.invested_on <= on))).scalars().all()
    receipts, seen = await _investment_parts(db, investments)
    receivable = None
    for x in investments:
        if state_of(seen.get(x.voucher_id)) != "posted":
            continue
        mine = [r for r in receipts if r.investment_id == x.id and r.received_on <= on and state_of(seen.get(r.voucher_id)) == "posted"]
        held = x.amount - sum((r.principal for r in mine), ZERO)
        since = max([r.received_on for r in mine if r.interest > 0], default=x.invested_on)
        amount = interest_between(held, x.rate, since, min(on, x.matures_on))
        if amount > 0:
            receivable = receivable or await setup_head(db, ctx, "treasury.setup", "interestReceivableHeadId", "the interest accounts",
                                                        "Loans and investments, Setup")
            add(x.fund_id, receivable, x.function_id, amount)
            add(x.fund_id, x.income_head_id, x.function_id, -amount)
    if not by_fund:
        raise bad_request("No interest had run by that date.")
    made = []
    for fund_id, grouped in by_fund.items():
        lines = [entry(h, f, debit=max(v, ZERO), credit=max(-v, ZERO)) for (h, f), v in grouped.items() if v]
        made.append(await make_accrual(db, ctx, voucher_date=on, fund_id=fund_id, reference=None, kind="ACCRUAL", lines=lines,
                                       narration=f"Interest accrued up to {on.strftime('%d %b %Y')}", source_key=f"INTEREST:{on}:{fund_id}"))
    return made


@router.post("/treasury/accrue", status_code=201)
async def accrue(payload: DateIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("treasury.manage")
    made = await accrue_interest(db, ctx, payload.on)
    await db.commit()
    return {"on": payload.on, "numbers": [v.draft_no for v in made]}


async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    loan = await db.scalar(select(FinLoan).where(FinLoan.tenant_id == ctx.tenant_id, FinLoan.voucher_id == voucher.id))
    if loan and await db.scalar(select(FinPaymentItem.id).where(
            FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind.in_(("LOANPRIN", "LOANINT")),
            FinPaymentItem.status.in_(("PENDING", "PAID")),
            FinPaymentItem.ref_id.in_(select(FinLoanDue.id).where(FinLoanDue.loan_id == loan.id))).limit(1)):
        return f"Loan {loan.loan_no} has repayments paid or on a payment order. Undo those first."
    invested = await db.scalar(select(FinInvestment).where(FinInvestment.tenant_id == ctx.tenant_id, FinInvestment.voucher_id == voucher.id))
    if invested:
        receipts, vouchers = await _investment_parts(db, [invested])
        if any(state_of(vouchers.get(r.voucher_id)) != "gone" for r in receipts):
            return f"Money has been received on {invested.investment_no}. Reverse that first."
    return None


REVERSAL_GUARDS.append(_reversal_guard)
