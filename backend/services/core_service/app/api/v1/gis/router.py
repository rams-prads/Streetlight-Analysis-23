"""
City Map API (/api/v1/gis): one map for every module (SRS v2 4.2, PLT-FR-036).

- GET  /config             base maps, the city's extent and (for a citizen) where their own places are
- GET  /layers             the layers this user may see, grouped, with how to draw them and how many features each has
- GET  /layers/{id}        one layer as GeoJSON, optionally cut to a map view (bbox) or a ward
- GET  /search             properties, connections, licences and wards by number, name or address (search, skip, limit)
- GET  /identify           what is at a point, across modules: the parcel, its tax, the water connection on it, open complaints and
                           the licensed trades there
- GET  /citizen/places     a citizen's own properties with tax due, the connections on them, water dues and complaints
- POST /import             surveyed shapes from the city's GIS (GeoJSON), replacing approximate outlines (administrators)

Privacy: a citizen only ever receives their own places, plus public ward and zone boundaries.
"""
import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.common import balances as ptx_balances, dues_summary as ptx_dues_summary, get_setting as ptx_setting
from app.api.v1.trl import places as trl_places, siting as trl_siting, vend_geo
from app.api.v1.trl.common import get_setting as trl_setting
from app.api.v1.water.common import balances as water_balances, dues_summary as water_dues_summary
from app.api.v1.water.property_link import _on_property
from app.core import geo
from app.core.config import settings
from app.core.ptx_calc import payment_status as ptx_status
from app.core.redis import redis_client
from app.core.water_calc import payment_status as water_status
from app.db.gis_models import FEATURE_LAYERS, KINDS, GisFeature, GisGeometry
from app.db.models import Locality, Tenant, TenantAuditLog, Ward, Zone
from app.db.ptx_models import PtxFootprint, PtxParty, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment, TrlRegistration
from app.db.water_models import WaterComplaint, WaterConnection, utcnow
from app.schemas.gis import GisImportRequest

from . import providers as p
from .context import GisContext, gis_context
from .registry import BY_ID, visible_layers, visible_views

router = APIRouter(prefix="/gis", tags=["City Map (GIS)"])

DEFAULT_MATCH_RADIUS_M = 25.0
MAX_IMPORT_FEATURES = 20000


def _box(b: Optional[geo.BBox]) -> Optional[List[float]]:
    return [round(v, 6) for v in b] if b else None


def _pad(b: Optional[geo.BBox], metres: float) -> Optional[geo.BBox]:
    if not b:
        return None
    lat = (b[1] + b[3]) / 2
    dx, dy = metres / geo.m_per_deg_lng(lat), metres / geo.M_PER_DEG_LAT
    return (b[0] - dx, b[1] - dy, b[2] + dx, b[3] + dy)


async def _city_extent(db: AsyncSession, gctx: GisContext) -> Optional[geo.BBox]:
    """The city's own extent: its ward outlines, else its located properties and connections. Never a fixed place."""
    box = p.bbox_of(await p.wards(db, gctx))
    if box:
        return box
    row = (await db.execute(select(func.min(PtxProperty.longitude), func.min(PtxProperty.latitude), func.max(PtxProperty.longitude),
                                   func.max(PtxProperty.latitude)).where(PtxProperty.tenant_id == gctx.tenant_id,
                                                                         PtxProperty.latitude.isnot(None)))).first()
    if row and row[0] is not None:
        return _pad(tuple(row), 300)
    row = (await db.execute(select(func.min(WaterConnection.longitude), func.min(WaterConnection.latitude), func.max(WaterConnection.longitude),
                                   func.max(WaterConnection.latitude)).where(WaterConnection.tenant_id == gctx.tenant_id,
                                                                             WaterConnection.latitude.isnot(None)))).first()
    return _pad(tuple(row), 300) if row and row[0] is not None else None


