"""
Finance tables added after the first six phases: who a line is for beyond account and function (functionary, office), the offices
that keep their own accounts, pension and leave liabilities, and what was sent to the national platform.

They sit beside the existing tables, which are unchanged: a voucher line's extra codes are in `fin_line_codes`, one row for a
line that has any.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.fin_models import MONEY, _function, _fund, _head, _pk, _tenant, _uuid, _voucher
from app.db.session import Base


class FinFunctionary(Base):
    """The officer or section that answers for the money (the functionary code of the municipal accounts manual)."""
    __tablename__ = "fin_functionaries"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_functionary_code"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


class FinOffice(Base):
    """An office that keeps its own accounts, consolidated at head office. A city has one head office and any number of others."""
    __tablename__ = "fin_offices"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_office_code"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    is_head = Column(Boolean, nullable=False, default=False)
    zone_id = Column(String(36), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)


class FinOfficeWard(Base):
    """A ward's money belongs to one office."""
    __tablename__ = "fin_office_wards"
    __table_args__ = (UniqueConstraint("tenant_id", "ward_id", name="uq_fin_office_ward"),)

    id = _pk()
    tenant_id = _tenant()
    office_id = Column(String(36), ForeignKey("fin_offices.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=False)


class FinOfficeAccount(Base):
    """A cash or bank account an office keeps itself. Every other one is kept at head office."""
    __tablename__ = "fin_office_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", "account_head_id", name="uq_fin_office_account"),)

    id = _pk()
    tenant_id = _tenant()
    office_id = Column(String(36), ForeignKey("fin_offices.id"), nullable=False, index=True)
    account_head_id = _head()


class FinLineCode(Base):
    """
    The functionary and the office of one voucher line. The office is written when the line is, so moving a ward to another office
    later never changes past accounts. No office here means head office.
    """
    __tablename__ = "fin_line_codes"
    __table_args__ = (Index("ix_fin_line_codes_office", "tenant_id", "office_id"),)

    voucher_line_id = Column(String(36), ForeignKey("fin_voucher_lines.id"), primary_key=True)
    tenant_id = _tenant()
    voucher_id = Column(String(36), ForeignKey("fin_vouchers.id"), nullable=False, index=True)
    functionary_id = Column(String(36), ForeignKey("fin_functionaries.id"), nullable=True, index=True)
    office_id = Column(String(36), ForeignKey("fin_offices.id"), nullable=True)


class FinPayrollLineCode(Base):
    """The functionary and office Payroll gave for one line of a run."""
    __tablename__ = "fin_payroll_line_codes"

    payroll_line_id = Column(String(36), ForeignKey("fin_payroll_lines.id"), primary_key=True)
    tenant_id = _tenant()
    functionary_id = Column(String(36), ForeignKey("fin_functionaries.id"), nullable=True)
    office_id = Column(String(36), ForeignKey("fin_offices.id"), nullable=True)


class FinCloseOffice(Base):
    """What each office stood at when a year was closed, and what was eliminated to make the city's accounts (FIN-FR-024)."""
    __tablename__ = "fin_close_offices"

    id = _pk()
    tenant_id = _tenant()
    year_close_id = Column(String(36), ForeignKey("fin_year_closes.id"), nullable=False, index=True)
    office_id = Column(String(36), ForeignKey("fin_offices.id"), nullable=False)
    office_name = Column(String(120), nullable=False)
    income = Column(MONEY, nullable=False)
    expense = Column(MONEY, nullable=False)
    # debit (owed to this office by the others) less credit (owed by it); these add up to nothing
    with_others = Column(MONEY, nullable=False)


class FinStaffScheme(Base):
    """A promise to staff that builds up with service: pension, gratuity, leave encashment. Each has a liability account of its own."""
    __tablename__ = "fin_staff_schemes"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fin_staff_scheme_code"),
                      UniqueConstraint("tenant_id", "liability_head_id", name="uq_fin_staff_scheme_head"))

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    liability_head_id = _head()
    expense_head_id = _head()
    is_active = Column(Boolean, nullable=False, default=True)


class FinStaffValuation(Base):
    """What a scheme is worth on a date, and the voucher that brings the books to it."""
    __tablename__ = "fin_staff_valuations"

    id = _pk()
    tenant_id = _tenant()
    scheme_id = Column(String(36), ForeignKey("fin_staff_schemes.id"), nullable=False, index=True)
    fund_id = _fund()
    function_id = _function()
    as_on = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    held = Column(MONEY, nullable=False)  # what the books held just before
    basis = Column(String(10), nullable=False)  # ACTUARY, PAYROLL, ESTIMATE
    reference = Column(String(120), nullable=False)
    voucher_id = _voucher()
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class FinStaffClaim(Base):
    """Money due to one person from a scheme, such as leave encashed on retirement. Paid through a payment order."""
    __tablename__ = "fin_staff_claims"
    __table_args__ = (UniqueConstraint("tenant_id", "claim_no", name="uq_fin_staff_claim_no"),)

    id = _pk()
    tenant_id = _tenant()
    claim_no = Column(String(30), nullable=False)
    scheme_id = Column(String(36), ForeignKey("fin_staff_schemes.id"), nullable=False, index=True)
    fund_id = _fund()
    function_id = _function()
    employee_no = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    reason = Column(String(300), nullable=False)
    order_ref = Column(String(80), nullable=False)
    amount = Column(MONEY, nullable=False)
    account_number = Column(String(30), nullable=False)
    ifsc = Column(String(11), nullable=False)
    status = Column(String(10), nullable=False, default="REQUESTED")  # REQUESTED, APPROVED, REFUSED
    requested_by = Column(String(150), nullable=False)
    requested_at = Column(DateTime, nullable=False, default=utcnow)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)


class FinNationalFiling(Base):
    """One time a year's accounts were sent to the national platform, the file as it was sent, and what came back."""
    __tablename__ = "fin_national_filings"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = _tenant()
    publication_id = Column(String(36), ForeignKey("fin_publications.id"), nullable=False, index=True)
    status = Column(String(10), nullable=False, default="SENT")  # SENT, ACCEPTED, RETURNED
    file_json = Column(Text, nullable=True)
    file_hash = Column(String(64), nullable=True)
    reference = Column(String(120), nullable=False)
    sent_on = Column(Date, nullable=False)
    sent_by = Column(String(150), nullable=False)
    answered_on = Column(Date, nullable=True)
    answered_by = Column(String(150), nullable=True)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
