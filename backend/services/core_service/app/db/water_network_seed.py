"""
Demo network for Water (SRS WTR-FR-001, 022 to 027 and 034), development only: pressure zones and DMAs drawn around the demo
connections, what stands on them, four months of inflow, supply times, a planned shutdown, water tests, vehicles, septic tanks and two
bookings. Every outline is approximate: a real city imports its own network (POST /water/network/import) and draws its own areas.

Runs once, after the City Map has the ward outlines, on databases made before the network existed too.
"""
import calendar
import datetime
import json
import logging
from decimal import Decimal
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.config import settings
from app.db.models import Ward
from app.db.water_models import WaterConnection, WaterCounter, utcnow
from app.db.water_network_models import (
    WaterArea, WaterAsset, WaterInflow, WaterOperator, WaterSample, WaterSepticTank, WaterShutdown, WaterSupplyTime, WaterUnbilled, WaterVehicle,
)
from app.db.water_seed import SEED_ACTOR, TENANT, WARD_CENTRES

logger = logging.getLogger(__name__)

# (code, name, wards)
ZONES = [("PZ-N", "North pressure zone", (35, 48)), ("PZ-S", "South pressure zone", (14, 22, 56))]
# ward: (share of the water lost, days it comes on, from, to)
DMAS = {14: ("0.14", range(7), "05:30", "07:30"), 22: ("0.17", range(7), "06:00", "08:00"), 35: ("0.33", (0, 2, 4, 6), "17:00", "19:30"),
        48: ("0.16", range(7), "05:00", "07:00"), 56: ("0.27", (1, 3, 5), "06:30", "09:00")}
MONTHS = 4


def _line(*points) -> dict:
    return {"type": "LineString", "coordinates": [[round(lng, 6), round(lat, 6)] for lng, lat in points]}


