"""
The water network (SRS WTR-FR-001 and 034): pressure zones and DMAs, what stands on the pipes, and where each connection sits.

A connection's DMA is worked out from its place on the map; when the city has no outline for a DMA, from its ward if only one DMA
covers it. Staff can set it by hand, and that is kept. A bulk connection can be put against its building.

Hydrants are kept here and published to Fire NOC for the fire-risk map (I-39): see fire_hydrants().
"""
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.models import Ward
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterConnection
from app.db.water_network_models import WaterArea, WaterAsset, WaterConnectionPlace
from app.schemas.water_network import AreaIn, AssetImport, AssetIn, AssetStatusIn, PlaceIn
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, conflict, dumps, load_connection, loads, next_number, not_found, page, paginate, today, ward_maps,
    water_context,
)

router = APIRouter(route_class=WaterAPIRoute, prefix="/network")

#: what can stand on the network: (English, Telugu, the letters its number starts with)
KINDS: Dict[str, Tuple[str, str, str]] = {
    "PIPE": ("Pipe", "పైపు", "P"), "VALVE": ("Valve", "వాల్వ్", "V"), "BULK_METER": ("Bulk meter", "బల్క్ మీటర్", "BM"),
    "SAMPLING_POINT": ("Sampling point", "నమూనా కేంద్రం", "SP"), "HYDRANT": ("Fire hydrant", "అగ్నిమాపక హైడ్రాంట్", "H"),
    "RESERVOIR": ("Reservoir", "రిజర్వాయర్", "R"), "FILLING_POINT": ("Tanker filling point", "ట్యాంకర్ నింపే కేంద్రం", "F"),
    "PLANT": ("Treatment plant", "శుద్ధి కేంద్రం", "TP"), "SEWER_LINE": ("Sewer line", "మురుగు లైను", "SL"), "MANHOLE": ("Manhole", "మ్యాన్‌హోల్", "MH"),
}
LINES = ("PIPE", "SEWER_LINE")  # drawn as a line, not a point
SAME_HYDRANT_M = 30.0


# ------------------------------------------------------------------------------------------------
# Which area a place is in
# ------------------------------------------------------------------------------------------------

async def areas_of(db: AsyncSession, tenant_id: str, active: bool = True) -> Dict[str, WaterArea]:
    stmt = select(WaterArea).where(WaterArea.tenant_id == tenant_id)
    if active:
        stmt = stmt.where(WaterArea.is_active.is_(True))
    return {a.id: a for a in (await db.execute(stmt.order_by(WaterArea.kind.desc(), WaterArea.code))).scalars().all()}


def _find(areas: Iterable[WaterArea], lng: Optional[float], lat: Optional[float], ward_id: Optional[str]) -> Tuple[Optional[WaterArea], str]:
    areas = list(areas)
    if lng is not None and lat is not None:
        for a in areas:
            if a.boundary and geo.contains(a.boundary, lng, lat):
                return a, "MAP"
    # an area with an outline has said where it is; the ward decides only between those without one, or when the place is not known
    in_ward = [a for a in areas if ward_id and ward_id in loads(a.ward_ids_json, []) and (lng is None or not a.boundary)]
    return (in_ward[0], "WARD") if len(in_ward) == 1 else (None, "NONE")


def locate(areas: Dict[str, WaterArea], lng: Optional[float], lat: Optional[float], ward_id: Optional[str]) -> Tuple[Optional[str], Optional[str], str]:
    """(DMA, pressure zone, how it was found) of a place."""
    dma, how = _find((a for a in areas.values() if a.kind == "DMA"), lng, lat, ward_id)
    if dma and dma.parent_id in areas:
        return dma.id, dma.parent_id, how
    zone, zone_how = _find((a for a in areas.values() if a.kind == "ZONE"), lng, lat, ward_id)
    return (dma.id if dma else None), (zone.id if zone else None), how if dma else zone_how


