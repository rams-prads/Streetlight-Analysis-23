"""
Module 3 (GRV) - Citizen Service Desk & Grievance data model.

Every table is prefixed `grv_` and carries `tenant_id` (plus optional `sub_tenant_id` on tickets) so it can be filtered per
AGENTS.md section 3.1. Departments, complaint categories, time limits and who receives what are data (seeded per city and
changed by the grievance cell), never code. The ticket's history (grv_ticket_events) is append-only.
"""
import datetime
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Index, Integer, Numeric, String, Text, UniqueConstraint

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


class GrvCategoryRule(Base):
    """More about a kind of complaint (SRS GRV-FR-009): what sort of request it is, the module that owns the work, and its own chain to
    move up when late. No row, or an empty chain, means a complaint that follows its department."""
    __tablename__ = "grv_category_rules"
    __table_args__ = (UniqueConstraint("tenant_id", "category_code", name="uq_grv_category_rule"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    category_code = Column(String(40), nullable=False)
    request_type = Column(String(20), nullable=False, default="COMPLAINT")  # COMPLAINT, SERVICE_REQUEST, INFORMATION, SUGGESTION
    module_code = Column(String(20), nullable=True)
    escalation_json = Column(Text, nullable=False, default="[]")  # usernames, level 1 first; empty = the department's chain
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvSubcategory(Base):
    """A closer description under a kind of complaint (SRS GRV-FR-009). Empty request type or time limit: the kind's own."""
    __tablename__ = "grv_subcategories"
    __table_args__ = (UniqueConstraint("tenant_id", "category_code", "code", name="uq_grv_subcategory"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    category_code = Column(String(40), nullable=False)
    code = Column(String(40), nullable=False)
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    request_type = Column(String(20), nullable=True)
    sla_hours = Column(Integer, nullable=True)
    keywords_json = Column(Text, nullable=False, default="[]")
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvTicketTopic(Base):
    """What one complaint is about below its kind (SRS GRV-FR-009), with the request type and owning module on the day it was filed."""
    __tablename__ = "grv_ticket_topics"
    __table_args__ = (UniqueConstraint("ticket_id", name="uq_grv_ticket_topic"), Index("ix_grv_ticket_topic_type", "tenant_id", "request_type"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False)
    subcategory_code = Column(String(40), nullable=True)
    request_type = Column(String(20), nullable=False, default="COMPLAINT")
    module_code = Column(String(20), nullable=True)
    chosen = Column(Boolean, nullable=False, default=False)  # picked by a person, not sorted from the words


class GrvAssetType(Base):
    """A sort of thing that carries a QR code (SRS GRV-FR-007), and the kinds of complaint that can be made about it."""
    __tablename__ = "grv_asset_types"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_grv_asset_type"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(40), nullable=False)
    prefix = Column(String(6), nullable=False)  # the letters every label of this sort starts with
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    icon = Column(String(60), nullable=True)
    categories_json = Column(Text, nullable=False, default="[]")
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvAsset(Base):
    """One thing with a QR code on it: a street light, a bin, a toilet, a park (SRS GRV-FR-007)."""
    __tablename__ = "grv_assets"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_grv_asset"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    type_code = Column(String(40), nullable=False)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    ward_id = Column(String(50), nullable=False)
    address = Column(String(500), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvTicketAsset(Base):
    """The thing a complaint is about, when its code was scanned or typed (SRS GRV-FR-007)."""
    __tablename__ = "grv_ticket_assets"
    __table_args__ = (UniqueConstraint("ticket_id", name="uq_grv_ticket_asset"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False)
    asset_id = Column(String(36), nullable=False, index=True)


class GrvRepresentative(Base):
    """A councillor, MLA, MP or other public representative who sends people's complaints to the city (SRS GRV-FR-008)."""
    __tablename__ = "grv_representatives"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    office = Column(String(20), nullable=False)  # COUNCILLOR, MAYOR, MLA, MLC, MP, MINISTER, OTHER
    area = Column(String(120), nullable=True)  # the ward or constituency, as it is written
    ward_id = Column(String(50), nullable=True)
    address = Column(String(500), nullable=True)
    mobile = Column(String(15), nullable=True)
    email = Column(String(150), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvReferral(Base):
    """Which representative a complaint came through, with their letter (SRS GRV-FR-008)."""
    __tablename__ = "grv_referrals"
    __table_args__ = (UniqueConstraint("ticket_id", name="uq_grv_referral_ticket"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False)
    representative_id = Column(String(36), nullable=False, index=True)
    letter_no = Column(String(80), nullable=True)
    letter_date = Column(Date, nullable=True)
    letter_ref = Column(String(80), nullable=True)  # the scanned letter
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class GrvStatusLetter(Base):
    """A status letter to a representative, kept exactly as it was sent (SRS GRV-FR-008)."""
    __tablename__ = "grv_status_letters"
    __table_args__ = (UniqueConstraint("tenant_id", "letter_no", name="uq_grv_status_letter"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    letter_no = Column(String(40), nullable=False)
    representative_id = Column(String(36), nullable=False, index=True)
    note = Column(Text, nullable=True)
    sent_by = Column(String(10), nullable=False)  # HAND, POST, EMAIL
    content_json = Column(Text, nullable=False)
    issued_by = Column(String(150), nullable=False)
    issued_at = Column(DateTime, default=utcnow, nullable=False)


class GrvGrievanceDay(Base):
    """A day a senior officer hears people in person (SRS GRV-FR-003)."""
    __tablename__ = "grv_grievance_days"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    held_on = Column(Date, nullable=False, index=True)
    starts_at = Column(String(5), nullable=False)  # 24-hour clock, Indian time
    place = Column(String(200), nullable=False)
    presiding = Column(String(150), nullable=False)
    seats = Column(Integer, nullable=False)
    minutes_each = Column(Integer, nullable=False)
    note = Column(String(500), nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancel_reason = Column(String(500), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class GrvPetition(Base):
    """A complaint that came as a written petition: its scanned letter, its hearing and its action-taken report (SRS GRV-FR-003)."""
    __tablename__ = "grv_petitions"
    __table_args__ = (UniqueConstraint("tenant_id", "petition_no", name="uq_grv_petition_no"), UniqueConstraint("ticket_id", name="uq_grv_petition_ticket"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    petition_no = Column(String(40), nullable=False)
    ticket_id = Column(String(36), nullable=False)
    letter_ref = Column(String(80), nullable=False)
    letter_date = Column(Date, nullable=True)
    day_id = Column(String(36), nullable=True, index=True)
    token = Column(Integer, nullable=True)  # the turn on that day
    hearing = Column(String(10), nullable=True)  # HEARD, ABSENT
    heard_by = Column(String(150), nullable=True)
    heard_at = Column(DateTime, nullable=True)
    direction = Column(Text, nullable=True)  # what the senior officer said is to be done
    report_status = Column(String(12), nullable=True)  # DUE, SUBMITTED, RETURNED, ACCEPTED
    report_due = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class GrvActionReport(Base):
    """An action-taken report on a petition, and what the senior officer who read it decided (SRS GRV-FR-003)."""
    __tablename__ = "grv_action_reports"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    petition_id = Column(String(36), nullable=False, index=True)
    report = Column(Text, nullable=False)
    file_ref = Column(String(80), nullable=True)
    submitted_by = Column(String(150), nullable=False)
    submitted_at = Column(DateTime, default=utcnow, nullable=False)
    result = Column(String(10), nullable=True)  # ACCEPTED, RETURNED
    review_note = Column(Text, nullable=True)
    reviewed_by = Column(String(150), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)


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


class GrvEvidence(Base):
    """A photo of the place before or after the work, with where and when it was taken (SRS GRV-FR-016). A reopened complaint
    needs its own pair, so each row carries the round of work it belongs to (the ticket's reopen count at the time)."""
    __tablename__ = "grv_evidence"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    work_round = Column(Integer, nullable=False, default=0)
    stage = Column(String(6), nullable=False)  # BEFORE, AFTER
    photo_ref = Column(String(80), nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    distance_m = Column(Float, nullable=True)  # from the complaint's place, or from the photo before the work
    taken_at = Column(DateTime, nullable=True)  # by the device's clock
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)  # by the server's clock


class GrvReopen(Base):
    """One reopening of a complaint (SRS GRV-FR-018): who had closed it, and the higher level it went to. Officers and kinds of
    complaint that come back again and again are counted from here, so each row keeps where the complaint stood at the time."""
    __tablename__ = "grv_reopens"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    at = Column(DateTime, default=utcnow, nullable=False, index=True)
    source = Column(String(10), nullable=False)  # CITIZEN, STAFF, CHECK (a failed quality check)
    reason = Column(Text, nullable=False)
    closed_by = Column(String(150), nullable=True, index=True)  # who had marked it fixed, or turned it down
    closed_as = Column(String(10), nullable=False)  # FIXED, REJECTED
    to_level = Column(Integer, nullable=False)  # 1 is the department's officer, then up its chain
    to_person = Column(String(150), nullable=True)
    department_code = Column(String(30), nullable=False)
    category_code = Column(String(40), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True)


class GrvAudit(Base):
    """One quality check of a complaint marked fixed, by phone or on the spot (SRS GRV-FR-019). Keeps whose work and which ward it
    was at the time, so results are scored fairly even if the complaint is reopened and fixed by someone else later."""
    __tablename__ = "grv_audits"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    work_round = Column(Integer, nullable=False, default=0)
    source = Column(String(10), nullable=False)  # SAMPLE (picked at random), UNHAPPY, RECHECK (failed before), CHOSEN
    method = Column(String(5), nullable=False)  # CALL, VISIT
    result = Column(String(10), nullable=False)  # PASSED, FAILED, NO_ANSWER (tried again later; never scored)
    remark = Column(Text, nullable=True)
    officer = Column(String(150), nullable=True, index=True)  # who had marked it fixed
    department_code = Column(String(30), nullable=False)
    category_code = Column(String(40), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    audited_by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False, index=True)


class GrvAuditDraw(Base):
    """The random sample drawn for one month's closed complaints: how many there were, and which were picked."""
    __tablename__ = "grv_audit_draws"
    __table_args__ = (UniqueConstraint("tenant_id", "month", name="uq_grv_audit_draw_month"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    month = Column(String(7), nullable=False)  # 2026-12, of the closing
    population = Column(Integer, nullable=False)
    picked_json = Column(Text, nullable=False, default="[]")
    drawn_at = Column(DateTime, default=utcnow, nullable=False)
    drawn_by = Column(String(150), nullable=False)


class GrvGuaranteeService(Base):
    """A kind of complaint covered by the state's services guarantee law (SRS GRV-FR-015): the law's own time limit in days, and
    the penalty for each day late, up to a limit. The law itself (its name, from when) is the `guarantee` setting."""
    __tablename__ = "grv_guarantee_services"
    __table_args__ = (UniqueConstraint("tenant_id", "category_code", name="uq_grv_guarantee_service"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    category_code = Column(String(40), nullable=False)
    days = Column(Integer, nullable=False)
    penalty_per_day = Column(Numeric(12, 2), nullable=False, default=0)
    penalty_max = Column(Numeric(12, 2), nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvGuaranteeCase(Base):
    """A complaint that went past the law's time limit (SRS GRV-FR-015). The days late and the penalty grow until the complaint is
    dealt with; then the penalty is imposed or waived. One for each time the complaint was open; it keeps the law's terms of the day."""
    __tablename__ = "grv_guarantee_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "ticket_id", "work_round", name="uq_grv_guarantee_case"),
                      Index("ix_grv_guarantee_case_status", "tenant_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False, index=True)
    work_round = Column(Integer, nullable=False, default=0)  # the ticket's reopen_count at the time
    category_code = Column(String(40), nullable=False)
    department_code = Column(String(30), nullable=False)
    officer = Column(String(150), nullable=True, index=True)  # who has, or had, the complaint
    started_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    days_late = Column(Integer, nullable=False, default=1)
    penalty_per_day = Column(Numeric(12, 2), nullable=False)
    penalty_max = Column(Numeric(12, 2), nullable=False)
    penalty = Column(Numeric(12, 2), nullable=False, default=0)  # worked out from the days late
    status = Column(String(10), nullable=False, default="RUNNING")  # RUNNING, TO_DECIDE, IMPOSED, WAIVED, WITHDRAWN (joined to another)
    decided_amount = Column(Numeric(12, 2), nullable=True)
    reason = Column(Text, nullable=True)
    order_ref = Column(String(80), nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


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


# ------------------------------------------------------------------------------------------------
# Right to Information (GRV-G20..G25), under the RTI Act 2005. Fees, time limits and refusal grounds are settings; who is the
# Public Information Officer (PIO), the Assistant PIO and the first appellate authority for each part of the corporation is data.
# ------------------------------------------------------------------------------------------------

class GrvRtiUnit(Base):
    """A part of the corporation that answers RTI applications: its PIO, assistant PIOs (who receive at counters) and the
    first appellate authority (GRV-G21, G23)."""
    __tablename__ = "grv_rti_units"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_grv_rti_unit"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    subjects_en = Column(Text, nullable=True)  # what it holds, to help route an application
    pio_username = Column(String(150), nullable=True)
    apio_usernames_json = Column(Text, nullable=False, default="[]")
    appellate_username = Column(String(150), nullable=True)
    keywords_json = Column(Text, nullable=False, default="[]")
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class GrvRtiApplication(Base):
    """A request for information (GRV-G20..G22): who asked, what for, the fee, the PIO's time limit and the reply."""
    __tablename__ = "grv_rti_applications"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rti_no", name="uq_grv_rti_no"),
        Index("ix_grv_rti_open", "tenant_id", "status", "due_at"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    rti_no = Column(String(40), nullable=False)
    channel = Column(String(15), nullable=False)  # PORTAL, WALK_IN, POST, EMAIL
    citizen_username = Column(String(150), nullable=True, index=True)
    applicant_name = Column(String(150), nullable=False)
    address = Column(Text, nullable=False)
    mobile = Column(String(15), nullable=True)
    email = Column(String(150), nullable=True)
    is_bpl = Column(Boolean, nullable=False, default=False)
    bpl_card_no = Column(String(40), nullable=True)
    bpl_proof_ref = Column(String(80), nullable=True)
    subject = Column(String(200), nullable=False)
    information = Column(Text, nullable=False)
    life_liberty = Column(Boolean, nullable=False, default=False)  # 48 hours, Section 7(1)
    received_by_apio = Column(Boolean, nullable=False, default=False)  # 5 more days, Section 5(2)
    unit_code = Column(String(30), nullable=True, index=True)
    pio_username = Column(String(150), nullable=True, index=True)
    # fees (GRV-G20); the copy fee pauses the clock until paid, Section 7(3)
    fee_amount = Column(Float, nullable=False, default=0)
    fee_status = Column(String(10), nullable=False, default="DUE")  # DUE, PAID, EXEMPT
    fee_mode = Column(String(20), nullable=True)
    fee_reference = Column(String(80), nullable=True)
    fee_paid_at = Column(DateTime, nullable=True)
    copy_pages = Column(Integer, nullable=True)
    copy_fee = Column(Float, nullable=True)
    copy_fee_status = Column(String(10), nullable=True)  # DUE, PAID, EXEMPT
    copy_fee_asked_at = Column(DateTime, nullable=True)
    copy_fee_reference = Column(String(80), nullable=True)
    copy_fee_paid_at = Column(DateTime, nullable=True)
    # where it stands
    status = Column(String(15), nullable=False, default="FEE_DUE", index=True)  # FEE_DUE, WITH_PIO, COPY_FEE_DUE, REPLIED, TRANSFERRED
    received_at = Column(DateTime, nullable=True)  # when the fee was paid or waived: the clock starts
    due_at = Column(DateTime, nullable=True)
    deemed_refusal = Column(Boolean, nullable=False, default=False)  # no reply in time, Section 7(2)
    transferred_to = Column(String(200), nullable=True)  # another public authority, Section 6(3)
    # the reply (GRV-G22)
    decision = Column(String(10), nullable=True)  # GRANTED, PARTLY, REFUSED
    reply_text = Column(Text, nullable=True)
    refusal_grounds_json = Column(Text, nullable=True)
    documents_json = Column(Text, nullable=False, default="[]")  # [{ref, name}]
    replied_at = Column(DateTime, nullable=True)
    replied_by = Column(String(150), nullable=True)
    replied_in_time = Column(Boolean, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvRtiPortalRef(Base):
    """An application that came through the state's RTI portal (SRS GRV-FR-020): the portal's own registration number, so the two
    can be matched and none is entered twice."""
    __tablename__ = "grv_rti_portal_refs"
    __table_args__ = (UniqueConstraint("tenant_id", "registration_no", name="uq_grv_rti_portal_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=False, index=True)
    registration_no = Column(String(60), nullable=False)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class GrvRtiThirdParty(Base):
    """Someone else whose confidential information was asked for (Section 11, SRS GRV-FR-021): the notice to them, what they
    answered, and whether the information was then given. For staff only; the applicant never sees who it is."""
    __tablename__ = "grv_rti_third_parties"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    address = Column(Text, nullable=False)
    mobile = Column(String(15), nullable=True)
    email = Column(String(150), nullable=True)
    information = Column(Text, nullable=False)  # what of theirs was asked for
    notice_at = Column(DateTime, default=utcnow, nullable=False)
    notice_late = Column(Boolean, nullable=False, default=False)  # after the 5 days the Act gives
    notice_by = Column(String(150), nullable=False)
    respond_by = Column(DateTime, nullable=False)
    response = Column(String(10), nullable=True)  # AGREES, OBJECTS
    response_text = Column(Text, nullable=True)
    responded_at = Column(DateTime, nullable=True)
    recorded_by = Column(String(150), nullable=True)
    outcome = Column(String(10), nullable=True)  # GIVEN, WITHHELD: set by the reply
    outcome_at = Column(DateTime, nullable=True)


class GrvRtiInput(Base):
    """Information a PIO asks a department for, to answer an RTI application (Section 5(4), SRS GRV-FR-022): the question, who is
    to answer and by when, and what they sent. The department never sees who applied."""
    __tablename__ = "grv_rti_inputs"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=False, index=True)
    department_code = Column(String(30), nullable=False, index=True)
    asked_to = Column(String(150), nullable=False, index=True)  # the department's officer when it was asked
    question = Column(Text, nullable=False)
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
    due_at = Column(DateTime, nullable=False)
    status = Column(String(12), nullable=False, default="ASKED")  # ASKED, ANSWERED, NOT_HELD, CLOSED (the reply went out first)
    answer = Column(Text, nullable=True)
    documents_json = Column(Text, nullable=False, default="[]")
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)


class GrvRtiAppeal(Base):
    """A first appeal to the corporation's appellate authority (GRV-G23) or a second appeal to the State Information
    Commission (GRV-G24, sent through a stand-in until the Commission's system is linked)."""
    __tablename__ = "grv_rti_appeals"
    __table_args__ = (UniqueConstraint("tenant_id", "appeal_no", name="uq_grv_rti_appeal_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    appeal_no = Column(String(40), nullable=False)
    application_id = Column(String(36), nullable=False, index=True)
    level = Column(Integer, nullable=False)  # 1 first appeal, 2 second appeal
    grounds = Column(Text, nullable=False)
    delay_reason = Column(Text, nullable=True)
    authority_username = Column(String(150), nullable=True, index=True)  # first appeal only
    status = Column(String(15), nullable=False, default="FILED", index=True)  # FILED, HEARING, DECIDED, WITH_SIC
    filed_by = Column(String(150), nullable=False)
    filed_at = Column(DateTime, default=utcnow, nullable=False)
    due_at = Column(DateTime, nullable=True)
    extended = Column(Boolean, nullable=False, default=False)
    hearing_at = Column(DateTime, nullable=True)
    decision = Column(String(10), nullable=True)  # ALLOWED, PARTLY, DISMISSED
    order_text = Column(Text, nullable=True)
    order_ref = Column(String(80), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    sic_reference = Column(String(60), nullable=True)
    sic_status = Column(String(40), nullable=True)


class GrvRtiPenalty(Base):
    """A penalty the Information Commission put on an officer (Section 20, SRS GRV-FR-023), as its order says, and whether it has
    been recovered from the officer, stayed or set aside."""
    __tablename__ = "grv_rti_penalties"
    __table_args__ = (UniqueConstraint("appeal_id", "officer_username", name="uq_grv_rti_penalty"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=False, index=True)
    appeal_id = Column(String(36), nullable=False, index=True)
    officer_username = Column(String(150), nullable=False, index=True)
    days = Column(Integer, nullable=True)  # the days of delay the Commission counted, when it gave them
    amount = Column(Numeric(12, 2), nullable=False)  # 0 when only disciplinary action was recommended
    disciplinary = Column(Boolean, nullable=False, default=False)  # Section 20(2): action under the service rules recommended
    order_ref = Column(String(80), nullable=False)
    order_date = Column(Date, nullable=False)
    reason = Column(Text, nullable=False)
    status = Column(String(12), nullable=False, default="IMPOSED", index=True)  # IMPOSED, RECOVERED, STAYED, SET_ASIDE
    status_date = Column(Date, nullable=True)
    status_ref = Column(String(120), nullable=True)  # challan, court order
    status_by = Column(String(150), nullable=True)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class GrvRtiReturn(Base):
    """An RTI return sent to the State Information Commission or the government (Section 25, SRS GRV-FR-024), for a quarter or a
    year, with its figures as they were when it was filed. Until then the figures are worked out from the register."""
    __tablename__ = "grv_rti_returns"
    __table_args__ = (UniqueConstraint("tenant_id", "period", name="uq_grv_rti_return"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    period = Column(String(12), nullable=False)  # "2026-27-Q3", or "2026-27" for the year
    figures_json = Column(Text, nullable=False)
    filed_on = Column(Date, nullable=False)
    reference = Column(String(120), nullable=False)
    remarks = Column(Text, nullable=True)
    filed_by = Column(String(150), nullable=False)
    filed_at = Column(DateTime, default=utcnow, nullable=False)


class GrvRtiEvent(Base):
    """Append-only history of an RTI application and its appeals."""
    __tablename__ = "grv_rti_events"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=False, index=True)
    appeal_id = Column(String(36), nullable=True)
    action = Column(String(30), nullable=False)
    remark = Column(Text, nullable=True)
    data_json = Column(Text, nullable=True)
    internal = Column(Boolean, nullable=False, default=False)
    actor = Column(String(150), nullable=False)
    ip_address = Column(String(64), nullable=True)
    at = Column(DateTime, default=utcnow, nullable=False)


class GrvRtiDisclosure(Base):
    """One item of the corporation's proactive disclosure under Section 4(1)(b) (GRV-G25): what it is, the latest copy, and
    when it is next due for review (at least once a year)."""
    __tablename__ = "grv_rti_disclosures"
    __table_args__ = (UniqueConstraint("tenant_id", "clause", name="uq_grv_rti_disclosure"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    clause = Column(String(20), nullable=False)  # "4(1)(b)(i)"
    title_en = Column(String(250), nullable=False)
    title_te = Column(String(300), nullable=False)
    unit_code = Column(String(30), nullable=True)
    summary = Column(Text, nullable=True)
    document_ref = Column(String(80), nullable=True)
    link = Column(String(300), nullable=True)
    published = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    updated_by = Column(String(150), nullable=True)
    updated_at = Column(DateTime, nullable=True)
    review_due_at = Column(DateTime, nullable=True)
