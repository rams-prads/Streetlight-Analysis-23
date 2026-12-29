"""
What each City Map layer draws, as GeoJSON features. Module data comes from the modules' own queries (the same functions behind
their own map screens: ptx.reports.gis_layer_data, water.reports.gis_layer_data), so the City Map and the module maps can never
disagree. Shapes come from the platform geometry store (GisGeometry).
"""
import datetime
import json
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.common import bulk_balances as ptx_bulk_balances, locality_map, ward_maps
from app.api.v1.ptx.reports import gis_layer_data as ptx_layer_data
from app.api.v1.trl import places as trl_places, vend_geo
from app.api.v1.trl.common import get_setting as trl_setting
from app.api.v1.trl.oversight import OPEN_SUSPECTS, ward_rows as trl_ward_rows
from app.api.v1.tpl.cases import FLOWS as PLANNING_KINDS, WAITS_TEXT
from app.api.v1.tpl.layouts import PUBLIC_STATES
from app.api.v1.tpl.shapes import on_day
from app.api.v1.tpl.rules import rules_on
from app.api.v1.uch.common import get_setting as uch_setting, local_now, named, when_text
from app.api.v1.uch.parking import inside_now
from app.api.v1.uch.roads import EVENT_TEXT
from app.api.v1.water.common import dues_summary as water_dues_summary, get_setting as water_setting
from app.api.v1.water.connections import bulk_balances as water_bulk_balances
from app.api.v1.water.losses import open_fault_points
from app.api.v1.water.network import KINDS, areas_of, asset_dict, fire_hydrants
from app.api.v1.water.property_link import _my_properties, _on_property, link_enabled
from app.api.v1.water.reports import gis_layer_data as water_layer_data
from app.core import geo
from app.core.module_kit import today
from app.core.ptx_calc import DUES_BUCKETS as PTX_BUCKETS, money, payment_status as ptx_status
from app.core.redis import redis_client
from app.core.tpl_calc import reach_of
from app.core.trl_calc import renewal_year
from app.core.water_calc import payment_status as water_status
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmRain
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncCase, FncStation
from app.db.gis_models import GisFeature, GisGeometry
from app.db.ptx_models import PtxFootprint, PtxProperty
from app.db.trl_models import (TrlApplication, TrlCitizenLink, TrlEstablishment, TrlMobileUnit, TrlPlace, TrlSuspect,
                               TrlTradeCategory, TrlVendAction, TrlVendor)
from app.db.tpl_land_models import TplPlot, TplSite
from app.db.tpl_models import TplArea, TplCase, TplPlanFeature
from app.db.uch_models import UchFine
from app.db.uch_place_models import UchBooking, UchParkPlace, UchRoadEvent, UchSpace
from app.db.water_models import WaterComplaint, WaterConnection, utcnow
from app.db.water_network_models import WaterAsset, WaterBalance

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


async def _network(db, gctx) -> Dict[str, Any]:
    async def read():
        areas = await areas_of(db, gctx.tenant_id)
        rows = (await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == gctx.tenant_id, WaterAsset.status != "RETIRED"))).scalars().all()
        return {"areas": areas, "assets": [asset_dict(x, areas, {}) for x in rows]}
    return await gctx.once("wtr-network", read)


async def wtr_dmas(db, gctx) -> List[Feature]:
    areas = (await _network(db, gctx))["areas"]
    lost = {b.area_id: b for b in (await db.execute(select(WaterBalance).where(WaterBalance.tenant_id == gctx.tenant_id, WaterBalance.loss_percent.is_not(None))
                                                    .order_by(WaterBalance.month))).scalars().all()}  # the latest month of each stays
    alert = float((await water_setting(db, gctx.tenant_id, "losses.rule")).get("alertPercent", 20))
    out = []
    for a in areas.values():
        if a.kind != "DMA" or not a.boundary:
            continue
        b = lost.get(a.id)
        percent = float(b.loss_percent) if b else None
        out.append(feature(f"dma:{a.id}", a.boundary, {
            "code": a.code, "name": a.name, "pressureZone": areas[a.parent_id].name if a.parent_id in areas else None, "lossPercent": percent, "month": b.month if b else None,
            "band": "NONE" if percent is None else "HIGH" if percent > alert else "NEAR" if percent > alert * 0.75 else "GOOD", "approximate": a.is_approximate, "label": a.code}))
    return [f for f in out if f]


async def wtr_pipes(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"pipe:{x['assetNo']}", x["line"], {
        "assetNo": x["assetNo"], "name": x["name"], "sizeMm": x["sizeMm"], "material": x["material"], "laidYear": x["laidYear"], "status": x["status"], "label": x["assetNo"]})
        for x in (await _network(db, gctx))["assets"] if x["kind"] == "PIPE") if f]


