"""The three-way match (SRS INV-FR-007): Finance pays for goods only when the order, what was accepted and the invoice say the same. Finance asks here."""
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import ZERO, money
from app.core.module_kit import bad_request, conflict
from app.db.fin_models import FinBill, FinDeductionRule
from app.db.inv_buy_models import InvOrder, InvReceipt

from .common import get_setting

NUMBER = re.compile(r"GRN-\d{4}-\d{5,}")
STATE_TEXT = {"DRAFT": "Being entered", "SUBMITTED": "With the accounts officer", "RETURNED": "Sent back", "PASSED": "Passed"}


def numbers_in(text: Optional[str]) -> List[str]:
    return list(dict.fromkeys(NUMBER.findall((text or "").upper())))


async def bills_for(db: AsyncSession, tenant_id: str, receipt_nos: Sequence[str], exclude: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """goods received note -> the bill that pays for it."""
    out: Dict[str, Dict[str, Any]] = {}
    nos = list(receipt_nos)
    for i in range(0, len(nos), 100):
        part = nos[i:i + 100]
        for b in (await db.execute(select(FinBill).where(FinBill.tenant_id == tenant_id, FinBill.status != "CANCELLED", or_(*[FinBill.grn_ref.ilike(f"%{n}%") for n in part])))).scalars().all():
            for n in numbers_in(b.grn_ref):
                if n in part and b.id != exclude:
                    out[n] = {"id": b.id, "billNo": b.bill_no, "status": b.status, "statusText": STATE_TEXT.get(b.status, b.status), "invoiceNo": b.invoice_no, "gross": b.gross}
    return out


async def hold_receipts(db: AsyncSession, tenant_id: str, grn_ref: Optional[str]) -> None:
    """Two bills for the same goods cannot be saved at the same moment."""
    nos = numbers_in(grn_ref)
    if nos:
        await db.execute(select(InvReceipt.id).where(InvReceipt.tenant_id == tenant_id, InvReceipt.receipt_no.in_(nos)).order_by(InvReceipt.receipt_no).with_for_update())


async def match_bill(db: AsyncSession, tenant_id: str, *, bill_type: str, commitment_id: Optional[str], grn_ref: Optional[str], gross: Decimal, exclude: Optional[str] = None,
                     strict: bool = True) -> Optional[Dict[str, Any]]:
    """What Stores says about a supplier's bill; None when it is not about goods the stores ordered. `strict` refuses a bill that does not agree; a preview only tells."""
    O, R = InvOrder, InvReceipt
    order = await db.scalar(select(O).where(O.tenant_id == tenant_id, O.commitment_id == commitment_id)) if commitment_id else None
    nos = numbers_in(grn_ref)
    rows = (await db.execute(select(R).where(R.tenant_id == tenant_id, R.receipt_no.in_(nos or [""])).order_by(R.receipt_no))).scalars().all()
    if order is None and not rows:
        if bill_type == "SUPPLY" and (await get_setting(db, tenant_id, "finance"))["everySupplyBillNeedsReceipt"] and strict:
            raise bad_request("This city pays for supplies only when the stores have received them. Choose an order the stores placed.")
        return None
    if order is not None and bill_type != "SUPPLY":
        raise bad_request(f"{order.order_no} is an order for goods. Enter this as a bill for supplies.")
    unknown = set(nos) - {r.receipt_no for r in rows}
    if unknown:
        raise bad_request(f"The stores have no goods received note {sorted(unknown)[0]}.")
    if order is None:
        order = await db.scalar(select(O).where(O.id == rows[0].order_id))
        raise bad_request(f"{rows[0].receipt_no} is for goods on order {order.order_no}. Choose that order.")
    if not rows:
        if strict:
            raise bad_request(f"Choose the goods received note for order {order.order_no}. The number typed is not one the stores gave." if (grn_ref or "").strip() else f"Choose the goods received note for order {order.order_no}.")
        return {"orderNo": order.order_no, "receipts": [], "accepted": ZERO, "difference": None, "penalty": ZERO, "lateDays": 0, "ruleId": None, "problem": "Choose the goods received note this invoice is for."}
    billed = await bills_for(db, tenant_id, nos, exclude)
    for r in rows:
        if r.order_id != order.id:
            raise bad_request(f"{r.receipt_no} is not for goods on order {order.order_no}.")
        if r.state != "INSPECTED":
            raise bad_request(f"{r.receipt_no} is {'called off' if r.state == 'CANCELLED' else 'still to be inspected'}. Goods are paid for once they are accepted.")
        if not r.value:
            raise bad_request(f"Nothing on {r.receipt_no} was accepted, so there is nothing to pay for.")
        if r.receipt_no in billed:
            raise conflict(f"{r.receipt_no} is already on bill {billed[r.receipt_no]['billNo']}.")
    accepted, penalty = sum((r.value for r in rows), ZERO), sum((r.penalty for r in rows), ZERO)
    gap = money(gross - accepted)
    problem = None
    if gap:
        which = rows[0].receipt_no if len(rows) == 1 else f"{len(rows)} goods received notes"
        problem = (f"The invoice is ₹{abs(gap):,.2f} {'more' if gap > 0 else 'less'} than the goods accepted: at the order’s price, {which} {'comes' if len(rows) == 1 else 'come'} to ₹{accepted:,.2f}. "
                   + ("Ask the supplier for a credit note or a corrected invoice." if gap > 0 else "Enter the amount for all of the goods accepted."))
        if strict:
            raise bad_request(problem)
    code = (await get_setting(db, tenant_id, "accounts")).get("penalty")
    rule = await db.scalar(select(FinDeductionRule.id).where(FinDeductionRule.tenant_id == tenant_id, FinDeductionRule.code == code, FinDeductionRule.is_active.is_(True))) if code and penalty else None
    return {"orderNo": order.order_no, "receipts": [r.receipt_no for r in rows], "accepted": accepted, "difference": gap, "penalty": penalty, "lateDays": max(r.late_days for r in rows), "ruleId": rule, "problem": problem}


async def not_billed(db: AsyncSession, tenant_id: str) -> Dict[str, Decimal]:
    """stock account -> what goods in the stores are worth that no passed bill has put in the books yet."""
    O, R = InvOrder, InvReceipt
    rows = (await db.execute(select(R.receipt_no, R.value, O.head_id).join(O, O.id == R.order_id).where(R.tenant_id == tenant_id, R.state == "INSPECTED", R.value > 0, O.head_id.isnot(None)))).all()
    bills = await bills_for(db, tenant_id, [n for n, _, _ in rows])
    out: Dict[str, Decimal] = {}
    for no, value, head in rows:
        if bills.get(no, {}).get("status") != "PASSED":
            out[head] = out.get(head, ZERO) + value
    return out


async def to_pay(db: AsyncSession, tenant_id: str, commitment_id: str, exclude: Optional[str] = None) -> Dict[str, Any]:
    """The goods received notes of an order that a new bill can pay for."""
    O, R = InvOrder, InvReceipt
    order = await db.scalar(select(O).where(O.tenant_id == tenant_id, O.commitment_id == commitment_id))
    if order is None:
        return {"order": None, "receipts": []}
    rows = (await db.execute(select(R).where(R.order_id == order.id, R.state == "INSPECTED", R.value > 0).order_by(R.receipt_no))).scalars().all()
    billed = await bills_for(db, tenant_id, [r.receipt_no for r in rows], exclude) if rows else {}
    return {"order": order.order_no, "receipts": [{"receiptNo": r.receipt_no, "cameOn": r.came_on, "challanNo": r.challan_no, "value": r.value, "gst": r.gst, "penalty": r.penalty, "lateDays": r.late_days} for r in rows
                                                  if r.receipt_no not in billed]}
