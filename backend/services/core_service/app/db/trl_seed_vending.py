"""
Trade Licences phase 5 sample data (development only), once: vending zones on the city's own roads, the 2026 survey of street
vendors with their certificates of vending and waiting lists, the Town Vending Committee and its decisions, food trucks and a
night market, a move of vendors out of a new no-vending zone, and a month of warnings, fines and seizures.
"""
import datetime
import json
import logging
import random
from typing import Dict, List

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import dumps, today, utcnow
from app.core.trl_calc import add_months, add_working_days
from app.db.models import Ward
from app.db.trl_models import (TrlCounter, TrlMobileUnit, TrlRelocation, TrlTvcDecision, TrlTvcMember, TrlVendAction, TrlVendDispute, TrlVendor,
                               TrlVendZone)

logger = logging.getLogger("urban-trl")

TENANT = "GWMC"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"

# (ward index, road pattern index, kind, spots, certified, waiting, hours); the road names come from the city's wards
ZONES = [
    (0, 0, "FREE", 120, 100, 0, "6 am to 10 pm"),
    (4, 1, "RESTRICTED", 80, 72, 46, "8 am to 9 pm"),
    (2, 2, "RESTRICTED", 60, 57, 12, "5 am to 11 pm"),
    (1, 3, "RESTRICTED", 40, 40, 19, "5 am to 1 pm, 4 pm to 9 pm"),
    (3, 6, "FREE", 50, 31, 0, "6 pm to 11 pm, night market"),
    (4, 0, "FREE", 150, 128, 0, "4 am to 2 pm"),
    (2, 0, "NONE", 0, 0, 0, "No vending at the hospital gate"),
    (0, 2, "NONE", 0, 6, 0, "No vending at the junction"),
]
GOODS = ["Fruit", "Vegetables", "Flowers", "Tea and snacks", "Tiffins", "Cut fruit and juice", "Bangles and fancy goods", "Clothes",
         "Footwear", "Mobile covers and chargers", "Toys", "Plastic household goods", "Pooja items", "Groundnuts and roasted gram",
         "Corn and sweet potato", "Coconut water", "Ice cream", "Bags and purses"]
NOT_ELIGIBLE = ["Under 18 at the survey", "Holds a shop licence in the city", "Not found vending at the second visit"]


