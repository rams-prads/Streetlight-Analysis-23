"""
Setbacks and road widening (SRS PTX-FR-014). A shortfall is referred to Town Planning, because paying the penalty never makes a building
regular; the answer ends the penalty or keeps it. Land given up for a road reduces the site area and records what the owner got for it.
"""
import logging
from decimal import Decimal
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.ptx_dispute_models import PtxPlanningReferral, PtxSurrender
from app.db.ptx_models import PtxProperty, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx_disputes import ReferralAnswer, ReferralIn, SurrenderIn
from .assess import effective_period_start, record_change
from .common import (
    PtxAPIRoute, PtxContext, audit, bad_request, conflict, dumps, emit_event, load_property, loads, new_doc_no, not_found, page, paginate,
    ptx_context, today, ward_maps,
)
from .revise import day, reassess_now
from .showcause import end_setback_penalty

router = APIRouter(route_class=PtxAPIRoute)
logger = logging.getLogger(__name__)

ANSWER = {"REGULARISED": "Regularised", "TO_BE_REMOVED": "Deviation must be removed", "NO_DEVIATION": "No deviation"}
COMPENSATION = {"TDR": "Transfer of development rights (TDR)", "CASH": "Cash compensation", "SETBACK_RELAXATION": "Setback relaxed", "NONE": "None"}


def referral_dict(r: PtxPlanningReferral, upin: str, address: Optional[str], ward: Optional[Dict]) -> Dict:
    return {"referralNo": r.referral_no, "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "approvedFt": r.approved_ft,
            "measuredFt": r.measured_ft, "shortfallFt": round(r.approved_ft - r.measured_ft, 2), "note": r.note, "status": r.status, "answer": r.answer,
            "answerText": ANSWER.get(r.answer or ""), "answerRef": r.answer_ref, "answerNote": r.answer_note, "sentBy": r.sent_by, "sentAt": r.sent_at,
            "answeredBy": r.answered_by, "answeredAt": r.answered_at}


