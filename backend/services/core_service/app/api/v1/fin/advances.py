"""
Advances and imprest (FIN-F14). An advance is asked for, approved by someone else and paid through a payment order. It comes
back from the payee's bills (a share of each, worked out automatically) or as money received. An imprest stays outstanding:
bills of type IMPREST top it up with what was spent.
"""
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAdvanceRecovery, FinBill, FinFunction, FinFund, FinPayment, FinPaymentItem, FinVendor, FinVoucher,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import AdvanceIn, AdvanceReturnIn, OptionalRemark, ReasonBody
from .common import FinContext, audit, fin_context, next_number
from .vendors import active_vendor
from .vouchers import limit_blocker, new_voucher, submit_voucher

router = APIRouter()
ZERO = Decimal("0.00")
KINDS = {"MOBILISATION": "Mobilisation advance", "SUPPLIER": "Advance to a supplier", "STAFF": "Staff advance", "IMPREST": "Imprest"}


async def amounts(db: AsyncSession, tenant_id: str, advance_ids: Iterable[str], exclude_bill: Optional[str] = None) -> Dict[str, Dict[str, Decimal]]:
    """advance id -> what has been paid out, got back (in the books) and is waiting to come back (a bill or voucher not yet through)."""
    ids = list(advance_ids)
    out = {i: {"paid": ZERO, "recovered": ZERO, "waiting": ZERO} for i in ids}
    if not ids:
        return out
    paid = await db.execute(select(FinPaymentItem.ref_id, func.sum(FinPaymentItem.amount)).where(
        FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind == "ADVANCE", FinPaymentItem.status == "PAID",
        FinPaymentItem.ref_id.in_(ids)).group_by(FinPaymentItem.ref_id))
    for ref, value in paid.all():
        out[ref]["paid"] = money(value or 0)
    rows = (await db.execute(
        select(FinAdvanceRecovery, FinBill.status, FinVoucher.status, FinVoucher.reversed_by_id)
        .outerjoin(FinBill, FinBill.id == FinAdvanceRecovery.bill_id)
        .outerjoin(FinVoucher, FinVoucher.id == FinAdvanceRecovery.voucher_id)
        .where(FinAdvanceRecovery.tenant_id == tenant_id, FinAdvanceRecovery.advance_id.in_(ids)))).all()
    for r, bill_status, voucher_status, reversed_by in rows:
        if r.bill_id:
            if r.bill_id == exclude_bill:
                continue
            state = "recovered" if bill_status == "PASSED" else "waiting" if bill_status == "SUBMITTED" else None
        else:
            state = (None if reversed_by or voucher_status == "DISCARDED" else "recovered" if voucher_status == "POSTED" else "waiting")
        if state:
            out[r.advance_id][state] += r.amount
    return out


def _state(a: FinAdvance, v: Dict[str, Decimal]) -> str:
    if a.status != "APPROVED":
        return a.status
    if v["paid"] == 0:
        return "TO_PAY"
    return "OUTSTANDING" if v["paid"] - v["recovered"] > 0 else "CLOSED"


def _query(ctx: FinContext):
    return (select(FinAdvance, FinVendor, FinFund, FinFunction, FinAccountHead)
            .join(FinVendor, FinVendor.id == FinAdvance.vendor_id).join(FinFund, FinFund.id == FinAdvance.fund_id)
            .join(FinFunction, FinFunction.id == FinAdvance.function_id).join(FinAccountHead, FinAccountHead.id == FinAdvance.head_id)
            .where(FinAdvance.tenant_id == ctx.tenant_id))


async def _dicts(db: AsyncSession, ctx: FinContext, rows) -> List[Dict]:
    figures = await amounts(db, ctx.tenant_id, [r[0].id for r in rows])
    out = []
    for a, vendor, fund, function, head in rows:
        v = figures[a.id]
        outstanding = money(v["paid"] - v["recovered"])
        out.append({"id": a.id, "number": a.number, "kind": a.kind, "kindName": KINDS[a.kind], "vendorId": vendor.id, "vendorName": vendor.name,
                    "fundId": fund.id, "fundCode": fund.code, "functionName": function.name, "accountCode": head.code, "accountName": head.name,
                    "amount": float(a.amount), "recoveryPercent": float(a.recovery_percent), "purpose": a.purpose, "reference": a.reference,
                    "dueDate": a.due_date, "status": a.status, "state": _state(a, v), "paid": float(v["paid"]), "recovered": float(v["recovered"]),
                    "waiting": float(v["waiting"]), "outstanding": float(outstanding),
                    "overdue": bool(a.due_date and a.due_date < today() and outstanding > 0),
                    "requestedBy": a.requested_by, "decidedBy": a.decided_by, "decidedAt": a.decided_at, "remark": a.remark})
    return out


