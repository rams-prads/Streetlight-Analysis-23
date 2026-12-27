"""
Payment orders (FIN-F13) and the remittance of what was deducted (FIN-F12). What is waiting to be paid (passed bills,
approved advances, tax and cess deducted, module refunds) goes on an order on one bank account. Someone other than the
preparer approves it; the books move only when the bank's result is recorded, and only for what was really paid.

Digital signatures and a direct bank or treasury connection are not built: the order downloads as a file for the bank.
"""
import datetime
import re
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.bpm_work_models import BpmCessItem, BpmCessRemit
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAdvanceRecovery, FinBankAccount, FinBill, FinBillDeduction, FinBillLine, FinDeductionRule, FinFund,
    FinPayment, FinPaymentItem, FinSourceLink, FinVendor, FinVoucher, FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import OptionalRemark, PaymentIn, PaymentResultIn, ReasonBody
from .bills import CATEGORIES, REMITTABLE
from .common import FinContext, audit, csv_response, fin_context, next_number
from .posting import head_map, module_setup
from .sources import MODULES
from .vendors import IFSC_PATTERN, mask
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS, limit_blocker, new_voucher, write_to_books

router = APIRouter()
ZERO = Decimal("0.00")
LIVE = ("PENDING", "PAID")
MODES = {"E_PAYMENT": "e-payment", "CHEQUE": "cheque", "TREASURY": "treasury"}
KIND_NAMES = {"BILL": "Bill", "ADVANCE": "Advance", "DEDUCTION": "Deduction", "REFUND": "Refund", "SALARY": "Salary",
              "PAYDED": "Salary deduction", "LOANPRIN": "Loan repayment", "LOANINT": "Loan interest", "GSTTAX": "GST payable",
              "BONDPRIN": "Bond redemption", "BONDINT": "Bond interest", "STAFFDUE": "Pension and leave", "LABCESS": "Labour cess from permits"}
# why an item of another register can no longer be paid: kind -> async (db, ctx, item) -> reason or None
STILL_PAYABLE: Dict = {}


# ------------------------------------------------------------------------------------------------
# What is waiting to be paid
# ------------------------------------------------------------------------------------------------

def _taken(ctx: FinContext, kind: str):
    return select(FinPaymentItem.ref_id).where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == kind,
                                               FinPaymentItem.status.in_(LIVE))


def _being_reversed(ctx: FinContext):
    return select(FinVoucher.reversal_of_id).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.reversal_of_id.isnot(None),
                                                   FinVoucher.status.in_(("DRAFT", "SUBMITTED")))


def _like(search: Optional[str]) -> Optional[str]:
    return f"%{search.strip()}%" if search and search.strip() else None


async def _bills_waiting(db, ctx, search, ids, skip, limit):
    stmt = (select(FinBill, FinVendor, FinFund).join(FinVendor, FinVendor.id == FinBill.vendor_id).join(FinFund, FinFund.id == FinBill.fund_id)
            .where(FinBill.tenant_id == ctx.tenant_id, FinBill.status == "PASSED", FinBill.net > 0, FinBill.id.notin_(_taken(ctx, "BILL")),
                   FinBill.voucher_id.notin_(_being_reversed(ctx))))
    if ids is not None:
        stmt = stmt.where(FinBill.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinBill.bill_no.ilike(_like(search)), FinBill.invoice_no.ilike(_like(search)), FinVendor.name.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinBill.passed_at, FinBill.bill_no), skip, limit)
    out = []
    for b, v, f in rows:
        line = await db.scalar(select(FinBillLine.function_id).where(FinBillLine.bill_id == b.id, FinBillLine.line_no == 1))
        out.append({"kind": "BILL", "refId": b.id, "reference": b.bill_no, "payee": v.name, "detail": b.narration, "amount": float(b.net),
                    "date": b.passed_at.date(), "fund": f, "headId": b.creditor_head_id, "functionId": line, "vendor": v})
    return out, total


async def _advances_waiting(db, ctx, search, ids, skip, limit):
    stmt = (select(FinAdvance, FinVendor, FinFund).join(FinVendor, FinVendor.id == FinAdvance.vendor_id)
            .join(FinFund, FinFund.id == FinAdvance.fund_id)
            .where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.status == "APPROVED", FinAdvance.id.notin_(_taken(ctx, "ADVANCE"))))
    if ids is not None:
        stmt = stmt.where(FinAdvance.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinAdvance.number.ilike(_like(search)), FinAdvance.purpose.ilike(_like(search)), FinVendor.name.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinAdvance.decided_at, FinAdvance.number), skip, limit)
    return [{"kind": "ADVANCE", "refId": a.id, "reference": a.number, "payee": v.name, "detail": a.purpose, "amount": float(a.amount),
             "date": a.decided_at.date(), "fund": f, "headId": a.head_id, "functionId": a.function_id, "vendor": v} for a, v, f in rows], total


