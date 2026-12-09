"""
Check a licence (TRL-T01): anyone can type the number printed on a licence, or scan its code, and see whether it is genuine
and in force. No sign-in, and nothing personal: the trade's name, its trade and place, and the dates.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_read_db

from .licensing import public_check

router = APIRouter(prefix="/public")


@router.get("/licences/{licence_no}")
async def check_licence(licence_no: str, tenant: str = Query(..., min_length=2, max_length=50), db: AsyncSession = Depends(get_read_db)):
    return await public_check(db, tenant.strip().upper(), licence_no)
