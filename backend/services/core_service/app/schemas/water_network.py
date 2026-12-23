"""Requests of Water's network and its running (SRS WTR-FR-001, 022 to 027 and 034). JSON keys are camelCase via CamelModel."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import Field, field_validator

from app.schemas.property import CamelModel
from app.schemas.water import _mobile

AssetKind = Literal["PIPE", "VALVE", "BULK_METER", "SAMPLING_POINT", "HYDRANT", "RESERVOIR", "FILLING_POINT", "PLANT", "SEWER_LINE", "MANHOLE"]
AssetStatus = Literal["WORKING", "NOT_WORKING", "RETIRED"]
Service = Literal["TANKER", "DESLUDGING", "JETTING"]
Clock = Field(..., pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
Month = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
Lat = Field(None, ge=-90, le=90)
Lng = Field(None, ge=-180, le=180)
Kl = Field(..., ge=0, le=10_000_000, decimal_places=3)


# ---- The network ------------------------------------------------------------------------------------------------

class AreaIn(CamelModel):
    kind: Literal["ZONE", "DMA"]
    code: str = Field(..., min_length=1, max_length=30)
    name: str = Field(..., min_length=2, max_length=120)
    parent_id: Optional[str] = Field(None, max_length=36)
    ward_ids: List[str] = Field(..., min_length=1, max_length=500)
    boundary: Optional[Dict[str, Any]] = None
    is_active: bool = True


class AssetIn(CamelModel):
    kind: AssetKind
    asset_no: Optional[str] = Field(None, max_length=40, description="Its number in the city's own register; numbered here when left out")
    name: str = Field(..., min_length=2, max_length=150)
    ward_id: Optional[str] = Field(None, max_length=36)
    latitude: Optional[float] = Lat
    longitude: Optional[float] = Lng
    line: Optional[Dict[str, Any]] = None
    size_mm: Optional[int] = Field(None, ge=10, le=5000)
    material: Optional[str] = Field(None, max_length=40)
    laid_year: Optional[int] = Field(None, ge=1850, le=2100)
    into_area_id: Optional[str] = Field(None, max_length=36)
    from_area_id: Optional[str] = Field(None, max_length=36)
    sample_every_days: Optional[int] = Field(None, ge=1, le=365)


class AssetStatusIn(CamelModel):
    status: AssetStatus
    note: Optional[str] = Field(None, max_length=500)


class AssetImport(CamelModel):
    """The city's network file: a GeoJSON FeatureCollection. Properties: kind, assetNo, name, sizeMm, material, laidYear."""
    kind: Optional[AssetKind] = None
    features: List[Dict[str, Any]] = Field(..., min_length=1, max_length=20000)


class PlaceIn(CamelModel):
    dma_id: Optional[str] = Field(None, max_length=36, description="Left out: worked out from where the connection is")
    serves: Literal["UNIT", "BUILDING"] = "UNIT"
    building_name: Optional[str] = Field(None, max_length=150)


# ---- Supply -----------------------------------------------------------------------------------------------------

