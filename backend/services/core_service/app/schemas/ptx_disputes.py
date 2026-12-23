"""Module 1 (PTX) request schemas for show-cause notices, disputes, setbacks and surrenders."""
import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import Field, model_validator

from app.schemas.property import CamelModel
from app.schemas.ptx import FloorIn, PropertyDetailsIn


class ShowCauseCreate(CamelModel):
    """A notice asked for by an officer. Give the record it belongs to: a recovery case, an application or a property."""
    purpose: Literal["RECOVERY", "BACK_ASSESSMENT", "UNDER_DECLARATION", "SETBACK_PENALTY"]
    case_no: Optional[str] = None
    application_no: Optional[str] = None
    upin: Optional[str] = None
    grounds: Optional[str] = Field(default=None, max_length=2000)


class ShowCauseIssue(CamelModel):
    grounds: str = Field(min_length=15, max_length=2000)
    reply_days: Optional[int] = Field(default=None, ge=7, le=60)


class ShowCauseReply(CamelModel):
    text: str = Field(min_length=10, max_length=4000)
    documents: List[str] = Field(default_factory=list, max_length=10)
    mobile_number: Optional[str] = None


class HearingSet(CamelModel):
    at: datetime.datetime
    place: str = Field(min_length=3, max_length=200)


class HearingRecord(CamelModel):
    attended: bool
    note: str = Field(min_length=5, max_length=4000)


class ShowCauseDecision(CamelModel):
    outcome: Literal["CONFIRMED", "REDUCED", "DROPPED"]
    order_text: str = Field(min_length=10, max_length=4000)
    amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)  # a reduced penalty
    effective_from: Optional[datetime.date] = None  # earlier years: charge from this later date instead


class CourtCaseCreate(CamelModel):
    upin: str
    authority: str = Field(min_length=3, max_length=160)
    external_no: str = Field(min_length=2, max_length=80)
    subject: str = Field(min_length=10, max_length=2000)
    held_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    application_no: Optional[str] = None
    next_hearing_on: Optional[datetime.date] = None


class DisputeEvent(CamelModel):
    kind: Literal["HEARING", "STAY", "STAY_LIFTED", "ORDER", "HOLD"]
    note: str = Field(min_length=3, max_length=2000)
    on: Optional[datetime.date] = None  # hearing date, or the day the stay starts or ends
    until: Optional[datetime.date] = None
    order_no: Optional[str] = Field(default=None, max_length=80)
    amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def complete(self):
        if self.kind == "HEARING" and not self.on:
            raise ValueError("Give the hearing date.")
        if self.kind in ("STAY", "ORDER") and not (self.order_no or "").strip():
            raise ValueError("Give the order number.")
        if self.kind == "HOLD" and self.amount is None:
            raise ValueError("Give the amount to hold out of recovery.")
        return self


class DisputeClose(CamelModel):
    outcome: Literal["ALLOWED", "PARTLY_ALLOWED", "REJECTED", "SETTLED", "WITHDRAWN"]
    order_no: Optional[str] = Field(default=None, max_length=80)
    note: str = Field(min_length=5, max_length=2000)
    effective_from: Optional[datetime.date] = None
    property: Optional[PropertyDetailsIn] = None  # the corrected details, when the order changes the assessment
    floors: Optional[List[FloorIn]] = None


class ReferralIn(CamelModel):
    note: str = Field(min_length=5, max_length=2000)


class ReferralAnswer(CamelModel):
    answer: Literal["REGULARISED", "TO_BE_REMOVED", "NO_DEVIATION"]
    reference_no: str = Field(min_length=2, max_length=80)
    note: str = Field(min_length=5, max_length=2000)
    measured_setback_ft: Optional[float] = Field(default=None, ge=0, le=500)


class SurrenderIn(CamelModel):
    upin: str
    road_name: str = Field(min_length=2, max_length=150)
    area_sqyd: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    surrendered_on: datetime.date
    compensation: Literal["TDR", "CASH", "SETBACK_RELAXATION", "NONE"]
    reference_no: Optional[str] = Field(default=None, max_length=80)
    relaxed_setback_ft: Optional[float] = Field(default=None, ge=0, le=500)  # the smaller setback now allowed, when that is the compensation
    documents: List[str] = Field(min_length=1, max_length=10)
