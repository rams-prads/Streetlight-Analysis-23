"""What User Charges is sent (SRS Module 6). Money is Decimal; a photo is the name the upload gave it."""
import datetime
import re
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

MOBILE = r"^[6-9][0-9]{9}$"
CLOCK = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
MONTH = r"^20[0-9]{2}-(0[1-9]|1[0-2])$"
RefType = Literal["USER", "FINE", "PICKUP", "BOOKING", "TICKET", "PASS", "ACTION", "LEASE", "EVENT"]
Mode = Literal["CASH", "UPI", "CARD", "CHEQUE", "DD", "FASTAG"]
Money = Field(ge=0, le=Decimal("99999999.99"), max_digits=12, decimal_places=2)


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)


class Place(CamelModel):
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)


class Proof(CamelModel):
    """A photo taken on the spot, with where."""
    photo_ref: str = Field(min_length=1, max_length=60)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ReasonIn(CamelModel):
    reason: str = Field(min_length=5, max_length=1000)


class DecideIn(CamelModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=1000)


# ---- money ------------------------------------------------------------------------------------------------------------

class PayIn(CamelModel):
    ref_type: RefType
    ref_no: str = Field(min_length=3, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    mode: Mode
    reference: Optional[str] = Field(None, max_length=60)
    bank: Optional[str] = Field(None, max_length=120)
    instrument_date: Optional[datetime.date] = None
    payer_name: Optional[str] = Field(None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=60)


class OnlineStartIn(CamelModel):
    ref_type: RefType
    ref_no: str = Field(min_length=3, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class OnlinePayIn(CamelModel):
    success: bool = True


class ReturnChequeIn(CamelModel):
    reason: str = Field(min_length=3, max_length=300)


class DayCloseIn(CamelModel):
    close_date: datetime.date
    declared_cash: Decimal = Money
    remark: Optional[str] = Field(None, max_length=500)


class DayVerifyIn(CamelModel):
    received_cash: Decimal = Money
    remark: Optional[str] = Field(None, max_length=500)


class AdjustIn(CamelModel):
    kind: Literal["WRITE_OFF", "REFUND", "CANCEL"]
    ref_type: Optional[RefType] = None
    ref_no: Optional[str] = Field(None, max_length=40)
    receipt_no: Optional[str] = Field(None, max_length=40)
    amount: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2)
    reason: str = Field(min_length=10, max_length=1000)

    @model_validator(mode="after")
    def _which(self):
        if self.kind == "CANCEL" and not self.receipt_no:
            raise ValueError("Give the receipt number.")
        if self.kind != "CANCEL" and not (self.ref_type and self.ref_no and self.amount):
            raise ValueError("Give the number and the amount.")
        return self


# ---- rates and users ----------------------------------------------------------------------------------------------------

class SlabIn(CamelModel):
    up_to: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2)
    amount: Decimal = Money


