"""Fire NOC's money (SRS FNC-FR-013): the fee by area, height and use, its receipts and refunds. The book itself is shared with Building Permissions."""
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.feebook import Bill, FeeBook, Part
from app.core.module_kit import not_found, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import inr
from app.db.bpm_models import BpmApplication
from app.db.fnc_models import FncApplication
from app.db.fnc_work_models import FncDayClose, FncDetail, FncLedger, FncReceipt, FncRefund, FncRemittance

from .link import permit_of
from .rules import add_event, next_number, save_setting, settings_of

PARTS = {"FIRE_FEE": Part("Fire precaution fee", "AH-FNC-1101"), "INSPECTION_FEE": Part("Fire inspection fee", "AH-FNC-1102"), "EVENT_FEE": Part("Event fee", "AH-FNC-1103")}
KIND_PART = {"PROVISIONAL": "FIRE_FEE", "FINAL": "INSPECTION_FEE", "RENEWAL": "INSPECTION_FEE", "ESTABLISHMENT": "FIRE_FEE", "EVENT": "EVENT_FEE"}
CLOSED_PERMIT = ("REJECTED", "REVOKED")


async def find(db: AsyncSession, tenant_id: str, no: str, lock: bool = False) -> FncApplication:
    stmt = select(FncApplication).where(FncApplication.tenant_id == tenant_id, FncApplication.app_no == no)
    a = await db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None:
        raise not_found(f"{no} was not found.")
    return a


async def bill(db: AsyncSession, a: FncApplication) -> Bill:
    lines = [(KIND_PART[a.kind], money(a.fee))] if a.status == "FEE_DUE" and a.fee else []
    if lines:  # nobody pays for the fire check of a building whose permission is refused
        permit = await permit_of(db, a.tenant_id, a.app_no)
        lines = [] if permit is not None and permit.status in CLOSED_PERMIT else lines
    return Bill(a.app_no, a.building_name, a.applicant_name, a.applicant_mobile, a.applicant_username, a.ward_no, lines)


async def paid(db: AsyncSession, ctx: Any, a: FncApplication, receipt: Any) -> None:
    a.fee_paid_at, a.fee_ref, a.status = utcnow(), receipt.receipt_no, "SCRUTINY"
    add_event(a, ctx.name, "FEE_PAID", f"Fee of {inr(receipt.amount)} paid, receipt {receipt.receipt_no}")


def waiting(tenant_id: str, search: Optional[str]):
    A = FncApplication
    closed = select(FncDetail.app_no).join(BpmApplication, BpmApplication.app_no == FncDetail.permit_app_no).where(FncDetail.tenant_id == tenant_id, BpmApplication.status.in_(CLOSED_PERMIT))
    stmt = select(A).where(A.tenant_id == tenant_id, A.status == "FEE_DUE", A.fee > 0, A.app_no.notin_(closed))
    if search:
        like = f"%{search}%"
        stmt = stmt.where(or_(*[c.ilike(like) for c in (A.app_no, A.building_name, A.applicant_name, A.applicant_mobile, A.property_upin)]))
    return stmt.order_by(A.created_at.desc())


book = FeeBook("FNC", "Fire NOC", ledger=FncLedger, receipt=FncReceipt, day_close=FncDayClose, remittance=FncRemittance, refund=FncRefund, parts=PARTS, find=find, bill=bill, paid=paid, waiting=waiting, number=next_number,
               settings=settings_of, save=save_setting)


async def give_back(db: AsyncSession, ctx: Any, a: FncApplication, s) -> None:
    """The share of the fee returned when a NOC is refused: more before the fire cell has visited than after."""
    share = Decimal(str(s["refund"]["afterVisitPct" if a.inspected_at is not None else "beforeVisitPct"]))
    r = await book.ask_refund(db, ctx, a, {k: share for k in PARTS}, f"{a.app_no} was refused")
    if r is not None:
        add_event(a, ctx.name, "REFUND_ASKED", f"{inr(r.amount)} to be given back, {r.refund_no}")
