"""
Trade Licences, the parts added after its six phases: where in a building a trade is licensed (SRS TRL-FR-002), what other modules were told and what they
did (009, 011, 018), renewing by itself and for several years (007), industries, startups and the state single window (020), and the street vending papers
the Act asks for: the survey sheet with its nominee, committee meetings, charter, social audits and certificate renewals (021, 023). All new tables.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Index, Integer, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.fee_mixins import MONEY, new_id
from app.db.session import Base


class TrlSpot(Base):
    """Where in its building a trade is licensed: a floor or the roof. `kind`: WHOLE for an ordinary shop, or what the part holds (ATM, TOWER and so on)."""
    __tablename__ = "trl_spots"
    __table_args__ = (UniqueConstraint("application_id", name="uq_trl_spot_app"), Index("ix_trl_spot_est", "establishment_id"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), nullable=True)
    establishment_id = Column(String(36), nullable=True)
    kind = Column(String(20), nullable=False, default="WHOLE")
    on_roof = Column(Boolean, nullable=False, default=False)
    floor_no = Column(Integer, nullable=True)
    is_current = Column(Boolean, nullable=False, default=True)  # false once the trade moved out of it
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlPublication(Base):
    """
    One change of the register told to the other modules. `results_json`: per module, what it did in words. `waiting`: Property Tax could not record it by
    itself, so the licence still needs a person; cleared when a later try succeeds.
    """
    __tablename__ = "trl_publications"
    __table_args__ = (Index("ix_trl_publication_est", "establishment_id", "created_at"), Index("ix_trl_publication_wait", "tenant_id", "waiting"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    establishment_id = Column(String(36), nullable=False)
    licence_no = Column(String(30), nullable=False)
    why = Column(String(15), nullable=False)
    record_json = Column(Text, nullable=False)
    results_json = Column(Text, nullable=False, default="[]")
    waiting = Column(Boolean, nullable=False, default=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlPrepaidYear(Base):
    """A later licence year paid for ahead. HELD as an advance until its year starts, then USED; REFUNDED when the trade closes first."""
    __tablename__ = "trl_prepaid_years"
    __table_args__ = (UniqueConstraint("establishment_id", "year", "receipt_no", name="uq_trl_prepaid"), Index("ix_trl_prepaid_state", "tenant_id", "state", "year"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    establishment_id = Column(String(36), nullable=False)
    year = Column(Integer, nullable=False)
    fee = Column(MONEY, nullable=False)
    gst = Column(MONEY, nullable=False, default=0)
    working_json = Column(Text, nullable=True)
    schedule_id = Column(String(36), nullable=True)
    receipt_no = Column(String(40), nullable=False)
    pay_mode = Column(String(15), nullable=False)
    state = Column(String(10), nullable=False, default="HELD")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlAutoRenewal(Base):
    """The trader's standing word that nothing has changed: the licence renews by itself each year until they stop it."""
    __tablename__ = "trl_auto_renewals"
    __table_args__ = (UniqueConstraint("establishment_id", name="uq_trl_auto_renewal"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    establishment_id = Column(String(36), nullable=False)
    is_on = Column(Boolean, nullable=False, default=True)
    agreed_by = Column(String(150), nullable=False)
    agreed_on = Column(Date, nullable=False)
    stopped_on = Column(Date, nullable=True)


class TrlAutoYear(Base):
    """A year a licence renewed by itself, and whether its fee was paid by the last date. DUE, PAID or LAPSED."""
    __tablename__ = "trl_auto_years"
    __table_args__ = (UniqueConstraint("establishment_id", "year", name="uq_trl_auto_year"), Index("ix_trl_auto_year_state", "tenant_id", "state"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    establishment_id = Column(String(36), nullable=False)
    year = Column(Integer, nullable=False)
    pay_by = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="DUE")


class TrlEnterprise(Base):
    """What sort of enterprise it is: its size, its Udyam or startup number and whether an officer found it in that register, and what it is let off."""
    __tablename__ = "trl_enterprises"
    __table_args__ = (UniqueConstraint("application_id", name="uq_trl_enterprise_app"), Index("ix_trl_enterprise_est", "establishment_id"), Index("ix_trl_enterprise_check", "tenant_id", "check_state"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    application_id = Column(String(36), nullable=True)
    establishment_id = Column(String(36), nullable=True)
    kind = Column(String(20), nullable=False)          # INDUSTRY, MSME_SERVICE, STARTUP, IT_OFFICE, HOME_BASED
    scale = Column(String(10), nullable=True)          # MICRO, SMALL, MEDIUM, LARGE
    udyam_no = Column(String(40), nullable=True)
    startup_no = Column(String(40), nullable=True)
    check_state = Column(String(10), nullable=False, default="NONE")  # NONE (no number given), PENDING, FOUND, NOT_FOUND
    checked_by = Column(String(150), nullable=True)
    checked_on = Column(Date, nullable=True)
    check_note = Column(String(500), nullable=True)
    self_certified = Column(Boolean, nullable=False, default=False)
    no_visits_until = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlWindowCase(Base):
    """An application that came from the state's industrial single window, and the last status sent back to it."""
    __tablename__ = "trl_window_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "window_ref", name="uq_trl_window_ref"), UniqueConstraint("application_id", name="uq_trl_window_app"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    window_ref = Column(String(60), nullable=False)
    application_id = Column(String(36), nullable=False)
    received_on = Column(Date, nullable=False)
    decide_by = Column(Date, nullable=False)
    sent_status = Column(String(15), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    loaded_by = Column(String(150), nullable=False)


class TrlVendorFile(Base):
    """The survey sheet of a street vendor, beside their row in the register: photo, hours, who counted them, and the person who may carry on after them."""
    __tablename__ = "trl_vendor_files"
    __table_args__ = (UniqueConstraint("vendor_id", name="uq_trl_vendor_file"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    vendor_id = Column(String(36), nullable=False)
    photo_ref = Column(String(80), nullable=True)
    place = Column(String(200), nullable=True)
    timing = Column(String(80), nullable=True)
    since_year = Column(Integer, nullable=True)
    nominee_name = Column(String(150), nullable=True)
    nominee_relation = Column(String(30), nullable=True)
    nominee_mobile = Column(String(15), nullable=True)
    counted_by = Column(String(150), nullable=False)
    counted_on = Column(Date, nullable=False)


class TrlVendorRenewal(Base):
    """A certificate of vending renewed on its fee, or passed to the nominee (`fee` 0, `to_nominee`)."""
    __tablename__ = "trl_vendor_renewals"
    __table_args__ = (Index("ix_trl_vendor_renewal", "vendor_id"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    vendor_id = Column(String(36), nullable=False)
    on_date = Column(Date, nullable=False)
    old_valid_to = Column(Date, nullable=True)
    new_valid_to = Column(Date, nullable=True)
    fee = Column(MONEY, nullable=False, default=0)
    receipt_no = Column(String(40), nullable=True)
    to_nominee = Column(Boolean, nullable=False, default=False)
    old_name = Column(String(150), nullable=True)
    note = Column(String(500), nullable=True)
    created_by = Column(String(150), nullable=False)


class TrlTvcMeeting(Base):
    """A meeting of the Town Vending Committee: PLANNED with its agenda, then HELD with who came and the minutes."""
    __tablename__ = "trl_tvc_meetings"
    __table_args__ = (UniqueConstraint("tenant_id", "meeting_no", name="uq_trl_tvc_meeting"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    meeting_no = Column(String(30), nullable=False)
    on_date = Column(Date, nullable=False)
    place = Column(String(200), nullable=False)
    agenda_json = Column(Text, nullable=False, default="[]")
    status = Column(String(10), nullable=False, default="PLANNED")
    present_json = Column(Text, nullable=False, default="[]")   # names, as they stood that day
    members_then = Column(Integer, nullable=True)
    minutes = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)


class TrlTvcReason(Base):
    """Why the committee decided as it did, and at which meeting: the Act asks for reasons in writing."""
    __tablename__ = "trl_tvc_reasons"
    __table_args__ = (UniqueConstraint("decision_id", name="uq_trl_tvc_reason"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False, index=True)
    decision_id = Column(String(36), nullable=False)
    meeting_no = Column(String(30), nullable=False)
    reason = Column(Text, nullable=False)


class TrlVendCharter(Base):
    """The vendors' charter: each published version. The newest is the one anyone can read."""
    __tablename__ = "trl_vend_charters"
    __table_args__ = (UniqueConstraint("tenant_id", "version", name="uq_trl_vend_charter"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    version = Column(Integer, nullable=False)
    items_json = Column(Text, nullable=False)   # [{promise, days}]
    published_on = Column(Date, nullable=False)
    published_by = Column(String(150), nullable=False)


class TrlSocialAudit(Base):
    """A social audit of the vending scheme, with each finding and what was done about it."""
    __tablename__ = "trl_social_audits"
    __table_args__ = (UniqueConstraint("tenant_id", "audit_no", name="uq_trl_social_audit"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    audit_no = Column(String(30), nullable=False)
    on_date = Column(Date, nullable=False)
    auditor = Column(String(200), nullable=False)
    vendors_heard = Column(Integer, nullable=False, default=0)
    findings_json = Column(Text, nullable=False, default="[]")  # [{text, action, doneOn}]
    created_by = Column(String(150), nullable=False)
