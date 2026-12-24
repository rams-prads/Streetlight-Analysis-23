"""What other modules ask Town Planning about a place, and what they were told, so that a later change can find them again (SRS I-01, I-29)."""
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import dumps, loads, utcnow
from app.db.tpl_models import TplAnswer, TplRuleSet

from .check import facts_of, find_spot, look_up


async def plan_at(db: AsyncSession, tenant_id: str, lat: Optional[float], lng: Optional[float], *, use: Optional[str] = None, height_m: Optional[float] = None, shapes: bool = False) -> Optional[Dict[str, Any]]:
    """The answer for a place, or None when the city does not use Town Planning or no place was given: the asking module then goes on as before."""
    if lat is None or lng is None or not await db.scalar(select(TplRuleSet.id).where(TplRuleSet.tenant_id == tenant_id, TplRuleSet.state == "IN_FORCE").limit(1)):
        return None
    answer = await look_up(db, tenant_id, await find_spot(db, tenant_id, lat=lat, lng=lng), use=use, height_m=height_m, shapes=shapes)
    return answer if shapes else facts_of(answer)


async def _row(db: AsyncSession, tenant_id: str, module: str, ref_no: str) -> Optional[TplAnswer]:
    return await db.scalar(select(TplAnswer).where(TplAnswer.tenant_id == tenant_id, TplAnswer.module == module, TplAnswer.ref_no == ref_no))


async def remember(db: AsyncSession, tenant_id: str, module: str, ref_no: str, answer: Dict[str, Any]) -> None:
    """Keeps the answer given for an application, so that it is asked again when the plan, a rule or a protected area changes."""
    row = await _row(db, tenant_id, module, ref_no)
    if row is None:
        row = TplAnswer(tenant_id=tenant_id, module=module, ref_no=ref_no)
        db.add(row)
    row.latitude, row.longitude, row.answer_json, row.is_open, row.asked_at = answer["place"]["latitude"], answer["place"]["longitude"], dumps(answer), True, utcnow()


async def remembered(db: AsyncSession, tenant_id: str, module: str, ref_no: str) -> Optional[Dict[str, Any]]:
    row = await _row(db, tenant_id, module, ref_no)
    return loads(row.answer_json, None) if row else None
