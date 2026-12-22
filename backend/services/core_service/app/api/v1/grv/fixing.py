"""
Marking a complaint fixed: the same whether its own department did the work (GRV-G11) or the module it was handed to reports it done
(SRS GRV-FR-014). The proof is checked and kept by whoever calls this.
"""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvTicket, utcnow
from .common import GrvContext, add_event, get_setting, tell_citizen
from .guarantee import settle


async def mark_fixed(db: AsyncSession, ctx: GrvContext, t: GrvTicket, remark: str, photo_ref: Optional[str], lat: Optional[float], lng: Optional[float],
                     distance: Optional[float]) -> None:
    now, before = utcnow(), t.status
    t.status = "RESOLVED"
    t.resolution_remark, t.resolution_photo_ref = remark, photo_ref
    t.resolution_latitude, t.resolution_longitude = lat, lng
    t.resolved_at, t.resolved_by = now, ctx.username
    t.resolved_within_sla = now <= t.sla_due_at
    t.audit_status = "DUE" if t.audit_status == "FAILED" else None  # work that failed a check is checked again
    add_event(db, ctx, t, "RESOLVED", remark, from_status=before, to_status="RESOLVED",
              data={"photoRef": photo_ref, "latitude": lat, "longitude": lng, "distanceM": distance, "withinTimeLimit": t.resolved_within_sla})
    days = await get_setting(db, t.tenant_id, "reopen.days")
    await tell_citizen(db, t, "RESOLVED", f"marked fixed: {remark}. Tell us within {days} days if it is fixed and how you feel about it, or reopen it if it is not.",
                       f"పరిష్కరించబడింది: {remark}. {days} రోజుల్లో పరిష్కారమైందో, మీకు ఎలా అనిపించిందో చెప్పండి, లేదా కాకపోతే మళ్లీ తెరవండి.")
    for j in (await db.execute(select(GrvTicket).where(GrvTicket.merged_into_id == t.id))).scalars().all():
        await tell_citizen(db, j, "RESOLVED_JOINED", f"the problem (taken up as {t.ticket_no}) is fixed: {remark}.",
                           f"సమస్య ({t.ticket_no}) పరిష్కరించబడింది: {remark}.")
    await settle(db, ctx, t)