@router.get("/config")
async def gis_config(gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    extent = await _city_extent(db, gctx)
    focus = None
    if gctx.is_citizen:
        mine = await p.my_properties(db, gctx)
        focus = _pad(p.bbox_of(mine), 150)
    layers = visible_layers(gctx)
    approximate = await db.scalar(select(func.count(GisGeometry.id)).where(GisGeometry.tenant_id == gctx.tenant_id,
                                                                           GisGeometry.is_approximate.is_(True)))
    return {
        "basemaps": [
            {"id": "light", "title": "Light", "tiles": _tiles(settings.GIS_LIGHT_TILES), "attribution": settings.GIS_LIGHT_ATTRIBUTION,
             "maxZoom": 19, "muted": settings.GIS_LIGHT_MUTED},
            {"id": "dark", "title": "Dark", "tiles": _tiles(settings.GIS_DARK_TILES), "attribution": settings.GIS_DARK_ATTRIBUTION,
             "maxZoom": 19, "invert": settings.GIS_DARK_INVERT, "theme": "dark"},
            {"id": "streets", "title": "Streets", "tiles": _tiles(settings.GIS_STREETS_TILES), "attribution": settings.GIS_STREETS_ATTRIBUTION,
             "maxZoom": 19},
            {"id": "satellite", "title": "Satellite", "tiles": _tiles(settings.GIS_SATELLITE_TILES),
             "attribution": settings.GIS_SATELLITE_ATTRIBUTION, "maxZoom": 19},
        ],
        "extent": _box(extent), "focus": _box(focus), "audience": "citizen" if gctx.is_citizen else "staff",
        "modules": sorted({layer.module for layer in layers} - {"PLT"}), "hasApproximateOutlines": bool(approximate),
        "canManageShapes": gctx.is_admin,
        "canPlanDrive": not gctx.is_citizen and gctx.can("TRL", "unlicensed.manage"),
        "canNearMe": not gctx.is_citizen and gctx.can("TRL", "map.view") and gctx.can("TRL", "unlicensed.view"),
        "canDayPlan": not gctx.is_citizen and gctx.can("TRL", "inspections.report"),
        "canWatchVisits": not gctx.is_citizen and gctx.can("TRL", "visits.supervise"),
        "canMapVending": not gctx.is_citizen and gctx.can("TRL", "vending.manage"),
        "canVendingHere": not gctx.is_citizen and gctx.can("TRL", "vending.enforce"), "cityName": await db.scalar(select(Tenant.name).where(Tenant.tenant_id == gctx.tenant_id)),
        "views": [v for v in visible_views(gctx)],
    }


def _tiles(value: str) -> List[str]:
    return [t.strip() for t in (value or "").split(",") if t.strip()]


# what each kind of shape is, the records it belongs to, and the layer that shows it (and gives a file to start from)
SHAPE_KINDS = [
    ("WARD", "Ward boundaries", "wards", "wardNumber"),
    ("ZONE", "Zone boundaries", "zones", "zoneCode"),
    ("LOCALITY", "Localities", "localities", "localityCode"),
    ("PARCEL", "Land parcels", "ptx-parcels", "upin"),
    ("FOOTPRINT", "Building footprints", "ptx-footprints", "footprintRef"),
]


@router.get("/shapes/status")
async def shapes_status(gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    """For administrators: how many records of each kind have a surveyed shape, an approximate one, or none yet."""
    if not gctx.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only a platform administrator can manage map shapes.")
    records = {
        "WARD": select(func.count(Ward.id)).where(Ward.tenant_id == gctx.tenant_id),
        "ZONE": select(func.count(Zone.id)).where(Zone.tenant_id == gctx.tenant_id),
        "LOCALITY": select(func.count(Locality.id)).where(Locality.tenant_id == gctx.tenant_id),
        "PARCEL": select(func.count(PtxProperty.id)).where(PtxProperty.tenant_id == gctx.tenant_id, PtxProperty.status == "ACTIVE"),
        "FOOTPRINT": select(func.count(PtxFootprint.id)).where(PtxFootprint.tenant_id == gctx.tenant_id,
                                                              PtxFootprint.verification_status != "NOT_A_BUILDING"),
    }
    counts = {(k, a): n for k, a, n in (await db.execute(
        select(GisGeometry.kind, GisGeometry.is_approximate, func.count(GisGeometry.id)).where(GisGeometry.tenant_id == gctx.tenant_id)
        .group_by(GisGeometry.kind, GisGeometry.is_approximate))).all()}
    last: Dict[str, tuple] = {}
    for k, by, at in (await db.execute(
            select(GisGeometry.kind, GisGeometry.updated_by, func.max(GisGeometry.updated_at)).where(
                GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.is_approximate.is_(False)).group_by(GisGeometry.kind, GisGeometry.updated_by))).all():
        if k not in last or (at and last[k][1] and at > last[k][1]):
            last[k] = (by, at)  # who loaded this kind most recently
    out = []
    for kind, title, layer_id, key in SHAPE_KINDS:
        total = await db.scalar(records[kind]) or 0
        surveyed, approximate = counts.get((kind, False), 0), counts.get((kind, True), 0)
        by, at = last.get(kind, (None, None))
        out.append({"kind": kind, "title": title, "layerId": layer_id, "matchBy": key, "records": total, "surveyed": surveyed,
                    "approximate": approximate, "missing": max(total - surveyed - approximate, 0),
                    "lastLoadedBy": by, "lastLoadedAt": at.isoformat() if at else None})
    layered = {(layer, rough): n for layer, rough, n in (await db.execute(
        select(GisFeature.layer, GisFeature.is_approximate, func.count(GisFeature.id)).where(GisFeature.tenant_id == gctx.tenant_id)
        .group_by(GisFeature.layer, GisFeature.is_approximate))).all()}
    for kind, (title, _) in FEATURE_LAYERS.items():
        surveyed, approximate = layered.get((kind, False), 0), layered.get((kind, True), 0)
        out.append({"kind": kind, "title": title, "layerId": LAYER_IDS[kind], "matchBy": "name", "records": surveyed + approximate,
                    "surveyed": surveyed, "approximate": approximate, "missing": 0, "lastLoadedAt": None, "lastLoadedBy": None, "open": True})
    return {"kinds": out}


@router.get("/layers")
async def list_layers(gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    out = []
    for layer in visible_layers(gctx):
        feats = await layer.provider(db, gctx)
        out.append({**layer.describe(), "count": len(feats), "approximate": any(f["properties"].get("approximate") for f in feats)})
    return {"layers": out, "total": len(out)}


@router.get("/layers/{layer_id}")
async def layer_features(layer_id: str, bbox: Optional[str] = Query(None, description="minLng,minLat,maxLng,maxLat"),
                         ward_id: Optional[str] = Query(None, alias="wardId"),
                         gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    layer = BY_ID.get(layer_id)
    if layer is None:
        raise HTTPException(status_code=404, detail="There is no such map layer.")
    if not layer.visible_to(gctx):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Your role does not show the '{layer.title}' layer.")
    feats = await layer.provider(db, gctx)
    view = geo.parse_bbox(bbox)
    if view:
        feats = [f for f in feats if geo.bbox_overlaps(geo.bbox(f["geometry"]), view)]
    if ward_id:
        feats = [f for f in feats if f["properties"].get("wardId") == ward_id]
    return {"type": "FeatureCollection", "layer": layer.describe(), "features": feats, "count": len(feats)}


# ------------------------------------------------------------------------------------------------
# Search
# ------------------------------------------------------------------------------------------------

def _item(kind: str, ref: str, label: str, sub: str, lng, lat, box=None) -> Dict[str, Any]:
    return {"kind": kind, "ref": ref, "label": label, "subLabel": sub, "lng": lng, "lat": lat, "bbox": _box(box)}


@router.get("/search")
async def search(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                 gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    """Wards, properties (UPIN, old number, door no., address) and water connections (consumer no., name, address)."""
    text = (search or "").strip()
    if len(text) < 2:
        return {"items": [], "total": 0, "skip": skip, "limit": limit}
    like = f"%{text.lower()}%"
    want = skip + limit
    sources: List[tuple] = []  # (total, items)

    # wards: by number or name, placed on their outline
    ward_cond = [func.lower(Ward.ward_name).like(like)]
    if text.isdigit():
        ward_cond.append(Ward.ward_number == int(text))
    ward_stmt = select(Ward).where(Ward.tenant_id == gctx.tenant_id, or_(*ward_cond))
    ward_total = await db.scalar(select(func.count()).select_from(ward_stmt.subquery())) or 0
    shapes = {f["properties"]["wardId"]: f for f in await p.wards(db, gctx)}
    ward_items = []
    for w in (await db.execute(ward_stmt.order_by(Ward.ward_number).limit(want))).scalars().all():
        shape = shapes.get(w.id)
        c = geo.centroid(shape["geometry"]) if shape else None
        ward_items.append(_item("ward", w.id, f"Ward {w.ward_number} · {w.ward_name}", "Ward", c[0] if c else None, c[1] if c else None,
                                geo.bbox(shape["geometry"]) if shape else None))
    sources.append((ward_total, ward_items))

    if gctx.is_citizen:
        mine = []
        for pl in (await p.citizen_places(db, gctx))["properties"]:
            hay = " ".join(str(v or "") for v in (pl["upin"], pl["oldAssessmentNo"], pl["doorNo"], pl["address"],
                                                  *[c["consumerNo"] for c in pl["connections"]])).lower()
            if text.lower() in hay:
                mine.append({**_item("property", pl["upin"], pl["upin"], pl["address"], pl["lng"], pl["lat"],
                                     geo.bbox(pl["geometry"]) if pl["geometry"] else None), "due": pl["taxDue"], "status": pl["taxStatus"]})
        sources.append((len(mine), mine[:want]))
    else:
        if gctx.can("PTX", "property.view"):
            stmt = select(PtxProperty).where(PtxProperty.tenant_id == gctx.tenant_id, PtxProperty.status == "ACTIVE",
                                             gctx.ptx.ward_filter(PtxProperty.ward_id),
                                             or_(func.lower(PtxProperty.upin).like(like), func.lower(PtxProperty.old_assessment_no).like(like),
                                                 func.lower(PtxProperty.door_no).like(like), func.lower(PtxProperty.address).like(like)))
            total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = (await db.execute(stmt.order_by(PtxProperty.upin).limit(want))).scalars().all()
            bal = await p.ptx_bulk_balances(db, gctx.tenant_id, [r.id for r in rows]) if rows else {}
            sources.append((total, [{**_item("property", r.upin, r.upin, f"{r.door_no + ', ' if r.door_no else ''}{r.address}",
                                             None if r.location_pending else r.longitude, None if r.location_pending else r.latitude),
                                     "due": p._tax_due(bal.get(r.id) or {}), "status": ptx_status(bal.get(r.id) or {})}
                                    for r in rows]))
        if gctx.can("WTR", "connection.view"):
            stmt = select(WaterConnection).where(WaterConnection.tenant_id == gctx.tenant_id, gctx.water.ward_filter(WaterConnection.ward_id),
                                                 or_(func.lower(WaterConnection.consumer_no).like(like),
                                                     func.lower(WaterConnection.consumer_name).like(like),
                                                     func.lower(WaterConnection.address).like(like)))
            total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = (await db.execute(stmt.order_by(WaterConnection.consumer_no).limit(want))).scalars().all()
            wbal = await p.water_bulk_balances(db, gctx.tenant_id, [r.id for r in rows]) if rows else {}
            sources.append((total, [{**_item("connection", r.consumer_no, r.consumer_no, f"{r.consumer_name} · {r.address}", r.longitude, r.latitude),
                                     "due": water_dues_summary(wbal[r.id])["netPayable"], "status": water_status(wbal[r.id])}
                                    for r in rows]))

        if gctx.can("TRL", "map.view"):
            E = TrlEstablishment
            gst = select(TrlRegistration.establishment_id).where(TrlRegistration.tenant_id == gctx.tenant_id, TrlRegistration.kind == "GST",
                                                                 func.lower(TrlRegistration.number).like(like), TrlRegistration.establishment_id.isnot(None))
            stmt = select(E).where(E.tenant_id == gctx.tenant_id, E.status.in_(p.TRL_SHOWN),
                                   or_(func.lower(E.licence_no).like(like), func.lower(E.name).like(like), E.id.in_(gst)))
            total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = (await db.execute(stmt.order_by(E.name).limit(want))).scalars().all()
            spots = await trl_places.resolve(db, gctx.tenant_id, "ESTABLISHMENT", [trl_places.est_ref(e) for e in rows])
            sources.append((total, [{**_item("licence", e.licence_no, e.name, f"{e.licence_no} · {e.road_name}",
                                             spots[e.id].lng if e.id in spots else None, spots[e.id].lat if e.id in spots else None),
                                     "status": e.status} for e in rows]))

        if gctx.can("TRL", "vending.view"):
            zones = [z for z in (await vend_geo.zones(db, gctx.tenant_id)).values() if text.lower() in z.name.lower() or text.lower() in z.code.lower()]
            outlines = await vend_geo.shapes(db, gctx.tenant_id)
            found = []
            for z in sorted(zones, key=lambda z: z.code):
                at = geo.centroid(outlines[z.id][1]) if z.id in outlines else None
                found.append(_item("vendzone", z.code, z.name, f"{z.code} · {vend_geo.KIND_TEXT[z.kind]}", at[0] if at else None, at[1] if at else None))
            sources.append((len(found), found[:want]))

    merged = [item for _, items in sources for item in items]
    return {"items": merged[skip:skip + limit], "total": sum(t for t, _ in sources), "skip": skip, "limit": limit}


# ------------------------------------------------------------------------------------------------
# What is here? (one card across modules)
# ------------------------------------------------------------------------------------------------

def _ward_at(ward_shapes: List[Dict], lng: float, lat: float) -> Optional[Dict]:
    for f in ward_shapes:
        if geo.contains(f["geometry"], lng, lat):
            pr = f["properties"]
            return {"wardId": pr["wardId"], "wardNumber": pr["wardNumber"], "wardName": pr["wardName"], "zoneName": pr["zoneName"]}
    return None


def _window(col_lng, col_lat, lng: float, lat: float, metres: float):
    dx, dy = metres / geo.m_per_deg_lng(lat), metres / geo.M_PER_DEG_LAT
    return and_(col_lng.between(lng - dx, lng + dx), col_lat.between(lat - dy, lat + dy))


async def _property_card(db: AsyncSession, gctx: GisContext, prop: PtxProperty, approximate: bool) -> Dict[str, Any]:
    bal = await ptx_balances(db, gctx.tenant_id, prop.id)
    owners = (await db.execute(select(PtxParty.full_name).where(PtxParty.property_id == prop.id, PtxParty.role == "OWNER",
                                                                PtxParty.is_current.is_(True)))).scalars().all()
    wards, _ = await p.ward_maps(db, gctx.tenant_id)
    w = wards.get(prop.ward_id) or {}
    return {"upin": prop.upin, "oldAssessmentNo": prop.old_assessment_no, "doorNo": prop.door_no, "address": prop.address,
            "ownerNames": ", ".join(owners), "propertyType": prop.property_type, "siteAreaSqyd": float(prop.site_area_sqyd or 0),
            "wardNumber": w.get("wardNumber"), "wardName": w.get("wardName"), "dues": ptx_dues_summary(bal),
            "paymentStatus": ptx_status(bal), "approximate": approximate, "lat": prop.latitude, "lng": prop.longitude}


async def _connection_card(db: AsyncSession, gctx: GisContext, c: WaterConnection) -> Dict[str, Any]:
    bal = await water_balances(db, gctx.tenant_id, connection_id=c.id)
    return {"consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "status": c.status,
            "category": c.category_code, "isMetered": c.is_metered, "upin": c.upin, "dues": water_dues_summary(bal),
            "paymentStatus": water_status(bal), "lat": c.latitude, "lng": c.longitude}


@router.get("/identify")
async def identify(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180),
                   gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    radius = DEFAULT_MATCH_RADIUS_M
    if gctx.ptx is not None:
        radius = float((await ptx_setting(db, gctx.tenant_id, "gis")).get("matchRadiusM", radius))
    result: Dict[str, Any] = {"lat": lat, "lng": lng, "ward": _ward_at(await p.wards(db, gctx), lng, lat), "property": None,
                              "connections": [], "complaints": [], "trades": [], "tradesMore": 0, "suspects": [], "vending": None, "own": False}
    near = DEFAULT_MATCH_RADIUS_M
    if gctx.trl is not None:
        near = float((await trl_setting(db, gctx.tenant_id, "map")).get("nearM") or near)

    if gctx.is_citizen:
        # a citizen is told about their own places only; anywhere else, just which ward it is
        best, best_d = None, None
        for pl in (await p.citizen_places(db, gctx))["properties"]:
            if pl["lat"] is None:
                continue
            inside = pl["geometry"] is not None and geo.contains(pl["geometry"], lng, lat)
            d = 0.0 if inside else geo.distance_m((lng, lat), (pl["lng"], pl["lat"]))
            if d <= radius and (best_d is None or d < best_d):
                best, best_d = pl, d
        if best:
            result.update(own=True, connections=best["connections"], complaints=best["complaints"],
                          property={k: v for k, v in best.items() if k not in ("connections", "complaints", "geometry")})
        if gctx.trl is not None:
            # the trader's own licences here
            mine = []
            for f in await p.my_licences(db, gctx):
                x, y = f["geometry"]["coordinates"]
                d = geo.distance_m((lng, lat), (x, y))
                if d <= near:
                    mine.append((d, {k: v for k, v in f["properties"].items() if k not in ("id", "label")}))
            if mine:
                result.update(own=True, trades=[t for _, t in sorted(mine, key=lambda m: m[0])])
        return result

    # the plot at this point: its parcel outline, else the nearest property within the match radius. It is used to find the
    # connections on the plot for anyone who may see Water; its tax details go only to those who may see Property Tax.
    hits = (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == "PARCEL",
                                                       GisGeometry.min_lng <= lng, GisGeometry.max_lng >= lng,
                                                       GisGeometry.min_lat <= lat, GisGeometry.max_lat >= lat))).scalars().all()
    inside = {g.ref_id: g for g in hits if geo.contains(g.geometry, lng, lat)}
    candidates = []
    if inside:
        candidates = (await db.execute(select(PtxProperty).where(PtxProperty.id.in_(list(inside)), PtxProperty.status == "ACTIVE"))).scalars().all()
    if not candidates:
        candidates = (await db.execute(select(PtxProperty).where(
            PtxProperty.tenant_id == gctx.tenant_id, PtxProperty.status == "ACTIVE", PtxProperty.latitude.isnot(None),
            _window(PtxProperty.longitude, PtxProperty.latitude, lng, lat, radius)))).scalars().all()
        candidates = [c for c in candidates if geo.distance_m((lng, lat), (c.longitude, c.latitude)) <= radius]
    prop: Optional[PtxProperty] = min(candidates, key=lambda c: geo.distance_m((lng, lat), (c.longitude, c.latitude))) if candidates else None

    if prop is not None and gctx.can("PTX", "gis.view") and gctx.ptx.in_scope(prop.ward_id):
        parcel = inside.get(prop.id) or await db.scalar(select(GisGeometry).where(
            GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == prop.id))
        result["property"] = await _property_card(db, gctx, prop, bool(parcel and parcel.is_approximate))

    if gctx.can("TRL", "map.view"):
        # the licensed trades on this plot, else those standing within a few metres of the point
        here = []
        for t in await p._trl_trades(db, gctx):
            d = geo.distance_m((lng, lat), (t["lng"], t["lat"]))
            if (prop is not None and t["propertyId"] == prop.id) or d <= near:
                here.append((d, t))
        here.sort(key=lambda h: h[0])
        keep = ("licenceNo", "name", "owner", "trade", "status", "state", "validTo", "road", "approximate", "source")
        result["trades"] = [{k: t[k] for k in keep} for _, t in here[:6]]
        result["tradesMore"] = max(0, len(here) - 6)

    if gctx.can("TRL", "map.view") and prop is not None:
        # the road in front of the plot and the land use there (GIS phase G3)
        site = await trl_siting.site_of_property(db, gctx.tenant_id, prop)
        if site and (site["road"] or site["landUse"]):
            result["site"] = {"road": site["road"], "landUse": site["landUse"]}

    if gctx.can("TRL", "vending.view"):
        # the vending zone here, and the spot within a few metres with who holds it
        zone = await vend_geo.zone_at(db, gctx.tenant_id, lng, lat)
        if zone and zone["inside"]:
            spot = None
            for f in await p.trl_vend_spots(db, gctx):
                x, y = f["geometry"]["coordinates"]
                d = geo.distance_m((lng, lat), (x, y))
                if f["properties"]["zone"] == zone["code"] and d <= 6 and (spot is None or d < spot[0]):
                    spot = (d, f["properties"])
            result["vending"] = {**{k: v for k, v in zone.items() if k != "id"},
                                 "spot": {k: spot[1][k] for k in ("spot", "state", "holder", "goods")} if spot else None}

    if gctx.can("TRL", "map.view") and gctx.can("TRL", "unlicensed.view"):
        # places that may be trading without a licence on this plot, or within the same few metres
        there = []
        for s in await p._trl_suspects(db, gctx):
            d = geo.distance_m((lng, lat), (s["lng"], s["lat"]))
            if (prop is not None and s["upin"] == prop.upin) or d <= near:
                there.append((d, s))
        there.sort(key=lambda h: h[0])
        keep = ("refNo", "signText", "trade", "score", "level", "status", "door", "road", "approximate")
        result["suspects"] = [{k: s[k] for k in keep} for _, s in there[:4]]

    if gctx.can("WTR", "connection.view"):
        wf = gctx.water.ward_filter(WaterConnection.ward_id)
        if prop is not None:
            conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == gctx.tenant_id, WaterConnection.status != "CLOSED",
                                                                    wf, _on_property(prop)).order_by(WaterConnection.consumer_no))).scalars().all()
        else:
            near = (await db.execute(select(WaterConnection).where(
                WaterConnection.tenant_id == gctx.tenant_id, wf, WaterConnection.latitude.isnot(None),
                _window(WaterConnection.longitude, WaterConnection.latitude, lng, lat, radius)))).scalars().all()
            conns = sorted([c for c in near if geo.distance_m((lng, lat), (c.longitude, c.latitude)) <= radius],
                           key=lambda c: geo.distance_m((lng, lat), (c.longitude, c.latitude)))[:3]
        result["connections"] = [await _connection_card(db, gctx, c) for c in conns]
        ids = [c.id for c in conns]
        open_complaints = (await db.execute(select(WaterComplaint).where(
            WaterComplaint.tenant_id == gctx.tenant_id, WaterComplaint.status != "CLOSED", gctx.water.ward_filter(WaterComplaint.ward_id),
            or_(WaterComplaint.connection_id.in_(ids or ["__none__"]),
                and_(WaterComplaint.latitude.isnot(None), _window(WaterComplaint.longitude, WaterComplaint.latitude, lng, lat, radius))))
            .order_by(WaterComplaint.created_at.desc()).limit(10))).scalars().all()
        now = utcnow()
        by_id = {c.id: c.consumer_no for c in conns}
        result["complaints"] = [{"complaintNo": c.complaint_no, "type": c.complaint_type, "status": c.status,
                                 "state": "OVERDUE" if c.sla_due_at and now > c.sla_due_at else "OPEN",
                                 "consumerNo": by_id.get(c.connection_id), "createdAt": c.created_at.isoformat() if c.created_at else None}
                                for c in open_complaints]
    return result