async def wtr_assets(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"asset:{x['assetNo']}", point(x["longitude"], x["latitude"]), {
        "assetNo": x["assetNo"], "name": x["name"], "kind": x["kind"], "kindName": KINDS[x["kind"]][0], "status": x["status"], "label": x["assetNo"]})
        for x in (await _network(db, gctx))["assets"] if x["kind"] not in ("PIPE", "HYDRANT")) if f]


async def wtr_faults(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"fault:{x['faultNo']}", point(x["longitude"], x["latitude"]), {
        "faultNo": x["faultNo"], "kind": x["kind"], "complaintNo": x["complaintNo"], "caseNo": x["caseNo"], "pipe": (x["pipe"] or {}).get("name"), "address": x["address"],
        "status": x["status"], "label": x["faultNo"]}) for x in await open_fault_points(db, gctx.tenant_id)) if f]


# ------------------------------------------------------------------------------------------------
# Trade Licences (Module 5). Where each one stands comes from app/api/v1/trl/places.py, the one rule every trade screen uses.
# ------------------------------------------------------------------------------------------------

#: trades the city knows of and still follows: the same three the licensed share counts (trl/oversight.py)
TRL_SHOWN = ("IN_FORCE", "NOT_RENEWED", "SUSPENDED")
#: applications still in progress
TRL_APPS_OPEN = ("WITH_DESK", "RETURNED", "PAYMENT_DUE")


def trade_state(status: str, valid_to, on, opens_on: str) -> str:
    """IN_FORCE, RENEW_DUE (in force, and next year's renewals are open and not yet paid), NOT_RENEWED or SUSPENDED."""
    if status == "IN_FORCE" and renewal_year(status, valid_to, on, opens_on) is not None:
        return "RENEW_DUE"
    return status


async def _trl_trades(db: AsyncSession, gctx: GisContext) -> List[Dict[str, Any]]:
    return await gctx.once("trl-trades", lambda: _load_trl_trades(db, gctx))


async def _load_trl_trades(db: AsyncSession, gctx: GisContext) -> List[Dict[str, Any]]:
    E, C = TrlEstablishment, TrlTradeCategory
    rows = (await db.execute(select(E, C.name).join(C, C.id == E.category_id)
                             .where(E.tenant_id == gctx.tenant_id, E.status.in_(TRL_SHOWN)))).all()
    spots = await trl_places.resolve(db, gctx.tenant_id, "ESTABLISHMENT", [trl_places.est_ref(e) for e, _ in rows])
    opens_on = (await trl_setting(db, gctx.tenant_id, "renewal")).get("opensOn") or "01-01"
    wards_, _ = await ward_maps(db, gctx.tenant_id)
    now = today()
    out = []
    for e, trade in rows:
        s = spots.get(e.id)
        if s is None:
            continue
        out.append({"id": e.id, "licenceNo": e.licence_no, "name": e.name, "owner": e.owner_name, "trade": trade, "status": e.status,
                    "state": trade_state(e.status, e.valid_to, now, opens_on), "validTo": e.valid_to.isoformat() if e.valid_to else None,
                    "wardId": e.ward_id, "wardNumber": (wards_.get(e.ward_id) or {}).get("wardNumber"), "upin": e.property_upin,
                    "propertyId": e.ptx_property_id, "road": e.road_name, "lat": s.lat, "lng": s.lng, "source": s.source,
                    "approximate": s.approximate})
    return out


async def trl_trades(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"trade:{t['licenceNo']}", point(t["lng"], t["lat"]), {
        "licenceNo": t["licenceNo"], "name": t["name"], "trade": t["trade"], "status": t["status"], "state": t["state"],
        "validTo": t["validTo"], "wardId": t["wardId"], "wardNumber": t["wardNumber"], "approximate": t["approximate"],
        "label": t["name"]}) for t in await _trl_trades(db, gctx)) if f]


async def _trl_suspects(db: AsyncSession, gctx: GisContext) -> List[Dict[str, Any]]:
    return await gctx.once("trl-suspects", lambda: _load_trl_suspects(db, gctx))


async def _load_trl_suspects(db: AsyncSession, gctx: GisContext) -> List[Dict[str, Any]]:
    """Places that may be trading without a licence, still being followed up."""
    S, C = TrlSuspect, TrlTradeCategory
    rows = (await db.execute(select(S, C.name).outerjoin(C, C.id == S.category_id)
                             .where(S.tenant_id == gctx.tenant_id, S.status.in_(OPEN_SUSPECTS)))).all()
    likely_at = int((await trl_setting(db, gctx.tenant_id, "reports")).get("likelyAt") or 2)
    spots = await trl_places.resolve(db, gctx.tenant_id, "SUSPECT", [trl_places.suspect_ref(s) for s, _ in rows])
    out = []
    for s, trade in rows:
        sp = spots.get(s.id)
        if sp is None:
            continue
        out.append({"refNo": s.ref_no, "signText": s.sign_text, "trade": trade, "score": s.score, "sources": s.sources, "status": s.status,
                    "level": "LIKELY" if s.score >= likely_at else "POSSIBLE", "wardId": s.ward_id, "door": s.door_no, "road": s.road_name,
                    "upin": s.property_upin, "lat": sp.lat, "lng": sp.lng, "approximate": sp.approximate})
    return out