@router.post("/properties/{upin}/planning-referral", status_code=201)
async def refer_to_planning(upin: str, payload: ReferralIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("setback.manage")
    prop = await load_property(db, ctx, upin=upin)
    ctx.ensure_scope(prop.ward_id)
    if prop.approved_setback_ft is None or prop.measured_setback_ft is None or prop.measured_setback_ft >= prop.approved_setback_ft:
        raise bad_request("No setback shortfall is recorded for this property.")
    if await db.scalar(select(PtxPlanningReferral.id).where(PtxPlanningReferral.property_id == prop.id, PtxPlanningReferral.status == "SENT")):
        raise conflict("This shortfall is already with Town Planning.")
    r = PtxPlanningReferral(tenant_id=ctx.tenant_id, referral_no=await new_doc_no(db, ctx.tenant_id, "PTR", "planning.referral"), property_id=prop.id,
                            ward_id=prop.ward_id, approved_ft=prop.approved_setback_ft, measured_ft=prop.measured_setback_ft, note=payload.note.strip(),
                            sent_by=ctx.username)
    db.add(r)
    await db.flush()
    audit(db, ctx, "PLANNING_REFERRAL", "property", prop.id, None, {"referralNo": r.referral_no, "upin": prop.upin})
    await db.commit()
    wards, _ = await ward_maps(db, ctx.tenant_id)
    said = referral_dict(r, prop.upin, prop.address, wards.get(prop.ward_id))
    return {**said, "planningNo": await _open_there(db, r, prop)}


async def _open_there(db: AsyncSession, r: PtxPlanningReferral, prop: PtxProperty) -> Optional[str]:
    """Opens the case in Town Planning, which answers by itself (I-28). The referral stands if that fails: its answer can still be typed in."""
    no = r.referral_no
    try:
        from app.api.v1.tpl.brs import receive_setback
        return await receive_setback(db, r.tenant_id, r, prop)
    except Exception:
        logger.exception("Town Planning could not open a case for %s", no)
        await db.rollback()
        return None


@router.get("/planning-referrals")
async def list_referrals(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                         limit: int = Query(50, ge=1, le=100), ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxPlanningReferral, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxPlanningReferral.property_id).where(
        PtxPlanningReferral.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxPlanningReferral.ward_id))
    if status:
        stmt = stmt.where(PtxPlanningReferral.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxPlanningReferral.referral_no.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxPlanningReferral.sent_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([referral_dict(r, upin, address, wards.get(r.ward_id)) for r, upin, address in rows], total, skip, limit)


@router.post("/planning-referrals/{referral_no}/answer")
async def answer_referral(referral_no: str, payload: ReferralAnswer, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Town Planning's answer, entered from its letter. Regularised or no deviation ends the penalty from this billing period."""
    ctx.require("setback.manage")
    r = await db.scalar(select(PtxPlanningReferral).where(PtxPlanningReferral.tenant_id == ctx.tenant_id, PtxPlanningReferral.referral_no == referral_no).with_for_update())
    if r is None:
        raise not_found(f"Referral {referral_no} not found.")
    ctx.ensure_scope(r.ward_id)
    if r.status != "SENT":
        raise bad_request("This referral has already been answered.")
    prop = await db.get(PtxProperty, r.property_id)
    if payload.answer == "NO_DEVIATION":
        if payload.measured_setback_ft is None or payload.measured_setback_ft < prop.approved_setback_ft:
            raise bad_request(f"Give the setback Town Planning measured, at least the approved {prop.approved_setback_ft:g} ft.")
        record_change(db, ctx.username, prop, "measured_setback_ft", payload.measured_setback_ft, f"Town Planning {payload.reference_no}")
    elif payload.answer == "REGULARISED":
        # the smaller setback is now the approved one
        record_change(db, ctx.username, prop, "approved_setback_ft", prop.measured_setback_ft, f"Regularised by Town Planning {payload.reference_no}")
    r.status, r.answer, r.answer_ref, r.answer_note = "ANSWERED", payload.answer, payload.reference_no.strip(), payload.note.strip()
    r.answered_by, r.answered_at = ctx.username, utcnow()
    assessment_no = None
    if payload.answer != "TO_BE_REMOVED":
        assessment_no = await _penalty_over(db, ctx, prop, f"Setback in order, Town Planning {r.answer_ref}")
    audit(db, ctx, "PLANNING_ANSWER", "property", prop.id, None, {"referralNo": r.referral_no, "answer": r.answer, "assessmentNo": assessment_no})
    await db.commit()
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return {**referral_dict(r, prop.upin, prop.address, wards.get(prop.ward_id)), "assessmentNo": assessment_no}


async def _penalty_over(db: AsyncSession, ctx: PtxContext, prop: PtxProperty, reason: str) -> Optional[str]:
    start = await effective_period_start(db, ctx.tenant_id, today())
    if not await end_setback_penalty(db, ctx, prop, start):
        return None
    await db.flush()
    a = await reassess_now(db, ctx, prop, "SETBACK_ENDED", start, "Setback penalty ended", reason)
    return a.assessment_no


# ------------------------------------------------------------------------------------------------
# Land given up for road widening
# ------------------------------------------------------------------------------------------------

def surrender_dict(s: PtxSurrender, upin: str, address: Optional[str], ward: Optional[Dict]) -> Dict:
    return {"surrenderNo": s.surrender_no, "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "roadName": s.road_name,
            "areaSqyd": float(s.area_sqyd), "siteBeforeSqyd": float(s.site_before_sqyd), "siteAfterSqyd": float(s.site_after_sqyd),
            "surrenderedOn": s.surrendered_on, "compensation": s.compensation, "compensationText": COMPENSATION[s.compensation], "referenceNo": s.reference_no,
            "documents": loads(s.documents_json, []), "assessmentNo": s.assessment_no, "recordedBy": s.recorded_by, "recordedAt": s.recorded_at}


@router.get("/surrenders")
async def list_surrenders(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxSurrender, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxSurrender.property_id).where(
        PtxSurrender.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxSurrender.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxSurrender.surrender_no.ilike(like), PtxSurrender.road_name.ilike(like), PtxProperty.upin.ilike(like),
                              PtxProperty.address.ilike(like), PtxSurrender.reference_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxSurrender.recorded_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([surrender_dict(s, upin, address, wards.get(s.ward_id)) for s, upin, address in rows], total, skip, limit)


@router.post("/surrenders", status_code=201)
async def record_surrender(payload: SurrenderIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("setback.manage")
    prop = await load_property(db, ctx, upin=payload.upin)
    ctx.ensure_scope(prop.ward_id)
    if prop.status != "ACTIVE":
        raise bad_request(f"This property is {prop.status.lower()}.")
    if payload.surrendered_on > today():
        raise bad_request("The date the land was given up cannot be in the future.")
    before = Decimal(str(prop.site_area_sqyd or 0))
    if payload.area_sqyd >= before:
        raise bad_request(f"The site is {before} sq yd, so less than that must be given up.")
    if payload.compensation in ("TDR", "CASH") and not (payload.reference_no or "").strip():
        raise bad_request("Give the number of the TDR certificate or the compensation award.")
    if payload.compensation == "SETBACK_RELAXATION" and (payload.relaxed_setback_ft is None or prop.approved_setback_ft is None
                                                         or payload.relaxed_setback_ft >= prop.approved_setback_ft):
        raise bad_request("Give the smaller setback that is now allowed.")
    after = before - payload.area_sqyd
    s = PtxSurrender(tenant_id=ctx.tenant_id, surrender_no=await new_doc_no(db, ctx.tenant_id, "PSR", "surrender"), property_id=prop.id, ward_id=prop.ward_id,
                     road_name=payload.road_name.strip(), area_sqyd=payload.area_sqyd, site_before_sqyd=before, site_after_sqyd=after,
                     surrendered_on=payload.surrendered_on, compensation=payload.compensation, reference_no=(payload.reference_no or "").strip() or None,
                     documents_json=dumps(payload.documents), recorded_by=ctx.username)
    db.add(s)
    reason = f"Road widening {s.surrender_no}: {payload.area_sqyd} sq yd given up on {day(payload.surrendered_on)}"
    record_change(db, ctx.username, prop, "site_area_sqyd", after, reason)
    if payload.compensation == "SETBACK_RELAXATION":
        record_change(db, ctx.username, prop, "approved_setback_ft", payload.relaxed_setback_ft, reason)
        if prop.measured_setback_ft is not None and prop.measured_setback_ft >= payload.relaxed_setback_ft:
            s.assessment_no = await _penalty_over(db, ctx, prop, reason)
    if prop.property_type == "VACANT_LAND":  # its tax goes by the area of the land
        a = await reassess_now(db, ctx, prop, "SURRENDER", await effective_period_start(db, ctx.tenant_id, payload.surrendered_on),
                               "Land given up for a road", reason)
        s.assessment_no = a.assessment_no
    emit_event(db, ctx.tenant_id, "property.changed", prop.id, {"upin": prop.upin, "fields": ["siteAreaSqyd"]})
    audit(db, ctx, "LAND_SURRENDERED", "property", prop.id, {"siteAreaSqyd": float(before)}, {"siteAreaSqyd": float(after), "surrenderNo": s.surrender_no})
    await db.commit()
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return surrender_dict(s, prop.upin, prop.address, wards.get(prop.ward_id))
