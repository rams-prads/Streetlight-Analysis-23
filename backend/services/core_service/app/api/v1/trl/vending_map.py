"""
Vending zones and spots on the City Map (GIS phase G4, docs/TRL_GIS_PLAN.md).

- GET  /vending/map/zones                    each zone, whether it has an outline and how many of its spots are placed
- PUT  /vending/map/zones/{code}/shape       the zone's outline, drawn on the map
- PUT  /vending/map/zones/{code}/spots       lays the zone's spots out evenly along a line drawn on the map
- PUT  /vending/map/zones/{code}/spots/{no}  moves one spot
- PUT  /vending/map/units/{licenceNo}        where a food truck or night market stands
- POST /vending/map/import                   outlines and spots from the city's survey (GeoJSON)
- GET  /vending/here                         what applies at a point, and for a vendor whether it is their zone

The licensing officer, secretary of the Town Vending Committee, draws and imports (vending.manage); officers and inspectors in
the street ask what applies (vending.view). The zones themselves, their kind and number of spots, change only by the
committee's recorded decisions (vending.py).
"""
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, not_found, page, paginate, utcnow
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlMobileUnit, TrlSpotPlace, TrlVendZone, TrlZoneShape
from app.schemas.trl import SpotLineIn, VendPointIn, ZoneImportIn, ZoneShapeIn

from . import places, vend_geo
from .common import TrlContext, audit, get_setting, trl_context
from .vending import _vendor, _zone

router = APIRouter()


async def _slack(db: AsyncSession, tenant_id: str) -> float:
    return float((await get_setting(db, tenant_id, "map")).get("spotSlackM") or 15)


async def _check_in_city(db: AsyncSession, tenant_id: str, points: List[List[float]]) -> None:
    for c in points:
        if len(c) < 2 or not (-180 <= c[0] <= 180 and -90 <= c[1] <= 90) or not await places._inside_city(db, tenant_id, c[0], c[1]):
            raise bad_request("That is outside the city. Draw inside the city's wards.")


async def _save_shape(db: AsyncSession, ctx: TrlContext, z: TrlVendZone, shape: dict, source: str) -> None:
    box = geo.bbox(shape)
    row = await db.scalar(select(TrlZoneShape).where(TrlZoneShape.tenant_id == ctx.tenant_id, TrlZoneShape.zone_id == z.id))
    if row is None:
        row = TrlZoneShape(tenant_id=ctx.tenant_id, zone_id=z.id)
        db.add(row)
    row.geometry_json, row.source, row.approximate = json.dumps(shape), source, False
    row.min_lng, row.min_lat, row.max_lng, row.max_lat = box
    row.set_by, row.set_at = ctx.username, utcnow()
    audit(db, ctx, "ZONE_SHAPE", "vend_zone", z.id, None, {"zone": z.code, "source": source})


async def _put_spot(db: AsyncSession, ctx: TrlContext, z: TrlVendZone, number: int, lng: float, lat: float, source: str) -> None:
    row = await db.scalar(select(TrlSpotPlace).where(TrlSpotPlace.zone_id == z.id, TrlSpotPlace.spot_no == number))
    if row is None:
        row = TrlSpotPlace(tenant_id=ctx.tenant_id, zone_id=z.id, spot_no=number)
        db.add(row)
    row.latitude, row.longitude, row.source = lat, lng, source
    row.set_by, row.set_at = ctx.username, utcnow()


async def _inside_zone(db: AsyncSession, tenant_id: str, z: TrlVendZone, points: List[List[float]], what: str) -> None:
    """Spots lie in their zone, give or take a few metres. A sample outline is not the zone's, so it holds nothing to account."""
    outline = (await vend_geo.shapes(db, tenant_id)).get(z.id)
    if outline is None or outline[0].approximate:
        await _check_in_city(db, tenant_id, points)
        return
    slack = await _slack(db, tenant_id)
    if any(geo.distance_to_m(outline[1], c[0], c[1]) > slack for c in points):
        raise bad_request(f"{what} must lie inside {z.name}. Draw the zone again if its outline is wrong.")


