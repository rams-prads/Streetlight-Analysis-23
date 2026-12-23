"""
Module 1 (PTX): permanent parcel, building and unit numbers, builder projects, part-uses of a floor or roof, the road a plot stands on,
declared guest accommodation, online listings and occupancy certificates received (SRS PTX-FR-001, 002, 009, 034, 035, 036). New tables only.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.db.ptx_models import AREA, _uuid, utcnow
from app.db.session import Base


class PtxParcel(Base):
    """A plot of land: its ULPIN, or a provisional number until one is issued. A number is never given out twice, not even after the plot is closed."""
    __tablename__ = "ptx_parcels"
    __table_args__ = (UniqueConstraint("tenant_id", "parcel_no", name="uq_ptx_parcel_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    parcel_no = Column(String(40), nullable=False)
    is_provisional = Column(Boolean, nullable=False, default=True)
    ward_id = Column(String(36), nullable=True, index=True)
    status = Column(String(10), nullable=False, default="ACTIVE", index=True)  # ACTIVE or RETIRED
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    ulpin_set_by = Column(String(150), nullable=True)
    ulpin_set_at = Column(DateTime, nullable=True)
    ulpin_source = Column(String(200), nullable=True)


class PtxBuilding(Base):
    __tablename__ = "ptx_buildings"
    __table_args__ = (UniqueConstraint("parcel_id", "building_no", name="uq_ptx_building_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    parcel_id = Column(String(36), ForeignKey("ptx_parcels.id"), nullable=False, index=True)
    building_no = Column(Integer, nullable=False)
    name = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class PtxUnitId(Base):
    """The place of a property in parcel, building and unit, for example ULPIN-B01-U0003. Vacant land has only its parcel."""
    __tablename__ = "ptx_unit_ids"
    __table_args__ = (UniqueConstraint("property_id", name="uq_ptx_unit_property"), Index("ix_ptx_unit_code", "tenant_id", "code"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False)
    parcel_id = Column(String(36), ForeignKey("ptx_parcels.id"), nullable=False, index=True)
    building_id = Column(String(36), ForeignKey("ptx_buildings.id"), nullable=True, index=True)
    unit_no = Column(Integer, nullable=True)
    code = Column(String(60), nullable=False)
    land_share_sqyd = Column(AREA, nullable=True)  # undivided share of the land
    land_share_percent = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class PtxOldNumber(Base):
    """Every other number a property has been known by: kept for searching, never used again. `kind`: LEGACY, STATE, PROVISIONAL."""
    __tablename__ = "ptx_old_numbers"
    __table_args__ = (Index("ix_ptx_old_number", "tenant_id", "number"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)
    number = Column(String(80), nullable=False)
    note = Column(String(200), nullable=True)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class PtxBuilderProject(Base):
    """An apartment building taxed as one property in the builder's name until its flats are sold (SRS PTX-FR-009)."""
    __tablename__ = "ptx_builder_projects"
    __table_args__ = (UniqueConstraint("tenant_id", "project_no", name="uq_ptx_builder_project"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    project_no = Column(String(40), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    share_rule = Column(String(12), nullable=False)  # BY_AREA or EQUAL
    land_sqyd = Column(AREA, nullable=False)
    common_sqft = Column(AREA, nullable=False, default=0)
    status = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN or CLOSED (all sold)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class PtxBuilderUnit(Base):
    __tablename__ = "ptx_builder_units"
    __table_args__ = (UniqueConstraint("project_id", "unit_no", name="uq_ptx_builder_unit"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    project_id = Column(String(36), ForeignKey("ptx_builder_projects.id"), nullable=False, index=True)
    unit_no = Column(String(30), nullable=False)
    floor_no = Column(Integer, nullable=False)
    usage_code = Column(String(40), nullable=False)
    construction_code = Column(String(40), nullable=False)
    builtup_sqft = Column(AREA, nullable=False)
    common_share_sqft = Column(AREA, nullable=False, default=0)
    land_share_sqyd = Column(AREA, nullable=False, default=0)
    share_percent = Column(Float, nullable=False)
    status = Column(String(10), nullable=False, default="UNSOLD")  # UNSOLD or SOLD
    property_id = Column(String(36), nullable=True, index=True)
    deed_no = Column(String(120), nullable=True)
    deed_date = Column(Date, nullable=True)
    sold_by = Column(String(150), nullable=True)
    sold_at = Column(DateTime, nullable=True)


class PtxSegment(Base):
    """
    Part of a floor or roof with its own use, occupant and dates, taxed at its own rate (SRS PTX-FR-034). While ACTIVE it is one PART or
    ROOFTOP row of the property's floors; `host_*` is the use its area goes back to when it ends.
    """
    __tablename__ = "ptx_segments"
    __table_args__ = (UniqueConstraint("tenant_id", "segment_no", name="uq_ptx_segment_no"), Index("ix_ptx_segment_property", "property_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    segment_no = Column(String(40), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    kind = Column(String(10), nullable=False)  # PART or ROOFTOP
    floor_no = Column(Integer, nullable=False)
    area_sqft = Column(AREA, nullable=False)
    usage_code = Column(String(40), nullable=False, default="")
    construction_code = Column(String(40), nullable=False, default="")
    rooftop_type = Column(String(40), nullable=True)
    is_accommodation = Column(Boolean, nullable=False, default=False)
    occupancy = Column(String(10), nullable=False, default="TENANT")
    host_usage = Column(String(40), nullable=True)
    host_occupancy = Column(String(10), nullable=True)
    occupant = Column(String(150), nullable=False)
    occupant_mobile = Column(String(15), nullable=True)
    licence_no = Column(String(40), nullable=True, index=True)
    start_on = Column(Date, nullable=False)
    end_on = Column(Date, nullable=True)
    status = Column(String(10), nullable=False, default="ACTIVE", index=True)  # ACTIVE or ENDED
    end_reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    ended_by = Column(String(150), nullable=True)
    ended_at = Column(DateTime, nullable=True)


class PtxRoadFact(Base):
    """
    The road a plot stands on (SRS PTX-FR-035). `state`: IN_USE (the tax follows it from `applies_from`), PROPOSED (the map or an officer
    says something else than the register; revise the property to use it), REPLACED. `source`: MAP or OFFICER.
    """
    __tablename__ = "ptx_road_facts"
    __table_args__ = (Index("ix_ptx_road_property", "property_id", "state"), Index("ix_ptx_road_state", "tenant_id", "state"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    road_key = Column(String(120), nullable=True)
    road_name = Column(String(150), nullable=True)
    width_ft = Column(Float, nullable=True)
    road_class = Column(String(40), nullable=True)
    is_corner = Column(Boolean, nullable=False, default=False)
    second_road = Column(String(150), nullable=True)
    frontage_ft = Column(Float, nullable=True)
    main_road_m = Column(Float, nullable=True)
    is_approximate = Column(Boolean, nullable=False, default=False)
    source = Column(String(10), nullable=False, default="MAP")
    reason = Column(Text, nullable=True)
    photo = Column(Text, nullable=True)
    state = Column(String(10), nullable=False)
    applies_from = Column(Date, nullable=True)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class PtxAccommodation(Base):
    """An owner's declaration of paying-guest, hostel, homestay or short-term rental use (SRS PTX-FR-036). Accepted, it becomes a segment."""
    __tablename__ = "ptx_accommodations"
    __table_args__ = (UniqueConstraint("tenant_id", "declaration_no", name="uq_ptx_accommodation_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    declaration_no = Column(String(40), nullable=False)
    property_id = Column(String(36), ForeignKey("ptx_properties.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    kind = Column(String(20), nullable=False)
    rooms = Column(Integer, nullable=False)
    beds = Column(Integer, nullable=False)
    floor_no = Column(Integer, nullable=False)
    area_sqft = Column(AREA, nullable=False)
    started_on = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    status = Column(String(10), nullable=False, default="SUBMITTED", index=True)  # SUBMITTED, ACCEPTED, REJECTED, ENDED
    segment_id = Column(String(36), nullable=True)
    declared_by = Column(String(150), nullable=False)
    declared_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)


class PtxListing(Base):
    """A room or home offered on a booking site or found in a survey, compared with the declarations."""
    __tablename__ = "ptx_listings"
    __table_args__ = (UniqueConstraint("tenant_id", "platform", "listing_ref", name="uq_ptx_listing"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    platform = Column(String(60), nullable=False)
    listing_ref = Column(String(120), nullable=False)
    title = Column(String(200), nullable=False)
    rooms = Column(Integer, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    property_id = Column(String(36), nullable=True, index=True)
    status = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN or CLEARED
    note = Column(Text, nullable=True)
    recorded_by = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class PtxOccupancyIntake(Base):
    """An occupancy certificate issued by Building Permissions (SRS PTX-FR-002). `status`: WAITING, OPENED, NEEDS_DETAILS, CLOSED."""
    __tablename__ = "ptx_occupancy_intakes"
    __table_args__ = (UniqueConstraint("tenant_id", "oc_no", name="uq_ptx_oc_intake"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    oc_no = Column(String(40), nullable=False)
    permit_no = Column(String(40), nullable=True)
    project_name = Column(String(200), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    payload_json = Column(Text, nullable=False)
    status = Column(String(15), nullable=False, default="WAITING", index=True)
    message = Column(Text, nullable=True)
    property_id = Column(String(36), nullable=True)
    application_no = Column(String(40), nullable=True)
    received_at = Column(DateTime, default=utcnow, nullable=False)
    handled_by = Column(String(150), nullable=True)
    handled_at = Column(DateTime, nullable=True)
