"""Module 3 (GRV) request schemas. JSON keys are camelCase via CamelModel (AGENTS.md 3.1)."""
import datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import Field, field_validator, model_validator

from app.schemas.property import CamelModel

Channel = Literal["PORTAL", "APP", "WALK_IN", "CALL_CENTRE", "WHATSAPP", "EMAIL", "LETTER", "SOCIAL_MEDIA"]
Priority = Literal["NORMAL", "HIGH", "URGENT"]
IdentityMethod = Literal["ACCOUNT", "OTP", "ID_SEEN", "NONE"]
TicketAction = Literal["ASSIGN", "START", "RESOLVE", "TRANSFER", "SET_PRIORITY", "REJECT", "MERGE", "NOTE", "REOPEN", "SET_PLACE", "SET_TOPIC", "HAND_OVER"]
RequestType = Literal["COMPLAINT", "SERVICE_REQUEST", "INFORMATION", "SUGGESTION"]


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
    subcategory_code: Optional[str] = Field(None, max_length=40, description="Left empty, the words decide, or none is set")
    asset_code: Optional[str] = Field(None, max_length=20, description="From a QR code: gives the place, and limits what it can be about")
    subject_no: Optional[str] = Field(None, max_length=60, description="The property or water consumer number it is about, if they know it")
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
    petition: Optional["PetitionIn"] = Field(None, description="Came as a written petition, with its scanned letter")
    referral: Optional["ReferralIn"] = Field(None, description="Sent by a representative in the register, with their letter")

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


class StatusFind(CamelModel):
    """One "where does it stand" question (SRS GRV-FR-025)."""
    number: str = Field(..., min_length=3, max_length=60, description="Property, consumer, licence, application, complaint or RTI number")
    mobile: Optional[str] = Field(None, description="Needed from a citizen when the record is not under their own sign-in")
    channel: Literal["WALK_IN", "CALL_CENTRE"] = "WALK_IN"

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


class ArticlePaper(CamelModel):
    en: str = Field(..., min_length=2, max_length=200)
    te: Optional[str] = Field(None, max_length=300)


class ArticleIn(CamelModel):
    """An article of the knowledge base (SRS GRV-FR-026)."""
    kind: Literal["FAQ", "GUIDE", "CHECKLIST"] = "FAQ"
    department_code: Optional[str] = Field(None, max_length=30)
    module_code: Optional[str] = Field(None, max_length=10, description="The service whose page the reader goes to next")
    title_en: str = Field(..., min_length=5, max_length=200)
    title_te: Optional[str] = Field(None, max_length=300)
    body_en: str = Field(..., min_length=10, max_length=5000)
    body_te: Optional[str] = Field(None, max_length=8000)
    documents: List[ArticlePaper] = Field(default_factory=list, max_length=30)
    keywords: List[str] = Field(default_factory=list, max_length=40, description="Words people use when they ask this, in either language")
    published: bool = False
    answers_question_id: Optional[str] = Field(None, description="The question to the assistant this was written for")

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v):
        if any(len(k) > 60 for k in v):
            raise ValueError("Keep each word or phrase under 60 letters.")
        return v


class ArticleVoteIn(CamelModel):
    helpful: bool


class ChatAsk(CamelModel):
    text: str = Field(..., min_length=2, max_length=500)
    language: Literal["en", "te"] = "en"

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Type your question.")
        return v


def _at_least(n: int, message: str):
    def check(cls, v: str) -> str:
        v = v.strip()
        if len(v) < n:
            raise ValueError(message)
        return v
    return classmethod(check)


class PreventiveOrderIn(CamelModel):
    """Work to stop a hotspot (SRS GRV-FR-028)."""
    work: str = Field(..., max_length=2000)
    due_on: datetime.date
    given_to: Optional[str] = Field(None, max_length=150)
    _work = field_validator("work")(_at_least(10, "Say what is to be done (10 letters or more)."))


class PreventiveDone(CamelModel):
    note: str = Field(..., max_length=2000)
    photo_ref: Optional[str] = Field(None, max_length=80)
    _note = field_validator("note")(_at_least(5, "Say what was done (5 letters or more)."))


class HotspotDismiss(CamelModel):
    reason: str = Field(..., max_length=500)
    _reason = field_validator("reason")(_at_least(5, "Say why no work is needed (5 letters or more)."))


class SuggestionSendIn(CamelModel):
    department_code: str = Field(..., max_length=30)
    note: Optional[str] = Field(None, max_length=500)


