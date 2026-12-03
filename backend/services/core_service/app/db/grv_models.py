"""
Module 3 (GRV) - Citizen Service Desk & Grievance data model.

Every table is prefixed `grv_` and carries `tenant_id` (plus optional `sub_tenant_id` on tickets) so it can be filtered per
AGENTS.md section 3.1. Departments, complaint categories, time limits and who receives what are data (seeded per city and
changed by the grievance cell), never code. The ticket's history (grv_ticket_events) is append-only.
"""
import datetime
import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime.datetime:
    """Naive UTC timestamp, like the other modules."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class GrvCounter(Base):
    """Monotonic number series for ticket numbers; never reset or reused."""
    __tablename__ = "grv_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(40), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class GrvSetting(Base):
    """City rules for grievances (time-limit factors, reopen window, duplicate radius ...), one JSON value per key."""
    __tablename__ = "grv_settings"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_grv_setting"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvDepartment(Base):
    """
    A department that resolves complaints (GRV-G03, G10, G15): who receives its complaints (the officer), the field staff it
    may give them to, who takes a ward's complaints, and who a late complaint goes up to, in order.
    """
    __tablename__ = "grv_departments"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_grv_department"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    officer_username = Column(String(150), nullable=True)
    field_usernames_json = Column(Text, nullable=False, default="[]")
    ward_assignees_json = Column(Text, nullable=False, default="{}")  # {"14": "username"}: by ward number
    escalation_json = Column(Text, nullable=False, default="[]")  # usernames, level 1 first
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class GrvCategory(Base):
    """What a complaint is about, the department that fixes it, its time limit and the words that point to it (GRV-G03, G09)."""
    __tablename__ = "grv_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_grv_category"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(40), nullable=False)
    department_code = Column(String(30), nullable=False, index=True)
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    sla_hours = Column(Integer, nullable=False)
    default_priority = Column(String(10), nullable=False, default="NORMAL")  # NORMAL, HIGH, URGENT
    keywords_json = Column(Text, nullable=False, default="[]")
    icon = Column(String(40), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class GrvTicket(Base):
    """A citizen grievance from any channel, from receipt to closure (GRV-G01..G17)."""
    __tablename__ = "grv_tickets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "ticket_no", name="uq_grv_ticket_no"),
        Index("ix_grv_ticket_open", "tenant_id", "status", "sla_due_at"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    sub_tenant_id = Column(String(50), nullable=True)
    ticket_no = Column(String(40), nullable=False)
    channel = Column(String(20), nullable=False)  # PORTAL, APP, WALK_IN, CALL_CENTRE, WHATSAPP, EMAIL, LETTER, SOCIAL_MEDIA
    category_code = Column(String(40), nullable=False, index=True)
    department_code = Column(String(30), nullable=False, index=True)
    auto_classified = Column(Boolean, nullable=False, default=False)
    description = Column(Text, nullable=False)
    # who complained (GRV-G02): a signed-in citizen, or a person at the counter / on the phone
    citizen_username = Column(String(150), nullable=True, index=True)
    complainant_name = Column(String(150), nullable=True)
    mobile = Column(String(15), nullable=True, index=True)
    email = Column(String(150), nullable=True)
    identity_method = Column(String(20), nullable=False, default="NONE")  # ACCOUNT, OTP, ID_SEEN, NONE
    mobile_verified = Column(Boolean, nullable=False, default=False)
    # where (GRV-G06)
    ward_id = Column(String(36), nullable=True, index=True)
    zone_id = Column(String(36), nullable=True)
    ward_source = Column(String(12), nullable=True)  # MAP, CHOSEN, NEAREST
    address = Column(Text, nullable=True)
    landmark = Column(String(200), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    photo_ref = Column(String(80), nullable=True)
    # priority and VIP references (GRV-G08)
    priority = Column(String(10), nullable=False, default="NORMAL")
    is_vip = Column(Boolean, nullable=False, default=False)
    vip_reference = Column(String(200), nullable=True)
    # work and time limit (GRV-G09, G10)
    status = Column(String(15), nullable=False, default="OPEN", index=True)
    assigned_to = Column(String(150), nullable=True, index=True)
    assigned_at = Column(DateTime, nullable=True)
    sla_hours = Column(Float, nullable=False)
    sla_due_at = Column(DateTime, nullable=False)
    escalation_level = Column(Integer, nullable=False, default=0)
    escalated_to = Column(String(150), nullable=True)
    extension_hours = Column(Float, nullable=False, default=0)
    # resolution (GRV-G11)
    resolution_remark = Column(Text, nullable=True)
    resolution_photo_ref = Column(String(80), nullable=True)
    resolution_latitude = Column(Float, nullable=True)
    resolution_longitude = Column(Float, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(150), nullable=True)
    resolved_within_sla = Column(Boolean, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    close_reason = Column(String(20), nullable=True)  # RATED, NO_RESPONSE, REJECTED, MERGED
    reopen_count = Column(Integer, nullable=False, default=0)
    # citizen feedback (GRV-G17) and quality check (GRV-G16)
    rating = Column(Integer, nullable=True)
    feedback = Column(Text, nullable=True)
    feedback_at = Column(DateTime, nullable=True)
    audit_status = Column(String(10), nullable=True)  # DUE, PASSED, FAILED
    audit_remark = Column(Text, nullable=True)
    audited_by = Column(String(150), nullable=True)
    audited_at = Column(DateTime, nullable=True)
    # duplicates (GRV-G07)
    possible_duplicate_of = Column(String(36), nullable=True)
    merged_into_id = Column(String(36), nullable=True, index=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvTicketEvent(Base):
    """Append-only history of a ticket: every action, who did it, when, from where."""
    __tablename__ = "grv_ticket_events"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    action = Column(String(30), nullable=False)
    from_status = Column(String(15), nullable=True)
    to_status = Column(String(15), nullable=True)
    remark = Column(Text, nullable=True)
    data_json = Column(Text, nullable=True)
    internal = Column(Boolean, nullable=False, default=False)  # staff-only notes are not shown to the citizen
    actor = Column(String(150), nullable=False)
    ip_address = Column(String(64), nullable=True)
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvExtension(Base):
    """A request for more time on a ticket, and the decision on it (GRV-G13)."""
    __tablename__ = "grv_extensions"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    hours = Column(Float, nullable=False)
    reason = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="PENDING", index=True)  # PENDING, APPROVED, REJECTED
    requested_by = Column(String(150), nullable=False)
    requested_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_remark = Column(Text, nullable=True)


class GrvOtp(Base):
    """One-time codes that confirm a complainant's mobile number (GRV-G02). Only a hash of the code is kept."""
    __tablename__ = "grv_otps"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    mobile = Column(String(15), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    verified_at = Column(DateTime, nullable=True)
    token = Column(String(64), nullable=True, index=True)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class GrvNotification(Base):
    """Messages to citizens and alerts to staff, through the stand-in sender until a real SMS / WhatsApp / e-mail gateway is set up."""
    __tablename__ = "grv_notifications"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    channel = Column(String(10), nullable=False)  # SMS, WHATSAPP, EMAIL, IN_APP
    recipient = Column(String(150), nullable=True)
    template = Column(String(40), nullable=False)
    ticket_no = Column(String(40), nullable=True, index=True)
    message_en = Column(Text, nullable=False)
    message_te = Column(Text, nullable=True)
    dedupe_key = Column(String(120), nullable=True, index=True)
    status = Column(String(20), nullable=False)  # LOGGED_STAND_IN, NO_RECIPIENT
    created_at = Column(DateTime, default=utcnow, nullable=False)