async def trl_suspects(db, gctx) -> List[Feature]:
    keys = ("refNo", "signText", "trade", "score", "sources", "status", "level", "wardId", "approximate")
    return [f for f in (feature(f"suspect:{t['refNo']}", point(t["lng"], t["lat"]),
                                {**{k: t[k] for k in keys}, "label": t["signText"] or t["refNo"]})
                        for t in await _trl_suspects(db, gctx)) if f]


async def trl_lapsed(db, gctx) -> List[Feature]:
    """Licences not renewed: the same trades the reports count as not renewed."""
    return [f for f in (feature(f"lapsed:{t['licenceNo']}", point(t["lng"], t["lat"]), {
        "licenceNo": t["licenceNo"], "name": t["name"], "trade": t["trade"], "status": t["status"], "state": t["state"],
        "validTo": t["validTo"], "wardId": t["wardId"], "wardNumber": t["wardNumber"], "approximate": t["approximate"],
        "label": t["name"]}) for t in await _trl_trades(db, gctx) if t["status"] == "NOT_RENEWED") if f]


def owed_band(owed: float, most: float) -> str:
    """HIGH for a ward owing two thirds or more of what the worst ward owes, MID from one third, LOW for anything less."""
    if not owed or not most:
        return "NONE"
    return "HIGH" if owed >= most * 2 / 3 else "MID" if owed >= most / 3 else "LOW"


async def trl_lost_fees(db, gctx) -> List[Feature]:
    """Each ward shaded by the fees it has not been paid, as on the Reports page."""
    rows, _ = await gctx.once("trl-wards", lambda: trl_ward_rows(db, gctx.tenant_id))
    by_ward = {r["wardId"]: r for r in rows}
    most = max((r["owed"] for r in rows), default=0)
    out = []
    for f in await wards(db, gctx):
        props = f["properties"]
        r = by_ward.get(props["wardId"])
        owed = r["owed"] if r else 0
        out.append({**f, "id": f"trl-owed:{props['wardId']}", "properties": {
            **props, "id": f"trl-owed:{props['wardId']}", "owed": owed, "notRenewed": r["notRenewed"] if r else 0,
            "band": owed_band(owed, most), "label": f"Ward {props['wardNumber']}"}})
    return out


async def trl_applications(db, gctx) -> List[Feature]:
    A, C = TrlApplication, TrlTradeCategory
    rows = (await db.execute(select(A, C.name).outerjoin(C, C.id == A.category_id)
                             .where(A.tenant_id == gctx.tenant_id, A.status.in_(TRL_APPS_OPEN)))).all()
    own = [a for a, _ in rows if not a.establishment_id]
    spots = await trl_places.resolve(db, gctx.tenant_id, "APPLICATION", [trl_places.app_ref(a) for a in own])
    # a change to a licence already issued stands where its trade stands
    est_ids = [a.establishment_id for a, _ in rows if a.establishment_id]
    if est_ids:
        ests = (await db.execute(select(TrlEstablishment).where(TrlEstablishment.id.in_(est_ids)))).scalars().all()
        by_est = await trl_places.resolve(db, gctx.tenant_id, "ESTABLISHMENT", [trl_places.est_ref(e) for e in ests])
        for a, _ in rows:
            if a.establishment_id in by_est:
                spots[a.id] = by_est[a.establishment_id]
    out = []
    for a, trade in rows:
        sp = spots.get(a.id)
        if sp is None:
            continue
        out.append(feature(f"application:{a.application_no}", point(sp.lng, sp.lat), {
            "applicationNo": a.application_no, "name": a.trade_name, "trade": trade or a.activity, "kind": a.kind, "status": a.status,
            "dueOn": a.due_on.isoformat() if a.due_on else None, "wardId": a.ward_id, "approximate": sp.approximate,
            "label": a.trade_name}))
    return [f for f in out if f]


def share_band(share: Optional[int], good: int) -> str:
    """GOOD at or above the city's good share, FAIR within 15 points of it, LOW below that, NONE with no trades known."""
    if share is None:
        return "NONE"
    return "GOOD" if share >= good else "FAIR" if share >= good - 15 else "LOW"


