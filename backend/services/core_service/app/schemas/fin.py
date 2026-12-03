"""Request bodies for Module 4 (Finance & Accounting), mounted at /api/v1/fin."""
import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)


class HeadCreate(CamelModel):
    code: str = Field(..., min_length=3, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=200)
    head_type: Literal["INCOME", "EXPENSE", "LIABILITY", "ASSET"]
    parent_code: Optional[str] = Field(None, max_length=20)
    is_posting: bool = True
    kind: str = Field("", max_length=20)


class HeadUpdate(CamelModel):
    name: str = Field(..., min_length=3, max_length=200)
    parent_code: Optional[str] = Field(None, max_length=20)
    is_posting: bool = True
    kind: str = Field("", max_length=20)
    is_active: bool = True


class HeadImport(CamelModel):
    csv: str = Field(..., min_length=10, max_length=2_000_000, description="Columns: code,name,type,parentCode,posting,kind")
    official: bool = Field(False, description="True when this is the city's own chart, which retires the sample one")
    reason: str = Field(..., min_length=5, max_length=500)


class CodeNameCreate(CamelModel):
    code: str = Field(..., min_length=1, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=120)


class CodeNameUpdate(CamelModel):
    name: str = Field(..., min_length=3, max_length=120)
    is_active: bool = True


class YearCreate(CamelModel):
    start_year: int = Field(..., ge=2000, le=2100, description="2026 for the year April 2026 to March 2027")


class ReasonBody(CamelModel):
    reason: str = Field(..., min_length=5, max_length=500)


class OptionalRemark(CamelModel):
    remark: Optional[str] = Field(None, max_length=500)


class VoucherLineIn(CamelModel):
    account_head_id: str
    function_id: str
    ward_id: Optional[str] = None
    debit: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    credit: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    narration: Optional[str] = Field(None, max_length=300)


class VoucherIn(CamelModel):
    voucher_type: Literal["JOURNAL", "RECEIPT", "PAYMENT", "CONTRA"]
    fund_id: str
    voucher_date: datetime.date
    narration: str = Field(..., min_length=5, max_length=1000)
    reference: Optional[str] = Field(None, max_length=80)
    lines: List[VoucherLineIn] = Field(..., min_length=2, max_length=200)
    submit: bool = Field(False, description="Send for approval as soon as it is saved")


class ReversalIn(CamelModel):
    reversal_date: datetime.date
    reason: str = Field(..., min_length=5, max_length=500)


class OpeningIn(CamelModel):
    fund_id: str
    year_id: str
    function_id: str = Field(..., description="Function used for rows that do not name one")
    csv: str = Field(..., min_length=10, max_length=2_000_000, description="Columns: code,debit,credit")
    reference: Optional[str] = Field(None, max_length=80)


class PostingSetupIn(CamelModel):
    begin_date: Optional[datetime.date] = None
    module: Optional[Literal["PTX", "WTR"]] = None
    fund_id: Optional[str] = None
    function_id: Optional[str] = None
    remittance_bank_id: Optional[str] = None
    online_bank_id: Optional[str] = None


class LinkSwitch(CamelModel):
    enabled: bool


class MapIn(CamelModel):
    module: Literal["PTX", "WTR"]
    source_code: str = Field(..., max_length=60)
    account_head_id: str


class BankAccountIn(CamelModel):
    account_head_id: str
    fund_id: str
    bank_name: str = Field(..., min_length=2, max_length=120)
    branch: Optional[str] = Field(None, max_length=120)
    account_number: str = Field(..., min_length=6, max_length=30, pattern=r"^[0-9]+$")
    ifsc: str = Field(..., pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    is_active: bool = True


class BankDepositIn(CamelModel):
    module: Literal["PTX", "WTR"]
    close_ids: List[str] = Field(..., min_length=1, max_length=100)
    bank_account_id: str
    deposit_date: datetime.date
    challan_no: str = Field(..., min_length=2, max_length=60)
    deposited_cash: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    deposited_cheques: Decimal = Field(Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class DepositConfirmIn(CamelModel):
    credit_date: datetime.date
    credited_amount: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class SettlementIn(CamelModel):
    module: Literal["PTX", "WTR"]
    upto: datetime.date
    bank_account_id: str
    settlement_date: datetime.date
    bank_reference: str = Field(..., min_length=3, max_length=60)
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)


class DepositIn(CamelModel):
    kind: Literal["EARNEST", "SECURITY", "RETENTION", "OTHER"]
    party_name: str = Field(..., min_length=3, max_length=150)
    purpose: str = Field(..., min_length=5, max_length=300)
    reference: Optional[str] = Field(None, max_length=80)
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    received_on: datetime.date
    fund_id: str
    function_id: str
    money_head_id: str
    liability_head_id: str


class DepositEntryIn(CamelModel):
    kind: Literal["REFUND", "FORFEIT"]
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    entry_date: datetime.date
    reason: str = Field(..., min_length=5, max_length=300)
    function_id: str
    account_head_id: str = Field(..., description="Cash or bank account for a refund; income account for a forfeiture")
