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
    kind = Column(String(10), nullable=False)  # BILL, ADVANCE, DEDUCTION, REFUND, SALARY, PAYDED, LOANPRIN, LOANINT, GSTTAX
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


# ------------------------------------------------------------------------------------------------
# Phase 5, statutory and assets: grants, payroll, fixed assets, borrowings, investments, stock and GST
# Figures that depend on a voucher count only while that voucher is posted and not reversed.
# ------------------------------------------------------------------------------------------------

def _pk():
    return Column(String(36), primary_key=True, default=_uuid)


def _tenant():
    return Column(String(50), nullable=False, index=True)


def _head(nullable=False):
    return Column(String(36), ForeignKey("fin_account_heads.id"), nullable=nullable)


def _fund():
    return Column(String(36), ForeignKey("fin_funds.id"), nullable=False)


def _function(nullable=False):
    return Column(String(36), ForeignKey("fin_functions.id"), nullable=nullable)


def _voucher(nullable=True):
    return Column(String(36), ForeignKey("fin_vouchers.id"), nullable=nullable, index=True)


def _made():
    return Column(String(150), nullable=False), Column(DateTime, nullable=False, default=utcnow)


class FinGrant(Base):
    """A sanctioned grant, its scheme bank account and the accounts it moves through (FIN-F06)."""
    __tablename__ = "fin_grants"
    __table_args__ = (UniqueConstraint("tenant_id", "grant_no", name="uq_fin_grant_no"),)

    id = _pk()
    tenant_id = _tenant()
    grant_no = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    source = Column(String(8), nullable=False)  # CENTRAL, STATE, OTHER
    nature = Column(String(8), nullable=False)  # REVENUE, CAPITAL
    sanction_ref = Column(String(80), nullable=False)
    sanction_date = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    fund_id = _fund()
    bank_account_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    unspent_head_id = _head()  # liability while unspent
    used_head_id = _head()  # revenue grant: income; capital grant: capital contribution
    conditions = Column(Text, nullable=True)
    valid_until = Column(Date, nullable=True)
    status = Column(String(8), nullable=False, default="ACTIVE")  # ACTIVE, CLOSED
    created_by, created_at = _made()


class FinGrantRelease(Base):
    __tablename__ = "fin_grant_releases"

    id = _pk()
    tenant_id = _tenant()
    grant_id = Column(String(36), ForeignKey("fin_grants.id"), nullable=False, index=True)
    release_date = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    reference = Column(String(80), nullable=False)
    voucher_id = _voucher()  # empty: the money was already in the opening balances
    created_by, created_at = _made()


class FinGrantUse(Base):
    """An expenditure entry charged to a grant, and the voucher that moves that much out of "unspent"."""
    __tablename__ = "fin_grant_uses"

    id = _pk()
    tenant_id = _tenant()
    grant_id = Column(String(36), ForeignKey("fin_grants.id"), nullable=False, index=True)
    voucher_line_id = Column(String(36), ForeignKey("fin_voucher_lines.id"), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)
    project = Column(String(200), nullable=False)
    voucher_id = _voucher(False)
    created_by, created_at = _made()


class FinGrantCertificate(Base):
    """A utilisation certificate: the figures of a period as signed, prepared and approved by different people."""
    __tablename__ = "fin_grant_certificates"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_certificate_no"),)

    id = _pk()
    tenant_id = _tenant()
    grant_id = Column(String(36), ForeignKey("fin_grants.id"), nullable=False, index=True)
    number = Column(String(20), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    snapshot_json = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="PREPARED")  # PREPARED, APPROVED, REJECTED
    prepared_by, prepared_at = _made()
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


