"""
Small helpers every module API needs: business dates, error shortcuts, pagination (AGENTS.md 3.1) and JSON for text columns.
Property Tax and Water still carry their own copies; new modules start from these.
"""
import datetime
import json
import os
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BUSINESS_UTC_OFFSET = datetime.timedelta(minutes=int(os.getenv("PTX_TZ_OFFSET_MINUTES", "330")))


def utcnow() -> datetime.datetime:
    """Naive UTC timestamp (columns are TIMESTAMP WITHOUT TIME ZONE, like the core models)."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def today() -> datetime.date:
    """Business date in the city's local time (IST by default); timestamps are stored in UTC."""
    return (utcnow() + BUSINESS_UTC_OFFSET).date()


def dumps(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


def loads(text: Optional[str], default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


def forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def not_found(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)


async def paginate(db: AsyncSession, stmt, skip: int, limit: int):
    """Returns (rows, total) for list endpoints with search, skip and limit."""
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.offset(skip).limit(limit))).all()
    return rows, total


def page(items: List[Any], total: int, skip: int, limit: int) -> Dict:
    return {"items": items, "total": total, "skip": skip, "limit": limit}
