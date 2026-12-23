"""
Module 1 (PTX): show-cause notices with their hearings, disputed amounts, setbacks and road-widening surrenders
(SRS PTX-FR-008, 013, 014, 026, 027).

A show-cause notice is always a row in `ptx_notices` (type SHOW_CAUSE), so it is printed, served in the field and checked by
its QR code like any other notice; the row here holds what is alleged, the reply, the hearing and the order. Until Legal Case
Management exists (Phase 4) disputes are tracked here, one row per objection, petition, appeal or court case, each holding its
disputed amount out of recovery while it is open. Every table is new; none of the module's earlier tables changed.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.db.ptx_models import AREA, MONEY, _uuid, utcnow
from app.db.session import Base


class PtxShowCause(Base):
    """
    `purpose`: UNDER_DECLARATION (self-assessment), BACK_ASSESSMENT, SETBACK_PENALTY or RECOVERY (before a warrant, attachment or
    sealing; `stage` says which). `status`: DRAFT (found by the system, not sent yet), ISSUED, REPLIED, HEARING (date fixed),
    HEARD, DECIDED or CANCELLED. `outcome`: CONFIRMED, REDUCED or DROPPED.
    """
    __tablename__ = "ptx_show_causes"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_ptx_show_cause_no"),
                      Index("ix_ptx_show_cause_ref", "tenant_id", "purpose", "ref_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    case_no = Column(String(40), nullable=False)
    purpose = Column(String(20), nullable=False, index=True)
    stage = Column(String(30), nullable=True)  # the recovery step it is for
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    ref_id = Column(String(36), nullable=True)  # the application or recovery case it belongs to
    ref_no = Column(String(40), nullable=True)
    grounds = Column(Text, nullable=False)
    proposed_text = Column(Text, nullable=False)  # what will happen if the owner has no good answer
    proposed_amount = Column(MONEY, nullable=True)
    facts_json = Column(Text, nullable=False, default="{}")
    status = Column(String(12), nullable=False, default="DRAFT", index=True)
    reply_days = Column(Integer, nullable=False, default=15)
    notice_id = Column(String(36), nullable=True, index=True)
    issued_by = Column(String(150), nullable=True)
    issued_at = Column(DateTime, nullable=True)
    reply_text = Column(Text, nullable=True)
    reply_documents_json = Column(Text, nullable=False, default="[]")
    replied_by = Column(String(150), nullable=True)
    replied_at = Column(DateTime, nullable=True)
    hearing_at = Column(DateTime, nullable=True)
    hearing_place = Column(String(200), nullable=True)
    attended = Column(Boolean, nullable=True)
    hearing_note = Column(Text, nullable=True)
    heard_at = Column(DateTime, nullable=True)
    outcome = Column(String(12), nullable=True)
    order_no = Column(String(40), nullable=True)
    order_text = Column(Text, nullable=True)
    final_amount = Column(MONEY, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    applies_from = Column(Date, nullable=True)  # setback penalty: charged from
    ended_on = Column(Date, nullable=True)  # setback penalty: the building was regularised
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class PtxDispute(Base):
    """
    `kind`: OBJECTION, REVISION_PETITION, APPEAL or COURT_CASE. `held_amount` stays payable but is kept out of recovery while the
    dispute is open; a stay (`stay_order_no`, until `stay_until` or further orders) stops recovery on the property altogether.
    """
    __tablename__ = "ptx_disputes"
    __table_args__ = (UniqueConstraint("tenant_id", "dispute_no", name="uq_ptx_dispute_no"),
                      Index("ix_ptx_dispute_ref", "tenant_id", "kind", "ref_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    dispute_no = Column(String(40), nullable=False)
    kind = Column(String(20), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    ref_id = Column(String(36), nullable=True)  # application (objection) or petition
    ref_no = Column(String(40), nullable=True)
    application_id = Column(String(36), nullable=True, index=True)  # whose assessment is in dispute
    subject = Column(Text, nullable=False)
    authority = Column(String(160), nullable=False)
    external_no = Column(String(80), nullable=True)  # the court's or tribunal's number
    held_amount = Column(MONEY, nullable=False, default=0)
    held_note = Column(Text, nullable=True)
    stay_order_no = Column(String(80), nullable=True)
    stay_from = Column(Date, nullable=True)
    stay_until = Column(Date, nullable=True)  # empty = until further orders
    stay_lifted_on = Column(Date, nullable=True)
    next_hearing_on = Column(Date, nullable=True, index=True)
    status = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, CLOSED
    outcome = Column(String(20), nullable=True)  # ALLOWED, PARTLY_ALLOWED, REJECTED, SETTLED, WITHDRAWN
    order_no = Column(String(80), nullable=True)
    order_note = Column(Text, nullable=True)
    opened_by = Column(String(150), nullable=False)
    opened_at = Column(DateTime, default=utcnow, nullable=False)
    closed_by = Column(String(150), nullable=True)
    closed_at = Column(DateTime, nullable=True)


class PtxPlanningReferral(Base):
    """A setback shortfall referred to Town Planning. Paying the penalty never regularises the building; the answer is recorded here."""
    __tablename__ = "ptx_planning_referrals"
    __table_args__ = (UniqueConstraint("tenant_id", "referral_no", name="uq_ptx_planning_referral_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    referral_no = Column(String(40), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    approved_ft = Column(Float, nullable=False)
    measured_ft = Column(Float, nullable=False)
    note = Column(Text, nullable=False)
    status = Column(String(12), nullable=False, default="SENT", index=True)  # SENT, ANSWERED
    answer = Column(String(20), nullable=True)  # REGULARISED, TO_BE_REMOVED, NO_DEVIATION
    answer_ref = Column(String(80), nullable=True)
    answer_note = Column(Text, nullable=True)
    sent_by = Column(String(150), nullable=False)
    sent_at = Column(DateTime, default=utcnow, nullable=False)
    answered_by = Column(String(150), nullable=True)
    answered_at = Column(DateTime, nullable=True)


class PtxSurrender(Base):
    """Land given up for road widening: the site area is reduced from that day and what the owner got for it is recorded."""
    __tablename__ = "ptx_surrenders"
    __table_args__ = (UniqueConstraint("tenant_id", "surrender_no", name="uq_ptx_surrender_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    surrender_no = Column(String(40), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    road_name = Column(String(150), nullable=False)
    area_sqyd = Column(AREA, nullable=False)
    site_before_sqyd = Column(AREA, nullable=False)
    site_after_sqyd = Column(AREA, nullable=False)
    surrendered_on = Column(Date, nullable=False)
    compensation = Column(String(20), nullable=False)  # TDR, CASH, SETBACK_RELAXATION, NONE
    reference_no = Column(String(80), nullable=True)  # TDR certificate or award
    documents_json = Column(Text, nullable=False, default="[]")
    assessment_no = Column(String(40), nullable=True)  # the new assessment, when the tax depends on the site area
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


__all__ = ["PtxShowCause", "PtxDispute", "PtxPlanningReferral", "PtxSurrender"]
