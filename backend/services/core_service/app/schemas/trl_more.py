"""Request bodies for what was added to Trade Licences after its six phases."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import Field

from .trl import CamelModel, EnterpriseIn, RegistrationIn, SpotIn  # noqa: F401

MOBILE = r"^[6-9][0-9]{9}$"


class EnterpriseCheckIn(CamelModel):
    found: bool
    note: Optional[str] = Field(None, max_length=500)


class WindowRow(CamelModel):
    """One application as the state single window sends it."""
    window_ref: str = Field(..., min_length=3, max_length=60)
    trade_code: str = Field(..., min_length=2, max_length=30)
    trade_name: str = Field(..., min_length=3, max_length=200)
    applicant: str = Field(..., min_length=3, max_length=150)
    mobile: str = Field(..., pattern=MOBILE)
    property_number: str = Field(..., min_length=3, max_length=60)
    tenure: Literal["OWN", "RENT"] = "OWN"
    area_sqft: int = Field(0, ge=0, le=10000000)
    units: int = Field(0, ge=0, le=10000)
    road_width_ft: float = Field(0, ge=0, le=1000)
    kind: str = Field("INDUSTRY", pattern=r"^[A-Z_]{2,20}$")
    scale: Optional[Literal["MICRO", "SMALL", "MEDIUM", "LARGE"]] = None
    udyam_no: Optional[str] = Field(None, max_length=40)
    startup_no: Optional[str] = Field(None, max_length=40)
    registrations: List[RegistrationIn] = Field(default_factory=list, max_length=10)


class WindowLoadIn(CamelModel):
    rows: List[Dict[str, Any]] = Field(..., min_length=1, max_length=500)


class AutoRenewIn(CamelModel):
    on: bool


class OptionsIn(CamelModel):
    """How renewals, GST and a certificate of vending are set, from a date."""
    effective_from: datetime.date
    auto_renewal: bool
    max_years: int = Field(..., ge=1, le=5)
    remind_days: List[int] = Field(..., min_length=1, max_length=5)
    auto_pay_days: int = Field(..., ge=1, le=90)
    gst: Dict[str, Decimal] = Field(default_factory=dict)
    vending_fee: Decimal = Field(..., ge=0, le=100000, max_digits=8, decimal_places=2)
    reason: str = Field(..., min_length=5, max_length=500)


class NomineeIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=150)
    relation: Literal["SPOUSE", "CHILD"]
    mobile: Optional[str] = Field(None, pattern=MOBILE)


class SurveyIn(CamelModel):
    """A vendor counted in the street."""
    name: str = Field(..., min_length=3, max_length=150)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    goods: str = Field(..., min_length=2, max_length=120)
    kind: Literal["STATIONARY", "MOBILE", "TIME_SHARED"]
    place: str = Field(..., min_length=3, max_length=200)
    timing: str = Field(..., min_length=3, max_length=80)
    since_year: Optional[int] = Field(None, ge=1940, le=2100)
    zone: Optional[str] = Field(None, max_length=20)
    is_woman: bool = False
    social: Literal["GENERAL", "SC", "ST", "OBC", "MINORITY"] = "GENERAL"
    has_disability: bool = False
    photo_ref: str = Field(..., pattern=r"^[0-9a-f]{32}\.(jpg|png|webp)$")
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    accuracy_m: Optional[int] = Field(None, ge=0, le=100000)
    nominee: Optional[NomineeIn] = None


class CounterMoneyIn(CamelModel):
    mode: Literal["CASH", "UPI", "CARD"]
    idempotency_key: str = Field(..., min_length=8, max_length=80)


class PassOnIn(CamelModel):
    """The certificate passes to the nominee: why, and the paper seen."""
    reason: Literal["DEATH", "DISABILITY"]
    note: str = Field(..., min_length=5, max_length=500)


class MemberIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=150)
    role: Literal["CHAIR", "OFFICIAL", "VENDOR", "CIVIL"]
    is_woman: bool = False
    term_to: Optional[datetime.date] = None


class MeetingIn(CamelModel):
    on_date: datetime.date
    place: str = Field(..., min_length=3, max_length=200)
    agenda: List[str] = Field(..., min_length=1, max_length=20)


class DecisionRow(CamelModel):
    text: str = Field(..., min_length=10, max_length=1000)
    reason: str = Field(..., min_length=10, max_length=1000)
    zone: Optional[str] = Field(None, max_length=20)


class MeetingHeldIn(CamelModel):
    present: List[str] = Field(..., min_length=1, max_length=60)   # member ids
    minutes: str = Field(..., min_length=10, max_length=5000)
    decisions: List[DecisionRow] = Field(default_factory=list, max_length=20)


class CharterRow(CamelModel):
    promise: str = Field(..., min_length=5, max_length=300)
    days: Optional[int] = Field(None, ge=0, le=365)


class CharterIn(CamelModel):
    items: List[CharterRow] = Field(..., min_length=1, max_length=30)


class SocialAuditIn(CamelModel):
    on_date: datetime.date
    auditor: str = Field(..., min_length=3, max_length=200)
    vendors_heard: int = Field(0, ge=0, le=100000)
    findings: List[str] = Field(default_factory=list, max_length=30)


class FindingDoneIn(CamelModel):
    action: str = Field(..., min_length=5, max_length=500)


class ClaimApplicationIn(CamelModel):
    application_no: str = Field(..., min_length=3, max_length=30)
    mobile: str = Field(..., pattern=MOBILE)