async def place_connections(db: AsyncSession, tenant_id: str, by: str = "system", again: bool = False) -> int:
    """Puts every connection that is new or has moved on its DMA and zone; `again` when the areas themselves changed. Does not commit."""
    P, C = WaterConnectionPlace, WaterConnection
    stmt = select(C.id, C.latitude, C.longitude, C.ward_id, P).outerjoin(P, P.connection_id == C.id).where(C.tenant_id == tenant_id)
    if not again:
        stmt = stmt.where(or_(P.connection_id.is_(None), P.latitude.is_distinct_from(C.latitude), P.longitude.is_distinct_from(C.longitude),
                              P.ward_id.is_distinct_from(C.ward_id)))
    rows = (await db.execute(stmt)).all()
    if not rows:
        return 0
    areas, changed = await areas_of(db, tenant_id), 0
    for conn_id, lat, lng, ward_id, place in rows:
        if place is None:
            place = WaterConnectionPlace(connection_id=conn_id, tenant_id=tenant_id, how="NONE", serves="UNIT", updated_by=by)
            db.add(place)
        place.latitude, place.longitude, place.ward_id = lat, lng, ward_id
        if place.how == "STAFF" and place.dma_id in areas:
            zone_id = areas[place.dma_id].parent_id
            changed += place.zone_id != zone_id
            place.zone_id = zone_id
            continue
        dma_id, zone_id, how = locate(areas, lng, lat, ward_id)
        if (place.dma_id, place.zone_id, place.how) != (dma_id, zone_id, how):
            place.dma_id, place.zone_id, place.how, place.updated_by = dma_id, zone_id, how, by
            changed += 1
    await db.flush()
    return changed


async def places_of(db: AsyncSession, tenant_id: str, connection_ids: Iterable[str]) -> Dict[str, WaterConnectionPlace]:
    wanted, out = list(connection_ids), {}
    for start in range(0, len(wanted), 500):
        rows = (await db.execute(select(WaterConnectionPlace).where(WaterConnectionPlace.tenant_id == tenant_id,
                                                                    WaterConnectionPlace.connection_id.in_(wanted[start:start + 500])))).scalars().all()
        out.update({p.connection_id: p for p in rows})
    return out


def area_brief(a: Optional[WaterArea]) -> Optional[Dict[str, Any]]:
    return {"id": a.id, "code": a.code, "name": a.name} if a else None


async def place_dict(db: AsyncSession, conn: WaterConnection) -> Dict[str, Any]:
    """Where a connection sits on the network, for its own page."""
    place = await db.get(WaterConnectionPlace, conn.id)
    areas = await areas_of(db, conn.tenant_id, active=False)
    units = 0
    if place and place.serves == "BUILDING" and place.building_name:
        units = await db.scalar(select(func.count(PtxProperty.id)).where(PtxProperty.tenant_id == conn.tenant_id, PtxProperty.status == "ACTIVE",
                                                                         PtxProperty.complex_name == place.building_name)) or 0
    return {"dma": area_brief(areas.get(place.dma_id or "")) if place else None, "pressureZone": area_brief(areas.get(place.zone_id or "")) if place else None,
            "how": place.how if place else "NONE", "serves": place.serves if place else "UNIT", "buildingName": place.building_name if place else None,
            "unitsInBuilding": units}


async def load_area(db: AsyncSession, ctx: WaterContext, area_id: Optional[str]) -> WaterArea:
    a = await db.scalar(select(WaterArea).where(WaterArea.id == (area_id or ""), WaterArea.tenant_id == ctx.tenant_id))
    if a is None:
        raise bad_request("Choose the area from the list.")
    return a


async def chosen_areas(db: AsyncSession, ctx: WaterContext, area_ids: List[str]) -> List[WaterArea]:
    known = await areas_of(db, ctx.tenant_id)
    if set(area_ids) - set(known):
        raise bad_request("Choose the areas from the list.")
    found = [known[i] for i in dict.fromkeys(area_ids)]
    for a in found:
        for w in loads(a.ward_ids_json, []):
            ctx.ensure_scope(w)
    return found


def wards_of(areas: Iterable[WaterArea]) -> List[str]:
    return sorted({w for a in areas for w in loads(a.ward_ids_json, [])})


def on_areas(areas: Iterable[WaterArea]):
    """SQL condition on wtr_connection_places: the connections of these areas."""
    ids = [a.id for a in areas] or ["__none__"]
    return or_(WaterConnectionPlace.dma_id.in_(ids), WaterConnectionPlace.zone_id.in_(ids))


