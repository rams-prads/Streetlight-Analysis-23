"""
Module 6, User Charges (SRS UCH-FR-001 to 022): waste charges, vending fees, spot fines, pickups, bookings of public places, parking and road permits.
"""
from fastapi import APIRouter

from . import activity, billing, citizen, fines, money, oversight, parking, rates, recovery, roads, spaces, uploads, users, vendors

router = APIRouter(prefix="/uch", tags=["User Charges"])
for part in (oversight, activity, citizen, rates, users, vendors, billing, money, recovery, fines, spaces, parking, roads, uploads):
    router.include_router(part.router)
