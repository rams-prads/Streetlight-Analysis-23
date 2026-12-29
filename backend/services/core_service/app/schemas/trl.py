"""Request bodies for the Trade Licences API (Module 5). JSON keys are camelCase, as the console sends them."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)


class TradeClassCreate(CamelModel):
    code: str = Field(..., min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    name: str = Field(..., min_length=3, max_length=120)
    basis: Literal["AREA_ROAD", "AREA_SCALE", "PER_UNIT"]
    unit: Optional[str] = Field(None, max_length=20)
    examples: Optional[str] = Field(None, max_length=200)


class TradeClassUpdate(CamelModel):
    name: str = Field(..., min_length=3, max_length=120)
    unit: Optional[str] = Field(None, max_length=20)
    examples: Optional[str] = Field(None, max_length=200)
    is_active: bool = True


class CategoryCreate(CamelModel):
    code: str = Field(..., min_length=2, max_length=30, pattern=r"^[A-Za-z0-9\-]+$")
    name: str = Field(..., min_length=3, max_length=150)
    class_code: str = Field(..., min_length=1, max_length=10)
    risk: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    is_general: bool = True
    decide_days: int = Field(0, ge=0, le=90)


class CategoryUpdate(CamelModel):
    name: str = Field(..., min_length=3, max_length=150)
    class_code: str = Field(..., min_length=1, max_length=10)
    risk: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    is_general: bool = True
    decide_days: int = Field(0, ge=0, le=90)
    is_active: bool = True


class ScheduleSave(CamelModel):
    effective_from: datetime.date
    reference: str = Field(..., min_length=3, max_length=200)
    rules: Dict[str, Any]
    note: Optional[str] = Field(None, max_length=1000)


# ------------------------------------------------------------------------------------------------
# Phase 2: applications, payment and the desk
# ------------------------------------------------------------------------------------------------

class RegistrationIn(CamelModel):
    kind: str = Field(..., pattern=r"^[A-Z_]{2,20}$")
    number: str = Field(..., min_length=3, max_length=60)
    valid_to: Optional[datetime.date] = None


class DocumentIn(CamelModel):
    name: str = Field(..., min_length=2, max_length=120)
    ref: str = Field(..., pattern=r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")
    # which of the papers the city asks for this is, from the application's requirements
    code: Optional[str] = Field(None, pattern=r"^[A-Z_]{2,30}$")


class SpotIn(CamelModel):
    """Where in the building: WHOLE for an ordinary shop, or the code of what a part holds (SRS TRL-FR-002)."""
    kind: str = Field("WHOLE", pattern=r"^[A-Z_]{2,20}$")
    floor_no: Optional[int] = Field(None, ge=-3, le=100)
    on_roof: bool = False


class EnterpriseIn(CamelModel):
    """An industry, small service business, startup, IT office or home business (TRL-FR-020)."""
    kind: str = Field(..., pattern=r"^[A-Z_]{2,20}$")
    scale: Optional[Literal["MICRO", "SMALL", "MEDIUM", "LARGE"]] = None
    startup_no: Optional[str] = Field(None, max_length=40)


class ApplicationIn(CamelModel):
    kind: Literal["NEW", "PART_AREA", "TEMPORARY"] = "NEW"
    category_id: Optional[str] = Field(None, max_length=36)
    trade_name: str = Field(..., min_length=3, max_length=200)
    activity: Optional[str] = Field(None, max_length=200)
    property_number: Optional[str] = Field(None, max_length=60)
    tenure: Optional[Literal["OWN", "RENT"]] = None
    area_sqft: int = Field(0, ge=0, le=10000000)
    road_width_ft: float = Field(0, ge=0, le=1000)
    units: int = Field(0, ge=0, le=10000)
    is_msme: bool = False
    udyam_no: Optional[str] = Field(None, max_length=40)
    spot: Optional[SpotIn] = None
    enterprise: Optional[EnterpriseIn] = None
    # the business's GST number (GSTIN), when it is registered for GST
    gstin: Optional[str] = Field(None, max_length=20)
    # what kind of business holds the licence, and its PAN
    constitution: Optional[str] = Field(None, pattern=r"^[A-Z_]{2,20}$")
    pan: Optional[str] = Field(None, max_length=12)
    ward_id: Optional[str] = Field(None, max_length=36)
    place_note: Optional[str] = Field(None, max_length=200)
    temp_from: Optional[datetime.date] = None
    temp_to: Optional[datetime.date] = None
    mobile: str = Field(..., pattern=r"^[6-9][0-9]{9}$")
    registrations: List[RegistrationIn] = Field(default_factory=list, max_length=10)
    documents: List[DocumentIn] = Field(default_factory=list, max_length=12)
    declarations: List[str] = Field(default_factory=list, max_length=10)
    note: Optional[str] = Field(None, max_length=1000)


class PayIn(CamelModel):
    mode: Literal["UPI", "CARD", "NETBANKING"]
    idempotency_key: str = Field(..., min_length=8, max_length=80)
    years: int = Field(1, ge=1, le=5)  # a renewal may pay for several licence years where the city allows it


class NoteIn(CamelModel):
    text: str = Field(..., min_length=3, max_length=2000)


class DecisionIn(CamelModel):
    decision: Literal["APPROVE", "RETURN", "REJECT"]
    note: Optional[str] = Field(None, max_length=2000)
    conditions: List[str] = Field(default_factory=list, max_length=10)


class ResendIn(CamelModel):
    note: str = Field(..., min_length=3, max_length=1000)


class GstIn(CamelModel):
    """The business's GST number for a licence; empty takes it off."""
    gstin: Optional[str] = Field(None, max_length=20)


