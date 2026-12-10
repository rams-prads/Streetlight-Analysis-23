"""
Where vending zones lie and what applies at a point (GIS phase G4, docs/TRL_GIS_PLAN.md). One answer used by the street
officer's phone, an enforcement record and the City Map's click card.

An outline that is only approximate is shown and said to be so, and never suggests a fine.
"""
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import loads
from app.db.trl_models import TrlSpotPlace, TrlVendor, TrlVendZone, TrlZoneShape

from .common import get_setting

KIND_TEXT = {"FREE": "Free to vend", "RESTRICTED": "Restricted", "NONE": "No vending"}


async def shapes(db: AsyncSession, tenant_id: str) -> Dict[str, Tuple[TrlZoneShape, dict]]:
    """Every zone with an outline: zone id to its row and GeoJSON."""
    rows = (await db.execute(select(TrlZoneShape).where(TrlZoneShape.tenant_id == tenant_id))).scalars().all()
    return {r.zone_id: (r, loads(r.geometry_json, {})) for r in rows}


async def zones(db: AsyncSession, tenant_id: str) -> Dict[str, TrlVendZone]:
    rows = (await db.execute(select(TrlVendZone).where(TrlVendZone.tenant_id == tenant_id, TrlVendZone.is_active.is_(True)))).scalars().all()
    return {z.id: z for z in rows}


async def held(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    """Certified vendors by zone: the spots taken."""
    return dict((await db.execute(select(TrlVendor.zone_id, func.count(TrlVendor.id)).where(
        TrlVendor.tenant_id == tenant_id, TrlVendor.status == "CERTIFIED").group_by(TrlVendor.zone_id))).all())


async def spot_places(db: AsyncSession, tenant_id: str, zone_id: Optional[str] = None) -> List[TrlSpotPlace]:
    stmt = select(TrlSpotPlace).where(TrlSpotPlace.tenant_id == tenant_id)
    if zone_id:
        stmt = stmt.where(TrlSpotPlace.zone_id == zone_id)
    return list((await db.execute(stmt.order_by(TrlSpotPlace.zone_id, TrlSpotPlace.spot_no))).scalars().all())


def zone_card(z: TrlVendZone, taken: int, row: TrlZoneShape) -> Dict[str, Any]:
    return {"code": z.code, "name": z.name, "kind": z.kind, "kindText": KIND_TEXT.get(z.kind, z.kind), "hours": z.hours, "spots": z.spots,
            "held": taken, "free": max(z.spots - taken, 0), "approximate": row.approximate, "source": row.source}


async def zone_at(db: AsyncSession, tenant_id: str, lng: float, lat: float) -> Optional[Dict[str, Any]]:
    """
    The zone a point is in, a no-vending one first where outlines overlap; else the nearest within `map.nearZoneM`.
    `inside` says which, `distanceM` how far.
    """
    near = float((await get_setting(db, tenant_id, "map")).get("nearZoneM") or 200)
    all_zones = await zones(db, tenant_id)
    found = []
    for zone_id, (row, shape) in (await shapes(db, tenant_id)).items():
        z = all_zones.get(zone_id)
        if z is None:
            continue
        d = geo.distance_to_m(shape, lng, lat)
        if d <= near:
            found.append((d, 0 if z.kind == "NONE" else 1, z.code, z, row))
    if not found:
        return None
    d, _, _, z, row = sorted(found, key=lambda f: f[:3])[0]
    taken = (await held(db, tenant_id)).get(z.id, 0)
    return {**zone_card(z, taken, row), "id": z.id, "inside": d == 0, "distanceM": int(round(d))}


async def here(db: AsyncSession, tenant_id: str, lng: float, lat: float, vendor: Optional[TrlVendor] = None) -> Dict[str, Any]:
    """What applies where an officer stands, and for a vendor, whether they are inside their own zone."""
    settings = await get_setting(db, tenant_id, "map")
    slack = float(settings.get("spotSlackM") or 15)
    zone = await zone_at(db, tenant_id, lng, lat)
    notes: List[str] = []
    fine = None
    if zone is None:
        notes.append("No vending zone is marked near here.")
    elif zone["inside"] and zone["kind"] == "NONE":
        notes.append(f"This is {zone['name']}, a no-vending zone: {zone['hours']}.")
        if not zone["approximate"]:
            fine = "NO_VENDING_ZONE"
    elif zone["inside"]:
        notes.append(f"In {zone['name']}, {zone['kindText'].lower()}, {zone['hours']}. {zone['held']} of {zone['spots']} spots held.")
    else:
        notes.append(f"{zone['distanceM']} m outside {zone['name']}, {zone['kindText'].lower()}.")

    who = None
    if vendor is not None:
        own = await db.get(TrlVendZone, vendor.zone_id) if vendor.zone_id else None
        who = {"surveyNo": vendor.survey_no, "covNo": vendor.cov_no, "name": vendor.name, "status": vendor.status,
               "zone": {"code": own.code, "name": own.name} if own else None, "spotNo": vendor.spot_no, "inOwnZone": None,
               "fromZoneM": None, "fromSpotM": None}
        if vendor.status != "CERTIFIED":
            notes.append(f"{vendor.name} holds no certificate of vending.")
        elif own is not None:
            outline = (await shapes(db, tenant_id)).get(own.id)
            if outline:
                d = geo.distance_to_m(outline[1], lng, lat)
                who["inOwnZone"], who["fromZoneM"] = d <= slack, int(round(d))
                if d > slack:
                    notes.append(f"{vendor.name}'s spot {vendor.spot_no} is in {own.name}, {int(round(d))} m away.")
            number = int(vendor.spot_no) if (vendor.spot_no or "").isdigit() else None
            spot = next((s for s in await spot_places(db, tenant_id, own.id) if s.spot_no == number), None)
            if spot:
                who["fromSpotM"] = int(round(geo.distance_m((lng, lat), (spot.longitude, spot.latitude))))
    if (zone and zone["approximate"]) or (who and who["inOwnZone"] is False and zone and zone["approximate"]):
        notes.append("The outline is only approximate: check on the ground before acting on it.")
    return {"zone": zone, "vendor": who, "notes": notes, "fineCode": fine}
