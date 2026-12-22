"""
Call for service in Module 2 (SRS WTR-FR-028 to 030): the service-level table, what triage adds to a complaint, the crews on duty,
the materials used, and area incidents. Kept in their own tables, so wtr_complaints does not change. JSON is kept as text, dates as
naive UTC, like the rest of the module.
"""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.session import Base
from app.db.water_models import _uuid, utcnow


class WaterCallType(Base):
    """One line of the call-for-service table: how urgent a kind of call is, by when, and the skill it needs."""
    __tablename__ = "wtr_call_types"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_wtr_call_type"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    complaint_type = Column(String(20), nullable=False)  # the broad type kept on the complaint: LEAK, NO_SUPPLY, DIRTY_WATER, METER, BILLING, OTHER
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    priority = Column(String(12), nullable=False)  # EMERGENCY, HIGH, MEDIUM, LOW, SERVICE
    respond_hours = Column(Integer, nullable=True)
    resolve_hours = Column(Integer, nullable=False)
    skill = Column(String(30), nullable=False)
    on_site = Column(Boolean, nullable=False, default=True)  # closed at the place, with a photo and the location
    first_steps = Column(Text, nullable=True)  # what the crew does first
    area_wide = Column(Boolean, nullable=False, default=False)  # several of these close together point to an area incident
    brings_json = Column(Text, nullable=False, default="[]")  # other kinds of call an incident of this kind causes
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterCrew(Base):
    """A field crew with its skills, wards and hours. Payroll & HR will own the roster once it is built (I-15)."""
    __tablename__ = "wtr_crews"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_wtr_crew"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    lead_username = Column(String(150), nullable=False)
    members_json = Column(Text, nullable=False, default="[]")
    skills_json = Column(Text, nullable=False, default="[]")
    ward_ids_json = Column(Text, nullable=False, default="[]")  # empty: every ward
    weekdays_json = Column(Text, nullable=False, default="[0,1,2,3,4,5,6]")  # Monday is 0
    starts_at = Column(String(5), nullable=False, default="00:00")  # local time; the same start and end means day and night
    ends_at = Column(String(5), nullable=False, default="00:00")
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterCall(Base):
    """What triage and field work add to one complaint."""
    __tablename__ = "wtr_calls"
    __table_args__ = (UniqueConstraint("complaint_id", name="uq_wtr_call"), Index("ix_wtr_call_incident", "tenant_id", "incident_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    complaint_id = Column(String(36), ForeignKey("wtr_complaints.id"), nullable=False)
    call_code = Column(String(30), nullable=False)
    priority = Column(String(12), nullable=False)
    emergency = Column(Boolean, nullable=False, default=False)
    skill = Column(String(30), nullable=False)
    on_site = Column(Boolean, nullable=False, default=True)
    ticket_no = Column(String(40), nullable=True, index=True)  # it came through Grievance, which tells the citizen
    respond_due_at = Column(DateTime, nullable=True)
    responded_at = Column(DateTime, nullable=True)
    identified_by = Column(String(12), nullable=True)  # NUMBER, MOBILE, PLACE, STAFF: how the consumer was found
    crew_id = Column(String(36), nullable=True)
    possible_duplicate_id = Column(String(36), nullable=True)
    duplicate_of_id = Column(String(36), nullable=True, index=True)  # worked on together with this complaint
    incident_id = Column(String(36), nullable=True)
    before_photo_ref = Column(String(80), nullable=True)
    closed_latitude = Column(Float, nullable=True)
    closed_longitude = Column(Float, nullable=True)
    closed_distance_m = Column(Float, nullable=True)
    road_cut = Column(Boolean, nullable=False, default=False)
    road_note = Column(Text, nullable=True)
    road_restored_at = Column(DateTime, nullable=True)
    road_restored_by = Column(String(150), nullable=True)
    answer = Column(String(12), nullable=True)  # after closing: WAITING, FIXED, NOT_FIXED, NO_ANSWER
    answered_at = Column(DateTime, nullable=True)
    returned = Column(Boolean, nullable=False, default=False)  # closed because it was not this department's work
    reopen_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterCallMaterial(Base):
    """Material used on a job. Inventory & Stores will issue it once it is built (I-14)."""
    __tablename__ = "wtr_call_materials"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    complaint_id = Column(String(36), ForeignKey("wtr_complaints.id"), nullable=False, index=True)
    item = Column(String(120), nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False)
    unit = Column(String(20), nullable=False)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class WaterIncident(Base):
    """One problem behind many calls: a burst main, a supply failure, dirty water in an area."""
    __tablename__ = "wtr_incidents"
    __table_args__ = (UniqueConstraint("tenant_id", "incident_no", name="uq_wtr_incident"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    incident_no = Column(String(40), nullable=False)
    call_code = Column(String(30), nullable=False)
    call_codes_json = Column(Text, nullable=False, default="[]")  # the kinds of call it explains
    title = Column(String(200), nullable=False)
    ward_ids_json = Column(Text, nullable=False, default="[]")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    status = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, CLOSED
    started_at = Column(DateTime, nullable=False)
    eta_at = Column(DateTime, nullable=False)
    restored_at = Column(DateTime, nullable=True)
    cause = Column(Text, nullable=True)
    closing_note = Column(Text, nullable=True)
    photo_ref = Column(String(80), nullable=True)
    raised_by = Column(String(150), nullable=False)
    raised_at = Column(DateTime, default=utcnow, nullable=False)
    closed_by = Column(String(150), nullable=True)


class WaterIncidentUpdate(Base):
    """Each message sent to the area about an incident, and how many people it went to."""
    __tablename__ = "wtr_incident_updates"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    incident_id = Column(String(36), ForeignKey("wtr_incidents.id"), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # RAISED, UPDATE, CLOSED
    note = Column(Text, nullable=True)
    eta_at = Column(DateTime, nullable=True)
    told = Column(Integer, nullable=False, default=0)
    by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)