async def _deductions_waiting(db, ctx, search, ids, skip, limit):
    D = FinBillDeduction
    stmt = (select(D, FinDeductionRule, FinBill, FinVendor, FinFund)
            .join(FinDeductionRule, FinDeductionRule.id == D.rule_id).join(FinBill, FinBill.id == D.bill_id)
            .join(FinVendor, FinVendor.id == FinBill.vendor_id).join(FinFund, FinFund.id == FinBill.fund_id)
            .where(D.tenant_id == ctx.tenant_id, D.amount > 0, D.category.in_(REMITTABLE), FinBill.status == "PASSED",
                   D.id.notin_(_taken(ctx, "DEDUCTION")), FinBill.voucher_id.notin_(_being_reversed(ctx))))
    if ids is not None:
        stmt = stmt.where(D.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinBill.bill_no.ilike(_like(search)), FinDeductionRule.name.ilike(_like(search)),
                              FinDeductionRule.section.ilike(_like(search)), FinVendor.name.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinBill.passed_at, FinDeductionRule.code), skip, limit)
    out = []
    for d, rule, bill, vendor, fund in rows:
        line = await db.scalar(select(FinBillLine.function_id).where(FinBillLine.bill_id == bill.id, FinBillLine.line_no == 1))
        out.append({"kind": "DEDUCTION", "refId": d.id, "reference": f"{rule.code} {bill.bill_no}", "payee": CATEGORIES[d.category],
                    "detail": f"{rule.name} from {vendor.name}", "amount": float(d.amount), "date": bill.passed_at.date(), "fund": fund,
                    "headId": d.head_id, "functionId": line, "vendor": None})
    return out, total


async def _refunds_waiting(db, ctx, search, ids, skip, limit):
    """Refunds a module approved and the books now owe, oldest first."""
    found = []
    for module in MODULES.values():
        setup = await module_setup(db, ctx.tenant_id, module.code)
        head = (await head_map(db, ctx.tenant_id, module.code)).get("REFUNDS_PAYABLE")
        fund = await db.scalar(select(FinFund).where(FinFund.id == (setup.get("fundId") or "")))
        if head is None or fund is None:
            continue
        L, undone = module.ledger, aliased(module.ledger)
        stmt = (select(L, module.owner_number).outerjoin(module.owner_model, module.owner_key == module.owner_column)
                .join(FinSourceLink, (FinSourceLink.source_id == L.id) & (FinSourceLink.source_type == module.ledger_type)
                      & (FinSourceLink.tenant_id == ctx.tenant_id))
                .where(L.tenant_id == ctx.tenant_id, L.txn_type == "REFUND", L.amount > 0, L.is_reversal.is_(False),
                       L.id.notin_(_taken(ctx, "REFUND")),
                       L.id.notin_(select(undone.reversal_of_id).where(undone.tenant_id == ctx.tenant_id, undone.reversal_of_id.isnot(None)))))
        if ids is not None:
            stmt = stmt.where(L.id.in_(ids))
        if _like(search):
            stmt = stmt.where(or_(module.owner_number.ilike(_like(search)), L.reference_no.ilike(_like(search)), L.narration.ilike(_like(search))))
        for entry, number in (await db.execute(stmt)).all():
            found.append({"kind": "REFUND", "refId": entry.id, "reference": f"{module.code} {number}", "payee": f"{module.name} {number}",
                          "detail": entry.narration or "Refund of excess payment", "amount": float(entry.amount), "date": entry.entry_date,
                          "fund": fund, "headId": head.id, "functionId": setup.get("functionId"), "vendor": None})
    found.sort(key=lambda x: (x["date"], x["reference"]))
    return found[skip:skip + limit], len(found)


async def _labour_cess_waiting(db, ctx, search, ids, skip, limit):
    """Cess collected with building permits, handed over by the town planning office for the welfare board, once it is in the books (SRS BPM-FR-009)."""
    from app.api.v1.bpm.rules import settings_of
    module, setup = MODULES["BPM"], await module_setup(db, ctx.tenant_id, "BPM")
    code = (await module.account_codes(db, ctx.tenant_id))["LABOUR_CESS"]
    head = (await head_map(db, ctx.tenant_id, "BPM")).get(code)
    fund = await db.scalar(select(FinFund).where(FinFund.id == (setup.get("fundId") or "")))
    if head is None or fund is None:
        return [], 0
    L, R = module.ledger, BpmCessRemit
    unposted = select(BpmCessItem.remit_id).join(L, or_(L.ref_no == BpmCessItem.app_no, BpmCessItem.app_no.like(L.ref_no.concat("/%")))).where(BpmCessItem.tenant_id == ctx.tenant_id, L.tenant_id == ctx.tenant_id, L.component == "LABOUR_CESS",
                                                                                         module._unposted(ctx.tenant_id))
    stmt = select(R).where(R.tenant_id == ctx.tenant_id, R.id.notin_(_taken(ctx, "LABCESS")), R.id.notin_(unposted))
    if ids is not None:
        stmt = stmt.where(R.id.in_(ids))
    if _like(search):
        stmt = stmt.where(R.remit_no.ilike(_like(search)))
    rows, total = await paginate(db, stmt.order_by(R.created_at), skip, limit)
    payee = (await settings_of(db, ctx.tenant_id))["cess"]["payee"]
    return [{"kind": "LABCESS", "refId": r.id, "reference": r.remit_no, "payee": payee, "detail": f"Labour cess collected with {r.permits} building permit{'' if r.permits == 1 else 's'} up to {r.upto:%d %b %Y}",
             "amount": float(r.amount), "date": r.created_at.date(), "fund": fund, "headId": head.id, "functionId": setup.get("functionId"), "vendor": None, "named": True, "challan": True} for r, in rows], total


