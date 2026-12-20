"""
Module FNC - Fire NOC data model (first slice: FNC-N02 risk grading, N03..N06 applications, N07 checklist,
N08 inspection, N09 fee, N10 certificate with QR, N11 renewal reminders, N17 dashboard).

Every table is prefixed `fnc_` and carries `tenant_id`. Occupancy kinds, risk rules, fees and the safety checklist are
data in `fnc_settings` (seeded per city, changed by the fire cell), never code.
"""
import uuid

from sqlalchemy import Column, DateTime, Float, Index, Integer, Numeric, String, Text

from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class FncSetting(Base):
    """One rule set per key and city: occupancy kinds, risk bands, fees, checklist, validity."""
    __tablename__ = "fnc_settings"

    tenant_id = Column(String(50), primary_key=True)
    key = Column(String(60), primary_key=True)
    value_json = Column(Text, nullable=False)


class FncCounter(Base):
    """Number series for application and certificate numbers; never reset or reused."""
    __tablename__ = "fnc_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(40), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class FncApplication(Base):
    """A Fire NOC application and, once issued, its certificate."""
    __tablename__ = "fnc_applications"
    __table_args__ = (Index("ix_fnc_app_tenant_status", "tenant_id", "status"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    sub_tenant_id = Column(String(50), nullable=True)
    app_no = Column(String(40), nullable=False, unique=True)
    kind = Column(String(20), nullable=False)  # PROVISIONAL, FINAL, RENEWAL, EVENT
    # the building or event
    building_name = Column(String(200), nullable=False)
    address = Column(String(300), nullable=False)
    ward_no = Column(Integer, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    # the property the building stands on (Property Tax UPIN), so Building Permission and Trade Licences can find its NOC
    property_upin = Column(String(40), nullable=True, index=True)
    occupancy = Column(String(40), nullable=False)
    height_m = Column(Float, nullable=False, default=0)
    floors = Column(Integer, nullable=False, default=1)
    built_up_sqm = Column(Float, nullable=False, default=0)
    occupants = Column(Integer, nullable=False, default=0)
    hazardous_storage = Column(String(200), nullable=True)
    event_from = Column(DateTime, nullable=True)
    event_to = Column(DateTime, nullable=True)
    # who applied
    applicant_name = Column(String(150), nullable=False)
    applicant_mobile = Column(String(20), nullable=True)
    applicant_username = Column(String(150), nullable=True, index=True)
    channel = Column(String(20), nullable=False, default="PORTAL")
    # grading and fee
    risk_score = Column(Integer, nullable=False, default=0)
    risk_grade = Column(String(20), nullable=False)  # LOW, MODERATE, HIGH, SEVERE
    risk_reasons_json = Column(Text, nullable=False, default="[]")
    fee = Column(Numeric(14, 2), nullable=False, default=0)  # exact rupees, like every other module's money
    fee_paid_at = Column(DateTime, nullable=True)
    fee_ref = Column(String(60), nullable=True)
    # FEE_DUE, SCRUTINY, INSPECTION, ISSUED, REJECTED
    status = Column(String(20), nullable=False, index=True)
    inspection_at = Column(DateTime, nullable=True)
    inspector_username = Column(String(150), nullable=True)
    inspector_name = Column(String(150), nullable=True)
    checklist_json = Column(Text, nullable=False, default="{}")  # item code -> true / false, filled at inspection
    inspection_remark = Column(Text, nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    # set when an inspection finds safety measures missing: the owner fixes them by this date and the fire cell inspects again
    deficiency_due_at = Column(DateTime, nullable=True)
    decision_remark = Column(Text, nullable=True)
    certificate_no = Column(String(40), nullable=True, unique=True)
    verify_code = Column(String(20), nullable=True, index=True)
    issued_at = Column(DateTime, nullable=True)
    issued_by_name = Column(String(150), nullable=True)
    valid_until = Column(DateTime, nullable=True)
    events_json = Column(Text, nullable=False, default="[]")  # the history, oldest first
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
