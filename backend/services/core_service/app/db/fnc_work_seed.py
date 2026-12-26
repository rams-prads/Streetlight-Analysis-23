"""Demo data for the second part of Fire NOC: receipts for fees already paid, fire plans of the provisional applications, and live tests of the final ones."""
import json
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.fnc.money import KIND_PART, book
from app.api.v1.fnc.plan import plan_rows, tests_for
from app.api.v1.fnc.rules import settings_of
from app.core.ptx_calc import money
from app.db.fnc_models import FncApplication
from app.db.fnc_work_models import FncDetail, FncLedger

logger = logging.getLogger("urban-fnc")
SITE = {"roadWidthM": 18, "gateWidthM": 6.5, "drivewayM": 7, "turningRadiusM": 9}
READINGS = {"HYDRANT": 3.9}


def _block(name: str, height: float, floors: int, area: float, **more) -> dict:
    return {"name": name, "heightM": height, "floors": floors, "builtUpSqm": area, "floorSqm": round(area / floors), "exits": 2, "staircases": 2, "stairWidthM": 1.5, "travelM": 26, "refugeAreas": 1 if height > 24 else 0, "fireLifts": 1,
            "hydrants": True, "sprinklers": False, "alarms": True, **more}


PLANS = {
    "Lakshmi Towers (residential)": [_block("Tower A", 39, 13, 7100, refugeAreas=2), _block("Tower B", 39, 13, 7100, refugeAreas=2)],
    "MGM Nursing Hostel": [_block("Hostel", 24, 8, 5600, travelM=36, fireLifts=0)],  # two points to put right
}


async def seed_fnc_work(db: AsyncSession, tenant: str) -> None:
    if await db.scalar(select(FncLedger.id).where(FncLedger.tenant_id == tenant).limit(1)):
        return
    s = await settings_of(db, tenant)
    for a in (await db.execute(select(FncApplication).where(FncApplication.tenant_id == tenant).order_by(FncApplication.created_at))).scalars().all():
        if a.fee_paid_at is not None and a.fee:
            await book.bring_in(db, a, [(KIND_PART[a.kind], money(a.fee))], a.fee_paid_at, a.fee_ref)
        blocks, detail = PLANS.get(a.building_name), None
        if a.kind == "PROVISIONAL" and blocks:
            plan = {"site": SITE, "blocks": blocks}
            detail = FncDetail(tenant_id=tenant, app_no=a.app_no, plan_json=json.dumps(plan), plan_at=a.fee_paid_at or a.created_at, plan_by=a.applicant_name)
            short = [r for r in plan_rows(s, a.occupancy, plan) if r["state"] != "OK"]
            events = json.loads(a.events_json)
            events.insert(1, {"at": a.created_at.isoformat() + "Z", "by": a.applicant_name, "action": "PLAN_CHECKED",
                              "remark": f"Fire plan of {len(blocks)} block{'' if len(blocks) == 1 else 's'} checked: " + ("everything meets the code" if not short else f"{len(short)} to put right: " + "; ".join(r["en"] for r in short))})
            a.events_json = json.dumps(events)
        elif a.kind == "FINAL" and a.inspected_at is not None:
            failed = a.status == "INSPECTION" and a.deficiency_due_at is not None
            tried = {t["code"]: {"ok": not (failed and t["code"] in ("HYDRANT", "PUMP", "SPRINKLER")), "reading": (2.1 if failed else READINGS[t["code"]]) if t["code"] in READINGS else None} for t in tests_for(s, a)}
            detail = FncDetail(tenant_id=tenant, app_no=a.app_no, tests_json=json.dumps(tried), tests_at=a.inspected_at, tests_by=a.inspector_name)
        if detail is not None:
            db.add(detail)
    await db.commit()
    logger.info("Fire NOC demo: receipts, fire plans and live tests added.")
