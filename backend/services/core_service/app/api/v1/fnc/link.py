"""
Fire NOC's ties to other modules: Building Permissions asks for a provisional or a final NOC and hears the answer by itself (SRS I-02), and a NOC finds its
property once Property Tax has given the building a number (FNC-FR-004).
"""
import json
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import commas, utcnow
from app.db.bpm_models import BpmApplication
from app.db.fnc_models import FncApplication
from app.db.fnc_work_models import FncDetail
from app.db.ptx_models import PtxProperty

from .rules import add_event, details_of, fee_for, grade, next_number, settings_of


async def open_for_permit(db: AsyncSession, permit: BpmApplication, kind: str, *, part: Optional[str] = None, built_up: Optional[float] = None, height: Optional[float] = None) -> str:
    """Opens the application Building Permissions asks for, in the owner's name, so nothing is typed twice. Returns its number."""
    s, now = await settings_of(db, permit.tenant_id), utcnow()
    n = s["nbc"]
    occupancy = n["fromBuildingUse"].get(permit.building_use, "COMMERCIAL")
    area, tall = built_up or permit.built_up_sqm, height or permit.height_m
    people = round(area / float(n["sqmPerPerson"].get(occupancy, n["sqmPerPerson"]["default"])))
    score, g, reasons = grade(s, occupancy, tall, people, area, False)
    a = FncApplication(tenant_id=permit.tenant_id, sub_tenant_id=permit.sub_tenant_id, app_no=f"{permit.tenant_id}-FNC-{await next_number(db, permit.tenant_id, 'application'):07d}", kind=kind,
                       building_name=permit.project_name + (f", {part}" if part else ""), address=permit.address, ward_no=permit.ward_no, lat=permit.lat, lng=permit.lng, occupancy=occupancy, height_m=tall, floors=permit.floors,
                       built_up_sqm=area, occupants=people, applicant_name=permit.applicant_name, applicant_mobile=permit.applicant_mobile, applicant_username=permit.applicant_username, channel="PERMIT",
                       risk_score=score, risk_grade=g, risk_reasons_json=json.dumps(reasons), fee=fee_for(s, kind, tall, area, occupancy), status="FEE_DUE", checklist_json="{}", events_json="[]", created_at=now, updated_at=now)
    a.property_upin = await _upin_of(db, permit)
    add_event(a, "Building Permissions", "RECEIVED", f"Asked for by {permit.app_no}. Graded {g.lower()} risk ({score} points); fee Rs {commas(a.fee)}")
    db.add_all([a, FncDetail(tenant_id=permit.tenant_id, app_no=a.app_no, permit_app_no=permit.app_no)])
    await db.flush()
    return a.app_no


async def tell_permit(db: AsyncSession, a: FncApplication, ok: bool, why: Optional[str] = None) -> None:
    d = (await details_of(db, a.tenant_id, [a.app_no])).get(a.app_no)
    if d is not None and d.permit_app_no:
        from app.api.v1.bpm import fire_answer
        await fire_answer(db, a.tenant_id, d.permit_app_no, a.app_no, ok, a.certificate_no if ok else None, why)


async def permit_of(db: AsyncSession, tenant_id: str, app_no: str) -> Optional[BpmApplication]:
    return await db.scalar(select(BpmApplication).join(FncDetail, FncDetail.permit_app_no == BpmApplication.app_no).where(FncDetail.tenant_id == tenant_id, FncDetail.app_no == app_no, BpmApplication.tenant_id == tenant_id))


async def _upin_of(db: AsyncSession, permit: Any) -> Optional[str]:
    if not permit.permit_no:
        return None
    return await db.scalar(select(PtxProperty.upin).where(PtxProperty.tenant_id == permit.tenant_id, PtxProperty.building_permission_no == permit.permit_no).limit(1))


async def find_properties(db: AsyncSession, tenant_id: str) -> int:
    """Run by the background job: NOCs whose building has been given its number since."""
    A = FncApplication
    rows = (await db.execute(select(A, PtxProperty.upin).join(FncDetail, FncDetail.app_no == A.app_no).join(BpmApplication, BpmApplication.app_no == FncDetail.permit_app_no).join(
        PtxProperty, PtxProperty.building_permission_no == BpmApplication.permit_no).where(
        A.tenant_id == tenant_id, FncDetail.tenant_id == tenant_id, BpmApplication.tenant_id == tenant_id, PtxProperty.tenant_id == tenant_id, A.property_upin.is_(None), A.status != "REJECTED"))).all()
    for a, upin in rows:
        a.property_upin = upin
        add_event(a, "Property Tax", "PROPERTY_FOUND", f"The building now has the property number {upin}")
    if rows:
        await db.commit()
    return len(rows)
