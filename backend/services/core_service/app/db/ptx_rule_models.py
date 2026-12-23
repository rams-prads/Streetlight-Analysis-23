"""
Module 1 (PTX): concessions with an end date, rainwater harvesting certificates, the language a citizen wants, year-wise figures loaded
from the state platform and the ward-wise check before cut-over (SRS PTX-FR-003, 015, 022, 037). New tables only.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.db.ptx_models import MONEY, _uuid, utcnow
from app.db.session import Base


class PtxConcession(Base):
    """
    `kind`: EXEMPTION (validity of the exemption on the property, whose percent comes from the notified list), CONCESSION or SCHEME
    (a benefit from Government Schemes, `scheme_ref`). Counted for every billing period that starts from `applies_from` up to
    `valid_to`. `status`: ACTIVE, EXPIRED or ENDED.
    """
    __tablename__ = "ptx_concessions"
    __table_args__ = (UniqueConstraint("tenant_id", "concession_no", name="uq_ptx_concession_no"),
                      Index("ix_ptx_concession_property", "tenant_id", "property_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    concession_no = Column(String(40), nullable=False)
    kind = Column(String(12), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    code = Column(String(40), nullable=True)
    name = Column(String(160), nullable=False)
    percent = Column(Float, nullable=False, default=0)
    valid_from = Column(Date, nullable=False)
    applies_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=True)
    document_ref = Column(String(200), nullable=True)
    scheme_ref = Column(String(80), nullable=True)
    note = Column(Text, nullable=True)
    status = Column(String(10), nullable=False, default="ACTIVE", index=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    ended_by = Column(String(150), nullable=True)
    ended_at = Column(DateTime, nullable=True)
    end_reason = Column(Text, nullable=True)


class PtxRainwaterStatus(Base):
    """The rainwater harvesting certificate of a property: CERTIFIED (rebate) or MISSING (required, not there). One current row each."""
    __tablename__ = "ptx_rainwater_status"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    status = Column(String(10), nullable=False)
    certificate_no = Column(String(80), nullable=True)
    valid_to = Column(Date, nullable=True)
    source = Column(String(20), nullable=False, default="MANUAL")  # MANUAL or BPM
    note = Column(Text, nullable=True)
    applies_from = Column(Date, nullable=False)
    is_current = Column(Boolean, nullable=False, default=True)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class PtxContactPref(Base):
    """The language and channel a person asked for, by mobile number."""
    __tablename__ = "ptx_contact_prefs"
    __table_args__ = (UniqueConstraint("tenant_id", "mobile_number", name="uq_ptx_contact_pref"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    mobile_number = Column(String(15), nullable=False)
    language = Column(String(5), nullable=False)
    channel = Column(String(10), nullable=True)  # SMS or WHATSAPP; empty follows the message
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, nullable=False)


class PtxMessageLanguage(Base):
    """The language a message went out in, for the messages sent to someone with a preference."""
    __tablename__ = "ptx_message_languages"

    notification_id = Column(String(36), ForeignKey("ptx_notifications.id"), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    language = Column(String(5), nullable=False)


class PtxLegacyYear(Base):
    """Demand and collection of an earlier year, as loaded from the old system or the state platform."""
    __tablename__ = "ptx_legacy_years"
    __table_args__ = (UniqueConstraint("tenant_id", "property_id", "financial_year", name="uq_ptx_legacy_year"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    financial_year = Column(String(10), nullable=False)
    demand = Column(MONEY, nullable=False, default=0)
    collection = Column(MONEY, nullable=False, default=0)
    loaded_by = Column(String(150), nullable=False)
    loaded_at = Column(DateTime, default=utcnow, nullable=False)


class PtxCutoverCheck(Base):
    """Ward totals from the old system against what was loaded here; signed off before this system takes over (SRS PTX-FR-003)."""
    __tablename__ = "ptx_cutover_checks"
    __table_args__ = (UniqueConstraint("tenant_id", "check_no", name="uq_ptx_cutover_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    check_no = Column(String(40), nullable=False)
    source = Column(String(120), nullable=False)
    as_of = Column(Date, nullable=False)
    rows_json = Column(Text, nullable=False)
    differences = Column(Integer, nullable=False, default=0)
    status = Column(String(12), nullable=False, default="OPEN", index=True)  # OPEN or SIGNED_OFF
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    signed_by = Column(String(150), nullable=True)
    signed_at = Column(DateTime, nullable=True)
    sign_note = Column(Text, nullable=True)
