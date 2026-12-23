"""
The road each property stands on, from the city's road layer (SRS PTX-FR-035): name, width, class, corner plot, frontage and distance to
the nearest main road. What the map says never changes a bill by itself: a difference is listed, and an officer revises the properties.
An officer can overrule the map with a reason; that is kept with who and when.
"""
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.gis_models import GisFeature, GisGeometry
from app.db.ptx_models import PtxProperty
from app.db.ptx_parcel_models import PtxRoadFact
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx_parcels import RoadDerive, RoadOverride, RoadRevise
from .assess import calculate, codes, current_floors, effective_period_start, property_details, record_change
from .common import PtxAPIRoute, PtxContext, audit, bad_request, get_setting, load_property, loads, page, paginate, ptx_context, today, ward_maps
from .revise import assessment_in_force, reassess_now

router = APIRouter(route_class=PtxAPIRoute)
FT_PER_M = 3.28084


def class_for(width: Optional[float], bands: List) -> Optional[str]:
    """The road class whose least width the road reaches."""
    return next((code for least, code in bands if width is not None and width >= least), None)


async def class_bands(db: AsyncSession, tenant_id: str) -> List:
    rows = [(float(loads(c.extra_json, {}).get("minWidthFt", 0)), code) for code, c in (await codes(db, tenant_id, "ROAD_CLASS")).items()]
    return sorted(rows, reverse=True)


def _edges(shape: Optional[Dict]) -> List:
    polys = geo.polygons(shape) if shape else []
    return list(zip(polys[0][0], polys[0][0][1:])) if polys else []


def facts_at(roads: List[GisFeature], shape: Optional[Dict], lng: float, lat: float, rule: Dict) -> Optional[Dict]:
    """What the road layer says about a plot (or a point, when its outline is unknown)."""
    near_m, edges = float(rule.get("nearM") or 30), _edges(shape)
    spots = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in edges] + [(a[0], a[1]) for a, _ in edges] or [(lng, lat)]
    pad = near_m / geo.M_PER_DEG_LAT * 1.5
    box = geo.bbox(shape) if edges else (lng, lat, lng, lat)
    box = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
    beside = []
    for r in roads:
        if geo.bbox_overlaps(box, (r.min_lng, r.min_lat, r.max_lng, r.max_lat)):
            d = min(geo.line_distance_m(r.geometry, x, y) for x, y in spots)
            if d <= near_m + (r.width_ft or 0) / FT_PER_M / 2:
                beside.append((r, d))
    if not beside:
        return None
    # a surveyed road before an approximate one, then the widest or the nearest as the state's rule says
    widest = rule.get("frontRoad", "WIDEST") == "WIDEST"
    beside.sort(key=lambda x: (x[0].is_approximate, -(x[0].width_ft or 0) if widest else x[1], x[1]))
    front = beside[0][0]
    along = geo.nearest_bearing(front.geometry, lng, lat)
    second = next((r for r, _ in beside[1:] if geo.angle_between(along, geo.nearest_bearing(r.geometry, lng, lat)) >= 40), None)
    frontage = None
    facing = [e for e in edges if geo.angle_between(along, geo.nearest_bearing({"type": "LineString", "coordinates": list(e)}, lng, lat)) <= 30]
    if facing:
        a, b = min(facing, key=lambda e: geo.line_distance_m(front.geometry, (e[0][0] + e[1][0]) / 2, (e[0][1] + e[1][1]) / 2))
        frontage = round(geo.distance_m((a[0], a[1]), (b[0], b[1])) * FT_PER_M, 1)
    main = [geo.line_distance_m(r.geometry, lng, lat) for r in roads if (r.width_ft or 0) >= float(rule.get("mainRoadFt") or 60)]
    return {"road_key": front.feature_key, "road_name": front.name, "width_ft": round(front.width_ft, 1) if front.width_ft else None, "is_corner": second is not None,
            "second_road": second.name if second is not None else None, "frontage_ft": frontage, "main_road_m": round(min(main), 1) if main else None,
            "is_approximate": front.is_approximate}


async def city_roads(db: AsyncSession, tenant_id: str) -> List[GisFeature]:
    return list((await db.execute(select(GisFeature).where(GisFeature.tenant_id == tenant_id, GisFeature.layer == "ROAD"))).scalars().all())


def road_dict(f: PtxRoadFact, prop: Optional[PtxProperty] = None, ward: Optional[Dict] = None, used: Optional[PtxRoadFact] = None) -> Dict:
    return {"upin": prop.upin if prop else None, "address": prop.address if prop else None, "wardNumber": (ward or {}).get("wardNumber"), "roadName": f.road_name,
            "widthFt": f.width_ft, "roadClass": f.road_class, "corner": f.is_corner, "secondRoad": f.second_road, "frontageFt": f.frontage_ft, "mainRoadM": f.main_road_m,
            "approximate": f.is_approximate, "source": f.source, "reason": f.reason, "photo": f.photo, "state": f.state, "appliesFrom": f.applies_from,
            "recordedBy": f.recorded_by, "recordedAt": f.recorded_at, "registerClass": prop.road_class if prop else None,
            "usedWidthFt": used.width_ft if used else None, "usedCorner": used.is_corner if used else None}