@router.get("/advances")
async def list_advances(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                        vendor_id: Optional[str] = Query(None, alias="vendorId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("advances.view")
    stmt = _query(ctx)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAdvance.number.ilike(like), FinAdvance.purpose.ilike(like), FinAdvance.reference.ilike(like), FinVendor.name.ilike(like)))
    if status:
        stmt = stmt.where(FinAdvance.status == status)
    if kind:
        stmt = stmt.where(FinAdvance.kind == kind)
    if vendor_id:
        stmt = stmt.where(FinAdvance.vendor_id == vendor_id)
    rows, total = await paginate(db, stmt.order_by(FinAdvance.created_at.desc()), skip, limit)
    return page(await _dicts(db, ctx, rows), total, skip, limit)


async def _one(db: AsyncSession, ctx: FinContext, advance_id: str) -> Dict:
    rows = (await db.execute(_query(ctx).where(FinAdvance.id == advance_id))).all()
    if not rows:
        raise not_found("This advance was not found.")
    data = (await _dicts(db, ctx, rows))[0]
    entries = (await db.execute(
        select(FinAdvanceRecovery, FinBill, FinVoucher)
        .outerjoin(FinBill, FinBill.id == FinAdvanceRecovery.bill_id).outerjoin(FinVoucher, FinVoucher.id == FinAdvanceRecovery.voucher_id)
        .where(FinAdvanceRecovery.advance_id == advance_id, FinAdvanceRecovery.amount > 0).order_by(FinAdvanceRecovery.created_at))).all()
    data["recoveries"] = [{"amount": float(r.amount), "date": r.created_at, "billId": bill.id if bill else None,
                           "from": f"Bill {bill.bill_no}" if bill else "Money received back",
                           "status": bill.status if bill else ("REVERSED" if voucher.reversed_by_id else voucher.status),
                           "voucherId": voucher.id if voucher else None,
                           "voucherNo": (voucher.voucher_no or voucher.draft_no) if voucher else None} for r, bill, voucher in entries]
    payment = (await db.execute(select(FinPayment.id, FinPayment.payment_no, FinPaymentItem.status, FinPaymentItem.utr, FinPaymentItem.paid_on)
                                .join(FinPaymentItem, FinPaymentItem.payment_id == FinPayment.id)
                                .where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "ADVANCE",
                                       FinPaymentItem.ref_id == advance_id).order_by(FinPayment.prepared_at.desc()).limit(1))).first()
    data["payment"] = {"id": payment[0], "number": payment[1], "status": payment[2], "utr": payment[3], "paidOn": payment[4]} if payment else None
    mine = data["requestedBy"] == ctx.username
    blocker = None
    if data["status"] == "REQUESTED" and ctx.can("advances.approve"):
        blocker = ("You asked for this advance, so someone else must approve it." if mine
                   else await limit_blocker(db, ctx, data["amount"], "advance"))
    data["blocker"] = blocker
    data["can"] = {"approve": data["status"] == "REQUESTED" and ctx.can("advances.approve") and blocker is None,
                   "reject": data["status"] == "REQUESTED" and ctx.can("advances.approve") and not mine,
                   "receive": ctx.can("advances.manage") and data["outstanding"] - data["waiting"] > 0}
    return data


@router.get("/advances/{advance_id}")
async def get_advance(advance_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("advances.view")
    return await _one(db, ctx, advance_id)


async def make_advance(db: AsyncSession, ctx: FinContext, payload: AdvanceIn) -> FinAdvance:
    vendor = await active_vendor(db, ctx, payload.vendor_id)
    if payload.kind in ("STAFF", "IMPREST") and vendor.kind != "EMPLOYEE":
        raise bad_request("Staff advances and imprest are given to an employee.")
    if payload.kind in ("MOBILISATION", "SUPPLIER") and vendor.kind == "EMPLOYEE":
        raise bad_request("Choose a contractor or supplier.")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.head_id))
    if head is None or head.kind != "ADVANCE_GIVEN" or not head.is_active or not head.is_posting:
        raise bad_request("Choose an account for advances given.")
    if not await db.scalar(select(FinFund.id).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == payload.fund_id, FinFund.is_active.is_(True))):
        raise bad_request("Choose a fund that is in use.")
    if not await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == ctx.tenant_id, FinFunction.id == payload.function_id)):
        raise bad_request("Choose a function.")
    if payload.due_date and payload.due_date < today():
        raise bad_request("The date it is due back cannot be in the past.")
    if payload.kind == "IMPREST":
        held = (await db.execute(select(FinAdvance).where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.vendor_id == vendor.id,
                                                          FinAdvance.kind == "IMPREST", FinAdvance.status.in_(("REQUESTED", "APPROVED"))))).scalars().all()
        figures = await amounts(db, ctx.tenant_id, [a.id for a in held])
        if any(_state(a, figures[a.id]) != "CLOSED" for a in held):
            raise conflict(f"{vendor.name} already holds an imprest. Close it before giving another.")
    advance = FinAdvance(tenant_id=ctx.tenant_id, number=f"ADV-{await next_number(db, ctx.tenant_id, 'advance'):05d}", kind=payload.kind,
                         vendor_id=vendor.id, fund_id=payload.fund_id, function_id=payload.function_id, head_id=head.id,
                         amount=money(payload.amount), recovery_percent=Decimal("0") if payload.kind == "IMPREST" else payload.recovery_percent,
                         purpose=payload.purpose, reference=payload.reference, due_date=payload.due_date, requested_by=ctx.username)
    db.add(advance)
    await db.flush()
    audit(db, ctx, "ADVANCE_ASKED", "advance", advance.id, None, {"number": advance.number, "amount": float(advance.amount)})
    return advance


