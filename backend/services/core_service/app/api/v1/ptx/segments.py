"""
Part of a floor or roof used differently: a shop in a home, a tower on the roof (SRS PTX-FR-034); guest accommodation declared by the
owner (PTX-FR-036); and trade licences on homes still taxed as homes (PTX-FR-011).
"""
import datetime
import logging
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.ptx_calc import money
from app.db.ptx_models import PtxFloor, PtxProperty, utcnow
from app.db.ptx_parcel_models import PtxAccommodation, PtxListing, PtxSegment
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment
from app.schemas.ptx_parcels import AccommodationDecision, AccommodationIn, ListingBatch, ListingClear, SegmentEnd, SegmentIn
from .assess import codes, current_floors, effective_period_start, set_floors
from .common import (
    PtxAPIRoute, PtxContext, audit, bad_request, conflict, emit_event, get_setting, load_property, new_doc_no, not_found, page, paginate, ptx_context,
    today, ward_maps,
)
from .revise import actor_name, day, reassess_now, tell_owners

router = APIRouter(route_class=PtxAPIRoute)
log = logging.getLogger(__name__)


def _is_row(s: PtxSegment, f: Dict) -> bool:
    return ((f.get("portion") or "FULL") == s.kind and f["floorNo"] == s.floor_no and money(f["builtupSqft"]) == money(s.area_sqft)
            and (f.get("rooftopType") == s.rooftop_type if s.kind == "ROOFTOP" else f.get("usageCode") == s.usage_code)
            and bool(f.get("declaredAccommodation")) == s.is_accommodation)


def segment_dict(s: PtxSegment, upin: Optional[str] = None, address: Optional[str] = None, ward: Optional[Dict] = None, tax: Optional[float] = None) -> Dict:
    return {"segmentNo": s.segment_no, "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "kind": s.kind, "floorNo": s.floor_no,
            "areaSqft": float(s.area_sqft), "usageCode": s.usage_code, "rooftopType": s.rooftop_type, "accommodation": s.is_accommodation, "occupancy": s.occupancy,
            "occupant": s.occupant, "licenceNo": s.licence_no, "startOn": s.start_on, "endOn": s.end_on, "status": s.status, "endReason": s.end_reason,
            "annualTax": tax, "createdAt": s.created_at}


async def _take_floor(db: AsyncSession, prop: PtxProperty, s: PtxSegment) -> List[Dict]:
    """The floors with the part taken out of the row it belongs to and listed on its own."""
    floors = await current_floors(db, prop.id)
    if s.kind == "PART":
        rows = [f for f in floors if f["floorNo"] == s.floor_no and f["portion"] == "FULL" and not f["declaredAccommodation"]
                and (s.is_accommodation or f["usageCode"] != s.usage_code)]
        if not rows:
            there = any(f["floorNo"] == s.floor_no for f in floors)
            raise bad_request(f"Floor {s.floor_no} is already recorded with this use." if there else f"This property has no floor {s.floor_no}.")
        host = max(rows, key=lambda f: f["builtupSqft"])
        left = money(host["builtupSqft"]) - money(s.area_sqft)
        if left < 0:
            raise bad_request(f"Floor {s.floor_no} has only {host['builtupSqft']:g} sq ft of its own.")
        s.host_usage, s.host_occupancy, s.construction_code = host["usageCode"], host["occupancy"], host["constructionCode"]
        if s.is_accommodation:
            s.usage_code = host["usageCode"]
        if left > 0:
            host["builtupSqft"] = float(left)
        else:
            floors.remove(host)
    floors.append({"floorNo": s.floor_no, "usageCode": s.usage_code, "constructionCode": s.construction_code, "builtupSqft": float(s.area_sqft),
                   "occupancy": s.occupancy, "portion": s.kind, "rooftopType": s.rooftop_type, "declaredAccommodation": s.is_accommodation})
    return floors


