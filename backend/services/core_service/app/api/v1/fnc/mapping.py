"""
What the fire brigade needs to know before it drives (SRS FNC-FR-015): buildings by today's risk with the nearest station and hydrant, how soon an engine can be
there and whether the road lets it in; hydrant pressure, from the fire cell's own tests and Water's running problems; hazardous trades, hospitals and schools.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.water.incidents import area_notices
from app.api.v1.water.network import fire_hydrants
from app.core import geo
from app.core.module_kit import bad_request, conflict, not_found, page, utcnow
from app.db.fnc_safety_models import FncBuilding, FncFire, FncHydrantTest, FncStation
from app.db.gis_models import GisFeature
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment, TrlTradeCategory
from app.db.ptx_models import PtxProperty
from app.schemas.auth import CamelModel

from .register import buildings_json
from .rules import Ctx, fnc_ctx, iso, need_staff, settings_of

router = APIRouter()


async def hydrants_of(db: AsyncSession, s: Dict[str, Any], tenant_id: str) -> List[Dict[str, Any]]:
    """Water's hydrants with the last pressure the fire cell measured. `state`: GOOD, WEAK, BROKEN or UNTESTED."""
    T = FncHydrantTest
    last = select(T.hydrant_no, func.max(T.at).label("at")).where(T.tenant_id == tenant_id).group_by(T.hydrant_no).subquery()
    tests = {t.hydrant_no: t for t in (await db.execute(select(T).join(last, (last.c.hydrant_no == T.hydrant_no) & (last.c.at == T.at)).where(T.tenant_id == tenant_id))).scalars().all()}
    good, out = float(s["response"]["goodBar"]), []
    for h in await fire_hydrants(db, tenant_id, s["hydrants"]):
        t = tests.get(h.get("id"))
        out.append({**h, "bar": t.bar if t else None, "testedAt": iso(t.at) if t else None, "testedBy": t.by if t else None, "testNote": t.note if t else None, "state": "BROKEN" if h["status"] == "NOT_WORKING" else "UNTESTED" if t is None else "GOOD" if t.bar >= good else "WEAK"})
    return out


async def stations_of(db: AsyncSession, tenant_id: str, all_: bool = False) -> List[FncStation]:
    S = FncStation
    return list((await db.execute(select(S).where(S.tenant_id == tenant_id, *([] if all_ else [S.is_open.is_(True)])).order_by(S.name))).scalars().all())


def station_json(x: FncStation) -> Dict[str, Any]:
    return {"id": x.id, "name": x.name, "address": x.address, "phone": x.phone, "lat": x.lat, "lng": x.lng, "engines": x.engines, "open": x.is_open}