@router.post("/advances", status_code=201)
async def ask_advance(payload: AdvanceIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("advances.manage")
    advance = await make_advance(db, ctx, payload)
    await db.commit()
    return await _one(db, ctx, advance.id)


async def decide_advance(db: AsyncSession, ctx: FinContext, advance_id: str, approve: bool, remark: Optional[str]) -> None:
    ctx.require("advances.approve")
    a = await db.scalar(select(FinAdvance).where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.id == advance_id).with_for_update())
    if a is None:
        raise not_found("This advance was not found.")
    if a.status != "REQUESTED":
        raise conflict("This advance has already been decided.")
    if a.requested_by == ctx.username:
        raise forbidden("You asked for this advance, so someone else must decide it.")
    if approve:
        blocker = await limit_blocker(db, ctx, a.amount, "advance")
        if blocker:
            raise forbidden(blocker)
        await active_vendor(db, ctx, a.vendor_id)
    a.status, a.decided_by, a.decided_at, a.remark = ("APPROVED" if approve else "REJECTED"), ctx.username, utcnow(), remark
    audit(db, ctx, f"ADVANCE_{a.status}", "advance", a.id, None, {"remark": remark})


@router.post("/advances/{advance_id}/approve")
async def approve_advance(advance_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    await decide_advance(db, ctx, advance_id, True, payload.remark)
    await db.commit()
    return await _one(db, ctx, advance_id)


@router.post("/advances/{advance_id}/reject")
async def reject_advance(advance_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    await decide_advance(db, ctx, advance_id, False, payload.reason)
    await db.commit()
    return await _one(db, ctx, advance_id)


@router.post("/advances/{advance_id}/returns", status_code=201)
async def receive_back(advance_id: str, payload: AdvanceReturnIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Money handed back by the payee: a receipt voucher someone else approves."""
    ctx.require("advances.manage")
    a = await db.scalar(select(FinAdvance).where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.id == advance_id).with_for_update())
    if a is None:
        raise not_found("This advance was not found.")
    figures = (await amounts(db, ctx.tenant_id, [a.id]))[a.id]
    free = money(figures["paid"] - figures["recovered"] - figures["waiting"])
    amount = money(payload.amount)
    if amount > free:
        raise bad_request(f"Only ₹{max(free, ZERO):,.2f} of this advance is still to come back.")
    cash = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.money_head_id))
    if cash is None or cash.kind not in CASH_KINDS or not cash.is_active or not cash.is_posting:
        raise bad_request("Choose the cash or bank account that received the money.")
    vendor = await db.scalar(select(FinVendor).where(FinVendor.id == a.vendor_id))
    line = lambda head, dr, cr: {"account_head_id": head, "function_id": a.function_id, "ward_id": None, "debit": dr, "credit": cr, "narration": None}  # noqa: E731
    voucher = await new_voucher(db, ctx, voucher_type="RECEIPT", fund_id=a.fund_id, voucher_date=payload.received_on,
                                narration=f"Advance {a.number} returned by {vendor.name}", reference=payload.reference or a.number,
                                source_module="ADVANCE", source_key=f"ADVANCE:{a.number}:{await next_number(db, ctx.tenant_id, 'advance-return')}",
                                lines=[line(cash.id, amount, 0), line(a.head_id, 0, amount)])
    db.add(FinAdvanceRecovery(tenant_id=ctx.tenant_id, advance_id=a.id, voucher_id=voucher.id, amount=amount, created_by=ctx.username))
    await submit_voucher(db, ctx, voucher)
    audit(db, ctx, "ADVANCE_RETURNED", "advance", a.id, None, {"amount": float(amount)})
    await db.commit()
    return await _one(db, ctx, a.id)
