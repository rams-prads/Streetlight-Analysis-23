"""Request bodies for Module 4 (Finance & Accounting), mounted at /api/v1/fin."""
import datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional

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


# ------------------------------------------------------------------------------------------------
# Phase 3, money out
# ------------------------------------------------------------------------------------------------

class VendorIn(CamelModel):
    kind: Literal["SUPPLIER", "CONTRACTOR", "ADVOCATE", "UTILITY", "EMPLOYEE", "OTHER"]
    name: str = Field(..., min_length=3, max_length=150)
    pan: Optional[str] = Field(None, max_length=10)
    gstin: Optional[str] = Field(None, max_length=15)
    address: Optional[str] = Field(None, max_length=300)
    mobile: Optional[str] = Field(None, max_length=15, pattern=r"^([0-9]{10})?$")
    email: Optional[str] = Field(None, max_length=150)
    bank_name: Optional[str] = Field(None, max_length=120)
    account_number: Optional[str] = Field(None, max_length=30, pattern=r"^([0-9]{6,30})?$")
    ifsc: Optional[str] = Field(None, max_length=11)
    tds_rule_id: Optional[str] = None
    gst_tds: bool = False


class BlockIn(CamelModel):
    blocked: bool
    reason: str = Field(..., min_length=5, max_length=300)