async def people_in(db: AsyncSession, tenant_id: str, areas: List[WaterArea], ward_ids: Iterable[str], except_dmas: Iterable[str] = ()) -> Dict[str, Optional[str]]:
    """mobile -> connection of everybody served there: the areas' connections, and those of their wards that are on no area yet. By ward alone
    when no area is given, and without the DMAs left out. One per mobile."""
    C, P = WaterConnection, WaterConnectionPlace
    wards = list(ward_ids) or ["__none__"]
    where = or_(on_areas(areas), and_(P.dma_id.is_(None), P.zone_id.is_(None), C.ward_id.in_(wards))) if areas else C.ward_id.in_(wards)
    out: Dict[str, Optional[str]] = {}
    for mobile, conn_id in (await db.execute(select(C.mobile_number, C.id).outerjoin(P, P.connection_id == C.id).where(
            C.tenant_id == tenant_id, C.status != "CLOSED", C.mobile_number.is_not(None), where, or_(P.dma_id.is_(None), P.dma_id.not_in(list(except_dmas) or ["__none__"]))))).all():
        out.setdefault(mobile, conn_id)
    return out


async def area_ids_at(db: AsyncSession, tenant_id: str, conn_id: Optional[str] = None, lng: Optional[float] = None, lat: Optional[float] = None,
                      ward_id: Optional[str] = None) -> List[str]:
    """[DMA, pressure zone] of a connection or a place; empty when it is not known."""
    if conn_id:
        place = await db.get(WaterConnectionPlace, conn_id)
        if place and (place.dma_id or place.zone_id):
            return [x for x in (place.dma_id, place.zone_id) if x]
    dma, zone, _ = locate(await areas_of(db, tenant_id), lng, lat, ward_id)
    return [x for x in (dma, zone) if x]


def names(areas: Iterable[WaterArea]) -> str:
    return ", ".join(a.name for a in areas)


# ------------------------------------------------------------------------------------------------
# Areas
# ------------------------------------------------------------------------------------------------

async def area_dicts(db: AsyncSession, tenant_id: str, rows: List[WaterArea], outline: bool = False) -> List[Dict[str, Any]]:
    wards, _ = await ward_maps(db, tenant_id)
    everything = await areas_of(db, tenant_id, active=False)
    P, C = WaterConnectionPlace, WaterConnection
    live = and_(P.tenant_id == tenant_id, C.status != "CLOSED")
    counts: Dict[str, List[int]] = {}
    for column in (P.dma_id, P.zone_id):
        for area_id, metered, n in (await db.execute(select(column, C.is_metered, func.count()).join(C, C.id == P.connection_id)
                                                     .where(live, column.is_not(None)).group_by(column, C.is_metered))).all():
            row = counts.setdefault(area_id, [0, 0])
            row[0] += n
            row[1] += n if metered else 0
    meters: Dict[str, int] = {}
    for area_id, n in (await db.execute(select(WaterAsset.into_area_id, func.count()).where(
            WaterAsset.tenant_id == tenant_id, WaterAsset.kind == "BULK_METER", WaterAsset.status != "RETIRED", WaterAsset.into_area_id.is_not(None))
            .group_by(WaterAsset.into_area_id))).all():
        meters[area_id] = n
    out = []
    for a in rows:
        ids = loads(a.ward_ids_json, [])
        total, metered = counts.get(a.id, [0, 0])
        item = {"id": a.id, "kind": a.kind, "code": a.code, "name": a.name, "parent": area_brief(everything.get(a.parent_id or "")), "wardIds": ids,
                "wards": [{"wardNumber": wards[w]["wardNumber"], "wardName": wards[w]["wardName"]} for w in ids if w in wards],
                "hasOutline": bool(a.boundary), "isApproximate": a.is_approximate, "isActive": a.is_active, "connections": total, "metered": metered,
                "bulkMeters": meters.get(a.id, 0), "dmas": sum(1 for x in everything.values() if x.parent_id == a.id and x.is_active)}
        if outline:
            item["boundary"] = a.boundary
        out.append(item)
    return out


