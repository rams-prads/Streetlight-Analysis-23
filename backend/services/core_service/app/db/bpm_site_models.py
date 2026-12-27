"""
What Building Permissions keeps about the land, the people and the site beside the application itself: who may sign plans (SRS BPM-FR-004), geo-tagged
visits (008, 012), changes to a permit (014), rainwater structures (020) and trees (022). `BpmDetail` holds what an application says about itself since
these came in; an application from before has none, and nothing new is asked of it.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.bpm_models import Base
from app.db.fee_mixins import MONEY, new_id


class BpmProfessional(Base):
    """The city's register of people and firms who may sign plans, or inspect works for the city. `kind`: ARCHITECT, ENGINEER, STRUCTURAL, SURVEYOR, PLANNER or INSPECTOR (an empanelled third party)."""
    __tablename__ = "bpm_professionals"
    __table_args__ = (UniqueConstraint("tenant_id", "licence_no", name="uq_bpm_professional"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    licence_no = Column(String(60), nullable=False)
    kind = Column(String(12), nullable=False)
    name = Column(String(150), nullable=False)
    firm = Column(String(150), nullable=True)
    mobile = Column(String(15), nullable=True)
    valid_to = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="ACTIVE")  # ACTIVE or SUSPENDED; whether it has run out is worked out from the day
    note = Column(String(500), nullable=True)                     # why it was suspended
    changed_by = Column(String(150), nullable=False)
    changed_at = Column(DateTime, default=utcnow, nullable=False)


class BpmDetail(Base):
    """One per application. `facts_json`: what the city's own records answered. `sign_*`: the owner's undertakings. `green_json`, `waste_json`: see green.py."""
    __tablename__ = "bpm_details"

    tenant_id = Column(String(50), primary_key=True)
    app_no = Column(String(40), primary_key=True)
    land_no = Column(String(60), nullable=True)      # the property, land or survey number that was typed
    upin = Column(String(30), nullable=True, index=True)
    parcel_no = Column(String(40), nullable=True)
    facts_json = Column(Text, nullable=False, default="[]")
    checked_at = Column(DateTime, nullable=True)
    sign_code = Column(String(64), nullable=True)    # only its hash
    sign_until = Column(DateTime, nullable=True)
    sign_tries = Column(Integer, nullable=False, default=0)
    signed_at = Column(DateTime, nullable=True)
    signed_by = Column(String(150), nullable=True)
    signed_how = Column(String(10), nullable=True)   # OTP or PAPER
    signed_seal = Column(String(20), nullable=True)
    homes = Column(Integer, nullable=True)           # apartments in the building
    for_sale = Column(Boolean, nullable=False, default=False)
    rera_sent_at = Column(DateTime, nullable=True)
    rera_ack = Column(String(60), nullable=True)
    rera_no = Column(String(60), nullable=True)
    rera_on = Column(Date, nullable=True)
    ground_water_m3 = Column(Float, nullable=True)   # drawn a day
    green_json = Column(Text, nullable=True)
    waste_json = Column(Text, nullable=True)


class BpmVisit(Base):
    """Someone stood at the site: where, when, with which photos. `away_m` is empty when the application has no place on the map."""
    __tablename__ = "bpm_visits"
    __table_args__ = (Index("ix_bpm_visit_app", "tenant_id", "app_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    purpose = Column(String(10), nullable=False)     # SITE, COMMENCE, STAGE, FINISHED, RAIN or TREES
    ref = Column(String(40), nullable=True)          # the stage, or the case
    party = Column(String(10), nullable=False)       # OFFICE, THIRD or OWNER
    person = Column(String(150), nullable=False)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    away_m = Column(Float, nullable=True)
    facts_json = Column(Text, nullable=False, default="{}")
    photos_json = Column(Text, nullable=False, default="[]")
    at = Column(DateTime, default=utcnow, nullable=False)


class BpmStageNotice(Base):
    """The owner's word, with a professional's certificate, that a stage is reached. `state`: WAITING for an inspection, or DONE."""
    __tablename__ = "bpm_stage_notices"
    __table_args__ = (Index("ix_bpm_stage_notice", "tenant_id", "state", "due_at"), Index("ix_bpm_stage_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    stage = Column(String(20), nullable=False)
    measured_sqm = Column(Float, nullable=True)
    licence_no = Column(String(60), nullable=True)
    signed_by = Column(String(150), nullable=True)
    given_by = Column(String(150), nullable=False)
    given_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=False)
    risk = Column(String(10), nullable=False)        # HIGH: someone inspects. LOW: the certificate is taken
    why = Column(String(300), nullable=True)
    third_party = Column(String(60), nullable=True)  # the licence of the empanelled inspector it was given to
    third_name = Column(String(150), nullable=True)
    state = Column(String(10), nullable=False, default="WAITING")
    done_at = Column(DateTime, nullable=True)
    done_by = Column(String(150), nullable=True)
    certificate_no = Column(String(60), nullable=True)


class BpmChange(Base):
    """A change asked for on a permit: REVISE the plan, EXTEND its life, or TRANSFER it to a new owner. `state`: FEE_DUE, OFFICE, DONE, REFUSED or WITHDRAWN."""
    __tablename__ = "bpm_changes"
    __table_args__ = (UniqueConstraint("tenant_id", "change_no", name="uq_bpm_change"), Index("ix_bpm_change_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    change_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)
    state = Column(String(10), nullable=False, default="FEE_DUE")
    wants_json = Column(Text, nullable=False)
    before_json = Column(Text, nullable=False)
    checks_json = Column(Text, nullable=False, default="[]")
    nocs_json = Column(Text, nullable=False, default="[]")   # departments whose NOC has to cover the new plan
    papers_json = Column(Text, nullable=False, default="[]")
    fee_json = Column(Text, nullable=False, default="[]")
    fee = Column(MONEY, nullable=False)
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, nullable=False)
    paid_at = Column(DateTime, nullable=True)
    receipt_no = Column(String(40), nullable=True)
    due_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(1000), nullable=True)


class BpmRain(Base):
    """
    A rainwater harvesting structure: with a building permit (`app_no`), or added to a building that stands (`app_no` empty). `state`: DESIGN (with a permit,
    not looked at yet), ASKED (an inspection is wanted), FIX, CERTIFIED or STOPPED (it was found not working).
    """
    __tablename__ = "bpm_rain"
    __table_args__ = (UniqueConstraint("tenant_id", "rain_no", name="uq_bpm_rain"), Index("ix_bpm_rain_app", "tenant_id", "app_no"), Index("ix_bpm_rain_state", "tenant_id", "state"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    rain_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=True)
    upin = Column(String(30), nullable=True, index=True)
    owner_name = Column(String(150), nullable=False)
    owner_mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    address = Column(String(400), nullable=False)
    ward_no = Column(Integer, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    roof_sqm = Column(Float, nullable=False)
    need_m3 = Column(Float, nullable=False)
    holds_m3 = Column(Float, nullable=False)
    recharge_m3 = Column(Float, nullable=False)      # an estimate for a year
    parts_json = Column(Text, nullable=False)        # the structures: kind, how many, sizes
    first_flush = Column(Boolean, nullable=False, default=False)
    engineer_licence = Column(String(60), nullable=False)
    engineer_name = Column(String(150), nullable=False)
    state = Column(String(10), nullable=False, default="DESIGN")
    asked_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    inspected_by = Column(String(150), nullable=True)
    away_m = Column(Float, nullable=True)
    built_json = Column(Text, nullable=True)
    photos_json = Column(Text, nullable=False, default="[]")
    remark = Column(String(500), nullable=True)
    certificate_no = Column(String(60), nullable=True)
    verify_code = Column(String(20), nullable=True, index=True)
    issued_at = Column(DateTime, nullable=True)
    valid_to = Column(Date, nullable=True)
    season_on = Column(Date, nullable=True)          # the last check before the monsoon
    tax_told = Column(String(10), nullable=True)     # what Property Tax was last told: CERTIFIED or MISSING
    tax_note = Column(String(300), nullable=True)


class BpmTreeCase(Base):
    """Trees on a plot, and leave to fell or move some of them. `state`: ASKED, DEPOSIT, GIVEN, PLANTED, CLOSED, REFUSED, or LISTED when every tree stays."""
    __tablename__ = "bpm_tree_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_bpm_tree"), Index("ix_bpm_tree_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    case_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=False)
    trees_json = Column(Text, nullable=False)        # species, girth, place, and KEEP, FELL or SHIFT
    reason = Column(String(1000), nullable=True)
    photos_json = Column(Text, nullable=False, default="[]")
    to_plant = Column(Integer, nullable=False, default=0)
    deposit = Column(MONEY, nullable=False, default=0)
    state = Column(String(10), nullable=False)
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(1000), nullable=True)
    paid_at = Column(DateTime, nullable=True)
    leave_no = Column(String(60), nullable=True)
    leave_until = Column(Date, nullable=True)
    planted_json = Column(Text, nullable=True)
    planted_at = Column(DateTime, nullable=True)
    alive = Column(Integer, nullable=True)
    closed_at = Column(DateTime, nullable=True)
