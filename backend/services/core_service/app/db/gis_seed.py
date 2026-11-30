"""
Approximate outlines for the City Map, where the city has not yet loaded surveyed shapes.

Nothing here is invented from thin air: every outline is drawn from what is already on record.
- A land parcel is a rectangle of the property's recorded site area, centred on its recorded location.
- A building footprint is a square of its mapped built-up area divided by the floors seen.
- A ward, locality or zone is the outline around its own properties, connections and footprints, with a margin.

Every such shape is marked `is_approximate` and the map labels it "approximate outline". A shape imported from the city's GIS
(POST /api/v1/gis/import) replaces it and is never touched here again. Runs at start-up and is safe to run again: approximate
shapes are redrawn so they follow new records, and records that are gone lose their shape.
"""
import logging
import math
from collections import defaultdict
from typing import Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.gis_models import GisGeometry
from app.db.models import Locality, Ward
from app.db.ptx_models import PtxFootprint, PtxProperty
from app.db.water_models import WaterConnection

logger = logging.getLogger("urban-gis")

SQYD_TO_M2 = 0.836127
SQFT_TO_M2 = 0.092903
DEFAULT_PLOT_M2 = 150.0
WARD_PAD_M, LOCALITY_PAD_M, ZONE_PAD_M = 120.0, 60.0, 200.0
SOURCE = "DEMO_APPROX"


def _parcel(lng: float, lat: float, site_sqyd: float) -> dict:
    area = float(site_sqyd or 0) * SQYD_TO_M2 or DEFAULT_PLOT_M2
    width = math.sqrt(area / 1.3)
    return geo.rectangle(lng, lat, width, width * 1.3)


def _footprint(lng: float, lat: float, builtup_sqft: float, floors: int) -> dict:
    side = math.sqrt(max(float(builtup_sqft or 0) * SQFT_TO_M2 / max(floors or 1, 1), 20.0))
    return geo.rectangle(lng, lat, side, side)


async def seed_gis_data(db: AsyncSession) -> int:
    """Draws the approximate outlines for every city that has wards. Returns how many shapes were written or redrawn."""
    tenants = (await db.execute(select(Ward.tenant_id).distinct())).scalars().all()
    written = 0
    for tenant_id in tenants:
        written += await draw_approximate_outlines(db, tenant_id)
    await db.commit()
    if written:
        logger.info("City Map: %s approximate outlines drawn", written)
    return written


async def draw_approximate_outlines(db: AsyncSession, tenant_id: str) -> int:
    existing: Dict[Tuple[str, str], GisGeometry] = {
        (g.kind, g.ref_id): g for g in (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == tenant_id))).scalars().all()
    }
    wanted: Dict[Tuple[str, str], dict] = {}
    ward_pts: Dict[str, List[geo.Point]] = defaultdict(list)
    loc_pts: Dict[str, List[geo.Point]] = defaultdict(list)

    props = (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE",
                                                        PtxProperty.latitude.isnot(None), PtxProperty.longitude.isnot(None),
                                                        PtxProperty.location_pending.is_(False)))).scalars().all()
    for p in props:
        wanted[("PARCEL", p.id)] = _parcel(p.longitude, p.latitude, p.site_area_sqyd)
        ward_pts[p.ward_id].append((p.longitude, p.latitude))
        if p.locality_id:
            loc_pts[p.locality_id].append((p.longitude, p.latitude))

    for f in (await db.execute(select(PtxFootprint).where(PtxFootprint.tenant_id == tenant_id))).scalars().all():
        if f.verification_status == "NOT_A_BUILDING":
            continue
        wanted[("FOOTPRINT", f.id)] = _footprint(f.longitude, f.latitude, f.map_builtup_sqft, f.floors_seen)
        if f.ward_id:
            ward_pts[f.ward_id].append((f.longitude, f.latitude))

    for ward_id, lat, lng in (await db.execute(select(WaterConnection.ward_id, WaterConnection.latitude, WaterConnection.longitude).where(
            WaterConnection.tenant_id == tenant_id, WaterConnection.latitude.isnot(None), WaterConnection.longitude.isnot(None)))).all():
        if ward_id:
            ward_pts[ward_id].append((lng, lat))

    zone_pts: Dict[str, List[geo.Point]] = defaultdict(list)
    for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id))).scalars().all():
        pts = ward_pts.get(w.id) or []
        if pts:  # a ward with nothing on the map yet gets no outline rather than a made-up one
            wanted[("WARD", w.id)] = geo.padded_outline(pts, WARD_PAD_M)
            if w.zone_id:
                zone_pts[w.zone_id].extend(pts)
    for zone_id, pts in zone_pts.items():
        wanted[("ZONE", zone_id)] = geo.padded_outline(pts, ZONE_PAD_M)
    for loc in (await db.execute(select(Locality.id).where(Locality.tenant_id == tenant_id))).scalars().all():
        if loc_pts.get(loc):
            wanted[("LOCALITY", loc)] = geo.padded_outline(loc_pts[loc], LOCALITY_PAD_M)

    written = 0
    for (kind, ref_id), shape in wanted.items():
        row = existing.get((kind, ref_id))
        if row is not None and not row.is_approximate:
            continue  # a surveyed (imported) shape always wins
        box = geo.bbox(shape)
        if row is None:
            db.add(GisGeometry(tenant_id=tenant_id, kind=kind, ref_id=ref_id, geometry=shape, min_lng=box[0], min_lat=box[1],
                               max_lng=box[2], max_lat=box[3], source=SOURCE, is_approximate=True, updated_by="system"))
            written += 1
        elif row.geometry != shape:
            row.geometry, row.min_lng, row.min_lat, row.max_lng, row.max_lat = shape, box[0], box[1], box[2], box[3]
            written += 1
    for key, row in existing.items():
        if row.is_approximate and key not in wanted:
            await db.delete(row)
            written += 1
    return written
