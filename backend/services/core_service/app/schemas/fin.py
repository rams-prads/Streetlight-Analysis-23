"""Request bodies for Module 4 (Finance & Accounting), mounted at /api/v1/fin."""
import datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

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
    functionary_id: Optional[str] = None
    office_id: Optional[str] = Field(None, description="Left out: the office of the account or ward, else head office")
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
    module: Optional[Literal["PTX", "WTR", "TRL", "UCH", "TPL", "BPM", "FNC"]] = None
    fund_id: Optional[str] = None
    function_id: Optional[str] = None
    remittance_bank_id: Optional[str] = None
    online_bank_id: Optional[str] = None


class LinkSwitch(CamelModel):
    enabled: bool


class MapIn(CamelModel):
    module: Literal["PTX", "WTR", "TRL", "UCH", "TPL", "BPM", "FNC"]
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
    module: Literal["PTX", "WTR", "TRL", "UCH", "TPL", "BPM", "FNC"]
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
    module: Literal["PTX", "WTR", "TRL", "UCH", "TPL", "BPM", "FNC"]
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
    grn_ref: Optional[str] = Field(None, max_length=80)  # the goods received notes it pays for


class BillIn(BillFigures):
    invoice_no: str = Field(..., min_length=1, max_length=60)
    invoice_date: datetime.date
    received_date: datetime.date
    narration: str = Field(..., min_length=5, max_length=500)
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
    kind: Literal["BILL", "ADVANCE", "DEDUCTION", "REFUND", "SALARY", "PAYDED", "LOANPRIN", "LOANINT", "GSTTAX", "BONDPRIN", "BONDINT",
                  "STAFFDUE", "LABCESS"]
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


# ------------------------------------------------------------------------------------------------
# Phase 5: grants, payroll, assets, loans, investments, stock and GST
# ------------------------------------------------------------------------------------------------

Amount = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=2)]
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]


class GrantIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=200)
    source: Literal["CENTRAL", "STATE", "OTHER"]
    nature: Literal["REVENUE", "CAPITAL"]
    sanction_ref: str = Field(..., min_length=2, max_length=80)
    sanction_date: datetime.date
    amount: Amount
    bank_account_id: str
    unspent_head_id: str
    used_head_id: str
    conditions: Optional[str] = Field(None, max_length=4000)
    valid_until: Optional[datetime.date] = None


class ReleaseIn(CamelModel):
    release_date: datetime.date
    amount: Amount
    reference: str = Field(..., min_length=2, max_length=80)
    already_in_books: bool = False


class GrantUseIn(CamelModel):
    voucher_line_ids: List[str] = Field(..., min_length=1, max_length=100)
    project: str = Field(..., min_length=3, max_length=200)


class PeriodIn(CamelModel):
    date_from: datetime.date = Field(..., alias="from")
    date_to: datetime.date = Field(..., alias="to")


class PayrollIn(CamelModel):
    month: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    fund_id: str
    reference: str = Field(..., min_length=2, max_length=80)
    csv: str = Field(..., min_length=10, max_length=2_000_000,
                     description="Columns: type,function,account,amount,employeeNo,name,bankAccount,ifsc")
    over_budget_reason: Optional[str] = Field(None, max_length=500)


class DeductionCodeIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=30, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=120)
    head_id: str
    payee: str = Field("", max_length=150)
    remit: bool = True


class PayrollSetupIn(CamelModel):
    salary_payable_head_id: str
    deductions: List[DeductionCodeIn] = Field(..., min_length=1, max_length=60)


class AssetClassIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=120)
    asset_head_id: str
    accumulated_head_id: str
    expense_head_id: str
    life_years: int = Field(..., ge=0, le=200)
    salvage_percent: Decimal = Field(Decimal("0"), ge=0, le=95, decimal_places=2)
    is_active: bool = True


class AssetSetupIn(CamelModel):
    cwip_head_id: str
    reserve_head_id: str
    gain_head_id: str
    loss_head_id: str


class AssetIn(CamelModel):
    name: str = Field(..., min_length=3, max_length=200)
    class_id: str
    fund_id: str
    function_id: str
    ward_id: Optional[str] = None
    location: Optional[str] = Field(None, max_length=200)
    external_ref: Optional[str] = Field(None, max_length=80)
    acquired_on: datetime.date
    in_use_from: datetime.date
    source: Literal["OPENING", "SPENDING"]
    cost: Optional[Decimal] = Field(None, gt=0, max_digits=16, decimal_places=2)
    accumulated: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    voucher_line_ids: List[str] = Field(default_factory=list, max_length=100)


