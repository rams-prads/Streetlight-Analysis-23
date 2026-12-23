"""
Sewerage and the parts of a connection the first register did not hold (SRS WTR-FR-003, 005 to 014, 017, 019 and 021): sewer service, bulk
connections and their units, temporary connections, changes that wait for the next billing period, new holders from Property Tax, road cuts,
meter ownership, concessions, extra lines on a bill, show-cause notices, special readings and one-time settlements.

All of these are new tables beside the connection, the meter and the bill, which stay as they are.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.session import Base
from app.db.water_models import MONEY, _uuid, utcnow

AREA = Numeric(12, 2)
KL = Numeric(14, 3)


def _conn(primary: bool = False, **more):
    return Column(String(36), ForeignKey("wtr_connections.id"), primary_key=primary, **({} if primary else {"nullable": False, "index": True, **more}))


# ---- Sewerage (WTR-FR-003) --------------------------------------------------------------------------------------

class WaterSewerScheme(Base):
    """A sewer network put into use. From `charge_from` every connection in its areas pays the sewer charge, joined to it or not."""
    __tablename__ = "wtr_sewer_schemes"
    __table_args__ = (UniqueConstraint("tenant_id", "scheme_no", name="uq_wtr_sewer_scheme"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    scheme_no = Column(String(40), nullable=False)
    name = Column(String(150), nullable=False)
    area_ids_json = Column(Text, nullable=False, default="[]")  # DMAs or pressure zones
    ward_ids_json = Column(Text, nullable=False, default="[]")
    commissioned_on = Column(Date, nullable=False)
    connect_by = Column(Date, nullable=False)  # joining is compulsory by this day
    charge_from = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterSewerService(Base):
    """The sewer side of a connection. `kind` SEWER_ONLY is a property with its own bore: it has a consumer number but takes no city water."""
    __tablename__ = "wtr_sewer_services"

    connection_id = _conn(primary=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(12), nullable=False, default="WITH_WATER")  # WITH_WATER, SEWER_ONLY
    state = Column(String(15), nullable=False)  # NOT_CONNECTED, CONNECTED
    charge_from = Column(Date, nullable=False)
    connected_on = Column(Date, nullable=True)
    scheme_id = Column(String(36), nullable=True, index=True)
    sewer_line_no = Column(String(30), nullable=True)
    plot_area_sqm = Column(AREA, nullable=True)
    development_charge = Column(MONEY, nullable=True)  # paid once
    application_no = Column(String(40), nullable=True)
    told_on = Column(Date, nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ---- Connections that belong together (WTR-FR-005, 008, 009) ----------------------------------------------------

class WaterRelated(Base):
    """A connection that hangs on another: UNIT of a bulk connection, PART of a property in commercial use, or an ADDITIONAL one."""
    __tablename__ = "wtr_related_connections"
    __table_args__ = (Index("ix_wtr_related_parent", "parent_id", "kind"),)

    connection_id = _conn(primary=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    parent_id = Column(String(36), ForeignKey("wtr_connections.id"), nullable=False)
    kind = Column(String(12), nullable=False)  # UNIT, PART, ADDITIONAL
    label = Column(String(80), nullable=True)
    area_sqft = Column(AREA, nullable=True)
    segment_no = Column(String(40), nullable=True)  # the Property Tax part-use record
    sub_meter_no = Column(String(60), nullable=True)
    opening_reading = Column(KL, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterBulkAccount(Base):
    """How a building's bulk connection is billed: one bill to the association, or shared over its units."""
    __tablename__ = "wtr_bulk_accounts"

    connection_id = _conn(primary=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    association = Column(String(150), nullable=False)
    contact_name = Column(String(150), nullable=True)
    contact_mobile = Column(String(15), nullable=True)
    bill_to = Column(String(12), nullable=False, default="ASSOCIATION")  # ASSOCIATION, UNITS
    split_by = Column(String(8), nullable=False, default="AREA")  # AREA, METER, EQUAL
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterUnitReading(Base):
    """A unit's sub-meter, read once a billing period."""
    __tablename__ = "wtr_unit_readings"
    __table_args__ = (UniqueConstraint("connection_id", "cycle", name="uq_wtr_unit_reading"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    connection_id = _conn()
    cycle = Column(String(7), nullable=False)
    value = Column(KL, nullable=False)
    consumption_kl = Column(KL, nullable=False)
    read_by = Column(String(150), nullable=False)
    read_at = Column(DateTime, default=utcnow, nullable=False)


class WaterTemporary(Base):
    """A connection for a building site or an event, with the day it ends (WTR-FR-006)."""
    __tablename__ = "wtr_temporary_connections"
    __table_args__ = (Index("ix_wtr_temporary_due", "tenant_id", "state", "valid_to"),)

    connection_id = _conn(primary=True)
    tenant_id = Column(String(50), nullable=False)
    purpose = Column(String(12), nullable=False)  # CONSTRUCTION, EVENT
    permit_no = Column(String(60), nullable=True)  # the building permission or the event's permission
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=False)
    state = Column(String(8), nullable=False, default="ACTIVE")  # ACTIVE, ENDED
    reminded_for = Column(Date, nullable=True)  # the end date the reminder was about
    extensions = Column(Integer, nullable=False, default=0)
    ended_at = Column(DateTime, nullable=True)
    end_reason = Column(Text, nullable=True)
    final_bill_no = Column(String(40), nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ---- Changes (WTR-FR-007 to 010) --------------------------------------------------------------------------------

class WaterPendingChange(Base):
    """An approved change of category or billing basis that starts with a billing period, so no bill mixes the two."""
    __tablename__ = "wtr_pending_changes"
    __table_args__ = (Index("ix_wtr_pending_change", "tenant_id", "state", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    connection_id = _conn()
    field = Column(String(20), nullable=False)  # category_code, is_metered
    old_value = Column(String(40), nullable=True)
    new_value = Column(String(40), nullable=False)
    effective_from = Column(Date, nullable=False)
    reference_no = Column(String(40), nullable=True)
    reason = Column(Text, nullable=True)
    state = Column(String(10), nullable=False, default="WAITING")  # WAITING, APPLIED, CANCELLED
    applied_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterHolderChange(Base):
    """A property changed hands in Property Tax, and what became of the water connection on it (I-06)."""
    __tablename__ = "wtr_holder_changes"
    __table_args__ = (UniqueConstraint("connection_id", "source_no", name="uq_wtr_holder_change"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    connection_id = _conn()
    source_no = Column(String(40), nullable=False)  # the mutation in Property Tax
    upin = Column(String(40), nullable=True)
    old_name = Column(String(200), nullable=True)
    new_name = Column(String(200), nullable=False)
    new_mobile = Column(String(15), nullable=True)
    fee = Column(MONEY, nullable=False, default=0)
    state = Column(String(10), nullable=False, default="WAITING")  # WAITING, DONE, REFUSED
    note = Column(Text, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterRoadCut(Base):
    """A road to be cut for a connection: permission, cutting, repair and the check of the repair (WTR-FR-010)."""
    __tablename__ = "wtr_road_cuts"
    __table_args__ = (UniqueConstraint("tenant_id", "cut_no", name="uq_wtr_road_cut"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    cut_no = Column(String(40), nullable=False)
    application_id = Column(String(36), nullable=True, index=True)
    application_no = Column(String(40), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    place = Column(Text, nullable=False)
    surface = Column(String(20), nullable=False, default="BLACK_TOP")
    length_m = Column(Numeric(8, 2), nullable=False)
    charge = Column(MONEY, nullable=False, default=0)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    state = Column(String(10), nullable=False, default="ASKED", index=True)  # ASKED, GRANTED, REFUSED, CUT, REPAIRED, PASSED
    permission_no = Column(String(60), nullable=True)
    valid_until = Column(Date, nullable=True)
    decision_note = Column(Text, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    cut_on = Column(Date, nullable=True)
    repair_due_on = Column(Date, nullable=True)
    repaired_on = Column(Date, nullable=True)
    repaired_by = Column(String(150), nullable=True)
    repair_photo = Column(String(200), nullable=True)
    check_note = Column(Text, nullable=True)
    checked_by = Column(String(150), nullable=True)
    checked_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ---- Meters, concessions and the bill (WTR-FR-011 to 014) -------------------------------------------------------

class WaterMeterInfo(Base):
    """Whose a meter is, its accuracy class and its warranty. A meter without a row is the city's."""
    __tablename__ = "wtr_meter_info"

    meter_id = Column(String(36), ForeignKey("wtr_meters.id"), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    owner = Column(String(8), nullable=False, default="CITY")  # CITY, PRIVATE
    accuracy_class = Column(String(10), nullable=True)
    warranty_until = Column(Date, nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterConcession(Base):
    """A lower water charge for a household below the poverty line."""
    __tablename__ = "wtr_concessions"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    connection_id = _conn()
    kind = Column(String(20), nullable=False, default="BPL")
    card_no = Column(String(40), nullable=False)
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=True)
    document_ref = Column(String(200), nullable=True)
    ended_reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterBillLine(Base):
    """A line on a bill beside water, fixed charge and cess: sewer charge, meter rent, or a concession (negative)."""
    __tablename__ = "wtr_bill_lines"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bill_id = Column(String(36), ForeignKey("wtr_bills.id"), nullable=False, index=True)
    component = Column(String(30), nullable=False)
    label_en = Column(String(150), nullable=False)
    label_te = Column(String(200), nullable=False)
    amount = Column(MONEY, nullable=False)


class WaterSpecialReading(Base):
    """A reading somebody asked for outside the round, for a fee (WTR-FR-012)."""
    __tablename__ = "wtr_special_readings"
    __table_args__ = (UniqueConstraint("tenant_id", "request_no", name="uq_wtr_special_reading"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    request_no = Column(String(40), nullable=False)
    connection_id = _conn()
    ward_id = Column(String(36), nullable=True, index=True)
    reason = Column(Text, nullable=False)
    wanted_on = Column(Date, nullable=False)
    fee = Column(MONEY, nullable=False, default=0)
    state = Column(String(10), nullable=False, default="ASKED")  # ASKED, DONE, CANCELLED
    reading_id = Column(String(36), nullable=True)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ---- Fair hearing and settlement (WTR-FR-013, 019, 021) ---------------------------------------------------------

class WaterHearing(Base):
    """
    A show-cause notice and its hearing. `purpose` TAMPER: a penalty and a bill for the water not measured, charged only once decided.
    DISCONNECTION: the consumer answered a disconnection notice, so the supply stays on until somebody has heard them.
    """
    __tablename__ = "wtr_hearings"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_wtr_hearing_no"), Index("ix_wtr_hearing_ref", "ref_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    case_no = Column(String(40), nullable=False)
    purpose = Column(String(15), nullable=False)  # TAMPER, DISCONNECTION
    connection_id = _conn()
    ward_id = Column(String(36), nullable=True, index=True)
    ref_id = Column(String(36), nullable=True)  # the disconnection notice, or the meter
    ref_no = Column(String(60), nullable=True)
    grounds = Column(Text, nullable=False)
    photo_ref = Column(String(200), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    penalty = Column(MONEY, nullable=False, default=0)
    assessed_kl = Column(KL, nullable=True)
    assessed_charge = Column(MONEY, nullable=False, default=0)
    state = Column(String(10), nullable=False, default="DRAFT", index=True)  # DRAFT, ISSUED, REPLIED, HEARING, HEARD, DECIDED, CANCELLED
    issued_by = Column(String(150), nullable=True)
    issued_at = Column(DateTime, nullable=True)
    reply_by = Column(Date, nullable=True)
    reply_text = Column(Text, nullable=True)
    reply_documents_json = Column(Text, nullable=False, default="[]")
    replied_by = Column(String(150), nullable=True)
    replied_at = Column(DateTime, nullable=True)
    hearing_at = Column(DateTime, nullable=True)
    hearing_place = Column(String(200), nullable=True)
    attended = Column(Boolean, nullable=True)
    hearing_note = Column(Text, nullable=True)
    outcome = Column(String(12), nullable=True)  # CONFIRMED, REDUCED, DROPPED; for a disconnection CONFIRMED or TIME_GIVEN
    order_text = Column(Text, nullable=True)
    final_penalty = Column(MONEY, nullable=True)
    final_charge = Column(MONEY, nullable=True)
    time_until = Column(Date, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterSettlementScheme(Base):
    """A one-time settlement: pay everything else you owe between two dates, and part or all of the penalty is let off."""
    __tablename__ = "wtr_settlement_schemes"
    __table_args__ = (UniqueConstraint("tenant_id", "scheme_no", name="uq_wtr_settlement_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    scheme_no = Column(String(40), nullable=False)
    name = Column(String(150), nullable=False)
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=False)
    waive_percent = Column(Numeric(5, 2), nullable=False)
    categories_json = Column(Text, nullable=False, default="[]")  # empty: every category
    order_ref = Column(String(120), nullable=False)
    state = Column(String(10), nullable=False, default="PENDING")  # PENDING, APPROVED, REJECTED, STOPPED
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterSettlement(Base):
    """One connection settled under a scheme."""
    __tablename__ = "wtr_settlements"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    scheme_id = Column(String(36), ForeignKey("wtr_settlement_schemes.id"), nullable=False, index=True)
    connection_id = _conn()
    receipt_id = Column(String(36), ForeignKey("wtr_receipts.id"), nullable=False, unique=True)
    waived = Column(MONEY, nullable=False)
    paid = Column(MONEY, nullable=False)
    settled_at = Column(DateTime, default=utcnow, nullable=False)