# the other registers (payroll, loans, GST) add their own lists of what is waiting
WAITING = {"BILL": _bills_waiting, "ADVANCE": _advances_waiting, "DEDUCTION": _deductions_waiting, "REFUND": _refunds_waiting,
           "LABCESS": _labour_cess_waiting}


def _payable_view(x: Dict) -> Dict:
    vendor = x["vendor"]
    named = x.get("named")  # the register already knows who is paid
    problem = None
    if vendor is not None and vendor.status != "ACTIVE":
        problem = "The payee is blocked." if vendor.status == "BLOCKED" else "The payee's details are waiting to be verified."
    elif vendor is not None and not (vendor.account_number and vendor.ifsc):
        problem = "No bank account on record: it can only be paid by cheque."
    return {"kind": x["kind"], "refId": x["refId"], "reference": x["reference"], "payee": x["payee"], "detail": x["detail"],
            "amount": x["amount"], "date": x["date"], "fundId": x["fund"].id, "fundCode": x["fund"].code,
            "accountNumber": mask(vendor.account_number) if vendor else mask(x["account"]) if x.get("account") else None,
            "ifsc": vendor.ifsc if vendor else x.get("ifsc"), "needsPayee": vendor is None and not named, "problem": problem}


@router.get("/payables")
async def payables(kind: str = Query("BILL"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payments.view")
    if kind not in WAITING:
        raise bad_request("Choose bills, advances, deductions or refunds.")
    rows, total = await WAITING[kind](db, ctx, search, None, skip, limit)
    counts = {k: (await WAITING[k](db, ctx, None, None, 0, 1))[1] for k in WAITING}
    return {**page([_payable_view(x) for x in rows], total, skip, limit), "counts": counts}


# ------------------------------------------------------------------------------------------------
# Money free in the bank
# ------------------------------------------------------------------------------------------------

async def bank_position(db: AsyncSession, ctx: FinContext, bank: FinBankAccount, exclude_payment: Optional[str] = None) -> Dict[str, Decimal]:
    balance = money(await db.scalar(
        select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0)).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == bank.account_head_id, FinVoucher.status == "POSTED")) or 0)
    stmt = (select(func.coalesce(func.sum(FinPaymentItem.amount), 0)).join(FinPayment, FinPayment.id == FinPaymentItem.payment_id)
            .where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPayment.bank_account_id == bank.id, FinPaymentItem.status == "PENDING",
                   FinPayment.status.in_(("PREPARED", "APPROVED"))))
    if exclude_payment:
        stmt = stmt.where(FinPayment.id != exclude_payment)
    ordered = money(await db.scalar(stmt) or 0)
    return {"balance": balance, "ordered": ordered, "free": money(balance - ordered)}