async def road_of(db: AsyncSession, prop: PtxProperty) -> Dict[str, Optional[Dict]]:
    rows = {f.state: f for f in (await db.execute(select(PtxRoadFact).where(PtxRoadFact.property_id == prop.id, PtxRoadFact.state.in_(["IN_USE", "PROPOSED"])))).scalars().all()}
    return {"inUse": road_dict(rows["IN_USE"]) if "IN_USE" in rows else None, "proposed": road_dict(rows["PROPOSED"]) if "PROPOSED" in rows else None}


async def _record(db: AsyncSession, actor: str, prop: PtxProperty, facts: Dict, source: str, start, reason: Optional[str] = None, photo: Optional[str] = None) -> Optional[PtxRoadFact]:
    """Keeps new facts: in use at once when they agree with the register, otherwise proposed. None when nothing is new."""
    rows = {f.state: f for f in (await db.execute(select(PtxRoadFact).where(PtxRoadFact.property_id == prop.id, PtxRoadFact.state.in_(["IN_USE", "PROPOSED"])))).scalars().all()}
    used, waiting = rows.get("IN_USE"), rows.get("PROPOSED")
    if source == "MAP" and any(f is not None and f.source == "OFFICER" for f in (used, waiting)):
        return None  # an officer's record stands until an officer changes it
    same = lambda f: f is not None and all(getattr(f, k) == facts[k] for k in ("width_ft", "road_class", "is_corner", "road_key"))  # noqa: E731
    if source == "MAP" and (same(waiting) or (waiting is None and same(used))):
        return None
    if waiting is not None:
        waiting.state = "REPLACED"
    if source == "MAP" and same(used):
        return None  # the map is back to what is already used
    agrees = facts["road_class"] == prop.road_class and (used is None or (used.width_ft == facts["width_ft"] and used.is_corner == facts["is_corner"]))
    if agrees and used is not None:
        used.state = "REPLACED"
    f = PtxRoadFact(tenant_id=prop.tenant_id, property_id=prop.id, ward_id=prop.ward_id, source=source, reason=reason, photo=photo, recorded_by=actor,
                    state="IN_USE" if agrees else "PROPOSED", applies_from=start if agrees else None, **facts)
    db.add(f)
    return f


