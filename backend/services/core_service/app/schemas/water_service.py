"""Requests of Water's sewerage, related and temporary connections, road cuts, hearings and settlements (SRS WTR-FR-003 to 021)."""
import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import Field, field_validator

from app.schemas.property import CamelModel
from app.schemas.water import ReadingIn, _mobile

Reason = Field(..., min_length=5, max_length=1000)
Kl = Field(..., ge=0, le=10_000_000, decimal_places=3)
Area = Field(None, gt=0, le=10_000_000, decimal_places=2)
Photo = Field(None, max_length=200)
Lat = Field(None, ge=-90, le=90)
Lng = Field(None, ge=-180, le=180)


# ---- Sewerage ---------------------------------------------------------------------------------------------------

class SchemeIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=150)
    area_ids: List[str] = Field(default_factory=list, max_length=200)
    ward_ids: List[str] = Field(default_factory=list, max_length=200)
    commissioned_on: datetime.date
    charge_from: Optional[datetime.date] = None  # the next billing period when left out
    connect_by: Optional[datetime.date] = None
    note: Optional[str] = Field(None, max_length=1000)


class SewerJoined(CamelModel):
    """A house that joined the sewer before this register existed, or whose details were wrong."""
    connected_on: datetime.date
    sewer_line_no: Optional[str] = Field(None, max_length=30)
    plot_area_sqm: Optional[Decimal] = Area
    reason: str = Reason


# ---- A building and its units -----------------------------------------------------------------------------------

class BulkIn(CamelModel):
    association: str = Field(..., min_length=3, max_length=150)
    contact_name: Optional[str] = Field(None, max_length=150)
    contact_mobile: Optional[str] = None
    bill_to: Literal["ASSOCIATION", "UNITS"] = "ASSOCIATION"
    split_by: Literal["AREA", "METER", "EQUAL"] = "AREA"

    _check = field_validator("contact_mobile")(lambda v: _mobile(v))


class UnitIn(CamelModel):
    label: str = Field(..., min_length=1, max_length=80)
    holder_name: str = Field(..., min_length=2, max_length=200)
    mobile_number: Optional[str] = None
    upin: Optional[str] = Field(None, max_length=60)
    area_sqft: Optional[Decimal] = Area
    sub_meter_no: Optional[str] = Field(None, max_length=60)
    opening_reading: Optional[Decimal] = Field(None, ge=0, decimal_places=3)

    _check = field_validator("mobile_number")(lambda v: _mobile(v))


class UnitsIn(CamelModel):
    units: List[UnitIn] = Field(..., min_length=1, max_length=500)


class UnitReading(CamelModel):
    consumer_no: str
    value: Decimal = Kl


class UnitReadingsIn(CamelModel):
    readings: List[UnitReading] = Field(..., min_length=1, max_length=500)


class ReasonIn(CamelModel):
    reason: str = Reason


# ---- Temporary connections --------------------------------------------------------------------------------------

class ExtendIn(CamelModel):
    valid_to: datetime.date
    reason: str = Reason


class CloseIn(CamelModel):
    final_reading: Optional[Decimal] = Field(None, ge=0, decimal_places=3)
    photo_ref: Optional[str] = Photo
    reason: str = Reason


# ---- New holders and road cuts ----------------------------------------------------------------------------------

class HolderDecision(CamelModel):
    accept: bool
    note: Optional[str] = Field(None, max_length=500)


class CutDecision(CamelModel):
    grant: bool
    permission_no: Optional[str] = Field(None, max_length=60)
    valid_until: Optional[datetime.date] = None
    note: Optional[str] = Field(None, max_length=500)


class CutRepaired(CamelModel):
    repaired_on: datetime.date
    photo_ref: str = Field(..., min_length=5, max_length=200)
    repaired_by: Optional[str] = Field(None, max_length=150)


class CutChecked(CamelModel):
    passed: bool
    note: Optional[str] = Field(None, max_length=500)


# ---- Meter and concession ---------------------------------------------------------------------------------------

class MeterInfoIn(CamelModel):
    owner: Literal["CITY", "PRIVATE"]
    accuracy_class: Optional[str] = Field(None, max_length=10)
    warranty_until: Optional[datetime.date] = None


class ConcessionIn(CamelModel):
    card_no: str = Field(..., min_length=4, max_length=40)
    from_date: datetime.date
    to_date: Optional[datetime.date] = None
    document_ref: Optional[str] = Photo


# ---- Hearings ---------------------------------------------------------------------------------------------------

class TamperIn(CamelModel):
    consumer_no: str
    grounds: str = Field(..., min_length=10, max_length=2000)
    photo_ref: str = Field(..., min_length=5, max_length=200)
    latitude: Optional[float] = Lat
    longitude: Optional[float] = Lng
    assessed_kl: Optional[Decimal] = Field(None, ge=0, le=1_000_000, decimal_places=3)


class HearingReply(CamelModel):
    reply: str = Field(..., min_length=10, max_length=4000)
    documents: List[str] = Field(default_factory=list, max_length=10)
    consumer_no: Optional[str] = None  # a consumer who proves the connection by its mobile
    mobile: Optional[str] = None


class HearingWhen(CamelModel):
    hearing_at: datetime.datetime
    place: str = Field(..., min_length=3, max_length=200)


class HearingHeld(CamelModel):
    attended: bool
    note: str = Field(..., min_length=5, max_length=4000)


class HearingOrder(CamelModel):
    outcome: Literal["CONFIRMED", "REDUCED", "DROPPED", "TIME_GIVEN"]
    order_text: str = Field(..., min_length=10, max_length=4000)
    penalty: Optional[Decimal] = Field(None, ge=0, decimal_places=2)
    charge: Optional[Decimal] = Field(None, ge=0, decimal_places=2)
    time_until: Optional[datetime.date] = None


# ---- Settlement -------------------------------------------------------------------------------------------------

class SettlementIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=150)
    from_date: datetime.date
    to_date: datetime.date
    waive_percent: Decimal = Field(..., gt=0, le=100, decimal_places=2)
    categories: List[str] = Field(default_factory=list, max_length=20)
    order_ref: str = Field(..., min_length=3, max_length=120)
    reason: str = Reason


# ---- At the door ------------------------------------------------------------------------------------------------

class SpotBillIn(ReadingIn):
    pass


class SpotPayment(CamelModel):
    consumer_no: str
    amount: Decimal = Field(..., gt=0, decimal_places=2)
    mode: Literal["UPI", "CASH"]
    reference_no: Optional[str] = Field(None, max_length=60)
    idempotency_key: str = Field(..., min_length=8, max_length=80)


class SpecialReadingIn(CamelModel):
    consumer_no: str
    reason: str = Reason
    wanted_on: datetime.date


class SpecialReadingDone(CamelModel):
    reading_value: Decimal = Kl
    photo_ref: str = Field(..., min_length=5, max_length=200)
    latitude: Optional[float] = Lat
    longitude: Optional[float] = Lng