async def trl_ward_share(db, gctx) -> List[Feature]:
    rows, s = await gctx.once("trl-wards", lambda: trl_ward_rows(db, gctx.tenant_id))
    good = int(s.get("goodSharePercent") or 85)
    by_ward = {r["wardId"]: r for r in rows}
    out = []
    for f in await wards(db, gctx):
        props = f["properties"]
        r = by_ward.get(props["wardId"])
        share = r["share"] if r else None
        out.append({**f, "id": f"trl-ward:{props['wardId']}", "properties": {
            **props, "id": f"trl-ward:{props['wardId']}", "share": share, "band": share_band(share, good), "goodShare": good,
            "inForce": r["inForce"] if r else 0, "notRenewed": r["notRenewed"] if r else 0, "suspended": r["suspended"] if r else 0,
            "likely": r["likely"] if r else 0, "known": r["known"] if r else 0, "owed": r["owed"] if r else 0,
            "label": f"Ward {props['wardNumber']} · {share}% licensed" if share is not None else f"Ward {props['wardNumber']}"}})
    return out


# ---- city layers (GIS phase G3): roads and their widths, the master plan's land use, and places ---------------------------

def width_band(width: Optional[float]) -> str:
    """The width bands trade fees are set by: up to 20 ft, up to 30 ft, over 30 ft."""
    return "UNKNOWN" if not width else "NARROW" if width <= 20 else "MEDIUM" if width <= 30 else "WIDE"


async def _city_features(db, tenant_id: str, layer: str) -> List[GisFeature]:
    return list((await db.execute(select(GisFeature).where(GisFeature.tenant_id == tenant_id, GisFeature.layer == layer))).scalars().all())


async def city_roads(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"road:{r.id}", r.geometry, {
        "name": r.name, "widthFt": r.width_ft, "band": width_band(r.width_ft), "notified": r.notified, "approximate": r.is_approximate,
        "source": r.source, "label": r.name}) for r in await _city_features(db, gctx.tenant_id, "ROAD")) if f]


async def city_landuse(db, gctx) -> List[Feature]:
    uses = {u["code"]: u["name"] for u in (await trl_setting(db, gctx.tenant_id, "siting")).get("landUses") or []}
    return [f for f in (feature(f"landuse:{a.id}", a.geometry, {
        "name": a.name, "use": a.kind, "useName": uses.get(a.kind, a.kind), "approximate": a.is_approximate, "source": a.source,
        "label": a.name or uses.get(a.kind, a.kind)}) for a in await _city_features(db, gctx.tenant_id, "LANDUSE")) if f]


async def city_places(db, gctx) -> List[Feature]:
    return [f for f in (feature(f"place:{x.id}", x.geometry, {
        "name": x.name, "kind": x.kind, "approximate": x.is_approximate, "label": x.name}) for x in await _city_features(db, gctx.tenant_id, "PLACE")) if f]


# ---- street vending (GIS phase G4): zones, their spots, food trucks, and what happened in the street ----------------------

async def trl_vend_zones(db, gctx) -> List[Feature]:
    zones = await vend_geo.zones(db, gctx.tenant_id)
    taken = await vend_geo.held(db, gctx.tenant_id)
    out = []
    for zone_id, (row, shape) in (await vend_geo.shapes(db, gctx.tenant_id)).items():
        z = zones.get(zone_id)
        if z is None:
            continue
        out.append(feature(f"vend-zone:{z.code}", shape, {**vend_geo.zone_card(z, taken.get(z.id, 0), row), "label": z.name}))
    return [f for f in out if f]


async def trl_vend_spots(db, gctx) -> List[Feature]:
    """Each numbered spot of a zone where vending is allowed: who holds it, or that it is vacant."""
    zones = await vend_geo.zones(db, gctx.tenant_id)
    holders = {(v.zone_id, v.spot_no): v for v in (await db.execute(select(TrlVendor).where(
        TrlVendor.tenant_id == gctx.tenant_id, TrlVendor.status == "CERTIFIED"))).scalars().all()}
    out = []
    for s in await vend_geo.spot_places(db, gctx.tenant_id):
        z = zones.get(s.zone_id)
        if z is None or z.kind == "NONE" or s.spot_no > z.spots:
            continue
        v = holders.get((z.id, str(s.spot_no)))
        out.append(feature(f"vend-spot:{z.code}:{s.spot_no}", point(s.longitude, s.latitude), {
            "zone": z.code, "zoneName": z.name, "spot": s.spot_no, "state": "HELD" if v else "VACANT", "holder": v.name if v else None,
            "goods": v.goods if v else None, "approximate": s.source == "SAMPLE", "label": f"Spot {s.spot_no}"}))
    return [f for f in out if f]