def reach(s: Dict[str, Any], lat: Optional[float], lng: Optional[float], road_m: Optional[float], stations: List[FncStation], hydrants: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The nearest station and working hydrant, the minutes an engine needs, and whether the road is wide enough for it."""
    r = s["response"]
    out: Dict[str, Any] = {"station": None, "stationM": None, "minutes": None, "timely": None, "hydrant": None, "hydrantM": None, "hydrantNear": None, "engineRoad": None if road_m is None else road_m >= float(r["engineRoadM"])}
    if lat is None or lng is None:
        return out
    if stations:
        d, x = min(((geo.distance_m((lng, lat), (x.lng, x.lat)) * float(r["winding"]), x) for x in stations), key=lambda p: p[0])
        mins = round(float(r["readyMinutes"]) + d / (float(r["kmph"]) * 1000 / 60))
        out.update(station=x.name, stationM=round(d), minutes=mins, timely="GOOD" if mins <= r["goodMinutes"] else "SLOW" if mins <= r["lateMinutes"] else "LATE")
    water = [(geo.distance_m((lng, lat), (h["lng"], h["lat"])), h) for h in hydrants if h["state"] != "BROKEN" and h.get("lat") is not None and h.get("lng") is not None]
    if water:
        d, h = min(water, key=lambda p: p[0])
        out.update(hydrant=h["name"], hydrantM=round(d), hydrantNear=d <= float(r["hydrantReachM"]), hydrantState=h["state"])
    return out


@router.get("/map")
async def fire_map(ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    t, s, B = ctx.tenant_id, await settings_of(db, ctx.tenant_id), FncBuilding
    rows = (await db.execute(select(B).where(B.tenant_id == t, B.state != "GONE", B.lat.isnot(None), B.lng.isnot(None)).order_by(B.score.desc()).limit(3000))).scalars().all()
    stations, hydrants = await stations_of(db, t), await hydrants_of(db, s, t)
    notices = await area_notices(db, t, None, {"NO_SUPPLY", "LOW_PRESSURE"})
    dry = {w["wardNumber"]: n for n in notices for w in n["wards"]}
    keep = ("buildingNo", "appNo", "name", "address", "wardNo", "latitude", "longitude", "occupancy", "occupancyEn", "heightM", "occupants", "grade", "score", "state", "noc", "openFindings", "roadName", "roadWidthM", "roadApprox")
    out = []
    for x in await buildings_json(db, s, t, list(rows)):
        n = dry.get(x["wardNo"])
        out.append({**{k: x[k] for k in keep}, **reach(s, x["latitude"], x["longitude"], x["roadWidthM"], stations, hydrants), "waterProblem": f"{n['kindEn']}: {n['title']}" if n else None})
    E, C, P = TrlEstablishment, TrlTradeCategory, PtxProperty
    trades = (await db.execute(select(E.name, E.licence_no, C.name, P.latitude, P.longitude).join(C, C.id == E.category_id).join(P, P.id == E.ptx_property_id).where(E.tenant_id == t, E.status == "IN_FORCE", C.code.in_(s["map.trades"]), P.latitude.isnot(None)))).all()
    F = GisFeature
    places = (await db.execute(select(F).where(F.tenant_id == t, F.layer == "PLACE", F.kind.in_(("HOSPITAL", "SCHOOL")), F.geometry.isnot(None)).limit(3000))).scalars().all()
    fires = (await db.execute(select(FncFire).where(FncFire.tenant_id == t, FncFire.lat.isnot(None), FncFire.at >= utcnow() - datetime.timedelta(days=730)))).scalars().all()
    centre = [(p, geo.centroid(p.geometry) if p.geometry.get("type") != "Point" else tuple(p.geometry["coordinates"][:2])) for p in places]
    return {"buildings": out, "stations": [station_json(x) for x in stations], "hydrants": hydrants, "waterNotices": notices, "trades": [{"name": n, "licenceNo": no, "kind": k, "lat": lat, "lng": lng} for n, no, k, lat, lng in trades],
            "places": [{"name": p.name, "kind": p.kind, "lat": c[1], "lng": c[0]} for p, c in centre if c], "fires": [{"fireNo": x.fire_no, "place": x.place, "at": iso(x.at), "lat": x.lat, "lng": x.lng, "buildingNo": x.building_no} for x in fires], "response": s["response"]}


# ------------------------------------------------------------------------------------------------
# Fire stations and hydrant tests
# ------------------------------------------------------------------------------------------------

@router.get("/stations")
async def list_stations(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    rows = [x for x in await stations_of(db, ctx.tenant_id, True) if not search or search.strip().lower() in f"{x.name} {x.address or ''}".lower()]
    return page([station_json(x) for x in rows[skip:skip + limit]], len(rows), skip, limit)


class StationIn(CamelModel):
    name: str = Field(min_length=3, max_length=120)
    address: Optional[str] = Field(None, max_length=300)
    phone: Optional[str] = Field(None, pattern=r"^[0-9 +-]{3,20}$")
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    engines: int = Field(ge=0, le=100)
    open: bool = True


async def _save(db: AsyncSession, ctx: Ctx, x: FncStation, p: StationIn) -> Dict[str, Any]:
    S = FncStation
    if await db.scalar(select(S.id).where(S.tenant_id == ctx.tenant_id, func.lower(S.name) == p.name.strip().lower(), S.id != (x.id or ""))):
        raise conflict("There is a fire station with this name already.")
    x.name, x.address, x.phone, x.lat, x.lng, x.engines, x.is_open, x.changed_by, x.changed_at = p.name.strip(), (p.address or "").strip() or None, p.phone, p.lat, p.lng, p.engines, p.open, ctx.name, utcnow()
    db.add(x)
    await db.commit()
    return station_json(x)


@router.post("/stations", status_code=201)
async def add_station(p: StationIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    return await _save(db, ctx, FncStation(tenant_id=ctx.tenant_id), p)


@router.put("/stations/{sid}")
async def change_station(sid: str, p: StationIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    x = await db.scalar(select(FncStation).where(FncStation.tenant_id == ctx.tenant_id, FncStation.id == sid))
    if x is None:
        raise not_found("No such fire station.")
    return await _save(db, ctx, x, p)


@router.get("/hydrants")
async def list_hydrants(search: Optional[str] = Query(None), view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """`view`: GOOD, WEAK, BROKEN or UNTESTED. Hydrants are kept by Water; the fire cell only adds what it measured."""
    need_staff(ctx)
    rows = [h for h in await hydrants_of(db, await settings_of(db, ctx.tenant_id), ctx.tenant_id) if not search or search.strip().lower() in f"{h.get('id')} {h['name']} {h.get('pressureZone') or ''}".lower()]
    order = ("BROKEN", "WEAK", "UNTESTED", "GOOD")
    counts = {"ALL": len(rows), **{k: sum(h["state"] == k for h in rows) for k in order}}
    rows = sorted((h for h in rows if view not in order or h["state"] == view), key=lambda h: (order.index(h["state"]), h["name"]))
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "counts": counts}


class HydrantTestIn(CamelModel):
    hydrant_no: str = Field(min_length=1, max_length=40)
    bar: float = Field(ge=0, le=25)
    note: Optional[str] = Field(None, max_length=300)


@router.post("/hydrants/tests", status_code=201)
async def test_hydrant(p: HydrantTestIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    s = await settings_of(db, ctx.tenant_id)
    if not any(h.get("id") == p.hydrant_no for h in await hydrants_of(db, s, ctx.tenant_id)):
        raise bad_request("Choose a hydrant from the list.")
    db.add(FncHydrantTest(tenant_id=ctx.tenant_id, hydrant_no=p.hydrant_no, bar=p.bar, note=(p.note or "").strip() or None, by=ctx.name, at=utcnow()))
    await db.commit()
    return next(h for h in await hydrants_of(db, s, ctx.tenant_id) if h.get("id") == p.hydrant_no)
