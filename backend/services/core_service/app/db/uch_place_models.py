"""
Module 6 (UCH) - public places used for a time: bookings of parks, grounds and halls (SRS UCH-FR-017), parking on roads and lots (018), and
processions, pandals and other use of roads (019). What each of them owes is in uch_ledger under its own number (uch_models.py).
"""
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base
from app.db.uch_models import MONEY, _uuid


# ------------------------------------------------------------------------------------------------
# Parks, grounds and halls
# ------------------------------------------------------------------------------------------------

class UchSpace(Base):
    """
    A place people can book. `rates`: {purpose code: {"hour": "500.00", "day": "4000.00"}}; a purpose that is not there is not allowed.
    Kept here with its calendar until Parks (I-35) and Municipal Property hold them.
    """
    __tablename__ = "uch_spaces"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_uch_space_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    kind = Column(String(12), nullable=False)  # PARK, GROUND, THEATRE, HALL, OPEN
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    address = Column(Text, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    area_sqm = Column(Integer, nullable=False)
    capacity = Column(Integer, nullable=False)
    opens = Column(String(5), nullable=False, default="06:00")
    closes = Column(String(5), nullable=False, default="22:00")
    rates = Column(JSON, nullable=False)
    deposit = Column(MONEY, nullable=False, default=0)
    cleaning = Column(MONEY, nullable=False, default=0)
    group_month = Column(MONEY, nullable=False, default=0)  # a regular group's monthly pass; 0 where there is none
    conditions = Column(JSON, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class UchSpaceClosed(Base):
    """Days a space cannot be booked, for upkeep or the city's own use."""
    __tablename__ = "uch_space_closed"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    space_id = Column(String(36), ForeignKey("uch_spaces.id"), nullable=False, index=True)
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=False)
    reason = Column(String(200), nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchBooking(Base):
    """
    `state`: ASKED, CONFIRMED (to be paid by `pay_by`), BOOKED, REFUSED, CANCELLED, CLOSED (inspected, deposit settled). A regular group's pass is a
    booking with `weekdays` and `pass_month`: it holds the same hours on those days of the month.
    """
    __tablename__ = "uch_bookings"
    __table_args__ = (UniqueConstraint("tenant_id", "booking_no", name="uq_uch_booking_no"), Index("ix_uch_booking_when", "space_id", "starts_at", "ends_at"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    booking_no = Column(String(40), nullable=False)
    space_id = Column(String(36), ForeignKey("uch_spaces.id"), nullable=False)
    ward_id = Column(String(36), nullable=False, index=True)
    purpose = Column(String(20), nullable=False)
    title = Column(String(200), nullable=False)
    organiser = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=False)
    username = Column(String(150), nullable=True, index=True)
    guests = Column(Integer, nullable=False)
    share_percent = Column(Integer, nullable=False, default=100)  # the part of the space asked for
    starts_at = Column(DateTime, nullable=False)  # city time, as the calendar shows it
    ends_at = Column(DateTime, nullable=False)
    weekdays = Column(String(20), nullable=True)   # "1,3,5" (Monday is 1), for a group's pass
    pass_month = Column(String(7), nullable=True, index=True)
    charge = Column(MONEY, nullable=False)
    cleaning = Column(MONEY, nullable=False, default=0)
    gst = Column(MONEY, nullable=False, default=0)
    deposit = Column(MONEY, nullable=False, default=0)
    police_no = Column(String(80), nullable=True)
    needs_police = Column(Boolean, nullable=False, default=False)
    conditions = Column(JSON, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)
    decide_by = Column(Date, nullable=False)
    pay_by = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    note = Column(Text, nullable=True)
    inspected_by = Column(String(150), nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    inspection_note = Column(Text, nullable=True)
    damage = Column(MONEY, nullable=False, default=0)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Parking
# ------------------------------------------------------------------------------------------------

class UchParkPlace(Base):
    """
    Bays along a road, a lot, a building or open ground used for parking, drawn on the map. `run_by`: CITY or CONTRACTOR (`share_percent` of the takings or
    `lease_month` a month is the city's, whichever the lease says). `residents_only_night` places give residents' permits.
    """
    __tablename__ = "uch_park_places"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_uch_park_place"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    kind = Column(String(10), nullable=False)  # ROAD, LOT, BUILDING, GROUND
    zone_code = Column(String(10), nullable=False, index=True)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    road_no = Column(String(60), nullable=True)
    geometry = Column(JSON, nullable=False)  # a line along the road, or an outline
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    bays = Column(JSON, nullable=False)  # {"CAR": 20, "TWO": 40}
    opens = Column(String(5), nullable=False, default="08:00")
    closes = Column(String(5), nullable=False, default="22:00")
    residents = Column(Boolean, nullable=False, default=False)
    run_by = Column(String(10), nullable=False, default="CITY")
    contractor = Column(String(200), nullable=True)
    contractor_mobile = Column(String(15), nullable=True)
    contractor_username = Column(String(150), nullable=True, index=True)
    lease_no = Column(String(60), nullable=True)
    lease_to = Column(Date, nullable=True)
    lease_month = Column(MONEY, nullable=False, default=0)
    share_percent = Column(Numeric(5, 2), nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchParkRate(Base):
    """What a class of vehicle pays off the road in a zone, from a date. On the road it is this times the city's multiple."""
    __tablename__ = "uch_park_rates"
    __table_args__ = (Index("ix_uch_park_rate_find", "tenant_id", "zone_code", "vehicle_class", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    zone_code = Column(String(10), nullable=False)
    vehicle_class = Column(String(10), nullable=False)
    first_hour = Column(MONEY, nullable=False)
    next_hour = Column(MONEY, nullable=False)
    day = Column(MONEY, nullable=False)
    month = Column(MONEY, nullable=False)
    year = Column(MONEY, nullable=False)
    resident_month = Column(MONEY, nullable=False, default=0)
    effective_from = Column(Date, nullable=False)
    resolution_no = Column(String(80), nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchParkTicket(Base):
    """One vehicle's stay. Paid ahead on arrival for `hours`, and topped up when it leaves late. `state`: IN, OUT."""
    __tablename__ = "uch_park_tickets"
    __table_args__ = (UniqueConstraint("tenant_id", "ticket_no", name="uq_uch_park_ticket"), Index("ix_uch_ticket_in", "tenant_id", "place_id", "state"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ticket_no = Column(String(40), nullable=False)
    place_id = Column(String(36), ForeignKey("uch_park_places.id"), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    vehicle_no = Column(String(15), nullable=False, index=True)
    vehicle_class = Column(String(10), nullable=False)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    pass_no = Column(String(40), nullable=True)
    entered_at = Column(DateTime, nullable=False)
    paid_until = Column(DateTime, nullable=True)
    left_at = Column(DateTime, nullable=True)
    working = Column(String(240), nullable=True)
    charge = Column(MONEY, nullable=False, default=0)
    state = Column(String(5), nullable=False, default="IN")
    taken_by = Column(String(150), nullable=False)


class UchParkPass(Base):
    """`kind`: MONTH, YEAR or RESIDENT. A resident's permit needs a home in the place's ward. `state`: ASKED, TO_PAY, ACTIVE, REFUSED, CANCELLED."""
    __tablename__ = "uch_park_passes"
    __table_args__ = (UniqueConstraint("tenant_id", "pass_no", name="uq_uch_park_pass"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    pass_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)
    place_id = Column(String(36), ForeignKey("uch_park_places.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    vehicle_no = Column(String(15), nullable=False, index=True)
    vehicle_class = Column(String(10), nullable=False)
    holder = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=False)
    username = Column(String(150), nullable=True, index=True)
    upin = Column(String(30), nullable=True)
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    gst = Column(MONEY, nullable=False, default=0)
    state = Column(String(10), nullable=False, index=True)
    note = Column(Text, nullable=True)
    decided_by = Column(String(150), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchParkAction(Base):
    """A vehicle fined, clamped or towed. `state`: DUE, PAID, RELEASED (given back), REMOVED."""
    __tablename__ = "uch_park_actions"
    __table_args__ = (UniqueConstraint("tenant_id", "action_no", name="uq_uch_park_action"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    action_no = Column(String(40), nullable=False)
    kind = Column(String(6), nullable=False)  # FINE, CLAMP, TOW
    reason_code = Column(String(20), nullable=False)
    reason = Column(String(160), nullable=False)
    vehicle_no = Column(String(15), nullable=False, index=True)
    vehicle_class = Column(String(10), nullable=False)
    mobile = Column(String(15), nullable=True)
    place_id = Column(String(36), nullable=True, index=True)
    ticket_no = Column(String(40), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    place = Column(String(200), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    photo_ref = Column(String(60), nullable=False)
    amount = Column(MONEY, nullable=False)
    police_ref = Column(String(80), nullable=True)
    kept_at = Column(String(160), nullable=True)
    state = Column(String(10), nullable=False, default="DUE", index=True)
    done_by = Column(String(150), nullable=False)
    done_at = Column(DateTime, default=utcnow, nullable=False)
    released_by = Column(String(150), nullable=True)
    released_at = Column(DateTime, nullable=True)


class UchParkReturn(Base):
    """What a contractor says a lot took on a day (UCH-FR-018)."""
    __tablename__ = "uch_park_returns"
    __table_args__ = (UniqueConstraint("place_id", "return_date", name="uq_uch_park_return"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    place_id = Column(String(36), ForeignKey("uch_park_places.id"), nullable=False, index=True)
    return_date = Column(Date, nullable=False)
    vehicles = Column(Integer, nullable=False)
    amount = Column(MONEY, nullable=False)
    sent_by = Column(String(150), nullable=False)
    sent_at = Column(DateTime, default=utcnow, nullable=False)


class UchParkLeaseMonth(Base):
    """A contractor's month closed against the lease: what was reported, what the city is owed, what was charged to the lot's account."""
    __tablename__ = "uch_park_lease_months"
    __table_args__ = (UniqueConstraint("place_id", "month", name="uq_uch_park_lease_month"), UniqueConstraint("tenant_id", "lease_bill_no", name="uq_uch_lease_bill"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    lease_bill_no = Column(String(40), nullable=False)
    place_id = Column(String(36), ForeignKey("uch_park_places.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    month = Column(String(7), nullable=False)
    days_reported = Column(Integer, nullable=False)
    days_open = Column(Integer, nullable=False)
    vehicles = Column(Integer, nullable=False)
    collected = Column(MONEY, nullable=False)
    owed = Column(MONEY, nullable=False)
    gst = Column(MONEY, nullable=False, default=0)
    due_date = Column(Date, nullable=False)
    closed_by = Column(String(150), nullable=False)
    closed_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Processions, pandals and other use of roads
# ------------------------------------------------------------------------------------------------

class UchCommittee(Base):
    """A committee that puts up the same pandal or takes out the same procession every year, with a permit for some years."""
    __tablename__ = "uch_committees"
    __table_args__ = (UniqueConstraint("tenant_id", "permit_no", name="uq_uch_committee_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    permit_no = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    contact = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=False)
    username = Column(String(150), nullable=True, index=True)
    kind = Column(String(20), nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    place = Column(String(240), nullable=False)
    geometry = Column(JSON, nullable=False)
    years = Column(Integer, nullable=False)
    valid_from = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    site_checked_on = Column(Date, nullable=True)
    state = Column(String(8), nullable=False, default="ASKED", index=True)  # ASKED, GIVEN, REFUSED, ENDED
    note = Column(Text, nullable=True)
    decided_by = Column(String(150), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchRoadEvent(Base):
    """
    One application for the use of a road or public space, which also goes to the police, traffic and fire departments (`nocs`). `state`: ASKED,
    AGREED (to be paid), PERMITTED, REFUSED, CANCELLED, CLOSED (inspected, deposit settled). `geometry`: a route line or a site.
    """
    __tablename__ = "uch_road_events"
    __table_args__ = (UniqueConstraint("tenant_id", "event_no", name="uq_uch_event_no"), Index("ix_uch_event_when", "tenant_id", "starts_at", "ends_at"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    event_no = Column(String(40), nullable=False)
    kind = Column(String(20), nullable=False)
    title = Column(String(200), nullable=False)
    organiser = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=False)
    username = Column(String(150), nullable=True, index=True)
    committee_id = Column(String(36), ForeignKey("uch_committees.id"), nullable=True)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False, index=True)
    place = Column(String(240), nullable=False)
    geometry = Column(JSON, nullable=False)
    length_m = Column(Integer, nullable=False, default=0)
    size_sqm = Column(Integer, nullable=False, default=0)
    crowd = Column(Integer, nullable=False)
    starts_at = Column(DateTime, nullable=False)  # city time
    ends_at = Column(DateTime, nullable=False)
    fee = Column(MONEY, nullable=False, default=0)
    concession = Column(MONEY, nullable=False, default=0)
    gst = Column(MONEY, nullable=False, default=0)
    deposit = Column(MONEY, nullable=False, default=0)
    working = Column(String(240), nullable=True)
    nocs = Column(JSON, nullable=False)      # [{"code", "name", "state": WAITING/GIVEN/REFUSED, "no", "note", "at"}]
    clashes = Column(JSON, nullable=False)   # what the check found when it was made, kept with the decision
    conditions = Column(JSON, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)
    decide_by = Column(Date, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    note = Column(Text, nullable=True)
    inspected_by = Column(String(150), nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    inspection_note = Column(Text, nullable=True)
    damage = Column(MONEY, nullable=False, default=0)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchOrder(Base):
    """Work asked of another department for a road event or booking (I-36): cleaning, lights, a water tanker, barricades."""
    __tablename__ = "uch_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_no", name="uq_uch_order_no"), Index("ix_uch_order_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    order_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    department = Column(String(20), nullable=False, index=True)
    work = Column(String(240), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    due_on = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)  # ASKED, DONE, CANCELLED
    note = Column(Text, nullable=True)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