class SuggestionReplyIn(CamelModel):
    """The city's answer to a suggestion (SRS GRV-FR-027)."""
    outcome: Literal["ADOPTED", "CONSIDERED", "DECLINED"]
    text: str = Field(..., max_length=2000)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 10:
            raise ValueError("Tell the citizen what will be done, or why not (10 letters or more).")
        return v


class SurveyOption(CamelModel):
    en: str = Field(..., min_length=1, max_length=120)
    te: Optional[str] = Field(None, max_length=200)


class SurveyQuestion(CamelModel):
    type: Literal["FACES", "CHOICE", "TEXT"]
    en: str = Field(..., min_length=5, max_length=250)
    te: Optional[str] = Field(None, max_length=400)
    options: List[SurveyOption] = Field(default_factory=list, max_length=8)


class SurveyIn(CamelModel):
    title_en: str = Field(..., min_length=5, max_length=200)
    title_te: Optional[str] = Field(None, max_length=300)
    intro_en: Optional[str] = Field(None, max_length=500)
    intro_te: Optional[str] = Field(None, max_length=700)
    questions: List[SurveyQuestion] = Field(..., min_length=1, max_length=12)
    ward_ids: List[str] = Field(default_factory=list, max_length=500, description="Empty: every ward")
    target_per_ward: int = Field(30, ge=1, le=10000)
    opens_on: datetime.date
    closes_on: datetime.date


class SurveyAnswerIn(CamelModel):
    ward_id: str = Field(..., max_length=36)
    answers: Dict[str, int | str] = Field(..., max_length=20, description="Question id: a face, the number of a choice, or text")
    channel: Literal["DOORSTEP", "CALL"] = "DOORSTEP"
    mobile: Optional[str] = Field(None, description="Staff asking someone: only used to stop a second answer")

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


Office = Literal["COUNCILLOR", "MAYOR", "MLA", "MLC", "MP", "MINISTER", "OTHER"]


class RepresentativeIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=120)
    office: Office
    area: Optional[str] = Field(None, max_length=120)
    ward_id: Optional[str] = None
    address: Optional[str] = Field(None, max_length=500)
    mobile: Optional[str] = None
    email: Optional[str] = Field(None, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _squash(v)

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


class ReferralIn(CamelModel):
    representative_id: str
    letter_no: Optional[str] = Field(None, max_length=80)
    letter_date: Optional[datetime.date] = None
    letter_ref: Optional[str] = Field(None, max_length=80)


class LetterIn(CamelModel):
    sent_by: Literal["HAND", "POST", "EMAIL"]
    note: Optional[str] = Field(None, max_length=1000)


class PetitionIn(CamelModel):
    letter_ref: str = Field(..., min_length=5, max_length=80, description="The scanned petition, from /uploads")
    letter_date: Optional[datetime.date] = None
    day_id: Optional[str] = Field(None, description="A grievance day to be heard on")


class ScheduleIn(CamelModel):
    day_id: str


class GrievanceDayIn(CamelModel):
    held_on: datetime.date
    starts_at: str = Field(..., pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    place: str = Field(..., min_length=3, max_length=200)
    presiding: str = Field(..., min_length=1, max_length=150)
    seats: int = Field(..., ge=1, le=100)
    minutes_each: int = Field(..., ge=2, le=60)
    note: Optional[str] = Field(None, max_length=500)

    @field_validator("place")
    @classmethod
    def _place(cls, v: str) -> str:
        return _squash(v)


class CancelDayIn(CamelModel):
    reason: str = Field(..., min_length=5, max_length=500)


class HearingIn(CamelModel):
    result: Literal["HEARD", "ABSENT"]
    direction: Optional[str] = Field(None, max_length=2000)
    report_wanted: bool = True
    report_due: Optional[datetime.date] = None

    @model_validator(mode="after")
    def _said(self):
        if self.result == "HEARD" and len((self.direction or "").strip()) < 5:
            raise ValueError("Write what is to be done (5 letters or more).")
        return self


class AskReportIn(CamelModel):
    direction: str = Field(..., min_length=5, max_length=2000)
    report_due: Optional[datetime.date] = None


class ReportIn(CamelModel):
    report: str = Field(..., min_length=10, max_length=5000)
    file_ref: Optional[str] = Field(None, max_length=80)


class ReportReviewIn(CamelModel):
    result: Literal["ACCEPTED", "RETURNED"]
    note: Optional[str] = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _why(self):
        if self.result == "RETURNED" and len((self.note or "").strip()) < 5:
            raise ValueError("Say what is missing (5 letters or more).")
        return self


class TicketActionIn(CamelModel):
    action: TicketAction
    remark: Optional[str] = Field(None, max_length=2000)
    assign_to: Optional[str] = Field(None, max_length=150)
    department_code: Optional[str] = Field(None, max_length=30)
    category_code: Optional[str] = Field(None, max_length=40)
    subcategory_code: Optional[str] = Field(None, max_length=40)
    priority: Optional[Priority] = None
    is_vip: Optional[bool] = None
    vip_reference: Optional[str] = Field(None, max_length=200)
    into_ticket_no: Optional[str] = Field(None, max_length=40)
    photo_ref: Optional[str] = Field(None, max_length=80)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    photo_taken_at: Optional[datetime.datetime] = Field(None, description="When the photo was taken, by the device's clock")
    subject_no: Optional[str] = Field(None, max_length=60, description="The property or consumer number the owning module needs")


class HandoffRuleIn(CamelModel):
    subcategory_code: Optional[str] = Field(None, max_length=40, description="Empty: the whole kind")
    module_code: Literal["WTR", "PTX", "UCH", "TPL"]
    work_code: str = Field(..., max_length=40)


class HandoffRulesIn(CamelModel):
    """Which module works on one kind of complaint (SRS GRV-FR-011). An empty list: its own department does."""
    rules: List[HandoffRuleIn] = Field(default_factory=list, max_length=50)


class ExtensionIn(CamelModel):
    hours: float = Field(..., gt=0, le=720)
    reason: str = Field(..., min_length=5, max_length=1000)


class DecisionIn(CamelModel):
    decision: Literal["APPROVE", "REJECT"]
    remark: Optional[str] = Field(None, max_length=1000)


class FeedbackIn(CamelModel):
    level: Literal["HAPPY", "NEUTRAL", "UNHAPPY"]
    comment: Optional[str] = Field(None, max_length=1000)


class TouchFeedbackIn(FeedbackIn):
    """How a payment or an application went (SRS GRV-FR-030)."""
    kind: Literal["PAYMENT", "APPLICATION"]
    reference: str = Field(..., min_length=3, max_length=60)


class CounterVisitIn(FeedbackIn):
    module_code: str = Field(..., max_length=10)
    ward_id: Optional[str] = Field(None, max_length=36)


class CommitteePlacedIn(CamelModel):
    placed_on: datetime.date
    resolution_no: Optional[str] = Field(None, max_length=80)
    remarks: Optional[str] = Field(None, max_length=2000)


class ReopenIn(CamelModel):
    reason: str = Field(..., min_length=5, max_length=1000)


class AuditIn(CamelModel):
    method: Literal["CALL", "VISIT"]
    result: Literal["PASSED", "FAILED", "NO_ANSWER"]
    remark: Optional[str] = Field(None, max_length=1000)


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


def _squash(v: Optional[str]) -> Optional[str]:
    return " ".join(v.split()) if v is not None else None


class KindRuleIn(CamelModel):
    """The rules of one kind of complaint (SRS GRV-FR-009)."""
    request_type: RequestType = "COMPLAINT"
    module_code: Optional[str] = Field(None, max_length=20)
    sla_hours: int = Field(..., ge=1, le=2160)
    default_priority: Priority = "NORMAL"
    on_site: bool = Field(True, description="Proved by photos before and after, taken at the place")
    escalation: List[str] = Field(default_factory=list, max_length=10, description="Empty: the department's own chain")
    keywords: Optional[List[str]] = Field(None, max_length=60, description="Words that point to it; left out, unchanged")
    is_active: bool = True


class KindCreate(KindRuleIn):
    department_code: str = Field(..., max_length=30)
    name_en: str = Field(..., min_length=3, max_length=120)
    name_te: Optional[str] = Field(None, max_length=160)

    _names = field_validator("name_en", "name_te")(classmethod(lambda cls, v: _squash(v)))


class SubcategoryIn(CamelModel):
    name_en: str = Field(..., min_length=3, max_length=120)
    name_te: Optional[str] = Field(None, max_length=160)
    request_type: Optional[RequestType] = Field(None, description="Empty: the kind's own")
    sla_hours: Optional[int] = Field(None, ge=1, le=2160, description="Empty: the kind's own")
    keywords: List[str] = Field(default_factory=list, max_length=40)
    is_active: bool = True

    _names = field_validator("name_en", "name_te")(classmethod(lambda cls, v: _squash(v)))


class AssetIn(CamelModel):
    """A thing with a QR code (SRS GRV-FR-007). The sort is given once, when it is added."""
    type_code: Optional[str] = Field(None, max_length=40)
    name: str = Field(..., min_length=3, max_length=150)
    ward_id: Optional[str] = Field(None, max_length=50, description="Left empty, found from the place")
    address: Optional[str] = Field(None, max_length=500)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    is_active: bool = True

    _names = field_validator("name", "address")(classmethod(lambda cls, v: _squash(v) or None if v is not None else None))


class AssetTypeIn(CamelModel):
    name_en: str = Field(..., min_length=3, max_length=120)
    name_te: Optional[str] = Field(None, max_length=160)
    category_codes: List[str] = Field(..., min_length=1, max_length=30)
    is_active: bool = True

    _names = field_validator("name_en", "name_te")(classmethod(lambda cls, v: _squash(v)))


class AssetTypeCreate(AssetTypeIn):
    prefix: str = Field(..., pattern=r"^\s*[A-Za-z]{2,4}\s*$", description="The letters its codes start with")


class DepartmentUpdate(CamelModel):
    officer_username: Optional[str] = Field(None, max_length=150)
    field_usernames: Optional[List[str]] = None
    ward_assignees: Optional[Dict[str, str]] = None
    escalation: Optional[List[str]] = None
    is_active: Optional[bool] = None


# ---- Right to Information (GRV-G20..G25) ----
class GuaranteeServiceIn(CamelModel):
    """One kind of complaint under the services guarantee law: its time limit and the penalty for each day late."""
    days: int = Field(..., ge=1, le=3650)
    penalty_per_day: Decimal = Field(..., ge=0, max_digits=12, decimal_places=2)
    penalty_max: Decimal = Field(..., ge=0, max_digits=12, decimal_places=2)
    is_active: bool = True


class GuaranteeDecisionIn(CamelModel):
    decision: Literal["IMPOSED", "WAIVED"]
    amount: Optional[Decimal] = Field(None, gt=0, max_digits=12, decimal_places=2, description="Left empty, the penalty worked out from the days late")
    reason: Optional[str] = Field(None, max_length=2000)
    order_ref: Optional[str] = Field(None, max_length=80)


RtiChannel = Literal["PORTAL", "WALK_IN", "POST", "EMAIL", "STATE_PORTAL"]
RtiAction = Literal["ROUTE", "TRANSFER_OUT", "ASK_COPY_FEE", "REPLY", "NOTE"]
FeeMode = Literal["ONLINE", "CASH", "DEMAND_DRAFT", "POSTAL_ORDER", "COURT_FEE_STAMP"]


class RtiDocument(CamelModel):
    ref: str = Field(..., max_length=80)
    name: str = Field(..., min_length=1, max_length=150)


class RtiCreate(CamelModel):
    channel: RtiChannel = "PORTAL"
    applicant_name: str = Field(..., min_length=2, max_length=150)
    address: str = Field(..., min_length=10, max_length=500, description="Where the reply is posted, if it is posted")
    mobile: Optional[str] = None
    email: Optional[str] = Field(None, max_length=150)
    subject: str = Field(..., min_length=5, max_length=200)
    information: str = Field(..., min_length=20, max_length=5000)
    life_liberty: bool = False
    is_bpl: bool = False
    bpl_card_no: Optional[str] = Field(None, max_length=40)
    bpl_proof_ref: Optional[str] = Field(None, max_length=80)
    unit_code: Optional[str] = Field(None, max_length=30, description="Left empty, the RTI cell routes it from its words")
    fee_mode: Optional[FeeMode] = Field(None, description="Counter only: the fee was taken in this form")
    fee_reference: Optional[str] = Field(None, max_length=80, description="Counter only: receipt, draft or postal order number")
    received_on: Optional[datetime.date] = Field(None, description="Staff only: the day it reached the office, when that was earlier")
    portal_registration_no: Optional[str] = Field(None, max_length=60, description="STATE_PORTAL only: the state portal's number")

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)

    @field_validator("information", "subject", "applicant_name")
    @classmethod
    def _squash(cls, v: str) -> str:
        return " ".join(v.split())


class RtiPayIn(CamelModel):
    kind: Literal["APPLICATION", "COPIES"] = "APPLICATION"
    mode: FeeMode = "ONLINE"
    reference: Optional[str] = Field(None, max_length=80)


class RtiActionIn(CamelModel):
    action: RtiAction
    remark: Optional[str] = Field(None, max_length=5000)
    unit_code: Optional[str] = Field(None, max_length=30)
    transfer_to: Optional[str] = Field(None, max_length=200)
    pages: Optional[int] = Field(None, ge=1, le=100000)
    decision: Optional[Literal["GRANTED", "PARTLY", "REFUSED"]] = None
    grounds: Optional[List[str]] = None
    documents: Optional[List[RtiDocument]] = None
    third_parties_given: Optional[List[str]] = Field(None, description="Ids of the third parties whose information is given in a PARTLY reply")


class RtiThirdPartyIn(CamelModel):
    name: str = Field(..., min_length=2, max_length=150)
    address: str = Field(..., min_length=10, max_length=500, description="Where the notice is posted")
    mobile: Optional[str] = None
    email: Optional[str] = Field(None, max_length=150)
    information: str = Field(..., min_length=10, max_length=2000)

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v):
        return clean_mobile(v)


