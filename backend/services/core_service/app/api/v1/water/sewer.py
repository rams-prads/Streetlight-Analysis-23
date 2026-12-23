"""
Sewerage (SRS WTR-FR-003): areas whose sewer is in use, who has joined it and who still has to, and the sewer charge that starts for
everyone there on one day. Joining is asked for through an application (SEWER_CONNECTION in applications.py), which also collects the
connection fee and the one-time development charge by plot area. The charge itself is a line on the ordinary bill (charges.py).
"""
import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterConnection
from app.db.water_network_models import WaterConnectionPlace
from app.db.water_service_models import WaterRelated, WaterSewerScheme, WaterSewerService, WaterTemporary
from app.schemas.water_service import SchemeIn, SewerJoined
from .charges import next_period_start
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, dumps, get_setting, load_connection, loads, new_doc_no, notify, page, paginate, timeline, today,
    ward_maps, water_context,
)
from .network import areas_of, place_connections

router = APIRouter(route_class=WaterAPIRoute)


def _inside(scheme: WaterSewerScheme):
    areas, wards = loads(scheme.area_ids_json, []), loads(scheme.ward_ids_json, [])
    parts = []
    if areas:
        parts.append(WaterConnection.id.in_(select(WaterConnectionPlace.connection_id).where(
            WaterConnectionPlace.tenant_id == scheme.tenant_id, or_(WaterConnectionPlace.dma_id.in_(areas), WaterConnectionPlace.zone_id.in_(areas)))))
    if wards:
        parts.append(WaterConnection.ward_id.in_(wards))
    return or_(*parts)


async def cover(db: AsyncSession, ctx: WaterContext, scheme: WaterSewerScheme) -> int:
    """Every connection in the scheme's area that has no sewer record yet: it has to join, and pays from the scheme's day. Does not commit."""
    rows = (await db.execute(select(WaterConnection).where(
        WaterConnection.tenant_id == scheme.tenant_id, WaterConnection.status != "CLOSED", _inside(scheme),
        WaterConnection.id.not_in(select(WaterSewerService.connection_id).where(WaterSewerService.tenant_id == scheme.tenant_id)),
        WaterConnection.id.not_in(select(WaterTemporary.connection_id).where(WaterTemporary.tenant_id == scheme.tenant_id)),
        WaterConnection.id.not_in(select(WaterRelated.connection_id).where(WaterRelated.tenant_id == scheme.tenant_id, WaterRelated.kind == "UNIT")))
        .order_by(WaterConnection.consumer_no))).scalars().all()
    for c in rows:
        start = max(scheme.charge_from, c.connection_date)
        db.add(WaterSewerService(connection_id=c.id, tenant_id=c.tenant_id, state="NOT_CONNECTED", charge_from=start, scheme_id=scheme.id, told_on=today(), updated_by=ctx.username))
        await notify(db, c.tenant_id, recipient=c.mobile_number, template="SEWER_JOIN", connection_id=c.id, ref_no=scheme.scheme_no, dedupe_key=f"sewer:{scheme.id}:{c.id}",
                     message_en=f"GWMC Water: the sewer in your area is ready. Please apply to join it by {scheme.connect_by:%d-%m-%Y}. The sewer charge starts on {start:%d-%m-%Y}.",
                     message_te=f"జీడబ్ల్యూఎంసీ: మీ ప్రాంతంలో మురుగునీటి లైను సిద్ధంగా ఉంది. {scheme.connect_by:%d-%m-%Y} లోపు కనెక్షన్ కోసం దరఖాస్తు చేయండి. "
                                f"మురుగు ఛార్జీ {start:%d-%m-%Y} నుండి మొదలవుతుంది.")
    await db.flush()
    return len(rows)


async def cover_new_connections(db: AsyncSession, ctx: WaterContext) -> int:
    """Daily: connections given since a sewer was put into use there."""
    total = 0
    for scheme in (await db.execute(select(WaterSewerScheme).where(WaterSewerScheme.tenant_id == ctx.tenant_id).order_by(WaterSewerScheme.commissioned_on))).scalars().all():
        total += await cover(db, ctx, scheme)
    return total