async def derive_roads(db: AsyncSession, actor: str, tenant_id: str, ward_ids: Optional[List[str]] = None, *, only: Optional[List[str]] = None,
                       missing: bool = False, applies_from=None) -> Dict:
    """Reads the road of every property (or of the wards, the properties, or only those with none yet) from the map."""
    roads = await city_roads(db, tenant_id)
    if not roads:
        return {"checked": 0, "noRoad": 0, "different": 0}
    rule, bands = await get_setting(db, tenant_id, "roads"), await class_bands(db, tenant_id)
    start = applies_from or await effective_period_start(db, tenant_id, today())
    stmt = select(PtxProperty, GisGeometry.geometry).outerjoin(GisGeometry, (GisGeometry.ref_id == PtxProperty.id) & (GisGeometry.kind == "PARCEL")
                                                               & (GisGeometry.tenant_id == PtxProperty.tenant_id)).where(
        PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE", PtxProperty.latitude.isnot(None), PtxProperty.location_pending.is_(False))
    if ward_ids is not None:
        stmt = stmt.where(PtxProperty.ward_id.in_(ward_ids))
    if only is not None:
        stmt = stmt.where(PtxProperty.id.in_(only))
    if missing:
        stmt = stmt.where(PtxProperty.id.notin_(select(PtxRoadFact.property_id).where(PtxRoadFact.tenant_id == tenant_id)))
    checked = none = different = 0
    for prop, shape in (await db.execute(stmt.order_by(PtxProperty.upin))).all():
        checked += 1
        facts = facts_at(roads, shape, prop.longitude, prop.latitude, rule)
        if facts is None:
            none += 1
            continue
        f = await _record(db, actor, prop, {**facts, "road_class": class_for(facts["width_ft"], bands) or prop.road_class}, "MAP", start)
        different += f is not None and f.state == "PROPOSED"
    return {"checked": checked, "noRoad": none, "different": different}


@router.get("/roads")
async def list_roads(search: Optional[str] = Query(None), different: bool = Query(False, description="only where the map and the register differ"),
                     ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("property.view")
    stmt = select(PtxRoadFact, PtxProperty).join(PtxProperty, PtxProperty.id == PtxRoadFact.property_id).where(
        PtxRoadFact.tenant_id == ctx.tenant_id, PtxProperty.status == "ACTIVE", ctx.ward_filter(PtxRoadFact.ward_id),
        PtxRoadFact.state == "PROPOSED" if different else PtxRoadFact.state.in_(["IN_USE", "PROPOSED"]))
    if ward_id:
        stmt = stmt.where(PtxRoadFact.ward_id == ward_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxRoadFact.road_name.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxRoadFact.road_name, PtxProperty.upin), skip, limit)
    used = {f.property_id: f for f in (await db.execute(select(PtxRoadFact).where(PtxRoadFact.state == "IN_USE", PtxRoadFact.property_id.in_(
        [f.property_id for f, _ in rows] or ["__none__"])))).scalars().all()}
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([road_dict(f, p, wards.get(f.ward_id), used.get(p.id) if f.state == "PROPOSED" else None) for f, p in rows], total, skip, limit)


@router.post("/roads/derive")
async def read_roads(payload: RoadDerive, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Reads the road of every property from the map again, for example after a road was widened."""
    ctx.require("road.manage")
    wards = payload.ward_ids or (list(ctx.allowed_ward_ids) if ctx.allowed_ward_ids is not None else None)
    for w in wards or []:
        ctx.ensure_scope(w)
    result = await derive_roads(db, ctx.username, ctx.tenant_id, wards)
    audit(db, ctx, "ROADS_DERIVED", "road", None, None, result)
    await db.commit()
    return result


@router.post("/roads/{upin}/override", status_code=201)
async def override_road(upin: str, payload: RoadOverride, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """What was measured on site, in place of what the map says."""
    ctx.require("road.manage")
    prop = await load_property(db, ctx, upin=upin, for_update=True)
    ctx.ensure_scope(prop.ward_id)
    if prop.status != "ACTIVE":
        raise bad_request(f"This property is {prop.status.lower()}.")
    old = await db.scalar(select(PtxRoadFact).where(PtxRoadFact.property_id == prop.id, PtxRoadFact.state.in_(["IN_USE", "PROPOSED"])).order_by(PtxRoadFact.recorded_at.desc()).limit(1))
    facts = {"road_key": old.road_key if old else None, "road_name": (payload.road_name or "").strip() or (old.road_name if old else None), "width_ft": payload.width_ft,
             "road_class": class_for(payload.width_ft, await class_bands(db, ctx.tenant_id)) or prop.road_class, "is_corner": payload.is_corner,
             "second_road": old.second_road if old and payload.is_corner else None, "frontage_ft": payload.frontage_ft or (old.frontage_ft if old else None),
             "main_road_m": old.main_road_m if old else None, "is_approximate": False}
    f = await _record(db, ctx.username, prop, facts, "OFFICER", await effective_period_start(db, ctx.tenant_id, today()), payload.reason.strip(), payload.photo)
    audit(db, ctx, "ROAD_OVERRIDDEN", "property", prop.id, {"widthFt": old.width_ft, "corner": old.is_corner} if old else None,
          {"widthFt": payload.width_ft, "corner": payload.is_corner, "reason": payload.reason})
    await db.commit()
    return road_dict(f, prop)


@router.post("/roads/revise")
async def revise_roads(payload: RoadRevise, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Uses the proposed road facts for these properties from this billing period; the owner gets a notice when the tax changes."""
    ctx.require("road.revise")
    start, results = await effective_period_start(db, ctx.tenant_id, today()), []
    for upin in dict.fromkeys(u.strip().upper() for u in payload.upins):
        prop = await load_property(db, ctx, upin=upin, for_update=True)
        ctx.ensure_scope(prop.ward_id)
        f = await db.scalar(select(PtxRoadFact).where(PtxRoadFact.property_id == prop.id, PtxRoadFact.state == "PROPOSED"))
        if f is None or prop.status != "ACTIVE":
            results.append({"upin": prop.upin, "result": "NOTHING_TO_CHANGE"})
            continue
        for old in (await db.execute(select(PtxRoadFact).where(PtxRoadFact.property_id == prop.id, PtxRoadFact.state == "IN_USE"))).scalars().all():
            old.state = "REPLACED"
        f.state, f.applies_from = "IN_USE", start
        record_change(db, ctx.username, prop, "road_class", f.road_class, payload.reason)
        await db.flush()
        before = await assessment_in_force(db, prop.id)
        was = float(before.annual_tax) if before else 0.0
        new = await calculate(db, ctx.tenant_id, property_details(prop), await current_floors(db, prop.id) if prop.property_type != "VACANT_LAND" else [], start)
        changed = before is not None and new["sheet"]["locationText"] != loads(before.calculation_json, {}).get("locationText")
        if changed and float(new["annualTax"]) != was:
            a = await reassess_now(db, ctx, prop, "ROAD", start, "Road in front of the property", f"{f.road_name or 'The road'} is {f.width_ft:g} ft wide"
                                   + (" and this is a corner plot" if f.is_corner else "") + f". {payload.reason.strip().rstrip('.')}")
            results.append({"upin": prop.upin, "result": "REVISED", "was": was, "now": float(a.annual_tax)})
        else:
            results.append({"upin": prop.upin, "result": "RECORDED", "was": was, "now": was})
    audit(db, ctx, "ROADS_REVISED", "road", None, None, {"properties": len(results), "reason": payload.reason})
    await db.commit()
    return {"results": results, "revised": sum(r["result"] == "REVISED" for r in results)}
