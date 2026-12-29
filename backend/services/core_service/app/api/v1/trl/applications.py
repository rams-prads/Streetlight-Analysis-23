"""
The licensing desk (TRL-T01 to T04, T16, T17, T21): applications that need a decision, sorted by the days left of their
service time, each with its fee, what other records say about it and its note sheet. The officer approves (the trader is
asked for the fee and the licence is issued when it is paid), returns with a note, or rejects with a note.
"""
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, not_found, page, paginate, today
from app.core.trl_calc import STATUSES, licence_year_of, year_start
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlApplication, TrlEstablishment, TrlRegistration, TrlSuspect, TrlTradeCategory, TrlTradeClass
from app.schemas.trl import DecisionIn, NoteIn, RoadWidthIn

from . import siting
from .common import INSPECTOR, TrlContext, audit, trl_context
from .ahead import refund_ahead
from .publish import publish
from .licensing import CHANGE_KINDS, FIRE_NOC, add_note, apply_change, application_detail, application_row, fire_of, quote_fee, working_of
from .uploads import document_path

router = APIRouter()


async def find_application(db: AsyncSession, tenant_id: str, number: str, *, lock: bool = False) -> TrlApplication:
    stmt = select(TrlApplication).where(TrlApplication.tenant_id == tenant_id, func.upper(TrlApplication.application_no) == number.strip().upper())
    if lock:
        stmt = stmt.with_for_update()
    app = await db.scalar(stmt)
    if app is None:
        raise not_found(f"No application {number}.")
    return app