class ImproveIn(CamelModel):
    voucher_line_ids: List[str] = Field(..., min_length=1, max_length=100)
    remark: str = Field(..., min_length=3, max_length=300)


class RevalueIn(CamelModel):
    new_value: Amount
    reason: str = Field(..., min_length=5, max_length=300)


class DisposeIn(CamelModel):
    disposal_date: datetime.date
    proceeds: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    money_head_id: Optional[str] = None
    reason: str = Field(..., min_length=5, max_length=300)


class MonthIn(CamelModel):
    month: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class LoanIn(CamelModel):
    lender: str = Field(..., min_length=3, max_length=150)
    sanction_ref: str = Field(..., min_length=2, max_length=80)
    fund_id: str
    function_id: str
    loan_head_id: str
    interest_head_id: str
    principal: Amount
    rate: Rate
    drawn_on: datetime.date
    instalments: int = Field(..., ge=1, le=480)
    every_months: Literal[1, 3, 6, 12]
    first_due: datetime.date
    bank_account_id: Optional[str] = Field(None, description="Where the money was received; empty if already in the books")


class InvestmentIn(CamelModel):
    institution: str = Field(..., min_length=3, max_length=150)
    reference: str = Field(..., min_length=2, max_length=80)
    function_id: str
    head_id: str
    income_head_id: str
    amount: Amount
    rate: Rate
    invested_on: datetime.date
    matures_on: datetime.date
    bank_account_id: str
    already_in_books: bool = False


class InvestmentReceiptIn(CamelModel):
    received_on: datetime.date
    principal: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    interest: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    bank_account_id: str


class DateIn(CamelModel):
    on: datetime.date


class AheadSetupIn(CamelModel):
    free_fund_ids: List[str] = Field(default_factory=list, max_length=50)
    safety_line: Optional[Decimal] = Field(None, ge=0, le=Decimal("100000000000"))
    pay_within_days: int = Field(7, ge=1, le=60)


class TreasurySetupIn(CamelModel):
    interest_payable_head_id: str
    interest_receivable_head_id: str


class StockItemIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=30, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=150)
    unit: str = Field(..., min_length=1, max_length=20)
    stock_head_id: str
    expense_head_id: str


class StockLoadIn(CamelModel):
    csv: str = Field(..., min_length=10, max_length=2_000_000, description="Columns: date,item,type,quantity,value,reference,function")


class StockSetupIn(CamelModel):
    fund_id: str
    function_id: str


class GstSetupIn(CamelModel):
    gstin: str = Field(..., min_length=15, max_length=15)
    legal_name: str = Field(..., min_length=3, max_length=200)
    e_invoice: bool = False
    cgst_head_id: str
    sgst_head_id: str
    igst_head_id: str
    receivable_head_id: str
    credit_head_id: str


class GstServiceIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=30, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=150)
    sac: str = Field(..., pattern=r"^[0-9]{4,8}$")
    treatment: Literal["EXEMPT", "FORWARD", "REVERSE"]
    rate: Rate = Decimal("0")
    income_head_id: str
    fund_id: str
    function_id: str
    is_active: bool = True


class TaxInvoiceIn(CamelModel):
    service_id: str
    invoice_date: datetime.date
    recipient_name: str = Field(..., min_length=3, max_length=150)
    recipient_gstin: Optional[str] = Field(None, max_length=15)
    place_of_supply: Optional[str] = Field(None, pattern=r"^[0-9]{2}$")
    description: str = Field(..., min_length=5, max_length=500)
    taxable: Amount
    module_ref: Optional[str] = Field(None, max_length=80)


class IrnIn(CamelModel):
    irn: str = Field(..., min_length=10, max_length=70)


class TaxReceiptIn(CamelModel):
    received_on: datetime.date
    amount: Amount
    money_head_id: str
    reference: Optional[str] = Field(None, max_length=80)


class CreditIn(CamelModel):
    bill_ids: List[str] = Field(..., min_length=1, max_length=100)


class CreditMatchIn(CamelModel):
    csv: str = Field(..., min_length=10, max_length=2_000_000, description="Columns: gstin,invoiceNo,taxable,tax")


class FilingIn(CamelModel):
    month: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    acknowledgement: str = Field(..., min_length=3, max_length=60)


class CertificateIn(CamelModel):
    month: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    vendor_id: str


# ------------------------------------------------------------------------------------------------
# Phase 6: audit, publication, rating, bonds and the health index
# ------------------------------------------------------------------------------------------------