async def sewer_rates(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    rule = await get_setting(db, tenant_id, "sewer")
    return {k: rule.get(k) for k in ("basis", "percentOfWater", "flatPerMonth", "ownSourcePerMonth", "chargeBeforeJoining", "joinWithinDays", "connectionFee", "developmentChargePerSqm")}


@router.get("/sewer/schemes")
async def list_schemes(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    S, V = WaterSewerScheme, WaterSewerService
    stmt = select(S).where(S.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(or_(S.name.ilike(f"%{search.strip()}%"), S.scheme_no.ilike(f"%{search.strip()}%")))
    rows, total = await paginate(db, stmt.order_by(S.commissioned_on.desc(), S.scheme_no.desc()), skip, limit)
    counts: Dict[str, Dict[str, int]] = {}
    for scheme_id, state, n in (await db.execute(select(V.scheme_id, V.state, func.count()).where(V.tenant_id == ctx.tenant_id, V.scheme_id.is_not(None))
                                                 .group_by(V.scheme_id, V.state))).all():
        counts.setdefault(scheme_id, {})[state] = n
    areas, (wards, _) = await areas_of(db, ctx.tenant_id, active=False), await ward_maps(db, ctx.tenant_id)
    items = []
    for (s,) in rows:
        n = counts.get(s.id, {})
        places = [f"{areas[a].code} {areas[a].name}" for a in loads(s.area_ids_json, []) if a in areas] + [f"Ward {wards[w]['wardNumber']}" for w in loads(s.ward_ids_json, []) if w in wards]
        items.append({"id": s.id, "schemeNo": s.scheme_no, "name": s.name, "places": places, "commissionedOn": s.commissioned_on, "connectBy": s.connect_by,
                      "chargeFrom": s.charge_from, "note": s.note, "joined": n.get("CONNECTED", 0), "notJoined": n.get("NOT_CONNECTED", 0), "createdBy": s.created_by})
    return page(items, total, skip, limit)


@router.post("/sewer/schemes", status_code=201)
async def commission(payload: SchemeIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The sewer of an area is in use: its connections are told to join and the charge starts for all of them on one day."""
    ctx.require("sewer.manage")
    if not payload.area_ids and not payload.ward_ids:
        raise bad_request("Choose at least one supply area or ward.")
    areas, (wards, _) = await areas_of(db, ctx.tenant_id), await ward_maps(db, ctx.tenant_id)
    if set(payload.area_ids) - set(areas) or set(payload.ward_ids) - set(wards):
        raise bad_request("Choose the areas and wards from the list.")
    for w in payload.ward_ids:
        ctx.ensure_scope(w)
    if payload.commissioned_on > today():
        raise bad_request("Enter this once the sewer is in use: the date cannot be in the future.")
    charge_from = payload.charge_from or await next_period_start(db, ctx.tenant_id)
    if charge_from < payload.commissioned_on:
        raise bad_request("The charge cannot start before the sewer is in use.")
    rule = await get_setting(db, ctx.tenant_id, "sewer")
    scheme = WaterSewerScheme(tenant_id=ctx.tenant_id, scheme_no=await new_doc_no(db, ctx.tenant_id, "WSS", "sewer_scheme"), name=payload.name.strip(),
                              area_ids_json=dumps(payload.area_ids), ward_ids_json=dumps(payload.ward_ids), commissioned_on=payload.commissioned_on, charge_from=charge_from,
                              connect_by=payload.connect_by or today() + datetime.timedelta(days=int(rule.get("joinWithinDays") or 90)), note=(payload.note or "").strip() or None,
                              created_by=ctx.username)
    if scheme.connect_by < payload.commissioned_on:
        raise bad_request("The last day to join cannot be before the sewer is in use.")
    db.add(scheme)
    await place_connections(db, ctx.tenant_id, ctx.username)
    await db.flush()
    told = await cover(db, ctx, scheme)
    audit(db, ctx, "SEWER_COMMISSIONED", "sewer_scheme", scheme.id, None, {"schemeNo": scheme.scheme_no, "connections": told})
    await db.commit()
    return {"message": f"{told} connections told to join the sewer", "schemeNo": scheme.scheme_no, "connections": told, "chargeFrom": charge_from}


@router.get("/sewer/services")
async def list_services(state: Optional[str] = Query(None), late: bool = Query(False), scheme_id: Optional[str] = Query(None, alias="schemeId"), search: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Who is joined to the sewer, who is not, and who is past the last day to join."""
    ctx.require("connection.view")
    V, C, S = WaterSewerService, WaterConnection, WaterSewerScheme
    base = select(V, C, S).join(C, C.id == V.connection_id).outerjoin(S, S.id == V.scheme_id).where(V.tenant_id == ctx.tenant_id, C.status != "CLOSED", ctx.ward_filter(C.ward_id))
    stmt = base
    if state:
        stmt = stmt.where(V.state == state.upper())
    if late:
        stmt = stmt.where(V.state == "NOT_CONNECTED", S.connect_by < today())
    if scheme_id:
        stmt = stmt.where(V.scheme_id == scheme_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.consumer_no.ilike(like), C.consumer_name.ilike(like), C.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(C.consumer_no), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    states = dict((await db.execute(select(V.state, func.count()).join(C, C.id == V.connection_id).where(
        V.tenant_id == ctx.tenant_id, C.status != "CLOSED", ctx.ward_filter(C.ward_id)).group_by(V.state))).all())
    n_late = await db.scalar(select(func.count()).select_from(V).join(C, C.id == V.connection_id).join(S, S.id == V.scheme_id).where(
        V.tenant_id == ctx.tenant_id, C.status != "CLOSED", ctx.ward_filter(C.ward_id), V.state == "NOT_CONNECTED", S.connect_by < today()))
    out = page([{**service_dict(v, s), "consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address,
                 "wardNumber": (wards.get(c.ward_id) or {}).get("wardNumber"), "categoryCode": c.category_code} for v, c, s in rows], total, skip, limit)
    return {**out, "joined": states.get("CONNECTED", 0), "notJoined": states.get("NOT_CONNECTED", 0), "late": n_late or 0, "rates": await sewer_rates(db, ctx.tenant_id)}


def service_dict(v: WaterSewerService, scheme: Optional[WaterSewerScheme] = None) -> Dict[str, Any]:
    return {"state": v.state, "kind": v.kind, "chargeFrom": v.charge_from, "connectedOn": v.connected_on, "sewerLineNo": v.sewer_line_no,
            "plotAreaSqm": float(v.plot_area_sqm) if v.plot_area_sqm is not None else None, "developmentCharge": float(v.development_charge) if v.development_charge is not None else None,
            "connectBy": scheme.connect_by if scheme and v.state == "NOT_CONNECTED" else None, "scheme": scheme.name if scheme else None,
            "late": bool(scheme and v.state == "NOT_CONNECTED" and scheme.connect_by < today())}


@router.put("/sewer/services/{consumer_no}")
async def record_joined(consumer_no: str, payload: SewerJoined, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A house that joined before the register: staff record it without an application."""
    ctx.require("sewer.manage")
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    if conn.status == "CLOSED":
        raise bad_request("This connection is permanently closed.")
    if payload.connected_on > today():
        raise bad_request("The date cannot be in the future.")
    related = await db.get(WaterRelated, conn.id)
    if related is not None and related.kind == "UNIT":
        raise bad_request("A flat uses its building's sewer. Record it on the building's connection.")
    v = await db.get(WaterSewerService, conn.id)
    old = service_dict(v) if v else None
    if v is None:
        v = WaterSewerService(connection_id=conn.id, tenant_id=conn.tenant_id, charge_from=await next_period_start(db, ctx.tenant_id))
        db.add(v)
    v.state, v.connected_on, v.updated_by = "CONNECTED", payload.connected_on, ctx.username
    v.sewer_line_no, v.plot_area_sqm = (payload.sewer_line_no or "").strip() or v.sewer_line_no, payload.plot_area_sqm or v.plot_area_sqm
    timeline(db, ctx, "connection", conn.id, "SEWER_JOINED", payload.reason)
    audit(db, ctx, "SEWER_RECORDED", "connection", conn.id, old, {"connectedOn": payload.connected_on, "reason": payload.reason})
    await db.commit()
    return {"message": f"{conn.consumer_no} is joined to the sewer. The charge is on its bills from {v.charge_from:%d-%m-%Y}."}


async def scheme_for(db: AsyncSession, conn: WaterConnection) -> Optional[WaterSewerScheme]:
    for s in (await db.execute(select(WaterSewerScheme).where(WaterSewerScheme.tenant_id == conn.tenant_id).order_by(WaterSewerScheme.commissioned_on))).scalars().all():
        if await db.scalar(select(WaterConnection.id).where(WaterConnection.id == conn.id, _inside(s))):
            return s
    return None


async def join(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, *, kind: str, line_no: Optional[str], plot_area, development_charge, application_no: str) -> WaterSewerService:
    """The house line is joined. A charge that had already begun stays as it is; otherwise it starts with the next billing period."""
    v = await db.get(WaterSewerService, conn.id)
    if v is None:
        scheme = await scheme_for(db, conn)
        v = WaterSewerService(connection_id=conn.id, tenant_id=conn.tenant_id, kind=kind, scheme_id=scheme.id if scheme else None, charge_from=await next_period_start(db, conn.tenant_id))
        db.add(v)
    v.state, v.connected_on, v.sewer_line_no, v.plot_area_sqm, v.application_no, v.updated_by = "CONNECTED", today(), line_no, plot_area, application_no, ctx.username
    if development_charge:
        v.development_charge = development_charge
    await db.flush()
    return v