@router.get("/applications")
async def list_applications(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                            skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                            ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Applications: those with the desk come fewest days left first; the rest newest first."""
    ctx.require("applications.view")
    A = TrlApplication
    stmt = select(A, TrlTradeCategory, TrlTradeClass, Ward).outerjoin(TrlTradeCategory, TrlTradeCategory.id == A.category_id) \
        .outerjoin(TrlTradeClass, (TrlTradeClass.tenant_id == A.tenant_id) & (TrlTradeClass.code == TrlTradeCategory.class_code)) \
        .outerjoin(Ward, Ward.id == A.ward_id).where(A.tenant_id == ctx.tenant_id)
    if status:
        if status not in STATUSES:
            raise bad_request(f"status is one of {', '.join(STATUSES)}.")
        stmt = stmt.where(A.status == status)
    if kind:
        stmt = stmt.where(A.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.application_no.ilike(like), A.trade_name.ilike(like), A.applicant_name.ilike(like), A.licence_no.ilike(like),
                              A.activity.ilike(like), TrlTradeCategory.name.ilike(like)))
    if status == "WITH_DESK":
        stmt = stmt.order_by(A.due_on, A.received_on, A.application_no)
    else:
        stmt = stmt.order_by(case((A.status == "WITH_DESK", 0), else_=1), A.updated_at.desc(), A.application_no.desc())
    rows, total = await paginate(db, stmt, skip, limit)
    return page([await application_row(db, a, cat, cls, ward) for a, cat, cls, ward in rows], total, skip, limit)


@router.get("/applications/summary")
async def applications_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The desk in numbers: waiting, late, due in two days, fees to be paid, sent back, and decided this year."""
    ctx.require("applications.view")
    A, now = TrlApplication, today()
    counts: Dict[str, int] = dict((await db.execute(select(A.status, func.count(A.id)).where(A.tenant_id == ctx.tenant_id)
                                                     .group_by(A.status))).all())
    late = await db.scalar(select(func.count(A.id)).where(A.tenant_id == ctx.tenant_id, A.status == "WITH_DESK", A.due_on < now)) or 0
    soon = await db.scalar(select(func.count(A.id)).where(A.tenant_id == ctx.tenant_id, A.status == "WITH_DESK", A.due_on >= now,
                                                         A.due_on <= now.fromordinal(now.toordinal() + 2))) or 0
    start = year_start(licence_year_of(now))
    issued = await db.scalar(select(func.count(A.id)).where(A.tenant_id == ctx.tenant_id, A.status == "ISSUED", A.paid_on >= start)) or 0
    at_once = await db.scalar(select(func.count(A.id)).where(A.tenant_id == ctx.tenant_id, A.status == "ISSUED", A.paid_on >= start,
                                                            A.decided_on.is_(None))) or 0
    return {"withDesk": counts.get("WITH_DESK", 0), "late": late, "dueSoon": soon, "paymentDue": counts.get("PAYMENT_DUE", 0),
            "returned": counts.get("RETURNED", 0), "rejected": counts.get("REJECTED", 0), "issued": counts.get("ISSUED", 0),
            "issuedThisYear": issued, "issuedAtOnce": at_once, "total": sum(counts.values())}


@router.get("/applications/{application_no}")
async def get_application(application_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("applications.view")
    return await application_detail(db, await find_application(db, ctx.tenant_id, application_no))


@router.get("/applications/{application_no}/documents/{ref}")
async def application_document(application_no: str, ref: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("applications.view")
    app = await find_application(db, ctx.tenant_id, application_no)
    path, media = document_path(app, ref)
    return FileResponse(path, media_type=media)


@router.post("/applications/{application_no}/notes", status_code=201)
async def add_staff_note(application_no: str, payload: NoteIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """A note on the sheet. An inspector's note records the visit, and the desk's checks show it."""
    ctx.require("applications.note")
    app = await find_application(db, ctx.tenant_id, application_no, lock=True)
    if app.status not in ("WITH_DESK", "RETURNED"):
        raise conflict("Notes are added while the application is with the desk.")
    inspector = bool(ctx.roles & INSPECTOR)
    note = await add_note(db, app, kind="INSPECTION" if inspector else "STAFF", username=ctx.username, text=payload.text,
                          role="Licensing inspector" if inspector else "Licensing officer")
    audit(db, ctx, "NOTE", "application", app.id, None, {"kind": note.kind})
    await db.commit()
    return await application_detail(db, app)


@router.post("/applications/{application_no}/road-width")
async def measure_road(application_no: str, payload: RoadWidthIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    The width measured at the place (GIS phase G3). It replaces the one the applicant typed, the fee is worked out again on it,
    and a difference from what was typed or what the map says is listed for Town Planning.
    """
    ctx.require("applications.note")
    app = await find_application(db, ctx.tenant_id, application_no, lock=True)
    if app.status not in ("WITH_DESK", "RETURNED") or app.kind not in ("NEW", "PART_AREA"):
        raise conflict("A width is measured while a new application is with the desk.")
    cat = await db.get(TrlTradeCategory, app.category_id) if app.category_id else None
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == app.tenant_id, TrlTradeClass.code == cat.class_code)) if cat else None
    if cls is None or cls.basis != "AREA_ROAD":
        raise bad_request("This trade's fee does not depend on the road's width.")
    prop = None
    if app.ptx_property_id:
        from app.db.ptx_models import PtxProperty
        prop = await db.get(PtxProperty, app.ptx_property_id)
    site = await siting.site_of_property(db, ctx.tenant_id, prop, app.road_name) if prop else None
    row = await siting.keep_road(db, ctx.tenant_id, "APPLICATION", app.id, app.application_no, app.ward_id, app.road_name, app.road_width_ft, site)
    siting.measure(row, payload.width_ft, ctx.username)
    before, old_fee = app.road_width_ft, app.fee
    w, schedule = await quote_fee(db, ctx.tenant_id, kind=app.kind, cls=cls, area=app.area_sqft, width=payload.width_ft, units=app.units,
                                  msme=app.is_msme, on=app.received_on)
    penalty = await db.scalar(select(TrlSuspect.penalty).where(TrlSuspect.tenant_id == ctx.tenant_id, TrlSuspect.application_id == app.id))
    app.road_width_ft, app.fee, app.schedule_id, app.working_json = payload.width_ft, w["total"] + (penalty or 0), schedule.id, dumps(working_of(w))
    changed = f" The fee is now ₹{int(app.fee):,}, not ₹{int(old_fee):,}." if app.fee != old_fee else " The fee is unchanged."
    text = f"Road measured at the place: {siting.ft(payload.width_ft)} (the application gave {siting.ft(before)}).{changed}"
    inspector = bool(ctx.roles & INSPECTOR)
    await add_note(db, app, kind="INSPECTION" if inspector else "STAFF", username=ctx.username, text=text,
                   role="Licensing inspector" if inspector else "Licensing officer")
    audit(db, ctx, "ROAD_MEASURED", "application", app.id, {"roadWidthFt": before, "fee": float(old_fee)},
          {"roadWidthFt": payload.width_ft, "fee": float(app.fee)})
    await db.commit()
    return {"message": text, "application": await application_detail(db, app)}


@router.post("/applications/{application_no}/decide")
async def decide(application_no: str, payload: DecisionIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Approve: the trader is asked for the fee, and the licence is issued the moment it is paid, with any conditions printed on it.
    Return or reject: a note says why, and the trader sees it.
    """
    ctx.require("applications.decide")
    app = await find_application(db, ctx.tenant_id, application_no, lock=True)
    if app.status != "WITH_DESK":
        raise conflict("Only an application with the desk can be decided.")
    note = (payload.note or "").strip()
    conditions = [c.strip()[:300] for c in payload.conditions if c and c.strip()]
    if payload.decision in ("RETURN", "REJECT") and len(note) < 10:
        raise bad_request("Write a note of at least 10 characters saying why. The trader sees it.")
    if payload.decision != "APPROVE" and conditions:
        raise bad_request("Conditions go with an approval.")
    if payload.decision == "APPROVE" and app.kind != "SURRENDER":
        reg = await db.scalar(select(TrlRegistration).where(TrlRegistration.application_id == app.id, TrlRegistration.kind == FIRE_NOC).limit(1))
        fire = await fire_of(db, app, reg.number if reg else None)
        if fire["stops"] and (fire["state"] == "SEALED" or not fire["newer"]):
            raise conflict(f"{fire['why']}, so this licence cannot be approved. Send it back for a Fire NOC that is in force.")
    before = app.status
    fee = f"₹{int(app.fee):,}"
    if payload.decision == "APPROVE":
        app.conditions_json = dumps(conditions)
        body = " ".join(x for x in (note, ("Conditions: " + "; ".join(conditions) + ".") if conditions else "") if x)
        recorded = "Approved." + (f" {body}" if body else "")
        if app.kind in CHANGE_KINDS and (app.kind == "SURRENDER" or not app.fee):
            # a closing, or a change that costs nothing more this year, takes effect at once
            app.status = "ISSUED"
            message = "Approved. " + await apply_change(db, app)
            est = await db.get(TrlEstablishment, app.establishment_id)
            if app.kind == "SURRENDER":
                message += await refund_ahead(db, est, ctx.username, app.application_no)
            await publish(db, est, ctx.username, {"SURRENDER": "CLOSED", "SHIFT": "MOVED"}.get(app.kind, "CHANGED"))
        elif app.kind in CHANGE_KINDS:
            app.status = "PAYMENT_DUE"
            message = f"Approved. {app.applicant_name} is asked to pay {fee} more; once paid, licence {app.licence_no} shows the change."
        else:
            app.status = "PAYMENT_DUE"
            what = "temporary licence" if app.kind == "TEMPORARY" else "licence"
            message = (f"Approved. {app.applicant_name} is asked to pay {fee}, and the {what} is issued the moment it is paid"
                       + (f", with {len(conditions)} condition{'s' if len(conditions) > 1 else ''} printed on it." if conditions else "."))
    elif payload.decision == "RETURN":
        app.status, recorded = "RETURNED", f"Sent back. {note}"
        message = f"Sent back to {app.applicant_name} with your note. It comes back to the desk when they answer."
    else:
        app.status, recorded = "REJECTED", f"Rejected. {note}"
        message = f"Rejected. {app.applicant_name} sees your note on their applications page."
    app.decided_on, app.decided_by = today(), ctx.username
    await add_note(db, app, kind="DECISION", username=ctx.username, text=recorded, role="Licensing officer")
    audit(db, ctx, payload.decision, "application", app.id, {"status": before}, {"status": app.status, "conditions": conditions})
    await db.commit()
    return {"message": message, "application": await application_detail(db, app)}