class RateIn(CamelModel):
    category_code: str = Field(min_length=2, max_length=30)
    basis: Literal["FLAT", "SLAB", "AREA", "BED", "ROOM", "KG"]
    amount: Decimal = Field(Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    slab_by: Optional[Literal["AREA", "BED", "ROOM", "KG"]] = None
    slabs: List[SlabIn] = Field(default_factory=list, max_length=12)
    minimum: Decimal = Field(Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    resolution_no: str = Field(min_length=3, max_length=80)
    effective_from: datetime.date

    @model_validator(mode="after")
    def _whole(self):
        if self.basis == "SLAB":
            if not self.slab_by:
                raise ValueError("Say what the size steps count.")
        elif self.amount <= 0:
            raise ValueError("The rate must be more than zero.")
        return self


class CategoryIn(CamelModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,29}$")
    name_en: str = Field(min_length=3, max_length=120)
    name_te: str = Field(min_length=1, max_length=160)
    grp: Literal["HOME", "SHOP", "STAY", "INSTITUTION", "INDUSTRY"]
    is_active: bool = True


class SizeIn(CamelModel):
    area_sqft: Optional[Decimal] = Field(None, gt=0, le=Decimal("9999999"), decimal_places=2)
    beds: Optional[int] = Field(None, gt=0, le=20000)
    rooms: Optional[int] = Field(None, gt=0, le=20000)
    kg_per_day: Optional[Decimal] = Field(None, gt=0, le=Decimal("999999"), decimal_places=2)


class UserIn(SizeIn, Place):
    name: str = Field(min_length=2, max_length=200)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    address: str = Field(min_length=5, max_length=500)
    ward_id: str
    category_code: str = Field(min_length=2, max_length=30)
    cycle: Literal["MONTHLY", "QUARTERLY", "YEARLY"] = "MONTHLY"
    start_on: datetime.date


class UserChangeIn(SizeIn):
    category_code: Optional[str] = Field(None, max_length=30)
    cycle: Optional[Literal["MONTHLY", "QUARTERLY", "YEARLY"]] = None
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    reason: str = Field(min_length=5, max_length=500)


class CloseUserIn(CamelModel):
    closed_on: datetime.date
    reason: str = Field(min_length=5, max_length=500)


class BulkIn(CamelModel):
    daily_kg: Decimal = Field(gt=0, le=Decimal("999999"), decimal_places=2)
    processing: Literal["NONE", "PART", "FULL"]
    processed_kg: Decimal = Field(Decimal("0"), ge=0, le=Decimal("999999"), decimal_places=2)
    method: Optional[str] = Field(None, max_length=160)
    segregates: bool
    waste_kind: Optional[str] = Field(None, max_length=80)
    is_hazardous: bool = False
    authorisation_no: Optional[str] = Field(None, max_length=80)
    authorised_to: Optional[datetime.date] = None
    operator: Optional[str] = Field(None, max_length=160)

    @model_validator(mode="after")
    def _whole(self):
        if self.processing == "FULL":
            self.processed_kg = self.daily_kg
        elif self.processing == "NONE":
            self.processed_kg = Decimal("0")
        elif not 0 < self.processed_kg < self.daily_kg:
            raise ValueError("Say how much of the waste is processed: more than nothing and less than all of it.")
        if self.processing != "NONE" and not self.method:
            raise ValueError("Say how the waste is processed.")
        if self.is_hazardous and not (self.authorisation_no and self.authorised_to and self.operator):
            raise ValueError("Hazardous waste needs the authorisation number, its last day and the authorised operator.")
        return self


class BulkCheckIn(CamelModel):
    complies: bool
    note: str = Field(min_length=5, max_length=1000)
    not_bulk: bool = False


class SettleMismatchIn(CamelModel):
    outcome: str = Field(min_length=5, max_length=1000)
    beds: Optional[int] = Field(None, gt=0, le=20000)
    rooms: Optional[int] = Field(None, gt=0, le=20000)
    category_code: Optional[str] = Field(None, max_length=30)


# ---- service and bills ----------------------------------------------------------------------------------------------------

class MissedIn(CamelModel):
    ward_id: Optional[str] = None
    user_no: Optional[str] = Field(None, max_length=30)
    from_date: datetime.date
    to_date: datetime.date
    reason: str = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def _whole(self):
        if bool(self.ward_id) == bool(self.user_no):
            raise ValueError("Give a ward or one account.")
        if self.to_date < self.from_date or (self.to_date - self.from_date).days > 60:
            raise ValueError("Give the days in order, 60 at most.")
        return self


class MissedFileIn(CamelModel):
    """Lines of `date, ward or account number, reason`, as the collection contractor sends them."""
    text: str = Field(min_length=5, max_length=200000)


class BillRunIn(CamelModel):
    period: datetime.date
    ward_id: Optional[str] = None
    preview: bool = False


# ---- recovery ------------------------------------------------------------------------------------------------------------

class NoticeIn(CamelModel):
    user_nos: List[str] = Field(default_factory=list, max_length=500)
    everyone: bool = False


class CaseIn(CamelModel):
    ref_type: RefType
    ref_no: str = Field(min_length=3, max_length=40)
    grounds: str = Field(min_length=10, max_length=2000)


class CaseStepIn(CamelModel):
    court_ref: Optional[str] = Field(None, max_length=80)
    next_date: Optional[datetime.date] = None
    note: str = Field(min_length=5, max_length=1000)


class CaseCloseIn(CamelModel):
    outcome: Literal["RECOVERED", "REDUCED", "DROPPED"]
    allowed: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2)
    note: str = Field(min_length=5, max_length=1000)


class ConcessionIn(CamelModel):
    user_no: str = Field(min_length=3, max_length=30)
    code: str = Field(min_length=2, max_length=30)
    proof_no: str = Field(min_length=3, max_length=80)
    valid_from: datetime.date
    valid_to: datetime.date
    files: List[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _order(self):
        if self.valid_to <= self.valid_from:
            raise ValueError("The last day must be after the first.")
        return self


class DisputeIn(CamelModel):
    work_code: str = Field(min_length=2, max_length=20)
    ref_type: RefType
    ref_no: str = Field(min_length=3, max_length=40)
    grounds: str = Field(min_length=10, max_length=2000)


class DisputeDecideIn(CamelModel):
    outcome: Literal["CORRECT", "REDUCED", "REMOVED"]
    allowed: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2)
    answer: str = Field(min_length=10, max_length=2000)


# ---- in the street ---------------------------------------------------------------------------------------------------------

class FineIn(Proof):
    offence_code: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=2, max_length=200)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    vehicle_no: Optional[str] = Field(None, max_length=20)
    user_no: Optional[str] = Field(None, max_length=30)
    place: str = Field(min_length=3, max_length=200)
    note: Optional[str] = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _who(self):
        if not (self.mobile or self.vehicle_no or self.user_no):
            raise ValueError("Give a mobile number, a vehicle number or an account, so the fine can be found again.")
        return self