async def _placed(db, tenant_id: str, kind: str) -> Dict[str, TrlPlace]:
    return {p.ref_id: p for p in (await db.execute(select(TrlPlace).where(TrlPlace.tenant_id == tenant_id, TrlPlace.ref_kind == kind))).scalars().all()}


async def trl_vend_units(db, gctx) -> List[Feature]:
    at = await _placed(db, gctx.tenant_id, "VEND_UNIT")
    units = (await db.execute(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == gctx.tenant_id))).scalars().all()
    return [f for f in (feature(f"vend-unit:{u.licence_no}", point(at[u.id].longitude, at[u.id].latitude), {
        "licenceNo": u.licence_no, "name": u.name, "kind": u.kind, "hours": u.hours, "place": u.place,
        "approximate": at[u.id].source == "SAMPLE", "label": u.name}) for u in units if u.id in at) if f]


async def trl_vend_actions(db, gctx) -> List[Feature]:
    """Warnings, fines and seizures recorded with a position, newest first, over the last ninety days."""
    at = await _placed(db, gctx.tenant_id, "VEND_ACTION")
    since = today() - datetime.timedelta(days=90)
    rows = (await db.execute(select(TrlVendAction).where(TrlVendAction.tenant_id == gctx.tenant_id, TrlVendAction.on_date >= since,
                                                         TrlVendAction.id.in_(list(at) or [""])))).scalars().all()
    return [f for f in (feature(f"vend-action:{a.ref_no}", point(at[a.id].longitude, at[a.id].latitude), {
        "refNo": a.ref_no, "kind": a.kind, "vendor": a.vendor_name, "reason": a.reason, "status": a.status, "on": a.on_date.isoformat(),
        "label": a.ref_no}) for a in rows) if f]


async def uch_parking(db, gctx) -> List[Feature]:
    """Parking places as they are drawn, with the free bays now."""
    rules, inside, out = await uch_setting(db, gctx.tenant_id, "parking"), await inside_now(db, gctx.tenant_id), []
    for p in (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == gctx.tenant_id, UchParkPlace.is_active.is_(True)))).scalars().all():
        bays, taken, kind = sum(p.bays.values()), sum(inside.get(p.id, {}).values()), named(rules["kinds"], p.kind)
        free = max(bays - taken, 0)
        out.append(feature(f"uch-parking:{p.code}", p.geometry, {
            "code": p.code, "name": p.name, "kind": kind["name"] if kind else p.kind, "bays": bays, "free": free, "hours": f"{p.opens} to {p.closes}",
            "state": "FULL" if free == 0 else "BUSY" if taken * 10 >= bays * 8 else "FREE", "label": f"{p.name}: {free} free"}))
    return [f for f in out if f]


async def uch_spaces(db, gctx) -> List[Feature]:
    """Parks, grounds and halls that can be booked, and whether each is in use now."""
    rules, now = await uch_setting(db, gctx.tenant_id, "spaces"), local_now()
    busy = set((await db.execute(select(UchBooking.space_id).where(UchBooking.tenant_id == gctx.tenant_id, UchBooking.state == "BOOKED", UchBooking.pass_month.is_(None),
                                                                   UchBooking.starts_at <= now, UchBooking.ends_at > now))).scalars().all())
    out = []
    for s in (await db.execute(select(UchSpace).where(UchSpace.tenant_id == gctx.tenant_id, UchSpace.is_active.is_(True)))).scalars().all():
        kind = named(rules["kinds"], s.kind)
        out.append(feature(f"uch-space:{s.code}", point(s.longitude, s.latitude), {
            "code": s.code, "name": s.name, "kind": kind["name"] if kind else s.kind, "capacity": s.capacity, "hours": f"{s.opens} to {s.closes}", "state": "IN_USE" if s.id in busy else "FREE", "label": s.name}))
    return [f for f in out if f]


async def uch_events(db, gctx) -> List[Feature]:
    """Processions, pandals and other permits to use a road that are asked for, agreed or still to come."""
    kinds, out = (await uch_setting(db, gctx.tenant_id, "roads"))["kinds"], []
    for e in (await db.execute(select(UchRoadEvent).where(UchRoadEvent.tenant_id == gctx.tenant_id, UchRoadEvent.state.in_(["ASKED", "AGREED", "PERMITTED"]),
                                                         UchRoadEvent.ends_at > local_now(), gctx.uch.in_scope(UchRoadEvent.ward_id)))).scalars().all():
        kind = named(kinds, e.kind)
        out.append(feature(f"uch-event:{e.event_no}", e.geometry, {
            "eventNo": e.event_no, "name": e.title, "kind": kind["name"] if kind else e.kind, "place": e.place, "when": f"{when_text(e.starts_at)} to {when_text(e.ends_at)}", "crowd": e.crowd,
            "state": e.state, "stateText": EVENT_TEXT[e.state], "clashes": len(e.clashes), "label": e.title}))
    return [f for f in out if f]