class LicenceClaim(CamelModel):
    licence_no: str = Field(..., min_length=3, max_length=30)
    mobile: str = Field(..., pattern=r"^[6-9][0-9]{9}$")


# ------------------------------------------------------------------------------------------------
# Phase 3: renewals, changes and hearings
# ------------------------------------------------------------------------------------------------

class CounterPayIn(CamelModel):
    mode: Literal["CASH", "UPI", "CARD"]
    idempotency_key: str = Field(..., min_length=8, max_length=80)
    years: int = Field(1, ge=1, le=5)


class DayCloseIn(CamelModel):
    declared_cash: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)


class DayCloseVerifyIn(CamelModel):
    received_cash: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class ChangeIn(CamelModel):
    kind: Literal["CHANGE", "SHIFT", "SURRENDER"]
    category_id: Optional[str] = Field(None, max_length=36)
    trade_name: Optional[str] = Field(None, min_length=3, max_length=200)
    owner_name: Optional[str] = Field(None, min_length=3, max_length=150)
    area_sqft: Optional[int] = Field(None, ge=1, le=10000000)
    units: Optional[int] = Field(None, ge=1, le=10000)
    road_width_ft: Optional[float] = Field(None, gt=0, le=1000)
    property_number: Optional[str] = Field(None, max_length=60)
    tenure: Optional[Literal["OWN", "RENT"]] = None
    spot: Optional[SpotIn] = None
    close_from: Optional[datetime.date] = None
    note: str = Field(..., min_length=10, max_length=1000)
    documents: List[DocumentIn] = Field(default_factory=list, max_length=12)


class ShowCauseIn(CamelModel):
    reason: str = Field(..., min_length=5, max_length=300)
    proposal: Literal["SUSPEND", "CANCEL"]
    found: str = Field(..., min_length=10, max_length=2000)


class PetitionIn(CamelModel):
    year: int = Field(..., ge=2000, le=2100)
    text: str = Field(..., min_length=20, max_length=2000)


class RecommendIn(CamelModel):
    recommendation: Literal["KEEP", "REDUCE", "WAIVE"]
    percent: Optional[int] = Field(None, ge=0, le=200)
    note: str = Field(..., min_length=10, max_length=2000)


class CaseDecisionIn(CamelModel):
    decision: Literal["DROP", "SUSPEND", "CANCEL", "KEEP", "REDUCE", "WAIVE"]
    percent: Optional[int] = Field(None, ge=0, le=200)
    note: str = Field(..., min_length=10, max_length=2000)


class CaseNoteIn(CamelModel):
    text: str = Field(..., min_length=3, max_length=2000)


# ---- phase 4: inspections, unlicensed trades and the monthly drive ---------------------------------------------------

class ChecklistAnswer(CamelModel):
    question: str = Field(..., min_length=3, max_length=200)
    ok: bool


class PhotoIn(CamelModel):
    name: str = Field("Photo", min_length=1, max_length=120)
    ref: str = Field(..., min_length=10, max_length=80)
    # when and where the photo was taken, when the phone knew
    taken_at: Optional[datetime.datetime] = None
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)


