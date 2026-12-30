"""
Small helpers every module API needs: business dates, error shortcuts, pagination (AGENTS.md 3.1) and JSON for text columns.
Property Tax and Water still carry their own copies; new modules start from these.
"""
import contextlib
import datetime
import json
import os
import re
from contextvars import ContextVar
from decimal import Decimal
from typing import Any, Dict, Iterator, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BUSINESS_UTC_OFFSET = datetime.timedelta(minutes=int(os.getenv("PTX_TZ_OFFSET_MINUTES", "330")))


def counted(n: int, one: str) -> str:
    """1 plot, 2 plots: a count in a sentence."""
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


_AGO: ContextVar[datetime.timedelta] = ContextVar("days_ago", default=datetime.timedelta(0))


def utcnow() -> datetime.datetime:
    """Naive UTC timestamp (columns are TIMESTAMP WITHOUT TIME ZONE, like the core models)."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - _AGO.get()


def commas(value: Any) -> str:
    """Whole rupees with commas as people read them here: 60,00,00,000."""
    whole = f"{abs(Decimal(str(value))):.0f}"
    head, tail = whole[:-3], whole[-3:]
    return ("-" if value < 0 else "") + (re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," + tail if head else tail)


def clock_text(utc_naive: datetime.datetime) -> str:
    """A stored UTC time as people here read it on the clock, for sentences that are kept as text."""
    return f"{utc_naive + BUSINESS_UTC_OFFSET:%d %b %Y, %I:%M %p}"


def day_text(day: datetime.date) -> str:
    """A day as people write it: 5 Jan 2027."""
    return f"{day.day} {day:%b %Y}"


@contextlib.contextmanager
def days_ago(days: int) -> Iterator[None]:
    """Sample data only: inside it, this task's clock stands that many days back, so a seeded past goes through the same steps as real work."""
    token = _AGO.set(datetime.timedelta(days=days))
    try:
        yield
    finally:
        _AGO.reset(token)


def local_day(at: datetime.datetime) -> datetime.date:
    """The city's day a stored UTC time falls on: before half past five in the morning it is not the day UTC says."""
    return (at + BUSINESS_UTC_OFFSET).date()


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