class SupplyRow(CamelModel):
    weekdays: List[int] = Field(..., min_length=1, max_length=7)
    starts: str = Clock
    ends: str = Clock

    @field_validator("weekdays")
    @classmethod
    def _days(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("Days run from 0 (Monday) to 6 (Sunday).")
        return sorted(set(v))


class SupplyIn(CamelModel):
    area_ids: List[str] = Field(..., min_length=1, max_length=200)
    rows: List[SupplyRow] = Field(..., min_length=1, max_length=14)
    from_date: Optional[datetime.date] = None
    note: Optional[str] = Field(None, max_length=300)
    tell_people: bool = True


class ShutdownIn(CamelModel):
    area_ids: List[str] = Field(..., min_length=1, max_length=200)
    starts_at: datetime.datetime
    ends_at: datetime.datetime
    reason: str = Field(..., min_length=5, max_length=300)
    short_notice: Optional[str] = Field(None, max_length=300)


class ShutdownChange(CamelModel):
    action: Literal["MOVE", "CANCEL", "OVER"]
    starts_at: Optional[datetime.datetime] = None
    ends_at: Optional[datetime.datetime] = None
    note: str = Field(..., min_length=5, max_length=300)


# ---- Water losses -----------------------------------------------------------------------------------------------

class InflowRow(CamelModel):
    asset_no: str = Field(..., max_length=40)
    day: datetime.date
    kl: Decimal = Kl


class InflowIn(CamelModel):
    source: Literal["METER", "SCADA"] = "METER"
    rows: List[InflowRow] = Field(..., min_length=1, max_length=5000)


class UnbilledIn(CamelModel):
    area_id: str = Field(..., max_length=36)
    month: str = Month
    use: str = Field(..., max_length=20)
    kl: Decimal = Field(..., gt=0, le=10_000_000, decimal_places=3)
    note: Optional[str] = Field(None, max_length=300)


class BalanceRun(CamelModel):
    month: str = Month


class DriveIn(CamelModel):
    area_id: str = Field(..., max_length=36)
    month: Optional[str] = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    crew_id: Optional[str] = Field(None, max_length=36)
    due_on: Optional[datetime.date] = None
    note: Optional[str] = Field(None, max_length=1000)


class DriveDone(CamelModel):
    findings: str = Field(..., min_length=5, max_length=1000)


class FaultIn(CamelModel):
    kind: Literal["LEAK", "BURST", "ILLEGAL"]
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    ward_id: Optional[str] = Field(None, max_length=36)
    address: Optional[str] = Field(None, max_length=500)
    description: str = Field(..., min_length=5, max_length=1000)
    photo_ref: Optional[str] = Field(None, max_length=80)
    pipe_no: Optional[str] = Field(None, max_length=40)
    drive_no: Optional[str] = Field(None, max_length=40)
    complaint_no: Optional[str] = Field(None, max_length=40, description="A complaint already logged about this leak or burst")


# ---- Water quality ---------------------------------------------------------------------------------------------

class SampleIn(CamelModel):
    point_no: str = Field(..., max_length=40)
    reason: Literal["ROUTINE", "COMPLAINT", "RETEST"] = "ROUTINE"
    complaint_no: Optional[str] = Field(None, max_length=40)
    retest_of: Optional[str] = Field(None, max_length=40)
    taken_at: Optional[datetime.datetime] = None
    note: Optional[str] = Field(None, max_length=1000)


class SampleResult(CamelModel):
    code: str = Field(..., max_length=20)
    value: Decimal = Field(..., ge=0, le=1_000_000, decimal_places=4)


class SampleResults(CamelModel):
    lab: str = Field(..., min_length=2, max_length=150)
    results: List[SampleResult] = Field(..., min_length=1, max_length=50)
    report_ref: Optional[str] = Field(None, max_length=80)


# ---- Tankers, desludging and jetting ----------------------------------------------------------------------------

class OperatorIn(CamelModel):
    name: str = Field(..., min_length=2, max_length=150)
    licence_no: str = Field(..., min_length=2, max_length=60)
    licence_until: datetime.date
    mobile: Optional[str] = None
    is_active: bool = True

    @field_validator("mobile")
    @classmethod
    def _check(cls, v):
        return _mobile(v)


class VehicleIn(CamelModel):
    reg_no: str = Field(..., min_length=4, max_length=20)
    service: Service
    capacity_kl: Optional[Decimal] = Field(None, gt=0, le=100, decimal_places=3)
    operator_id: Optional[str] = Field(None, max_length=36)
    driver_username: Optional[str] = Field(None, max_length=150)
    tracker_id: Optional[str] = Field(None, max_length=60)
    is_active: bool = True


class BookingIn(CamelModel):
    service: Service
    consumer_no: Optional[str] = Field(None, max_length=40)
    name: Optional[str] = Field(None, max_length=150)
    mobile: Optional[str] = None
    address: Optional[str] = Field(None, max_length=500)
    ward_id: Optional[str] = Field(None, max_length=36)
    latitude: Optional[float] = Lat
    longitude: Optional[float] = Lng
    category_code: Optional[str] = Field(None, max_length=30)
    size_code: str = Field(..., max_length=20)
    slot_date: datetime.date
    slot_code: str = Field(..., max_length=20)
    channel: Literal["PORTAL", "PHONE", "COUNTER"] = "PORTAL"
    complaint_no: Optional[str] = Field(None, max_length=40)
    tank_id: Optional[str] = Field(None, max_length=36)

    @field_validator("mobile")
    @classmethod
    def _check(cls, v):
        return _mobile(v)


class BookingPay(CamelModel):
    payment_mode: Literal["CASH", "UPI", "CHEQUE", "DD"]
    channel: Literal["COUNTER", "FIELD", "CSC"] = "COUNTER"
    idempotency_key: str = Field(..., min_length=8, max_length=60)
    instrument_no: Optional[str] = Field(None, max_length=40)
    instrument_bank: Optional[str] = Field(None, max_length=100)
    instrument_date: Optional[datetime.date] = None


class BookingSend(CamelModel):
    vehicle_id: str = Field(..., max_length=36)


class BookingMove(CamelModel):
    slot_date: datetime.date
    slot_code: str = Field(..., max_length=20)


class BookingCancel(CamelModel):
    reason: str = Field(..., min_length=5, max_length=300)


class BookingDone(CamelModel):
    photo_ref: str = Field(..., min_length=3, max_length=80)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    kl: Optional[Decimal] = Field(None, gt=0, le=100, decimal_places=3)


class ManifestIn(CamelModel):
    plant_no: str = Field(..., max_length=40)
    received_kl: Decimal = Field(..., gt=0, le=100, decimal_places=3)
    received_by: str = Field(..., min_length=2, max_length=150)
    slip_no: Optional[str] = Field(None, max_length=60)
    photo_ref: Optional[str] = Field(None, max_length=80)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    note: Optional[str] = Field(None, max_length=500)


class PositionIn(CamelModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


class TrackerPoint(PositionIn):
    tracker_id: str = Field(..., max_length=60)
    at: Optional[datetime.datetime] = None


class TrackerFeed(CamelModel):
    points: List[TrackerPoint] = Field(..., min_length=1, max_length=5000)


class TankIn(CamelModel):
    consumer_no: Optional[str] = Field(None, max_length=40)
    upin: Optional[str] = Field(None, max_length=50)
    name: Optional[str] = Field(None, max_length=150)
    mobile: Optional[str] = None
    address: Optional[str] = Field(None, max_length=500)
    ward_id: Optional[str] = Field(None, max_length=36)
    latitude: Optional[float] = Lat
    longitude: Optional[float] = Lng
    category_code: Optional[str] = Field(None, max_length=30)
    size_kl: Optional[Decimal] = Field(None, gt=0, le=1000, decimal_places=3)
    every_months: Optional[int] = Field(None, ge=1, le=120)
    last_emptied_on: Optional[datetime.date] = None
    is_active: bool = True

    @field_validator("mobile")
    @classmethod
    def _check(cls, v):
        return _mobile(v)
