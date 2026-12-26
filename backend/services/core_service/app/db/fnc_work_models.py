"""
Fire NOC, second part: the fire plan of each building checked against the National Building Code (FNC-FR-003), live system tests before the final NOC
(FNC-FR-004), the building permission an application came from (I-02), and money (FNC-FR-013). `fnc_applications` itself is unchanged.
"""
from sqlalchemy import Column, DateTime, String, Text, UniqueConstraint

from app.db.fee_mixins import DayCloseMixin, LedgerMixin, ReceiptMixin, RefundMixin, RemittanceMixin
from app.db.session import Base


class FncLedger(LedgerMixin, Base):
    __tablename__ = "fnc_ledger"


class FncReceipt(ReceiptMixin, Base):
    __tablename__ = "fnc_receipts"


class FncDayClose(DayCloseMixin, Base):
    __tablename__ = "fnc_day_closes"


class FncRemittance(RemittanceMixin, Base):
    __tablename__ = "fnc_remittances"


class FncRefund(RefundMixin, Base):
    __tablename__ = "fnc_refunds"


class FncDetail(Base):
    """What an application carries besides its row: where it came from, the fire plan block by block, and the live tests."""
    __tablename__ = "fnc_details"
    __table_args__ = (UniqueConstraint("tenant_id", "app_no", name="uq_fnc_detail_app"),)

    tenant_id = Column(String(50), primary_key=True)
    app_no = Column(String(40), primary_key=True)
    permit_app_no = Column(String(40), nullable=True, index=True)  # the building permission application that asked for it
    plan_json = Column(Text, nullable=True)     # {site: {...}, blocks: [{name, heightM, floors, builtUpSqm, ...}]}
    plan_at = Column(DateTime, nullable=True)
    plan_by = Column(String(150), nullable=True)
    tests_json = Column(Text, nullable=True)    # code -> {ok, reading}
    tests_at = Column(DateTime, nullable=True)
    tests_by = Column(String(150), nullable=True)