class FineMoveIn(CamelModel):
    user_no: str = Field(min_length=3, max_length=30)


class PickupIn(Place):
    kind: str = Field(min_length=2, max_length=10)
    name: str = Field(min_length=2, max_length=200)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    address: str = Field(min_length=5, max_length=500)
    ward_id: str
    quantity: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=2)
    pickup_on: datetime.date
    note: Optional[str] = Field(None, max_length=500)


class PickupDoneIn(CamelModel):
    vehicle: str = Field(min_length=2, max_length=40)
    actual_quantity: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=2)
    photo_ref: str = Field(min_length=1, max_length=60)
    note: Optional[str] = Field(None, max_length=500)


class VendorDayIn(CamelModel):
    user_no: str = Field(min_length=3, max_length=30)
    mode: Literal["CASH", "UPI"]
    reference: Optional[str] = Field(None, max_length=60)


# ---- parks, grounds and halls --------------------------------------------------------------------------------------------------

class SpaceRate(CamelModel):
    hour: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    day: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)


class SpaceIn(Place):
    code: str = Field(pattern=r"^[A-Z0-9-]{2,20}$")
    name: str = Field(min_length=3, max_length=150)
    kind: str = Field(max_length=12)
    ward_id: str
    address: str = Field(min_length=5, max_length=500)
    area_sqm: int = Field(gt=0, le=5000000)
    capacity: int = Field(gt=0, le=500000)
    opens: str = Field(pattern=CLOCK)
    closes: str = Field(pattern=CLOCK)
    rates: Dict[str, SpaceRate]
    deposit: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    cleaning: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    group_month: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    conditions: List[str] = Field(default_factory=list, max_length=15)
    is_active: bool = True

    @model_validator(mode="after")
    def _hours(self):
        if self.closes <= self.opens:
            raise ValueError("It must close later than it opens.")
        if not any(r.hour or r.day for r in self.rates.values()) and self.rates == {}:
            raise ValueError("Give at least one purpose it can be booked for.")
        return self


class SpaceClosedIn(CamelModel):
    from_date: datetime.date
    to_date: datetime.date
    reason: str = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def _order(self):
        if self.to_date < self.from_date:
            raise ValueError("The last day must not be before the first.")
        return self


class BookingAsk(CamelModel):
    """What a price and the calendar need to know."""
    space_code: str = Field(min_length=2, max_length=20)
    purpose: str = Field(min_length=2, max_length=20)
    starts_at: Optional[datetime.datetime] = None  # city time
    ends_at: Optional[datetime.datetime] = None
    share_percent: Literal[25, 50, 100] = 100
    pass_month: Optional[str] = Field(None, pattern=MONTH)
    weekdays: List[int] = Field(default_factory=list, max_length=7)
    from_time: Optional[str] = Field(None, pattern=CLOCK)
    to_time: Optional[str] = Field(None, pattern=CLOCK)

    @model_validator(mode="after")
    def _when(self):
        if self.pass_month:
            if not self.weekdays or not all(1 <= d <= 7 for d in self.weekdays):
                raise ValueError("Choose the days of the week.")
            if not self.from_time or not self.to_time or self.to_time <= self.from_time:
                raise ValueError("Give the hours, the end after the start.")
            self.weekdays = sorted(set(self.weekdays))
        elif not self.starts_at or not self.ends_at or self.ends_at.replace(tzinfo=None) <= self.starts_at.replace(tzinfo=None):
            raise ValueError("Give when it starts and ends, the end after the start.")
        else:
            self.starts_at, self.ends_at = self.starts_at.replace(tzinfo=None), self.ends_at.replace(tzinfo=None)
        return self