class SampleIn(CamelModel):
    date_from: datetime.date = Field(..., alias="from")
    date_to: datetime.date = Field(..., alias="to")
    above: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2, description="0: no amount is taken whole")
    random_count: int = Field(..., ge=0, le=200)


class SampleCheckIn(CamelModel):
    in_order: bool
    remark: Optional[str] = Field(None, max_length=1000)
    title: Optional[str] = Field(None, max_length=200, description="For a query: its heading")


class ParaIn(CamelModel):
    source: Literal["INTERNAL", "STATUTORY", "CAG"]
    audit_year: str = Field(..., pattern=r"^[0-9]{4}-[0-9]{2}$")
    reference: Optional[str] = Field(None, max_length=80)
    title: str = Field(..., min_length=5, max_length=200)
    details: str = Field(..., min_length=10, max_length=5000)
    category: Literal["PAYMENT", "RECEIPT", "PROCEDURE", "RECORDS", "LOSS"]
    amount: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    raised_on: datetime.date
    reply_due: Optional[datetime.date] = None
    assigned_to: Optional[str] = Field(None, max_length=150)
    voucher_numbers: Optional[str] = Field(None, max_length=500, description="Voucher numbers, separated by commas")


class ParaReplyIn(CamelModel):
    text: str = Field(..., min_length=5, max_length=5000)


class ParaCloseIn(CamelModel):
    text: str = Field(..., min_length=5, max_length=2000)
    dropped: bool = False
    recovered: Decimal = Field(Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    reference: Optional[str] = Field(None, max_length=120)


class ParaVoucherIn(CamelModel):
    voucher_numbers: str = Field(..., min_length=3, max_length=500)


class PublicationIn(CamelModel):
    year_id: str
    kind: Literal["PROVISIONAL", "AUDITED"]
    auditor: Optional[str] = Field(None, max_length=200)
    opinion: Optional[Literal["UNQUALIFIED", "QUALIFIED", "ADVERSE", "DISCLAIMER"]] = None
    audited_on: Optional[datetime.date] = None


class ExternalPublicationIn(CamelModel):
    """Accounts of a year before the books began here: where they are published."""
    year_code: str = Field(..., pattern=r"^[0-9]{4}-[0-9]{2}$")
    kind: Literal["PROVISIONAL", "AUDITED"]
    published_on: datetime.date
    external_url: str = Field(..., min_length=8, max_length=300, pattern=r"^https?://")
    auditor: Optional[str] = Field(None, max_length=200)
    opinion: Optional[Literal["UNQUALIFIED", "QUALIFIED", "ADVERSE", "DISCLAIMER"]] = None
    audited_on: Optional[datetime.date] = None


class NationalIn(CamelModel):
    reference: str = Field(..., min_length=3, max_length=120)
    submitted_on: datetime.date


class FcCheckIn(CamelModel):
    year_code: str = Field(..., pattern=r"^[0-9]{4}-[0-9]{2}$")
    code: str = Field(..., min_length=2, max_length=30)
    met: bool
    evidence: str = Field(..., min_length=5, max_length=300)


class FcGrowthIn(CamelModel):
    year_code: str = Field(..., pattern=r"^[0-9]{4}-[0-9]{2}$")
    gsdp_growth: Decimal = Field(..., ge=-50, le=100, max_digits=6, decimal_places=2)


class RatingIn(CamelModel):
    agency: str = Field(..., min_length=3, max_length=150)
    kind: Literal["INITIAL", "SURVEILLANCE"]
    requested_on: datetime.date


class RatingResultIn(CamelModel):
    rating: str = Field(..., min_length=1, max_length=20)
    outlook: str = Field(..., min_length=3, max_length=20)
    rated_on: datetime.date
    review_due: Optional[datetime.date] = None


class RatingQueryIn(CamelModel):
    asked_on: datetime.date
    question: str = Field(..., min_length=5, max_length=2000)
    due_on: Optional[datetime.date] = None


class RatingAnswerIn(CamelModel):
    answer: str = Field(..., min_length=5, max_length=5000)


class BondIn(CamelModel):
    name: str = Field(..., min_length=5, max_length=200)
    purpose: str = Field(..., min_length=10, max_length=2000)
    green: bool = False
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    coupon_rate: Decimal = Field(..., gt=0, le=30, max_digits=7, decimal_places=4)
    tenor_years: int = Field(..., ge=1, le=30)
    coupon_months: int = Field(6, ge=1, le=12)
    redemption_instalments: int = Field(1, ge=1, le=120)
    function_id: str
    liability_head_id: str
    interest_head_id: str
    proceeds_bank_id: str
    escrow_bank_id: str
    interest_bank_id: str
    reserve_bank_id: str
    sinking_bank_id: str
    operating_bank_id: str
    reserve_required: Decimal = Field(..., ge=0, max_digits=16, decimal_places=2)
    pledged_modules: str = Field(..., min_length=3, max_length=40, description="PTX, WTR or both, separated by commas")
    route_collections: bool = True
    coverage_minimum: Decimal = Field(Decimal("1.25"), ge=0, le=20, max_digits=6, decimal_places=2)
    trustee: str = Field(..., min_length=3, max_length=150)
    merchant_banker: Optional[str] = Field(None, max_length=150)
    exchange: Optional[str] = Field(None, max_length=80)


class BondApprovalIn(CamelModel):
    kind: Literal["COUNCIL", "STATE", "OTHER"]
    reference: str = Field(..., min_length=3, max_length=150)
    approved_on: datetime.date


class BondIssueIn(CamelModel):
    issue_date: datetime.date
    isin: Optional[str] = Field(None, max_length=20)
    already_in_books: bool = False


class BondUseIn(CamelModel):
    voucher_line_ids: List[str] = Field(..., min_length=1, max_length=100)
    project: str = Field(..., min_length=3, max_length=200)


class CovenantIn(CamelModel):
    kind: Literal["DISCLOSURE", "COVENANT"]
    title: str = Field(..., min_length=5, max_length=200)
    to_whom: Optional[str] = Field(None, max_length=120)
    due_on: datetime.date
    repeat_months: int = Field(0, ge=0, le=60)


class CovenantDoneIn(CamelModel):
    done_on: datetime.date
    reference: str = Field(..., min_length=3, max_length=150)


class IncentiveIn(CamelModel):
    claimed_on: datetime.date
    reference: str = Field(..., min_length=3, max_length=120)


class IncentiveReceiptIn(CamelModel):
    received_on: datetime.date
    bank_account_id: str
    income_head_id: str


class IndicatorIn(CamelModel):
    code: str = Field(..., min_length=2, max_length=30)
    weight: int = Field(..., ge=0, le=100)
    floor: Decimal = Field(..., ge=-1000, le=1000)
    target: Decimal = Field(..., ge=-1000, le=1000)


class IndicatorsIn(CamelModel):
    indicators: List[IndicatorIn] = Field(..., min_length=1, max_length=20)


# ------------------------------------------------------------------------------------------------
# Offices that keep their own accounts, codes on a line, pension and leave, and the national platform
# ------------------------------------------------------------------------------------------------

class CodeRulesIn(CamelModel):
    functionary: Literal["OFF", "OPTIONAL", "REQUIRED"]
    ward: Literal["OPTIONAL", "REQUIRED"]
    offices_from: Optional[datetime.date] = None


class OfficeIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=120)
    is_active: bool = True
    ward_ids: List[str] = Field(default_factory=list, max_length=500)
    account_head_ids: List[str] = Field(default_factory=list, max_length=50)


