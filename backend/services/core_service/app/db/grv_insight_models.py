"""
Module 3 (GRV) tables for information, self-service and insight (SRS GRV-FR-025 to 030). They only add to the module: nothing in
grv_models.py changes. JSON is kept as text, dates as naive UTC, like the rest of the module.
"""
from sqlalchemy import Boolean, Column, DateTime, Index, String

from app.db.grv_models import _uuid, utcnow
from app.db.session import Base


class GrvStatusQuery(Base):
    """One "where does it stand" question answered live from a module (SRS GRV-FR-025): who asked, about which number, and whether
    it was found. Staff can look up other people's dues, so every look-up leaves a trace."""
    __tablename__ = "grv_status_queries"
    __table_args__ = (Index("ix_grv_status_query_asked", "tenant_id", "asked_by", "at"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(60), nullable=False)
    module_code = Column(String(10), nullable=True)
    found = Column(Boolean, nullable=False)
    channel = Column(String(20), nullable=False)  # PORTAL, WALK_IN, CALL_CENTRE, CHAT
    asked_by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)
