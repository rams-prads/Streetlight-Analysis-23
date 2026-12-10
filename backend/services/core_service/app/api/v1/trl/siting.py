"""
Where a trade stands in the city's layers (GIS phase G3, docs/TRL_GIS_PLAN.md): the road its plot fronts and that road's
width, the master plan's land use there, and places such as schools nearby.

- The fronting road is the nearest within `siting.frontageM` of the plot, a surveyed one before an approximate one, and the one
  the address names before another.
- A typed width that would give a different fee from the map's sends the application to the desk with the reason.
- What an officer measures at the place is the width the fee follows, and a difference is listed for Town Planning.
- Nothing approximate ever refuses an application.
"""
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import today
from app.db.gis_models import GisFeature, GisGeometry
from app.db.trl_models import TrlRoadCheck

from . import places
from .common import audit, get_setting
from .licensing import quote_fee

#: how far around a point places are looked for
PLACES_WITHIN_M = 1000


async def _around(db: AsyncSession, tenant_id: str, layer: str, lng: float, lat: float, metres: float) -> List[GisFeature]:
    dx, dy = metres / geo.m_per_deg_lng(lat), metres / geo.M_PER_DEG_LAT
    F = GisFeature
    return list((await db.execute(select(F).where(F.tenant_id == tenant_id, F.layer == layer, F.min_lng <= lng + dx, F.max_lng >= lng - dx,
                                                  F.min_lat <= lat + dy, F.max_lat >= lat - dy))).scalars().all())


async def site_at(db: AsyncSession, tenant_id: str, lng: float, lat: float, road_name: Optional[str] = None) -> Dict[str, Any]:
    settings = await get_setting(db, tenant_id, "siting")
    frontage = float(settings.get("frontageM") or 40)
    named = (road_name or "").strip().lower()

    roads = [(r, geo.line_distance_m(r.geometry, lng, lat)) for r in await _around(db, tenant_id, "ROAD", lng, lat, frontage)]
    roads = sorted((x for x in roads if x[1] <= frontage), key=lambda x: (x[0].is_approximate, (x[0].name or "").lower() != named, x[1]))
    road = None
    if roads:
        r, d = roads[0]
        road = {"name": r.name, "widthFt": round(r.width_ft, 1) if r.width_ft else None, "notified": r.notified, "approximate": r.is_approximate,
                "distanceM": int(round(d))}

    areas = [a for a in await _around(db, tenant_id, "LANDUSE", lng, lat, 1) if geo.contains(a.geometry, lng, lat)]
    # a surveyed area before an approximate one, and the smaller before the larger that holds it
    areas.sort(key=lambda a: (a.is_approximate, (a.max_lng - a.min_lng) * (a.max_lat - a.min_lat)))
    land = None
    if areas:
        names = {u["code"]: u["name"] for u in settings.get("landUses") or []}
        land = {"code": areas[0].kind, "name": names.get(areas[0].kind, (areas[0].kind or "").capitalize()), "approximate": areas[0].is_approximate}

    near: Dict[str, float] = {}
    rough = False
    for p in await _around(db, tenant_id, "PLACE", lng, lat, PLACES_WITHIN_M):
        c = p.geometry.get("coordinates") or []
        if len(c) >= 2:
            d = geo.distance_m((lng, lat), (c[0], c[1]))
            if d <= PLACES_WITHIN_M and (p.kind not in near or d < near[p.kind]):
                near[p.kind], rough = d, rough or p.is_approximate
    return {"road": road, "landUse": land, "onNotifiedStreet": road["notified"] if road else None, "near": near, "nearApproximate": rough}


async def property_point(db: AsyncSession, tenant_id: str, prop) -> Optional[Tuple[float, float]]:
    """The plot's own position (lng, lat): the property's point, else its parcel's centre."""
    if prop.latitude is not None and prop.longitude is not None and not prop.location_pending:
        return (prop.longitude, prop.latitude)
    shape = await db.scalar(select(GisGeometry.geometry).where(GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "PARCEL",
                                                               GisGeometry.ref_id == prop.id))
    return geo.centroid(shape) if shape else None