@router.get("/wards/{ward_id}/summary")
async def ward_summary(ward_id: str, gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    """
    A ward at a glance, for the card shown when a ward is clicked: its properties and how many have paid, its water connections and
    what is owed, and open complaints. Each part only for users whose module and area cover it; a citizen gets the ward's name.
    """
    shape = next((f for f in await p.wards(db, gctx) if f["properties"]["wardId"] == ward_id), None)
    ward = (await db.execute(select(Ward).where(Ward.tenant_id == gctx.tenant_id, Ward.id == ward_id))).scalar_one_or_none()
    if ward is None:
        raise HTTPException(status_code=404, detail="There is no such ward.")
    wards, _ = await p.ward_maps(db, gctx.tenant_id)
    out: Dict[str, Any] = {"wardId": ward.id, "wardNumber": ward.ward_number, "wardName": ward.ward_name,
                           "zoneName": (wards.get(ward.id) or {}).get("zoneName"), "councillor": ward.councilor_name,
                           "bbox": _box(geo.bbox(shape["geometry"])) if shape else None,
                           "approximate": bool(shape and shape["properties"].get("approximate")), "tax": None, "water": None, "trade": None}
    if gctx.is_citizen:
        return out
    if gctx.can("PTX", "gis.view") and gctx.ptx.in_scope(ward.id):
        props = [x for x in (await p._ptx(db, gctx))["properties"] if x.get("wardId") == ward.id]
        out["tax"] = {"properties": len(props), "paid": sum(1 for x in props if x["paymentStatus"] == "PAID"),
                      "due": sum(1 for x in props if x["paymentStatus"] == "DUE"),
                      "arrears": sum(1 for x in props if x["paymentStatus"] == "ARREARS"),
                      "totalDue": round(sum(x["totalDue"] for x in props), 2)}
    if gctx.can("WTR", "connection.view") and gctx.water.in_scope(ward.id):
        conns = [x for x in (await p._wtr(db, gctx))["connections"] if x.get("wardId") == ward.id]
        rows = (await db.execute(select(WaterComplaint.status, WaterComplaint.sla_due_at).where(
            WaterComplaint.tenant_id == gctx.tenant_id, WaterComplaint.ward_id == ward.id, WaterComplaint.status != "CLOSED"))).all()
        now = utcnow()
        out["water"] = {"connections": len(conns), "withDues": sum(1 for x in conns if x["paymentStatus"] != "PAID"),
                        "totalDue": round(sum(x["totalDue"] for x in conns), 2), "openComplaints": len(rows),
                        "overdueComplaints": sum(1 for _, due in rows if due and now > due)}
    if gctx.can("TRL", "map.view"):
        # the ward's row of the licensed-share report, so the map and the Reports page always agree
        rows, s = await gctx.once("trl-wards", lambda: p.trl_ward_rows(db, gctx.tenant_id))
        r = next((x for x in rows if x["wardId"] == ward.id), None)
        good = int(s.get("goodSharePercent") or 85)
        out["trade"] = {"inForce": r["inForce"] if r else 0, "notRenewed": r["notRenewed"] if r else 0, "suspended": r["suspended"] if r else 0,
                        "likely": r["likely"] if r else 0, "known": r["known"] if r else 0, "share": r["share"] if r else None,
                        "owed": r["owed"] if r else 0, "goodShare": good, "band": p.share_band(r["share"] if r else None, good)}
    return out


# ------------------------------------------------------------------------------------------------
# The citizen's own places
# ------------------------------------------------------------------------------------------------

@router.get("/citizen/places")
async def citizen_places(gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_read_db)):
    if not gctx.is_citizen:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This list is for citizens' own properties.")
    places = await p.citizen_places(db, gctx)
    return {**places, "focus": _box(_pad(p.bbox_of(await p.my_properties(db, gctx)), 150))}


