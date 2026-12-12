"""
Module BPM - Building Permissions data model (first slice, TS-bPASS mode: BPM-B01 intake, B02 instant approval, B03 single
window, B04 documents, B05 automatic plan check, B06 zoning, B07 NOCs from other departments, B08 site inspection, B09 fees,
B10 permit with QR, B11 revocation, B12 stage inspections, B13 commencement, B14 deviation penalty, B15 occupancy certificate,
B22 dashboard).

Every table is prefixed `bpm_` and carries `tenant_id`. Zones, uses, approval routes, building rules, fees, NOC triggers and
checklists are data in `bpm_settings` (seeded per city, kept by the town planning section), never code.
"""
import uuid

from sqlalchemy import Column, DateTime, Float, Index, Integer, String, Text

from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class BpmSetting(Base):
    """One rule set per key and city: zones, uses, routes, building rules, fees, NOC triggers, checklists."""
    __tablename__ = "bpm_settings"

    tenant_id = Column(String(50), primary_key=True)
    key = Column(String(60), primary_key=True)
    value_json = Column(Text, nullable=False)


class BpmCounter(Base):
    """Number series for application, permit and occupancy certificate numbers; never reset or reused."""
    __tablename__ = "bpm_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(40), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class BpmApplication(Base):
    """A building permission application, its permit once approved, the construction that follows and its occupancy certificate."""
    __tablename__ = "bpm_applications"
    __table_args__ = (Index("ix_bpm_app_tenant_status", "tenant_id", "status"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    sub_tenant_id = Column(String(50), nullable=True)
    app_no = Column(String(40), nullable=False, unique=True)
    route = Column(String(20), nullable=False)  # EXEMPT, INSTANT, SINGLE_WINDOW (chosen from plot size and height)
    # the site
    project_name = Column(String(200), nullable=False)
    address = Column(String(300), nullable=False)
    ward_no = Column(Integer, nullable=True)
    survey_no = Column(String(60), nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    zone = Column(String(20), nullable=False)  # land-use zone in the master plan
    building_use = Column(String(40), nullable=False)
    plot_sqm = Column(Float, nullable=False)
    road_width_m = Column(Float, nullable=False)
    near_water_body = Column(Integer, nullable=False, default=0)  # within the buffer of a lake or nala
    # the proposed building
    height_m = Column(Float, nullable=False)
    floors = Column(Integer, nullable=False)
    cellars = Column(Integer, nullable=False, default=0)
    built_up_sqm = Column(Float, nullable=False)  # all floors
    ground_cover_sqm = Column(Float, nullable=False)  # footprint
    setback_front_m = Column(Float, nullable=False)
    setback_rear_m = Column(Float, nullable=False)
    setback_side_m = Column(Float, nullable=False)  # the narrower side
    parking_slots = Column(Integer, nullable=False, default=0)
    # who applied
    applicant_name = Column(String(150), nullable=False)
    applicant_mobile = Column(String(20), nullable=True)
    applicant_username = Column(String(150), nullable=True, index=True)
    architect_name = Column(String(150), nullable=True)
    architect_licence = Column(String(60), nullable=True)
    channel = Column(String(20), nullable=False, default="PORTAL")
    # the automatic plan check, the NOCs and the fee
    scrutiny_json = Column(Text, nullable=False, default="[]")  # [{code, en, required, proposed, ok}]
    nocs_json = Column(Text, nullable=False, default="[]")  # [{code, en, why, ref, at}] - ref set once the NOC is in
    fee = Column(Float, nullable=False, default=0)
    fee_lines_json = Column(Text, nullable=False, default="[]")  # [{en, amount, basis}]
    fee_paid_at = Column(DateTime, nullable=True)
    fee_ref = Column(String(60), nullable=True)
    # FEE_DUE, SCRUTINY, INSPECTION, APPROVED, CONSTRUCTION, OC_ISSUED, REJECTED, REVOKED
    status = Column(String(20), nullable=False, index=True)
    inspection_at = Column(DateTime, nullable=True)
    inspector_username = Column(String(150), nullable=True)
    inspector_name = Column(String(150), nullable=True)
    checklist_json = Column(Text, nullable=False, default="{}")  # site and document checks: code -> true / false
    inspection_remark = Column(Text, nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    decision_remark = Column(Text, nullable=True)
    permit_no = Column(String(40), nullable=True, unique=True)
    verify_code = Column(String(20), nullable=True, index=True)
    approved_at = Column(DateTime, nullable=True)
    approved_by_name = Column(String(150), nullable=True)
    valid_until = Column(DateTime, nullable=True)
    # construction: commencement, stage inspections, deviation penalty, occupancy certificate
    commenced_at = Column(DateTime, nullable=True)
    stages_json = Column(Text, nullable=False, default="[]")  # [{stage, at, by, builtUpSqm, deviationPct, ok, remark}]
    penalty = Column(Float, nullable=False, default=0)
    penalty_paid_at = Column(DateTime, nullable=True)
    oc_no = Column(String(40), nullable=True, unique=True)
    oc_issued_at = Column(DateTime, nullable=True)
    events_json = Column(Text, nullable=False, default="[]")  # the history, oldest first
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