class InspectionReportIn(CamelModel):
    """An inspector's report from the place: the checklist for a licensed trade, or what was found at a suspected place."""
    answers: List[ChecklistAnswer] = Field(default_factory=list, max_length=30)
    result: Optional[Literal["TRADING", "NOT_A_TRADE", "NOT_FOUND"]] = None
    category_id: Optional[str] = Field(None, max_length=36)
    sign_text: Optional[str] = Field(None, max_length=150)
    note: Optional[str] = Field(None, max_length=2000)
    photos: List[PhotoIn] = Field(default_factory=list, max_length=10)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    # proof of the visit (GIS phase G5): how precise the position is, why the report is sent from away, and whether the shop
    # on the map should move to this position
    accuracy_m: Optional[int] = Field(None, ge=0, le=100000)
    away_reason: Optional[str] = Field(None, max_length=500)
    move_shop: bool = False
    # the road's width measured at a trade charged by its road (GIS phase G3)
    road_width_ft: Optional[float] = Field(None, gt=0, le=1000)


class RoadWidthIn(CamelModel):
    """The width of the road in front, as measured at the place."""
    width_ft: float = Field(..., gt=0, le=1000)


class VisitWhereIn(CamelModel):
    """A phone position to check against a visit's shop, before the report is sent."""
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    accuracy_m: Optional[int] = Field(None, ge=0, le=100000)


class InspectionAssignIn(CamelModel):
    inspector: str = Field(..., min_length=3, max_length=150)
    due_on: datetime.date


class DrivePlaceIn(CamelModel):
    ref: str = Field(..., min_length=3, max_length=30)
    add: bool = True


class SuspectCloseIn(CamelModel):
    reason: str = Field(..., min_length=5, max_length=1000)


# ---- phase 5: street vending -----------------------------------------------------------------------------------------

class ZoneChangeIn(CamelModel):
    """A change to a zone, made by a decision of the Town Vending Committee."""
    kind: Literal["FREE", "RESTRICTED", "NONE"]
    spots: int = Field(..., ge=0, le=5000)
    hours: str = Field(..., min_length=3, max_length=150)
    decided_on: datetime.date
    decision: str = Field(..., min_length=10, max_length=1000)


class VendActionIn(CamelModel):
    """A warning, a fine or a seizure in the street. `vendor` is a certificate or survey number; a vendor not counted is named."""
    kind: Literal["WARNING", "FINE", "SEIZURE"]
    vendor: Optional[str] = Field(None, max_length=30)
    vendor_name: Optional[str] = Field(None, max_length=150)
    zone_id: Optional[str] = Field(None, max_length=36)
    place: str = Field(..., min_length=3, max_length=200)
    fine_code: Optional[str] = Field(None, max_length=30)
    reason: Optional[str] = Field(None, max_length=200)
    items: List[str] = Field(default_factory=list, max_length=20)
    perishable: bool = False
    note: Optional[str] = Field(None, max_length=1000)
    # where the officer stood, when the phone knew (GIS phase G4)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[int] = Field(None, ge=0, le=100000)


class FinePayIn(CamelModel):
    mode: Literal["CASH", "UPI", "CARD"]
    idempotency_key: str = Field(..., min_length=8, max_length=80)


class GasCheckIn(CamelModel):
    ok: bool
    note: Optional[str] = Field(None, max_length=1000)


class MovedIn(CamelModel):
    vendor_id: str = Field(..., min_length=10, max_length=36)


# ---- trades on the map (GIS phase G1) ----

class PlaceIn(CamelModel):
    kind: str
    ref: str = Field(..., min_length=1, max_length=40)
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    #: PIN when dropped on the map; GPS when it is the phone's position at the place
    how: str = "PIN"
    accuracy_m: Optional[int] = Field(None, ge=0, le=5000)


class DriveAreaIn(CamelModel):
    """A drive picked on the City Map: a drawn area (its corners as [lng, lat]) or whole wards."""
    ring: Optional[List[List[float]]] = Field(None, min_length=3, max_length=200)
    ward_ids: List[str] = Field(default_factory=list, max_length=100)
    dry_run: bool = True


class VendPointIn(CamelModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


class ZoneShapeIn(CamelModel):
    """A vending zone's outline: its corners as [lng, lat]."""
    ring: List[List[float]] = Field(..., min_length=3, max_length=200)


class SpotLineIn(CamelModel):
    """The line a zone's spots are laid out along, as [lng, lat] corners."""
    line: List[List[float]] = Field(..., min_length=2, max_length=100)


class ZoneImportIn(CamelModel):
    """GeoJSON features of zone outlines and spots from the city's survey."""
    features: List[Dict[str, Any]] = Field(..., min_length=1, max_length=2000)
