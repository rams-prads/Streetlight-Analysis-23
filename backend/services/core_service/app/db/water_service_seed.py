"""
Demo records for Water's connection services (SRS WTR-FR-001, 003, 005, 006, 010, 012, 013, 021), development only: a sewer area, an apartment
building, a temporary connection, road cuts, a show-cause notice, a reading on request and a settlement scheme waiting for approval. None of
them changes a bill that is already raised. Runs once, after the demo network.
"""
import datetime
import json
import logging
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.config import settings
from app.db.models import Ward
from app.db.water_models import WaterConnection, WaterCounter, WaterMeter, utcnow
from app.db.water_network_models import WaterArea, WaterAsset
from app.db.water_seed import SEED_ACTOR, TENANT, WARD_CENTRES
from app.db.water_service_models import WaterHearing, WaterRoadCut, WaterSewerScheme, WaterSewerService, WaterSpecialReading, WaterTemporary

logger = logging.getLogger(__name__)
SEWER_WARD = 22


async def seed_water_service(db: AsyncSession) -> None:
    if settings.ENVIRONMENT != "development" or await db.scalar(select(WaterSewerScheme.id).where(WaterSewerScheme.tenant_id == TENANT).limit(1)):
        return
    if not await db.scalar(select(WaterCounter.value).where(WaterCounter.tenant_id == TENANT, WaterCounter.name == "seed_done")):
        return  # the demo connections are not there
    from app.api.v1.water.common import WaterContext, new_consumer_no, new_doc_no, next_number, today
    from app.api.v1.water.hearings import assess
    from app.api.v1.water.network import KINDS, locate, place_connections
    from app.api.v1.water.related import add_units, set_bulk
    from app.api.v1.water.settlement import propose
    from app.api.v1.water.sewer import cover
    from app.db.fin_seed import seed_module_posting
    from app.schemas.water_service import BulkIn, SettlementIn, UnitIn, UnitsIn

    await seed_module_posting(db, "WTR")  # books begun before sewer charges get their accounts
    ctx = WaterContext(tenant_id=TENANT, sub_tenant_id=None, user={}, username=SEED_ACTOR, roles={"super_admin"}, ip="127.0.0.1")
    day, ago = today(), lambda n: today() - datetime.timedelta(days=n)
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(WARD_CENTRES)))).scalars().all()}
    conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == TENANT, WaterConnection.status == "ACTIVE").order_by(WaterConnection.consumer_no))).scalars().all()
    of = lambda n: [c for c in conns if c.ward_id == wards[n].id]  # noqa: E731

    # ---- a sewer area, its line and two manholes; the charge starts with the next bill ----
    scheme = WaterSewerScheme(tenant_id=TENANT, scheme_no=await new_doc_no(db, TENANT, "WSS", "sewer_scheme"), name=f"{wards[SEWER_WARD].ward_name} sewer", ward_ids_json=json.dumps([wards[SEWER_WARD].id]),
                              commissioned_on=ago(110), connect_by=ago(20), charge_from=(day.replace(day=1) + datetime.timedelta(days=32)).replace(day=1), note="First part of the underground drainage",
                              created_by=SEED_ACTOR)
    db.add(scheme)
    await db.flush()
    await cover(db, ctx, scheme)
    lat, lng = WARD_CENTRES[SEWER_WARD]
    line = {"type": "LineString", "coordinates": [[round(lng + dx, 6), round(lat + dy, 6)] for dx, dy in ((-0.0022, 0.0006), (0, 0.0002), (0.0024, -0.0006))]}
    areas = {a.id: a for a in (await db.execute(select(WaterArea).where(WaterArea.tenant_id == TENANT))).scalars().all()}
    mid, line_no = geo.along(line["coordinates"], 0.5), None
    for kind, name, at, more in (("SEWER_LINE", "Main sewer", mid, {"line": line, "size_mm": 300, "material": "RCC"}), ("MANHOLE", "Manhole at the school", line["coordinates"][0], {"size_mm": 900}),
                                 ("MANHOLE", "Manhole at the market", line["coordinates"][2], {"size_mm": 900})):
        x = WaterAsset(tenant_id=TENANT, asset_no=f"{KINDS[kind][2]}-{await next_number(db, TENANT, f'asset:{kind}'):04d}", kind=kind, name=name, ward_id=wards[SEWER_WARD].id, longitude=round(at[0], 6),
                       latitude=round(at[1], 6), laid_year=day.year, status="WORKING", created_by=SEED_ACTOR, **more)
        x.dma_id, x.zone_id, _ = locate(areas, x.longitude, x.latitude, x.ward_id)
        db.add(x)
        line_no = line_no or x.asset_no
    for i, v in enumerate((await db.execute(select(WaterSewerService).where(WaterSewerService.scheme_id == scheme.id))).scalars().all()):
        if i < 2:
            v.state, v.connected_on, v.sewer_line_no, v.plot_area_sqm = "CONNECTED", ago(70 - 12 * i), line_no, Decimal("220")

    # ---- a site's temporary connection, ending soon ----
    near = of(56)[0]
    site = WaterConnection(tenant_id=TENANT, sub_tenant_id=near.sub_tenant_id, consumer_no=await new_consumer_no(db, TENANT), consumer_name="Sri Sai Constructions", mobile_number="9000000601", ward_id=near.ward_id,
                           zone_id=near.zone_id, address=f"Building site beside {near.address}", latitude=near.latitude, longitude=near.longitude, location_pending=False, category_code="NON_DOMESTIC", pipe_size_mm=20,
                           is_metered=False, connection_date=ago(85), status="ACTIVE", source="TEMPORARY", created_by=SEED_ACTOR)
    db.add(site)
    await db.flush()
    db.add(WaterTemporary(connection_id=site.id, tenant_id=TENANT, purpose="CONSTRUCTION", permit_no="BPM-DEMO-0007", valid_from=ago(85), valid_to=day + datetime.timedelta(days=5), updated_by=SEED_ACTOR))
    await place_connections(db, TENANT, SEED_ACTOR)

    # ---- roads cut for connections ----
    for n, state, surface, metres, rate, more in (
            (14, "ASKED", "BLACK_TOP", "4.5", 1200, {}),
            (35, "CUT", "CONCRETE", "6", 1800, {"permission_no": "RW/118", "valid_until": ago(12), "cut_on": ago(24), "repair_due_on": ago(9)}),
            (48, "REPAIRED", "PAVER", "3", 900, {"permission_no": "RW/121", "valid_until": ago(6), "cut_on": ago(14), "repair_due_on": day + datetime.timedelta(days=1), "repaired_on": ago(2),
                                                 "repaired_by": "water.fieldstaff@gwmc.gov.in"})):
        c = of(n)[0]
        db.add(WaterRoadCut(tenant_id=TENANT, cut_no=await new_doc_no(db, TENANT, "WRP", "road_cut"), ward_id=c.ward_id, place=f"In front of {c.address}", surface=surface, length_m=Decimal(metres),
                            charge=Decimal(metres) * rate, latitude=c.latitude, longitude=c.longitude, state=state, created_by=SEED_ACTOR, created_at=utcnow() - datetime.timedelta(days=2 if state == "ASKED" else 26), **more))

    # ---- a tampered meter, waiting for its consumer's answer; and a reading asked for ----
    metered = [c for c in of(35) if c.is_metered]
    if metered:
        c = metered[-1]
        meter = await db.scalar(select(WaterMeter).where(WaterMeter.connection_id == c.id, WaterMeter.status != "REMOVED").limit(1))
        kl, charge = await assess(db, c, None)
        db.add(WaterHearing(tenant_id=TENANT, case_no=await new_doc_no(db, TENANT, "WSC", "hearing"), purpose="TAMPER", connection_id=c.id, ward_id=c.ward_id, ref_id=meter.id if meter else None,
                            ref_no=meter.serial_no if meter else None, grounds="The seal is broken and a magnet was found on the meter.", latitude=c.latitude, longitude=c.longitude, penalty=Decimal("5000"),
                            assessed_kl=kl, assessed_charge=charge, state="ISSUED", issued_by=SEED_ACTOR, issued_at=utcnow() - datetime.timedelta(days=2), reply_by=day + datetime.timedelta(days=5),
                            created_by="water.fieldstaff@gwmc.gov.in", created_at=utcnow() - datetime.timedelta(days=3)))
    reader = next(c for c in of(14) if c.is_metered)
    db.add(WaterSpecialReading(tenant_id=TENANT, request_no=await new_doc_no(db, TENANT, "WSR", "special_reading"), connection_id=reader.id, ward_id=reader.ward_id, reason="Selling the house",
                               wanted_on=day + datetime.timedelta(days=1), created_by=SEED_ACTOR))
    await db.commit()

    # ---- an apartment building, billed as one; and a settlement scheme for the Commissioner to approve ----
    bulk = next((c for c in conns if c.category_code == "BULK"), None)
    if bulk is not None:
        await set_bulk(bulk.consumer_no, BulkIn(association=bulk.consumer_name, contact_name="V. Srinivas", contact_mobile="9000000611"), ctx, db)
        await add_units(bulk.consumer_no, UnitsIn(units=[UnitIn(label=f"Flat {no}", holder_name=who, area_sqft=Decimal(area)) for no, who, area in
                                                          (("101", "K. Lakshmi", 1100), ("102", "M. Ravinder", 1100), ("201", "S. Fatima", 1350), ("202", "P. Anjali", 1350))]), ctx, db)
    await propose(SettlementIn(name="New Year settlement", from_date=day, to_date=day + datetime.timedelta(days=60), waive_percent=Decimal("50"), categories=["DOMESTIC"], order_ref="Council resolution 44",
                               reason="To bring in old household dues before the year ends"), ctx, db)
    logger.info("Water demo services seeded (development only).")
