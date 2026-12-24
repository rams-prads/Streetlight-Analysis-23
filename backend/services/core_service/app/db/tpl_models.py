"""
Module 13 (TPL) - Town Planning: the master plan with its versions, building rules, protected areas, plot checks and certificates, planning applications,
visits, notices and objections (SRS TPL-FR-001 to 004, 007 to 014, 019, 021 to 024). What an application leaves behind (plots, rights, sites, streets, a
road's affected plots) is in tpl_land_models.py and the money in tpl_money_models.py.

Every table is prefixed `tpl_` and carries `tenant_id` (the city). A shape is GeoJSON (lng, lat) with its box beside it, so a map view or a plot check
reads only what is near. `is_approximate` marks a shape nobody has surveyed: it is shown as such and never refuses anyone by itself.
"""
import uuid

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class TplCounter(Base):
    """Number series. Never reset, never reused."""
    __tablename__ = "tpl_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(80), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class TplAuditLog(Base):
    """Who changed what, append-only."""
    __tablename__ = "tpl_audit_log"
    __table_args__ = (Index("ix_tpl_audit_entity", "tenant_id", "entity_type", "entity_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    actor = Column(String(150), nullable=False)
    ip_address = Column(String(64), nullable=True)
    action = Column(String(40), nullable=False)
    entity_type = Column(String(40), nullable=False)
    entity_id = Column(String(64), nullable=True)
    old_json = Column(Text, nullable=True)
    new_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplSetting(Base):
    """Versioned settings, each with the date it applies from."""
    __tablename__ = "tpl_settings"
    __table_args__ = (Index("ix_tpl_settings_key", "tenant_id", "key", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplEvent(Base):
    """The history of anything with a number here, in plain words. `is_public`: the person it belongs to may read it."""
    __tablename__ = "tpl_events"
    __table_args__ = (Index("ix_tpl_events_ref", "tenant_id", "ref_type", "ref_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    text = Column(Text, nullable=False)
    text_te = Column(Text, nullable=True)
    is_public = Column(Boolean, nullable=False, default=True)
    actor = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class TplMessage(Base):
    """Messages sent through the stand-in SMS sender, once per `dedupe_key`."""
    __tablename__ = "tpl_messages"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_tpl_message_once"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    recipient = Column(String(20), nullable=True)
    template = Column(String(40), nullable=False)
    message_en = Column(Text, nullable=False)
    message_te = Column(Text, nullable=False)
    ref_type = Column(String(12), nullable=True)
    ref_no = Column(String(40), nullable=True, index=True)
    dedupe_key = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplPaper(Base):
    """A file kept with a record: drawings, deeds, certificates, photos."""
    __tablename__ = "tpl_papers"
    __table_args__ = (Index("ix_tpl_papers_ref", "tenant_id", "ref_type", "ref_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    kind = Column(String(30), nullable=False)
    title = Column(String(150), nullable=False)
    file_ref = Column(String(60), nullable=False, index=True)
    is_public = Column(Boolean, nullable=False, default=False)  # a plan document anyone may open
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# The master plan and its versions (TPL-FR-001)
# ------------------------------------------------------------------------------------------------

class TplPlan(Base):
    """
    A plan, or a change to the one in force: DRAFT, OBJECTIONS (published, people may object), APPROVED (waiting for its day), IN_FORCE, REPLACED (a later
    plan took over everything it brought) or WITHDRAWN. What it brings or takes away is in tpl_plan_features.
    """
    __tablename__ = "tpl_plans"
    __table_args__ = (UniqueConstraint("tenant_id", "plan_no", name="uq_tpl_plan_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    plan_no = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    name_te = Column(String(200), nullable=True)
    kind = Column(String(12), nullable=False)  # MASTER, CHANGE, LAND_USE (an owner's change of use), MAP (loaded on the City Map)
    state = Column(String(12), nullable=False, default="DRAFT", index=True)
    prepared_by = Column(String(200), nullable=True)  # the authority that made it
    source = Column(String(300), nullable=True)
    about = Column(Text, nullable=True)
    about_te = Column(Text, nullable=True)
    replaces_json = Column(Text, nullable=False, default="[]")  # layers it brings whole: everything in force there before it ends
    case_no = Column(String(40), nullable=True, index=True)     # the application it came from
    published_on = Column(Date, nullable=True)
    objections_until = Column(Date, nullable=True)
    resolution_no = Column(String(80), nullable=True)
    resolution_on = Column(Date, nullable=True)
    notification_no = Column(String(80), nullable=True)
    approved_by = Column(String(150), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    effective_from = Column(Date, nullable=True)
    applied_at = Column(DateTime, nullable=True)
    end_note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplPlanFeature(Base):
    """
    One piece of a plan: a land-use area, a road with its present and planned width, a ward or a survey number. It is in force from `valid_from` until
    `valid_to`; both are empty while its plan is a draft. `takes_away`: the plan ends the piece with this key and puts nothing in its place.
    """
    __tablename__ = "tpl_plan_features"
    __table_args__ = (Index("ix_tpl_feature_plan", "plan_id", "layer"), Index("ix_tpl_feature_box", "tenant_id", "layer", "min_lng", "max_lng"),
                      Index("ix_tpl_feature_key", "tenant_id", "layer", "feature_key"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    plan_id = Column(String(36), nullable=False)
    layer = Column(String(10), nullable=False)  # LANDUSE, ROAD, WARD, SURVEY
    feature_key = Column(String(120), nullable=False)
    name = Column(String(150), nullable=True)
    kind = Column(String(30), nullable=True)    # the land use, or who a survey number belongs to
    width_m = Column(Float, nullable=True)
    planned_width_m = Column(Float, nullable=True)
    notified = Column(Boolean, nullable=False, default=False)
    note = Column(String(300), nullable=True)
    takes_away = Column(Boolean, nullable=False, default=False)
    geometry = Column(JSON, nullable=True)
    min_lng = Column(Float, nullable=True)
    min_lat = Column(Float, nullable=True)
    max_lng = Column(Float, nullable=True)
    max_lat = Column(Float, nullable=True)
    is_approximate = Column(Boolean, nullable=False, default=False)
    valid_from = Column(Date, nullable=True, index=True)
    valid_to = Column(Date, nullable=True, index=True)


# ------------------------------------------------------------------------------------------------
# Building rules (TPL-FR-002) and protected areas (TPL-FR-019, 023, 024)
# ------------------------------------------------------------------------------------------------

class TplRuleSet(Base):
    """A full set of building rules with its date: PROPOSED by the planner, then IN_FORCE from `effective_from` or REFUSED by the Commissioner."""
    __tablename__ = "tpl_rule_sets"
    __table_args__ = (UniqueConstraint("tenant_id", "version_no", name="uq_tpl_rules_version"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    state = Column(String(10), nullable=False, default="PROPOSED", index=True)  # PROPOSED, IN_FORCE, REFUSED, WITHDRAWN
    rules_json = Column(Text, nullable=False)
    order_no = Column(String(120), nullable=True)  # the government order it follows
    reason = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    proposed_by = Column(String(150), nullable=False)
    proposed_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)


class TplArea(Base):
    """
    A protected or limited area on the map: a lake, a drain, a monument, a power line. A change closes the row and opens a new one with the same number,
    so a decision taken earlier can still be explained. Its width comes from the rules for its kind, unless its own notification fixes one.
    """
    __tablename__ = "tpl_areas"
    __table_args__ = (Index("ix_tpl_area_no", "tenant_id", "area_no"), Index("ix_tpl_area_box", "tenant_id", "min_lng", "max_lng"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    area_no = Column(String(40), nullable=False)
    kind = Column(String(20), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    name_te = Column(String(200), nullable=True)
    size_ha = Column(Float, nullable=True)
    width_m = Column(Float, nullable=True)      # a drain's or river's own width
    voltage_kv = Column(Float, nullable=True)
    grade = Column(String(20), nullable=True)   # a heritage grade, or how badly it floods
    max_height_m = Column(Float, nullable=True)
    own_limit_m = Column(Float, nullable=True)  # a width fixed by its own notification
    order_no = Column(String(150), nullable=True)
    note = Column(Text, nullable=True)
    geometry = Column(JSON, nullable=False)
    min_lng = Column(Float, nullable=False)
    min_lat = Column(Float, nullable=False)
    max_lng = Column(Float, nullable=False)
    max_lat = Column(Float, nullable=False)
    is_approximate = Column(Boolean, nullable=False, default=False)
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=True, index=True)
    reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplRecheck(Base):
    """A waiting application whose answer changed because an area, a rule or the plan did (TPL-FR-023). SEEN once an officer has dealt with it."""
    __tablename__ = "tpl_rechecks"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(5), nullable=False)  # TPL, BPM
    ref_no = Column(String(40), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    ward_id = Column(String(36), nullable=True)
    why = Column(Text, nullable=False)     # what was changed
    change = Column(Text, nullable=False)  # what is different for this application
    state = Column(String(6), nullable=False, default="OPEN", index=True)  # OPEN, SEEN
    seen_by = Column(String(150), nullable=True)
    seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Applications and enforcement cases: one shape for every kind, so one page, one list and one deadline serve them all
# ------------------------------------------------------------------------------------------------

class TplCase(Base):
    """
    An application or a case. `kind`: CERTIFICATE, LAND_USE, LAYOUT, PLOTS (split or join), LRS (old layout), BRS (building with deviations), HOARDING,
    TOWER, ILLEGAL (building without permission) or ENCROACH. `state` is a step of its kind's path in cases.py. `checks_json` keeps the plot check it was
    decided on, `details_json` what only its kind has.
    """
    __tablename__ = "tpl_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_tpl_case_no"), Index("ix_tpl_case_kind", "tenant_id", "kind", "state"),
                      Index("ix_tpl_case_from", "tenant_id", "source", "source_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    case_no = Column(String(40), nullable=False)
    kind = Column(String(12), nullable=False)
    state = Column(String(20), nullable=False)
    title = Column(String(200), nullable=False)
    title_te = Column(String(200), nullable=True)
    person = Column(String(200), nullable=True)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)  # the citizen whose it is
    firm = Column(String(200), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    address = Column(String(400), nullable=True)
    survey_no = Column(String(80), nullable=True)
    upin = Column(String(30), nullable=True, index=True)
    property_id = Column(String(36), nullable=True, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    geometry = Column(JSON, nullable=True)
    is_approximate = Column(Boolean, nullable=False, default=True)
    area_sqm = Column(Float, nullable=True)
    details_json = Column(Text, nullable=False, default="{}")
    checks_json = Column(Text, nullable=True)
    checked_at = Column(DateTime, nullable=True)
    source = Column(String(10), nullable=False, default="DESK")  # DESK, ONLINE, GRV, PTX, REGISTRAR, STATE, VISIT
    source_no = Column(String(60), nullable=True)
    assigned_to = Column(String(150), nullable=True, index=True)
    due_on = Column(Date, nullable=True, index=True)        # the day the present step is to be done by
    waits_for = Column(String(10), nullable=False, default="OFFICE")  # OFFICE, HEAD (the Commissioner), FIELD, PERSON or NONE
    decision_note = Column(Text, nullable=True)
    document_no = Column(String(60), nullable=True, index=True)  # the certificate, order or proceedings it ended in
    document_code = Column(String(20), nullable=True)
    issued_on = Column(Date, nullable=True)
    valid_until = Column(Date, nullable=True, index=True)
    opened_on = Column(Date, nullable=False)
    closed_on = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TplObjection(Base):
    """What somebody says against a draft plan or a proposed change, and the answer given (TPL-FR-001, 004, 021)."""
    __tablename__ = "tpl_objections"
    __table_args__ = (UniqueConstraint("tenant_id", "objection_no", name="uq_tpl_objection_no"), Index("ix_tpl_objection_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    objection_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False)  # PLAN, CASE, ROAD
    ref_no = Column(String(40), nullable=False)
    person = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    text = Column(Text, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    file_ref = Column(String(60), nullable=True)
    state = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, ACCEPTED, REJECTED
    answer = Column(Text, nullable=True)
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplVisit(Base):
    """A visit to a site: planned, then reported from the place with photos and what was measured."""
    __tablename__ = "tpl_visits"
    __table_args__ = (UniqueConstraint("tenant_id", "visit_no", name="uq_tpl_visit_no"), Index("ix_tpl_visit_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    visit_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False, default="CASE")
    ref_no = Column(String(40), nullable=False)
    purpose = Column(String(12), nullable=False)  # SITE, WORKS, STOPPED, REMOVAL
    title = Column(String(200), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    planned_on = Column(Date, nullable=False, index=True)
    assigned_to = Column(String(150), nullable=True, index=True)
    state = Column(String(8), nullable=False, default="PLANNED", index=True)  # PLANNED, DONE, CALLED_OFF
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    seen_latitude = Column(Float, nullable=True)
    seen_longitude = Column(Float, nullable=True)
    away_m = Column(Integer, nullable=True)  # how far from the site it was reported
    photos_json = Column(Text, nullable=False, default="[]")
    found_json = Column(Text, nullable=False, default="{}")
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplNotice(Base):
    """A notice in an enforcement case. The next one in the legal order waits until this one was served and its time has run out."""
    __tablename__ = "tpl_notices"
    __table_args__ = (UniqueConstraint("tenant_id", "notice_no", name="uq_tpl_notice_no"), Index("ix_tpl_notice_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    notice_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False, default="CASE")
    ref_no = Column(String(40), nullable=False)
    code = Column(String(15), nullable=False)  # a step of the city's notice order in the settings
    title = Column(String(150), nullable=False)
    text = Column(Text, nullable=False)
    answer_days = Column(Integer, nullable=False)
    code_check = Column(String(20), nullable=False)
    issued_by = Column(String(150), nullable=False)
    issued_on = Column(Date, nullable=False)
    served_on = Column(Date, nullable=True)
    served_how = Column(String(20), nullable=True)  # HAND, PASTED, POST
    served_photo = Column(String(60), nullable=True)
    answer_by = Column(Date, nullable=True)
    answer = Column(Text, nullable=True)
    answer_file = Column(String(60), nullable=True)
    answered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplAnswer(Base):
    """What Town Planning told another module about a site, so that a later change can be compared with it (I-01, I-29)."""
    __tablename__ = "tpl_answers"
    __table_args__ = (UniqueConstraint("tenant_id", "module", "ref_no", name="uq_tpl_answer"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    module = Column(String(5), nullable=False)
    ref_no = Column(String(40), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    answer_json = Column(Text, nullable=False)
    is_open = Column(Boolean, nullable=False, default=True, index=True)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
