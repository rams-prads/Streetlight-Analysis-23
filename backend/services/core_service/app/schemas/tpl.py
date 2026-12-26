"""What Town Planning is sent (SRS Module 13). Money is Decimal; a photo or paper is the name the upload gave it; a shape is GeoJSON."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.core import geo

MOBILE = r"^[6-9][0-9]{9}$"
Mode = Literal["CASH", "UPI", "CARD", "CHEQUE", "DD"]
Layer = Literal["LANDUSE", "ROAD", "WARD", "SURVEY"]
SHAPES = {"LANDUSE": ("Polygon", "MultiPolygon"), "WARD": ("Polygon", "MultiPolygon"), "SURVEY": ("Polygon", "MultiPolygon"), "ROAD": ("LineString", "MultiLineString")}


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)


def _shape(value: Any, kinds=None) -> Any:
    if value is None:
        return value
    if not isinstance(value, dict) or not geo.valid_shape(value) or (kinds and value.get("type") not in kinds):
        raise ValueError("Draw the shape on the map again.")
    return {"type": value["type"], "coordinates": value["coordinates"]}


class ReasonIn(CamelModel):
    reason: str = Field(min_length=5, max_length=1000)


class DecideIn(CamelModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=1000)


class SettingIn(CamelModel):
    value: Any
    reason: str = Field(min_length=5, max_length=500)
    effective_from: Optional[datetime.date] = None


# ---- the plan ---------------------------------------------------------------------------------------------------------

class PlanIn(CamelModel):
    name: str = Field(min_length=5, max_length=200)
    name_te: Optional[str] = Field(None, max_length=200)
    kind: Literal["MASTER", "CHANGE"] = "CHANGE"
    prepared_by: Optional[str] = Field(None, max_length=200)
    source: Optional[str] = Field(None, max_length=300)
    about: Optional[str] = Field(None, max_length=4000)
    about_te: Optional[str] = Field(None, max_length=4000)
    papers: List[str] = Field(default_factory=list, max_length=10)


class PlanPieceIn(CamelModel):
    layer: Layer
    key: Optional[str] = Field(None, max_length=120)  # the piece it changes; a new piece gets its own
    name: Optional[str] = Field(None, max_length=150)
    kind: Optional[str] = Field(None, max_length=30)
    width_m: Optional[float] = Field(None, gt=0, le=200)
    planned_width_m: Optional[float] = Field(None, gt=0, le=200)
    note: Optional[str] = Field(None, max_length=300)
    takes_away: bool = False
    surveyed: bool = False
    geometry: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def whole(self):
        if self.takes_away:
            if not self.key:
                raise ValueError("Choose the piece to take away.")
            return self
        self.geometry = _shape(self.geometry, SHAPES[self.layer])
        return self


class PlanFileIn(CamelModel):
    layer: Layer
    features: Dict[str, Any]
    whole: bool = False  # the file is the complete layer: what it leaves out ends with this plan
    surveyed: bool = True


class PublishIn(CamelModel):
    days: Optional[int] = Field(None, ge=1, le=365)


class PlanApproveIn(CamelModel):
    resolution_no: str = Field(min_length=2, max_length=80)
    resolution_on: datetime.date
    notification_no: Optional[str] = Field(None, max_length=80)
    effective_from: datetime.date


class ObjectionIn(CamelModel):
    person: str = Field(min_length=3, max_length=200)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    text: str = Field(min_length=10, max_length=3000)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    file_ref: Optional[str] = Field(None, max_length=60)


class AnswerIn(CamelModel):
    accept: bool
    answer: str = Field(min_length=5, max_length=3000)


# ---- rules and protected areas ----------------------------------------------------------------------------------------

class RulesIn(CamelModel):
    rules: Dict[str, Any]
    reason: str = Field(min_length=5, max_length=1000)
    order_no: Optional[str] = Field(None, max_length=120)
    effective_from: datetime.date


class AreaIn(CamelModel):
    kind: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=3, max_length=200)
    name_te: Optional[str] = Field(None, max_length=200)
    size_ha: Optional[float] = Field(None, gt=0, le=1_000_000)
    width_m: Optional[float] = Field(None, gt=0, le=5000)
    voltage_kv: Optional[float] = Field(None, gt=0, le=1500)
    grade: Optional[str] = Field(None, max_length=20)
    max_height_m: Optional[float] = Field(None, gt=0, le=500)
    own_limit_m: Optional[float] = Field(None, ge=0, le=10_000)
    order_no: Optional[str] = Field(None, max_length=150)
    note: Optional[str] = Field(None, max_length=1000)
    surveyed: bool = False
    geometry: Dict[str, Any]

    @field_validator("geometry")
    @classmethod
    def drawn(cls, v):
        return _shape(v)

    @model_validator(mode="after")
    def told(self):
        if self.own_limit_m is not None and not self.order_no:
            raise ValueError("Give the order that fixes a distance of its own.")
        return self


class AreaChangeIn(AreaIn):
    reason: str = Field(min_length=5, max_length=1000)


class AreaFileIn(CamelModel):
    kind: str = Field(min_length=2, max_length=20)
    features: Dict[str, Any]
    surveyed: bool = True
    reason: str = Field(min_length=5, max_length=1000)


# ---- a plot -----------------------------------------------------------------------------------------------------------

class CheckIn(CamelModel):
    """A plot by its place, its shape, or a number: a property, a land parcel or a survey number."""
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    geometry: Optional[Dict[str, Any]] = None
    number: Optional[str] = Field(None, max_length=80)
    use: Optional[str] = Field(None, max_length=20)
    height_m: Optional[float] = Field(None, gt=0, le=500)
    on: Optional[datetime.date] = None

    @field_validator("geometry")
    @classmethod
    def drawn(cls, v):
        return _shape(v)

    @model_validator(mode="after")
    def somewhere(self):
        if self.geometry is None and not (self.number or "").strip() and (self.latitude is None or self.longitude is None):
            raise ValueError("Click the plot on the map, or give its number.")
        return self


# ---- applications and cases -------------------------------------------------------------------------------------------

class ActIn(CamelModel):
    """One step taken on a case; `values` is what its form asked for, checked by the step itself."""
    values: Dict[str, Any] = Field(default_factory=dict)


class OpenIn(CamelModel):
    values: Dict[str, Any] = Field(default_factory=dict)


# ---- money ------------------------------------------------------------------------------------------------------------

class PayIn(CamelModel):
    ref_type: Literal["CASE"] = "CASE"
    ref_no: str = Field(min_length=3, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    mode: Mode
    reference: Optional[str] = Field(None, max_length=60)
    bank: Optional[str] = Field(None, max_length=120)
    instrument_date: Optional[datetime.date] = None
    payer_name: Optional[str] = Field(None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=60)


class OnlineStartIn(CamelModel):
    ref_type: Literal["CASE"] = "CASE"
    ref_no: str = Field(min_length=3, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class OnlinePayIn(CamelModel):
    success: bool = True


class DayCloseIn(CamelModel):
    close_date: datetime.date
    declared_cash: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class DayVerifyIn(CamelModel):
    received_cash: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class ReturnChequeIn(CamelModel):
    reason: str = Field(min_length=3, max_length=500)


class AdjustIn(CamelModel):
    kind: Literal["WRITE_OFF", "REFUND", "CANCEL"]
    ref_type: Optional[Literal["CASE"]] = "CASE"
    ref_no: Optional[str] = Field(None, max_length=40)
    receipt_no: Optional[str] = Field(None, max_length=40)
    amount: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2)
    reason: str = Field(min_length=5, max_length=1000)


class SiteIn(CamelModel):
    name: str = Field(min_length=3, max_length=200)
    kind: str = Field(max_length=12)
    zone: str = Field(max_length=10)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    max_sqm: float = Field(gt=0, le=1000)
    is_open: bool = True
    note: Optional[str] = Field(default=None, max_length=1000)


class StreetIn(CamelModel):
    name: str = Field(min_length=3, max_length=150)
    name_te: Optional[str] = Field(default=None, max_length=150)
    old_name: Optional[str] = Field(default=None, max_length=150)
    prefix: Optional[str] = Field(default=None, max_length=20, pattern=r"^[A-Za-z0-9/-]*$")
    reason: str = Field(min_length=10, max_length=2000)
    geometry: Dict[str, Any]
    road_key: Optional[str] = Field(default=None, max_length=120)

    @field_validator("geometry")
    @classmethod
    def _line(cls, v):
        return _shape(v, ("LineString", "MultiLineString"))


class StreetDecideIn(CamelModel):
    approve: bool
    resolution_no: str = Field(min_length=2, max_length=80)
    resolution_on: datetime.date
    note: Optional[str] = Field(default=None, max_length=1000)


# ---- enforcement ------------------------------------------------------------------------------------------------------

class DriveIn(CamelModel):
    title: str = Field(min_length=3, max_length=200)
    planned_on: datetime.date
    police: Optional[str] = Field(default=None, max_length=200)
    team: Optional[str] = Field(default=None, max_length=300)
    cases: List[str] = Field(min_length=1, max_length=50)


class GoodsIn(CamelModel):
    item: str = Field(min_length=2, max_length=200)
    quantity: int = Field(default=1, ge=1, le=10000)
    photo_ref: Optional[str] = Field(default=None, max_length=60)


class DriveResultIn(CamelModel):
    case_no: str = Field(min_length=3, max_length=40)
    result: Literal["REMOVED", "OWNER", "NOT_DONE"]
    cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=1000)
    goods: List[GoodsIn] = Field(default_factory=list, max_length=50)


class DriveReportIn(CamelModel):
    results: List[DriveResultIn] = Field(min_length=1, max_length=50)
    photos: List[str] = Field(min_length=1, max_length=10)
    kept_at: Optional[str] = Field(default=None, max_length=200)
    note: Optional[str] = Field(default=None, max_length=2000)


class GoodsDoneIn(CamelModel):
    how: Literal["RETURNED", "DISPOSED"]
    note: str = Field(min_length=3, max_length=500)


# ---- roads and development rights --------------------------------------------------------------------------------------

class RoadWorkIn(CamelModel):
    road_key: Optional[str] = Field(default=None, max_length=120)
    name: Optional[str] = Field(default=None, max_length=200)
    geometry: Optional[Dict[str, Any]] = None
    width_m: Optional[float] = Field(default=None, gt=0, le=200)
    planned_width_m: float = Field(gt=0, le=200)
    reason: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("geometry")
    @classmethod
    def _line(cls, v):
        return _shape(v, ("LineString", "MultiLineString"))


class TdrIn(CamelModel):
    holder: str = Field(min_length=3, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    why: Literal["HERITAGE", "WATER", "AMENITY"]
    number: Optional[str] = Field(default=None, max_length=80)
    land_sqm: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    land_value: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    deed_no: str = Field(min_length=3, max_length=40)
    note: Optional[str] = Field(default=None, max_length=1000)


class TdrTransferIn(CamelModel):
    to: str = Field(min_length=3, max_length=200)
    mobile: str = Field(pattern=MOBILE)
    sqm: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    deed_no: str = Field(min_length=3, max_length=80)


class TdrUseIn(CamelModel):
    tdr_no: str = Field(min_length=3, max_length=40)
    app_no: str = Field(min_length=3, max_length=40)
    sqm: Optional[Decimal] = Field(default=None, gt=0, max_digits=12, decimal_places=2)
