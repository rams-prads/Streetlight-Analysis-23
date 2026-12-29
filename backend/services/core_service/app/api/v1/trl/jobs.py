"""What runs by itself every few hours for Trade Licences: prepaid years started, licences renewed or ended, reminders sent, and other modules told again of what still waits. Safe to run twice."""
import datetime
from typing import Dict

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import today
from app.db.session import get_write_db
from app.db.trl_models import TrlEstablishment, TrlNotice
from app.db.trl_more_models import TrlAutoRenewal

from .ahead import _day, start_years, turn_of_year
from .common import TrlContext, new_notice_no, renewal_settings, trl_context
from .publish import try_again

router = APIRouter()


async def remind(db: AsyncSession, tenant_id: str, now: datetime.date) -> int:
    """One reminder at each step before the last day, by SMS where a mobile is on record and by post where not."""
    s = await renewal_settings(db, tenant_id)
    steps = sorted(int(d) for d in s["remindDays"])
    E, N, sent = TrlEstablishment, TrlNotice, 0
    if not steps:
        return 0
    rows = (await db.execute(select(E).where(E.tenant_id == tenant_id, E.status == "IN_FORCE", E.valid_to >= now, E.valid_to <= now + datetime.timedelta(days=steps[-1])).order_by(E.licence_no))).scalars().all()
    ids = [e.id for e in rows]
    last: Dict[str, datetime.date] = {}
    alone = set()
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for est_id, on in (await db.execute(select(N.establishment_id, N.issued_on).where(N.establishment_id.in_(part), N.kind == "REMINDER"))).all():
            last[est_id] = max(on, last.get(est_id, on))
        alone |= set((await db.execute(select(TrlAutoRenewal.establishment_id).where(TrlAutoRenewal.establishment_id.in_(part), TrlAutoRenewal.is_on.is_(True)))).scalars().all())
    for est in rows:
        step = next(d for d in steps if (est.valid_to - now).days <= d)
        if est.id in last and last[est.id] >= est.valid_to - datetime.timedelta(days=step):
            continue
        text = (f"Licence {est.licence_no} of {est.name} ends on {_day(est.valid_to)} and renews by itself. Pay the new year's fee within {s['autoPayDays']} days after that." if est.id in alone
                else f"Licence {est.licence_no} of {est.name} ends on {_day(est.valid_to)}. Renew it online or at the licensing counter before then: a late fee is added afterwards.")
        db.add(N(tenant_id=tenant_id, establishment_id=est.id, kind="REMINDER", notice_no=await new_notice_no(db, tenant_id, "RENEWAL"), issued_on=now, channel="SMS" if est.owner_mobile else "POST", text=text, created_by="system"))
        sent += 1
    return sent


async def daily(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    now = today()
    started = await start_years(db, tenant_id, now)
    await db.flush()
    year = await turn_of_year(db, tenant_id, now)
    reminded = await remind(db, tenant_id, now)
    told = await try_again(db, tenant_id)
    await db.commit()
    return {"started": started, **year, "reminded": reminded, "toldAgain": told}


@router.post("/jobs/daily")
async def run_daily(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publish.manage")
    return await daily(db, ctx.tenant_id)
