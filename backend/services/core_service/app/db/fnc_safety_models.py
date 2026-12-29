"""
What the fire cell keeps once a building stands: the register of buildings with today's risk rating, visits (SRS FNC-FR-005, 007), missing measures and the
owner's proof (008), renewals and establishments (005, 006), third-party audits (009), action on unsafe buildings (011), fire stations and hydrant pressure
(015), and fires with their review (016). All new tables; `fnc_applications` itself is unchanged. A row points at its building or application by number.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.fee_mixins import MONEY, new_id
from app.db.session import Base


class FncBuilding(Base):
    """
    One building, or one establishment inside one. `base_score` comes from what the building is; `score` and `grade` add what was found there since, with the
    reasons beside them. `state`: OK, UNSAFE (a case is open), SEALED or GONE.
    """
    __tablename__ = "fnc_buildings"
    __table_args__ = (UniqueConstraint("tenant_id", "building_no", name="uq_fnc_building"), Index("ix_fnc_building_upin", "tenant_id", "upin"), Index("ix_fnc_building_grade", "tenant_id", "grade"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    building_no = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    part = Column(String(150), nullable=True)            # the floors or part an establishment uses; empty for a whole building
    address = Column(String(300), nullable=False)
    ward_no = Column(Integer, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    upin = Column(String(40), nullable=True)
    licence_no = Column(String(30), nullable=True)       # its trade licence
    app_no = Column(String(40), nullable=True, index=True)  # the application whose NOC covers it now
    occupancy = Column(String(40), nullable=False)
    height_m = Column(Float, nullable=False, default=0)
    floors = Column(Integer, nullable=False, default=1)
    built_up_sqm = Column(Float, nullable=False, default=0)
    occupants = Column(Integer, nullable=False, default=0)
    beds = Column(Integer, nullable=True)
    hazardous = Column(String(200), nullable=True)
    owner_name = Column(String(150), nullable=True)
    owner_mobile = Column(String(20), nullable=True)
    owner_username = Column(String(150), nullable=True, index=True)
    base_score = Column(Integer, nullable=False, default=0)
    score = Column(Integer, nullable=False, default=0)
    grade = Column(String(20), nullable=False)
    reasons_json = Column(Text, nullable=False, default="[]")
    state = Column(String(10), nullable=False, default="OK")
    visited_on = Column(Date, nullable=True)
    visit_due = Column(Date, nullable=True, index=True)
    audited_on = Column(Date, nullable=True)
    audit_due = Column(Date, nullable=True, index=True)  # empty: no audit is needed
    road_name = Column(String(150), nullable=True)
    road_width_m = Column(Float, nullable=True)
    road_approx = Column(Boolean, nullable=False, default=False)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class FncHistory(Base):
    """What happened at a building, one line each."""
    __tablename__ = "fnc_history"
    __table_args__ = (Index("ix_fnc_history", "tenant_id", "building_no", "at"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    building_no = Column(String(40), nullable=False)
    kind = Column(String(12), nullable=False)            # NOC, VISIT, MEASURE, AUDIT, CASE, FIRE, RATING or RECORD
    text = Column(String(600), nullable=False)
    by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class FncFile(Base):
    """Who sent a file and what it belongs to (an application or a building), so only the right people open it."""
    __tablename__ = "fnc_files"

    ref = Column(String(60), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    subject_no = Column(String(40), nullable=False, index=True)
    name = Column(String(200), nullable=True)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class FncMessage(Base):
    """Messages to owners, through the stand-in sender. `once` keeps a reminder from going twice."""
    __tablename__ = "fnc_messages"
    __table_args__ = (UniqueConstraint("tenant_id", "once", name="uq_fnc_message_once"), Index("ix_fnc_message_ref", "tenant_id", "ref_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    mobile = Column(String(20), nullable=True)
    template = Column(String(30), nullable=False)
    text_en = Column(Text, nullable=False)
    text_te = Column(Text, nullable=False)
    ref_no = Column(String(40), nullable=False)
    once = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False)          # LOGGED_STAND_IN or NO_RECIPIENT
    at = Column(DateTime, default=utcnow, nullable=False)


class FncRenewal(Base):
    """A renewal's own papers: which NOC it carries on from, the maintenance contract, and the last test of the systems."""
    __tablename__ = "fnc_renewals"

    tenant_id = Column(String(50), primary_key=True)
    app_no = Column(String(40), primary_key=True)
    from_app_no = Column(String(40), nullable=False, index=True)
    contractor = Column(String(150), nullable=False)
    contract_no = Column(String(60), nullable=False)
    contract_to = Column(Date, nullable=False)
    tested_on = Column(Date, nullable=False)
    papers_json = Column(Text, nullable=False, default="[]")


