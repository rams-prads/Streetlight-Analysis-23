"""
Concessions and category rebates with an end date (SRS PTX-FR-015), and the rainwater harvesting certificate that lowers or raises the
tax (SRS PTX-FR-037). Each counts for the billing periods that start while it is valid. Owners are reminded before one ends; when it
has ended, the tax is worked out again without it from the next period.
"""
import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.ptx_models import PtxProperty, utcnow
from app.db.ptx_rule_models import PtxConcession, PtxRainwaterStatus
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx import ReasonIn
from app.schemas.ptx_rules import ConcessionIn, ConcessionRenew, RainwaterIn
from .assess import effective_period_start, exemption_info, record_change
from .common import (
    PtxAPIRoute, PtxContext, audit, bad_request, conflict, get_setting, load_property, new_doc_no, not_found, notify, page, paginate, ptx_context,
    today, ward_maps,
)
from .revise import actor_name, day, owner_mobiles, reassess_now
from .showcause import draft_rainwater

router = APIRouter(route_class=PtxAPIRoute)

KIND = {"EXEMPTION": "Exemption", "CONCESSION": "Concession", "SCHEME": "Government scheme"}


def _state(c: PtxConcession) -> str:
    if c.status == "ENDED":
        return f"Ended: {c.end_reason}"
    if c.valid_to is None:
        return "In force until withdrawn" if c.status == "ACTIVE" else "Ended"
    left = (c.valid_to - today()).days
    if c.status == "EXPIRED":
        return f"Ran out on {day(c.valid_to)}"
    if left < 0:
        return f"Ran out on {day(c.valid_to)}; the bill already raised keeps it"
    return f"Ends on {day(c.valid_to)}" + (f" ({left} day{'s' if left != 1 else ''} left)" if left <= 90 else "")


def concession_dict(c: PtxConcession, upin: Optional[str], address: Optional[str], ward: Optional[Dict]) -> Dict:
    return {"concessionNo": c.concession_no, "kind": c.kind, "kindName": KIND[c.kind], "upin": upin, "address": address,
            "wardNumber": (ward or {}).get("wardNumber"), "name": c.name, "percent": c.percent, "validFrom": c.valid_from, "validTo": c.valid_to,
            "appliesFrom": c.applies_from, "daysLeft": (c.valid_to - today()).days if c.valid_to and c.status == "ACTIVE" else None,
            "documentRef": c.document_ref, "schemeRef": c.scheme_ref, "note": c.note, "status": c.status, "stateText": _state(c),
            "createdBy": c.created_by, "createdAt": c.created_at, "endedAt": c.ended_at, "endReason": c.end_reason}


def current_rainwater(tenant_id: str, property_id: str):
    return select(PtxRainwaterStatus).where(PtxRainwaterStatus.tenant_id == tenant_id, PtxRainwaterStatus.property_id == property_id,
                                            PtxRainwaterStatus.is_current.is_(True)).limit(1)


async def _load(db: AsyncSession, ctx: PtxContext, number: str) -> PtxConcession:
    c = await db.scalar(select(PtxConcession).where(PtxConcession.tenant_id == ctx.tenant_id, PtxConcession.concession_no == number).with_for_update())
    if c is None:
        raise not_found(f"Concession {number} not found.")
    ctx.ensure_scope(c.ward_id)
    return c


async def _one(db: AsyncSession, ctx: PtxContext, c: PtxConcession, assessment_no: Optional[str] = None) -> Dict:
    prop = await db.get(PtxProperty, c.property_id)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return {**concession_dict(c, prop.upin, prop.address, wards.get(c.ward_id)), "assessmentNo": assessment_no}


@router.get("/concessions")
async def list_concessions(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                           ending: bool = Query(False, description="only those that end within the first reminder"),
                           skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                           ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxConcession, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxConcession.property_id).where(
        PtxConcession.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxConcession.ward_id))
    if status:
        stmt = stmt.where(PtxConcession.status == status.upper())
    if kind:
        stmt = stmt.where(PtxConcession.kind == kind.upper())
    if ending:
        days = max((await get_setting(db, ctx.tenant_id, "concessions")).get("reminderDays") or [60])
        stmt = stmt.where(PtxConcession.status == "ACTIVE", PtxConcession.valid_to <= today() + datetime.timedelta(days=days))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxConcession.concession_no.ilike(like), PtxConcession.name.ilike(like), PtxConcession.scheme_ref.ilike(like),
                              PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxConcession.status, PtxConcession.valid_to.is_(None), PtxConcession.valid_to, PtxConcession.created_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([concession_dict(c, upin, address, wards.get(c.ward_id)) for c, upin, address in rows], total, skip, limit)


