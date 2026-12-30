"""
Module 17 (INV) - Inventory and Stores: items, stores and what they hold, requests and issue slips, transfers, buying, goods received, expiry, fuel, safety
gear, tools, counts and disposal (SRS INV-FR-001 to 017).
"""
from fastapi import APIRouter

from . import (activity, corrections, counts, disposal, expiry, fuel, gear, issues, items, jobs, orders, oversight, planning, purchase, receipts, report, requests, stores, suppliers, tools, transfers,  # noqa: F401
               uploads)

router = APIRouter(prefix="/inv", tags=["Inventory & Stores (Module 17)"])
for part in (oversight, items, stores, requests, issues, transfers, corrections, planning, suppliers, purchase, orders, receipts, expiry, fuel, gear, tools, counts, disposal, report, uploads, activity):
    router.include_router(part.router)