async def uch_fines(db, gctx) -> List[Feature]:
    """Where spot fines were issued in the last ninety days, so repeat places stand out."""
    since = today() - datetime.timedelta(days=90)
    rows = (await db.execute(select(UchFine).where(UchFine.tenant_id == gctx.tenant_id, UchFine.issued_on >= since, UchFine.state != "REMOVED", gctx.uch.in_scope(UchFine.ward_id)))).scalars().all()
    return [f for f in (feature(f"uch-fine:{x.fine_no}", point(x.longitude, x.latitude), {
        "fineNo": x.fine_no, "name": x.offence, "place": x.place, "on": x.issued_on.isoformat(), "state": "PAID" if x.state == "PAID" else "DUE", "label": x.offence}) for x in rows) if f]


async def tpl_areas(db, gctx) -> List[Feature]:
    """Lakes, drains, monuments, railway lines and the rest that limit building, with how far each limit reaches."""
    kinds = {k["code"]: k for k in (await rules_on(db, gctx.tenant_id))["protected"]}
    out = []
    for a in (await db.execute(select(TplArea).where(TplArea.tenant_id == gctx.tenant_id, *on_day(TplArea, today())))).scalars().all():
        kind = kinds.get(a.kind)
        if kind is None:
            continue
        reach = reach_of(kind, {c: getattr(a, c) for c in ("size_ha", "width_m", "voltage_kv", "grade", "own_limit_m")})
        out.append(feature(f"tpl-area:{a.area_no}", a.geometry, {
            "areaNo": a.area_no, "name": a.name, "kind": kind["name"], "group": kind["group"], "limit": f"{reach:g} m around it" if reach else "Inside it only", "allowed": kind["allowed"], "authority": kind["authority"],
            "approximate": a.is_approximate, "label": a.name}))
    return [f for f in out if f]


async def tpl_widening(db, gctx) -> List[Feature]:
    """Roads at the width the plan gives them, where that is wider than they are today."""
    F, out = TplPlanFeature, []
    for f in (await db.execute(select(F).where(F.tenant_id == gctx.tenant_id, F.layer == "ROAD", F.planned_width_m > func.coalesce(F.width_m, 0), *on_day(F, today())))).scalars().all():
        out.append(feature(f"tpl-road:{f.feature_key}", geo.strip(f.geometry, f.planned_width_m / 2) if f.geometry["type"] == "LineString" else f.geometry, {
            "name": f.name or "Road", "width": f"{f.width_m:g} m" if f.width_m else "Not recorded", "planned": f"{f.planned_width_m:g} m", "approximate": f.is_approximate, "label": f.name}))
    return [f for f in out if f]


ENFORCE_KINDS = [f.kind for f in PLANNING_KINDS.values() if f.group == "ENFORCE"]


async def _planning(db, gctx, *where: Any, owner: str) -> List[Feature]:
    """Open cases as points; late ones stand out. Nobody is named."""
    C, now = TplCase, today()
    rows = (await db.execute(select(C).where(C.tenant_id == gctx.tenant_id, C.closed_on.is_(None), C.latitude.isnot(None), gctx.tpl.in_scope(C.ward_id), *where))).scalars().all()
    return [f for f in (feature(f"tpl-case:{c.case_no}", point(c.longitude, c.latitude), {
        "caseNo": c.case_no, "name": c.title, "kind": PLANNING_KINDS[c.kind].label if c.kind in PLANNING_KINDS else c.kind, "with": owner if c.waits_for == "PERSON" else WAITS_TEXT[c.waits_for], "dueOn": c.due_on.isoformat() if c.due_on else None,
        "state": "PERSON" if c.waits_for == "PERSON" else "LATE" if c.due_on and c.due_on < now else "OPEN", "approximate": c.is_approximate, "label": c.title}) for c in rows) if f]


async def tpl_cases(db, gctx) -> List[Feature]:
    """Planning applications nobody has decided yet."""
    return await _planning(db, gctx, TplCase.issued_on.is_(None), TplCase.kind.not_in(ENFORCE_KINDS), owner=WAITS_TEXT["PERSON"])


async def tpl_violations(db, gctx) -> List[Feature]:
    """Unpermitted buildings, encroachments and hoardings still being dealt with."""
    return await _planning(db, gctx, TplCase.kind.in_(ENFORCE_KINDS), owner="the owner")