@router.post("/concessions", status_code=201)
async def grant_concession(payload: ConcessionIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """A concession or scheme benefit, with its paper. The tax is worked out again from the billing period it starts in."""
    ctx.require("concession.manage")
    prop = await load_property(db, ctx, upin=payload.upin)
    ctx.ensure_scope(prop.ward_id)
    if prop.status != "ACTIVE":
        raise bad_request(f"This property is {prop.status.lower()}.")
    if payload.valid_to and payload.valid_to < today():
        raise bad_request("This concession has already ended.")
    if payload.valid_from > today():
        raise bad_request("Record the concession on or after the day it starts.")
    if await db.scalar(select(PtxConcession.id).where(PtxConcession.property_id == prop.id, PtxConcession.status == "ACTIVE", PtxConcession.name == payload.name.strip())):
        raise conflict("This property already has that concession. Renew it instead.")
    start = await effective_period_start(db, ctx.tenant_id, payload.valid_from)
    c = PtxConcession(tenant_id=ctx.tenant_id, concession_no=await new_doc_no(db, ctx.tenant_id, "PCN", "concession"), kind=payload.kind, property_id=prop.id,
                      ward_id=prop.ward_id, name=payload.name.strip(), percent=payload.percent, valid_from=payload.valid_from, applies_from=start,
                      valid_to=payload.valid_to, document_ref=payload.document_ref.strip(), scheme_ref=(payload.scheme_ref or "").strip() or None,
                      note=payload.note, created_by=ctx.username)
    db.add(c)
    await db.flush()
    a = await reassess_now(db, ctx, prop, "CONCESSION", start, f"{KIND[c.kind]} granted", f"{c.name}: {c.percent:g}% ({c.concession_no})")
    audit(db, ctx, "CONCESSION_GRANTED", "property", prop.id, None, {"concessionNo": c.concession_no, "name": c.name, "percent": c.percent, "validTo": c.valid_to})
    await db.commit()
    return await _one(db, ctx, c, a.assessment_no)


@router.post("/concessions/{number}/renew")
async def renew_concession(number: str, payload: ConcessionRenew, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("concession.manage")
    c = await _load(db, ctx, number)
    if c.status != "ACTIVE":
        raise bad_request("Only a concession still in force can be renewed. Record a new one.")
    if payload.valid_to < today() or (c.valid_to and payload.valid_to <= c.valid_to):
        raise bad_request("The new last date must be later than the present one.")
    old = c.valid_to
    c.valid_to, c.document_ref = payload.valid_to, payload.document_ref.strip()
    audit(db, ctx, "CONCESSION_RENEWED", "property", c.property_id, {"validTo": old}, {"concessionNo": c.concession_no, "validTo": c.valid_to})
    await db.commit()
    return await _one(db, ctx, c)


@router.post("/concessions/{number}/end")
async def end_concession(number: str, payload: ReasonIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("concession.manage")
    c = await _load(db, ctx, number)
    if c.status != "ACTIVE":
        raise bad_request("This concession has already ended.")
    a = await _finish(db, ctx, c, "ENDED", payload.reason.strip(), await effective_period_start(db, ctx.tenant_id, today()))
    audit(db, ctx, "CONCESSION_ENDED", "property", c.property_id, None, {"concessionNo": c.concession_no, "reason": payload.reason})
    await db.commit()
    return await _one(db, ctx, c, a)


async def _finish(db: AsyncSession, actor, c: PtxConcession, status: str, reason: str, start: datetime.date) -> Optional[str]:
    c.status, c.ended_by, c.ended_at, c.end_reason = status, actor_name(actor), utcnow(), reason
    prop = await db.get(PtxProperty, c.property_id)
    if prop.status != "ACTIVE":
        return None
    if c.kind == "EXEMPTION" and prop.exemption_code == c.code:
        record_change(db, actor_name(actor), prop, "exemption_code", None, f"{c.name}: {reason}")
    await db.flush()
    a = await reassess_now(db, actor, prop, "CONCESSION_ENDED", start, f"{KIND[c.kind]} ended", f"{c.name}: {reason}")
    return a.assessment_no


async def record_exemption(db: AsyncSession, actor, prop: PtxProperty, valid_to: Optional[datetime.date], start: datetime.date, ref_no: str) -> None:
    """An exemption approved through an application is listed here with its last date, so it is reminded and ended like the rest."""
    for old in (await db.execute(select(PtxConcession).where(PtxConcession.property_id == prop.id, PtxConcession.kind == "EXEMPTION",
                                                             PtxConcession.status == "ACTIVE"))).scalars().all():
        old.status, old.ended_by, old.ended_at, old.end_reason = "ENDED", actor_name(actor), utcnow(), f"Replaced by {ref_no}"
    info = await exemption_info(db, prop.tenant_id, prop.exemption_code)
    if info:
        db.add(PtxConcession(tenant_id=prop.tenant_id, concession_no=await new_doc_no(db, prop.tenant_id, "PCN", "concession"), kind="EXEMPTION",
                             property_id=prop.id, ward_id=prop.ward_id, code=info["code"], name=info["nameEn"], percent=info["percent"], valid_from=start,
                             applies_from=start, valid_to=valid_to, document_ref=prop.exemption_document, note=f"Approved in {ref_no}", created_by=actor_name(actor)))


# ------------------------------------------------------------------------------------------------
# Rainwater harvesting certificate
# ------------------------------------------------------------------------------------------------

def rainwater_dict(r: PtxRainwaterStatus, upin: Optional[str], address: Optional[str], ward: Optional[Dict]) -> Dict:
    return {"id": r.id, "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "status": r.status, "certificateNo": r.certificate_no,
            "validTo": r.valid_to, "source": r.source, "note": r.note, "appliesFrom": r.applies_from, "recordedBy": r.recorded_by, "recordedAt": r.recorded_at,
            "statusText": ("Certificate received" + (f", valid until {day(r.valid_to)}" if r.valid_to else "")) if r.status == "CERTIFIED" else "Required, no certificate"}


@router.get("/rainwater")
async def list_rainwater(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                         limit: int = Query(50, ge=1, le=100), ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxRainwaterStatus, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxRainwaterStatus.property_id).where(
        PtxRainwaterStatus.tenant_id == ctx.tenant_id, PtxRainwaterStatus.is_current.is_(True), ctx.ward_filter(PtxRainwaterStatus.ward_id))
    if status:
        stmt = stmt.where(PtxRainwaterStatus.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like), PtxRainwaterStatus.certificate_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxRainwaterStatus.recorded_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([rainwater_dict(r, upin, address, wards.get(r.ward_id)) for r, upin, address in rows], total, skip, limit)


async def set_rainwater(db: AsyncSession, actor, prop: PtxProperty, status: str, certificate_no: Optional[str], valid_to: Optional[datetime.date],
                        note: Optional[str], source: str) -> Dict:
    """A certificate gives the rebate at once. A missing one only starts a show-cause notice: a penalty needs a hearing first."""
    start = await effective_period_start(db, prop.tenant_id, today())
    old = await db.scalar(current_rainwater(prop.tenant_id, prop.id))
    if old is not None:
        old.is_current = False
    r = PtxRainwaterStatus(tenant_id=prop.tenant_id, property_id=prop.id, ward_id=prop.ward_id, status=status, certificate_no=(certificate_no or "").strip() or None,
                           valid_to=valid_to, source=source, note=note, applies_from=start, recorded_by=actor_name(actor))
    db.add(r)
    await db.flush()
    out = {"assessmentNo": None, "showCauseNo": None}
    if status == "CERTIFIED":
        for sc in await _rainwater_orders(db, prop):
            sc.ended_on = start
        await db.flush()
        out["assessmentNo"] = (await reassess_now(db, actor, prop, "RAINWATER", start, "Rainwater harvesting certificate", f"Certificate {r.certificate_no}")).assessment_no
    else:
        if old is not None and old.status == "CERTIFIED":  # the rebate stops now
            out["assessmentNo"] = (await reassess_now(db, actor, prop, "RAINWATER", start, "Rainwater harvesting rebate ended", (note or "No valid certificate").rstrip("."))).assessment_no
        sc = await draft_rainwater(db, actor, prop, note or "")
        out["showCauseNo"] = sc.case_no if sc else None
    return {**rainwater_dict(r, prop.upin, prop.address, None), **out}


async def _rainwater_orders(db: AsyncSession, prop: PtxProperty) -> List:
    from app.db.ptx_dispute_models import PtxShowCause
    return list((await db.execute(select(PtxShowCause).where(PtxShowCause.property_id == prop.id, PtxShowCause.purpose == "RAINWATER_PENALTY",
                                                             PtxShowCause.outcome == "CONFIRMED", PtxShowCause.ended_on.is_(None)))).scalars().all())


@router.post("/rainwater", status_code=201)
async def record_rainwater(payload: RainwaterIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The certificate status, entered from the letter until Building Permissions sends it."""
    ctx.require("concession.manage")
    prop = await load_property(db, ctx, upin=payload.upin)
    ctx.ensure_scope(prop.ward_id)
    if prop.status != "ACTIVE":
        raise bad_request(f"This property is {prop.status.lower()}.")
    if payload.valid_to and payload.valid_to < today():
        raise bad_request("This certificate has already run out.")
    result = await set_rainwater(db, ctx, prop, payload.status, payload.certificate_no, payload.valid_to, payload.note, "MANUAL")
    audit(db, ctx, "RAINWATER_STATUS", "property", prop.id, None, {"upin": prop.upin, "status": payload.status, "certificateNo": payload.certificate_no})
    await db.commit()
    return result


# ------------------------------------------------------------------------------------------------
# Every day
# ------------------------------------------------------------------------------------------------

async def run_concession_checks(db: AsyncSession, ctx: PtxContext) -> Dict:
    """Reminds owners before a concession or certificate ends, and ends it from the first billing period that starts after its last date."""
    days: List[int] = sorted((await get_setting(db, ctx.tenant_id, "concessions")).get("reminderDays") or [], reverse=True)
    period = await effective_period_start(db, ctx.tenant_id, today())
    reminded = ended = 0
    items = [(c, c.name) for c in (await db.execute(select(PtxConcession).where(PtxConcession.tenant_id == ctx.tenant_id, PtxConcession.status == "ACTIVE",
                                                                                PtxConcession.valid_to.isnot(None)))).scalars().all()]
    items += [(r, "Rainwater harvesting certificate") for r in (await db.execute(select(PtxRainwaterStatus).where(
        PtxRainwaterStatus.tenant_id == ctx.tenant_id, PtxRainwaterStatus.is_current.is_(True), PtxRainwaterStatus.status == "CERTIFIED",
        PtxRainwaterStatus.valid_to.isnot(None)))).scalars().all()]
    for item, name in items:
        left = (item.valid_to - today()).days
        if item.valid_to < period:
            prop = await db.get(PtxProperty, item.property_id)
            if isinstance(item, PtxConcession):
                await _finish(db, ctx, item, "EXPIRED", f"its last date was {day(item.valid_to)}", period)
            else:
                item.is_current = False
                await db.flush()
                if prop.status == "ACTIVE":
                    await reassess_now(db, ctx, prop, "RAINWATER", period, "Rainwater harvesting rebate ended", f"The certificate ran out on {day(item.valid_to)}")
            ended += 1
            continue
        due = [d for d in days if 0 <= left <= d]
        if not due:
            continue
        prop = await db.get(PtxProperty, item.property_id)
        for mobile in await owner_mobiles(db, item.property_id):
            if await notify(db, ctx.tenant_id, recipient=mobile, template="CONCESSION_ENDING", property_id=prop.id, ref_no=item.concession_no if isinstance(item, PtxConcession) else item.certificate_no,
                            dedupe_key=f"concession:{item.id}:{item.valid_to}:{min(due)}:{mobile[-4:]}",
                            message_en=f"Property tax: '{name}' on {prop.upin} ends on {day(item.valid_to)}. Bring the renewed paper before then to keep it.",
                            message_te=f"ఆస్తి పన్ను: {prop.upin} పై రాయితీ {day(item.valid_to)} న ముగుస్తుంది. కొనసాగించడానికి అంతకు ముందే పునరుద్ధరించిన పత్రం ఇవ్వండి."):
                reminded += 1
    return {"reminded": reminded, "ended": ended}