# ------------------------------------------------------------------------------------------------
# Loading surveyed shapes
# ------------------------------------------------------------------------------------------------

def _prop(props: Dict[str, Any], *names: str) -> Optional[str]:
    lowered = {str(k).lower().replace("_", ""): v for k, v in (props or {}).items()}
    for n in names:
        v = lowered.get(n.lower().replace("_", ""))
        if v not in (None, ""):
            return str(v).strip()
    return None


async def _matcher(db: AsyncSession, tenant_id: str, kind: str):
    """Returns (how a feature names its record, record lookup by that name)."""
    if kind == "WARD":
        rows = (await db.execute(select(Ward.ward_number, Ward.id).where(Ward.tenant_id == tenant_id))).all()
        lookup = {str(n): i for n, i in rows}
        return (lambda pr: _prop(pr, "wardNumber", "ward_no", "ward")), lambda key: lookup.get(str(int(key)) if key and key.isdigit() else key)
    if kind == "ZONE":
        rows = (await db.execute(select(Zone.code, Zone.name, Zone.id).where(Zone.tenant_id == tenant_id))).all()
        lookup = {**{(c or "").lower(): i for c, _, i in rows}, **{(n or "").lower(): i for _, n, i in rows}}
        return (lambda pr: _prop(pr, "zoneCode", "code", "zoneName", "name")), lambda key: lookup.get((key or "").lower())
    if kind == "LOCALITY":
        rows = (await db.execute(select(Locality.locality_code, Locality.id).where(Locality.tenant_id == tenant_id))).all()
        lookup = {(c or "").lower(): i for c, i in rows}
        return (lambda pr: _prop(pr, "localityCode", "code")), lambda key: lookup.get((key or "").lower())
    if kind == "PARCEL":
        rows = (await db.execute(select(PtxProperty.upin, PtxProperty.id).where(PtxProperty.tenant_id == tenant_id,
                                                                                 PtxProperty.status == "ACTIVE"))).all()
        lookup = {u.upper(): i for u, i in rows}
        return (lambda pr: _prop(pr, "upin", "ulpin")), lambda key: lookup.get((key or "").upper())
    rows = (await db.execute(select(PtxFootprint.footprint_ref, PtxFootprint.id).where(PtxFootprint.tenant_id == tenant_id))).all()
    lookup = {r.upper(): i for r, i in rows}
    return (lambda pr: _prop(pr, "footprintRef", "ref")), lambda key: lookup.get((key or "").upper())


