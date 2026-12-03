"""
Module 4 (FIN) - Finance & Accounting data model, phase 1 (the books): chart of accounts, funds, functions, financial years
and months, and double-entry vouchers.

Every table is prefixed `fin_` and carries `tenant_id` (the city). A posted voucher is never edited or deleted: a mistake is
corrected by a second voucher that reverses it (FIN-FR-001, FIN-FR-023).
"""
import uuid

from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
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