@router.get("/payments/banks")
async def paying_banks(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The accounts money can be paid from, with what is free after orders already waiting."""
    ctx.require("payments.view")
    stmt = (select(FinBankAccount, FinFund, FinAccountHead).join(FinFund, FinFund.id == FinBankAccount.fund_id)
            .join(FinAccountHead, FinAccountHead.id == FinBankAccount.account_head_id)
            .where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.is_active.is_(True)))
    if _like(search):
        stmt = stmt.where(or_(FinBankAccount.bank_name.ilike(_like(search)), FinAccountHead.name.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinFund.code, FinBankAccount.bank_name, FinAccountHead.code), skip, limit)
    items = []
    for bank, fund, head in rows:
        p = await bank_position(db, ctx, bank)
        items.append({"id": bank.id, "label": f"{bank.bank_name} {mask(bank.account_number)} · {head.name}", "fundId": fund.id,
                      "fundCode": fund.code, "balance": float(p["balance"]), "ordered": float(p["ordered"]), "free": float(p["free"])})
    return page(items, total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Payment orders
# ------------------------------------------------------------------------------------------------

async def _payment(db: AsyncSession, ctx: FinContext, payment_id: str, lock: bool = False) -> FinPayment:
    stmt = select(FinPayment).where(FinPayment.tenant_id == ctx.tenant_id, FinPayment.id == payment_id)
    if lock:
        stmt = stmt.with_for_update()
    payment = await db.scalar(stmt)
    if payment is None:
        raise not_found("This payment order was not found.")
    return payment


async def _items(db: AsyncSession, payment_id: str) -> List[FinPaymentItem]:
    return list((await db.execute(select(FinPaymentItem).where(FinPaymentItem.payment_id == payment_id)
                                  .order_by(FinPaymentItem.payee_name, FinPaymentItem.reference))).scalars().all())


async def _row(db: AsyncSession, payment: FinPayment) -> Dict:
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == payment.bank_account_id))
    fund = await db.scalar(select(FinFund).where(FinFund.id == payment.fund_id))
    items = await _items(db, payment.id)
    names = sorted({i.payee_name for i in items})
    return {"id": payment.id, "paymentNo": payment.payment_no, "bankLabel": f"{bank.bank_name} {mask(bank.account_number)}", "fundCode": fund.code,
            "mode": payment.mode, "instrumentNo": payment.instrument_no, "narration": payment.narration, "total": float(payment.total),
            "status": payment.status, "preparedBy": payment.prepared_by, "preparedAt": payment.prepared_at, "decidedBy": payment.decided_by,
            "decidedAt": payment.decided_at, "remark": payment.remark, "count": len(items),
            "payees": names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "") if names else "",
            "paid": float(sum((i.amount for i in items if i.status == "PAID"), ZERO)),
            "failed": sum(1 for i in items if i.status == "FAILED"), "waiting": sum(1 for i in items if i.status == "PENDING")}


@router.get("/payments")
async def list_payments(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payments.view")
    stmt = select(FinPayment).where(FinPayment.tenant_id == ctx.tenant_id)
    if _like(search):
        named = select(FinPaymentItem.payment_id).where(FinPaymentItem.tenant_id == ctx.tenant_id,
                                                        or_(FinPaymentItem.payee_name.ilike(_like(search)),
                                                            FinPaymentItem.reference.ilike(_like(search)), FinPaymentItem.utr.ilike(_like(search))))
        stmt = stmt.where(or_(FinPayment.payment_no.ilike(_like(search)), FinPayment.narration.ilike(_like(search)), FinPayment.id.in_(named)))
    if status:
        stmt = stmt.where(FinPayment.status == status)
    rows, total = await paginate(db, stmt.order_by(FinPayment.prepared_at.desc()), skip, limit)
    return page([await _row(db, r[0]) for r in rows], total, skip, limit)


async def _approve_blocker(db: AsyncSession, ctx: FinContext, payment: FinPayment) -> Optional[str]:
    if payment.status != "PREPARED" or not ctx.can("payments.approve"):
        return None
    if payment.prepared_by == ctx.username:
        return "You prepared this payment order, so someone else must approve it."
    return await limit_blocker(db, ctx, payment.total, "payment order")


async def detail(db: AsyncSession, ctx: FinContext, payment: FinPayment) -> Dict:
    items = await _items(db, payment.id)
    full = ctx.can("payments.approve") or ctx.can("payments.record")
    vouchers = {v.id: v.voucher_no or v.draft_no for v in (await db.execute(select(FinVoucher).where(
        FinVoucher.id.in_([i.voucher_id for i in items if i.voucher_id] or [""])))).scalars().all()}
    blocker = await _approve_blocker(db, ctx, payment)
    untouched = all(i.status != "PAID" for i in items)
    return {**await _row(db, payment), "blocker": blocker,
            "items": [{"id": i.id, "kind": i.kind, "kindName": KIND_NAMES[i.kind], "refId": i.ref_id, "reference": i.reference,
                       "payeeName": i.payee_name, "accountNumber": i.account_number if full else mask(i.account_number), "ifsc": i.ifsc,
                       "amount": float(i.amount), "status": i.status, "utr": i.utr, "paidOn": i.paid_on, "failureReason": i.failure_reason,
                       "voucherId": i.voucher_id, "voucherNo": vouchers.get(i.voucher_id)} for i in items],
            "can": {"approve": payment.status == "PREPARED" and ctx.can("payments.approve") and blocker is None,
                    "reject": payment.status == "PREPARED" and ctx.can("payments.approve") and payment.prepared_by != ctx.username,
                    "cancel": payment.status in ("PREPARED", "APPROVED") and untouched and ctx.can("payments.prepare"),
                    "record": payment.status == "APPROVED" and ctx.can("payments.record"),
                    "file": payment.status in ("APPROVED", "COMPLETED") and (full or ctx.can("payments.prepare"))}}


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payments.view")
    return await detail(db, ctx, await _payment(db, ctx, payment_id))


async def make_payment(db: AsyncSession, ctx: FinContext, payload: PaymentIn) -> FinPayment:
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id == payload.bank_account_id)
                           .with_for_update())
    if bank is None or not bank.is_active:
        raise bad_request("Choose a bank account that is in use.")
    if payload.mode == "CHEQUE" and not (payload.instrument_no or "").strip():
        raise bad_request("Give the cheque number.")
    if len({(i.kind, i.ref_id) for i in payload.items}) != len(payload.items):
        raise bad_request("Something is on the order twice.")
    chosen: List[Dict] = []
    for kind in WAITING:
        ids = [i.ref_id for i in payload.items if i.kind == kind]
        if not ids:
            continue
        rows, _ = await WAITING[kind](db, ctx, None, ids, 0, len(ids))
        if len(rows) != len(ids):
            raise conflict("Something chosen is no longer waiting to be paid. Refresh the list and choose again.")
        chosen.extend(rows)
    given = {(i.kind, i.ref_id): i for i in payload.items}
    items, total = [], ZERO
    for x in chosen:
        extra, vendor = given[(x["kind"], x["refId"])], x["vendor"]
        if x["fund"].id != bank.fund_id:
            raise bad_request(f"{x['reference']} is a {x['fund'].code} fund payment. Pay it from a bank account of that fund.")
        if vendor is not None:
            if vendor.status != "ACTIVE":
                raise bad_request(f"{vendor.name} is not verified, so cannot be paid.")
            name, account, ifsc = vendor.name, vendor.account_number, vendor.ifsc
        elif x.get("account"):  # an employee's account, as Payroll sent it
            name, account, ifsc = x["payee"], x["account"], x["ifsc"]
        else:
            name = (extra.payee_name or "").strip() or (x["payee"] if x["kind"] == "DEDUCTION" or x.get("named") else "")
            account, ifsc = extra.account_number or None, (extra.ifsc or "").upper() or None
            if not name:
                raise bad_request(f"Name who receives {x['reference']}.")
            if ifsc and not re.match(IFSC_PATTERN, ifsc):
                raise bad_request(f"{x['reference']}: that is not the shape of an IFSC.")
        # tax and cess are paid by challan; everyone else paid electronically needs an account
        if payload.mode != "CHEQUE" and not (x["kind"] == "DEDUCTION" or x.get("challan")) and not (account and ifsc):
            raise bad_request(f"{name} has no bank account and IFSC. Pay by cheque or add the account.")
        items.append(FinPaymentItem(tenant_id=ctx.tenant_id, kind=x["kind"], ref_id=x["refId"], reference=x["reference"][:80],
                                    payee_name=name, account_number=account, ifsc=ifsc, amount=money(x["amount"]), head_id=x["headId"],
                                    function_id=x["functionId"]))
        total += money(x["amount"])
    free = (await bank_position(db, ctx, bank))["free"]
    if total > free:
        raise bad_request(f"The order is ₹{total:,.2f} but only ₹{max(free, ZERO):,.2f} is free in this account after orders already waiting.")
    year = today().year if today().month >= 4 else today().year - 1
    payment = FinPayment(tenant_id=ctx.tenant_id, payment_no=f"PO/{year}-{(year + 1) % 100:02d}/{await next_number(db, ctx.tenant_id, f'payment:{year}'):05d}",
                         bank_account_id=bank.id, fund_id=bank.fund_id, mode=payload.mode, instrument_no=payload.instrument_no or None,
                         narration=payload.narration, total=total, prepared_by=ctx.username)
    db.add(payment)
    await db.flush()
    for item in items:
        item.payment_id = payment.id
        db.add(item)
    audit(db, ctx, "PAYMENT_PREPARED", "payment", payment.id, None, {"paymentNo": payment.payment_no, "total": float(total)})
    await db.flush()
    return payment


@router.post("/payments", status_code=201)
async def prepare_payment(payload: PaymentIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payments.prepare")
    payment = await make_payment(db, ctx, payload)
    await db.commit()
    return await detail(db, ctx, payment)


async def _still_payable(db: AsyncSession, ctx: FinContext, item: FinPaymentItem) -> Optional[str]:
    """Why an item can no longer be paid: its source or the payee changed since the order was prepared."""
    vendor_id = None
    if item.kind in ("BILL", "DEDUCTION"):
        bill_id = item.ref_id
        if item.kind == "DEDUCTION":
            bill_id = await db.scalar(select(FinBillDeduction.bill_id).where(FinBillDeduction.id == item.ref_id))
        bill = await db.scalar(select(FinBill).where(FinBill.id == bill_id))
        if bill is None or bill.status != "PASSED" or await db.scalar(
                select(FinVoucher.id).where(FinVoucher.reversal_of_id == bill.voucher_id, FinVoucher.status.in_(("DRAFT", "SUBMITTED"))).limit(1)):
            return f"{item.reference}: the bill is being reversed."
        vendor_id = bill.vendor_id if item.kind == "BILL" else None
    elif item.kind == "ADVANCE":
        vendor_id = await db.scalar(select(FinAdvance.vendor_id).where(FinAdvance.id == item.ref_id))
    if item.kind in STILL_PAYABLE:
        return await STILL_PAYABLE[item.kind](db, ctx, item)
    if vendor_id:
        vendor = await db.scalar(select(FinVendor).where(FinVendor.id == vendor_id))
        if vendor.status != "ACTIVE" or (vendor.account_number or None) != item.account_number or (vendor.ifsc or None) != item.ifsc:
            return f"{vendor.name}'s details changed after the order was prepared. Cancel it and prepare it again once they are verified."
    return None


@router.post("/payments/{payment_id}/approve")
async def approve_payment(payment_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payments.approve")
    payment = await _payment(db, ctx, payment_id, lock=True)
    await approve(db, ctx, payment, payload.remark)
    await db.commit()
    return await detail(db, ctx, payment)


async def approve(db: AsyncSession, ctx: FinContext, payment: FinPayment, remark: Optional[str] = None) -> None:
    if payment.status != "PREPARED":
        raise conflict("This payment order is not waiting for approval.")
    blocker = await _approve_blocker(db, ctx, payment)
    if blocker:
        raise forbidden(blocker)
    for item in await _items(db, payment.id):
        reason = await _still_payable(db, ctx, item)
        if reason:
            raise conflict(reason)
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == payment.bank_account_id).with_for_update())
    free = (await bank_position(db, ctx, bank, payment.id))["free"]
    if payment.total > free:
        raise conflict(f"Only ₹{max(free, ZERO):,.2f} is now free in this account.")
    payment.status, payment.decided_by, payment.decided_at, payment.remark = "APPROVED", ctx.username, utcnow(), remark
    audit(db, ctx, "PAYMENT_APPROVED", "payment", payment.id, None, {"total": float(payment.total)})
    await db.flush()


async def _drop(db: AsyncSession, ctx: FinContext, payment: FinPayment, status: str, reason: str) -> None:
    for item in await _items(db, payment.id):
        if item.status == "PENDING":
            item.status = "DROPPED"
    payment.status, payment.remark = status, reason
    if status == "REJECTED":
        payment.decided_by, payment.decided_at = ctx.username, utcnow()
    audit(db, ctx, f"PAYMENT_{status}", "payment", payment.id, None, {"reason": reason})


@router.post("/payments/{payment_id}/reject")
async def reject_payment(payment_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payments.approve")
    payment = await _payment(db, ctx, payment_id, lock=True)
    if payment.status != "PREPARED":
        raise conflict("This payment order is not waiting for approval.")
    if payment.prepared_by == ctx.username:
        raise forbidden("You prepared this order. Cancel it instead.")
    await _drop(db, ctx, payment, "REJECTED", payload.reason)
    await db.commit()
    return await detail(db, ctx, payment)


@router.post("/payments/{payment_id}/cancel")
async def cancel_payment(payment_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payments.prepare")
    payment = await _payment(db, ctx, payment_id, lock=True)
    if payment.status not in ("PREPARED", "APPROVED") or any(i.status == "PAID" for i in await _items(db, payment.id)):
        raise conflict("Only an order nothing has been paid from can be cancelled.")
    await _drop(db, ctx, payment, "CANCELLED", payload.reason)
    await db.commit()
    return await detail(db, ctx, payment)


async def record_result(db: AsyncSession, ctx: FinContext, payment: FinPayment, payload: PaymentResultIn) -> Optional[FinVoucher]:
    """What the bank did. Paid items go into the books; failed ones go back to the waiting list."""
    if payment.status != "APPROVED":
        raise conflict("Results are recorded against an approved payment order.")
    waiting = {i.id: i for i in await _items(db, payment.id) if i.status == "PENDING"}
    if len(set(payload.item_ids)) != len(payload.item_ids) or any(i not in waiting for i in payload.item_ids):
        raise conflict("One of these has already been recorded. Refresh the order.")
    chosen = [waiting[i] for i in payload.item_ids]
    voucher = None
    if payload.paid:
        reference = (payload.utr or "").strip() or (payment.instrument_no if payment.mode == "CHEQUE" else "")
        if not reference:
            raise bad_request("Give the bank's transaction reference (UTR).")
        if payload.paid_on > today() or payload.paid_on < (payment.decided_at + datetime.timedelta(minutes=330)).date():
            raise bad_request("Date it between the day the order was approved and today.")
        bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == payment.bank_account_id))
        debits: Dict = {}
        for item in chosen:
            reason = await _still_payable(db, ctx, item) if item.kind != "ADVANCE" else None
            if reason and "reversed" in reason:
                raise conflict(reason)
            key = (item.head_id, item.function_id)
            debits[key] = debits.get(key, ZERO) + item.amount
        line = lambda head, function, dr, cr: {"account_head_id": head, "function_id": function, "ward_id": None, "debit": dr, "credit": cr,  # noqa: E731
                                               "narration": None}
        entries = [line(head, function, amount, ZERO) for (head, function), amount in debits.items()]
        total = sum(debits.values(), ZERO)
        entries.append(line(bank.account_head_id, chosen[0].function_id, ZERO, total))
        names = ", ".join(sorted({i.payee_name for i in chosen}))
        voucher = await new_voucher(db, ctx, voucher_type="PAYMENT", fund_id=payment.fund_id, voucher_date=payload.paid_on,
                                    narration=f"Payment order {payment.payment_no} to {names}"[:1000], reference=reference,
                                    source_module="PAYMENT",
                                    source_key=f"PAYMENT:{payment.id}:{await next_number(db, ctx.tenant_id, 'payment-voucher')}", lines=entries)
        # the order was prepared and approved by two people; recording the bank's result does not approve it again
        voucher.prepared_by, voucher.submitted_at = payment.prepared_by, payment.prepared_at
        await write_to_books(db, ctx, voucher, payment.decided_by)
        audit(db, ctx, "VOUCHER_POSTED", "voucher", voucher.id, None, {"voucherNo": voucher.voucher_no, "from": payment.payment_no})
        for item in chosen:
            item.status, item.utr, item.paid_on, item.voucher_id = "PAID", reference, payload.paid_on, voucher.id
    else:
        if not (payload.failure_reason or "").strip():
            raise bad_request("Say why the bank did not pay.")
        for item in chosen:
            item.status, item.failure_reason = "FAILED", payload.failure_reason.strip()
    await db.flush()
    if not any(i.status == "PENDING" for i in await _items(db, payment.id)):
        payment.status = "COMPLETED"
    audit(db, ctx, "PAYMENT_PAID" if payload.paid else "PAYMENT_FAILED", "payment", payment.id, None,
          {"items": len(chosen), "voucherNo": voucher.voucher_no if voucher else None})
    await db.flush()
    return voucher


@router.post("/payments/{payment_id}/result")
async def payment_result(payment_id: str, payload: PaymentResultIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payments.record")
    payment = await _payment(db, ctx, payment_id, lock=True)
    voucher = await record_result(db, ctx, payment, payload)
    await db.commit()
    return {**await detail(db, ctx, payment), "postedVoucherNo": voucher.voucher_no if voucher else None}


@router.get("/payments/{payment_id}/file")
async def payment_file(payment_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The order as a file for the bank or treasury, with full account numbers."""
    if not (ctx.can("payments.approve") or ctx.can("payments.record") or ctx.can("payments.prepare")):
        ctx.require("payments.prepare")
    payment = await _payment(db, ctx, payment_id)
    if payment.status not in ("APPROVED", "COMPLETED"):
        raise conflict("Only an approved order can be sent to the bank.")
    items = [i for i in await _items(db, payment.id) if i.status != "DROPPED"]
    notes = [f"Payment order {payment.payment_no}, {MODES[payment.mode]}, approved by {payment.decided_by}",
             "Not digitally signed: send it through the bank's or treasury's own signed channel"]
    return csv_response(f"{payment.payment_no.replace('/', '-')}.csv",
                        ["serial", "payee", "account number", "IFSC", "amount", "reference", "status", "UTR", "paid on"],
                        [[n, i.payee_name, f"'{i.account_number}" if i.account_number else "", i.ifsc or "", f"{i.amount:.2f}", i.reference,
                          i.status, i.utr or "", i.paid_on or ""] for n, i in enumerate(items, start=1)], notes)


# ------------------------------------------------------------------------------------------------
# What was deducted, and whether it has reached government (the figures returns and certificates are made from)
# ------------------------------------------------------------------------------------------------

def _deduction_query(ctx: FinContext, search, category, date_from, date_to):
    D, I = FinBillDeduction, FinPaymentItem
    paid = select(I.ref_id.label("did"), I.utr.label("utr"), I.paid_on.label("paid_on")).where(
        I.tenant_id == ctx.tenant_id, I.kind == "DEDUCTION", I.status == "PAID").subquery()
    stmt = (select(D, FinDeductionRule, FinBill, FinVendor, paid.c.utr, paid.c.paid_on)
            .join(FinDeductionRule, FinDeductionRule.id == D.rule_id).join(FinBill, FinBill.id == D.bill_id)
            .join(FinVendor, FinVendor.id == FinBill.vendor_id).outerjoin(paid, paid.c.did == D.id)
            .where(D.tenant_id == ctx.tenant_id, D.amount > 0, FinBill.status == "PASSED"))
    if _like(search):
        stmt = stmt.where(or_(FinBill.bill_no.ilike(_like(search)), FinVendor.name.ilike(_like(search)), FinVendor.pan.ilike(_like(search)),
                              FinDeductionRule.section.ilike(_like(search))))
    if category:
        stmt = stmt.where(D.category == category)
    if date_from:
        stmt = stmt.where(FinBill.passed_at >= datetime.datetime.combine(date_from, datetime.time.min))
    if date_to:
        stmt = stmt.where(FinBill.passed_at < datetime.datetime.combine(date_to + datetime.timedelta(days=1), datetime.time.min))
    return stmt.order_by(FinBill.passed_at.desc(), FinDeductionRule.code)


def _deduction_row(d, rule, bill, vendor, utr, paid_on) -> Dict:
    state = "HELD" if d.category == "RETENTION" else "KEPT" if d.category == "OTHER" else "REMITTED" if paid_on else "TO_REMIT"
    return {"id": d.id, "billId": bill.id, "billNo": bill.bill_no, "passedOn": bill.passed_at.date(), "vendorName": vendor.name, "pan": vendor.pan,
            "gstin": vendor.gstin, "code": rule.code, "name": rule.name, "category": d.category, "categoryName": CATEGORIES[d.category],
            "section": rule.section, "base": float(d.base), "rate": float(d.rate), "amount": float(d.amount), "state": state, "challan": utr,
            "remittedOn": paid_on}


@router.get("/deductions")
async def list_deductions(search: Optional[str] = Query(None), category: Optional[str] = Query(None),
                          date_from: Optional[datetime.date] = Query(None, alias="from"), date_to: Optional[datetime.date] = Query(None, alias="to"),
                          skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payments.view")
    rows, total = await paginate(db, _deduction_query(ctx, search, category, date_from, date_to), skip, limit)
    return page([_deduction_row(*r) for r in rows], total, skip, limit)


@router.get("/deductions/export")
async def export_deductions(category: Optional[str] = Query(None), date_from: Optional[datetime.date] = Query(None, alias="from"),
                            date_to: Optional[datetime.date] = Query(None, alias="to"),
                            ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payments.view")
    rows = [_deduction_row(*r) for r in (await db.execute(_deduction_query(ctx, None, category, date_from, date_to))).all()]
    return csv_response("deductions.csv",
                        ["bill", "passed on", "payee", "PAN", "GSTIN", "deduction", "section", "base", "rate %", "amount", "state", "challan", "remitted on"],
                        [[r["billNo"], r["passedOn"], r["vendorName"], r["pan"] or "", r["gstin"] or "", r["name"], r["section"] or "", r["base"],
                          r["rate"], r["amount"], r["state"], r["challan"] or "", r["remittedOn"] or ""] for r in rows],
                        ["Working figures for returns and certificates. Returns are filed on the government portals, not from here."])


# ------------------------------------------------------------------------------------------------
# A payment that came back is undone by reversing its voucher
# ------------------------------------------------------------------------------------------------

async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    if voucher.source_module != "PAYMENT":
        return None
    advances = select(FinPaymentItem.ref_id).where(FinPaymentItem.voucher_id == voucher.id, FinPaymentItem.kind == "ADVANCE")
    if await db.scalar(select(FinAdvanceRecovery.id).outerjoin(FinBill, FinBill.id == FinAdvanceRecovery.bill_id)
                       .where(FinAdvanceRecovery.advance_id.in_(advances), FinAdvanceRecovery.amount > 0,
                              or_(FinAdvanceRecovery.bill_id.is_(None), FinBill.status.in_(("SUBMITTED", "PASSED")))).limit(1)):
        return "Part of an advance paid by this voucher has already been recovered. Undo the recovery first."
    return None


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if not voucher.reversal_of_id:
        return
    original = await db.scalar(select(FinVoucher).where(FinVoucher.id == voucher.reversal_of_id))
    if original is None or original.source_module != "PAYMENT":
        return
    reason = await _reversal_guard(db, ctx, original)
    if reason:
        raise conflict(reason)
    items = (await db.execute(select(FinPaymentItem).where(FinPaymentItem.tenant_id == ctx.tenant_id,
                                                           FinPaymentItem.voucher_id == original.id))).scalars().all()
    for item in items:  # back on the waiting list
        item.status, item.failure_reason = "FAILED", f"Reversed by {voucher.voucher_no}"
    if items:
        audit(db, ctx, "PAYMENT_REVERSED", "payment", items[0].payment_id, None, {"voucherNo": voucher.voucher_no})


REVERSAL_GUARDS.append(_reversal_guard)
POSTED_HOOKS.append(_on_posted)