LAYER_IDS = {"ROAD": "city-roads", "LANDUSE": "city-landuse", "PLACE": "city-places"}
#: words other maps use for the city's land uses and places
USE_WORDS = {"RETAIL": "COMMERCIAL", "COMMERCIAL_RESIDENTIAL": "MIXED", "MIXED_USE": "MIXED", "RECREATION_GROUND": "GREEN", "PARK": "GREEN",
             "FOREST": "GREEN", "INSTITUTIONAL": "PUBLIC"}
PLACE_WORDS = {"MARKET": "MARKET", "MARKETPLACE": "MARKET", "PARK": "PARK", "SCHOOL": "SCHOOL", "COLLEGE": "SCHOOL", "KINDERGARTEN": "SCHOOL", "HOSPITAL": "HOSPITAL", "CLINIC": "HOSPITAL",
               "PLACE_OF_WORSHIP": "WORSHIP", "WORSHIP": "WORSHIP", "TEMPLE": "WORSHIP", "MOSQUE": "WORSHIP", "CHURCH": "WORSHIP"}


def _number(value: Any) -> Optional[float]:
    try:
        n = float(str(value).split()[0].replace(",", ""))
    except (ValueError, IndexError):
        return None
    return n if 0 < n < 2000 else None


def _road_width(props: Dict[str, Any], by_class: Dict[str, float]) -> Tuple[Optional[float], str]:
    """
    A road's width in feet and where it came from. The city's file gives `width_ft`, `width_m` or `row_m` (right of way).
    An OpenStreetMap road gives `highway` and, rarely, `width` in metres; else the width usual for its class is taken.
    """
    osm = "highway" in props
    if _number(props.get("width_ft")):
        return _number(props["width_ft"]), "OSM" if osm else "IMPORT"
    for key in ("width_m", "row_m", "right_of_way_m", "width"):
        if _number(props.get(key)):
            return round(_number(props[key]) * 3.28084, 1), "OSM" if osm else "IMPORT"
    if osm:
        usual = by_class.get(str(props.get("highway")))
        return (float(usual) if usual else None), "OSM"
    return None, "IMPORT"


