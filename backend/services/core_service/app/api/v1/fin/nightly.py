"""
The daily posting run: soon after midnight (city time) every city whose books have a starting date gets whatever its linked
modules recorded. Running it twice is harmless, since each module record can reach the books only once.
"""
import asyncio
import datetime
import logging

from sqlalchemy import select

from app.core.module_kit import BUSINESS_UTC_OFFSET, utcnow
from app.db.fin_models import FinSetting
from app.db.session import AsyncSessionLocal
from .common import FinContext
from .posting import run_postings

logger = logging.getLogger("urban-fin")
RUN_AT = datetime.time(0, 30)


def seconds_until_next_run(now_utc: datetime.datetime) -> float:
    local = now_utc + BUSINESS_UTC_OFFSET
    due = datetime.datetime.combine(local.date(), RUN_AT)
    if due <= local:
        due += datetime.timedelta(days=1)
    return (due - local).total_seconds()


async def post_all_cities() -> None:
    async with AsyncSessionLocal() as db:
        tenants = (await db.execute(select(FinSetting.tenant_id).where(FinSetting.key == "posting.beginDate").distinct())).scalars().all()
    for tenant in tenants:
        try:
            async with AsyncSessionLocal() as db:
                ctx = FinContext(tenant_id=tenant, user={}, username="system:nightly", roles=set())
                result = await run_postings(db, ctx)
                await db.commit()
            logger.info("Nightly posting for %s: %s entries, %s vouchers, problems: %s", tenant, result["entries"], result["vouchers"], result["problems"])
        except Exception:
            logger.exception("Nightly posting failed for %s; it will run again tomorrow, or use Post now.", tenant)


async def post_every_night() -> None:
    while True:
        await asyncio.sleep(seconds_until_next_run(utcnow()))
        await post_all_cities()
