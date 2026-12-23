"""
Water's network and its day-to-day running (SRS WTR-FR-001, 022 to 027 and 034): pressure zones and district metered areas (DMAs),
the pipes, valves, bulk meters, sampling points and hydrants on them, supply times and shutdowns, the monthly water balance, network
faults, water samples, and the tanker and desludging service.

All of these are new tables. Where a connection sits on the network is kept beside the connection (wtr_connection_places), so the
connection register itself is unchanged.
"""
from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.session import Base
from app.db.water_models import MONEY, _uuid, utcnow

KL = Numeric(14, 3)


# ---- The network ------------------------------------------------------------------------------------------------

class WaterArea(Base):
    """A pressure zone, or a DMA inside one. The administrative zones and wards are the platform's; these follow the pipes."""
    __tablename__ = "wtr_areas"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_wtr_area_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # ZONE, DMA
    code = Column(String(30), nullable=False)
    name = Column(String(120), nullable=False)
    parent_id = Column(String(36), nullable=True, index=True)  # a DMA's pressure zone
    ward_ids_json = Column(Text, nullable=False, default="[]")  # the wards it touches
    boundary = Column(JSON, nullable=True)  # GeoJSON Polygon, WGS84
    is_approximate = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterConnectionPlace(Base):
    """Which pressure zone and DMA a connection is on, and whether it serves one unit or a whole building."""
    __tablename__ = "wtr_connection_places"

    connection_id = Column(String(36), ForeignKey("wtr_connections.id"), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    zone_id = Column(String(36), nullable=True, index=True)
    dma_id = Column(String(36), nullable=True, index=True)
    how = Column(String(10), nullable=False)  # MAP (inside the outline), WARD (the only DMA of its ward), STAFF, NONE
    serves = Column(String(10), nullable=False, default="UNIT")  # UNIT, BUILDING
    building_name = Column(String(150), nullable=True)
    # what it was worked out from; when the connection moves, it is worked out again
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    ward_id = Column(String(36), nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterAsset(Base):
    """Something on the network: a pipe, valve, bulk meter, sampling point, fire hydrant, reservoir, filling point or treatment plant."""
    __tablename__ = "wtr_assets"
    __table_args__ = (UniqueConstraint("tenant_id", "asset_no", name="uq_wtr_asset_no"), Index("ix_wtr_asset_kind", "tenant_id", "kind"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    asset_no = Column(String(40), nullable=False)
    kind = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    zone_id = Column(String(36), nullable=True, index=True)
    dma_id = Column(String(36), nullable=True, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    line = Column(JSON, nullable=True)  # a pipe's GeoJSON LineString
    size_mm = Column(Integer, nullable=True)
    material = Column(String(40), nullable=True)
    laid_year = Column(Integer, nullable=True)
    status = Column(String(15), nullable=False, default="WORKING", index=True)  # WORKING, NOT_WORKING, RETIRED
    status_note = Column(Text, nullable=True)
    checked_on = Column(Date, nullable=True)
    checked_by = Column(String(150), nullable=True)
    into_area_id = Column(String(36), nullable=True, index=True)  # a bulk meter: the area the water goes into
    from_area_id = Column(String(36), nullable=True, index=True)  # and the area it leaves, when it comes from another area
    sample_every_days = Column(Integer, nullable=True)  # a sampling point
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ---- Supply -----------------------------------------------------------------------------------------------------

class WaterSupplyTime(Base):
    """When an area gets water. Publishing a new timetable for an area ends the one before it."""
    __tablename__ = "wtr_supply_times"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    area_id = Column(String(36), ForeignKey("wtr_areas.id"), nullable=False, index=True)
    rows_json = Column(Text, nullable=False)  # [{"weekdays": [0..6], "from": "05:30", "to": "07:00"}], local time
    note = Column(String(300), nullable=True)
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=True)  # the last day it held
    told = Column(Integer, nullable=False, default=0)
    published_by = Column(String(150), nullable=False)
    published_at = Column(DateTime, default=utcnow, nullable=False)


class WaterShutdown(Base):
    """A planned stop of supply: the people of the areas are told before it, and when it is changed, called off or over."""
    __tablename__ = "wtr_shutdowns"
    __table_args__ = (UniqueConstraint("tenant_id", "shutdown_no", name="uq_wtr_shutdown_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    shutdown_no = Column(String(40), nullable=False)
    area_ids_json = Column(Text, nullable=False)
    ward_ids_json = Column(Text, nullable=False, default="[]")
    starts_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=False)
    reason = Column(String(300), nullable=False)
    short_notice = Column(String(300), nullable=True)  # why people were told later than the rule says
    status = Column(String(12), nullable=False, default="PLANNED", index=True)  # PLANNED, OVER, CANCELLED
    told = Column(Integer, nullable=False, default=0)
    changes_json = Column(Text, nullable=False, default="[]")
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    closed_by = Column(String(150), nullable=True)
    closed_at = Column(DateTime, nullable=True)


# ---- Water losses -----------------------------------------------------------------------------------------------

class WaterInflow(Base):
    """One day's flow through a bulk meter, typed in or sent by SCADA (E-19)."""
    __tablename__ = "wtr_inflows"
    __table_args__ = (UniqueConstraint("asset_id", "day", name="uq_wtr_inflow_day"), Index("ix_wtr_inflow_day", "tenant_id", "day"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    asset_id = Column(String(36), ForeignKey("wtr_assets.id"), nullable=False, index=True)
    day = Column(Date, nullable=False)
    kl = Column(KL, nullable=False)
    source = Column(String(10), nullable=False)  # METER, SCADA
    by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class WaterUnbilled(Base):
    """Water used with permission and not billed: flushing, fire fighting, public taps."""
    __tablename__ = "wtr_unbilled"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    area_id = Column(String(36), ForeignKey("wtr_areas.id"), nullable=False, index=True)
    month = Column(String(7), nullable=False, index=True)
    use = Column(String(20), nullable=False)
    kl = Column(KL, nullable=False)
    note = Column(String(300), nullable=True)
    by = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class WaterBalance(Base):
    """The month's water balance of one DMA or pressure zone. Loss = inflow less everything billed or used with permission."""
    __tablename__ = "wtr_balances"
    __table_args__ = (UniqueConstraint("area_id", "month", name="uq_wtr_balance"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    area_id = Column(String(36), ForeignKey("wtr_areas.id"), nullable=False)
    month = Column(String(7), nullable=False, index=True)
    inflow_kl = Column(KL, nullable=True)  # None: no bulk meter was read
    days_read = Column(Integer, nullable=False, default=0)
    days = Column(Integer, nullable=False)
    metered_kl = Column(KL, nullable=False, default=0)
    unmetered_kl = Column(KL, nullable=False, default=0)
    unbilled_kl = Column(KL, nullable=False, default=0)
    loss_kl = Column(KL, nullable=True)
    loss_percent = Column(Numeric(6, 2), nullable=True)
    connections = Column(Integer, nullable=False, default=0)
    billed_connections = Column(Integer, nullable=False, default=0)
    computed_by = Column(String(150), nullable=False)
    computed_at = Column(DateTime, default=utcnow, nullable=False)


class WaterDrive(Base):
    """A search for leaks and illegal connections in one DMA, usually because its losses are high (W24)."""
    __tablename__ = "wtr_drives"
    __table_args__ = (UniqueConstraint("tenant_id", "drive_no", name="uq_wtr_drive_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    drive_no = Column(String(40), nullable=False)
    area_id = Column(String(36), ForeignKey("wtr_areas.id"), nullable=False, index=True)
    month = Column(String(7), nullable=True)  # the balance that led to it
    loss_percent = Column(Numeric(6, 2), nullable=True)
    crew_id = Column(String(36), nullable=True)
    due_on = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    status = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, DONE
    findings = Column(Text, nullable=True)
    started_by = Column(String(150), nullable=False)
    started_at = Column(DateTime, default=utcnow, nullable=False)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)


class WaterFault(Base):
    """
    A leak, burst or illegal connection marked on the network. The repair is a call-for-service job (complaint_id) and an illegal
    connection is a case (illegal_case_id): this record only says where on the network it is and what led to it.
    """
    __tablename__ = "wtr_faults"
    __table_args__ = (UniqueConstraint("tenant_id", "fault_no", name="uq_wtr_fault_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    fault_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)  # LEAK, BURST, ILLEGAL
    found_by = Column(String(12), nullable=False)  # SURVEY, COMPLAINT, DRIVE
    pipe_id = Column(String(36), nullable=True, index=True)
    dma_id = Column(String(36), nullable=True, index=True)
    zone_id = Column(String(36), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    pipe_distance_m = Column(Float, nullable=True)
    drive_id = Column(String(36), nullable=True, index=True)
    complaint_id = Column(String(36), nullable=True, index=True)
    illegal_case_id = Column(String(36), nullable=True, index=True)
    logged_by = Column(String(150), nullable=False)
    logged_at = Column(DateTime, default=utcnow, nullable=False)


# ---- Water quality ---------------------------------------------------------------------------------------------

class WaterSample(Base):
    """One sample from a sampling point. A result outside a limit fails it, and a failed sample opens an area incident."""
    __tablename__ = "wtr_samples"
    __table_args__ = (UniqueConstraint("tenant_id", "sample_no", name="uq_wtr_sample_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    sample_no = Column(String(40), nullable=False)
    point_id = Column(String(36), ForeignKey("wtr_assets.id"), nullable=False, index=True)
    reason = Column(String(12), nullable=False)  # ROUTINE, COMPLAINT, RETEST
    complaint_no = Column(String(40), nullable=True)
    retest_of_id = Column(String(36), nullable=True, index=True)
    taken_at = Column(DateTime, nullable=False)
    taken_by = Column(String(150), nullable=False)
    note = Column(Text, nullable=True)
    status = Column(String(10), nullable=False, default="AT_LAB", index=True)  # AT_LAB, PASSED, FAILED
    lab = Column(String(150), nullable=True)
    results_json = Column(Text, nullable=False, default="[]")  # [{code, name, value, unit, low, high, ok}]: the limits as they were
    report_ref = Column(String(80), nullable=True)
    result_by = Column(String(150), nullable=True)
    result_at = Column(DateTime, nullable=True)
    incident_no = Column(String(40), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ---- Incidents by supply area ----------------------------------------------------------------------------------

class WaterIncidentArea(Base):
    """The DMAs or pressure zones an incident is in. An incident with none covers its wards."""
    __tablename__ = "wtr_incident_areas"
    __table_args__ = (UniqueConstraint("incident_id", "area_id", name="uq_wtr_incident_area"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    incident_id = Column(String(36), ForeignKey("wtr_incidents.id"), nullable=False, index=True)
    area_id = Column(String(36), ForeignKey("wtr_areas.id"), nullable=False)


# ---- Tankers, desludging and jetting ----------------------------------------------------------------------------

class WaterOperator(Base):
    """A licensed tanker or desludging operator."""
    __tablename__ = "wtr_operators"
    __table_args__ = (UniqueConstraint("tenant_id", "licence_no", name="uq_wtr_operator_licence"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    licence_no = Column(String(60), nullable=False)
    licence_until = Column(Date, nullable=False)
    mobile = Column(String(15), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterVehicle(Base):
    __tablename__ = "wtr_vehicles"
    __table_args__ = (UniqueConstraint("tenant_id", "reg_no", name="uq_wtr_vehicle_reg"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    reg_no = Column(String(20), nullable=False)
    service = Column(String(12), nullable=False)  # TANKER, DESLUDGING, JETTING
    capacity_kl = Column(KL, nullable=True)
    operator_id = Column(String(36), nullable=True, index=True)  # None: the city's own
    driver_username = Column(String(150), nullable=True)
    tracker_id = Column(String(60), nullable=True, index=True)  # its GPS device (E-15)
    is_active = Column(Boolean, nullable=False, default=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    seen_at = Column(DateTime, nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class WaterBooking(Base):
    """One trip somebody asked for: a water tanker, a septic tank to empty, or a sewer line to jet."""
    __tablename__ = "wtr_bookings"
    __table_args__ = (UniqueConstraint("tenant_id", "booking_no", name="uq_wtr_booking_no"), Index("ix_wtr_booking_slot", "tenant_id", "service", "slot_date"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    booking_no = Column(String(40), nullable=False)
    service = Column(String(12), nullable=False)
    channel = Column(String(12), nullable=False)  # PORTAL, PHONE, COUNTER, CYCLE
    connection_id = Column(String(36), nullable=True, index=True)
    complaint_id = Column(String(36), nullable=True)  # the call that asked for it
    tank_id = Column(String(36), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    mobile = Column(String(15), nullable=False, index=True)
    address = Column(Text, nullable=False)
    ward_id = Column(String(36), nullable=False, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    category_code = Column(String(30), nullable=False)
    size_code = Column(String(20), nullable=False)
    size_kl = Column(KL, nullable=True)
    slot_date = Column(Date, nullable=False)
    slot_code = Column(String(20), nullable=False)
    slot_starts_at = Column(DateTime, nullable=False)
    slot_ends_at = Column(DateTime, nullable=False)
    charge = Column(MONEY, nullable=False)
    free_because = Column(String(200), nullable=True)
    incident_no = Column(String(40), nullable=True, index=True)
    status = Column(String(12), nullable=False, index=True)  # TO_PAY, BOOKED, SENT, ON_WAY, DONE, CANCELLED
    order_id = Column(String(40), nullable=True, index=True)  # the online payment
    receipt_no = Column(String(40), nullable=True)
    vehicle_id = Column(String(36), nullable=True, index=True)
    driver_username = Column(String(150), nullable=True, index=True)
    started_at = Column(DateTime, nullable=True)
    done_at = Column(DateTime, nullable=True)
    done_by = Column(String(150), nullable=True)
    done_kl = Column(KL, nullable=True)
    photo_ref = Column(String(80), nullable=True)
    done_latitude = Column(Float, nullable=True)
    done_longitude = Column(Float, nullable=True)
    done_distance_m = Column(Float, nullable=True)
    cancel_reason = Column(String(300), nullable=True)
    created_by = Column(String(150), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WaterVehiclePoint(Base):
    """Where a vehicle was during a trip."""
    __tablename__ = "wtr_vehicle_points"
    __table_args__ = (Index("ix_wtr_vehicle_point", "booking_id", "at"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    vehicle_id = Column(String(36), ForeignKey("wtr_vehicles.id"), nullable=False)
    booking_id = Column(String(36), nullable=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    source = Column(String(10), nullable=False)  # PHONE, TRACKER
    at = Column(DateTime, nullable=False)


class WaterManifest(Base):
    """What was taken from a septic tank and where it was emptied. A desludging trip is not finished without one."""
    __tablename__ = "wtr_manifests"
    __table_args__ = (UniqueConstraint("tenant_id", "manifest_no", name="uq_wtr_manifest_no"), UniqueConstraint("booking_id", name="uq_wtr_manifest_booking"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    manifest_no = Column(String(40), nullable=False)
    booking_id = Column(String(36), ForeignKey("wtr_bookings.id"), nullable=False)
    vehicle_reg_no = Column(String(20), nullable=False)
    operator_name = Column(String(150), nullable=True)
    collected_kl = Column(KL, nullable=False)
    collected_at = Column(DateTime, nullable=False)
    plant_id = Column(String(36), nullable=True)
    received_kl = Column(KL, nullable=True)
    received_at = Column(DateTime, nullable=True)
    received_by = Column(String(150), nullable=True)
    slip_no = Column(String(60), nullable=True)
    photo_ref = Column(String(80), nullable=True)
    distance_m = Column(Float, nullable=True)
    note = Column(Text, nullable=True)


class WaterSepticTank(Base):
    """A property's septic tank and when it is next to be emptied."""
    __tablename__ = "wtr_septic_tanks"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    connection_id = Column(String(36), nullable=True, index=True)
    upin = Column(String(50), nullable=True)
    name = Column(String(150), nullable=False)
    mobile = Column(String(15), nullable=False)
    address = Column(Text, nullable=False)
    ward_id = Column(String(36), nullable=False, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    category_code = Column(String(30), nullable=False)
    size_kl = Column(KL, nullable=True)
    every_months = Column(Integer, nullable=False)
    last_emptied_on = Column(Date, nullable=True)
    next_due_on = Column(Date, nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