async def _tell_planning(db: AsyncSession, gctx: GisContext, kind: str) -> None:
    """Roads, land use and wards loaded here become a dated version of the city's plan, where Town Planning is in use (SRS TPL-FR-001)."""
    from app.api.v1.tpl.common import system_context
    from app.api.v1.tpl.plans import follow_map
    from app.db.tpl_models import TplPlan
    if kind in ("ROAD", "LANDUSE", "WARD") and await db.scalar(select(TplPlan.id).where(TplPlan.tenant_id == gctx.tenant_id).limit(1)):
        await db.flush()
        await follow_map(db, system_context(gctx.tenant_id, gctx.username), f"File loaded on the City Map on {datetime.date.today():%d %b %Y}", [kind])


async def _import_layer(db: AsyncSession, gctx: GisContext, body: GisImportRequest) -> Dict:
    """
    Loads roads, land use or places. A feature replaces the one loaded before under the same id or name. OpenStreetMap
    features are kept as approximate: their widths are estimates, and they never decide anything on their own.
    """
    fc = body.feature_collection
    feats = fc.get("features") if isinstance(fc, dict) and fc.get("type") == "FeatureCollection" else None
    if not isinstance(feats, list):
        raise HTTPException(status_code=400, detail="Send a GeoJSON FeatureCollection.")
    if len(feats) > MAX_IMPORT_FEATURES:
        raise HTTPException(status_code=400, detail=f"Send at most {MAX_IMPORT_FEATURES} shapes at a time.")
    settings = await trl_setting(db, gctx.tenant_id, "siting")
    by_class, uses = settings.get("roadWidthByClass") or {}, {u["code"] for u in settings.get("landUses") or []}
    title, shapes = FEATURE_LAYERS[body.kind]
    existing = {f.feature_key: f for f in (await db.execute(select(GisFeature).where(GisFeature.tenant_id == gctx.tenant_id,
                                                                                    GisFeature.layer == body.kind))).scalars().all()}
    created = replaced = 0
    unmatched: List[str] = []
    invalid: List[str] = []
    for i, f in enumerate(feats):
        props = (f or {}).get("properties") or {}
        geom = (f or {}).get("geometry") or {}
        name = str(props.get("name") or props.get("road_name") or "").strip()[:150] or None
        label = name or f"feature #{i + 1}"
        try:
            kind = geom.get("type")
            if kind not in shapes:
                raise ValueError(kind)
            if kind in ("Polygon", "MultiPolygon"):
                box = geo.bbox(geom) if geo.valid_polygon(geom) else None
            elif kind == "Point":
                x, y = float(geom["coordinates"][0]), float(geom["coordinates"][1])
                box = (x, y, x, y) if -180 <= x <= 180 and -90 <= y <= 90 else None
            else:
                box = geo.line_bbox(geom)
                box = box if box and -180 <= box[0] and box[2] <= 180 and -90 <= box[1] and box[3] <= 90 else None
        except (TypeError, ValueError, KeyError, IndexError):
            box = None
        if box is None:
            invalid.append(label)
            continue
        source = "OSM" if any(k in props for k in ("@id", "osm_id", "highway")) else "IMPORT"
        width, value, notified = None, None, str(props.get("notified") or "").lower() in ("true", "yes", "1")
        if body.kind == "ROAD":
            width, source = _road_width(props, by_class)
        elif body.kind == "LANDUSE":
            word = str(props.get("landuse") or props.get("land_use") or props.get("use") or "").strip().upper().replace(" ", "_")
            value = USE_WORDS.get(word, word)
            if value not in uses:
                unmatched.append(f"{label}: {word or 'no land use'}")
                continue
        else:
            word = str(props.get("kind") or props.get("amenity") or "").strip().upper()
            value = PLACE_WORDS.get(word)
            if value is None:
                unmatched.append(f"{label}: {word or 'no kind'}")
                continue
        first = geom["coordinates"]
        while isinstance(first, list) and first and isinstance(first[0], list):
            first = first[0]
        key = str(props.get("id") or props.get("@id") or props.get("osm_id") or f"{name or value or 'feature'}@{first[0]:.5f},{first[1]:.5f}")[:120]
        row = existing.get(key)
        if row is None:
            row = GisFeature(tenant_id=gctx.tenant_id, layer=body.kind, feature_key=key)
            db.add(row)
            existing[key] = row
            created += 1
        else:
            replaced += 1
        row.name, row.kind, row.width_ft, row.notified = name, value, width, notified
        row.geometry = {"type": geom["type"], "coordinates": geom["coordinates"]}
        row.min_lng, row.min_lat, row.max_lng, row.max_lat = box
        row.source, row.is_approximate, row.updated_by = source, source == "OSM", gctx.username
    db.add(TenantAuditLog(tenant_id=gctx.tenant_id, action="GIS_IMPORT", performed_by=gctx.username, details=json.dumps({
        "kind": body.kind, "received": len(feats), "created": created, "replaced": replaced, "unmatched": len(unmatched),
        "invalid": len(invalid), "reason": body.reason})))
    await _tell_planning(db, gctx, body.kind)
    await db.commit()
    return {"kind": body.kind, "received": len(feats), "created": created, "replaced": replaced,
            "unmatched": unmatched[:50], "unmatchedCount": len(unmatched), "invalid": invalid[:50], "invalidCount": len(invalid),
            "recordType": title}