async def tpl_layouts(db, gctx) -> List[Feature]:
    """The plots of every layout the city approved, for anyone who may buy one."""
    P, C = TplPlot, TplCase
    rows = (await db.execute(select(P, C.title, C.is_approximate, C.longitude, C.latitude).join(C, (C.tenant_id == P.tenant_id) & (C.case_no == P.case_no)).where(P.tenant_id == gctx.tenant_id, C.kind == "LAYOUT", C.state.in_(PUBLIC_STATES)))).all()
    words = {"PLOT": "Plot", "OPEN_SPACE": "Open space", "ROAD": "Road", "AMENITY": "Land for a public use"}
    # a layout is named once, on its piece nearest the middle: a name on every plot would cover the map
    middle: Dict[str, Tuple[float, str]] = {}
    for x, _, _, lng, lat in rows:
        at = x.geometry and lng is not None and geo.centroid(x.geometry)
        if at:
            middle[x.case_no] = min(middle.get(x.case_no, (float("inf"), "")), ((at[0] - float(lng)) ** 2 + (at[1] - float(lat)) ** 2, x.id))
    named, out = {i for _, i in middle.values()}, []
    for x, layout, rough, *_ in sorted(rows, key=lambda r: r[0].id not in named):
        held = x.kind == "PLOT" and x.mortgaged and x.released_on is None
        out.append(feature(f"tpl-plot:{x.id}", x.geometry, {
            "name": f"{words.get(x.kind, x.kind)} {x.plot_no}", "layout": layout, "area": f"{float(x.area_sqm):,.0f} sq m", "held": "Held by the city as security; it cannot be sold yet" if held else None,
            "state": "HELD" if held else {"PLOT": "PLOT", "ROAD": "ROAD"}.get(x.kind, "OPEN"), "approximate": rough, "label": layout if x.id in named else None}))
    return [f for f in out if f]


async def tpl_hoardings(db, gctx) -> List[Feature]:
    """Hoardings up with a permission or after it ran out, and the city's own sites nobody has taken."""
    C, S, soon = TplCase, TplSite, today() + datetime.timedelta(days=30)
    up = (await db.execute(select(C).where(C.tenant_id == gctx.tenant_id, C.kind == "HOARDING", C.state.in_(("LIVE", "EXPIRED")), C.latitude.isnot(None), gctx.tpl.in_scope(C.ward_id)))).scalars().all()
    asked = {json.loads(d or "{}").get("siteNo") for d in (await db.execute(select(C.details_json).where(C.tenant_id == gctx.tenant_id, C.kind == "HOARDING", C.closed_on.is_(None) | (C.state == "LIVE")))).scalars().all()}
    out = [feature(f"tpl-case:{c.case_no}", point(c.longitude, c.latitude), {
        "caseNo": c.case_no, "name": c.title, "kind": PLANNING_KINDS[c.kind].label, "until": c.valid_until.isoformat() if c.valid_until else None, "approximate": c.is_approximate, "label": c.title,
        "state": "OVER" if c.state == "EXPIRED" else "SOON" if c.valid_until and c.valid_until <= soon else "LIVE"}) for c in up]
    for s in (await db.execute(select(S).where(S.tenant_id == gctx.tenant_id, S.is_open.is_(True), gctx.tpl.in_scope(S.ward_id)))).scalars().all():
        if s.site_no not in asked:
            out.append(feature(f"tpl-site:{s.site_no}", point(s.longitude, s.latitude), {"siteNo": s.site_no, "name": s.name, "kind": "Free site of the city", "largest": f"{s.max_sqm:g} sq m", "state": "FREE", "approximate": False, "label": s.name}))
    return [f for f in out if f]


async def my_licences(db, gctx) -> List[Feature]:
    E, C = TrlEstablishment, TrlTradeCategory
    rows = (await db.execute(select(E, C.name).join(C, C.id == E.category_id).join(TrlCitizenLink, TrlCitizenLink.establishment_id == E.id)
                             .where(TrlCitizenLink.tenant_id == gctx.tenant_id, func.lower(TrlCitizenLink.username) == gctx.username.lower(),
                                    E.tenant_id == gctx.tenant_id))).all()
    spots = await trl_places.resolve(db, gctx.tenant_id, "ESTABLISHMENT", [trl_places.est_ref(e) for e, _ in rows])
    opens_on = (await trl_setting(db, gctx.tenant_id, "renewal")).get("opensOn") or "01-01"
    now = today()
    out = []
    for e, trade in rows:
        sp = spots.get(e.id)
        if sp is None:
            continue
        out.append(feature(f"my-licence:{e.licence_no}", point(sp.lng, sp.lat), {
            "licenceNo": e.licence_no, "name": e.name, "trade": trade, "status": e.status,
            "state": trade_state(e.status, e.valid_to, now, opens_on), "validTo": e.valid_to.isoformat() if e.valid_to else None,
            "approximate": sp.approximate, "label": e.name}))
    return [f for f in out if f]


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



# ---- Fire NOC (FNC-N15): buildings with a NOC or an application, by risk grade, and the city's hydrants -------------------------