async def _give_back(db: AsyncSession, prop: PtxProperty, s: PtxSegment) -> Optional[List[Dict]]:
    """The floors without this part, its area back in the use it came from. None when the floors were already changed."""
    floors = await current_floors(db, prop.id)
    row = next((f for f in floors if f.get("segmentNo") == s.segment_no), None) or next((f for f in floors if _is_row(s, f)), None)
    if row is None:
        return None
    floors.remove(row)
    if s.kind == "PART":
        host = next((f for f in floors if f["floorNo"] == s.floor_no and f["portion"] == "FULL" and f["usageCode"] == s.host_usage
                     and f["constructionCode"] == s.construction_code and f["occupancy"] == s.host_occupancy), None)
        if host is not None:
            host["builtupSqft"] = float(money(host["builtupSqft"]) + money(s.area_sqft))
        else:
            floors.append({"floorNo": s.floor_no, "usageCode": s.host_usage, "constructionCode": s.construction_code, "builtupSqft": float(s.area_sqft),
                           "occupancy": s.host_occupancy or "OWNER", "portion": "FULL", "rooftopType": None, "declaredAccommodation": False})
    return floors


async def _add(db: AsyncSession, ctx: PtxContext, prop: PtxProperty, s: PtxSegment, label: str) -> None:
    if prop.status != "ACTIVE" or prop.property_type == "VACANT_LAND":
        raise bad_request("Choose an active property with a building on it.")
    if s.start_on > today():
        raise bad_request("Record the use on or after the day it starts.")
    floors = await _take_floor(db, prop, s)
    db.add(s)
    await db.flush()
    start = await effective_period_start(db, ctx.tenant_id, today())
    why = f"{label}: {float(s.area_sqft):g} sq ft on floor {s.floor_no}, {s.occupant} ({s.segment_no})"
    await set_floors(db, ctx.username, prop, floors, start, why)
    await db.flush()
    await reassess_now(db, ctx, prop, "SEGMENT", start, label, why)
    audit(db, ctx, "SEGMENT_ADDED", "property", prop.id, None, {"segmentNo": s.segment_no, "areaSqft": float(s.area_sqft), "use": s.usage_code or s.rooftop_type})


async def end_one(db: AsyncSession, actor, s: PtxSegment, reason: str) -> None:
    """Ends a part from the current billing period: its area goes back to the use around it."""
    prop = await db.get(PtxProperty, s.property_id)
    floors = await _give_back(db, prop, s) if prop.status == "ACTIVE" else None
    s.status, s.end_reason, s.ended_by, s.ended_at, s.end_on = "ENDED", reason, actor_name(actor), utcnow(), s.end_on or today()
    for a in (await db.execute(select(PtxAccommodation).where(PtxAccommodation.segment_id == s.id, PtxAccommodation.status == "ACCEPTED"))).scalars().all():
        a.status = "ENDED"
        emit_event(db, prop.tenant_id, "accommodation.ended", prop.id, {"upin": prop.upin, "declarationNo": a.declaration_no})
    await db.flush()
    if floors is not None:
        start = await effective_period_start(db, prop.tenant_id, today())
        await set_floors(db, actor_name(actor), prop, floors, start, reason)
        await db.flush()
        await reassess_now(db, actor, prop, "SEGMENT_ENDED", start, "Part-use ended", f"{s.occupant} ({s.segment_no}): {reason.rstrip('.')}")


@router.get("/segments")
async def list_segments(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                        ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("property.view")
    stmt = select(PtxSegment, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxSegment.property_id).where(
        PtxSegment.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxSegment.ward_id))
    if status:
        stmt = stmt.where(PtxSegment.status == status.upper())
    if kind == "ACCOMMODATION":
        stmt = stmt.where(PtxSegment.is_accommodation.is_(True))
    elif kind:
        stmt = stmt.where(PtxSegment.kind == kind.upper(), PtxSegment.is_accommodation.is_(False))
    if ward_id:
        stmt = stmt.where(PtxSegment.ward_id == ward_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxSegment.segment_no.ilike(like), PtxSegment.occupant.ilike(like), PtxSegment.licence_no.ilike(like),
                              PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxSegment.status, PtxSegment.created_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    tax = await taxes_of(db, [s.property_id for s, _, _ in rows])
    return page([segment_dict(s, upin, address, wards.get(s.ward_id), tax.get(s.segment_no)) for s, upin, address in rows], total, skip, limit)


async def taxes_of(db: AsyncSession, property_ids: List[str]) -> Dict[str, float]:
    """This year's tax on each part, from the assessment in force."""
    from app.db.ptx_models import PtxAssessment
    from .common import loads
    out: Dict[str, float] = {}
    for sheet in (await db.execute(select(PtxAssessment.calculation_json).where(PtxAssessment.property_id.in_(list(set(property_ids)) or ["__none__"]),
                                                                                PtxAssessment.status == "FINAL"))).scalars().all():
        out.update({x["segmentNo"]: x.get("tax") for x in loads(sheet, {}).get("lines", []) if x.get("segmentNo")})
    return out


async def property_segments(db: AsyncSession, prop: PtxProperty) -> List[Dict]:
    rows = (await db.execute(select(PtxSegment).where(PtxSegment.property_id == prop.id).order_by(PtxSegment.status, PtxSegment.created_at))).scalars().all()
    tax = await taxes_of(db, [prop.id]) if rows else {}
    return [segment_dict(s, prop.upin, None, None, tax.get(s.segment_no)) for s in rows]


async def licence_in_force(db: AsyncSession, tenant_id: str, licence_no: str) -> TrlEstablishment:
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, TrlEstablishment.licence_no == licence_no.strip()))
    if est is None:
        raise not_found(f"Trade licence {licence_no} not found.")
    if est.status != "IN_FORCE":
        raise bad_request(f"Trade licence {est.licence_no} is not in force.")
    return est