async def seed_phase5(db: AsyncSession) -> None:
    if await db.scalar(select(TrlVendZone.id).where(TrlVendZone.tenant_id == TENANT).limit(1)):
        return
    from app.db.trl_seed import PEOPLE, _road_names
    wards = (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all()
    if not wards:
        return
    rnd = random.Random(46055)
    now = today()
    stamp = utcnow()

    def person(woman: bool) -> str:
        first, last = PEOPLE[0]
        women = {"Lakshmi", "Padma", "Anjali", "Kavitha", "Sunitha", "Swapna", "Radhika", "Madhavi", "Shobha", "Uma", "Divya"}
        pool = [f for f in first if (f in women) == woman] or first
        return f"{rnd.choice(pool)} {rnd.choice(last)}"

    zones: List[TrlVendZone] = []
    for i, (w, r, kind, spots, _, _, hours) in enumerate(ZONES, start=1):
        ward = wards[w % len(wards)]
        name = _road_names(ward)[r][0]
        z = TrlVendZone(tenant_id=TENANT, code=f"VZ-{i:02d}", name=name, ward_id=ward.id, kind=kind, spots=spots, hours=hours)
        db.add(z)
        zones.append(z)
    await db.flush()

    # ---- the 2026 survey ----
    survey_on = datetime.date(now.year, 8, 1) if now.month >= 11 else datetime.date(now.year - 1, 8, 1)
    issued = survey_on + datetime.timedelta(days=100)
    n = 0
    vendors: List[Dict] = []

    def vendor(status: str, zone: TrlVendZone = None, **extra) -> Dict:
        nonlocal n
        n += 1
        woman = rnd.random() < 0.33
        x = rnd.random()
        social = "SC" if x < 0.15 else "ST" if x < 0.22 else "OBC" if x < 0.6 else "MINORITY" if x < 0.7 else "GENERAL"
        y = rnd.random()
        kind = "STATIONARY" if y < 0.74 else "MOBILE" if y < 0.94 else "TIME_SHARED"
        row = dict(id=str(__import__("uuid").UUID(int=rnd.getrandbits(128), version=4)), tenant_id=TENANT, survey_no=f"SV-{survey_on.year}-{n:04d}",
                   survey_year=survey_on.year, name=person(woman), mobile=f"9{rnd.randint(100000000, 999999999)}" if rnd.random() < 0.85 else None,
                   is_woman=woman, social=social, has_disability=rnd.random() < 0.02, goods=rnd.choice(GOODS), kind=kind,
                   zone_id=zone.id if zone else None, status=status, cov_no=None, spot_no=None, issued_on=None, valid_to=None, waiting_rank=None,
                   not_eligible_reason=None, created_at=stamp, updated_at=stamp)
        row.update(extra)
        vendors.append(row)
        return row

    cov = 0
    for z, (_, _, kind, spots, held, waiting, _) in zip(zones, ZONES):
        for s in range(1, held + 1):
            cov += 1
            vendor("CERTIFIED", z, cov_no=f"CV-{survey_on.year}-{cov:04d}", spot_no=str(s) if kind != "NONE" else str(s), issued_on=issued,
                   valid_to=add_months(issued, 36) - datetime.timedelta(days=1))
        for rank in range(1, waiting + 1):
            vendor("WAITING", z, waiting_rank=rank)
    for _ in range(12):
        vendor("NOT_ELIGIBLE", None, not_eligible_reason=rnd.choice(NOT_ELIGIBLE))
    await db.execute(insert(TrlVendor), vendors)
    db.add(TrlCounter(tenant_id=TENANT, name=f"vending-certificate-{now.year}", value=cov if survey_on.year == now.year else 0))

    # ---- the committee ----
    members = [("Commissioner, GWMC", "CHAIR", False)]
    members += [(person(i % 3 == 0), "OFFICIAL", i % 3 == 0) for i in range(7)]
    members += [(person(i < 3), "VENDOR", i < 3) for i in range(8)]
    members += [(person(i == 0), "CIVIL", i == 0) for i in range(4)]
    term = datetime.date(survey_on.year + 3, 3, 31)
    for name, role, woman in members:
        db.add(TrlTvcMember(tenant_id=TENANT, name=name, role=role, is_woman=woman, term_to=term))

    by_code = {z.code: z for z in zones}
    gate, junction, station, bazaar, night = by_code["VZ-07"], by_code["VZ-08"], by_code["VZ-01"], by_code["VZ-02"], by_code["VZ-05"]
    notice = now - datetime.timedelta(days=19)
    decisions = [
        (now - datetime.timedelta(days=90), "ZONE", gate, f"{gate.name}: made a no-vending zone, to keep the way to the hospital gate clear for ambulances."),
        (now - datetime.timedelta(days=62), "HOURS", night, f"{night.name}: the night market's hours extended to 11 pm."),
        (now - datetime.timedelta(days=27), "ZONE", bazaar, f"{bazaar.name}: 8 more spots, to go by lottery among the vendors waiting, with spots kept "
                                                           "for women, SC and ST vendors and vendors with a disability."),
        (notice, "RELOCATION", junction, f"{junction.name}: made a no-vending zone. Its 6 vendors move to {station.name} within 30 days, "
                                         "where spots are kept for them."),
    ]
    rows = []
    for k, (on, kind, zone, text) in enumerate(decisions, start=11):
        d = TrlTvcDecision(tenant_id=TENANT, ref_no=f"TVC-{on.year}-{k:03d}", decided_on=on, kind=kind, zone_id=zone.id, text=text, recorded_by=OFFICER)
        db.add(d)
        rows.append(d)
    db.add(TrlCounter(tenant_id=TENANT, name=f"vending-decision-{now.year}", value=10 + len(decisions)))
    await db.flush()

    # ---- the move out of the junction: four have moved, two to go ----
    moving = [v for v in vendors if v["zone_id"] == junction.id]
    moved_to = 100
    people = []
    for k, v in enumerate(moving):
        if k < 4:
            moved_to += 1
            v_row = await db.get(TrlVendor, v["id"])
            v_row.zone_id, v_row.spot_no = station.id, str(moved_to)
            people.append({"vendorId": v["id"], "movedOn": str(notice + datetime.timedelta(days=3 + k * 2))})
        else:
            people.append({"vendorId": v["id"], "movedOn": None})
    db.add(TrlRelocation(tenant_id=TENANT, from_zone_id=junction.id, to_zone_id=station.id, decision_id=rows[-1].id, notice_on=notice,
                         move_by=notice + datetime.timedelta(days=30), vendors_json=dumps(people), created_by=OFFICER))

    # ---- food trucks, a gas cart and the night market ----
    units = [
        ("FT-2026-011", "Ravi's Dosa Truck", "Ravi Kumar", "FOOD_TRUCK", night, f"{night.name}, spot N-04", "6 pm to 11 pm, every day", 1, 36),
        ("FT-2026-014", "Ayesha's Biryani Truck", "Ayesha Begum", "ROUTE_TRUCK", None, f"{by_code['VZ-03'].name} to {station.name}",
         "11 am to 3 pm, Monday to Saturday", 1, 39),
        ("FT-2026-017", "Morning Chai Cart", "Srinivas Goud", "GAS_CART", station, f"{station.name}, spot 112", "6 am to 10 am, every day", 1, 41),
        ("NM-2026-003", f"{night.name} night market", "Night market vendors' association", "NIGHT_MARKET", night, night.name,
         "6 pm to 11 pm, Saturday and Sunday", 12, 24),
    ]
    for no, name, operator, kind, zone, place, hours, stalls, ago in units:
        db.add(TrlMobileUnit(tenant_id=TENANT, licence_no=no, name=name, kind=kind, operator=operator, place=place,
                             hours=hours, stalls=stalls, zone_id=zone.id if zone else None, valid_to=datetime.date(now.year + 1, 3, 31),
                             gas_checked_on=now - datetime.timedelta(days=ago), gas_ok=True))

    # ---- a month in the street ----
    certified = [v for v in vendors if v["status"] == "CERTIFIED" and v["zone_id"] not in (junction.id,)]
    waiting = [v for v in vendors if v["status"] == "WAITING"]
    acts = [
        (3, None, waiting[0], gate, "SEIZURE", "Vending in a no-vending zone, after a warning", None, ["Push cart", "Weighing scale and weights", "Umbrella"], False, "HELD"),
        (4, None, certified[5], gate, "FINE", "Vending in a no-vending zone", 500, [], False, "DUE"),
        (11, None, certified[40], by_code["VZ-04"], "WARNING", "Vending after the zone's hours", None, [], False, "DONE"),
        (15, None, certified[120], by_code["VZ-03"], "FINE", "Spreading beyond the marked spot", 250, [], False, "DUE"),
        (22, None, waiting[5], bazaar, "SEIZURE", "Vending without a certificate of vending", None, ["Two baskets of tomatoes"], True, "RETURNED"),
    ]
    for k, (ago, _, v, zone, kind, reason, amount, items, perishable, status) in enumerate(acts, start=1):
        on = now - datetime.timedelta(days=ago)
        db.add(TrlVendAction(tenant_id=TENANT, ref_no=f"VA-{on.year}-{k:04d}", vendor_id=v["id"], vendor_name=v["name"], zone_id=zone.id, place=zone.name,
                             on_date=on, kind=kind, reason=reason, amount=amount, items_json=dumps(items), perishable=perishable,
                             return_by=(on if perishable else add_working_days(on, 2)) if kind == "SEIZURE" else None, status=status,
                             closed_on=on if status == "RETURNED" else None, created_by=INSPECTOR if k % 2 else OFFICER))
    db.add(TrlCounter(tenant_id=TENANT, name=f"vending-action-{now.year}", value=len(acts)))
    db.add(TrlVendDispute(tenant_id=TENANT, vendor_id=certified[5]["id"], vendor_name=certified[5]["name"], about=f"The fine at {gate.name}",
                          filed_on=now - datetime.timedelta(days=2), status="WITH_COMMITTEE"))
    db.add(TrlVendDispute(tenant_id=TENANT, vendor_id=moving[5]["id"], vendor_name=moving[5]["name"], about=f"The move from {junction.name}",
                          filed_on=notice + datetime.timedelta(days=6), status="WITH_COMMITTEE"))
    db.add(TrlVendDispute(tenant_id=TENANT, vendor_id=waiting[1]["id"], vendor_name=waiting[1]["name"], about="The 2026 survey: left off the list",
                          filed_on=survey_on + datetime.timedelta(days=95), status="IN_COURT", case_ref="Writ petition 18421 of 2026 (sample)"))
    await db.commit()
    logger.info("Trade licence phase 5 sample data seeded: %s zones, %s vendors (development only).", len(zones), len(vendors))


async def seed_vending_map(db: AsyncSession) -> None:
    """
    Sample outlines and spot positions for the demonstration city's zones, along each zone's own road, marked SAMPLE and
    approximate; and a sample place for each food truck and night market. Runs after the City Map outlines are drawn, in
    development only, and once.
    """
    from app.core import geo
    from app.core.config import settings
    from app.db.gis_models import GisGeometry
    from app.db.trl_seed import SEED_ACTOR, sample_road_line
    from app.db.trl_models import TrlMobileUnit, TrlPlace, TrlSpotPlace, TrlZoneShape

    if settings.ENVIRONMENT != "development":
        return
    if await db.scalar(select(TrlZoneShape.id).where(TrlZoneShape.tenant_id == TENANT).limit(1)):
        return
    wards = dict((await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
        GisGeometry.tenant_id == TENANT, GisGeometry.kind == "WARD"))).all())
    if not wards:
        return
    now = utcnow()

    def offset(point, along_m: float, across_m: float, direction) -> tuple:
        """A point moved along and across a road running in `direction` (a unit vector in metres)."""
        ux, uy = direction
        east, north = ux * along_m - uy * across_m, uy * along_m + ux * across_m
        return (point[0] + east / geo.m_per_deg_lng(point[1]), point[1] + north / geo.M_PER_DEG_LAT)

    zones = (await db.execute(select(TrlVendZone).where(TrlVendZone.tenant_id == TENANT).order_by(TrlVendZone.code))).scalars().all()
    for z in zones:
        if z.ward_id not in wards:
            continue
        a, b = sample_road_line(wards[z.ward_id], z.ward_id, z.name)
        dx, dy = (b[0] - a[0]) * geo.m_per_deg_lng(a[1]), (b[1] - a[1]) * geo.M_PER_DEG_LAT
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        direction = (dx / length, dy / length)
        # a stretch long enough for the spots on both sides of the road; a no-vending area is a short block
        stretch = min(length, max(60.0, z.spots * 1.4 + 20)) if z.spots else 90.0
        half, width = stretch / 2, 14.0 if z.spots else 45.0
        middle = geo.along([a, b], 0.5)
        corners = [offset(middle, x, y, direction) for x, y in ((-half, -width), (half, -width), (half, width), (-half, width))]
        ring = [[round(x, 7), round(y, 7)] for x, y in corners]
        shape = {"type": "Polygon", "coordinates": [ring + [ring[0]]]}
        box = geo.bbox(shape)
        db.add(TrlZoneShape(tenant_id=TENANT, zone_id=z.id, geometry_json=json.dumps(shape), min_lng=box[0], min_lat=box[1], max_lng=box[2],
                            max_lat=box[3], source="SAMPLE", approximate=True, set_by=SEED_ACTOR, set_at=now))
        per_side = (z.spots + 1) // 2
        for n in range(1, z.spots + 1):
            row, side = (n - 1) // 2, 1 if n % 2 else -1
            x = -half + (stretch - 12) * (row + 0.5) / max(per_side, 1) + 6
            lng, lat = offset(middle, x, side * 7.0, direction)
            db.add(TrlSpotPlace(tenant_id=TENANT, zone_id=z.id, spot_no=n, latitude=round(lat, 7), longitude=round(lng, 7), source="SAMPLE",
                                set_by=SEED_ACTOR, set_at=now))

    units = (await db.execute(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == TENANT).order_by(TrlMobileUnit.licence_no))).scalars().all()
    outlines = sorted(wards.items())
    for i, u in enumerate(units):
        ward_id, outline = outlines[i % len(outlines)]
        a, b = sample_road_line(outline, ward_id, u.place)
        lng, lat = geo.along([a, b], 0.3 + 0.4 * ((i % 5) / 4))
        db.add(TrlPlace(tenant_id=TENANT, ref_kind="VEND_UNIT", ref_id=u.id, latitude=round(lat, 7), longitude=round(lng, 7), source="SAMPLE",
                        set_by=SEED_ACTOR, set_at=now))
    await db.commit()
    logger.info("Street vending: sample outlines for %d zones on the map.", len(zones))
