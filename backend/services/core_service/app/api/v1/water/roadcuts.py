"""
Roads cut to lay a connection (SRS WTR-FR-010): asked for when the site is inspected, permitted before the work order can start, then repaired
and the repair checked. Cuts made by repair crews (calls.py) are listed on the same page, so one place shows every road still open.

The road wing's own register comes with Engineering; until then the officer here records its permission number.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import money
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterApplication, WaterComplaint, utcnow
from app.db.water_call_models import WaterCall
from app.db.water_service_models import WaterRoadCut
from app.schemas.water_service import CutChecked, CutDecision, CutRepaired
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, get_setting, new_doc_no, not_found, page, paginate, timeline, today, ward_maps, water_context,
)

router = APIRouter(route_class=WaterAPIRoute)

STATE_TEXT = {"ASKED": "Waiting for permission", "GRANTED": "Permitted, not cut yet", "REFUSED": "Not permitted", "CANCELLED": "Not needed any more",
              "CUT": "Cut, to be repaired", "REPAIRED": "Repaired, to be checked", "PASSED": "Repaired and checked"}


async def surfaces(db: AsyncSession, tenant_id: str) -> Dict[str, Dict]:
    return {s["code"]: s for s in (await get_setting(db, tenant_id, "roadCut")).get("surfaces") or []}


async def rate_of(db: AsyncSession, tenant_id: str, surface: Optional[str]) -> Decimal:
    per_metre = ((await surfaces(db, tenant_id)).get(surface or "") or {}).get("perMetre")
    if per_metre is None:
        per_metre = (await get_setting(db, tenant_id, "fees.connection")).get("roadCuttingPerMetre", 0)
    return Decimal(str(per_metre))


async def ask(db: AsyncSession, ctx: WaterContext, app: WaterApplication, metres, surface: str) -> None:
    """The inspection found road to cut: the permission is asked for at once, so it does not hold up the work order."""
    length = Decimal(str(metres))
    if length <= 0:
        return
    known = await surfaces(db, ctx.tenant_id)
    if known and surface not in known:
        raise bad_request("Choose the road surface from the list.")
    cut = WaterRoadCut(tenant_id=ctx.tenant_id, cut_no=await new_doc_no(db, ctx.tenant_id, "WRP", "road_cut"), application_id=app.id, application_no=app.application_no,
                       ward_id=app.ward_id, place=app.address or "", surface=surface, length_m=length, charge=money(length * await rate_of(db, ctx.tenant_id, surface)),
                       latitude=app.latitude, longitude=app.longitude, created_by=ctx.username)
    db.add(cut)
    await db.flush()
    timeline(db, ctx, "road_cut", cut.id, "ASKED", f"{length:g} m for {app.application_no}")


async def _of(db: AsyncSession, app: WaterApplication) -> Optional[WaterRoadCut]:
    return await db.scalar(select(WaterRoadCut).where(WaterRoadCut.application_id == app.id).order_by(WaterRoadCut.created_at.desc()).limit(1))


async def brief(db: AsyncSession, app: WaterApplication) -> Optional[Dict[str, Any]]:
    cut = await _of(db, app)
    return {"cutNo": cut.cut_no, "state": cut.state, "stateText": STATE_TEXT[cut.state], "permissionNo": cut.permission_no} if cut else None


async def before_work(db: AsyncSession, ctx: WaterContext, app: WaterApplication) -> None:
    """The work order: no road is cut without permission, and a cut road is due for repair."""
    cut = await _of(db, app)
    if cut is None or cut.state not in ("ASKED", "GRANTED", "REFUSED"):
        return
    rule = await get_setting(db, ctx.tenant_id, "roadCut")
    if cut.state == "REFUSED":
        raise bad_request(f"Cutting the road was not permitted ({cut.cut_no}). Reject the application, or ask the road wing again.")
    if rule.get("permissionNeeded", True):
        if cut.state == "ASKED":
            raise bad_request(f"The road may not be cut yet: {cut.cut_no} is waiting for permission.")
        if cut.valid_until and cut.valid_until < today():
            raise bad_request(f"The permission to cut the road ended on {cut.valid_until:%d-%m-%Y}. Renew it first.")
    cut.state, cut.cut_on = "CUT", today()
    cut.repair_due_on = cut.cut_on + datetime.timedelta(days=int(rule.get("repairDays") or 15))
    timeline(db, ctx, "road_cut", cut.id, "CUT", f"To be repaired by {cut.repair_due_on:%d-%m-%Y}")


async def not_needed(db: AsyncSession, ctx: WaterContext, app: WaterApplication) -> None:
    cut = await _of(db, app)
    if cut is not None and cut.state in ("ASKED", "GRANTED"):
        cut.state = "CANCELLED"
        timeline(db, ctx, "road_cut", cut.id, "CANCELLED", f"{app.application_no} was rejected")


def cut_dict(c: WaterRoadCut, wards: Dict, names: Dict[str, Dict]) -> Dict[str, Any]:
    s = names.get(c.surface) or {}
    return {"cutNo": c.cut_no, "applicationNo": c.application_no, "place": c.place, "wardNumber": (wards.get(c.ward_id) or {}).get("wardNumber"), "surface": c.surface,
            "surfaceEn": s.get("en", c.surface), "surfaceTe": s.get("te", c.surface), "lengthM": float(c.length_m), "charge": float(c.charge), "latitude": c.latitude, "longitude": c.longitude,
            "state": c.state, "stateText": STATE_TEXT[c.state], "permissionNo": c.permission_no, "validUntil": c.valid_until, "decisionNote": c.decision_note, "cutOn": c.cut_on,
            "repairDueOn": c.repair_due_on, "late": bool(c.state == "CUT" and c.repair_due_on and c.repair_due_on < today()), "repairedOn": c.repaired_on, "repairedBy": c.repaired_by,
            "repairPhoto": c.repair_photo, "checkNote": c.check_note, "createdAt": c.created_at}


@router.get("/road-cuts")
async def list_cuts(state: Optional[str] = Query(None), late: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                    ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("application.view")
    R = WaterRoadCut
    mine = (R.tenant_id == ctx.tenant_id, ctx.ward_filter(R.ward_id))
    stmt = select(R).where(*mine)
    if state:
        stmt = stmt.where(R.state.in_([s.strip().upper() for s in state.split(",")]))
    if late:
        stmt = stmt.where(R.state == "CUT", R.repair_due_on < today())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(R.cut_no.ilike(like), R.application_no.ilike(like), R.place.ilike(like), R.permission_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(R.created_at.desc()), skip, limit)
    counts = dict((await db.execute(select(R.state, func.count()).where(*mine).group_by(R.state))).all())
    names, (wards, _) = await surfaces(db, ctx.tenant_id), await ward_maps(db, ctx.tenant_id)
    n_late = await db.scalar(select(func.count()).select_from(R).where(*mine, R.state == "CUT", R.repair_due_on < today()))
    return {**page([cut_dict(c, wards, names) for (c,) in rows], total, skip, limit), "counts": counts, "late": n_late or 0, "surfaces": list(names.values())}


@router.get("/road-cuts/repairs")
async def cuts_by_crews(still_open: bool = Query(True, alias="open"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Roads the repair crews opened for a leak or a blockage; the repair is recorded on the complaint."""
    ctx.require("application.view")
    stmt = select(WaterCall, WaterComplaint).join(WaterComplaint, WaterComplaint.id == WaterCall.complaint_id).where(
        WaterComplaint.tenant_id == ctx.tenant_id, ctx.ward_filter(WaterComplaint.ward_id), WaterCall.road_cut.is_(True))
    if still_open:
        stmt = stmt.where(WaterCall.road_restored_at.is_(None))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterComplaint.complaint_no.ilike(like), WaterCall.road_note.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(WaterComplaint.created_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([{"complaintNo": c.complaint_no, "note": call.road_note, "wardNumber": (wards.get(c.ward_id) or {}).get("wardNumber"), "repairedAt": call.road_restored_at,
                  "createdAt": c.created_at} for call, c in rows], total, skip, limit)


async def _load(db: AsyncSession, ctx: WaterContext, cut_no: str, *states: str) -> WaterRoadCut:
    c = await db.scalar(select(WaterRoadCut).where(WaterRoadCut.tenant_id == ctx.tenant_id, WaterRoadCut.cut_no == cut_no).with_for_update())
    if c is None:
        raise not_found(f"Road cut {cut_no} not found.")
    ctx.ensure_scope(c.ward_id)
    if c.state not in states:
        raise bad_request(f"This cannot be done now: {STATE_TEXT[c.state].lower()}.")
    return c


@router.post("/road-cuts/{cut_no}/decide")
async def decide_cut(cut_no: str, payload: CutDecision, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("roadcut.decide")
    c = await _load(db, ctx, cut_no, "ASKED", "GRANTED", "REFUSED")
    note = (payload.note or "").strip()
    if payload.grant:
        if not (payload.permission_no or "").strip():
            raise bad_request("Enter the road wing's permission number.")
        if payload.valid_until and payload.valid_until < today():
            raise bad_request("The permission must be valid today or later.")
        c.state, c.permission_no, c.valid_until = "GRANTED", payload.permission_no.strip(), payload.valid_until
    else:
        if len(note) < 5:
            raise bad_request("Say why the road may not be cut (5 letters or more).")
        c.state = "REFUSED"
    c.decision_note, c.decided_by, c.decided_at = note or None, ctx.username, utcnow()
    timeline(db, ctx, "road_cut", c.id, c.state, note or c.permission_no)
    audit(db, ctx, f"ROAD_CUT_{c.state}", "road_cut", c.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return {"message": "The road may be cut" if payload.grant else "Cutting the road is not permitted"}


@router.post("/road-cuts/{cut_no}/repaired")
async def cut_repaired(cut_no: str, payload: CutRepaired, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("roadcut.work")
    c = await _load(db, ctx, cut_no, "CUT")
    if not c.cut_on <= payload.repaired_on <= today():
        raise bad_request("The repair is between the day the road was cut and today.")
    c.state, c.repaired_on, c.repair_photo, c.repaired_by = "REPAIRED", payload.repaired_on, payload.photo_ref, (payload.repaired_by or "").strip() or ctx.username
    timeline(db, ctx, "road_cut", c.id, "REPAIRED", None)
    audit(db, ctx, "ROAD_CUT_REPAIRED", "road_cut", c.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return {"message": "Repair recorded. It now has to be checked."}


@router.post("/road-cuts/{cut_no}/check")
async def check_repair(cut_no: str, payload: CutChecked, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Somebody other than the person who recorded the repair looks at it; a poor repair goes back on the list."""
    ctx.require("roadcut.decide")
    c = await _load(db, ctx, cut_no, "REPAIRED")
    note = (payload.note or "").strip()
    if not payload.passed and len(note) < 5:
        raise bad_request("Say what is wrong with the repair (5 letters or more).")
    c.check_note, c.checked_by, c.checked_at = note or None, ctx.username, utcnow()
    if payload.passed:
        c.state = "PASSED"
    else:
        c.state, c.repaired_on = "CUT", None
    timeline(db, ctx, "road_cut", c.id, "PASSED" if payload.passed else "REPAIR_AGAIN", note or None)
    audit(db, ctx, "ROAD_CUT_CHECKED", "road_cut", c.id, None, payload.model_dump())
    await db.commit()
    return {"message": "The road is closed off as repaired" if payload.passed else "Sent back to be repaired again"}