@router.get("/areas")
async def list_areas(kind: Optional[str] = Query(None), active: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("network.view")
    stmt = select(WaterArea).where(WaterArea.tenant_id == ctx.tenant_id)
    if kind:
        stmt = stmt.where(WaterArea.kind == kind.upper())
    if active:
        stmt = stmt.where(WaterArea.is_active.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterArea.code.ilike(like), WaterArea.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(WaterArea.is_active.desc(), WaterArea.kind.desc(), WaterArea.code), skip, limit)
    out = page(await area_dicts(db, ctx.tenant_id, [a for (a,) in rows], outline=True), total, skip, limit)
    out["unplaced"] = await db.scalar(select(func.count()).select_from(WaterConnection).outerjoin(
        WaterConnectionPlace, WaterConnectionPlace.connection_id == WaterConnection.id).where(
        WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.status != "CLOSED", WaterConnectionPlace.dma_id.is_(None))) or 0
    return out


async def _save_area(db: AsyncSession, ctx: WaterContext, a: WaterArea, payload: AreaIn) -> None:
    code = payload.code.strip().upper()
    if await db.scalar(select(WaterArea.id).where(WaterArea.tenant_id == ctx.tenant_id, WaterArea.code == code, WaterArea.id != a.id)):
        raise conflict(f"There is already an area with the code {code}.")
    known = set((await db.execute(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.id.in_(payload.ward_ids)))).scalars().all())
    if set(payload.ward_ids) - known:
        raise bad_request("Choose the wards from the list.")
    parent = None
    if payload.parent_id:
        parent = await load_area(db, ctx, payload.parent_id)
        if payload.kind != "DMA" or parent.kind != "ZONE":
            raise bad_request("A DMA sits in a pressure zone; a pressure zone sits in nothing.")
    if payload.boundary is not None and (payload.boundary.get("type") != "Polygon" or not geo.valid_polygon(payload.boundary)):
        raise bad_request("The outline must be a closed shape with at least three corners.")
    if a.id and a.kind != payload.kind:
        raise bad_request("An area cannot change between a pressure zone and a DMA. Close it and add another.")
    if a.id and not payload.is_active and await db.scalar(select(WaterArea.id).where(WaterArea.parent_id == a.id, WaterArea.is_active.is_(True)).limit(1)):
        raise bad_request("Move its DMAs to another pressure zone first.")
    if payload.boundary != a.boundary:
        a.is_approximate = False  # drawn by a person now
    a.kind, a.code, a.name, a.parent_id = payload.kind, code, " ".join(payload.name.split()), parent.id if parent else None
    a.ward_ids_json, a.boundary, a.is_active, a.updated_by = dumps(sorted(set(payload.ward_ids))), payload.boundary, payload.is_active, ctx.username


@router.post("/areas", status_code=201)
async def add_area(payload: AreaIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("network.manage")
    a = WaterArea(tenant_id=ctx.tenant_id, is_approximate=False)
    await _save_area(db, ctx, a, payload)
    db.add(a)
    await db.flush()
    moved = await _areas_changed(db, ctx)
    audit(db, ctx, "AREA_ADDED", "area", a.id, None, payload.model_dump(exclude={"boundary"}))
    await db.commit()
    return {**(await area_dicts(db, ctx.tenant_id, [a]))[0], "moved": moved}


@router.put("/areas/{area_id}")
async def change_area(area_id: str, payload: AreaIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("network.manage")
    a = await load_area(db, ctx, area_id)
    old = {"code": a.code, "name": a.name, "wardIds": loads(a.ward_ids_json, []), "isActive": a.is_active}
    await _save_area(db, ctx, a, payload)
    await db.flush()
    moved = await _areas_changed(db, ctx)
    audit(db, ctx, "AREA_CHANGED", "area", a.id, old, payload.model_dump(exclude={"boundary"}))
    await db.commit()
    return {**(await area_dicts(db, ctx.tenant_id, [a]))[0], "moved": moved}


async def _areas_changed(db: AsyncSession, ctx: WaterContext) -> int:
    """New outlines: the connections and what stands on the network are placed again."""
    areas = await areas_of(db, ctx.tenant_id)
    for x in (await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == ctx.tenant_id))).scalars().all():
        x.dma_id, x.zone_id, _ = locate(areas, x.longitude, x.latitude, x.ward_id)
    moved = await place_connections(db, ctx.tenant_id, ctx.username, again=True)
    await _marks_again(db, ctx.tenant_id)
    return moved


