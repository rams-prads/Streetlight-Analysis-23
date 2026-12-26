"""
The money tables of a module that charges one-time fees on applications (Building Permissions, Fire NOC). The same shape as Town Planning's and User
Charges', so Finance posts all of them the same way (SRS I-10). Each module has its own tables; only the columns are shared.
"""
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import declared_attr

from app.core.module_kit import utcnow

MONEY = Numeric(14, 2)


def new_id() -> str:
    return str(uuid.uuid4())


class LedgerMixin:
    """
    `amount` is signed: a charge raises what is owed, a payment lowers it. Rows are never changed or deleted. `bucket`: FEE or PENALTY.
    `ref_no` is the application.
    """
    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_no = Column(String(40), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    entry_date = Column(Date, nullable=False, index=True)
    txn_type = Column(String(25), nullable=False)
    component = Column(String(30), nullable=False)
    bucket = Column(String(10), nullable=False)
    account_head = Column(String(40), nullable=False)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=True)
    reference_no = Column(String(60), nullable=True)
    receipt_id = Column(String(36), nullable=True, index=True)
    is_reversal = Column(Boolean, default=False, nullable=False)
    reversal_of_id = Column(String(36), nullable=True)
    narration = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class ReceiptMixin:
    @declared_attr.directive
    def __table_args__(cls):
        return (UniqueConstraint("tenant_id", "receipt_no", name=f"uq_{cls.__tablename__}_no"), UniqueConstraint("tenant_id", "idempotency_key", name=f"uq_{cls.__tablename__}_key"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    receipt_no = Column(String(40), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=False)  # CASH, UPI, CARD, ONLINE
    channel = Column(String(20), nullable=False)       # COUNTER, PORTAL
    instrument_no = Column(String(60), nullable=True)
    instrument_bank = Column(String(120), nullable=True)
    instrument_date = Column(Date, nullable=True)
    gateway_txn_id = Column(String(80), nullable=True, index=True)
    idempotency_key = Column(String(80), nullable=False)
    payer_name = Column(String(200), nullable=True)
    payer_mobile = Column(String(15), nullable=True)
    allocation_json = Column(Text, nullable=False, default="{}")  # component -> amount
    status = Column(String(15), nullable=False, default="VALID", index=True)  # VALID, CANCELLED
    status_reason = Column(Text, nullable=True)
    verification_code = Column(String(20), nullable=False)
    day_close_id = Column(String(36), nullable=True, index=True)
    collected_by = Column(String(150), nullable=False, index=True)
    receipt_date = Column(Date, nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class DayCloseMixin:
    """One cashier's money for one day, counted by them and checked by someone else."""
    @declared_attr.directive
    def __table_args__(cls):
        return (UniqueConstraint("tenant_id", "collector", "close_date", name=f"uq_{cls.__tablename__}"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    collector = Column(String(150), nullable=False)
    close_date = Column(Date, nullable=False)
    receipt_count = Column(Integer, nullable=False)
    system_cash = Column(MONEY, nullable=False)
    system_non_cash = Column(MONEY, nullable=False)
    declared_cash = Column(MONEY, nullable=False)
    received_cash = Column(MONEY, nullable=True)
    variance = Column(MONEY, nullable=True)
    status = Column(String(15), nullable=False, default="SUBMITTED")  # SUBMITTED, VERIFIED
    verified_by = Column(String(150), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)
    remittance_id = Column(String(36), nullable=True, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class RemittanceMixin:
    """Cash from checked closings, banked and confirmed against the bank credit. Finance prepares and confirms it."""
    @declared_attr.directive
    def __table_args__(cls):
        return (UniqueConstraint("tenant_id", "challan_no", name=f"uq_{cls.__tablename__}_challan"), UniqueConstraint("tenant_id", "remittance_no", name=f"uq_{cls.__tablename__}_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    remittance_no = Column(String(40), nullable=False)
    deposit_date = Column(Date, nullable=False)
    bank_name = Column(String(120), nullable=False)
    challan_no = Column(String(60), nullable=False)
    close_ids_json = Column(Text, nullable=False)
    expected_cash = Column(MONEY, nullable=False)
    expected_instruments = Column(MONEY, nullable=False)
    deposited_cash = Column(MONEY, nullable=False)
    deposited_instruments = Column(MONEY, nullable=False)
    deposit_variance = Column(MONEY, nullable=False, default=0)
    status = Column(String(15), nullable=False, default="SUBMITTED", index=True)  # SUBMITTED, CONFIRMED, MISMATCH
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, default=utcnow, nullable=False)
    credit_date = Column(Date, nullable=True)
    credited_amount = Column(MONEY, nullable=True)
    confirmed_by = Column(String(150), nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)


class RefundMixin:
    """Money to be given back when an application is refused: worked out by rule, asked by one person, approved by another, paid by Finance."""
    @declared_attr.directive
    def __table_args__(cls):
        return (UniqueConstraint("tenant_id", "refund_no", name=f"uq_{cls.__tablename__}_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    refund_no = Column(String(40), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)
    parts_json = Column(Text, nullable=False)  # component -> amount
    reason = Column(Text, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)  # ASKED, APPROVED, REFUSED, DROPPED
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
