"""
Module 4 (FIN) - Finance & Accounting data model, phase 1 (the books): chart of accounts, funds, functions, financial years
and months, and double-entry vouchers.

Every table is prefixed `fin_` and carries `tenant_id` (the city). A posted voucher is never edited or deleted: a mistake is
corrected by a second voucher that reverses it (FIN-FR-001, FIN-FR-023).
"""
import uuid

from sqlalchemy import (
    select, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)

from app.core.module_kit import utcnow
from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


MONEY = Numeric(16, 2)


class FinCounter(Base):
    """Number series (drafts, and one per voucher type, fund and year). Never reset, never reused."""
    __tablename__ = "fin_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(80), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class FinSetting(Base):
    """Configuration with an effective date: approval limits, where the chart came from, when the books begin."""
    __tablename__ = "fin_settings"
    __table_args__ = (Index("ix_fin_settings_key", "tenant_id", "key", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinFund(Base):
    __tablename__ = "fin_funds"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_fund_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


class FinFunction(Base):
    """The civic function money is earned or spent on (mandatory on every voucher line)."""
    __tablename__ = "fin_functions"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_function_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


class FinAccountHead(Base):
    __tablename__ = "fin_account_heads"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_head_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    head_type = Column(String(10), nullable=False, index=True)  # INCOME, EXPENSE, LIABILITY, ASSET
    parent_code = Column(String(20), nullable=True)
    is_posting = Column(Boolean, nullable=False, default=True)  # false: a group heading, nothing posts to it
    kind = Column(String(20), nullable=False, default="")      # CASH, BANK, CHEQUES, GATEWAY, RECEIVABLE, DEPOSIT, ... or blank
    is_active = Column(Boolean, nullable=False, default=True)


class FinYear(Base):
    __tablename__ = "fin_years"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_year_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(10), nullable=False)  # 2026-27
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)


class FinPeriod(Base):
    """One accounting month. Nothing posts into a closed month."""
    __tablename__ = "fin_periods"
    __table_args__ = (UniqueConstraint("tenant_id", "month", name="uq_fin_period_month"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False, index=True)
    month = Column(String(7), nullable=False)  # 2026-04
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(String(8), nullable=False, default="OPEN")  # OPEN, CLOSED
    changed_by = Column(String(150), nullable=True)
    changed_at = Column(DateTime, nullable=True)
    change_reason = Column(Text, nullable=True)


class FinVoucher(Base):
    __tablename__ = "fin_vouchers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "voucher_no", name="uq_fin_voucher_no"),
        UniqueConstraint("tenant_id", "source_key", name="uq_fin_voucher_source"),
        Index("ix_fin_vouchers_date", "tenant_id", "voucher_date"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    draft_no = Column(String(20), nullable=False)
    voucher_no = Column(String(40), nullable=True)  # given when posted, so posted numbers have no gaps
    voucher_type = Column(String(10), nullable=False)  # JOURNAL, RECEIPT, PAYMENT, CONTRA, OPENING
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False, index=True)
    voucher_date = Column(Date, nullable=False)
    narration = Column(Text, nullable=False)
    reference = Column(String(80), nullable=True)  # file, bill or challan number the clerk quotes
    total = Column(MONEY, nullable=False, default=0)
    status = Column(String(10), nullable=False, default="DRAFT", index=True)  # DRAFT, SUBMITTED, POSTED, REJECTED, DISCARDED
    source_module = Column(String(10), nullable=False, default="MANUAL")
    source_key = Column(String(120), nullable=True)  # one voucher per source; automatic postings can never repeat
    reversal_of_id = Column(String(36), nullable=True, index=True)
    reversed_by_id = Column(String(36), nullable=True)
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, nullable=False, default=utcnow)
    submitted_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_remark = Column(Text, nullable=True)