async def seed_water_network(db: AsyncSession) -> None:
    if settings.ENVIRONMENT != "development" or await db.scalar(select(WaterArea.id).where(WaterArea.tenant_id == TENANT).limit(1)):
        return
    if not await db.scalar(select(WaterCounter.value).where(WaterCounter.tenant_id == TENANT, WaterCounter.name == "seed_done")):
        return  # the demo connections this is drawn around are not there
    from app.api.v1.water.common import new_doc_no, next_number, today
    from app.api.v1.water.losses import compute_balances, replace_faults
    from app.api.v1.water.network import KINDS, locate, place_connections
    from app.api.v1.water.trips import add_months
    from app.db.fin_seed import seed_module_posting

    await seed_module_posting(db, "WTR")  # books begun before tankers were charged for get their two accounts

    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(WARD_CENTRES)))).scalars().all()}
    points: Dict[int, List] = {n: [(lng, lat)] for n, (lat, lng) in WARD_CENTRES.items()}
    number_of = {w.id: n for n, w in wards.items()}
    conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == TENANT, WaterConnection.ward_id.in_(number_of)).order_by(WaterConnection.consumer_no))).scalars().all()
    for c in conns:
        if c.latitude is not None:
            points[number_of[c.ward_id]].append((c.longitude, c.latitude))

    # ---- areas ----
    common = {"tenant_id": TENANT, "is_approximate": True, "updated_by": SEED_ACTOR}
    dma: Dict[int, WaterArea] = {}
    for code, name, inside in ZONES:
        zone = WaterArea(kind="ZONE", code=code, name=name, ward_ids_json=json.dumps([wards[n].id for n in inside]),
                         boundary=geo.padded_outline([p for n in inside for p in points[n]], 300), **common)
        db.add(zone)
        await db.flush()
        for n in inside:
            dma[n] = WaterArea(kind="DMA", code=f"DMA-{n}", name=f"{wards[n].ward_name} DMA", parent_id=zone.id, ward_ids_json=json.dumps([wards[n].id]),
                               boundary=geo.padded_outline(points[n], 120), **common)
            db.add(dma[n])
    await db.flush()
    areas = {a.id: a for a in (await db.execute(select(WaterArea).where(WaterArea.tenant_id == TENANT))).scalars().all()}

    # ---- what stands on the network ----
    async def add(kind: str, name: str, lng: float, lat: float, ward: int = 0, **more) -> WaterAsset:
        x = WaterAsset(tenant_id=TENANT, asset_no=f"{KINDS[kind][2]}-{await next_number(db, TENANT, f'asset:{kind}'):04d}", kind=kind, name=name, ward_id=wards[ward].id if ward else None,
                       latitude=round(lat, 6), longitude=round(lng, 6), created_by=SEED_ACTOR, **{"status": "WORKING", **more})
        x.dma_id, x.zone_id, _ = locate(areas, x.longitude, x.latitude, x.ward_id)
        db.add(x)
        return x

    day, meters, taps = today(), {}, {}
    top_lat, top_lng = 18.0030, 79.5830
    await add("RESERVOIR", "Main service reservoir", top_lng, top_lat)
    await add("FILLING_POINT", "Tanker filling point", top_lng + 0.0006, top_lat - 0.0004)
    await add("PLANT", "Septage treatment plant", 79.6150, 17.9620)
    for i, (n, (lat, lng)) in enumerate(WARD_CENTRES.items()):
        area = wards[n].ward_name
        ends = sorted(points[n])
        trunk = _line((top_lng, top_lat), ((top_lng + lng) / 2, lat), (lng - 0.0008, lat))
        mid = geo.along(trunk["coordinates"], 0.5)
        await add("PIPE", f"Trunk main to {area}", mid[0], mid[1], n, line=trunk, size_mm=300, material="DI", laid_year=2009 + i)
        street = _line((lng - 0.0008, lat), *ends[1:-1:2], ends[-1])
        mid = geo.along(street["coordinates"], 0.5)
        await add("PIPE", f"{area} distribution main", mid[0], mid[1], n, line=street, size_mm=110, material="HDPE" if i % 2 else "AC", laid_year=1998 + 4 * i)
        meters[n] = await add("BULK_METER", f"{area} inlet meter", lng - 0.0008, lat, n, size_mm=300, into_area_id=dma[n].id)
        await add("VALVE", f"{area} inlet valve", lng - 0.0006, lat, n, size_mm=300)
        taps[n] = await add("SAMPLING_POINT", f"{area} street tap", lng + 0.0010, lat + 0.0004, n, sample_every_days=30)
        broken = n == 35
        await add("HYDRANT", f"{area} hydrant", lng + 0.0004, lat - 0.0003, n, size_mm=80, status="NOT_WORKING" if broken else "WORKING",
                  status_note="Spindle jammed" if broken else None, checked_on=day - datetime.timedelta(days=9 + i), checked_by="water.fieldstaff@gwmc.gov.in")
    await db.flush()
    await place_connections(db, TENANT, SEED_ACTOR, again=True)
    await replace_faults(db, TENANT)

    # ---- the last months' inflow, set so each DMA loses its share of what came in ----
    first = day.replace(day=1)
    recent: dict[int, Decimal] = {}  # last month's daily inflow, carried on into this month
    for _ in range(MONTHS):
        first = (first - datetime.timedelta(days=1)).replace(day=1)
        month, days = first.strftime("%Y-%m"), calendar.monthrange(first.year, first.month)[1]
        db.add(WaterUnbilled(tenant_id=TENANT, area_id=dma[14].id, month=month, use="FLUSHING", kl=Decimal("6"), note="Monthly flushing of dead ends", by=SEED_ACTOR))
        await db.flush()
        used = {b.area_id: b.metered_kl + b.unmetered_kl + b.unbilled_kl for b in await compute_balances(db, TENANT, first, SEED_ACTOR)}
        for n, (lost, *_) in DMAS.items():
            daily = used[dma[n].id] / (1 - Decimal(lost)) / days
            recent.setdefault(n, daily)
            db.add_all([WaterInflow(tenant_id=TENANT, asset_id=meters[n].id, day=first.replace(day=d + 1), kl=(daily * (100 + (d * 7 + n) % 9 - 4) / 100).quantize(Decimal("0.001")),
                                    source="METER", by=SEED_ACTOR) for d in range(days)])
        await db.flush()
        await compute_balances(db, TENANT, first, SEED_ACTOR)
    # this month up to yesterday; one meter has two days still to be read
    for n, daily in recent.items():
        db.add_all([WaterInflow(tenant_id=TENANT, asset_id=meters[n].id, day=day.replace(day=d), kl=daily.quantize(Decimal("0.001")), source="METER", by=SEED_ACTOR)
                    for d in range(1, max(day.day - (2 if n == 56 else 0), 1))])

    # ---- supply times, a shutdown and water tests ----
    for n, (_, on, start, end) in DMAS.items():
        db.add(WaterSupplyTime(tenant_id=TENANT, area_id=dma[n].id, rows_json=json.dumps([{"weekdays": list(on), "from": start, "to": end}]), from_date=day - datetime.timedelta(days=60),
                               published_by=SEED_ACTOR))
    starts = datetime.datetime.combine(day + datetime.timedelta(days=3), datetime.time(4, 30))  # 10:00 in India
    db.add(WaterShutdown(tenant_id=TENANT, shutdown_no=await new_doc_no(db, TENANT, "SD", "shutdown"), area_ids_json=json.dumps([dma[48].id]), ward_ids_json=json.dumps([wards[48].id]), starts_at=starts,
                         ends_at=starts + datetime.timedelta(hours=6), reason="Replacing the inlet valve", created_by=SEED_ACTOR))
    results = json.dumps([{"code": "CHLORINE", "name": "Residual chlorine", "value": 0.5, "unit": "mg/L", "low": 0.2, "high": 1.0, "ok": True},
                          {"code": "ECOLI", "name": "E. coli in 100 mL", "value": 0, "unit": "count", "low": None, "high": 0, "ok": True}])
    for i, (n, tap) in enumerate(taps.items()):
        taken = utcnow() - datetime.timedelta(days=5 + 9 * i)
        db.add(WaterSample(tenant_id=TENANT, sample_no=await new_doc_no(db, TENANT, "WQS", "sample"), point_id=tap.id, reason="ROUTINE", taken_at=taken, taken_by="water.fieldstaff@gwmc.gov.in", status="PASSED",
                           lab="City water laboratory", results_json=results, result_by=SEED_ACTOR, result_at=taken + datetime.timedelta(days=1), created_at=taken))

    # ---- vehicles and septic tanks ----
    operator = WaterOperator(tenant_id=TENANT, name="Sri Balaji Septic Services", licence_no="DSL-LIC-014", licence_until=day + datetime.timedelta(days=240), mobile="9000000801",
                             updated_by=SEED_ACTOR)
    db.add(operator)
    await db.flush()
    for reg, service, kl, driver, own in (("TS03WT1101", "TANKER", 5, "water.fieldstaff@gwmc.gov.in", True), ("TS03WT1102", "TANKER", 10, "water.fieldstaff@gwmc.gov.in", True),
                                          ("TS03DS2201", "DESLUDGING", 6, "water.sewer@gwmc.gov.in", False), ("TS03JT3301", "JETTING", None, "water.sewer@gwmc.gov.in", True)):
        db.add(WaterVehicle(tenant_id=TENANT, reg_no=reg, service=service, capacity_kl=kl, driver_username=driver, operator_id=None if own else operator.id, tracker_id=f"GPS-{reg[-4:]}",
                            updated_by=SEED_ACTOR))
    homes = [c for c in conns if c.category_code == "DOMESTIC" and c.latitude is not None]
    for c, months_ago in zip(homes[::4], (39, 35, 20, 8)):
        emptied = add_months(day, -months_ago) - datetime.timedelta(days=9)
        db.add(WaterSepticTank(tenant_id=TENANT, connection_id=c.id, upin=c.upin, name=c.consumer_name, mobile=c.mobile_number, address=c.address, ward_id=c.ward_id, latitude=c.latitude,
                               longitude=c.longitude, category_code=c.category_code, size_kl=Decimal("3"), every_months=36, last_emptied_on=emptied, next_due_on=add_months(emptied, 36),
                               updated_by=SEED_ACTOR))
    await db.commit()
    logger.info("Water demo network seeded (development only).")