@router.post("/segments", status_code=201)
async def add_segment(payload: SegmentIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("segment.manage")
    prop = await load_property(db, ctx, upin=payload.upin, for_update=True)
    ctx.ensure_scope(prop.ward_id)
    if payload.kind == "PART" and payload.usage_code not in await codes(db, ctx.tenant_id, "USAGE"):
        raise bad_request("Choose a use from the list.")
    if payload.kind == "ROOFTOP" and payload.rooftop_type not in await codes(db, ctx.tenant_id, "ROOFTOP_TYPE"):
        raise bad_request("Choose a kind of rooftop installation from the list.")
    licence = None
    if payload.licence_no and payload.licence_no.strip():
        est = await licence_in_force(db, ctx.tenant_id, payload.licence_no)
        if est.ptx_property_id not in (None, prop.id):
            raise bad_request(f"Trade licence {est.licence_no} is for another property.")
        licence = est.licence_no
        if await db.scalar(select(PtxSegment.id).where(PtxSegment.tenant_id == ctx.tenant_id, PtxSegment.licence_no == licence, PtxSegment.status == "ACTIVE")):
            raise conflict(f"Trade licence {licence} is already recorded as a part-use.")
    s = PtxSegment(tenant_id=ctx.tenant_id, segment_no=await new_doc_no(db, ctx.tenant_id, "PSG", "segment"), property_id=prop.id, ward_id=prop.ward_id, kind=payload.kind,
                   floor_no=payload.floor_no, area_sqft=Decimal(str(payload.area_sqft)), usage_code=payload.usage_code if payload.kind == "PART" else "",
                   rooftop_type=payload.rooftop_type if payload.kind == "ROOFTOP" else None, occupancy=payload.occupancy, occupant=payload.occupant.strip(),
                   occupant_mobile=payload.occupant_mobile, licence_no=licence, start_on=payload.start_on, end_on=payload.end_on, created_by=ctx.username)
    await _add(db, ctx, prop, s, "Rooftop installation" if s.kind == "ROOFTOP" else "Part of a floor used differently")
    await db.commit()
    return segment_dict(s, prop.upin, prop.address, None, (await taxes_of(db, [prop.id])).get(s.segment_no))


@router.post("/segments/{number}/end")
async def end_segment(number: str, payload: SegmentEnd, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("segment.manage")
    s = await db.scalar(select(PtxSegment).where(PtxSegment.tenant_id == ctx.tenant_id, PtxSegment.segment_no == number).with_for_update())
    if s is None:
        raise not_found(f"Part-use {number} not found.")
    ctx.ensure_scope(s.ward_id)
    if s.status != "ACTIVE":
        raise bad_request("This part-use has already ended.")
    await end_one(db, ctx, s, payload.reason.strip())
    audit(db, ctx, "SEGMENT_ENDED", "property", s.property_id, None, {"segmentNo": s.segment_no, "reason": payload.reason})
    await db.commit()
    return segment_dict(s)


async def trade_changed(db: AsyncSession, tenant_id: str, t: Dict) -> Tuple[str, str]:
    """
    Called by Trade Licences as a licence is issued, changed, moved or ended (SRS TRL-FR-002, 009, 011, 018): the part it uses is opened, replaced or ended the
    same minute. Returns (state, what was done): DONE, NONE (nothing to change) or WAIT (a person has to look). Never stops the licence: what fails here is
    undone on its own. `t`: licenceNo, propertyId, live, areaSqft, use, rooftopType, floorNo, occupant, mobile, tenant, home.
    """
    ctx = PtxContext(tenant_id=tenant_id, sub_tenant_id=None, user={}, username="trade-licence-link", roles={"super_admin"}, ip=None)
    old = await db.scalar(select(PtxSegment).where(PtxSegment.tenant_id == tenant_id, PtxSegment.licence_no == t["licenceNo"], PtxSegment.status == "ACTIVE").with_for_update())
    prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.id == t["propertyId"]).with_for_update()) if t["propertyId"] else None
    done = ""
    if old is not None and (not t["live"] or prop is None or old.property_id != prop.id):
        where = await db.scalar(select(PtxProperty.upin).where(PtxProperty.id == old.property_id))
        try:
            async with db.begin_nested():
                await end_one(db, ctx, old, f"Trade licence {t['licenceNo']} " + ("moved to another property" if t["live"] else "ended"))
            done, old = f"Part {old.segment_no} of {where} ended", None
        except Exception as e:  # noqa: BLE001
            return "WAIT", f"Part {old.segment_no} of {where} could not be ended: {_said(e)}"
    if not t["live"]:
        return ("DONE", f"{done}.") if done else ("NONE", "It had no part of its own there.")
    if prop is None:
        return "WAIT" if done else "NONE", f"{done}. The new place is not matched to a property." if done else "The licence is not matched to a property."
    lead = f"{done}. " if done else ""
    if t["home"]:
        return "DONE" if done else "NONE", f"{lead}A business run from home: {prop.upin} stays taxed as a home."
    floors = await current_floors(db, prop.id)
    roof, area = bool(t["rooftopType"]), money(t["areaSqft"] or 0)
    own = [f for f in floors if f["portion"] == "FULL" and not f["declaredAccommodation"]]
    levels = sorted({f["floorNo"] for f in own})
    floor = max(levels, default=0) if roof else t["floorNo"] if t["floorNo"] is not None else levels[0] if len(levels) == 1 else None
    if old is not None and floor is None:
        floor = old.floor_no
    if old is not None and old.floor_no == floor and money(old.area_sqft) == area and (old.rooftop_type == t["rooftopType"] if roof else old.usage_code == t["use"]):
        if (old.occupant, old.occupant_mobile) != (t["occupant"], t["mobile"]):
            old.occupant, old.occupant_mobile = t["occupant"], t["mobile"]
            return "DONE", f"{lead}Part {old.segment_no} of {prop.upin} now names {t['occupant']}."
        return "NONE", f"Part {old.segment_no} of {prop.upin} already records it."
    if old is None and not roof:
        here = [f for f in own if floor is None or f["floorNo"] == floor]
        if here and all(f["usageCode"] == t["use"] for f in here) or (floor is None and any(f["usageCode"] == t["use"] for f in here)):
            return "DONE" if done else "NONE", f"{lead}{prop.upin} is already taxed for this use."
    if floor is None:
        return "WAIT", f"{lead}Say which floor of {prop.upin} the trade is on, so that part can be taxed for its use."
    if area <= 0:
        return "WAIT", f"{lead}The licence is by the number of beds or rooms: measure the area it uses in {prop.upin}."
    try:
        async with db.begin_nested():  # a changed part is replaced in one step, so a refusal leaves the old one standing
            if old is not None:
                await end_one(db, ctx, old, f"Trade licence {t['licenceNo']} changed")
                done = f"Part {old.segment_no} ended"
            s = PtxSegment(tenant_id=tenant_id, segment_no=await new_doc_no(db, tenant_id, "PSG", "segment"), property_id=prop.id, ward_id=prop.ward_id, kind="ROOFTOP" if roof else "PART", floor_no=floor,
                           area_sqft=area, usage_code="" if roof else t["use"], rooftop_type=t["rooftopType"], occupancy="TENANT" if t["tenant"] else "OWNER", occupant=t["occupant"], occupant_mobile=t["mobile"],
                           licence_no=t["licenceNo"], start_on=today(), created_by=ctx.username)
            await _add(db, ctx, prop, s, "Rooftop installation under a trade licence" if roof else "Part of the building under a trade licence")
            number = s.segment_no
    except Exception as e:  # noqa: BLE001
        return "WAIT", f"{lead}{prop.upin} could not take the part: {_said(e)}"
    lead = f"{done}. " if done else ""
    return "DONE", f"{lead}Part {number} of {prop.upin} opened: {float(area):,.10g} sq ft on {'the roof' if roof else f'floor {floor}'}, taxed from this period."