class StaffSchemeIn(CamelModel):
    code: str = Field(..., min_length=1, max_length=20, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(..., min_length=3, max_length=120)
    liability_head_id: str
    expense_head_id: str
    is_active: bool = True


class StaffValuationIn(CamelModel):
    scheme_id: str
    fund_id: str
    function_id: str
    as_on: datetime.date
    amount: Decimal = Field(..., ge=0, max_digits=16, decimal_places=2)
    basis: Literal["ACTUARY", "PAYROLL", "ESTIMATE"]
    reference: str = Field(..., min_length=3, max_length=120)


class StaffClaimIn(CamelModel):
    scheme_id: str
    fund_id: str
    function_id: str
    employee_no: str = Field(..., min_length=1, max_length=30)
    name: str = Field(..., min_length=3, max_length=150)
    reason: str = Field(..., min_length=5, max_length=300)
    order_ref: str = Field(..., min_length=3, max_length=80)
    amount: Decimal = Field(..., gt=0, max_digits=16, decimal_places=2)
    account_number: str = Field(..., pattern=r"^[0-9]{6,30}$")
    ifsc: str = Field(..., min_length=11, max_length=11)


class NationalSetupIn(CamelModel):
    city_code: str = Field(..., min_length=2, max_length=30, pattern=r"^[0-9A-Za-z\-/]+$")
    map: Dict[str, str] = Field(default_factory=dict, max_length=300)


class NationalAnswerIn(CamelModel):
    accepted: bool
    answered_on: datetime.date
    reason: Optional[str] = Field(None, max_length=500)
