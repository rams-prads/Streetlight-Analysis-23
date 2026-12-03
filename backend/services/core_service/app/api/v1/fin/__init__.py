"""
Module 4 (FIN) - Finance & Accounting API, mounted at /api/v1/fin. The single general ledger of the city.

Phase 1 (the books): chart of accounts, funds, functions, financial years, maker-checker double-entry vouchers, opening
balances, ledger, cash and bank book and trial balance. Phase 2 (money in): daily vouchers posted from Property Tax and Water,
bank accounts, bank deposits and online settlements, receipt realisation and refundable deposits.
"""
from fastapi import APIRouter

from . import banking, books, deposits, masters, posting, vouchers

router = APIRouter(prefix="/fin")
router.include_router(masters.router, tags=["Finance - Chart, funds and years"])
router.include_router(vouchers.router, tags=["Finance - Vouchers"])
router.include_router(books.router, tags=["Finance - Books"])
router.include_router(posting.router, tags=["Finance - Module postings"])
router.include_router(banking.router, tags=["Finance - Banking"])
router.include_router(deposits.router, tags=["Finance - Deposits"])
