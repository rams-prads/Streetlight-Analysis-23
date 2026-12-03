"""
Module 4 (FIN) - Finance & Accounting API, mounted at /api/v1/fin. The single general ledger of the city.

Phase 1 (the books): chart of accounts, funds, functions, financial years, maker-checker double-entry vouchers, opening
balances, ledger, cash and bank book and trial balance. Automatic postings from Property Tax and Water are phase 2.
"""
from fastapi import APIRouter

from . import books, masters, vouchers

router = APIRouter(prefix="/fin")
router.include_router(masters.router, tags=["Finance - Chart, funds and years"])
router.include_router(vouchers.router, tags=["Finance - Vouchers"])
router.include_router(books.router, tags=["Finance - Books"])