@router.post("/import")
async def import_shapes(body: GisImportRequest, gctx: GisContext = Depends(gis_context), db: AsyncSession = Depends(get_write_db)):
    """
    Loads surveyed shapes. Each feature names its record in its properties (wardNumber, zoneCode, localityCode, upin or
    footprintRef). A matched shape replaces the approximate outline for that record; anything unmatched or not a polygon is listed
    back and nothing is guessed.
    """
    if not gctx.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only a platform administrator can load map shapes.")
    if body.kind in FEATURE_LAYERS:
        return await _import_layer(db, gctx, body)
    fc = body.feature_collection
    feats = fc.get("features") if isinstance(fc, dict) and fc.get("type") == "FeatureCollection" else None
    if not isinstance(feats, list):
        raise HTTPException(status_code=400, detail="Send a GeoJSON FeatureCollection.")
    if len(feats) > MAX_IMPORT_FEATURES:
        raise HTTPException(status_code=400, detail=f"Send at most {MAX_IMPORT_FEATURES} shapes at a time.")
    name_of, find = await _matcher(db, gctx.tenant_id, body.kind)
    existing = {g.ref_id: g for g in (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == gctx.tenant_id,
                                                                                 GisGeometry.kind == body.kind))).scalars().all()}
    created = replaced = 0
    unmatched: List[str] = []
    invalid: List[str] = []
    for i, f in enumerate(feats):
        props = (f or {}).get("properties") or {}
        geom = (f or {}).get("geometry") or {}
        name = name_of(props)
        label = name or f"feature #{i + 1}"
        if not geo.valid_polygon(geom):
            invalid.append(label)
            continue
        ref_id = find(name) if name else None
        if not ref_id:
            unmatched.append(label)
            continue
        box = geo.bbox(geom)
        shape = {"type": geom["type"], "coordinates": geom["coordinates"]}
        row = existing.get(ref_id)
        if row is None:
            row = GisGeometry(tenant_id=gctx.tenant_id, kind=body.kind, ref_id=ref_id)
            db.add(row)
            existing[ref_id] = row
            created += 1
        else:
            replaced += 1
        row.geometry, row.min_lng, row.min_lat, row.max_lng, row.max_lat = shape, box[0], box[1], box[2], box[3]
        row.source, row.is_approximate, row.updated_by = "IMPORT", False, gctx.username
    db.add(TenantAuditLog(tenant_id=gctx.tenant_id, action="GIS_IMPORT", performed_by=gctx.username, details=json.dumps({
        "kind": body.kind, "received": len(feats), "created": created, "replaced": replaced, "unmatched": len(unmatched),
        "invalid": len(invalid), "reason": body.reason})))
    await _tell_planning(db, gctx, body.kind)
    await db.commit()
    for scope in {gctx.cache_scope, f"stats:tenant:{gctx.tenant_id}:sub:{gctx.tenant_id}"}:
        await redis_client.delete(f"{scope}:gis:{body.kind}")
    return {"kind": body.kind, "received": len(feats), "created": created, "replaced": replaced,
            "unmatched": unmatched[:50], "unmatchedCount": len(unmatched), "invalid": invalid[:50], "invalidCount": len(invalid),
            "recordType": KINDS[body.kind]}
