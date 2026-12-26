"""
Module 4 (FIN) - Finance & Accounting API, mounted at /api/v1/fin. The single general ledger of the city.

Phase 1 (the books): chart of accounts, funds, functions, financial years, maker-checker double-entry vouchers, opening
balances, ledger, cash and bank book and trial balance. Phase 2 (money in): daily vouchers posted from Property Tax and Water,
bank accounts, bank deposits and online settlements, receipt realisation and refundable deposits. Phase 3 (money out): the
payee master, budget and budget control, bills with deductions, advances and imprest, and payment orders. Phase 4 (banking
and closing): bank statements and reconciliation, month-end checks and accruals, the year-end close and the financial
statements. Phase 5 (statutory and assets): grants, payroll posting, the asset register and depreciation, borrowings and
investments, stock valuation and GST. Phase 6 (oversight): audit queries and sampling, publication of accounts and Finance
Commission conditions, the credit rating pack, municipal bonds with their escrow, and the finance dashboard and health index.
Added since: offices that keep their own accounts and their consolidation, functionaries, pension and leave liabilities, and the
file for the national platform.
"""
from fastapi import APIRouter

from . import (
    ahead, advances, money_map, recon_suggest, assets, audit, banking, bills, bonds, books, budget, closing, deposits, grants, gst, insights, liabilities,
    masters, national, offices, payments, payroll,
    posting, publication, rating, reconciliation, statements, stock, treasury, vendors, vouchers,
)

router = APIRouter(prefix="/fin")
router.include_router(masters.router, tags=["Finance - Chart, funds and years"])
router.include_router(offices.router, tags=["Finance - Offices and codes"])
router.include_router(vouchers.router, tags=["Finance - Vouchers"])
router.include_router(books.router, tags=["Finance - Books"])
router.include_router(posting.router, tags=["Finance - Module postings"])
router.include_router(banking.router, tags=["Finance - Banking"])
router.include_router(deposits.router, tags=["Finance - Deposits"])
router.include_router(vendors.router, tags=["Finance - Payees"])
router.include_router(budget.router, tags=["Finance - Budget"])
router.include_router(bills.router, tags=["Finance - Bills"])
router.include_router(advances.router, tags=["Finance - Advances"])
router.include_router(payments.router, tags=["Finance - Payments"])
router.include_router(reconciliation.router, tags=["Finance - Bank reconciliation"])
router.include_router(closing.router, tags=["Finance - Month and year close"])
router.include_router(statements.router, tags=["Finance - Statements"])
router.include_router(grants.router, tags=["Finance - Grants"])
router.include_router(payroll.router, tags=["Finance - Payroll"])
router.include_router(liabilities.router, tags=["Finance - Pension and leave"])
router.include_router(assets.router, tags=["Finance - Fixed assets"])
router.include_router(treasury.router, tags=["Finance - Loans and investments"])
router.include_router(stock.router, tags=["Finance - Stock"])
router.include_router(gst.router, tags=["Finance - GST"])
router.include_router(audit.router, tags=["Finance - Audit"])
router.include_router(national.router, tags=["Finance - National platform"])
router.include_router(publication.router, tags=["Finance - Publication"])
router.include_router(publication.public, tags=["Finance - Published accounts (no sign-in)"])
router.include_router(rating.router, tags=["Finance - Credit rating"])
router.include_router(bonds.router, tags=["Finance - Municipal bonds"])
router.include_router(insights.router, tags=["Finance - Dashboard"])
router.include_router(ahead.router, tags=["Finance - Money ahead"])
router.include_router(money_map.router, tags=["Finance - Money map"])
router.include_router(recon_suggest.router, tags=["Finance - Bank reconciliation"])