def _said(e: Exception) -> str:
    if isinstance(e, HTTPException):
        return str(e.detail)
    log.exception("Property Tax could not follow a trade licence")
    return "Property Tax could not record it. Record it there by hand."


async def drop_lost_segments(db: AsyncSession, actor: str, prop: PtxProperty, floors: List[Dict], reason: str) -> None:
    """The floors were replaced by a case or an order: a part that is no longer among them has ended."""
    rows = list(floors)
    for s in (await db.execute(select(PtxSegment).where(PtxSegment.property_id == prop.id, PtxSegment.status == "ACTIVE"))).scalars().all():
        hit = next((f for f in rows if f.get("segmentNo") == s.segment_no), None) or next((f for f in rows if _is_row(s, f)), None)
        if hit is not None:
            rows.remove(hit)
        else:
            s.status, s.end_reason, s.ended_by, s.ended_at, s.end_on = "ENDED", reason, actor, utcnow(), s.end_on or today()


async def run_segment_checks(db: AsyncSession, ctx: PtxContext) -> Dict:
    """Ends parts whose last date has passed or whose trade licence is no longer in force."""
    ended = 0
    for s, status in (await db.execute(select(PtxSegment, TrlEstablishment.status).outerjoin(
            TrlEstablishment, (TrlEstablishment.tenant_id == PtxSegment.tenant_id) & (TrlEstablishment.licence_no == PtxSegment.licence_no)).where(
            PtxSegment.tenant_id == ctx.tenant_id, PtxSegment.status == "ACTIVE"))).all():
        if s.end_on and s.end_on < today():
            await end_one(db, ctx, s, f"Its last date was {day(s.end_on)}")
        elif s.licence_no and status not in ("IN_FORCE", "SUSPENDED"):  # a trade suspended for some days still has its room
            await end_one(db, ctx, s, f"Trade licence {s.licence_no} is no longer in force")
        else:
            continue
        ended += 1
    return {"ended": ended}


