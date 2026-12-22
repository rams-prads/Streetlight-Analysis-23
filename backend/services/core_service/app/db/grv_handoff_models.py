"""
Complaints handed to the module that owns the work (SRS GRV-FR-011 and 014, WTR-FR-028, PTX-FR-031). In a file of its own, so
grv_models.py does not change.
"""
from sqlalchemy import Boolean, Column, DateTime, Index, String, Text, UniqueConstraint

from app.db.grv_models import _uuid, utcnow
from app.db.session import Base


class GrvHandoffRule(Base):
    """Which list of which module takes a kind of complaint. Empty sub-category: every one without a rule of its own."""
    __tablename__ = "grv_handoff_rules"
    __table_args__ = (UniqueConstraint("tenant_id", "category_code", "subcategory_code", name="uq_grv_handoff_rule"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    category_code = Column(String(40), nullable=False)
    subcategory_code = Column(String(40), nullable=False, default="")
    module_code = Column(String(20), nullable=False)
    work_code = Column(String(40), nullable=False)  # the module's own code: a Water call type, a Property Tax complaint category
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class GrvHandoff(Base):
    """One complaint's link to the record another module works on. A complaint has at most one."""
    __tablename__ = "grv_handoffs"
    __table_args__ = (UniqueConstraint("ticket_id", name="uq_grv_handoff"), Index("ix_grv_handoff_ref", "tenant_id", "module_code", "module_ref"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_id = Column(String(36), nullable=False)
    module_code = Column(String(20), nullable=False)
    work_code = Column(String(40), nullable=False)
    module_ref = Column(String(40), nullable=True)  # the module's own number, once it has one
    subject_no = Column(String(60), nullable=True)  # the property or consumer number the person gave
    status = Column(String(15), nullable=False)  # NEEDS_NUMBER, WITH_MODULE, DONE, RETURNED, WITHDRAWN
    note = Column(Text, nullable=True)
    incident_no = Column(String(40), nullable=True)  # part of a known problem in the area
    handed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
