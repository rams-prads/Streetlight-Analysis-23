"""
Building Permissions, second part: requests to other departments (BPM-FR-006), money (009), the one shortfall, appeals and objections (010, 011),
the mortgage, completion notices and part certificates (009, 015, 016), and the labour cess sent on. Every row points at its application by number;
`bpm_applications` itself is unchanged.
"""
from sqlalchemy import Column, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.fee_mixins import MONEY, DayCloseMixin, LedgerMixin, ReceiptMixin, RefundMixin, RemittanceMixin, new_id
from app.db.session import Base


class BpmLedger(LedgerMixin, Base):
    __tablename__ = "bpm_ledger"


class BpmReceipt(ReceiptMixin, Base):
    __tablename__ = "bpm_receipts"


class BpmDayClose(DayCloseMixin, Base):
    __tablename__ = "bpm_day_closes"


class BpmRemittance(RemittanceMixin, Base):
    __tablename__ = "bpm_remittances"


class BpmRefund(RefundMixin, Base):
    __tablename__ = "bpm_refunds"


class BpmNocRequest(Base):
    """One question to one department. All of an application's are asked on the same day; a refused one may be asked again as a new row."""
    __tablename__ = "bpm_noc_requests"
    __table_args__ = (Index("ix_bpm_noc_app", "tenant_id", "app_no"), Index("ix_bpm_noc_state", "tenant_id", "state", "due_at"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    code = Column(String(30), nullable=False)
    name = Column(String(200), nullable=False)
    authority = Column(String(200), nullable=False)
    phase = Column(String(12), nullable=False, default="PERMIT")  # PERMIT, OCCUPANCY
    completion_id = Column(String(36), nullable=True, index=True)
    asked_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED")  # ASKED, RECEIVED, REFUSED, DEEMED
    reminders = Column(Integer, nullable=False, default=0)
    reminded_at = Column(DateTime, nullable=True)
    answered_at = Column(DateTime, nullable=True)
    ref = Column(String(80), nullable=True)
    remark = Column(Text, nullable=True)
    link_no = Column(String(40), nullable=True, index=True)  # the Fire NOC application opened for it


class BpmShortfall(Base):
    """What is missing, asked once. The clock stands still until the applicant replies."""
    __tablename__ = "bpm_shortfalls"
    __table_args__ = (Index("ix_bpm_shortfall_app", "tenant_id", "app_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    items_json = Column(Text, nullable=False)  # [{text, answer, papers}]
    raised_by = Column(String(150), nullable=False)
    raised_at = Column(DateTime, nullable=False)
    reply_by = Column(DateTime, nullable=False)
    replied_at = Column(DateTime, nullable=True)
    replied_by = Column(String(150), nullable=True)
    state = Column(String(10), nullable=False, default="OPEN")  # OPEN, REPLIED, CLOSED


class BpmAppeal(Base):
    """An appeal against a rejection or a revoked permit, decided by someone other than whoever decided first."""
    __tablename__ = "bpm_appeals"
    __table_args__ = (UniqueConstraint("tenant_id", "appeal_no", name="uq_bpm_appeal_no"), Index("ix_bpm_appeal_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    appeal_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=False)
    against = Column(String(10), nullable=False)  # REJECTED, REVOKED
    against_by = Column(String(150), nullable=True)
    against_at = Column(DateTime, nullable=False)
    grounds = Column(Text, nullable=False)
    papers_json = Column(Text, nullable=False, default="[]")
    filed_by = Column(String(150), nullable=False)
    filed_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=False)
    state = Column(String(10), nullable=False, default="FILED", index=True)  # FILED, ALLOWED, DISMISSED
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision = Column(Text, nullable=True)


class BpmObjection(Base):
    """What a neighbour says about a permit given on the owner's own word, while it is on the public list."""
    __tablename__ = "bpm_objections"
    __table_args__ = (UniqueConstraint("tenant_id", "objection_no", name="uq_bpm_objection_no"), Index("ix_bpm_objection_app", "tenant_id", "app_no"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    objection_no = Column(String(40), nullable=False)
    app_no = Column(String(40), nullable=False)
    name = Column(String(150), nullable=False)
    mobile = Column(String(15), nullable=False)
    text = Column(Text, nullable=False)
    filed_at = Column(DateTime, nullable=False)
    state = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, SET_ASIDE, UPHELD
    answer = Column(Text, nullable=True)
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)


class BpmMortgage(Base):
    """The part of the building mortgaged to the city until its occupancy certificate (10% in Telangana)."""
    __tablename__ = "bpm_mortgages"
    __table_args__ = (UniqueConstraint("tenant_id", "app_no", name="uq_bpm_mortgage_app"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    needed_sqm = Column(Float, nullable=False)
    area_sqm = Column(Float, nullable=False)
    where_text = Column(String(200), nullable=False)
    deed_no = Column(String(60), nullable=False)
    deed_date = Column(Date, nullable=False)
    office = Column(String(150), nullable=False)
    paper = Column(String(60), nullable=True)
    state = Column(String(12), nullable=False, default="GIVEN")  # GIVEN, REGISTERED, SENT_BACK, RELEASED
    given_by = Column(String(150), nullable=False)
    given_at = Column(DateTime, default=utcnow, nullable=False)
    checked_by = Column(String(150), nullable=True)
    checked_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)
    released_at = Column(DateTime, nullable=True)
    release_no = Column(String(40), nullable=True)


class BpmCompletion(Base):
    """A completion notice for the whole building or a finished part of it, its inspection, and the certificate it ends in."""
    __tablename__ = "bpm_completions"
    __table_args__ = (Index("ix_bpm_completion_app", "tenant_id", "app_no"), UniqueConstraint("tenant_id", "certificate_no", name="uq_bpm_completion_cert"))

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    app_no = Column(String(40), nullable=False)
    kind = Column(String(8), nullable=False)  # FULL, PART
    part_name = Column(String(150), nullable=True)
    units_json = Column(Text, nullable=False)   # [{floorNo, name, use, areaSqm}]
    papers_json = Column(Text, nullable=False)  # [{code, by, ref, on, file}]
    declared_sqm = Column(Float, nullable=False)
    height_m = Column(Float, nullable=False)
    notice_by = Column(String(150), nullable=False)
    notice_at = Column(DateTime, nullable=False)
    due_at = Column(DateTime, nullable=False)
    state = Column(String(8), nullable=False, default="NOTICE", index=True)  # NOTICE, FIX, READY, ISSUED
    inspected_by = Column(String(150), nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    measured_json = Column(Text, nullable=True)   # {builtUpSqm, heightM, front, rear, side}
    checks_json = Column(Text, nullable=True)     # code -> true / false
    photos_json = Column(Text, nullable=False, default="[]")
    deviations_json = Column(Text, nullable=False, default="[]")  # [{code, en, approved, measured, pct, state, charge}]
    charge = Column(MONEY, nullable=False, default=0)
    remark = Column(Text, nullable=True)
    conditions = Column(Text, nullable=True)      # what people living in a finished part must be kept safe from
    planning_case = Column(String(40), nullable=True)
    certificate_no = Column(String(40), nullable=True)
    verify_code = Column(String(20), nullable=True, index=True)
    issued_by = Column(String(150), nullable=True)
    issued_at = Column(DateTime, nullable=True)


class BpmCessRemit(Base):
    """Labour cess collected with permits, handed to Finance to pay to the welfare board."""
    __tablename__ = "bpm_cess_remits"
    __table_args__ = (UniqueConstraint("tenant_id", "remit_no", name="uq_bpm_cess_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    tenant_id = Column(String(50), nullable=False)
    remit_no = Column(String(40), nullable=False)
    upto = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    permits = Column(Integer, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class BpmCessItem(Base):
    """Which application's cess went in which remittance: never twice."""
    __tablename__ = "bpm_cess_items"

    tenant_id = Column(String(50), primary_key=True)
    app_no = Column(String(40), primary_key=True)
    remit_id = Column(String(36), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)


class BpmFile(Base):
    """Who sent a file, and for which application, so only the right people open it."""
    __tablename__ = "bpm_files"

    ref = Column(String(60), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    app_no = Column(String(40), nullable=False, index=True)
    name = Column(String(200), nullable=True)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)
