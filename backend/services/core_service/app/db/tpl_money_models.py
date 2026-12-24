"""
Module 13 (TPL) - the money of Town Planning: fees, charges, penalties and yearly hoarding fees (SRS TPL-FR-016, 017). The same shape as User Charges', so
one posting to Finance serves both. Everything owed is a pair: `ref_type` is CASE and `ref_no` the application or case.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base
from app.db.tpl_models import _uuid

MONEY = Numeric(14, 2)


class TplLedger(Base):
    """
    The money ledger, in the shape Finance posts from every module (I-09). `amount` is signed: a charge raises what is owed, a payment lowers it.
    Rows are never changed or deleted. `bucket`: CURRENT, ARREAR, PENALTY, FEE (one-time charges), ADVANCE, DEPOSIT (held, a negative balance).
    """
    __tablename__ = "tpl_ledger"
    __table_args__ = (Index("ix_tpl_ledger_date", "tenant_id", "entry_date"), Index("ix_tpl_ledger_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    entry_date = Column(Date, nullable=False)
    txn_type = Column(String(25), nullable=False, index=True)
    component = Column(String(30), nullable=False)
    bucket = Column(String(10), nullable=False)
    account_head = Column(String(40), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=True)
    reference_no = Column(String(60), nullable=True)
    receipt_id = Column(String(36), nullable=True, index=True)
    is_reversal = Column(Boolean, default=False, nullable=False)
    reversal_of_id = Column(String(36), nullable=True)
    narration = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplReceipt(Base):
    """A receipt for every payment. Never edited; a mistake is undone by a reversal."""
    __tablename__ = "tpl_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "receipt_no", name="uq_tpl_receipt_no"), UniqueConstraint("tenant_id", "idempotency_key", name="uq_tpl_receipt_idem"),
                      Index("ix_tpl_receipt_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    receipt_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=False)  # CASH, UPI, CARD, CHEQUE, DD, ONLINE, TDR
    channel = Column(String(20), nullable=False)       # COUNTER, FIELD, PORTAL
    instrument_no = Column(String(60), nullable=True)
    instrument_bank = Column(String(120), nullable=True)
    instrument_date = Column(Date, nullable=True)
    gateway_txn_id = Column(String(80), nullable=True, index=True)
    idempotency_key = Column(String(80), nullable=False)
    payer_name = Column(String(200), nullable=True)
    payer_mobile = Column(String(15), nullable=True)
    allocation_json = Column(Text, nullable=False, default="{}")
    status = Column(String(15), nullable=False, default="VALID", index=True)  # VALID, CANCELLED, BOUNCED
    status_reason = Column(Text, nullable=True)
    verification_code = Column(String(20), nullable=False)
    day_close_id = Column(String(36), nullable=True, index=True)
    collected_by = Column(String(150), nullable=False, index=True)
    receipt_date = Column(Date, nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplPayOrder(Base):
    """An online payment, from the moment it is started until the gateway answers. The gateway is a stand-in here."""
    __tablename__ = "tpl_pay_orders"

    order_id = Column(String(40), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    amount = Column(MONEY, nullable=False)
    status = Column(String(10), nullable=False, default="STARTED")  # STARTED, PAID, FAILED
    gateway_txn_id = Column(String(80), nullable=True)
    receipt_id = Column(String(36), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    done_at = Column(DateTime, nullable=True)


class TplDayClose(Base):
    """One collector's money for one day, counted by them and checked by the cashier."""
    __tablename__ = "tpl_day_closes"
    __table_args__ = (UniqueConstraint("tenant_id", "collector", "close_date", name="uq_tpl_day_close"),)

    id = Column(String(36), primary_key=True, default=_uuid)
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


class TplRemittance(Base):
    """Cash and cheques from checked closings, banked and confirmed against the bank credit. Finance prepares and confirms it."""
    __tablename__ = "tpl_remittances"
    __table_args__ = (UniqueConstraint("tenant_id", "challan_no", name="uq_tpl_remit_challan"), UniqueConstraint("tenant_id", "remittance_no", name="uq_tpl_remit_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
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


class TplAdjustment(Base):
    """A write-off, a refund or a receipt to be cancelled: asked by one person, approved by another (TPL-FR-016)."""
    __tablename__ = "tpl_adjustments"
    __table_args__ = (UniqueConstraint("tenant_id", "adjustment_no", name="uq_tpl_adjustment_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    adjustment_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)  # WRITE_OFF, REFUND, CANCEL
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    receipt_no = Column(String(40), nullable=True)
    amount = Column(MONEY, nullable=False)
    reason = Column(Text, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)  # ASKED, APPROVED, REFUSED
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