class FncEstablishment(Base):
    """An establishment's application: which notified kind it is, the part of the property it uses, and its trade licence."""
    __tablename__ = "fnc_establishments"

    tenant_id = Column(String(50), primary_key=True)
    app_no = Column(String(40), primary_key=True)
    kind = Column(String(20), nullable=False)            # a code of the setting `establishments`
    part = Column(String(150), nullable=False)
    usage_code = Column(String(40), nullable=True)       # what Property Tax has that part down as
    beds = Column(Integer, nullable=True)
    licence_no = Column(String(30), nullable=True, index=True)


class FncQuery(Base):
    """A question to the applicant. The days to decide stand still until it is answered."""
    __tablename__ = "fnc_queries"
    __table_args__ = (Index("ix_fnc_query_app", "tenant_id", "app_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    question = Column(String(1000), nullable=False)
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, nullable=False)
    answer = Column(String(2000), nullable=True)
    papers_json = Column(Text, nullable=False, default="[]")
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)


class FncVisit(Base):
    """
    Someone from the fire cell at the place. `purpose`: APPLICATION, PERIODIC, RECHECK or AFTER_FIRE. `state`: DUE, REPORTED (another officer looks at it),
    RETURNED, ACCEPTED or CANCELLED. An application's visit is accepted with its NOC. `found_json`: code -> {ok, note, reading, photo}.
    """
    __tablename__ = "fnc_visits"
    __table_args__ = (UniqueConstraint("tenant_id", "visit_no", name="uq_fnc_visit"), Index("ix_fnc_visit_state", "tenant_id", "state", "due_on"), Index("ix_fnc_visit_building", "tenant_id", "building_no"),
                      Index("ix_fnc_visit_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    visit_no = Column(String(40), nullable=False)
    building_no = Column(String(40), nullable=True)      # empty for an event
    app_no = Column(String(40), nullable=True)
    fire_no = Column(String(40), nullable=True)
    purpose = Column(String(12), nullable=False)
    state = Column(String(10), nullable=False, default="DUE")
    why = Column(String(300), nullable=True)
    due_on = Column(Date, nullable=False)
    set_for = Column(DateTime, nullable=True)
    username = Column(String(150), nullable=True)
    person = Column(String(150), nullable=True)
    at = Column(DateTime, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    away_m = Column(Float, nullable=True)
    far = Column(Boolean, nullable=False, default=False)
    found_json = Column(Text, nullable=False, default="{}")
    photos_json = Column(Text, nullable=False, default="[]")
    remark = Column(String(2000), nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(String(1000), nullable=True)


class FncFinding(Base):
    """A safety measure that is missing. `source`: VISIT, AUDIT or APPLICATION. `state`: OPEN, FIXED (the owner says so, with proof) or CLOSED (seen by an officer)."""
    __tablename__ = "fnc_findings"
    __table_args__ = (Index("ix_fnc_finding_state", "tenant_id", "state", "due_on"), Index("ix_fnc_finding_building", "tenant_id", "building_no"), Index("ix_fnc_finding_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    building_no = Column(String(40), nullable=True)
    app_no = Column(String(40), nullable=True)
    source = Column(String(12), nullable=False)
    source_no = Column(String(40), nullable=True)
    code = Column(String(30), nullable=False)
    en = Column(String(200), nullable=False)
    note = Column(String(1000), nullable=True)
    photo = Column(String(60), nullable=True)
    found_on = Column(Date, nullable=False)
    due_on = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="OPEN")
    fixed_note = Column(String(1000), nullable=True)
    fixed_json = Column(Text, nullable=False, default="[]")
    fixed_by = Column(String(150), nullable=True)
    fixed_at = Column(DateTime, nullable=True)
    closed_by = Column(String(150), nullable=True)
    closed_at = Column(DateTime, nullable=True)
    closed_visit = Column(String(40), nullable=True)


class FncAuditor(Base):
    """An agency on the city's panel that may audit buildings for fire safety."""
    __tablename__ = "fnc_auditors"
    __table_args__ = (UniqueConstraint("tenant_id", "licence_no", name="uq_fnc_auditor"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    licence_no = Column(String(60), nullable=False)
    name = Column(String(150), nullable=False)
    person = Column(String(150), nullable=False)
    mobile = Column(String(15), nullable=True)
    valid_to = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="ACTIVE")  # ACTIVE or SUSPENDED
    note = Column(String(500), nullable=True)
    changed_by = Column(String(150), nullable=False)
    changed_at = Column(DateTime, default=utcnow, nullable=False)


class FncAudit(Base):
    """One third-party audit. `state`: ASKED, REPORTED, RETURNED or ACCEPTED."""
    __tablename__ = "fnc_audits"
    __table_args__ = (UniqueConstraint("tenant_id", "audit_no", name="uq_fnc_audit"), Index("ix_fnc_audit_state", "tenant_id", "state"), Index("ix_fnc_audit_building", "tenant_id", "building_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    audit_no = Column(String(40), nullable=False)
    building_no = Column(String(40), nullable=False)
    licence_no = Column(String(60), nullable=False)
    auditor = Column(String(150), nullable=False)
    why = Column(String(300), nullable=True)
    state = Column(String(10), nullable=False, default="ASKED")
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, nullable=False)
    due_on = Column(Date, nullable=False)
    visited_on = Column(Date, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    found_json = Column(Text, nullable=False, default="[]")  # [{code, en, note}]
    photos_json = Column(Text, nullable=False, default="[]")
    summary = Column(String(2000), nullable=True)
    reported_by = Column(String(150), nullable=True)
    reported_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(String(1000), nullable=True)


class FncCase(Base):
    """
    Action on one unsafe building. `state`: NOTICE, ORDERED (to be sealed), SEALED or CLOSED. `cuts_json`: requests to cut power or water, with the answers.
    `court_json`: what the court has of it, until Legal Cases exists.
    """
    __tablename__ = "fnc_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_fnc_case"), Index("ix_fnc_case_state", "tenant_id", "state"), Index("ix_fnc_case_building", "tenant_id", "building_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    case_no = Column(String(40), nullable=False)
    building_no = Column(String(40), nullable=False)
    ground = Column(String(12), nullable=False)          # OVERDUE, NO_NOC, ENDED, DANGER or OTHER
    text = Column(String(1000), nullable=False)
    danger = Column(Boolean, nullable=False, default=False)
    state = Column(String(10), nullable=False, default="NOTICE")
    opened_by = Column(String(150), nullable=False)
    opened_at = Column(DateTime, nullable=False)
    ordered_by = Column(String(150), nullable=True)
    ordered_at = Column(DateTime, nullable=True)
    order_no = Column(String(40), nullable=True)
    order_text = Column(String(1000), nullable=True)
    sealed_at = Column(DateTime, nullable=True)
    sealed_by = Column(String(150), nullable=True)
    seal_photo = Column(String(60), nullable=True)
    seal_lat = Column(Float, nullable=True)
    seal_lng = Column(Float, nullable=True)
    public_from = Column(DateTime, nullable=True)        # on the public list since; empty when it is not
    cuts_json = Column(Text, nullable=False, default="[]")
    court_json = Column(Text, nullable=True)
    closed_by = Column(String(150), nullable=True)
    closed_at = Column(DateTime, nullable=True)
    closed_text = Column(String(1000), nullable=True)


class FncNotice(Base):
    """One notice of a case. The next one can only follow when the days of this one are over."""
    __tablename__ = "fnc_notices"
    __table_args__ = (UniqueConstraint("tenant_id", "notice_no", name="uq_fnc_notice"), Index("ix_fnc_notice_case", "tenant_id", "case_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    notice_no = Column(String(40), nullable=False)
    case_no = Column(String(40), nullable=False)
    code = Column(String(12), nullable=False)
    en = Column(String(100), nullable=False)
    text = Column(String(2000), nullable=False)
    check_code = Column(String(20), nullable=False, index=True)
    served_how = Column(String(10), nullable=False)      # HAND, PASTED or POST
    served_on = Column(Date, nullable=False)
    until = Column(Date, nullable=False)
    photo = Column(String(60), nullable=True)
    given_by = Column(String(150), nullable=False)
    given_at = Column(DateTime, nullable=False)
    answer = Column(String(2000), nullable=True)
    answer_json = Column(Text, nullable=False, default="[]")
    answered_at = Column(DateTime, nullable=True)


class FncFire(Base):
    """A fire. `noc_then`: what the building's NOC was on that day. `state`: REVIEW until the visit after it is accepted, then DONE."""
    __tablename__ = "fnc_fires"
    __table_args__ = (UniqueConstraint("tenant_id", "fire_no", name="uq_fnc_fire"), Index("ix_fnc_fire_at", "tenant_id", "at"), Index("ix_fnc_fire_building", "tenant_id", "building_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    fire_no = Column(String(40), nullable=False)
    building_no = Column(String(40), nullable=True)      # empty: a fire in the open, or a place not on the register
    upin = Column(String(40), nullable=True)
    place = Column(String(300), nullable=False)
    ward_no = Column(Integer, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    noc_then = Column(String(12), nullable=False)        # VALID, ENDED, WITHDRAWN, NONE or NOT_NEEDED
    at = Column(DateTime, nullable=False)                # when the call came
    reached_at = Column(DateTime, nullable=True)
    out_at = Column(DateTime, nullable=True)
    station = Column(String(120), nullable=True)
    engines = Column(Integer, nullable=False, default=1)
    cause = Column(String(20), nullable=False)
    text = Column(String(2000), nullable=False)
    hurt = Column(Integer, nullable=False, default=0)
    died = Column(Integer, nullable=False, default=0)
    loss = Column(MONEY, nullable=True)
    photos_json = Column(Text, nullable=False, default="[]")
    state = Column(String(10), nullable=False, default="REVIEW")
    review_due = Column(Date, nullable=True)
    review_text = Column(String(2000), nullable=True)
    reviewed_by = Column(String(150), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class FncStation(Base):
    __tablename__ = "fnc_stations"

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    address = Column(String(300), nullable=True)
    phone = Column(String(20), nullable=True)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    engines = Column(Integer, nullable=False, default=1)
    is_open = Column(Boolean, nullable=False, default=True)
    changed_by = Column(String(150), nullable=False)
    changed_at = Column(DateTime, default=utcnow, nullable=False)


class FncHydrantTest(Base):
    """The pressure the fire cell measured at one of Water's hydrants."""
    __tablename__ = "fnc_hydrant_tests"
    __table_args__ = (Index("ix_fnc_hydrant_test", "tenant_id", "hydrant_no", "at"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    hydrant_no = Column(String(40), nullable=False)
    bar = Column(Float, nullable=False)
    note = Column(String(300), nullable=True)
    by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)
