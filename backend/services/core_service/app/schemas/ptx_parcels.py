"""Requests for parcel numbers, builder projects, part-uses, road facts, guest accommodation and occupancy certificates."""
import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import Field, model_validator

from app.schemas.ptx import CamelModel, PartyIn


class UlpinIn(CamelModel):
    ulpin: str = Field(pattern=r"^[A-Za-z0-9]{14}$")
    source: str = Field(min_length=3, max_length=200)


class StateNumberIn(CamelModel):
    number: str = Field(min_length=4, max_length=40)
    reason: str = Field(min_length=5)


class CutLine(CamelModel):
    start: List[float] = Field(min_length=2, max_length=2)  # longitude, latitude
    end: List[float] = Field(min_length=2, max_length=2)


class SplitPreview(CamelModel):
    upin: str
    lines: List[CutLine] = Field(default_factory=list, max_length=10)  # none yet: the whole plot, to start drawing on


class MergePreview(CamelModel):
    upins: List[str] = Field(min_length=2, max_length=20)


class BuilderUnitIn(CamelModel):
    unit_no: str = Field(min_length=1, max_length=30)
    floor_no: int = Field(ge=-2, le=60)
    usage_code: str
    construction_code: str
    builtup_sqft: float = Field(gt=0)


class BuilderProjectIn(CamelModel):
    upin: str
    name: str = Field(min_length=3, max_length=150)
    common_area_sqft: float = Field(default=0, ge=0)
    share_rule: Optional[Literal["BY_AREA", "EQUAL"]] = None
    units: List[BuilderUnitIn] = Field(min_length=2, max_length=500)


class UnitSaleIn(CamelModel):
    deed_no: str = Field(min_length=2, max_length=120)
    deed_date: datetime.date
    buyers: List[PartyIn] = Field(min_length=1)


class SegmentIn(CamelModel):
    upin: str
    kind: Literal["PART", "ROOFTOP"] = "PART"
    floor_no: int = Field(ge=-2, le=60)
    area_sqft: float = Field(gt=0)
    usage_code: str = ""
    rooftop_type: Optional[str] = None
    occupancy: Literal["OWNER", "TENANT"] = "TENANT"
    occupant: str = Field(min_length=2, max_length=150)
    occupant_mobile: Optional[str] = None
    licence_no: Optional[str] = Field(default=None, max_length=40)
    start_on: datetime.date
    end_on: Optional[datetime.date] = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "PART" and not self.usage_code:
            raise ValueError("Choose what this part is used for.")
        if self.kind == "ROOFTOP" and not self.rooftop_type:
            raise ValueError("Choose the kind of rooftop installation.")
        if self.end_on and self.end_on <= self.start_on:
            raise ValueError("The last date must be after the first date.")
        return self


class SegmentEnd(CamelModel):
    reason: str = Field(min_length=5)


class RoadDerive(CamelModel):
    ward_ids: List[str] = Field(default_factory=list)


class RoadOverride(CamelModel):
    road_name: Optional[str] = Field(default=None, max_length=150)
    width_ft: float = Field(gt=0, le=500)
    is_corner: bool = False
    frontage_ft: Optional[float] = Field(default=None, gt=0, le=5000)
    reason: str = Field(min_length=10)
    photo: Optional[str] = None


class RoadRevise(CamelModel):
    upins: List[str] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5)


class AccommodationIn(CamelModel):
    upin: str
    mobile: Optional[str] = None
    kind: str = Field(min_length=2, max_length=20)
    rooms: int = Field(ge=1, le=1000)
    beds: int = Field(ge=1, le=5000)
    floor_no: int = Field(ge=-2, le=60)
    area_sqft: float = Field(gt=0)
    started_on: datetime.date
    note: Optional[str] = None


class AccommodationDecision(CamelModel):
    accept: bool
    note: str = Field(min_length=3)
    area_sqft: Optional[float] = Field(default=None, gt=0)  # what the officer measured, when different


class ListingIn(CamelModel):
    platform: str = Field(min_length=2, max_length=60)
    listing_ref: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=3, max_length=200)
    rooms: Optional[int] = Field(default=None, ge=1)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    upin: Optional[str] = None


class ListingBatch(CamelModel):
    listings: List[ListingIn] = Field(min_length=1, max_length=200)


class ListingClear(CamelModel):
    note: str = Field(min_length=5)


class OccupancyOpen(CamelModel):
    """What an officer fills in when the certificate alone is not enough to start the assessment."""
    ward_id: Optional[str] = None
    upin: Optional[str] = None  # the vacant plot the building stands on
    usage_code: Optional[str] = None
    construction_code: Optional[str] = None


class OccupancyClose(CamelModel):
    reason: str = Field(min_length=5)


Shape = Dict[str, Any]
