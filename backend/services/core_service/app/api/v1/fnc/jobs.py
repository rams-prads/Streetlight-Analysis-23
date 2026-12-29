"""What runs by itself every few hours: the register kept whole, ratings and due days moved on, visits put on the list, and owners reminded. Safe to run twice."""
import datetime
from typing import Dict

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import today
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncVisit

from .register import rate, take_in
from .renewals import remind
from .rules import settings_of
from .visits import new_visit, plan_visit


async def daily(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    s, A, B, V = await settings_of(db, tenant_id), FncApplication, FncBuilding, FncVisit
    taken = await take_in(db, s, tenant_id)
    # inspections set before visits were kept
    set_ = (await db.execute(select(A).where(A.tenant_id == tenant_id, A.status == "INSPECTION", A.inspected_at.is_(None), A.inspection_at.isnot(None), ~exists().where(and_(V.tenant_id == A.tenant_id, V.app_no == A.app_no, V.state == "DUE"))))).scalars().all()
    for a in set_:
        await new_visit(db, tenant_id, "APPLICATION", a.inspection_at.date(), app_no=a.app_no, set_for=a.inspection_at)
    soon, planned = today() + datetime.timedelta(days=int(s["visits"]["aheadDays"])), 0
    for b in (await db.execute(select(B).where(B.tenant_id == tenant_id, B.state != "GONE").order_by(B.building_no))).scalars().all():
        await rate(db, s, b)
        if b.visit_due is None or b.visit_due > soon:
            continue
        if await db.scalar(select(V.id).where(V.tenant_id == tenant_id, V.building_no == b.building_no, V.purpose.in_(("PERIODIC", "AFTER_FIRE")), V.state.in_(("DUE", "RETURNED", "REPORTED"))).limit(1)) is None:
            await plan_visit(db, b, "PERIODIC", b.visit_due, f"Its turn: every {s['visits']['everyMonths'][b.grade]} months for {b.grade.lower()} risk")
            planned += 1
    sent = await remind(db, s, tenant_id)
    await db.commit()
    return {"taken": taken, "planned": planned, "reminded": sent}
