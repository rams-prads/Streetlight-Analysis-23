"""
What each City Map layer draws, as GeoJSON features. Module data comes from the modules' own queries (the same functions behind
their own map screens: ptx.reports.gis_layer_data, water.reports.gis_layer_data), so the City Map and the module maps can never
disagree. Shapes come from the platform geometry store (GisGeometry).
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.common import bulk_balances as ptx_bulk_balances, locality_map, ward_maps
from app.api.v1.ptx.reports import gis_layer_data as ptx_layer_data
from app.api.v1.water.common import dues_summary as water_dues_summary
from app.api.v1.water.connections import bulk_balances as water_bulk_balances
from app.api.v1.water.property_link import _my_properties, _on_property, link_enabled
from app.api.v1.water.reports import gis_layer_data as water_layer_data
from app.core import geo
from app.core.ptx_calc import DUES_BUCKETS as PTX_BUCKETS, money, payment_status as ptx_status
from app.core.redis import redis_client
from app.core.water_calc import payment_status as water_status
from app.db.gis_models import GisGeometry
from app.db.ptx_models import PtxFootprint, PtxProperty
from app.db.water_models import WaterComplaint, WaterConnection, utcnow

from .context import GisContext

STOREY_HEIGHT_M = 3.2
Feature = Dict[str, Any]


def feature(fid: str, geometry: Optional[dict], props: Dict[str, Any]) -> Optional[Feature]:
    if not geometry:
        return None
    return {"type": "Feature", "id": fid, "geometry": geometry, "properties": {"id": fid, **props}}


def point(lng: Optional[float], lat: Optional[float]) -> Optional[dict]:
    if lng is None or lat is None:
        return None
    return {"type": "Point", "coordinates": [round(lng, 7), round(lat, 7)]}


def _amount(value) -> float:
    return float(money(value or 0))


def _tax_due(bal: Dict[str, Decimal]) -> float:
    return _amount(sum((max(bal.get(b, Decimal("0")), Decimal("0")) for b in PTX_BUCKETS), Decimal("0")))


def _complaint_state(c: WaterComplaint, now) -> str:
    if c.status == "CLOSED":
        return "CLOSED"
    return "OVERDUE" if c.sla_due_at and now > c.sla_due_at else "OPEN"


# ------------------------------------------------------------------------------------------------
# Boundaries (shared by everyone signed in to the city; Town Planning will own them, SRS 4.2)
# ------------------------------------------------------------------------------------------------

async def shapes(db: AsyncSession, gctx: GisContext, kind: str) -> List[Feature]:
    """Ward, zone or locality outlines with their names. Cached: they change only when shapes are imported or redrawn."""
    key = f"{gctx.cache_scope}:gis:{kind}"
    cached = await redis_client.get(key)
    if cached is not None:
        return cached
    rows = (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == kind))).scalars().all()
    wards, zones = await ward_maps(db, gctx.tenant_id)
    locs = await locality_map(db, gctx.tenant_id) if kind == "LOCALITY" else {}
    out: List[Feature] = []
    for g in rows:
        if kind == "WARD" and g.ref_id in wards:
            w = wards[g.ref_id]
            props = {"wardId": g.ref_id, "wardNumber": w["wardNumber"], "wardName": w["wardName"], "zoneName": w["zoneName"],
                     "label": f"Ward {w['wardNumber']} · {w['wardName']}"}
        elif kind == "ZONE" and g.ref_id in zones:
            z = zones[g.ref_id]
            props = {"zoneId": g.ref_id, "zoneCode": z["zoneCode"], "zoneName": z["zoneName"], "label": z["zoneName"]}
        elif kind == "LOCALITY" and g.ref_id in locs:
            loc = locs[g.ref_id]
            props = {"localityId": g.ref_id, "wardId": loc["wardId"], "name": loc["name"], "code": loc["code"], "label": loc["name"]}
        else:
            continue
        f = feature(f"{kind.lower()}:{g.ref_id}", g.geometry, {**props, "approximate": g.is_approximate})
        if f:
            out.append(f)
    out.sort(key=lambda f: str(f["properties"].get("wardNumber") or f["properties"].get("label")))
    await redis_client.set(key, out, expire_seconds=600)
    return out


async def zones(db, gctx):
    return await shapes(db, gctx, "ZONE")


async def wards(db, gctx):
    return await shapes(db, gctx, "WARD")


async def localities(db, gctx):
    return await shapes(db, gctx, "LOCALITY")


# ------------------------------------------------------------------------------------------------
# Property Tax (Module 1)
# ------------------------------------------------------------------------------------------------

async def _ptx(db: AsyncSession, gctx: GisContext) -> Dict:
    return await gctx.once("ptx", lambda: ptx_layer_data(db, gctx.ptx))


async def ptx_properties(db, gctx) -> List[Feature]:
    data = await _ptx(db, gctx)
    return [f for f in (feature(f"property:{p['upin']}", point(p["lng"], p["lat"]), {
        "upin": p["upin"], "address": p["address"], "wardId": p.get("wardId"), "wardNumber": p["wardNumber"],
        "paymentStatus": p["paymentStatus"], "totalDue": p["totalDue"], "label": p["upin"]}) for p in data["properties"]) if f]


async def ptx_parcels(db, gctx) -> List[Feature]:
    data = await _ptx(db, gctx)
    by_upin = {p["upin"]: p for p in data["properties"]}
    rows = (await db.execute(select(GisGeometry, PtxProperty.upin).join(PtxProperty, PtxProperty.id == GisGeometry.ref_id).where(
        GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == "PARCEL", PtxProperty.tenant_id == gctx.tenant_id))).all()
    out = []
    for g, upin in rows:
        p = by_upin.get(upin)  # only properties the user may see (their area, active, located)
        if p:
            out.append(feature(f"parcel:{upin}", g.geometry, {
                "upin": upin, "address": p["address"], "wardId": p.get("wardId"), "wardNumber": p["wardNumber"],
                "paymentStatus": p["paymentStatus"], "totalDue": p["totalDue"], "approximate": g.is_approximate, "label": upin}))
    return [f for f in out if f]


async def ptx_footprints(db, gctx) -> List[Feature]:
    data = await _ptx(db, gctx)
    mismatch = {m["footprintId"] for m in data["areaMismatch"]}
    stmt = select(GisGeometry, PtxFootprint).join(PtxFootprint, PtxFootprint.id == GisGeometry.ref_id).where(
        GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == "FOOTPRINT", PtxFootprint.tenant_id == gctx.tenant_id,
        PtxFootprint.verification_status != "NOT_A_BUILDING")
    if gctx.ptx.allowed_ward_ids is not None:
        stmt = stmt.where(gctx.ptx.ward_filter(PtxFootprint.ward_id))
    rows = (await db.execute(stmt)).all()
    upins = dict((await db.execute(select(PtxProperty.id, PtxProperty.upin).where(
        PtxProperty.id.in_([fp.property_id for _, fp in rows if fp.property_id] or ["__none__"])))).all())
    out = []
    for g, fp in rows:
        state = "UNASSESSED" if not fp.property_id else "MISMATCH" if fp.id in mismatch else "ASSESSED"
        out.append(feature(f"footprint:{fp.id}", g.geometry, {
            "ref": fp.footprint_ref, "upin": upins.get(fp.property_id), "wardId": fp.ward_id, "floors": fp.floors_seen,
            "heightM": round((fp.floors_seen or 1) * STOREY_HEIGHT_M, 1), "mapSqft": _amount(fp.map_builtup_sqft), "state": state,
            "approximate": g.is_approximate, "label": fp.footprint_ref}))
    return [f for f in out if f]


async def ptx_unassessed(db, gctx) -> List[Feature]:
    data = await _ptx(db, gctx)
    return [f for f in (feature(f"unassessed:{u['footprintId']}", point(u["lng"], u["lat"]), {
        "ref": u["ref"], "wardId": u["wardId"], "wardNumber": u["wardNumber"], "mapSqft": u["mapSqft"], "status": u["status"],
        "label": u["ref"]}) for u in data["unassessed"]) if f]


async def ptx_mismatch(db, gctx) -> List[Feature]:
    data = await _ptx(db, gctx)
    return [f for f in (feature(f"mismatch:{m['footprintId']}", point(m["lng"], m["lat"]), {
        "upin": m["upin"], "mapSqft": m["mapSqft"], "recordedSqft": m["recordedSqft"], "differencePercent": m["differencePercent"],
        "label": m["upin"] or "Building"}) for m in data["areaMismatch"]) if f]


# ------------------------------------------------------------------------------------------------
# Water & Sewerage (Module 2)
# ------------------------------------------------------------------------------------------------

async def _wtr(db: AsyncSession, gctx: GisContext) -> Dict:
    return await gctx.once("wtr", lambda: water_layer_data(db, gctx.water))


async def wtr_connections(db, gctx) -> List[Feature]:
    data = await _wtr(db, gctx)
    return [f for f in (feature(f"connection:{c['consumerNo']}", point(c["lng"], c["lat"]), {
        "consumerNo": c["consumerNo"], "consumerName": c["consumerName"], "address": c.get("address"), "upin": c.get("upin"),
        "wardId": c.get("wardId"), "category": c["category"], "status": c["status"], "paymentStatus": c["paymentStatus"],
        "totalDue": c["totalDue"], "label": c["consumerNo"]}) for c in data["connections"]) if f]


async def wtr_complaints(db, gctx) -> List[Feature]:
    data = await _wtr(db, gctx)
    return [f for f in (feature(f"complaint:{c['complaintNo']}", point(c["lng"], c["lat"]), {
        "complaintNo": c["complaintNo"], "type": c["type"], "status": c["status"],
        "state": "CLOSED" if c["status"] == "CLOSED" else "OVERDUE" if c["overdue"] else "OPEN", "label": c["complaintNo"]})
        for c in data["complaints"]) if f]


async def wtr_illegal(db, gctx) -> List[Feature]:
    data = await _wtr(db, gctx)
    return [f for f in (feature(f"illegal:{c['caseNo']}", point(c["lng"], c["lat"]), {
        "caseNo": c["caseNo"], "status": c["status"], "label": c["caseNo"]}) for c in data["illegalCases"]) if f]


# ------------------------------------------------------------------------------------------------
# The citizen's own places: their properties (Property Tax), the water connections on them and their complaints
# ------------------------------------------------------------------------------------------------

async def citizen_places(db: AsyncSession, gctx: GisContext) -> Dict:
    return await gctx.once("mine", lambda: _citizen_places(db, gctx))


async def _citizen_places(db: AsyncSession, gctx: GisContext) -> Dict:
    ctx = gctx.ptx or gctx.water
    if ctx is None:
        return {"linkEnabled": False, "properties": []}
    links = await _my_properties(db, ctx)
    linked = gctx.water is not None and await link_enabled(db, gctx.tenant_id)
    props = [p for _, p in links]
    tax = await ptx_bulk_balances(db, gctx.tenant_id, [p.id for p in props]) if props else {}
    parcels = {g.ref_id: g for g in (await db.execute(select(GisGeometry).where(
        GisGeometry.tenant_id == gctx.tenant_id, GisGeometry.kind == "PARCEL",
        GisGeometry.ref_id.in_([p.id for p in props] or ["__none__"])))).scalars().all()}
    ward_info, _ = await ward_maps(db, gctx.tenant_id)
    now = utcnow()
    out = []
    for link, prop in links:
        lat = None if prop.location_pending else prop.latitude
        lng = None if prop.location_pending else prop.longitude
        conns = []
        if linked:
            conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == gctx.tenant_id, WaterConnection.status != "CLOSED",
                                                                    _on_property(prop)).order_by(WaterConnection.consumer_no))).scalars().all()
        wbal = await water_bulk_balances(db, gctx.tenant_id, [c.id for c in conns]) if conns else {}
        complaints = (await db.execute(select(WaterComplaint).where(
            WaterComplaint.tenant_id == gctx.tenant_id, WaterComplaint.connection_id.in_([c.id for c in conns] or ["__none__"]))
            .order_by(WaterComplaint.created_at.desc()).limit(20))).scalars().all()
        by_id = {c.id: c for c in conns}
        parcel = parcels.get(prop.id)
        bal = tax.get(prop.id) or {}
        w = ward_info.get(prop.ward_id) or {}
        out.append({
            "upin": prop.upin, "oldAssessmentNo": prop.old_assessment_no, "doorNo": prop.door_no, "address": prop.address,
            "wardId": prop.ward_id, "wardNumber": w.get("wardNumber"), "wardName": w.get("wardName"), "lat": lat, "lng": lng,
            "geometry": parcel.geometry if parcel and lat is not None else None, "approximate": bool(parcel and parcel.is_approximate),
            "relation": link.relation, "taxDue": _tax_due(bal), "taxStatus": ptx_status(bal) if bal else "PAID",
            "connections": [{
                "consumerNo": c.consumer_no, "consumerName": c.consumer_name, "status": c.status, "category": c.category_code,
                "isMetered": c.is_metered, "lat": c.latitude if c.latitude is not None else lat,
                "lng": c.longitude if c.longitude is not None else lng, "dues": water_dues_summary(wbal[c.id]),
                "paymentStatus": water_status(wbal[c.id])} for c in conns],
            "complaints": [{
                "complaintNo": c.complaint_no, "type": c.complaint_type, "status": c.status, "state": _complaint_state(c, now),
                "consumerNo": by_id[c.connection_id].consumer_no if c.connection_id in by_id else None,
                "lat": c.latitude if c.latitude is not None else lat, "lng": c.longitude if c.longitude is not None else lng,
                "createdAt": c.created_at.isoformat() if c.created_at else None} for c in complaints],
        })
    return {"linkEnabled": linked, "properties": out}


async def my_properties(db, gctx) -> List[Feature]:
    places = await citizen_places(db, gctx)
    return [f for f in (feature(f"my-property:{p['upin']}", p["geometry"] or point(p["lng"], p["lat"]), {
        "upin": p["upin"], "address": p["address"], "wardNumber": p["wardNumber"], "taxDue": p["taxDue"],
        "paymentStatus": p["taxStatus"], "approximate": p["approximate"], "consumerNos": [c["consumerNo"] for c in p["connections"]],
        "label": p["doorNo"] or p["upin"]}) for p in places["properties"]) if f]


async def my_connections(db, gctx) -> List[Feature]:
    places = await citizen_places(db, gctx)
    return [f for p in places["properties"] for f in (feature(f"my-connection:{c['consumerNo']}", point(c["lng"], c["lat"]), {
        "consumerNo": c["consumerNo"], "upin": p["upin"], "status": c["status"], "paymentStatus": c["paymentStatus"],
        "netPayable": c["dues"]["netPayable"], "label": c["consumerNo"]}) for c in p["connections"]) if f]


async def my_complaints(db, gctx) -> List[Feature]:
    places = await citizen_places(db, gctx)
    return [f for p in places["properties"] for f in (feature(f"my-complaint:{c['complaintNo']}", point(c["lng"], c["lat"]), {
        "complaintNo": c["complaintNo"], "type": c["type"], "status": c["status"], "state": c["state"],
        "consumerNo": c["consumerNo"], "label": c["complaintNo"]}) for c in p["complaints"]) if f]


def bbox_of(features: List[Feature]) -> Optional[geo.BBox]:
    return geo.merge_bbox(geo.bbox(f["geometry"]) for f in features)