class BookingIn(BookingAsk):
    title: str = Field(min_length=3, max_length=200)
    organiser: str = Field(min_length=2, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    guests: int = Field(gt=0, le=500000)
    police_no: Optional[str] = Field(None, max_length=80)
    files: List[str] = Field(default_factory=list, max_length=5)
    agrees: bool


class PoliceIn(CamelModel):
    police_no: str = Field(min_length=3, max_length=80)
    files: List[str] = Field(default_factory=list, max_length=3)


class InspectIn(CamelModel):
    damage: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    note: str = Field(min_length=5, max_length=1000)
    photos: List[str] = Field(min_length=1, max_length=6)


# ---- parking -----------------------------------------------------------------------------------------------------------------------

class ParkPlaceIn(CamelModel):
    code: str = Field(pattern=r"^[A-Z0-9-]{2,20}$")
    name: str = Field(min_length=3, max_length=150)
    kind: str = Field(max_length=10)
    zone_code: str = Field(max_length=10)
    ward_id: str
    road_no: Optional[str] = Field(None, max_length=60)
    geometry: Dict[str, Any]
    bays: Dict[str, int]
    opens: str = Field("08:00", pattern=CLOCK)
    closes: str = Field("22:00", pattern=CLOCK)
    residents: bool = False
    run_by: Literal["CITY", "CONTRACTOR"] = "CITY"
    contractor: Optional[str] = Field(None, max_length=200)
    contractor_mobile: Optional[str] = Field(None, pattern=MOBILE)
    contractor_username: Optional[str] = Field(None, max_length=150)
    lease_no: Optional[str] = Field(None, max_length=60)
    lease_to: Optional[datetime.date] = None
    lease_month: Decimal = Field(Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    share_percent: Decimal = Field(Decimal("0"), ge=0, le=100, decimal_places=2)
    clear_of_footpath: bool = False  # checked on the ground: no bay on a footpath, crossing, bus stop or gate
    is_active: bool = True

    @model_validator(mode="after")
    def _whole(self):
        if not self.bays or not all(0 <= n <= 10000 for n in self.bays.values()) or sum(self.bays.values()) == 0:
            raise ValueError("Give how many bays there are for at least one kind of vehicle.")
        if self.closes <= self.opens:
            raise ValueError("It must close later than it opens.")
        if self.run_by == "CONTRACTOR" and not (self.contractor and self.lease_no and self.lease_to and (self.lease_month or self.share_percent)):
            raise ValueError("A contractor's lot needs the contractor, the lease number, its last day, and the rent or the city's share.")
        return self


class ParkRateIn(CamelModel):
    zone_code: str = Field(max_length=10)
    vehicle_class: str = Field(max_length=10)
    first_hour: Decimal = Money
    next_hour: Decimal = Money
    day: Decimal = Money
    month: Decimal = Money
    year: Decimal = Money
    resident_month: Decimal = Field(Decimal("0"), ge=0, max_digits=10, decimal_places=2)
    effective_from: datetime.date
    resolution_no: str = Field(min_length=3, max_length=80)


class _Vehicle(CamelModel):
    vehicle_no: str = Field(min_length=5, max_length=20)

    @field_validator("vehicle_no")
    @classmethod
    def _plate(cls, value: str) -> str:
        from app.core.uch_calc import vehicle_number
        clean = vehicle_number(value)
        if not clean:
            raise ValueError("Enter the vehicle number as on its plate, for example TS03AB1234.")
        return clean


class TicketIn(_Vehicle):
    place_code: str = Field(min_length=2, max_length=20)
    vehicle_class: str = Field(max_length=10)
    hours: int = Field(ge=1, le=72)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    mode: Optional[Literal["CASH", "UPI", "FASTAG"]] = None
    reference: Optional[str] = Field(None, max_length=60)
    idempotency_key: str = Field(min_length=8, max_length=60)


class TicketOutIn(CamelModel):
    mode: Optional[Literal["CASH", "UPI", "FASTAG"]] = None
    reference: Optional[str] = Field(None, max_length=60)
    idempotency_key: str = Field(min_length=8, max_length=60)


class PassIn(_Vehicle):
    kind: Literal["MONTH", "YEAR", "RESIDENT"]
    place_code: str = Field(min_length=2, max_length=20)
    vehicle_class: str = Field(max_length=10)
    holder: str = Field(min_length=2, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    valid_from: datetime.date
    months: int = Field(1, ge=1, le=12)
    upin: Optional[str] = Field(None, max_length=30)
    files: List[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def _home(self):
        if self.kind == "RESIDENT" and not self.upin:
            raise ValueError("A resident's permit needs the property number of the home.")
        return self


class ActionIn(_Vehicle, Proof):
    kind: Literal["FINE", "CLAMP", "TOW"]
    reason_code: str = Field(min_length=2, max_length=20)
    vehicle_class: str = Field(max_length=10)
    place: str = Field(min_length=3, max_length=200)
    place_code: Optional[str] = Field(None, max_length=20)
    ticket_no: Optional[str] = Field(None, max_length=40)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    police_ref: Optional[str] = Field(None, max_length=80)
    kept_at: Optional[str] = Field(None, max_length=160)

    @model_validator(mode="after")
    def _tow(self):
        if self.kind == "TOW" and not (self.police_ref and self.kept_at):
            raise ValueError("Towing needs the traffic police reference and where the vehicle is kept.")
        return self


class ReturnIn(CamelModel):
    place_code: str = Field(min_length=2, max_length=20)
    return_date: datetime.date
    vehicles: int = Field(ge=0, le=100000)
    amount: Decimal = Money


class LeaseMonthIn(CamelModel):
    place_code: str = Field(min_length=2, max_length=20)
    month: str = Field(pattern=MONTH)


# ---- processions, pandals and other use of roads --------------------------------------------------------------------------------------

class EventAsk(CamelModel):
    kind: str = Field(min_length=2, max_length=20)
    ward_id: str
    geometry: Dict[str, Any]
    size_sqm: int = Field(0, ge=0, le=1000000)
    crowd: int = Field(gt=0, le=5000000)
    starts_at: datetime.datetime  # city time
    ends_at: datetime.datetime

    @model_validator(mode="after")
    def _when(self):
        self.starts_at, self.ends_at = self.starts_at.replace(tzinfo=None), self.ends_at.replace(tzinfo=None)
        if self.ends_at <= self.starts_at:
            raise ValueError("The end must be after the start.")
        if (self.ends_at - self.starts_at).days > 30:
            raise ValueError("A permit is for 30 days at most.")
        return self


class EventIn(EventAsk):
    title: str = Field(min_length=3, max_length=200)
    organiser: str = Field(min_length=2, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    place: str = Field(min_length=5, max_length=240)
    permit_no: Optional[str] = Field(None, max_length=40)  # a committee's permit for some years
    files: List[str] = Field(default_factory=list, max_length=5)
    agrees: bool


class NocIn(CamelModel):
    code: str = Field(min_length=2, max_length=20)
    given: bool
    no: Optional[str] = Field(None, max_length=80)
    note: Optional[str] = Field(None, max_length=500)
    files: List[str] = Field(default_factory=list, max_length=3)


class EventDecideIn(CamelModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=1000)
    conditions: List[str] = Field(default_factory=list, max_length=20)
    over_clashes: bool = False


class CommitteeIn(CamelModel):
    name: str = Field(min_length=3, max_length=200)
    contact: str = Field(min_length=2, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    kind: str = Field(min_length=2, max_length=20)
    ward_id: str
    place: str = Field(min_length=5, max_length=240)
    geometry: Dict[str, Any]
    years: int = Field(ge=1, le=10)


class CommitteeDecideIn(CamelModel):
    approve: bool
    site_checked_on: Optional[datetime.date] = None
    note: Optional[str] = Field(None, max_length=1000)


class DoneIn(CamelModel):
    note: str = Field(min_length=3, max_length=500)


# ---- a citizen's pages and settings ----------------------------------------------------------------------------------------------------

class LinkIn(CamelModel):
    user_no: str = Field(min_length=3, max_length=30)
    mobile: str = Field(pattern=MOBILE)


class SettingIn(CamelModel):
    value: Any
    reason: str = Field(min_length=5, max_length=500)
    effective_from: Optional[datetime.date] = None


def clean_code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", (text or "").upper()).strip("_")
