"""
Area incidents (SRS WTR-FR-030): many calls about one problem are worked on as one, and everybody in the area is told once, with
the time supply should be back, each update, and the end. New calls from the area join it by themselves, and Grievance shows it to
its agents, so every caller gets the same answer (I-08). The area is given by ward until supply zones (DMAs) are in the system.
"""
import datetime
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterCall, WaterCallType, WaterIncident, WaterIncidentUpdate
from app.db.water_models import WaterComplaint, WaterConnection, utcnow
from app.schemas.water import IncidentCallsIn, IncidentCloseIn, IncidentIn, IncidentUpdateIn
from .calls import call_of, call_types, close_one, load_complaint, tell_desk, when_text
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, dumps, get_setting, loads, new_doc_no, not_found, notify, page, timeline, to_utc_naive, ward_maps,
    water_context,
)

router = APIRouter(route_class=WaterAPIRoute, prefix="/incidents")


# ------------------------------------------------------------------------------------------------
# Which calls belong to an incident
# ------------------------------------------------------------------------------------------------

def _codes(i: WaterIncident) -> List[str]:
    return [i.call_code, *[c for c in loads(i.call_codes_json, []) if c != i.call_code]]


async def open_incidents(db: AsyncSession, tenant_id: str, ward_id: Optional[str] = None, code: Optional[str] = None) -> List[WaterIncident]:
    rows = (await db.execute(select(WaterIncident).where(WaterIncident.tenant_id == tenant_id, WaterIncident.status == "OPEN")
                             .order_by(WaterIncident.started_at.desc()))).scalars().all()
    return [i for i in rows if (not ward_id or ward_id in loads(i.ward_ids_json, [])) and (not code or code in _codes(i))]


async def join_known(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall) -> None:
    """A new call about a problem already known in its ward joins that incident."""
    known = await open_incidents(db, c.tenant_id, c.ward_id, call.call_code)
    if known:
        await _join(db, ctx, known[0], c, call)


async def _join(db: AsyncSession, ctx: WaterContext, i: WaterIncident, c: WaterComplaint, call: WaterCall) -> None:
    call.incident_id = i.id
    timeline(db, ctx, "complaint", c.id, "INCIDENT", f"Part of {i.incident_no}: {i.title}", actor="system")
    await tell_desk(db, c, call, "INCIDENT", "Water", incident_no=i.incident_no, title=i.title, eta_at=i.eta_at)


async def _calls(db: AsyncSession, i: WaterIncident, open_only: bool = False) -> List[Any]:
    stmt = select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(WaterCall.tenant_id == i.tenant_id,
                                                                                                               WaterCall.incident_id == i.id)
    if open_only:
        stmt = stmt.where(WaterComplaint.status != "CLOSED")
    return (await db.execute(stmt.order_by(WaterComplaint.created_at))).all()


async def _tell_area(db: AsyncSession, i: WaterIncident, kind: str, en: str, te: str) -> int:
    """One message to every connection in the wards, and to those who called and have none. One per mobile."""
    wards = loads(i.ward_ids_json, [])
    conns = (await db.execute(select(WaterConnection.mobile_number, WaterConnection.id).where(
        WaterConnection.tenant_id == i.tenant_id, WaterConnection.ward_id.in_(wards), WaterConnection.status != "CLOSED",
        WaterConnection.mobile_number.is_not(None)))).all()
    to: Dict[str, Optional[str]] = {}
    for mobile, conn_id in conns:
        to.setdefault(mobile, conn_id)
    for c, _ in await _calls(db, i):
        if c.complainant_mobile:
            to.setdefault(c.complainant_mobile, c.connection_id)
    for mobile, conn_id in to.items():
        await notify(db, i.tenant_id, recipient=mobile, template=f"INCIDENT_{kind}", ref_no=i.incident_no, connection_id=conn_id, message_en=en, message_te=te)
    return len(to)


# ------------------------------------------------------------------------------------------------
# What the screens show
# ------------------------------------------------------------------------------------------------