@router.get("/vending/map/zones")
async def map_zones(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                    ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Each zone with its outline, if it has one, and how many of its spots have a place on the map."""
    ctx.require("vending.view")
    stmt = select(TrlVendZone).where(TrlVendZone.tenant_id == ctx.tenant_id, TrlVendZone.is_active.is_(True))
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlVendZone.name.ilike(q), TrlVendZone.code.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(TrlVendZone.code), skip, limit)
    outlines = await vend_geo.shapes(db, ctx.tenant_id)
    taken = await vend_geo.held(db, ctx.tenant_id)
    placed = dict((await db.execute(select(TrlSpotPlace.zone_id, func.count(TrlSpotPlace.id)).where(TrlSpotPlace.tenant_id == ctx.tenant_id)
                                    .group_by(TrlSpotPlace.zone_id))).all())
    items = []
    for (z,) in rows:
        row, shape = outlines.get(z.id, (None, None))
        items.append({"code": z.code, "name": z.name, "kind": z.kind, "kindText": vend_geo.KIND_TEXT[z.kind], "spots": z.spots,
                      "held": taken.get(z.id, 0), "placed": min(placed.get(z.id, 0), z.spots),
                      "shape": {"source": row.source, "approximate": row.approximate, "bbox": [row.min_lng, row.min_lat, row.max_lng, row.max_lat]}
                      if row else None})
    return page(items, total, skip, limit)


@router.put("/vending/map/zones/{code}/shape")
async def draw_zone(code: str, payload: ZoneShapeIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The zone's outline as the committee set it, drawn on the map: it replaces any outline the zone had."""
    ctx.require("vending.manage")
    z = await _zone(db, ctx.tenant_id, code, lock=True)
    await _check_in_city(db, ctx.tenant_id, payload.ring)
    shape = {"type": "Polygon", "coordinates": [[[c[0], c[1]] for c in payload.ring] + [[payload.ring[0][0], payload.ring[0][1]]]]}
    if not geo.valid_polygon(shape):
        raise bad_request("Mark at least three corners.")
    await _save_shape(db, ctx, z, shape, "DRAWN")
    await db.commit()
    return {"message": f"The outline of {z.name} is saved."}


@router.put("/vending/map/zones/{code}/spots")
async def lay_out_spots(code: str, payload: SpotLineIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Places the zone's spots, 1 to its number of spots, evenly along a line drawn on the map such as the edge of a footpath."""
    ctx.require("vending.manage")
    z = await _zone(db, ctx.tenant_id, code, lock=True)
    if z.kind == "NONE" or z.spots == 0:
        raise bad_request("No vending is allowed here, so it has no spots.")
    await _inside_zone(db, ctx.tenant_id, z, payload.line, "The line of spots")
    length = sum(geo.distance_m((a[0], a[1]), (b[0], b[1])) for a, b in zip(payload.line, payload.line[1:]))
    if length < z.spots:
        raise bad_request(f"The line is {int(length)} m, too short for {z.spots} spots. Draw at least {z.spots} m.")
    await db.execute(delete(TrlSpotPlace).where(TrlSpotPlace.zone_id == z.id))
    for n in range(1, z.spots + 1):
        lng, lat = geo.along(payload.line, (n - 0.5) / z.spots)
        db.add(TrlSpotPlace(tenant_id=ctx.tenant_id, zone_id=z.id, spot_no=n, latitude=round(lat, 7), longitude=round(lng, 7), source="DRAWN",
                            set_by=ctx.username, set_at=utcnow()))
    audit(db, ctx, "SPOTS_LAID", "vend_zone", z.id, None, {"zone": z.code, "spots": z.spots, "metres": int(length)})
    await db.commit()
    return {"message": f"{z.spots} spots of {z.name} are placed, one every {length / z.spots:.1f} m."}


@router.put("/vending/map/zones/{code}/spots/{number}")
async def move_spot(code: str, number: int, payload: VendPointIn, ctx: TrlContext = Depends(trl_context),
                    db: AsyncSession = Depends(get_write_db)):
    ctx.require("vending.manage")
    z = await _zone(db, ctx.tenant_id, code, lock=True)
    if not 1 <= number <= z.spots:
        raise bad_request(f"{z.name} has spots 1 to {z.spots}.")
    await _inside_zone(db, ctx.tenant_id, z, [[payload.longitude, payload.latitude]], "The spot")
    await _put_spot(db, ctx, z, number, payload.longitude, payload.latitude, "DRAWN")
    audit(db, ctx, "SPOT_MOVED", "vend_zone", z.id, None, {"zone": z.code, "spot": number})
    await db.commit()
    return {"message": f"Spot {number} of {z.name} is moved."}


@router.put("/vending/map/units/{licence_no}")
async def place_unit(licence_no: str, payload: VendPointIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Where a food truck or night market is licensed to stand."""
    ctx.require("vending.manage")
    u = await db.scalar(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == ctx.tenant_id,
                                                    func.upper(TrlMobileUnit.licence_no) == licence_no.strip().upper()))
    if u is None:
        raise not_found(f"No food truck or market holds {licence_no}.")
    await _check_in_city(db, ctx.tenant_id, [[payload.longitude, payload.latitude]])
    await places.save_place(db, ctx, "VEND_UNIT", u.id, u.licence_no, payload.latitude, payload.longitude, "OFFICER_PIN", None)
    await db.commit()
    return {"message": f"{u.name} is placed on the map."}


@router.post("/vending/map/import")
async def import_zones(payload: ZoneImportIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    GeoJSON features from the city's survey. A polygon is a zone's outline and a point a spot; both name the zone in the
    property `code`, and a point its spot in `spot`. Features that name no zone of this city are listed, and the rest loaded.
    """
    ctx.require("vending.manage")
    by_code = {z.code.upper(): z for z in (await vend_geo.zones(db, ctx.tenant_id)).values()}
    outlines = spots = 0
    skipped: List[str] = []
    for i, f in enumerate(payload.features, start=1):
        props, shape = (f.get("properties") or {}), (f.get("geometry") or {})
        z = by_code.get(str(props.get("code") or "").strip().upper())
        if z is None:
            skipped.append(f"Feature {i}: no zone with code {props.get('code')!r}.")
            continue
        if shape.get("type") in ("Polygon", "MultiPolygon") and geo.valid_polygon(shape):
            box = geo.bbox(shape)
            await _check_in_city(db, ctx.tenant_id, [[box[0], box[1]], [box[2], box[3]]])
            await _save_shape(db, ctx, z, {"type": shape["type"], "coordinates": shape["coordinates"]}, "IMPORTED")
            outlines += 1
        elif shape.get("type") == "Point" and str(props.get("spot") or "").isdigit() and 1 <= int(props["spot"]) <= z.spots:
            c = shape.get("coordinates") or []
            await _check_in_city(db, ctx.tenant_id, [c])
            await _put_spot(db, ctx, z, int(props["spot"]), c[0], c[1], "IMPORTED")
            spots += 1
        else:
            skipped.append(f"Feature {i}: neither an outline of {z.code} nor one of its spots 1 to {z.spots}.")
        await db.flush()
    if not outlines and not spots:
        raise bad_request("Nothing could be loaded. " + " ".join(skipped[:3]))
    await db.commit()
    return {"outlines": outlines, "spots": spots, "skipped": skipped[:20],
            "message": f"Loaded {outlines} {'outline' if outlines == 1 else 'outlines'} and {spots} {'spot' if spots == 1 else 'spots'}."
                       + (f" {len(skipped)} features were left out." if skipped else "")}


@router.get("/vending/here")
async def vending_here(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180),
                       vendor: Optional[str] = Query(None, max_length=30), ctx: TrlContext = Depends(trl_context),
                       db: AsyncSession = Depends(get_read_db)):
    """The zone and its rules where an officer stands; with a certificate or survey number, whether it is that vendor's zone."""
    ctx.require("vending.view")
    v = await _vendor(db, ctx.tenant_id, vendor) if (vendor or "").strip() else None
    return await vend_geo.here(db, ctx.tenant_id, lng, lat, v)