class RuleIn(CamelModel):
    code: str = Field(..., min_length=2, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=150)
    category: Literal["INCOME_TAX", "GST_TDS", "LABOUR_CESS", "RETENTION", "OTHER"]
    section: Optional[str] = Field(None, max_length=30)
    basis: Literal["GROSS", "TAXABLE"] = "TAXABLE"
    rate: Decimal = Field(..., ge=0, le=100, max_digits=7, decimal_places=3)
    threshold: Decimal = Field(Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    bill_types: List[str] = Field(default_factory=list)
    head_id: str
    is_active: bool = True


class BillSetupIn(CamelModel):
    overspend: Literal["BLOCK", "ESCALATE", "OFF"]
    creditor_head_id: str
    checklist: Dict[str, List[str]] = Field(default_factory=dict)
    reason: str = Field(..., min_length=5, max_length=300)


class BudgetCreate(CamelModel):
    year_id: str


class BudgetLineIn(CamelModel):
    fund_id: str
    account_head_id: str
    function_id: str
    amount: Decimal = Field(..., ge=0, max_digits=16, decimal_places=2)
    note: Optional[str] = Field(None, max_length=300)


class BudgetImport(CamelModel):
    csv: str = Field(..., min_length=10, max_length=2_000_000, description="Columns: fund,code,function,amount")


class ResolutionIn(CamelModel):
    reference: str = Field(..., min_length=2, max_length=80)
    date: datetime.date


class ReappropriationIn(CamelModel):
    fund_id: str
    from_head_id: str
    from_function_id: str
    to_head_id: str
    to_function_id: str
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    reason: str = Field(..., min_length=5, max_length=500)


class CommitmentIn(CamelModel):
    kind: Literal["WORK_ORDER", "PURCHASE_ORDER", "SANCTION"]
    reference: str = Field(..., min_length=2, max_length=80)
    vendor_id: str
    fund_id: str
    account_head_id: str
    function_id: str
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    order_date: datetime.date
    description: str = Field(..., min_length=5, max_length=500)
    over_budget_reason: Optional[str] = Field(None, max_length=500)


class BillLineIn(CamelModel):
    account_head_id: str
    function_id: str
    ward_id: Optional[str] = None
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    description: Optional[str] = Field(None, max_length=300)


class BillDeductionIn(CamelModel):
    rule_id: str
    amount: Decimal = Field(..., ge=0, max_digits=16, decimal_places=2)


class BillRecoveryIn(CamelModel):
    advance_id: str
    amount: Decimal = Field(..., ge=0, max_digits=16, decimal_places=2)


class BillFigures(CamelModel):
    """What the deductions, recoveries, net amount and budget check are worked out from."""
    bill_type: Literal["WORKS", "SUPPLY", "LEGAL", "ENERGY", "SCHEME", "IMPREST", "OTHER"]
    vendor_id: str
    commitment_id: Optional[str] = None
    imprest_id: Optional[str] = None
    fund_id: str
    gst_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    lines: List[BillLineIn] = Field(..., min_length=1, max_length=50)
    # only the figures the preparer changed (and any hand-entered recovery); the rest are as the rules work them out
    deductions: Optional[List[BillDeductionIn]] = None
    recoveries: Optional[List[BillRecoveryIn]] = None


class BillIn(BillFigures):
    invoice_no: str = Field(..., min_length=1, max_length=60)
    invoice_date: datetime.date
    received_date: datetime.date
    narration: str = Field(..., min_length=5, max_length=500)
    grn_ref: Optional[str] = Field(None, max_length=80)
    document_ref: Optional[str] = Field(None, max_length=120)
    adjust_reason: Optional[str] = Field(None, max_length=500)
    over_budget_reason: Optional[str] = Field(None, max_length=500)
    submit: bool = False


class BillPassIn(CamelModel):
    confirmed: List[str] = Field(default_factory=list, description="The pre-audit points checked")
    remark: Optional[str] = Field(None, max_length=500)


class AdvanceIn(CamelModel):
    kind: Literal["MOBILISATION", "SUPPLIER", "STAFF", "IMPREST"]
    vendor_id: str
    fund_id: str
    function_id: str
    head_id: str
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    recovery_percent: Decimal = Field(Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    purpose: str = Field(..., min_length=5, max_length=500)
    reference: Optional[str] = Field(None, max_length=80)
    due_date: Optional[datetime.date] = None


class AdvanceReturnIn(CamelModel):
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    received_on: datetime.date
    money_head_id: str
    reference: Optional[str] = Field(None, max_length=80)


class PaymentItemIn(CamelModel):
    kind: Literal["BILL", "ADVANCE", "DEDUCTION", "REFUND"]
    ref_id: str
    payee_name: Optional[str] = Field(None, max_length=150)
    account_number: Optional[str] = Field(None, max_length=30, pattern=r"^([0-9]{6,30})?$")
    ifsc: Optional[str] = Field(None, max_length=11)


class PaymentIn(CamelModel):
    bank_account_id: str
    mode: Literal["E_PAYMENT", "CHEQUE", "TREASURY"]
    instrument_no: Optional[str] = Field(None, max_length=60)
    narration: str = Field(..., min_length=5, max_length=500)
    items: List[PaymentItemIn] = Field(..., min_length=1, max_length=100)


class PaymentResultIn(CamelModel):
    item_ids: List[str] = Field(..., min_length=1, max_length=100)
    paid: bool
    paid_on: datetime.date
    utr: Optional[str] = Field(None, max_length=60)
    failure_reason: Optional[str] = Field(None, max_length=300)


# ------------------------------------------------------------------------------------------------
# Phase 4: bank statements, closing and statements
# ------------------------------------------------------------------------------------------------

class StatementIn(CamelModel):
    bank_account_id: str
    date_from: datetime.date = Field(..., alias="from")
    date_to: datetime.date = Field(..., alias="to")
    opening_balance: Decimal = Field(..., max_digits=16, decimal_places=2)
    closing_balance: Decimal = Field(..., max_digits=16, decimal_places=2)
    csv: str = Field("", max_length=2_000_000, description="Columns: date,description,reference,withdrawal,deposit")
    file_name: Optional[str] = Field(None, max_length=150)


class MatchIn(CamelModel):
    bank_account_id: str
    statement_line_ids: List[str] = Field(default_factory=list, max_length=200)
    entry_ids: List[str] = Field(default_factory=list, max_length=200)


class BankEntryIn(CamelModel):
    head_id: str
    function_id: str
    narration: str = Field(..., min_length=5, max_length=500)


class ReconciliationIn(CamelModel):
    bank_account_id: str
    as_of: datetime.date
    note: Optional[str] = Field(None, max_length=500)


class CloseSetupIn(CamelModel):
    require_reconciliation: bool
    bill_cutoff: str = Field(..., pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")
    provision_head_id: Optional[str] = None
    reason: str = Field(..., min_length=5, max_length=500)


class AccrualIn(CamelModel):
    voucher_date: datetime.date
    fund_id: str
    narration: str = Field(..., min_length=5, max_length=1000)
    reference: Optional[str] = Field(None, max_length=80)
    lines: List[VoucherLineIn] = Field(..., min_length=2, max_length=100)


class ProvisionIn(CamelModel):
    bill_ids: List[str] = Field(..., min_length=1, max_length=200)


class YearCloseIn(CamelModel):
    note: Optional[str] = Field(None, max_length=500)


class CashFlowSetupIn(CamelModel):
    investing: List[str] = Field(default_factory=list, max_length=200)
    financing: List[str] = Field(default_factory=list, max_length=200)
    non_cash: List[str] = Field(default_factory=list, max_length=200)


class NotesIn(CamelModel):
    year_id: str
    text: str = Field("", max_length=20000)

