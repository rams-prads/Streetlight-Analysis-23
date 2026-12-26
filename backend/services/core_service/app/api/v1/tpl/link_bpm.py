"""What Town Planning reads from Building Permissions, and the lines it writes in a permission's history (SRS I-01, I-28, TPL-FR-012, 013)."""
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import loads
from app.db.bpm_models import BpmApplication
from app.db.tpl_land_models import TplHandoff
from app.db.tpl_models import TplCase

from .common import TplContext
from .handoff import DELIVER

A = BpmApplication
STATUS_TEXT = {"FEE_DUE": "Fee to be paid", "SCRUTINY": "Being checked", "INSPECTION": "Site to be inspected", "APPROVED": "Permitted", "CONSTRUCTION": "Permitted, being built", "OC_ISSUED": "Completed", "REJECTED": "Refused", "REVOKED": "Cancelled"}
LIVE = ("APPROVED", "CONSTRUCTION", "OC_ISSUED")  # what a building may lawfully stand on
REACH_M = 30


async def find_permit(db: AsyncSession, tenant_id: str, number: str) -> Optional[BpmApplication]:
    no = number.strip().upper()
    return await db.scalar(select(A).where(A.tenant_id == tenant_id, or_(func.upper(A.app_no) == no, func.upper(A.permit_no) == no)).limit(1))


async def permits_at(db: AsyncSession, tenant_id: str, case: TplCase, number: Optional[str] = None) -> List[Dict[str, Any]]:
    """Permissions asked for at this place: the one named, those within 30 m, and those on the same survey number; the ones that count first."""
    found: Dict[str, BpmApplication] = {}
    if (number or "").strip():
        named = await find_permit(db, tenant_id, number)
        if named is not None:
            found[named.id] = named
    if case.latitude is not None:
        d = 0.0005  # about 50 m; measured properly below
        for a in (await db.execute(select(A).where(A.tenant_id == tenant_id, A.lat.between(case.latitude - d, case.latitude + d), A.lng.between(case.longitude - d, case.longitude + d)))).scalars().all():
            if geo.distance_m((a.lng, a.lat), (case.longitude, case.latitude)) <= REACH_M:
                found[a.id] = a
    if (case.survey_no or "").strip():
        for a in (await db.execute(select(A).where(A.tenant_id == tenant_id, func.upper(A.survey_no) == case.survey_no.strip().upper()).limit(10))).scalars().all():
            found[a.id] = a
    rows = sorted(found.values(), key=lambda a: (a.status not in LIVE, a.app_no))
    return [{"appNo": a.app_no, "permitNo": a.permit_no, "live": a.status in LIVE, "status": a.status, "statusText": STATUS_TEXT.get(a.status, "In progress"), "floors": a.floors, "builtUpSqm": a.built_up_sqm, "name": a.applicant_name} for a in rows[:5]]


async def _tell_status(db: AsyncSession, ctx: TplContext, h: TplHandoff) -> str:
    """How a building with deviations was settled, as a line in the permission's own history."""
    from app.api.v1.bpm import add_event
    d = loads(h.details_json, {})
    a = await find_permit(db, ctx.tenant_id, d["permitNo"])
    if a is None:
        return f"{d['permitNo']} is an older permission, not in this system"
    add_event(a, "Town Planning", "PLANNING_NOTE", f"{h.case_no}: {d['says']}")
    return f"noted on {a.app_no}"


DELIVER[("BPM", "STATUS")] = _tell_status