async def _describe(db: AsyncSession, tenant_id: str, rows: List[WaterIncident]) -> List[Dict]:
    types = await call_types(db, tenant_id)
    wards, _ = await ward_maps(db, tenant_id)
    ids = [i.id for i in rows]
    counts: Dict[str, Dict[str, int]] = {}
    if ids:
        for incident_id, status, n in (await db.execute(select(WaterCall.incident_id, WaterComplaint.status, func.count()).join(
                WaterComplaint, WaterComplaint.id == WaterCall.complaint_id).where(WaterCall.incident_id.in_(ids)).group_by(WaterCall.incident_id, WaterComplaint.status))).all():
            counts.setdefault(incident_id, {})[status] = n
    now, out = utcnow(), []
    for i in rows:
        kind, n = types.get(i.call_code), counts.get(i.id, {})
        end = i.restored_at or now
        ward_ids = loads(i.ward_ids_json, [])
        out.append({"incidentNo": i.incident_no, "callCode": i.call_code, "callNameEn": kind.name_en if kind else i.call_code, "callNameTe": kind.name_te if kind else None,
                    "alsoExplains": [types[c].name_en for c in _codes(i)[1:] if c in types], "title": i.title, "wardIds": ward_ids,
                    "wards": [{"wardNumber": wards[w]["wardNumber"], "wardName": wards[w]["wardName"]} for w in ward_ids if w in wards],
                    "latitude": i.latitude, "longitude": i.longitude, "status": i.status, "startedAt": i.started_at, "etaAt": i.eta_at, "restoredAt": i.restored_at,
                    "minutes": max(0, int((end - i.started_at).total_seconds() // 60)), "etaPassed": i.status == "OPEN" and now > i.eta_at, "cause": i.cause,
                    "closingNote": i.closing_note, "photoRef": i.photo_ref, "raisedBy": i.raised_by, "closedBy": i.closed_by, "calls": sum(n.values()),
                    "openCalls": sum(v for k, v in n.items() if k != "CLOSED")})
    return out


async def area_notices(db: AsyncSession, tenant_id: str, ward_id: Optional[str], codes: Optional[Set[str]] = None) -> List[Dict]:
    """The open incidents as people outside Water see them: what, where, and when it should be over (I-08)."""
    rows = [i for i in await open_incidents(db, tenant_id, ward_id) if codes is None or codes & set(_codes(i))]
    return [{"module": "WTR", "ref": d["incidentNo"], "kindEn": d["callNameEn"], "kindTe": d["callNameTe"], "title": d["title"], "wards": d["wards"],
             "startedAt": d["startedAt"], "etaAt": d["etaAt"], "etaPassed": d["etaPassed"]} for d in await _describe(db, tenant_id, rows)]


async def _load(db: AsyncSession, ctx: WaterContext, incident_no: str, for_update: bool = False) -> WaterIncident:
    stmt = select(WaterIncident).where(WaterIncident.tenant_id == ctx.tenant_id, WaterIncident.incident_no == incident_no.strip().upper())
    i = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if i is None:
        raise not_found(f"Incident {incident_no} not found.")
    return i


# ------------------------------------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------------------------------------

@router.get("")
async def list_incidents(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("incident.view")
    stmt = select(WaterIncident).where(WaterIncident.tenant_id == ctx.tenant_id)
    if status:
        stmt = stmt.where(WaterIncident.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterIncident.incident_no.ilike(like), WaterIncident.title.ilike(like), WaterIncident.cause.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.order_by((WaterIncident.status == "OPEN").desc(), WaterIncident.started_at.desc()).offset(skip).limit(limit))).scalars().all()
    return page(await _describe(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.get("/suggested")
async def suggested(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Wards where several open calls of one kind came in close together: most likely one problem."""
    ctx.require("incident.manage")
    rule = await get_setting(db, ctx.tenant_id, "incident.suggest")
    types, since = await call_types(db, ctx.tenant_id), utcnow() - datetime.timedelta(hours=float(rule.get("hours", 24)))
    rows = (await db.execute(select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(
        WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.status != "CLOSED", WaterComplaint.created_at >= since, WaterCall.incident_id.is_(None))
        .order_by(WaterComplaint.created_at))).all()
    groups: Dict[Any, List[WaterComplaint]] = {}
    for c, call in rows:
        if call.call_code in types and types[call.call_code].area_wide:
            groups.setdefault((c.ward_id, call.call_code), []).append(c)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    out = [{"wardId": w, "wardNumber": wards.get(w, {}).get("wardNumber"), "wardName": wards.get(w, {}).get("wardName"), "callCode": code, "callNameEn": types[code].name_en,
            "callNameTe": types[code].name_te, "calls": len(found), "firstAt": found[0].created_at, "complaintNos": [c.complaint_no for c in found]}
           for (w, code), found in groups.items() if len(found) >= int(rule.get("calls", 3))]
    return sorted(out, key=lambda g: -g["calls"])


@router.post("", status_code=201)
async def raise_incident(payload: IncidentIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("incident.manage")
    kind: Optional[WaterCallType] = (await call_types(db, ctx.tenant_id)).get(payload.call_code.upper())
    if kind is None or not kind.is_active:
        raise bad_request("Choose what has happened from the list.")
    wards = {w.id for w in (await db.execute(select(Ward).where(Ward.tenant_id == ctx.tenant_id, Ward.id.in_(payload.ward_ids)))).scalars().all()}
    if set(payload.ward_ids) - wards:
        raise bad_request("Choose the wards from the list.")
    for w in wards:
        ctx.ensure_scope(w)
    now = utcnow()
    eta, started = to_utc_naive(payload.eta_at), to_utc_naive(payload.started_at) if payload.started_at else now
    if eta <= now:
        raise bad_request("Give a time in the future by which it should be fixed.")
    if started > now:
        raise bad_request("The start cannot be in the future.")
    i = WaterIncident(tenant_id=ctx.tenant_id, incident_no=await new_doc_no(db, ctx.tenant_id, "INC", "incident"), call_code=kind.code, call_codes_json=kind.brings_json,
                      title=" ".join(payload.title.split()), ward_ids_json=dumps(sorted(wards)), latitude=payload.latitude, longitude=payload.longitude, status="OPEN",
                      started_at=started, eta_at=eta, raised_by=ctx.username, raised_at=now)
    db.add(i)
    await db.flush()
    chosen = {n.strip().upper() for n in payload.complaint_nos}
    waiting = (await db.execute(select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(
        WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.status != "CLOSED", WaterCall.incident_id.is_(None),
        or_(WaterComplaint.ward_id.in_(wards), WaterComplaint.complaint_no.in_(chosen))))).all()
    joined = [(c, k) for c, k in waiting if c.complaint_no in chosen or (k.call_code in _codes(i) and c.created_at >= started - datetime.timedelta(hours=24))]
    for c, k in joined:
        await _join(db, ctx, i, c, k)
    note = (payload.note or "").strip()
    told = await _tell_area(db, i, "RAISED", f"GWMC Water: {i.title} ({i.incident_no}). Expected to be fixed by {when_text(eta)}. {note}".strip(),
                            f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {i.title} ({i.incident_no}). {when_text(eta)} లోపు సరిచేస్తాం.")
    db.add(WaterIncidentUpdate(tenant_id=ctx.tenant_id, incident_id=i.id, kind="RAISED", note=note or None, eta_at=eta, told=told, by=ctx.username))
    audit(db, ctx, "INCIDENT_RAISED", "incident", i.id, None, {"incidentNo": i.incident_no, "calls": len(joined), "told": told})
    await db.commit()
    return {"message": f"{told} people told, {len(joined)} calls joined", "incidentNo": i.incident_no, "told": told, "joined": len(joined)}


@router.get("/{incident_no}")
async def get_incident(incident_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """One incident with what was sent and the calls about it; once closed, its report."""
    ctx.require("incident.view")
    i = await _load(db, ctx, incident_no)
    out = (await _describe(db, ctx.tenant_id, [i]))[0]
    updates = (await db.execute(select(WaterIncidentUpdate).where(WaterIncidentUpdate.incident_id == i.id).order_by(WaterIncidentUpdate.at))).scalars().all()
    out["updates"] = [{"kind": u.kind, "note": u.note, "etaAt": u.eta_at, "told": u.told, "by": u.by, "at": u.at} for u in updates]
    rows = await _calls(db, i)
    out["callList"] = [{"complaintNo": c.complaint_no, "status": c.status, "address": c.address, "ticketNo": k.ticket_no, "createdAt": c.created_at} for c, k in rows[:200]]
    first = next((u.eta_at for u in updates if u.kind == "RAISED"), None)
    out["firstEtaAt"] = first
    out["withinFirstEta"] = bool(i.restored_at and first and i.restored_at <= first) if i.status == "CLOSED" else None
    return out


@router.post("/{incident_no}/updates")
async def send_update(incident_no: str, payload: IncidentUpdateIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("incident.manage")
    i = await _load(db, ctx, incident_no, for_update=True)
    if i.status != "OPEN":
        raise bad_request("This incident is over.")
    note = payload.note.strip()
    if payload.eta_at:
        eta = to_utc_naive(payload.eta_at)
        if eta <= utcnow():
            raise bad_request("Give a time in the future by which it should be fixed.")
        i.eta_at = eta
    told = await _tell_area(db, i, "UPDATE", f"GWMC Water, {i.incident_no}: {note} Expected to be fixed by {when_text(i.eta_at)}.",
                            f"జీడబ్ల్యూఎంసీ నీటి సరఫరా, {i.incident_no}: {note} {when_text(i.eta_at)} లోపు సరిచేస్తాం.")
    db.add(WaterIncidentUpdate(tenant_id=ctx.tenant_id, incident_id=i.id, kind="UPDATE", note=note, eta_at=i.eta_at, told=told, by=ctx.username))
    for c, k in await _calls(db, i, open_only=True):
        await tell_desk(db, c, k, "INCIDENT", "Water", incident_no=i.incident_no, title=note, eta_at=i.eta_at)
    audit(db, ctx, "INCIDENT_UPDATE", "incident", i.id, None, payload.model_dump())
    await db.commit()
    return {"message": f"{told} people told", "told": told}


@router.post("/{incident_no}/calls")
async def add_calls_to(incident_no: str, payload: IncidentCallsIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Calls the officer recognises as the same problem."""
    ctx.require("incident.manage")
    i = await _load(db, ctx, incident_no, for_update=True)
    if i.status != "OPEN":
        raise bad_request("This incident is over.")
    for no in dict.fromkeys(payload.complaint_nos):
        c = await load_complaint(db, ctx, no)
        if c.status == "CLOSED":
            raise bad_request(f"{c.complaint_no} is already closed.")
        call = await call_of(db, c)
        if call.incident_id != i.id:
            await _join(db, ctx, i, c, call)
    await db.commit()
    return {"message": "Added to the incident"}


@router.delete("/{incident_no}/calls/{complaint_no}")
async def take_out(incident_no: str, complaint_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A call that turns out to be a different problem is worked on by itself."""
    ctx.require("incident.manage")
    i = await _load(db, ctx, incident_no)
    c = await load_complaint(db, ctx, complaint_no)
    call = await call_of(db, c)
    if call.incident_id != i.id or i.status != "OPEN" or c.status == "CLOSED":
        raise bad_request("Only an open call of an open incident can be taken out.")
    call.incident_id = None
    timeline(db, ctx, "complaint", c.id, "INCIDENT_LEFT", f"Not part of {i.incident_no}")
    await tell_desk(db, c, call, "INCIDENT", ctx.username, incident_no=None, title=None, eta_at=None)
    await db.commit()
    return {"message": "Taken out of the incident"}


@router.post("/{incident_no}/close")
async def close_incident(incident_no: str, payload: IncidentCloseIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("incident.manage")
    i = await _load(db, ctx, incident_no, for_update=True)
    if i.status != "OPEN":
        raise bad_request("This incident is over.")
    now = utcnow()
    restored = to_utc_naive(payload.restored_at) if payload.restored_at else now
    if not i.started_at <= restored <= now:
        raise bad_request("The time it was fixed must be after the start and not in the future.")
    note = payload.note.strip()
    i.status, i.restored_at, i.cause, i.closing_note, i.photo_ref, i.closed_by = "CLOSED", restored, payload.cause.strip(), note, payload.photo_ref, ctx.username
    closed = await _calls(db, i, open_only=True) if payload.close_calls else []
    for c, k in closed:
        await close_one(db, ctx, c, k, f"{i.incident_no} is fixed: {note}", payload.photo_ref, i.latitude, i.longitude)
    told = await _tell_area(db, i, "CLOSED", f"GWMC Water, {i.incident_no}: fixed at {when_text(restored)}. {note}", f"జీడబ్ల్యూఎంసీ నీటి సరఫరా, {i.incident_no}: {when_text(restored)} కు సరిచేశాం.")
    db.add(WaterIncidentUpdate(tenant_id=ctx.tenant_id, incident_id=i.id, kind="CLOSED", note=note, eta_at=None, told=told, by=ctx.username))
    audit(db, ctx, "INCIDENT_CLOSED", "incident", i.id, None, {"incidentNo": i.incident_no, "calls": len(closed), "told": told})
    await db.commit()
    return {"message": f"{told} people told, {len(closed)} calls closed", "told": told, "closed": len(closed)}