async def _marks_again(db: AsyncSession, tenant_id: str) -> None:
    from .losses import replace_faults
    await replace_faults(db, tenant_id)


@router.put("/connections/{consumer_no}")
async def set_place(consumer_no: str, payload: PlaceIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The DMA set by hand (or worked out again), and the building a bulk connection serves."""
    ctx.require("connection.edit")
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    await place_connections(db, ctx.tenant_id, ctx.username)
    place = await db.get(WaterConnectionPlace, conn.id)
    old = {"dmaId": place.dma_id, "how": place.how, "serves": place.serves, "buildingName": place.building_name}
    building = " ".join((payload.building_name or "").split())
    if payload.serves == "BUILDING" and len(building) < 2:
        raise bad_request("Give the building this connection serves.")
    if payload.dma_id:
        dma = await load_area(db, ctx, payload.dma_id)
        if dma.kind != "DMA" or not dma.is_active:
            raise bad_request("Choose the DMA from the list.")
        place.dma_id, place.zone_id, place.how = dma.id, dma.parent_id, "STAFF"
    else:
        place.dma_id, place.zone_id, place.how = locate(await areas_of(db, ctx.tenant_id), conn.longitude, conn.latitude, conn.ward_id)
    place.serves, place.building_name, place.updated_by = payload.serves, building if payload.serves == "BUILDING" else None, ctx.username
    audit(db, ctx, "CONNECTION_PLACED", "connection", conn.id, old, payload.model_dump())
    await db.commit()
    return await place_dict(db, conn)


@router.get("/buildings")
async def list_buildings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The apartment buildings on the property tax register, with how many units each has (I-05)."""
    ctx.require("connection.view")
    stmt = select(PtxProperty.complex_name, func.count(PtxProperty.id)).where(
        PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.status == "ACTIVE", PtxProperty.complex_name.is_not(None), PtxProperty.complex_name != "",
        ctx.ward_filter(PtxProperty.ward_id)).group_by(PtxProperty.complex_name)
    if search and search.strip():
        stmt = stmt.where(PtxProperty.complex_name.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(PtxProperty.complex_name), skip, limit)
    return page([{"name": n, "units": c} for n, c in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# What stands on the network
# ------------------------------------------------------------------------------------------------

def asset_dict(x: WaterAsset, areas: Dict[str, WaterArea], wards: Dict[str, Dict]) -> Dict[str, Any]:
    en, te, _ = KINDS[x.kind]
    ward = wards.get(x.ward_id or "", {})
    return {"assetNo": x.asset_no, "kind": x.kind, "kindEn": en, "kindTe": te, "name": x.name, "wardId": x.ward_id, "wardNumber": ward.get("wardNumber"),
            "wardName": ward.get("wardName"), "dma": area_brief(areas.get(x.dma_id or "")), "pressureZone": area_brief(areas.get(x.zone_id or "")),
            "latitude": x.latitude, "longitude": x.longitude, "line": x.line, "sizeMm": x.size_mm, "material": x.material, "laidYear": x.laid_year,
            "lengthM": round(length_m(x.line)) if x.line else None, "status": x.status, "statusNote": x.status_note, "checkedOn": x.checked_on,
            "checkedBy": x.checked_by, "intoArea": area_brief(areas.get(x.into_area_id or "")), "fromArea": area_brief(areas.get(x.from_area_id or "")),
            "sampleEveryDays": x.sample_every_days}


def length_m(line: Dict[str, Any]) -> float:
    pts = line.get("coordinates") or []
    return sum(geo.distance_m((a[0], a[1]), (b[0], b[1])) for a, b in zip(pts, pts[1:]))


def _valid_line(line: Any) -> bool:
    try:
        pts = line["coordinates"]
        return line["type"] == "LineString" and len(pts) >= 2 and all(-180 <= p[0] <= 180 and -90 <= p[1] <= 90 for p in pts)
    except (TypeError, KeyError, IndexError):
        return False


async def ward_at(db: AsyncSession, tenant_id: str, lng: Optional[float], lat: Optional[float]) -> Optional[str]:
    """The ward a point is in, by the map's ward outlines."""
    if lng is None or lat is None:
        return None
    from app.db.gis_models import GisGeometry
    shapes = (await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
        GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "WARD", GisGeometry.min_lng <= lng, GisGeometry.max_lng >= lng,
        GisGeometry.min_lat <= lat, GisGeometry.max_lat >= lat))).all()
    return next((ref for ref, shape in shapes if geo.contains(shape, lng, lat)), None)


@router.get("/kinds")
async def list_kinds(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The kinds of thing on the network, with how many there are and how many do not work."""
    ctx.require("network.view")
    counts: Dict[str, Dict[str, int]] = {}
    for kind, status, n in (await db.execute(select(WaterAsset.kind, WaterAsset.status, func.count()).where(WaterAsset.tenant_id == ctx.tenant_id)
                                             .group_by(WaterAsset.kind, WaterAsset.status))).all():
        counts.setdefault(kind, {})[status] = n
    return [{"kind": k, "nameEn": en, "nameTe": te, "count": sum(v for s, v in counts.get(k, {}).items() if s != "RETIRED"),
             "notWorking": counts.get(k, {}).get("NOT_WORKING", 0)} for k, (en, te, _) in KINDS.items()]


@router.get("/assets")
async def list_assets(kind: Optional[str] = Query(None), status: Optional[str] = Query(None), area_id: Optional[str] = Query(None, alias="areaId"),
                      search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("network.view")
    X = WaterAsset
    stmt = select(X).where(X.tenant_id == ctx.tenant_id)
    stmt = stmt.where(X.kind == kind.upper()) if kind else stmt
    stmt = stmt.where(X.status == status.upper()) if status else stmt.where(X.status != "RETIRED")
    if area_id:
        stmt = stmt.where(or_(X.dma_id == area_id, X.zone_id == area_id, X.into_area_id == area_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(X.asset_no.ilike(like), X.name.ilike(like), X.material.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((X.status == "NOT_WORKING").desc(), X.kind, X.asset_no), skip, limit)
    areas, (wards, _) = await areas_of(db, ctx.tenant_id, active=False), await ward_maps(db, ctx.tenant_id)
    return page([asset_dict(x, areas, wards) for (x,) in rows], total, skip, limit)


async def load_asset(db: AsyncSession, ctx: WaterContext, asset_no: str, kind: Optional[str] = None) -> WaterAsset:
    x = await db.scalar(select(WaterAsset).where(WaterAsset.tenant_id == ctx.tenant_id, WaterAsset.asset_no == asset_no.strip().upper()))
    if x is None or (kind and x.kind != kind):
        raise not_found(f"{KINDS[kind][0] if kind else 'Item'} {asset_no} not found on the network.")
    return x


async def _new_asset_no(db: AsyncSession, tenant_id: str, kind: str) -> str:
    while True:
        no = f"{KINDS[kind][2]}-{await next_number(db, tenant_id, f'asset:{kind}'):04d}"
        if not await db.scalar(select(WaterAsset.id).where(WaterAsset.tenant_id == tenant_id, WaterAsset.asset_no == no)):
            return no


async def _save_asset(db: AsyncSession, ctx: WaterContext, x: WaterAsset, payload: AssetIn, areas: Dict[str, WaterArea]) -> None:
    line = payload.line if payload.kind in LINES else None
    if payload.kind in LINES:
        if not _valid_line(line):
            raise bad_request("Draw the line on the map: at least its two ends.")
        lng, lat = geo.along(line["coordinates"], 0.5)
    else:
        lng, lat = payload.longitude, payload.latitude
        if lng is None or lat is None:
            raise bad_request("Mark the place on the map.")
    ward_id = payload.ward_id or await ward_at(db, ctx.tenant_id, lng, lat)
    if payload.ward_id and not await db.scalar(select(Ward.id).where(Ward.id == payload.ward_id, Ward.tenant_id == ctx.tenant_id)):
        raise bad_request("Choose the ward from the list.")
    into, frm = payload.into_area_id, payload.from_area_id
    if payload.kind == "BULK_METER":
        if not into or {a for a in (into, frm) if a} - set(areas):
            raise bad_request("Choose the area the meter's water goes into.")
        if into == frm:
            raise bad_request("The water cannot leave and enter the same area.")
    x.kind, x.name, x.ward_id, x.latitude, x.longitude, x.line = payload.kind, " ".join(payload.name.split()), ward_id, lat, lng, line
    x.size_mm, x.material, x.laid_year = payload.size_mm, (payload.material or "").strip() or None, payload.laid_year
    x.into_area_id, x.from_area_id = (into, frm or None) if payload.kind == "BULK_METER" else (None, None)
    x.sample_every_days = payload.sample_every_days if payload.kind == "SAMPLING_POINT" else None
    x.dma_id, x.zone_id, _ = locate(areas, lng, lat, ward_id)


async def _one(db: AsyncSession, x: WaterAsset) -> Dict[str, Any]:
    return asset_dict(x, await areas_of(db, x.tenant_id, active=False), (await ward_maps(db, x.tenant_id))[0])


@router.post("/assets", status_code=201)
async def add_asset(payload: AssetIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("network.manage")
    no = (payload.asset_no or "").strip().upper()
    if no and await db.scalar(select(WaterAsset.id).where(WaterAsset.tenant_id == ctx.tenant_id, WaterAsset.asset_no == no)):
        raise conflict(f"{no} is already on the network.")
    x = WaterAsset(tenant_id=ctx.tenant_id, status="WORKING", created_by=ctx.username)
    await _save_asset(db, ctx, x, payload, await areas_of(db, ctx.tenant_id))
    x.asset_no = no or await _new_asset_no(db, ctx.tenant_id, x.kind)
    db.add(x)
    await db.flush()
    if x.kind in LINES:
        await _marks_again(db, ctx.tenant_id)
    audit(db, ctx, "ASSET_ADDED", "asset", x.id, None, {"assetNo": x.asset_no, "kind": x.kind, "name": x.name})
    await db.commit()
    return await _one(db, x)


@router.put("/assets/{asset_no}")
async def change_asset(asset_no: str, payload: AssetIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("network.manage")
    x = await load_asset(db, ctx, asset_no)
    if x.kind != payload.kind:
        raise bad_request("What it is cannot be changed. Retire it and add another.")
    old = {"name": x.name, "latitude": x.latitude, "longitude": x.longitude, "sizeMm": x.size_mm}
    await _save_asset(db, ctx, x, payload, await areas_of(db, ctx.tenant_id))
    if x.kind in LINES:
        await db.flush()
        await _marks_again(db, ctx.tenant_id)
    audit(db, ctx, "ASSET_CHANGED", "asset", x.id, old, payload.model_dump(exclude={"line"}))
    await db.commit()
    return await _one(db, x)


@router.post("/assets/{asset_no}/status")
async def check_asset(asset_no: str, payload: AssetStatusIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The crew's check: it works, or it does not and why. Fire NOC's map shows a hydrant's state from here."""
    ctx.require("network.manage" if payload.status == "RETIRED" else "network.check")
    x = await load_asset(db, ctx, asset_no)
    if x.ward_id:
        ctx.ensure_scope(x.ward_id)
    note = (payload.note or "").strip()
    if payload.status != "WORKING" and len(note) < 5:
        raise bad_request("Say what is wrong (5 letters or more).")
    old = {"status": x.status, "note": x.status_note}
    x.status, x.status_note, x.checked_on, x.checked_by = payload.status, note or None, today(), ctx.username
    audit(db, ctx, "ASSET_CHECKED", "asset", x.id, old, payload.model_dump())
    await db.commit()
    return await _one(db, x)


@router.post("/import")
async def import_assets(payload: AssetImport, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Loads the city's network file. A number already here is updated; what cannot be read is reported, not guessed."""
    ctx.require("network.manage")
    areas = await areas_of(db, ctx.tenant_id)
    have = {x.asset_no: x for x in (await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == ctx.tenant_id))).scalars().all()}
    added = updated = 0
    problems: List[Dict[str, Any]] = []
    by_code = {a.code: a.id for a in areas.values()}
    for i, f in enumerate(payload.features, 1):
        props, shape = f.get("properties") or {}, f.get("geometry") or {}
        kind, no = str(props.get("kind") or payload.kind or "").upper(), str(props.get("assetNo") or "").strip().upper()
        try:
            coords = shape.get("coordinates") or [None, None]
            body = AssetIn(kind=kind, asset_no=no or None, name=str(props.get("name") or (KINDS[kind][0] if kind in KINDS else "")), line=shape if kind in LINES else None,
                           longitude=None if kind in LINES else coords[0], latitude=None if kind in LINES else coords[1], size_mm=props.get("sizeMm"),
                           material=props.get("material"), laid_year=props.get("laidYear"), sample_every_days=props.get("sampleEveryDays"),
                           into_area_id=by_code.get(str(props.get("intoArea") or "").upper()), from_area_id=by_code.get(str(props.get("fromArea") or "").upper()))
            x = have.get(no) if no else None
            if x is not None and x.kind != kind:
                raise ValueError(f"{no} is already here as a {KINDS[x.kind][0].lower()}.")
            fresh = x or WaterAsset(tenant_id=ctx.tenant_id, status="WORKING", created_by=ctx.username)
            await _save_asset(db, ctx, fresh, body, areas)
        except Exception as e:  # noqa: BLE001 - every bad line is listed with its reason, the rest is loaded
            reason = getattr(e, "detail", None) or ("; ".join(x["msg"] for x in e.errors()) if hasattr(e, "errors") else str(e))
            problems.append({"line": i, "assetNo": no or None, "reason": str(reason)[:200]})
            continue
        if x is None:
            fresh.asset_no = no or await _new_asset_no(db, ctx.tenant_id, kind)
            db.add(fresh)
            have[fresh.asset_no] = fresh
            added += 1
        else:
            updated += 1
    if added or updated:
        await db.flush()
        await _marks_again(db, ctx.tenant_id)
    audit(db, ctx, "NETWORK_IMPORTED", "asset", None, None, {"added": added, "updated": updated, "problems": len(problems)})
    await db.commit()
    return {"added": added, "updated": updated, "problems": problems[:200], "problemCount": len(problems)}


@router.get("/map")
async def network_map(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Everything the network map draws: the areas, what stands on them, and the leaks and illegal connections still open."""
    ctx.require("network.view")
    from .losses import open_fault_points
    areas, (wards, _) = await areas_of(db, ctx.tenant_id), await ward_maps(db, ctx.tenant_id)
    assets = (await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == ctx.tenant_id, WaterAsset.status != "RETIRED").order_by(WaterAsset.asset_no))).scalars().all()
    return {"areas": await area_dicts(db, ctx.tenant_id, list(areas.values()), outline=True), "assets": [asset_dict(x, areas, wards) for x in assets],
            "faults": await open_fault_points(db, ctx.tenant_id)}


# ------------------------------------------------------------------------------------------------
# Fire hydrants for Fire NOC (I-39)
# ------------------------------------------------------------------------------------------------

async def fire_hydrants(db: AsyncSession, tenant_id: str, own: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The city's hydrants with their state and pressure zone. `own` is Fire NOC's earlier list: what Water does not have yet is
    still shown, marked as not on the water network."""
    areas = await areas_of(db, tenant_id, active=False)
    rows = (await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == tenant_id, WaterAsset.kind == "HYDRANT", WaterAsset.status != "RETIRED")
                             .order_by(WaterAsset.asset_no))).scalars().all()
    out = [{"id": x.asset_no, "name": x.name, "lat": x.latitude, "lng": x.longitude, "status": x.status, "note": x.status_note, "checkedOn": x.checked_on,
            "pressureZone": areas[x.zone_id].name if x.zone_id in areas else None, "sizeMm": x.size_mm, "source": "WTR"} for x in rows]
    here = [(h["lng"], h["lat"]) for h in out]
    for h in own or []:
        if h.get("lat") is None or h.get("lng") is None or any(geo.distance_m((h["lng"], h["lat"]), p) <= SAME_HYDRANT_M for p in here):
            continue
        out.append({**h, "status": "UNKNOWN", "note": None, "checkedOn": None, "pressureZone": None, "sizeMm": None, "source": "FNC"})
    return out