class FinPayrollRun(Base):
    """One run sent by Payroll (I-12): loaded by one person, passed into the books by another (FIN-F15)."""
    __tablename__ = "fin_payroll_runs"
    __table_args__ = (UniqueConstraint("tenant_id", "run_no", name="uq_fin_payroll_no"),
                      Index("ix_fin_payroll_ref", "tenant_id", "reference"))

    id = _pk()
    tenant_id = _tenant()
    run_no = Column(String(30), nullable=False)
    month = Column(String(7), nullable=False)
    reference = Column(String(80), nullable=False)  # the payroll system's own number
    fund_id = _fund()
    earnings = Column(MONEY, nullable=False)
    employer = Column(MONEY, nullable=False)
    deductions = Column(MONEY, nullable=False)
    net = Column(MONEY, nullable=False)
    employees = Column(Integer, nullable=False)
    status = Column(String(10), nullable=False, default="SUBMITTED")  # SUBMITTED, PASSED, CANCELLED
    over_budget_reason = Column(String(500), nullable=True)
    return_reason = Column(String(500), nullable=True)
    loaded_by, loaded_at = _made()
    passed_by = Column(String(150), nullable=True)
    passed_at = Column(DateTime, nullable=True)
    voucher_id = _voucher()


class FinPayrollLine(Base):
    __tablename__ = "fin_payroll_lines"

    id = _pk()
    tenant_id = _tenant()
    run_id = Column(String(36), ForeignKey("fin_payroll_runs.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    kind = Column(String(10), nullable=False)  # EARNING, EMPLOYER, DEDUCTION
    function_id = _function()
    head_id = _head()
    code = Column(String(30), nullable=True)  # deduction code, or the number of the advance recovered
    advance_id = Column(String(36), ForeignKey("fin_advances.id"), nullable=True)
    amount = Column(MONEY, nullable=False)


class FinPayrollNet(Base):
    """What one employee is to be paid out of a run."""
    __tablename__ = "fin_payroll_net"

    id = _pk()
    tenant_id = _tenant()
    run_id = Column(String(36), ForeignKey("fin_payroll_runs.id"), nullable=False, index=True)
    employee_no = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    account_number = Column(String(30), nullable=False)
    ifsc = Column(String(11), nullable=False)
    function_id = _function()
    amount = Column(MONEY, nullable=False)


class FinPayrollDue(Base):
    """A deduction of a passed run that has to be paid over: provident fund, tax, a society."""
    __tablename__ = "fin_payroll_dues"

    id = _pk()
    tenant_id = _tenant()
    run_id = Column(String(36), ForeignKey("fin_payroll_runs.id"), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name = Column(String(120), nullable=False)
    payee = Column(String(150), nullable=False)
    head_id = _head()
    function_id = _function()
    amount = Column(MONEY, nullable=False)


class FinAssetClass(Base):
    __tablename__ = "fin_asset_classes"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_asset_class"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    asset_head_id = _head()
    accumulated_head_id = _head()
    expense_head_id = _head()
    life_years = Column(Integer, nullable=False, default=0)  # 0: not depreciated (land)
    salvage_percent = Column(Numeric(5, 2), nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class FinAsset(Base):
    """The Finance asset register (FIN-F16). `external_ref` is the Municipal Property or map record."""
    __tablename__ = "fin_assets"
    __table_args__ = (UniqueConstraint("tenant_id", "asset_no", name="uq_fin_asset_no"),)

    id = _pk()
    tenant_id = _tenant()
    asset_no = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    class_id = Column(String(36), ForeignKey("fin_asset_classes.id"), nullable=False, index=True)
    fund_id = _fund()
    function_id = _function()
    ward_id = Column(String(36), nullable=True)
    location = Column(String(200), nullable=True)
    external_ref = Column(String(80), nullable=True)
    acquired_on = Column(Date, nullable=False)
    in_use_from = Column(Date, nullable=False)
    created_by, created_at = _made()


class FinAssetEvent(Base):
    __tablename__ = "fin_asset_events"

    id = _pk()
    tenant_id = _tenant()
    asset_id = Column(String(36), ForeignKey("fin_assets.id"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # ADDED, IMPROVED, REVALUED, DEPRECIATED, DISPOSED
    event_date = Column(Date, nullable=False)
    cost_change = Column(MONEY, nullable=False, default=0)
    depreciation_change = Column(MONEY, nullable=False, default=0)
    proceeds = Column(MONEY, nullable=False, default=0)
    voucher_id = _voucher()  # empty: already in the books before this register
    source_line_id = Column(String(36), ForeignKey("fin_voucher_lines.id"), nullable=True, index=True)
    run_month = Column(String(7), nullable=True)  # the month a depreciation run reached
    remark = Column(String(300), nullable=True)
    created_by, created_at = _made()


class FinLoan(Base):
    """A borrowing and its repayment schedule (FIN-F17)."""
    __tablename__ = "fin_loans"
    __table_args__ = (UniqueConstraint("tenant_id", "loan_no", name="uq_fin_loan_no"),)

    id = _pk()
    tenant_id = _tenant()
    loan_no = Column(String(20), nullable=False)
    lender = Column(String(150), nullable=False)
    sanction_ref = Column(String(80), nullable=False)
    fund_id = _fund()
    function_id = _function()
    loan_head_id = _head()
    interest_head_id = _head()
    principal = Column(MONEY, nullable=False)
    rate = Column(Numeric(6, 3), nullable=False)
    drawn_on = Column(Date, nullable=False)
    voucher_id = _voucher()  # empty: already in the opening balances
    created_by, created_at = _made()


class FinLoanDue(Base):
    __tablename__ = "fin_loan_dues"

    id = _pk()
    tenant_id = _tenant()
    loan_id = Column(String(36), ForeignKey("fin_loans.id"), nullable=False, index=True)
    number = Column(Integer, nullable=False)
    due_on = Column(Date, nullable=False)
    principal = Column(MONEY, nullable=False)
    interest = Column(MONEY, nullable=False)


class FinInvestment(Base):
    __tablename__ = "fin_investments"
    __table_args__ = (UniqueConstraint("tenant_id", "investment_no", name="uq_fin_investment_no"),)

    id = _pk()
    tenant_id = _tenant()
    investment_no = Column(String(20), nullable=False)
    institution = Column(String(150), nullable=False)
    reference = Column(String(80), nullable=False)
    fund_id = _fund()
    function_id = _function()
    head_id = _head()
    income_head_id = _head()
    amount = Column(MONEY, nullable=False)
    rate = Column(Numeric(6, 3), nullable=False)
    invested_on = Column(Date, nullable=False)
    matures_on = Column(Date, nullable=False)
    voucher_id = _voucher()
    created_by, created_at = _made()


class FinInvestmentReceipt(Base):
    __tablename__ = "fin_investment_receipts"

    id = _pk()
    tenant_id = _tenant()
    investment_id = Column(String(36), ForeignKey("fin_investments.id"), nullable=False, index=True)
    received_on = Column(Date, nullable=False)
    principal = Column(MONEY, nullable=False)
    interest = Column(MONEY, nullable=False)
    voucher_id = _voucher(False)
    created_by, created_at = _made()


QUANTITY = Numeric(16, 3)


class FinStockItem(Base):
    __tablename__ = "fin_stock_items"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_stock_code"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    unit = Column(String(20), nullable=False)
    stock_head_id = _head()
    expense_head_id = _head()


class FinStockMove(Base):
    """A goods receipt, issue or count from Stores (I-13), valued at the weighted average at the time (FIN-F18)."""
    __tablename__ = "fin_stock_moves"
    __table_args__ = (UniqueConstraint("tenant_id", "item_id", "kind", "reference", name="uq_fin_stock_move"),
                      Index("ix_fin_stock_moves_item", "tenant_id", "item_id", "number"))

    id = _pk()
    tenant_id = _tenant()
    item_id = Column(String(36), ForeignKey("fin_stock_items.id"), nullable=False)
    number = Column(Integer, nullable=False)  # the order movements were recorded in
    move_date = Column(Date, nullable=False)
    kind = Column(String(8), nullable=False)  # RECEIPT, ISSUE, COUNT
    quantity = Column(QUANTITY, nullable=False)  # signed: into stock is positive
    value = Column(MONEY, nullable=False)  # signed the same way
    reference = Column(String(80), nullable=False)
    function_id = _function(True)
    voucher_id = _voucher()  # the journal that took an issue or count difference to the books
    created_by, created_at = _made()


class FinGstService(Base):
    """How one service is treated for GST (FIN-F19)."""
    __tablename__ = "fin_gst_services"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_gst_service"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    sac = Column(String(8), nullable=False)
    treatment = Column(String(8), nullable=False)  # EXEMPT, FORWARD, REVERSE
    rate = Column(Numeric(5, 2), nullable=False, default=0)
    income_head_id = _head()
    fund_id = _fund()
    function_id = _function()
    is_active = Column(Boolean, nullable=False, default=True)


class FinTaxInvoice(Base):
    __tablename__ = "fin_tax_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_no", name="uq_fin_tax_invoice_no"),)

    id = _pk()
    tenant_id = _tenant()
    invoice_no = Column(String(30), nullable=False)
    service_id = Column(String(36), ForeignKey("fin_gst_services.id"), nullable=False)
    invoice_date = Column(Date, nullable=False)
    recipient_name = Column(String(150), nullable=False)
    recipient_gstin = Column(String(15), nullable=True)
    place_of_supply = Column(String(2), nullable=False)  # state code
    description = Column(String(500), nullable=False)
    treatment = Column(String(8), nullable=False)
    sac = Column(String(8), nullable=False)
    rate = Column(Numeric(5, 2), nullable=False)
    taxable = Column(MONEY, nullable=False)
    cgst = Column(MONEY, nullable=False, default=0)
    sgst = Column(MONEY, nullable=False, default=0)
    igst = Column(MONEY, nullable=False, default=0)
    total = Column(MONEY, nullable=False)
    module_ref = Column(String(80), nullable=True)  # the rent demand, hoarding permit and so on
    irn = Column(String(70), nullable=True)  # entered by hand from the e-invoice portal
    voucher_id = _voucher(False)
    created_by, created_at = _made()


class FinTaxReceipt(Base):
    __tablename__ = "fin_tax_receipts"

    id = _pk()
    tenant_id = _tenant()
    invoice_id = Column(String(36), ForeignKey("fin_tax_invoices.id"), nullable=False, index=True)
    received_on = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    voucher_id = _voucher(False)
    created_by, created_at = _made()


class FinInputCredit(Base):
    """GST on a passed bill claimed as credit, and whether the supplier's own return shows it (FIN-F21)."""
    __tablename__ = "fin_input_credits"

    id = _pk()
    tenant_id = _tenant()
    bill_id = Column(String(36), ForeignKey("fin_bills.id"), nullable=False, index=True)
    claimed_on = Column(Date, nullable=False)
    supplier_gstin = Column(String(15), nullable=False)
    invoice_no = Column(String(60), nullable=False)
    taxable = Column(MONEY, nullable=False)
    cgst = Column(MONEY, nullable=False, default=0)
    sgst = Column(MONEY, nullable=False, default=0)
    igst = Column(MONEY, nullable=False, default=0)
    voucher_id = _voucher(False)
    matched_on = Column(Date, nullable=True)
    created_by, created_at = _made()


class FinGstFiling(Base):
    """A month's summary return as filed: the figures, the set-off of credit and what is left to pay."""
    __tablename__ = "fin_gst_filings"

    id = _pk()
    tenant_id = _tenant()
    month = Column(String(7), nullable=False)
    acknowledgement = Column(String(60), nullable=False)
    figures_json = Column(Text, nullable=False)
    voucher_id = _voucher()  # the set-off journal, when there was credit to use
    created_by, created_at = _made()


class FinGstDue(Base):
    __tablename__ = "fin_gst_dues"

    id = _pk()
    tenant_id = _tenant()
    filing_id = Column(String(36), ForeignKey("fin_gst_filings.id"), nullable=False, index=True)
    tax = Column(String(4), nullable=False)  # CGST, SGST, IGST
    head_id = _head()
    fund_id = _fund()
    function_id = _function()
    amount = Column(MONEY, nullable=False)


class FinTdsCertificate(Base):
    """GST deducted from one supplier in one month, certified once it has all been remitted (FIN-F20)."""
    __tablename__ = "fin_tds_certificates"
    __table_args__ = (UniqueConstraint("tenant_id", "vendor_id", "month", name="uq_fin_tds_certificate"),)

    id = _pk()
    tenant_id = _tenant()
    number = Column(String(30), nullable=False)
    month = Column(String(7), nullable=False)
    vendor_id = Column(String(36), ForeignKey("fin_vendors.id"), nullable=False)
    snapshot_json = Column(Text, nullable=False)
    issued_by, issued_at = _made()


# ------------------------------------------------------------------------------------------------
# Phase 6: audit (F26), publication and Finance Commission conditions (F27), credit rating (F28),
# municipal bonds (F29) and the financial health view (F30)
# ------------------------------------------------------------------------------------------------

class FinAuditSample(Base):
    """Vouchers drawn by internal audit for checking. The seed is kept so the same draw can be shown again."""
    __tablename__ = "fin_audit_samples"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_audit_sample_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(30), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    above = Column(MONEY, nullable=False)
    random_count = Column(Integer, nullable=False)
    seed = Column(String(40), nullable=False)
    population = Column(Integer, nullable=False)
    population_value = Column(MONEY, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinAuditSampleItem(Base):
    __tablename__ = "fin_audit_sample_items"
    __table_args__ = (Index("ix_fin_audit_sample_items", "sample_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    sample_id = Column(String(36), ForeignKey("fin_audit_samples.id"), nullable=False)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)
    why = Column(String(10), nullable=False)  # VALUE (above the amount) or DRAWN
    status = Column(String(10), nullable=False, default="PENDING")  # PENDING, IN_ORDER, QUERY
    remark = Column(Text, nullable=True)
    checked_by = Column(String(150), nullable=True)
    checked_at = Column(DateTime, nullable=True)


class FinAuditPara(Base):
    """An audit query (internal) or objection (statutory), tracked until it is closed."""
    __tablename__ = "fin_audit_paras"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_audit_para_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(30), nullable=False)
    source = Column(String(10), nullable=False)  # INTERNAL, STATUTORY, CAG
    audit_year = Column(String(10), nullable=False)
    reference = Column(String(80), nullable=True)  # the para number in the audit report
    title = Column(String(200), nullable=False)
    details = Column(Text, nullable=False)
    category = Column(String(15), nullable=False)
    amount = Column(MONEY, nullable=False, default=0)
    raised_on = Column(Date, nullable=False)
    reply_due = Column(Date, nullable=True)
    assigned_to = Column(String(150), nullable=True)
    status = Column(String(10), nullable=False, default="OPEN")  # OPEN, REPLIED, CLOSED, DROPPED
    recovered = Column(MONEY, nullable=False, default=0)
    closure_ref = Column(String(120), nullable=True)
    raised_by = Column(String(150), nullable=False)
    closed_by = Column(String(150), nullable=True)
    closed_on = Column(Date, nullable=True)
    sample_item_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinAuditParaVoucher(Base):
    __tablename__ = "fin_audit_para_vouchers"
    __table_args__ = (UniqueConstraint("para_id", "voucher_id", name="uq_fin_audit_para_voucher"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    para_id = Column(String(36), ForeignKey("fin_audit_paras.id"), nullable=False)
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False)


class FinAuditReply(Base):
    __tablename__ = "fin_audit_replies"
    __table_args__ = (Index("ix_fin_audit_replies", "para_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    para_id = Column(String(36), ForeignKey("fin_audit_paras.id"), nullable=False)
    kind = Column(String(10), nullable=False)  # REPLY, REMARK, CLOSED, DROPPED, REOPENED
    text = Column(Text, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinPublication(Base):
    """
    Accounts of a year, provisional or audited, published for the public. Those made here keep the statements as they stood;
    years before the books began are recorded with where they are published.
    """
    __tablename__ = "fin_publications"
    __table_args__ = (Index("ix_fin_publications_year", "tenant_id", "year_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_code = Column(String(10), nullable=False)
    year_id = Column(String(36), nullable=True)
    kind = Column(String(12), nullable=False)  # PROVISIONAL, AUDITED
    status = Column(String(10), nullable=False, default="PREPARED")  # PREPARED, PUBLISHED, WITHDRAWN
    snapshot_json = Column(Text, nullable=True)
    auditor = Column(String(200), nullable=True)
    opinion = Column(String(15), nullable=True)
    audited_on = Column(Date, nullable=True)
    external_url = Column(String(300), nullable=True)
    published_on = Column(Date, nullable=True)
    national_ref = Column(String(120), nullable=True)  # acknowledgement from the national platform
    national_on = Column(Date, nullable=True)
    withdraw_reason = Column(Text, nullable=True)
    prepared_by = Column(String(150), nullable=False)
    published_by = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinFcCheck(Base):
    """A Finance Commission condition confirmed by hand for a grant year."""
    __tablename__ = "fin_fc_checks"
    __table_args__ = (Index("ix_fin_fc_checks", "tenant_id", "year_code", "code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    year_code = Column(String(10), nullable=False)
    code = Column(String(30), nullable=False)
    met = Column(Boolean, nullable=False)
    evidence = Column(String(300), nullable=False)
    checked_by = Column(String(150), nullable=False)
    checked_at = Column(DateTime, default=utcnow, nullable=False)


class FinRating(Base):
    __tablename__ = "fin_ratings"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_fin_rating_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    number = Column(String(30), nullable=False)
    agency = Column(String(150), nullable=False)
    kind = Column(String(12), nullable=False)  # INITIAL, SURVEILLANCE
    requested_on = Column(Date, nullable=False)
    status = Column(String(12), nullable=False, default="IN_PROGRESS")  # IN_PROGRESS, RATED, CLOSED
    rating = Column(String(20), nullable=True)
    outlook = Column(String(20), nullable=True)
    rated_on = Column(Date, nullable=True)
    review_due = Column(Date, nullable=True)
    pack_json = Column(Text, nullable=True)  # the pack as it was sent
    pack_sent_on = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinRatingQuery(Base):
    __tablename__ = "fin_rating_queries"
    __table_args__ = (Index("ix_fin_rating_queries", "rating_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    rating_id = Column(String(36), ForeignKey("fin_ratings.id"), nullable=False)
    asked_on = Column(Date, nullable=False)
    question = Column(Text, nullable=False)
    due_on = Column(Date, nullable=True)
    answer = Column(Text, nullable=True)
    answered_on = Column(Date, nullable=True)
    answered_by = Column(String(150), nullable=True)


class FinBond(Base):
    __tablename__ = "fin_bonds"
    __table_args__ = (UniqueConstraint("tenant_id", "bond_no", name="uq_fin_bond_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_no = Column(String(30), nullable=False)
    name = Column(String(200), nullable=False)
    purpose = Column(Text, nullable=False)
    green = Column(Boolean, nullable=False, default=False)
    amount = Column(MONEY, nullable=False)
    coupon_rate = Column(Numeric(7, 4), nullable=False)
    tenor_years = Column(Integer, nullable=False)
    coupon_months = Column(Integer, nullable=False)
    redemption_instalments = Column(Integer, nullable=False)  # 1: repaid in one sum at the end
    fund_id = Column(String(36), ForeignKey("fin_funds.id"), nullable=False)
    function_id = Column(String(36), ForeignKey("fin_functions.id"), nullable=False)
    liability_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    interest_head_id = Column(String(36), ForeignKey("fin_account_heads.id"), nullable=False)
    proceeds_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    escrow_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    interest_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    reserve_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    sinking_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    operating_bank_id = Column(String(36), ForeignKey("fin_bank_accounts.id"), nullable=False)
    reserve_required = Column(MONEY, nullable=False)
    pledged_modules = Column(String(40), nullable=False)  # comma separated: PTX, WTR
    route_collections = Column(Boolean, nullable=False, default=True)  # move pledged collections from the operating account
    coverage_minimum = Column(Numeric(6, 2), nullable=False)
    trustee = Column(String(150), nullable=False)
    merchant_banker = Column(String(150), nullable=True)
    exchange = Column(String(80), nullable=True)
    isin = Column(String(20), nullable=True)
    status = Column(String(10), nullable=False, default="PROPOSED")  # PROPOSED, ISSUED, DROPPED
    issue_date = Column(Date, nullable=True)
    voucher_id = Column(String(36), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinBondApproval(Base):
    __tablename__ = "fin_bond_approvals"
    __table_args__ = (Index("ix_fin_bond_approvals", "bond_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    kind = Column(String(10), nullable=False)  # COUNCIL, STATE, OTHER
    reference = Column(String(150), nullable=False)
    approved_on = Column(Date, nullable=False)
    recorded_by = Column(String(150), nullable=False)


class FinBondDue(Base):
    __tablename__ = "fin_bond_dues"
    __table_args__ = (Index("ix_fin_bond_dues", "bond_id", "number"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    number = Column(Integer, nullable=False)
    due_on = Column(Date, nullable=False)
    principal = Column(MONEY, nullable=False)
    interest = Column(MONEY, nullable=False)


class FinBondUse(Base):
    """Posted spending shown as paid from the money a bond raised."""
    __tablename__ = "fin_bond_uses"
    __table_args__ = (Index("ix_fin_bond_uses", "bond_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    voucher_line_id = Column(String(36), ForeignKey("fin_voucher_lines.id"), nullable=False)
    project = Column(String(200), nullable=False)
    amount = Column(MONEY, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinEscrowRun(Base):
    """One pass of the escrow: pledged collections in, reserves topped up in order, the rest released."""
    __tablename__ = "fin_escrow_runs"
    __table_args__ = (Index("ix_fin_escrow_runs", "bond_id", "run_date"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    run_date = Column(Date, nullable=False)
    collections_from = Column(Date, nullable=False)
    collected = Column(MONEY, nullable=False)
    routed = Column(MONEY, nullable=False)
    to_interest = Column(MONEY, nullable=False)
    to_sinking = Column(MONEY, nullable=False)
    to_reserve = Column(MONEY, nullable=False)
    released = Column(MONEY, nullable=False)
    shortfall = Column(MONEY, nullable=False)
    voucher_id = Column(String(36), nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FinCovenant(Base):
    """A covenant to keep or a disclosure to make, with its date."""
    __tablename__ = "fin_covenants"
    __table_args__ = (Index("ix_fin_covenants", "bond_id", "due_on"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    kind = Column(String(12), nullable=False)  # DISCLOSURE, COVENANT
    title = Column(String(200), nullable=False)
    to_whom = Column(String(120), nullable=True)
    due_on = Column(Date, nullable=False)
    repeat_months = Column(Integer, nullable=False, default=0)
    done_on = Column(Date, nullable=True)
    reference = Column(String(150), nullable=True)
    done_by = Column(String(150), nullable=True)


class FinBondIncentive(Base):
    __tablename__ = "fin_bond_incentives"
    __table_args__ = (Index("ix_fin_bond_incentives", "bond_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bond_id = Column(String(36), ForeignKey("fin_bonds.id"), nullable=False)
    rate_percent = Column(Numeric(7, 4), nullable=False)
    amount = Column(MONEY, nullable=False)
    claimed_on = Column(Date, nullable=False)
    reference = Column(String(120), nullable=False)
    voucher_id = Column(String(36), nullable=True)  # the receipt, once the money arrives
    received_on = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)


class FinHealthSnapshot(Base):
    """The Financial Health Index as it stood on a day, so that its movement can be shown."""
    __tablename__ = "fin_health_snapshots"
    __table_args__ = (UniqueConstraint("tenant_id", "day", name="uq_fin_health_day"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    day = Column(Date, nullable=False)
    score = Column(Numeric(5, 1), nullable=False)
    figures_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
