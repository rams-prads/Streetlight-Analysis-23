"""
Area incidents (SRS WTR-FR-030): many calls about one problem are worked on as one, and everybody in the area is told once, with
the time supply should be back, each update, and the end. New calls from the area join it by themselves, and Grievance shows it to
its agents, so every caller gets the same answer (I-08). The area is given by DMA or pressure zone, or by ward where there are none.
"""
import datetime
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterCall, WaterCallType, WaterIncident, WaterIncidentUpdate
from app.db.water_models import WaterComplaint, utcnow
from app.db.water_network_models import WaterArea, WaterIncidentArea, WaterSample, WaterShutdown
from app.schemas.water import IncidentCallsIn, IncidentCloseIn, IncidentIn, IncidentUpdateIn
from .calls import call_of, call_types, close_one, load_complaint, tell_desk, when_text
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, dumps, get_setting, loads, new_doc_no, not_found, notify, page, timeline, to_utc_naive, ward_maps,
    water_context,
)
from .network import area_brief, area_ids_at, areas_of, chosen_areas, people_in, wards_of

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


async def areas_by_incident(db: AsyncSession, rows: Iterable[WaterIncident]) -> Dict[str, List[WaterArea]]:
    out: Dict[str, List[WaterArea]] = {}
    for incident_id, area in (await db.execute(select(WaterIncidentArea.incident_id, WaterArea).join(WaterArea, WaterArea.id == WaterIncidentArea.area_id).where(
            WaterIncidentArea.incident_id.in_([i.id for i in rows] or ["__none__"])).order_by(WaterArea.code))).all():
        out.setdefault(incident_id, []).append(area)
    return out


async def covering(db: AsyncSession, tenant_id: str, ward_id: Optional[str], code: Optional[str] = None, *, conn_id: Optional[str] = None, lng: Optional[float] = None,
                   lat: Optional[float] = None) -> List[WaterIncident]:
    """The open incidents at a place. One given by DMA covers only that DMA; where a place's DMA is not known, its ward decides."""
    rows = await open_incidents(db, tenant_id, ward_id, code)
    if not rows:
        return []
    here, areas = await area_ids_at(db, tenant_id, conn_id, lng, lat), await areas_by_incident(db, rows)
    return [i for i in rows if i.id not in areas or not here or {a.id for a in areas[i.id]} & set(here)]


