"""Requests for concessions, rainwater certificates, language preference and the cut-over check (SRS PTX-FR-003, 015, 022, 037)."""
import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import Field, model_validator

from app.schemas.ptx import CamelModel


class ConcessionIn(CamelModel):
    upin: str
    kind: Literal["CONCESSION", "SCHEME"] = "CONCESSION"
    name: str = Field(min_length=3, max_length=160)
    percent: float = Field(gt=0, le=100)
    valid_from: datetime.date
    valid_to: Optional[datetime.date] = None
    document_ref: str = Field(min_length=3, max_length=200)
    scheme_ref: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = None

    @model_validator(mode="after")
    def _check(self):
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("The last date must be on or after the first date.")
        if self.kind == "SCHEME" and not (self.scheme_ref or "").strip():
            raise ValueError("Give the scheme application number.")
        return self


class ConcessionRenew(CamelModel):
    valid_to: datetime.date
    document_ref: str = Field(min_length=3, max_length=200)


class RainwaterIn(CamelModel):
    upin: str
    status: Literal["CERTIFIED", "MISSING"]
    certificate_no: Optional[str] = Field(default=None, max_length=80)
    valid_to: Optional[datetime.date] = None
    note: Optional[str] = None

    @model_validator(mode="after")
    def _check(self):
        if self.status == "CERTIFIED" and not (self.certificate_no or "").strip():
            raise ValueError("Give the certificate number.")
        if self.status == "MISSING" and len((self.note or "").strip()) < 5:
            raise ValueError("Say why a rainwater structure is required here.")
        return self


class ContactPrefIn(CamelModel):
    number: Optional[str] = None  # property number and mobile, when set by the citizen
    mobile: str = Field(min_length=10, max_length=15)
    language: str = Field(min_length=2, max_length=5)
    channel: Optional[Literal["SMS", "WHATSAPP"]] = None


class CutoverRow(CamelModel):
    ward_number: int
    assessments: int = Field(ge=0)
    annual_demand: Decimal = Field(ge=0)
    arrears: Decimal
    collection: Decimal = Decimal("0")


class CutoverIn(CamelModel):
    source: str = Field(min_length=3, max_length=120)
    as_of: datetime.date
    rows: List[CutoverRow] = Field(min_length=1, max_length=500)


class CutoverSign(CamelModel):
    note: str = Field(min_length=5)


class RevisionPreview(CamelModel):
    rate_table_id: str
    ward_ids: List[str] = Field(default_factory=list)