async def site_of_property(db: AsyncSession, tenant_id: str, prop, road_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if prop is None:
        return None
    at = await property_point(db, tenant_id, prop)
    return await site_at(db, tenant_id, at[0], at[1], road_name) if at else None


def ft(width: float) -> str:
    return f"{int(width)} ft" if float(width).is_integer() else f"{width:g} ft"


async def same_fee(db: AsyncSession, tenant_id: str, cls, area: float, units: int, msme: bool, a: float, b: float) -> bool:
    """Whether two road widths charge the same: both fall in one band of the fee schedule."""
    fees = [(await quote_fee(db, tenant_id, kind="NEW", cls=cls, area=area, width=w, units=units, msme=msme))[0]["total"] for w in (a, b)]
    return fees[0] == fees[1]


async def width_reason(db: AsyncSession, tenant_id: str, cls, area: float, units: int, msme: bool, typed: float,
                       site: Optional[Dict]) -> Optional[str]:
    """Why a typed road width sends the application to the desk, or nothing."""
    road = (site or {}).get("road")
    if cls is None or cls.basis != "AREA_ROAD" or not road or not road["widthFt"] or typed <= 0 or area <= 0:
        return None
    if road["approximate"] and not (await get_setting(db, tenant_id, "siting")).get("approximateRoadToDesk", True):
        return None
    if await same_fee(db, tenant_id, cls, area, units, msme, typed, road["widthFt"]):
        return None
    about = "about " if road["approximate"] else ""
    return (f"The map shows {road['name'] or 'the road here'} as {about}{ft(road['widthFt'])} and the application gives {ft(typed)}, which changes the fee. "
            f"The licensing section checks the width.")


async def road_check(db: AsyncSession, tenant_id: str, kind: str, ref_id: str) -> Optional[TrlRoadCheck]:
    return await db.scalar(select(TrlRoadCheck).where(TrlRoadCheck.tenant_id == tenant_id, TrlRoadCheck.ref_kind == kind, TrlRoadCheck.ref_id == ref_id))


async def keep_road(db: AsyncSession, tenant_id: str, kind: str, ref_id: str, ref_no: str, ward_id: str, road_name: Optional[str], typed: float,
                    site: Optional[Dict]) -> TrlRoadCheck:
    """Keeps what was typed and what the map said, once for each record."""
    row = await road_check(db, tenant_id, kind, ref_id)
    road = (site or {}).get("road") or {}
    if row is None:
        row = TrlRoadCheck(tenant_id=tenant_id, ref_kind=kind, ref_id=ref_id, ref_no=ref_no, ward_id=ward_id, road_name=road_name or road.get("name"),
                           typed_ft=typed or None, map_ft=road.get("widthFt"), map_approximate=bool(road.get("approximate")))
        db.add(row)
    return row


def measure(row: TrlRoadCheck, width: float, actor: str) -> None:
    row.measured_ft, row.measured_by, row.measured_on = width, actor, today()


async def desk_checks(db: AsyncSession, app, cls, site: Optional[Dict]) -> List[Dict[str, Any]]:
    """What the city's layers say about an application, for its note sheet."""
    def check(state: str, what: str, text: str) -> Dict[str, Any]:
        return {"state": state, "what": what, "text": text, "items": []}

    out: List[Dict[str, Any]] = []
    road, land = (site or {}).get("road"), (site or {}).get("landUse")
    if cls is not None and cls.basis == "AREA_ROAD":
        row = await road_check(db, app.tenant_id, "APPLICATION", app.id)
        about = "about " if road and road["approximate"] else ""
        if row is not None and row.measured_ft:
            out.append(check("ok", "Road width", f"Measured {ft(row.measured_ft)} on {row.measured_on.day} {row.measured_on:%b %Y}; the fee follows it."))
        elif road and road["widthFt"]:
            same = await same_fee(db, app.tenant_id, cls, app.area_sqft, app.units, app.is_msme, app.road_width_ft, road["widthFt"])
            out.append(check("ok" if same else "wait", "Road width",
                             f"The map shows {road['name'] or 'this road'} as {about}{ft(road['widthFt'])}; the application gives {ft(app.road_width_ft)}."
                             + ("" if same else " The fee differs: have the width measured.")))
        else:
            out.append(check("na", "Road width", "No road width on the map here. Have it measured at the visit."))
    if land:
        out.append(check("info", "Land use", f"{land['name']} on the master plan{', approximately' if land['approximate'] else ''}."))
    return out


async def measured_at_trade(db: AsyncSession, ctx, est, width: float) -> str:
    """
    The width measured at a licensed trade's road: the trade's record takes it, so the next renewal is charged on it, and a
    difference is listed for Town Planning.
    """
    spot = (await places.resolve(db, ctx.tenant_id, "ESTABLISHMENT", [places.est_ref(est)])).get(est.id)
    site = await site_at(db, ctx.tenant_id, spot.lng, spot.lat, est.road_name) if spot and not spot.approximate else None
    row = await keep_road(db, ctx.tenant_id, "ESTABLISHMENT", est.id, est.licence_no, est.ward_id, est.road_name, est.road_width_ft, site)
    measure(row, width, ctx.username)
    before, est.road_width_ft = est.road_width_ft, width
    if before == width:
        return f"Road width confirmed at {ft(width)}."
    audit(db, ctx, "ROAD_MEASURED", "establishment", est.id, {"roadWidthFt": before}, {"roadWidthFt": width})
    return f"Road width recorded as {ft(width)}, not {ft(before)}: the next renewal is charged on it."