async def fnc_buildings(db, gctx) -> List[Feature]:
    rows = (await db.execute(select(FncApplication).where(FncApplication.tenant_id == gctx.tenant_id, FncApplication.lat.is_not(None),
                                                          FncApplication.lng.is_not(None), FncApplication.status != "REJECTED"))).scalars().all()
    now = utcnow()
    out = []
    for a in rows:
        state = "EXPIRED" if a.status == "ISSUED" and a.valid_until and a.valid_until < now else a.status
        out.append(feature(f"fnc:{a.app_no}", point(a.lng, a.lat), {
            "appNo": a.app_no, "name": a.building_name, "grade": a.risk_grade, "status": state, "upin": a.property_upin,
            "validUntil": a.valid_until.isoformat() if a.valid_until else None, "label": a.building_name}))
    return [f for f in out if f]


# ---- Building Permissions (SRS BPM-FR-018, BPM-FR-020): permits by stage, and what puts rain into the ground ----------------------

async def bpm_permits(db, gctx) -> List[Feature]:
    A = BpmApplication
    rows = (await db.execute(select(A).where(A.tenant_id == gctx.tenant_id, A.lat.is_not(None), A.lng.is_not(None), A.status.not_in(("REJECTED", "REVOKED"))))).scalars().all()
    stage = {"APPROVED": "BUILDING", "CONSTRUCTION": "BUILDING", "OC_ISSUED": "DONE"}
    return [f for f in (feature(f"bpm:{a.app_no}", point(a.lng, a.lat), {
        "appNo": a.app_no, "permitNo": a.permit_no, "name": a.project_name, "stage": stage.get(a.status, "ASKED"), "floors": a.floors, "heightM": a.height_m, "builtUpSqm": a.built_up_sqm,
        "validUntil": a.valid_until.date().isoformat() if a.valid_until else None, "label": a.project_name}) for a in rows) if f]


async def bpm_rain(db, gctx) -> List[Feature]:
    from app.api.v1.bpm.rules import settings_of as bpm_settings
    from app.api.v1.bpm.site import season_start
    R, day = BpmRain, utcnow().date()
    season = season_start(await bpm_settings(db, gctx.tenant_id), day)
    rows = (await db.execute(select(R).where(R.tenant_id == gctx.tenant_id, R.lat.is_not(None), R.lng.is_not(None), R.state.in_(("CERTIFIED", "STOPPED"))))).scalars().all()
    return [f for f in (feature(f"rain:{r.rain_no}", point(r.lng, r.lat), {
        "rainNo": r.rain_no, "address": r.address, "holdsM3": r.holds_m3, "rechargeM3PerYear": r.recharge_m3, "certificateNo": r.certificate_no, "checkedOn": r.season_on.isoformat() if r.season_on else None,
        "state": "STOPPED" if r.state == "STOPPED" or r.valid_to < day else "CHECK" if (r.season_on or r.issued_at.date()) < season else "GOOD", "label": r.address}) for r in rows) if f]


async def fnc_unsafe(db, gctx) -> List[Feature]:
    rows = (await db.execute(select(FncCase, FncBuilding).join(FncBuilding, and_(FncBuilding.tenant_id == FncCase.tenant_id, FncBuilding.building_no == FncCase.building_no)).where(
        FncCase.tenant_id == gctx.tenant_id, FncCase.state != "CLOSED", FncBuilding.lat.is_not(None), FncBuilding.lng.is_not(None)))).all()
    return [f for f in (feature(f"fire-case:{c.case_no}", point(b.lng, b.lat), {
        "caseNo": c.case_no, "buildingNo": b.building_no, "name": b.name, "address": b.address, "state": c.state, "since": c.opened_at.date().isoformat(), "label": b.name}) for c, b in rows) if f]


async def fnc_stations(db, gctx) -> List[Feature]:
    rows = (await db.execute(select(FncStation).where(FncStation.tenant_id == gctx.tenant_id, FncStation.is_open.is_(True)))).scalars().all()
    return [f for f in (feature(f"fire-station:{x.id}", point(x.lng, x.lat), {"name": x.name, "address": x.address, "phone": x.phone, "engines": x.engines, "label": x.name}) for x in rows) if f]


async def fnc_hydrants(db, gctx) -> List[Feature]:
    from app.api.v1.fnc import settings_of as fnc_settings
    hydrants = await fire_hydrants(db, gctx.tenant_id, (await fnc_settings(db, gctx.tenant_id)).get("hydrants"))
    return [f for f in (feature(f"hydrant:{h.get('id')}", point(h.get("lng"), h.get("lat")), {
        "name": h.get("name"), "status": h["status"], "pressureZone": h["pressureZone"], "note": h["note"], "label": h.get("id")}) for h in hydrants) if f]
