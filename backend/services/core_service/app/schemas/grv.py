"""Module 3 (GRV) request schemas. JSON keys are camelCase via CamelModel (AGENTS.md 3.1)."""
from typing import Dict, List, Literal, Optional

from pydantic import Field, field_validator

from app.schemas.property import CamelModel

Channel = Literal["PORTAL", "APP", "WALK_IN", "CALL_CENTRE", "WHATSAPP", "EMAIL", "LETTER", "SOCIAL_MEDIA"]
Priority = Literal["NORMAL", "HIGH", "URGENT"]
IdentityMethod = Literal["ACCOUNT", "OTP", "ID_SEEN", "NONE"]
TicketAction = Literal["ASSIGN", "START", "RESOLVE", "TRANSFER", "SET_PRIORITY", "REJECT", "MERGE", "NOTE", "REOPEN"]


def clean_mobile(value: Optional[str]) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10 or digits[0] not in "6789":
        raise ValueError("Enter a 10-digit mobile number that starts with 6, 7, 8 or 9.")
    return digits


class TicketCreate(CamelModel):
    channel: Channel = "PORTAL"
    category_code: Optional[str] = Field(None, max_length=40, description="Left empty, the complaint is classified from its words")
    description: str = Field(..., min_length=10, max_length=2000)
    complainant_name: Optional[str] = Field(None, max_length=150)
    mobile: Optional[str] = None
    email: Optional[str] = Field(None, max_length=150)
    verification_token: Optional[str] = Field(None, max_length=64, description="From /verify/check: the mobile was confirmed by OTP")
    id_seen: bool = Field(False, description="Counter staff saw an identity document")
    ward_id: Optional[str] = None
    address: Optional[str] = Field(None, max_length=500)
    landmark: Optional[str] = Field(None, max_length=200)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    photo_ref: Optional[str] = Field(None, max_length=80)
    priority: Optional[Priority] = None
    is_vip: bool = False
    vip_reference: Optional[str] = Field(None, max_length=200)

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)

    @field_validator("description")
    @classmethod
    def _description(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 10:
            raise ValueError("Say what the problem is in a sentence (10 letters or more).")
        return v


class TicketActionIn(CamelModel):
    action: TicketAction
    remark: Optional[str] = Field(None, max_length=2000)
    assign_to: Optional[str] = Field(None, max_length=150)
    department_code: Optional[str] = Field(None, max_length=30)
    category_code: Optional[str] = Field(None, max_length=40)
    priority: Optional[Priority] = None
    is_vip: Optional[bool] = None
    vip_reference: Optional[str] = Field(None, max_length=200)
    into_ticket_no: Optional[str] = Field(None, max_length=40)
    photo_ref: Optional[str] = Field(None, max_length=80)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)


class ExtensionIn(CamelModel):
    hours: float = Field(..., gt=0, le=720)
    reason: str = Field(..., min_length=5, max_length=1000)


class DecisionIn(CamelModel):
    decision: Literal["APPROVE", "REJECT"]
    remark: Optional[str] = Field(None, max_length=1000)


class FeedbackIn(CamelModel):
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)


class ReopenIn(CamelModel):
    reason: str = Field(..., min_length=5, max_length=1000)


class AuditIn(CamelModel):
    result: Literal["PASSED", "FAILED"]
    remark: str = Field(..., min_length=3, max_length=1000)


class OtpSend(CamelModel):
    mobile: str

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


class OtpCheck(CamelModel):
    mobile: str
    code: str = Field(..., min_length=4, max_length=8)

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


class CategoryUpdate(CamelModel):
    sla_hours: Optional[int] = Field(None, ge=1, le=2160)
    default_priority: Optional[Priority] = None
    is_active: Optional[bool] = None
    name_en: Optional[str] = Field(None, max_length=120)
    name_te: Optional[str] = Field(None, max_length=160)
    keywords: Optional[List[str]] = None


class DepartmentUpdate(CamelModel):
    officer_username: Optional[str] = Field(None, max_length=150)
    field_usernames: Optional[List[str]] = None
    ward_assignees: Optional[Dict[str, str]] = None
    escalation: Optional[List[str]] = None
    is_active: Optional[bool] = None