async def join_known(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall) -> None:
    """A new call about a problem already known in its area joins that incident."""
    known = await covering(db, c.tenant_id, c.ward_id, call.call_code, conn_id=c.connection_id, lng=c.longitude, lat=c.latitude)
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
    """One message to every connection in the area, and to those who called and have none. One per mobile."""
    to = await people_in(db, i.tenant_id, (await areas_by_incident(db, [i])).get(i.id, []), loads(i.ward_ids_json, []))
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
    areas = await areas_by_incident(db, rows)
    samples = {no: s for no, s in (await db.execute(select(WaterSample.incident_no, WaterSample.sample_no).where(
        WaterSample.tenant_id == tenant_id, WaterSample.incident_no.in_([i.incident_no for i in rows] or ["__none__"])).order_by(WaterSample.created_at.desc()))).all()}
    now, out = utcnow(), []
    for i in rows:
        kind, n = types.get(i.call_code), counts.get(i.id, {})
        end = i.restored_at or now
        ward_ids = loads(i.ward_ids_json, [])
        out.append({"incidentNo": i.incident_no, "callCode": i.call_code, "callNameEn": kind.name_en if kind else i.call_code, "callNameTe": kind.name_te if kind else None,
                    "alsoExplains": [types[c].name_en for c in _codes(i)[1:] if c in types], "title": i.title, "wardIds": ward_ids,
                    "areas": [{**area_brief(a), "kind": a.kind} for a in areas.get(i.id, [])], "sampleNo": samples.get(i.incident_no),
                    "wards": [{"wardNumber": wards[w]["wardNumber"], "wardName": wards[w]["wardName"]} for w in ward_ids if w in wards],
                    "latitude": i.latitude, "longitude": i.longitude, "status": i.status, "startedAt": i.started_at, "etaAt": i.eta_at, "restoredAt": i.restored_at,
                    "minutes": max(0, int((end - i.started_at).total_seconds() // 60)), "etaPassed": i.status == "OPEN" and now > i.eta_at, "cause": i.cause,
                    "closingNote": i.closing_note, "photoRef": i.photo_ref, "raisedBy": i.raised_by, "closedBy": i.closed_by, "calls": sum(n.values()),
                    "openCalls": sum(v for k, v in n.items() if k != "CLOSED")})
    return out


async def area_notices(db: AsyncSession, tenant_id: str, ward_id: Optional[str], codes: Optional[Set[str]] = None, conn_id: Optional[str] = None) -> List[Dict]:
    """The open incidents and the shutdowns of now and tomorrow, as people outside Water see them: what, where, and when it should be over (I-08)."""
    rows = [i for i in await covering(db, tenant_id, ward_id, conn_id=conn_id) if codes is None or codes & set(_codes(i))]
    out = [{"module": "WTR", "ref": d["incidentNo"], "kindEn": d["callNameEn"], "kindTe": d["callNameTe"], "title": d["title"], "wards": d["wards"],
            "startedAt": d["startedAt"], "etaAt": d["etaAt"], "etaPassed": d["etaPassed"]} for d in await _describe(db, tenant_id, rows)]
    if codes is None or codes & {"NO_SUPPLY", "LOW_PRESSURE"}:
        now, (wards, _) = utcnow(), await ward_maps(db, tenant_id)
        here = await area_ids_at(db, tenant_id, conn_id) if conn_id else []
        for s in (await db.execute(select(WaterShutdown).where(WaterShutdown.tenant_id == tenant_id, WaterShutdown.status == "PLANNED",
                                                               WaterShutdown.starts_at <= now + datetime.timedelta(hours=24)).order_by(WaterShutdown.starts_at))).scalars().all():
            ids = loads(s.ward_ids_json, [])
            if (ward_id and ward_id not in ids) or (here and not set(here) & set(loads(s.area_ids_json, []))):
                continue
            out.append({"module": "WTR", "ref": s.shutdown_no, "kindEn": "Planned shutdown", "kindTe": "ముందస్తు నీటి నిలుపుదల", "title": s.reason,
                        "wards": [{"wardNumber": wards[w]["wardNumber"], "wardName": wards[w]["wardName"]} for w in ids if w in wards],
                        "startedAt": s.starts_at, "etaAt": s.ends_at, "etaPassed": now > s.ends_at})
    return out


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
    """Wards, or DMAs, where several open calls of one kind came in close together: most likely one problem."""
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
    known = {a.id: a for a in (await areas_of(db, ctx.tenant_id)).values() if a.kind == "DMA"}
    dmas: Dict[Any, Optional[Dict]] = {}
    for key, found in groups.items():  # all in one DMA: the incident is raised for it alone
        at = [set(await area_ids_at(db, ctx.tenant_id, c.connection_id, c.longitude, c.latitude)) & set(known) for c in found]
        same = set.intersection(*at)
        dmas[key] = area_brief(known[same.pop()]) if same else None
    out = [{"dma": dmas[(w, code)], "wardId": w, "wardNumber": wards.get(w, {}).get("wardNumber"), "wardName": wards.get(w, {}).get("wardName"), "callCode": code, "callNameEn": types[code].name_en,
            "callNameTe": types[code].name_te, "calls": len(found), "firstAt": found[0].created_at, "complaintNos": [c.complaint_no for c in found]}
           for (w, code), found in groups.items() if len(found) >= int(rule.get("calls", 3))]
    return sorted(out, key=lambda g: -g["calls"])


@router.post("", status_code=201)
async def raise_incident(payload: IncidentIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("incident.manage")
    kind: Optional[WaterCallType] = (await call_types(db, ctx.tenant_id)).get(payload.call_code.upper())
    if kind is None or not kind.is_active:
        raise bad_request("Choose what has happened from the list.")
    areas = await chosen_areas(db, ctx, payload.area_ids)
    if not areas and not payload.ward_ids:
        raise bad_request("Choose the DMAs or the wards it is in.")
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
    i, told, joined = await open_incident(db, ctx, kind=kind, title=payload.title, areas=areas, wards=wards, eta=eta, started=started, lat=payload.latitude,
                                          lng=payload.longitude, note=payload.note, complaint_nos=payload.complaint_nos)
    await db.commit()
    return {"message": f"{told} people told, {joined} calls joined", "incidentNo": i.incident_no, "told": told, "joined": joined}


async def open_incident(db: AsyncSession, ctx: WaterContext, *, kind: WaterCallType, title: str, areas: List[WaterArea], wards: Iterable[str], eta: datetime.datetime,
                        started: Optional[datetime.datetime] = None, lat: Optional[float] = None, lng: Optional[float] = None, note: Optional[str] = None,
                        complaint_nos: Iterable[str] = ()) -> Tuple[WaterIncident, int, int]:
    """Opens the incident, brings the waiting calls into it and tells everybody there. Does not commit."""
    now = utcnow()
    started, wards = started or now, set(wards) if not areas else set(wards_of(areas))
    i = WaterIncident(tenant_id=ctx.tenant_id, incident_no=await new_doc_no(db, ctx.tenant_id, "INC", "incident"), call_code=kind.code, call_codes_json=kind.brings_json,
                      title=" ".join(title.split())[:200], ward_ids_json=dumps(sorted(wards)), latitude=lat, longitude=lng, status="OPEN",
                      started_at=started, eta_at=eta, raised_by=ctx.username, raised_at=now)
    db.add(i)
    await db.flush()
    for a in areas:
        db.add(WaterIncidentArea(tenant_id=ctx.tenant_id, incident_id=i.id, area_id=a.id))
    await db.flush()
    chosen = {n.strip().upper() for n in complaint_nos}
    waiting = (await db.execute(select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(
        WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.status != "CLOSED", WaterCall.incident_id.is_(None),
        or_(WaterComplaint.ward_id.in_(wards), WaterComplaint.complaint_no.in_(chosen))))).all()
    joined = [(c, k) for c, k in waiting if c.complaint_no in chosen or (k.call_code in _codes(i) and c.created_at >= started - datetime.timedelta(hours=24))]
    if areas:
        ids = {a.id for a in areas}
        joined = [(c, k) for c, k in joined if c.complaint_no in chosen or ids & set(await area_ids_at(db, ctx.tenant_id, c.connection_id, c.longitude, c.latitude, c.ward_id))]
    for c, k in joined:
        await _join(db, ctx, i, c, k)
    note = (note or "").strip()
    told = await _tell_area(db, i, "RAISED", f"GWMC Water: {i.title} ({i.incident_no}). Expected to be fixed by {when_text(eta)}. {note}".strip(),
                            f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {i.title} ({i.incident_no}). {when_text(eta)} లోపు సరిచేస్తాం.")
    db.add(WaterIncidentUpdate(tenant_id=ctx.tenant_id, incident_id=i.id, kind="RAISED", note=note or None, eta_at=eta, told=told, by=ctx.username))
    audit(db, ctx, "INCIDENT_RAISED", "incident", i.id, None, {"incidentNo": i.incident_no, "calls": len(joined), "told": told})
    return i, told, len(joined)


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
    from .quality import unsafe_points
    unsafe = await unsafe_points(db, i)
    if unsafe:
        raise bad_request(f"Take a fresh sample at {', '.join(unsafe)} first: the last one failed. People can be told the water is safe only after one passes.")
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