class FinVoucherLine(Base):
    __tablename__ = "fin_voucher_lines"
    __table_args__ = (Index("ix_fin_lines_head", "tenant_id", "account_head_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    ward_id = Column(String(36), nullable=True)
    debit = Column(MONEY, nullable=False, default=0)
    credit = Column(MONEY, nullable=False, default=0)
    narration = Column(Text, nullable=True)


class FinAuditLog(Base):
    """Append-only: who did what to the books, and what changed."""
    __tablename__ = "fin_audit_log"
    __table_args__ = (Index("ix_fin_audit_entity", "tenant_id", "entity_type", "entity_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    actor = Column(String(150), nullable=False)
    ip_address = Column(String(60), nullable=True)
    action = Column(String(40), nullable=False)
    entity_type = Column(String(30), nullable=False)
    entity_id = Column(String(36), nullable=True)
    old_json = Column(Text, nullable=True)
    new_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


# ------------------------------------------------------------------------------------------------
# Phase 2, money in: postings from other modules, banking, realisation and deposits
# ------------------------------------------------------------------------------------------------

class FinHeadMap(Base):
    """Which Finance account a module's money goes to: its account codes, balances, payment modes and special cases."""
    __tablename__ = "fin_head_map"
    __table_args__ = (UniqueConstraint("tenant_id", "module", "source_code", name="uq_fin_map"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(10), nullable=False)
    source_code = Column(String(60), nullable=False)  # AH-PTX-1101, BUCKET:CURRENT, MODE:CASH, OPENING ...
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    changed_by = Column(String(150), nullable=False)
    changed_at = Column(DateTime, nullable=False, default=utcnow)


class FinSourceLink(Base):
    """One row for every module record that has reached the books, so nothing posts twice and every voucher can be traced back."""
    __tablename__ = "fin_source_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_type", "source_id", name="uq_fin_source"),
        Index("ix_fin_source_voucher", "tenant_id", "voucher_id"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(10), nullable=False)
    source_type = Column(String(20), nullable=False)  # PTX_LEDGER, WTR_LEDGER, PTX_REMIT, WTR_REMIT
    source_id = Column(String(36), nullable=False)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=True)  # empty when the day's entries cancel out
    entry_date = Column(Date, nullable=False)
    group = Column("posting_group", String(15), nullable=False)
    reference = Column(String(80), nullable=True)
    description = Column(Text, nullable=True)
    amount = Column(MONEY, nullable=False)
    # entries posted to suspense: what could not be mapped, until a later voucher moves them out
    suspense_json = Column(Text, nullable=True)
    suspense_cleared_by = Column(String(36), nullable=True)


class FinPostingRun(Base):
    __tablename__ = "fin_posting_runs"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    run_at = Column(DateTime, nullable=False, default=utcnow)
    run_by = Column(String(150), nullable=False)
    entries = Column(Integer, nullable=False, default=0)
    vouchers = Column(Integer, nullable=False, default=0)
    suspense_entries = Column(Integer, nullable=False, default=0)
    problems_json = Column(Text, nullable=False, default="[]")


class FinBankAccount(Base):
    """A bank account of the city, tied to the ledger account that carries its balance (FIN-F02)."""
    __tablename__ = "fin_bank_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", "account_head_id", name="uq_fin_bank_head"),
                      UniqueConstraint("tenant_id", "ifsc", "account_number", name="uq_fin_bank_number"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    bank_name = Column(String(120), nullable=False)
    branch = Column(String(120), nullable=True)
    account_number = Column(String(30), nullable=False)
    ifsc = Column(String(11), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


class FinSettlement(Base):
    """Online collections settled into a bank account: the receipts it covers and the voucher that records it (FIN-F08)."""
    __tablename__ = "fin_settlements"
    __table_args__ = (UniqueConstraint("tenant_id", "bank_reference", name="uq_fin_settlement_ref"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(10), nullable=False)
    settlement_date = Column(Date, nullable=False)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    bank_reference = Column(String(60), nullable=False)
    amount = Column(MONEY, nullable=False)
    receipts_json = Column(Text, nullable=False)  # [{"id", "receiptNo", "amount", "mode"}]
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinRealisation(Base):
    """A module receipt whose money has reached the bank (I-24). Removed again if the entry that proved it is reversed."""
    __tablename__ = "fin_realisations"
    __table_args__ = (UniqueConstraint("tenant_id", "module", "receipt_id", name="uq_fin_realisation"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(10), nullable=False)
    receipt_id = Column(String(36), nullable=False)
    receipt_no = Column(String(40), nullable=False)
    amount = Column(MONEY, nullable=False)
    realised_on = Column(Date, nullable=False)
    via = Column(String(15), nullable=False)  # REMITTANCE, SETTLEMENT
    bank_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)


class FinRemittanceBank(Base):
    """The city bank account a deposit prepared in Finance goes to. Deposits prepared in a module use the module's default."""
    __tablename__ = "fin_remittance_banks"

    tenant_id = Column(String(50), primary_key=True)
    module = Column(String(10), primary_key=True)
    remittance_id = Column(String(36), primary_key=True)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)


async def money_realised(db, tenant_id: str, module: str, receipt_ids) -> dict:
    """receipt id -> the day its money reached the bank, for the modules' receipt lists (I-24)."""
    if not receipt_ids:
        return {}
    rows = await db.execute(select(FinRealisation.receipt_id, FinRealisation.realised_on).where(
        FinRealisation.tenant_id == tenant_id, FinRealisation.module == module, FinRealisation.receipt_id.in_(receipt_ids)))
    return dict(rows.all())


class FinDeposit(Base):
    """Earnest money, security and retention deposits held by Finance (FIN-F09). Water security deposits stay with Water."""
    __tablename__ = "fin_deposits"
    __table_args__ = (UniqueConstraint("tenant_id", "deposit_no", name="uq_fin_deposit_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    deposit_no = Column(String(30), nullable=False)
    kind = Column(String(12), nullable=False)  # EARNEST, SECURITY, RETENTION, OTHER
    party_name = Column(String(150), nullable=False)
    purpose = Column(String(300), nullable=False)
    reference = Column(String(80), nullable=True)
    amount = Column(MONEY, nullable=False)
    received_on = Column(Date, nullable=False)
    liability_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    receipt_voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinDepositEntry(Base):
    """A refund or forfeiture of part or all of a deposit, in the books once its voucher is approved."""
    __tablename__ = "fin_deposit_entries"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    deposit_id = Column(String(36), ForeignKey("fin_deposits.id"), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # REFUND, FORFEIT
    amount = Column(MONEY, nullable=False)
    entry_date = Column(Date, nullable=False)
    reason = Column(String(300), nullable=False)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)
    created_by = Column(String(150), nullable=False)


# ------------------------------------------------------------------------------------------------
# Phase 3, money out: payees, budget, commitments, bills, advances and payments
# ------------------------------------------------------------------------------------------------

class FinVendor(Base):
    """One payee master for suppliers, contractors, advocates, utilities and staff (FIN-F03), shared by every module."""
    __tablename__ = "fin_vendors"
    __table_args__ = (UniqueConstraint("tenant_id", "vendor_no", name="uq_fin_vendor_no"),
                      UniqueConstraint("tenant_id", "pan", name="uq_fin_vendor_pan"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    vendor_no = Column(String(20), nullable=False)
    kind = Column(String(12), nullable=False)  # SUPPLIER, CONTRACTOR, ADVOCATE, UTILITY, EMPLOYEE, OTHER
    name = Column(String(150), nullable=False)
    pan = Column(String(10), nullable=True)
    gstin = Column(String(15), nullable=True)
    address = Column(String(300), nullable=True)
    mobile = Column(String(15), nullable=True)
    email = Column(String(150), nullable=True)
    bank_name = Column(String(120), nullable=True)
    account_number = Column(String(30), nullable=True)
    ifsc = Column(String(11), nullable=True)
    tds_rule_id = Column(String(36), nullable=True)  # the income-tax deduction that applies to this payee
    gst_tds = Column(Boolean, nullable=False, default=False)
    status = Column(String(8), nullable=False, default="PENDING")  # PENDING, ACTIVE, BLOCKED
    status_reason = Column(String(300), nullable=True)
    changed_by = Column(String(150), nullable=False)  # whoever last entered the details never verifies them
    verified_by = Column(String(150), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinDeductionRule(Base):
    """A deduction made from bills: tax deducted at source, GST TDS, labour cess, retention money, other recoveries (FIN-F12)."""
    __tablename__ = "fin_deduction_rules"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_rule_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    category = Column(String(12), nullable=False)  # INCOME_TAX, GST_TDS, LABOUR_CESS, RETENTION, OTHER
    section = Column(String(30), nullable=True)
    basis = Column(String(8), nullable=False, default="TAXABLE")  # GROSS, TAXABLE (without GST)
    rate = Column(Numeric(7, 3), nullable=False, default=0)
    threshold = Column(MONEY, nullable=False, default=0)  # applies only above this contract or bill value
    bill_types = Column(String(120), nullable=False, default="")  # for cess and retention: which bills; blank means all
    head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)  # where the deducted money is credited
    is_active = Column(Boolean, nullable=False, default=True)


class FinBudget(Base):
    """One version of a year's budget: the original estimates, then revised estimates (FIN-F04)."""
    __tablename__ = "fin_budgets"
    __table_args__ = (UniqueConstraint("tenant_id", "year_id", "version", name="uq_fin_budget_version"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False)
    version = Column(Integer, nullable=False)
    kind = Column(String(8), nullable=False)  # ORIGINAL, REVISED
    status = Column(String(10), nullable=False, default="DRAFT")  # DRAFT, SUBMITTED, COMMITTEE, APPROVED, SUPERSEDED
    prepared_by = Column(String(150), nullable=False)
    submitted_at = Column(DateTime, nullable=True)
    committee_ref = Column(String(80), nullable=True)
    committee_date = Column(Date, nullable=True)
    committee_by = Column(String(150), nullable=True)
    council_ref = Column(String(80), nullable=True)
    council_date = Column(Date, nullable=True)
    council_by = Column(String(150), nullable=True)
    remark = Column(String(500), nullable=True)  # why it was sent back
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinBudgetLine(Base):
    __tablename__ = "fin_budget_lines"
    __table_args__ = (UniqueConstraint("budget_id", "fund_id", "account_head_id", "function_id", name="uq_fin_budget_line"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    budget_id = Column(String(36), ForeignKey("fin_budgets.id"), nullable=False, index=True)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    amount = Column(MONEY, nullable=False)
    note = Column(String(300), nullable=True)


class FinReappropriation(Base):
    """Budget moved from one line to another, in force once someone else approves it (FIN-F05)."""
    __tablename__ = "fin_reappropriations"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    budget_id = Column(String(36), ForeignKey("fin_budgets.id"), nullable=False, index=True)
    number = Column(String(20), nullable=False)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    from_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    from_function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    to_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    to_function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    amount = Column(MONEY, nullable=False)
    reason = Column(String(500), nullable=False)
    status = Column(String(10), nullable=False, default="SUBMITTED")  # SUBMITTED, APPROVED, REJECTED
    requested_by = Column(String(150), nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinCommitment(Base):
    """Budget set aside for a work order, purchase order or sanction until bills use it up (FIN-F05)."""
    __tablename__ = "fin_commitments"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_commitment_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(20), nullable=False)
    kind = Column(String(15), nullable=False)  # WORK_ORDER, PURCHASE_ORDER, SANCTION
    reference = Column(String(80), nullable=False)
    vendor_id = Column(String(36), ForeignKey("fin_vendors.id"), nullable=False)
    year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    amount = Column(MONEY, nullable=False)
    order_date = Column(Date, nullable=False)
    description = Column(String(500), nullable=False)
    status = Column(String(10), nullable=False, default="OPEN")  # OPEN, CLOSED
    close_reason = Column(String(300), nullable=True)
    over_budget_reason = Column(String(500), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinBill(Base):
    """A bill to be paid: entered, sent for pre-audit, passed (which puts it in the books), then paid (FIN-F11)."""
    __tablename__ = "fin_bills"
    __table_args__ = (UniqueConstraint("tenant_id", "bill_no", name="uq_fin_bill_no"), Index("ix_fin_bills_status", "tenant_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bill_no = Column(String(30), nullable=False)
    bill_type = Column(String(10), nullable=False)  # WORKS, SUPPLY, LEGAL, ENERGY, SCHEME, IMPREST, OTHER
    vendor_id = Column(String(36), ForeignKey("fin_vendors.id"), nullable=False, index=True)
    commitment_id = Column(String(36), ForeignKey("fin_commitments.id"), nullable=True, index=True)
    imprest_id = Column(String(36), nullable=True)  # the imprest an IMPREST bill tops up
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    invoice_no = Column(String(60), nullable=False)
    invoice_date = Column(Date, nullable=False)
    received_date = Column(Date, nullable=False)
    narration = Column(String(500), nullable=False)
    grn_ref = Column(String(80), nullable=True)  # goods received note, for supply bills
    document_ref = Column(String(120), nullable=True)  # the file in Document Management
    gross = Column(MONEY, nullable=False)  # including GST
    gst_amount = Column(MONEY, nullable=False, default=0)
    deductions_total = Column(MONEY, nullable=False, default=0)
    recovery_total = Column(MONEY, nullable=False, default=0)
    net = Column(MONEY, nullable=False)
    status = Column(String(10), nullable=False, default="DRAFT")  # DRAFT, SUBMITTED, RETURNED, PASSED, CANCELLED
    over_budget_reason = Column(String(500), nullable=True)
    adjust_reason = Column(String(500), nullable=True)  # why a computed deduction or recovery was changed
    checklist_json = Column(Text, nullable=True)  # what the pre-audit confirmed
    return_reason = Column(String(500), nullable=True)
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, nullable=False, default=utcnow)
    submitted_at = Column(DateTime, nullable=True)
    passed_by = Column(String(150), nullable=True)
    passed_at = Column(DateTime, nullable=True)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=True)
    creditor_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=True)


class FinBillLine(Base):
    __tablename__ = "fin_bill_lines"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bill_id = Column(String(36), ForeignKey("fin_bills.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    account_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    ward_id = Column(String(36), nullable=True)
    amount = Column(MONEY, nullable=False)
    description = Column(String(300), nullable=True)


class FinBillDeduction(Base):
    __tablename__ = "fin_bill_deductions"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bill_id = Column(String(36), ForeignKey("fin_bills.id"), nullable=False, index=True)
    rule_id = Column(String(36), ForeignKey("fin_deduction_rules.id"), nullable=False)
    category = Column(String(12), nullable=False)
    base = Column(MONEY, nullable=False)
    rate = Column(Numeric(7, 3), nullable=False)
    computed = Column(MONEY, nullable=False)
    amount = Column(MONEY, nullable=False)
    head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)


class FinAdvance(Base):
    """Money given before it is earned or spent: mobilisation, supplier and staff advances, and imprest (FIN-F14)."""
    __tablename__ = "fin_advances"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_advance_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(20), nullable=False)
    kind = Column(String(12), nullable=False)  # MOBILISATION, SUPPLIER, STAFF, IMPREST
    vendor_id = Column(String(36), ForeignKey("fin_vendors.id"), nullable=False, index=True)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    amount = Column(MONEY, nullable=False)
    recovery_percent = Column(Numeric(6, 2), nullable=False, default=0)  # of each bill of the payee
    purpose = Column(String(500), nullable=False)
    reference = Column(String(80), nullable=True)
    due_date = Column(Date, nullable=True)
    status = Column(String(10), nullable=False, default="REQUESTED")  # REQUESTED, APPROVED, REJECTED
    requested_by = Column(String(150), nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinAdvanceRecovery(Base):
    """Part of an advance got back: from a bill, or as money received. Counts once its voucher is posted."""
    __tablename__ = "fin_advance_recoveries"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    advance_id = Column(String(36), ForeignKey("fin_advances.id"), nullable=False, index=True)
    bill_id = Column(String(36), ForeignKey("fin_bills.id"), nullable=True, index=True)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=True)
    amount = Column(MONEY, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinPayment(Base):
    """A payment order on one bank account: prepared, approved by someone else, then the bank's result recorded (FIN-F13)."""
    __tablename__ = "fin_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_no", name="uq_fin_payment_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    payment_no = Column(String(30), nullable=False)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    mode = Column(String(10), nullable=False)  # E_PAYMENT, CHEQUE, TREASURY
    instrument_no = Column(String(60), nullable=True)
    narration = Column(String(500), nullable=False)
    total = Column(MONEY, nullable=False)
    status = Column(String(10), nullable=False, default="PREPARED")  # PREPARED, APPROVED, REJECTED, CANCELLED, COMPLETED
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, nullable=False, default=utcnow)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


class FinPaymentItem(Base):
    __tablename__ = "fin_payment_items"
    __table_args__ = (Index("ix_fin_payment_ref", "tenant_id", "kind", "ref_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    payment_id = Column(String(36), ForeignKey("fin_payments.id"), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # BILL, ADVANCE, DEDUCTION, REFUND
    ref_id = Column(String(36), nullable=False)
    reference = Column(String(80), nullable=False)
    payee_name = Column(String(150), nullable=False)
    account_number = Column(String(30), nullable=True)
    ifsc = Column(String(11), nullable=True)
    amount = Column(MONEY, nullable=False)
    head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)  # what paying it clears
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    status = Column(String(8), nullable=False, default="PENDING")  # PENDING, PAID, FAILED, DROPPED
    utr = Column(String(60), nullable=True)
    paid_on = Column(Date, nullable=True)
    failure_reason = Column(String(300), nullable=True)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=True)


# ------------------------------------------------------------------------------------------------
# Phase 4, banking and closing: bank statements, reconciliation, accruals and the year-end close
# ------------------------------------------------------------------------------------------------

class FinStatement(Base):
    """One bank statement loaded for a bank account. Statements follow each other without gaps (FIN-F22)."""
    __tablename__ = "fin_statements"
    __table_args__ = (Index("ix_fin_statements_account", "tenant_id", "bank_account_id", "date_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    opening_balance = Column(MONEY, nullable=False)
    closing_balance = Column(MONEY, nullable=False)
    line_count = Column(Integer, nullable=False, default=0)
    source_name = Column(String(150), nullable=True)
    imported_by = Column(String(150), nullable=False)
    imported_at = Column(DateTime, nullable=False, default=utcnow)


class FinStatementLine(Base):
    __tablename__ = "fin_statement_lines"
    __table_args__ = (Index("ix_fin_statement_lines_account", "tenant_id", "bank_account_id", "line_date"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    statement_id = Column(String(36), ForeignKey("fin_statements.id"), nullable=False, index=True)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    line_no = Column(Integer, nullable=False)
    line_date = Column(Date, nullable=False)
    description = Column(String(300), nullable=False)
    reference = Column(String(80), nullable=True)
    amount = Column(MONEY, nullable=False)  # into the account is positive


class FinBankMatch(Base):
    """One side of a match: statement lines and book entries that share a group_id add up to the same amount."""
    __tablename__ = "fin_bank_matches"
    __table_args__ = (UniqueConstraint("tenant_id", "statement_line_id", name="uq_fin_match_statement"),
                      UniqueConstraint("tenant_id", "voucher_line_id", name="uq_fin_match_entry"),
                      Index("ix_fin_matches_group", "tenant_id", "group_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False, index=True)
    group_id = Column(String(36), nullable=False)
    statement_line_id = Column(String(36), ForeignKey("fin_statement_lines.id"), nullable=True)
    voucher_line_id = Column(String(36), ForeignKey("fin_voucher_lines.id"), nullable=True)
    rule = Column(String(12), nullable=False)  # REFERENCE, AMOUNT_DATE, MANUAL, EARLIER, ENTRY
    matched_by = Column(String(150), nullable=False)
    matched_at = Column(DateTime, nullable=False, default=utcnow)


class FinReconciliation(Base):
    """A reconciliation statement of one bank account as at a date, prepared by one person and approved by another."""
    __tablename__ = "fin_reconciliations"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_reconciliation_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(20), nullable=False)
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False, index=True)
    as_of = Column(Date, nullable=False)
    statement_balance = Column(MONEY, nullable=False)
    book_balance = Column(MONEY, nullable=False)
    snapshot_json = Column(Text, nullable=False)  # the figures and every outstanding item, as signed
    note = Column(String(500), nullable=True)
    status = Column(String(10), nullable=False, default="PREPARED")  # PREPARED, APPROVED, REJECTED
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, nullable=False, default=utcnow)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


class FinAccrual(Base):
    """A month-end entry that is undone by itself on the first day of the next month: accruals, prepayments and year-end
    provisions for bills (FIN-F23, F24). The reversal posts when the entry is approved."""
    __tablename__ = "fin_accruals"
    __table_args__ = (UniqueConstraint("tenant_id", "voucher_id", name="uq_fin_accrual_voucher"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)
    kind = Column(String(10), nullable=False)  # ACCRUAL, PROVISION
    bill_id = Column(String(36), ForeignKey("fin_bills.id"), nullable=True, index=True)
    reverse_on = Column(Date, nullable=False)
    reversal_voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=True)


class FinYearClose(Base):
    """The year-end close of one financial year: asked for by one person, approved by another (FIN-F24)."""
    __tablename__ = "fin_year_closes"
    __table_args__ = (Index("ix_fin_year_closes_year", "tenant_id", "year_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False)
    status = Column(String(10), nullable=False, default="PREPARED")  # PREPARED, CLOSED, REJECTED, REOPENED
    figures_json = Column(Text, nullable=False)  # surplus or deficit of each fund as asked for
    note = Column(String(500), nullable=True)
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, nullable=False, default=utcnow)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


class FinCarryForward(Base):
    """An open order moved into the next year by a year-end close, so a reopened year can take it back."""
    __tablename__ = "fin_carry_forwards"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_close_id = Column(String(36), ForeignKey("fin_year_closes.id"), nullable=False, index=True)
    commitment_id = Column(String(36), ForeignKey("fin_commitments.id"), nullable=False)
    from_year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False)
    to_year_id = Column(String(36), ForeignKey("fin_years.id"), nullable=False)
    remaining = Column(MONEY, nullable=False)