# ------------------------------------------------------------------------------------------------
# Trade licences on homes
# ------------------------------------------------------------------------------------------------

@router.get("/licence-checks")
async def licences_on_homes(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                            ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """Trades licensed at a property whose floors are all taxed as homes: add a part-use, or change the use."""
    ctx.require("property.view")
    used = select(PtxFloor.property_id).where(PtxFloor.tenant_id == ctx.tenant_id, PtxFloor.is_current.is_(True), PtxFloor.usage_code != "RESIDENTIAL", PtxFloor.portion != "ROOFTOP")
    recorded = select(PtxSegment.licence_no).where(PtxSegment.tenant_id == ctx.tenant_id, PtxSegment.status == "ACTIVE", PtxSegment.licence_no.isnot(None))
    stmt = select(TrlEstablishment, PtxProperty).join(PtxProperty, PtxProperty.id == TrlEstablishment.ptx_property_id).where(
        TrlEstablishment.tenant_id == ctx.tenant_id, PtxProperty.tenant_id == ctx.tenant_id, TrlEstablishment.status == "IN_FORCE", PtxProperty.status == "ACTIVE",
        PtxProperty.property_type == "BUILT", PtxProperty.id.notin_(used), TrlEstablishment.licence_no.notin_(recorded), ctx.ward_filter(PtxProperty.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlEstablishment.licence_no.ilike(like), TrlEstablishment.name.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(TrlEstablishment.licence_no), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([{"licenceNo": e.licence_no, "trade": e.name, "ownerName": e.owner_name, "areaSqft": e.area_sqft, "upin": p.upin, "address": p.address,
                  "wardNumber": wards.get(p.ward_id, {}).get("wardNumber"), "validTo": e.valid_to} for e, p in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Guest accommodation
# ------------------------------------------------------------------------------------------------

def accommodation_dict(a: PtxAccommodation, upin: Optional[str], address: Optional[str], ward: Optional[Dict], kinds: Dict[str, str]) -> Dict:
    return {"declarationNo": a.declaration_no, "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "kind": a.kind, "kindName": kinds.get(a.kind, a.kind),
            "rooms": a.rooms, "beds": a.beds, "floorNo": a.floor_no, "areaSqft": float(a.area_sqft), "startedOn": a.started_on, "note": a.note, "status": a.status,
            "declaredAt": a.declared_at, "decidedAt": a.decided_at, "decisionNote": a.decision_note}


async def _kinds(db: AsyncSession, tenant_id: str) -> List[Dict]:
    return (await get_setting(db, tenant_id, "accommodation")).get("kinds") or []


@router.get("/accommodation/kinds")
async def accommodation_kinds(ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    return await _kinds(db, ctx.tenant_id)


@router.get("/accommodation")
async def list_accommodation(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                             ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxAccommodation, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxAccommodation.property_id).where(
        PtxAccommodation.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxAccommodation.ward_id))
    if status:
        stmt = stmt.where(PtxAccommodation.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxAccommodation.declaration_no.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((PtxAccommodation.status != "SUBMITTED"), PtxAccommodation.declared_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    kinds = {k["code"]: k["name"] for k in await _kinds(db, ctx.tenant_id)}
    return page([accommodation_dict(a, upin, address, wards.get(a.ward_id), kinds) for a, upin, address in rows], total, skip, limit)


@router.post("/accommodation", status_code=201)
async def declare_accommodation(payload: AccommodationIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The owner says rooms are let to guests. Staff can record it at the counter; a citizen proves ownership by the registered mobile."""
    if ctx.can("case.view"):
        ctx.require("case.create")
        prop = await load_property(db, ctx, upin=payload.upin)
        ctx.ensure_scope(prop.ward_id)
    else:
        from .citizen import owned_property
        prop = await owned_property(db, ctx, payload.upin, payload.mobile or "")
    kinds = {k["code"]: k["name"] for k in await _kinds(db, ctx.tenant_id)}
    if payload.kind not in kinds:
        raise bad_request("Choose the kind of accommodation from the list.")
    if prop.status != "ACTIVE" or prop.property_type == "VACANT_LAND":
        raise bad_request("Choose an active property with a building on it.")
    if payload.started_on > today():
        raise bad_request("The start date cannot be in the future.")
    if await db.scalar(select(PtxAccommodation.id).where(PtxAccommodation.property_id == prop.id, PtxAccommodation.status == "SUBMITTED")):
        raise conflict("A declaration for this property is already waiting for a decision.")
    if not any(f["floorNo"] == payload.floor_no and f["builtupSqft"] >= payload.area_sqft for f in await current_floors(db, prop.id)):
        raise bad_request(f"Floor {payload.floor_no} does not have {payload.area_sqft:g} sq ft on record. Ask for a reassessment if the building has grown.")
    a = PtxAccommodation(tenant_id=ctx.tenant_id, declaration_no=await new_doc_no(db, ctx.tenant_id, "PGA", "accommodation"), property_id=prop.id, ward_id=prop.ward_id,
                         kind=payload.kind, rooms=payload.rooms, beds=payload.beds, floor_no=payload.floor_no, area_sqft=Decimal(str(payload.area_sqft)),
                         started_on=payload.started_on, note=payload.note, declared_by=ctx.username)
    db.add(a)
    audit(db, ctx, "ACCOMMODATION_DECLARED", "property", prop.id, None, {"declarationNo": a.declaration_no, "kind": a.kind, "rooms": a.rooms})
    await db.commit()
    return accommodation_dict(a, prop.upin, prop.address, None, kinds)


@router.post("/accommodation/{number}/decide")
async def decide_accommodation(number: str, payload: AccommodationDecision, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Accepted, the area is taxed as guest accommodation from this billing period, and User Charges and Water are told."""
    ctx.require("segment.manage")
    a = await db.scalar(select(PtxAccommodation).where(PtxAccommodation.tenant_id == ctx.tenant_id, PtxAccommodation.declaration_no == number).with_for_update())
    if a is None:
        raise not_found(f"Declaration {number} not found.")
    ctx.ensure_scope(a.ward_id)
    if a.status != "SUBMITTED":
        raise bad_request(f"This declaration is already {a.status.lower()}.")
    prop = await db.get(PtxProperty, a.property_id)
    kinds = {k["code"]: k["name"] for k in await _kinds(db, ctx.tenant_id)}
    a.decided_by, a.decided_at, a.decision_note = ctx.username, utcnow(), payload.note.strip()
    if payload.accept:
        a.area_sqft = Decimal(str(payload.area_sqft)) if payload.area_sqft else a.area_sqft
        s = PtxSegment(tenant_id=ctx.tenant_id, segment_no=await new_doc_no(db, ctx.tenant_id, "PSG", "segment"), property_id=prop.id, ward_id=prop.ward_id, kind="PART",
                       floor_no=a.floor_no, area_sqft=a.area_sqft, is_accommodation=True, occupancy="OWNER", start_on=a.started_on, created_by=ctx.username,
                       occupant=f"{kinds.get(a.kind, a.kind)}, {a.rooms} room{'s' if a.rooms != 1 else ''}")
        await _add(db, ctx, prop, s, "Guest accommodation")
        a.status, a.segment_id = "ACCEPTED", s.id
        emit_event(db, ctx.tenant_id, "accommodation.declared", prop.id, {"upin": prop.upin, "declarationNo": a.declaration_no, "kind": a.kind, "rooms": a.rooms, "beds": a.beds,
                                                                         "areaSqft": float(a.area_sqft), "from": a.started_on.isoformat(), "for": ["UCH", "WTR"]})
        for x in (await db.execute(select(PtxListing).where(PtxListing.property_id == prop.id, PtxListing.status == "OPEN"))).scalars().all():
            x.status, x.note = "CLEARED", f"Declared as {a.declaration_no}"
        from app.api.v1.uch.users import registers_changed
        await db.flush()
        await registers_changed(db, ctx.tenant_id, ctx.username, properties=[prop.id])  # billed for its rooms from now (SRS UCH-FR-015)
    else:
        a.status = "REJECTED"
        await tell_owners(db, prop, "ACCOMMODATION_REJECTED", f"accommodation:{a.id}", a.declaration_no,
                          f"your guest accommodation declaration {a.declaration_no} was not accepted. {payload.note.strip()}",
                          f"మీ వసతి ప్రకటన {a.declaration_no} ఆమోదించబడలేదు. {payload.note.strip()}")
    audit(db, ctx, "ACCOMMODATION_DECIDED", "property", prop.id, None, {"declarationNo": a.declaration_no, "status": a.status, "note": payload.note})
    await db.commit()
    return accommodation_dict(a, prop.upin, prop.address, None, kinds)


@router.post("/accommodation/listings", status_code=201)
async def record_listings(payload: ListingBatch, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Rooms offered on booking sites or found in a survey, matched to a property by its number or by the nearest one on the map."""
    ctx.require("segment.manage")
    radius = float((await get_setting(db, ctx.tenant_id, "accommodation")).get("matchWithinM") or 30)
    placed = (await db.execute(select(PtxProperty.id, PtxProperty.longitude, PtxProperty.latitude).where(
        PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.status == "ACTIVE", PtxProperty.latitude.isnot(None)))).all() if any(x.latitude is not None for x in payload.listings) else []
    added = matched = 0
    for x in payload.listings:
        if await db.scalar(select(PtxListing.id).where(PtxListing.tenant_id == ctx.tenant_id, PtxListing.platform == x.platform.strip(), PtxListing.listing_ref == x.listing_ref.strip())):
            continue
        pid = None
        if x.upin:
            pid = (await load_property(db, ctx, upin=x.upin)).id
        elif x.latitude is not None and x.longitude is not None and placed:
            near = min(placed, key=lambda p: geo.distance_m((p[1], p[2]), (x.longitude, x.latitude)))
            pid = near[0] if geo.distance_m((near[1], near[2]), (x.longitude, x.latitude)) <= radius else None
        db.add(PtxListing(tenant_id=ctx.tenant_id, platform=x.platform.strip(), listing_ref=x.listing_ref.strip(), title=x.title.strip(), rooms=x.rooms, latitude=x.latitude,
                          longitude=x.longitude, property_id=pid, recorded_by=ctx.username))
        await db.flush()
        added, matched = added + 1, matched + bool(pid)
    await db.commit()
    return {"added": added, "matched": matched, "alreadyKnown": len(payload.listings) - added}


@router.post("/accommodation/listings/{listing_id}/clear")
async def clear_listing(listing_id: str, payload: ListingClear, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("segment.manage")
    x = await db.scalar(select(PtxListing).where(PtxListing.tenant_id == ctx.tenant_id, PtxListing.id == listing_id))
    if x is None:
        raise not_found("Listing not found.")
    x.status, x.note = "CLEARED", payload.note.strip()
    audit(db, ctx, "LISTING_CLEARED", "listing", x.id, None, {"platform": x.platform, "ref": x.listing_ref, "note": x.note})
    await db.commit()
    return {"id": x.id, "status": x.status}


@router.get("/accommodation/checks")
async def accommodation_checks(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                               ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """Rooms offered or licensed that no owner declared, and declared rooms with no trade licence."""
    ctx.require("case.view")
    wards, _ = await ward_maps(db, ctx.tenant_id)
    declared = {pid: (no, rooms) for pid, no, rooms in (await db.execute(select(PtxAccommodation.property_id, PtxAccommodation.declaration_no, PtxAccommodation.rooms).where(
        PtxAccommodation.tenant_id == ctx.tenant_id, PtxAccommodation.status.in_(["SUBMITTED", "ACCEPTED"])))).all()}
    lodging = (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == ctx.tenant_id, TrlEstablishment.status == "IN_FORCE", TrlEstablishment.units > 0,
                                                               TrlEstablishment.ptx_property_id.isnot(None)))).scalars().all()
    listings = (await db.execute(select(PtxListing).where(PtxListing.tenant_id == ctx.tenant_id, PtxListing.status == "OPEN").order_by(PtxListing.recorded_at.desc()))).scalars().all()
    ids = {e.ptx_property_id for e in lodging} | {x.property_id for x in listings if x.property_id} | set(declared)
    props = {p.id: p for p in (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.id.in_(list(ids) or ["__none__"]),
                                                                          ctx.ward_filter(PtxProperty.ward_id)))).scalars().all()}
    homes = {pid for pid in ids if pid} - set((await db.execute(select(PtxFloor.property_id).where(
        PtxFloor.property_id.in_(list(ids) or ["__none__"]), PtxFloor.is_current.is_(True), PtxFloor.usage_code != "RESIDENTIAL"))).scalars().all())

    def row(kind: str, title: str, text: str, pid: Optional[str], **extra) -> Dict:
        p = props.get(pid or "")
        return {"kind": kind, "title": title, "text": text, "upin": p.upin if p else None, "address": p.address if p else None,
                "wardNumber": wards.get(p.ward_id, {}).get("wardNumber") if p else None, "listingId": None, **extra}

    out = []
    for x in listings:
        if (x.property_id is None and ctx.allowed_ward_ids is None) or x.property_id in props:
            known = declared.get(x.property_id or "")
            if known and (x.rooms or 0) <= known[1]:
                continue
            out.append(row("LISTING", x.title, (f"Offers {x.rooms} rooms on {x.platform}; {known[1]} declared in {known[0]}." if known else
                                                f"Offered on {x.platform} ({x.listing_ref}), not declared." if x.property_id else
                                                f"Offered on {x.platform} ({x.listing_ref}). No property matched its place."), x.property_id, listingId=x.id))
    for e in lodging:
        if e.ptx_property_id in props and e.ptx_property_id not in declared and e.ptx_property_id in homes:
            out.append(row("LICENCE", e.name, f"Trade licence {e.licence_no} for {e.units} rooms or beds, taxed as a home.", e.ptx_property_id))
    licensed = {e.ptx_property_id for e in lodging}
    for pid, (no, rooms) in declared.items():
        if pid in props and pid not in licensed:
            out.append(row("NO_LICENCE", no, f"{rooms} room{'s' if rooms != 1 else ''} declared, but no trade licence for lodging.", pid))
    if search and search.strip():
        q = search.strip().lower()
        out = [r for r in out if q in f"{r['title']} {r['text']} {r['upin']} {r['address']}".lower()]
    return page(out[skip:skip + limit], len(out), skip, limit)