class RtiThirdPartyAnswerIn(CamelModel):
    response: Literal["AGREES", "OBJECTS"]
    text: Optional[str] = Field(None, max_length=2000)
    received_on: Optional[datetime.date] = None


class RtiPenaltyIn(CamelModel):
    officer_username: str = Field(..., max_length=150)
    amount: Decimal = Field(..., ge=0, max_digits=12, decimal_places=2)
    days: Optional[int] = Field(None, ge=1, le=3650)
    disciplinary: bool = False
    order_ref: str = Field(..., min_length=2, max_length=80)
    order_date: datetime.date
    reason: str = Field(..., min_length=10, max_length=2000)


class RtiPenaltyStatusIn(CamelModel):
    status: Literal["RECOVERED", "STAYED", "SET_ASIDE", "IMPOSED"]
    on: datetime.date
    reference: str = Field(..., min_length=2, max_length=120, description="Challan or order number")


class RtiReturnFileIn(CamelModel):
    on: datetime.date
    reference: str = Field(..., min_length=2, max_length=120, description="The letter or acknowledgement number")
    remarks: Optional[str] = Field(None, max_length=2000)


class RtiInputIn(CamelModel):
    department_code: str = Field(..., max_length=30)
    question: str = Field(..., min_length=10, max_length=2000)
    due_on: Optional[datetime.date] = Field(None, description="Earlier or later than the usual days, but before the reply is due")


class RtiInputAnswerIn(CamelModel):
    held: bool = Field(True, description="False when the department does not hold the information")
    answer: str = Field(..., min_length=3, max_length=5000)
    documents: List[RtiDocument] = Field(default_factory=list, max_length=20)


class RtiAppealIn(CamelModel):
    level: Literal[1, 2]
    grounds: str = Field(..., min_length=10, max_length=5000)
    delay_reason: Optional[str] = Field(None, max_length=2000)


class RtiAppealActionIn(CamelModel):
    action: Literal["HEARING", "EXTEND", "DECIDE", "SIC_UPDATE"]
    remark: Optional[str] = Field(None, max_length=5000)
    hearing_at: Optional[str] = Field(None, description="ISO date and time, India time")
    decision: Optional[Literal["ALLOWED", "PARTLY", "DISMISSED"]] = None
    order_ref: Optional[str] = Field(None, max_length=80)
    sic_status: Optional[str] = Field(None, max_length=40)


class RtiUnitUpdate(CamelModel):
    pio_username: Optional[str] = Field(None, max_length=150)
    apio_usernames: Optional[List[str]] = None
    appellate_username: Optional[str] = Field(None, max_length=150)
    subjects_en: Optional[str] = Field(None, max_length=1000)
    keywords: Optional[List[str]] = None
    is_active: Optional[bool] = None


class RtiDisclosureUpdate(CamelModel):
    summary: Optional[str] = Field(None, max_length=5000)
    document_ref: Optional[str] = Field(None, max_length=80)
    link: Optional[str] = Field(None, max_length=300)
    unit_code: Optional[str] = Field(None, max_length=30)
    published: Optional[bool] = None
    reviewed: bool = Field(False, description="Marks it reviewed today, so the next review is due in a year")
