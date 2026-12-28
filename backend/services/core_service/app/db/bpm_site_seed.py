"""
Demo data for what Building Permissions gained around the site: the register of professionals, what the records say of each application, visits, a stage
notice, changes to permits, rainwater structures and trees. Development only, once. The people, licences and firms are made up.
"""
import datetime
import json
import logging
import secrets
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.bpm.drawings import drawn_rows
from app.api.v1.bpm.files import STORAGE_DIR
from app.api.v1.bpm.money import book
from app.api.v1.bpm.people import look_again, sign
from app.api.v1.bpm.rules import fees_for, loads, next_number, settings_of, utcnow
from app.api.v1.bpm.site import rain_holds_m3, rain_need_m3, rain_needed, rain_recharge_m3, rera_why, waste_needed, waste_tonnes, with_detail
from app.api.v1.bpm.more import more_of
from app.api.v1.bpm.surveys import SurveyIn, take_in
from app.core import plan_drawing
from app.core.dxf import Shape, read, write
from app.core.module_kit import today
from app.db.bpm_drawing_models import BpmDrawing, BpmSurvey, BpmSurveyFind
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmChange, BpmDetail, BpmProfessional, BpmRain, BpmStageNotice, BpmTreeCase, BpmVisit
from app.db.bpm_work_seed import _note
from app.db.ptx_models import PtxProperty

logger = logging.getLogger("urban-bpm")
DAY = datetime.timedelta(days=1)
CITIZEN = "citizen@gmail.com"
# licence, kind, name, firm, days it is still good for, suspended
PEOPLE = [
    ("TS/ARCH/2214", "ARCHITECT", "S. Kavitha", "Kavitha and Associates", 700, None), ("TS/ARCH/1870", "ARCHITECT", "R. Mohan Rao", "Mohan Design Studio", 420, None),
    ("TS/ENG/0412", "ENGINEER", "M. Praveen", None, 510, None), ("TS/ENG/0688", "ENGINEER", "B. Swathi", None, 300, None), ("TS/STR/0155", "STRUCTURAL", "K. Raghunath", "Raghunath Structural Consultants", 640, None),
    ("TS/ENG/0231", "ENGINEER", "G. Narsimha", None, -45, None), ("TS/ARCH/1502", "ARCHITECT", "V. Anil Kumar", None, 200, "Signed a plan for a plot that was not shown truthfully"),
    ("TS/SUR/0077", "SURVEYOR", "D. Ramesh", None, 380, None), ("TS/TPI/003", "INSPECTOR", "Kakatiya Building Inspection", "Kakatiya Building Inspection", 365, None),
    ("TS/TPI/007", "INSPECTOR", "Deccan Quality Surveyors", "Deccan Quality Surveyors", 290, None),
]
# application -> homes, for sale
HOMES = {"Sri Sai Residency": (24, True), "Sai Ganesh Apartments": (20, True), "Lake View Towers": (120, True), "Kakatiya Commercial Complex": (None, True), "City Centre Mall": (None, True)}


def _pits(s: Dict[str, Any], roof: float) -> List[Dict[str, Any]]:
    """As many pits of 2 x 2 x 2.5 m as the roof needs."""
    one = {"kind": "PIT", "count": 1, "acrossM": 2.0, "wideM": 2.0, "deepM": 2.5}
    each = rain_holds_m3(s, [one])
    return [{**one, "count": int(-(-rain_need_m3(s, roof) // each))}]


async def seed_bpm_site(db: AsyncSession, tenant: str, officer: str) -> None:
    if await db.scalar(select(BpmProfessional.id).where(BpmProfessional.tenant_id == tenant).limit(1)):
        return
    s, now = await settings_of(db, tenant), utcnow()
    for licence, kind, name, firm, days, why in PEOPLE:
        db.add(BpmProfessional(tenant_id=tenant, licence_no=licence, kind=kind, name=name, firm=firm, mobile=f"90000003{len(licence) + len(name):02d}"[:10], valid_to=now.date() + days * DAY, state="SUSPENDED" if why else "ACTIVE", note=why, changed_by=officer))
    await db.flush()
    apps = {a.project_name: a for a in (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == tenant, BpmApplication.applicant_name.isnot(None)).order_by(BpmApplication.created_at.desc()))).scalars().all()}
    from app.db.bpm_seed import DEMO
    apps = {name: apps[name] for name, *_ in DEMO if name in apps}

    async def certificate(r: BpmRain, at: datetime.datetime, by: str, season: Optional[datetime.date] = None) -> None:
        r.state, r.inspected_at, r.inspected_by, r.issued_at, r.built_json = "CERTIFIED", at, by, at, r.parts_json
        r.certificate_no = f"{tenant}/RWH/{at:%Y}/{await next_number(db, tenant, 'rain-certificate'):05d}"
        r.verify_code, r.valid_to, r.season_on = secrets.token_hex(5).upper(), at.date() + 365 * int(s["rain"]["validYears"]) * DAY, season or at.date()

    async def rain(roof: float, **more: Any) -> BpmRain:
        parts = _pits(s, roof)
        r = BpmRain(tenant_id=tenant, rain_no=f"{tenant}-RWH-{await next_number(db, tenant, 'rain'):07d}", roof_sqm=roof, need_m3=rain_need_m3(s, roof), holds_m3=rain_holds_m3(s, parts), recharge_m3=rain_recharge_m3(s, roof),
                    parts_json=json.dumps(parts), first_flush=True, engineer_licence="TS/ENG/0412", engineer_name="M. Praveen", photos_json="[]", **more)
        db.add(r)
        return r

    for name, a in apps.items():
        homes, sale = HOMES.get(name, (None, False))
        if a.architect_licence:
            a.architect_name, a.architect_licence = "S. Kavitha", "TS/ARCH/2214"
        d = BpmDetail(tenant_id=tenant, app_no=a.app_no, homes=homes, for_sale=sale, facts_json="[]")
        db.add(d)
        await look_again(db, a, d)
        if a.status != "FEE_DUE":
            sign(a, d, "OTP")
            d.signed_at = a.created_at
        why = rera_why(s, a.building_use, a.plot_sqm, homes, sale)
        if a.approved_at is not None and why:
            d.rera_sent_at, d.rera_ack = a.approved_at, f"RERA/{a.approved_at:%Y}/{await next_number(db, tenant, 'rera'):05d}"
            _note(a, a.approved_at, "Single window", "RERA_SENT", f"Permit details sent to {s['rera']['authority']} ({why}), acknowledgement {d.rera_ack}. Its registration number is needed before flats are sold")
            if name == "Sri Sai Residency":
                d.rera_no, d.rera_on = "P01100004521", (a.approved_at + 20 * DAY).date()
                _note(a, a.approved_at + 20 * DAY, a.applicant_name, "RERA_REGISTERED", f"Registered with {s['rera']['authority']} as {d.rera_no}")
        if waste_needed(s, a.built_up_sqm) and name != "City Centre Mall":
            t = waste_tonnes(s, a.built_up_sqm, 0)
            d.waste_json = json.dumps({"demolishSqm": 0, "tonnes": t, "estimateT": t, "reusePct": 30, "goesTo": "City yard for building waste, Rampur", "carrier": "Warangal Debris Carriers", "kept": "Fenced corner of the plot, under a sheet", "at": a.created_at.isoformat() + "Z",
                                       "sent": a.approved_at is not None})
        if rain_needed(s, a.built_up_sqm) and name not in ("City Centre Mall", "Green Meadows Villa", "Ravi Kumar residence", "My house, Excise colony"):
            r = await rain(a.ground_cover_sqm, app_no=a.app_no, owner_name=a.applicant_name, owner_mobile=a.applicant_mobile, username=a.applicant_username, address=a.address, ward_no=a.ward_no, lat=a.lat, lng=a.lng, asked_at=a.created_at, state="DESIGN")
            if a.status == "OC_ISSUED":
                await certificate(r, a.oc_issued_at - 2 * DAY, officer)
                _note(a, r.issued_at, officer, "RAIN_CERTIFIED", f"Rainwater structure certified, {r.certificate_no}: holds {r.holds_m3:g} cubic metres")
        if a.inspected_at is not None and a.lat is not None:
            trees = 14 if name == "Lake View Towers" else 0
            db.add(BpmVisit(tenant_id=tenant, app_no=a.app_no, purpose="SITE", party="OFFICE", person=officer, lat=a.lat + 0.00016, lng=a.lng + 0.00009, away_m=20.2, at=a.inspected_at,
                            facts_json=json.dumps({"boundaryOk": True, "roadWidthM": a.road_width_m, "structures": "An old shed, to come down" if trees else None, "trees": trees})))

    a = apps.get("Kakatiya Commercial Complex")
    if a is not None and a.status == "CONSTRUCTION":
        r = (await more_of(db, tenant, [a.app_no]))[a.app_no].rain
        if r is not None:
            r.state, r.asked_at, r.due_at = "ASKED", now - 5 * DAY, now + 2 * DAY
            _note(a, r.asked_at, a.applicant_name, "RAIN_READY", f"Rainwater structure is ready. To be inspected by {r.due_at:%d %b %Y}")

    a = apps.get("Sai Ganesh Apartments")
    if a is not None and a.status == "CONSTRUCTION":
        done = {y["stage"] for y in loads(a.stages_json, [])}
        stage = next((y for y in s["stages"] if y["code"] not in done), None)
        if stage is not None:
            at = now - 3 * DAY
            db.add(BpmStageNotice(tenant_id=tenant, app_no=a.app_no, stage=stage["code"], measured_sqm=a.built_up_sqm, licence_no="TS/STR/0155", signed_by="K. Raghunath", given_by=a.applicant_name, given_at=at, due_at=at + 7 * DAY, risk="HIGH",
                                  why="15 m or taller; 2,000 sq m or more", third_party="TS/TPI/003", third_name="Kakatiya Building Inspection", state="WAITING"))
            _note(a, at, a.applicant_name, "STAGE_NOTICE", f"{stage['en']} reached, certified by K. Raghunath. To be inspected by {at + 7 * DAY:%d %b %Y}: 15 m or taller; 2,000 sq m or more")
            _note(a, at + DAY, officer, "STAGE_GIVEN", f"{stage['en']}: inspection given to Kakatiya Building Inspection, by {at + 7 * DAY:%d %b %Y}")

    a = apps.get("Lake View Towers")
    if a is not None and a.status == "INSPECTION":
        trees = [{"species": sp, "girthCm": g, "lat": a.lat + i * 0.00004, "lng": a.lng - i * 0.00003, "what": w} for i, (sp, g, w) in enumerate((("Neem", 140, "FELL"), ("Neem", 96, "KEEP"), ("Peepal", 210, "KEEP"), ("Rain tree", 180, "SHIFT"), ("Teak", 74, "FELL")))]
        db.add(BpmTreeCase(tenant_id=tenant, case_no=f"{tenant}-TRE-{await next_number(db, tenant, 'trees'):07d}", app_no=a.app_no, trees_json=json.dumps(trees), reason="They stand where the basement ramp has to go", to_plant=7, deposit=Decimal("12500"), state="ASKED",
                           asked_by=a.applicant_name, asked_at=now - 4 * DAY))
        _note(a, now - 4 * DAY, a.applicant_name, "TREES_LISTED", "5 trees listed; leave asked for 3")

    a = apps.get("Prasad Clinic")
    if a is not None and a.status == "APPROVED":
        x = (await more_of(db, tenant, [a.app_no]))[a.app_no]
        keys = {"height_m": "heightM", "floors": "floors", "cellars": "cellars", "built_up_sqm": "builtUpSqm", "ground_cover_sqm": "groundCoverSqm", "setback_front_m": "setbackFrontM", "setback_rear_m": "setbackRearM", "setback_side_m": "setbackSideM",
                "parking_slots": "parkingSlots"}
        before = {v: getattr(a, k) for k, v in keys.items()}
        wants = {**before, "builtUpSqm": round(a.built_up_sqm + 40, 1), "groundCoverSqm": a.ground_cover_sqm}
        old = {f["code"]: f["amount"] for f in fees_for(s, a.route, with_detail(a, x))[1]}
        fee = [{"code": "REVISION", "en": "Fee for a revised plan", "amount": s["changes"]["reviseFlat"], "basis": "Flat"}]
        fee += [{"code": f["code"], "en": f["en"], "amount": f["amount"] - old.get(f["code"], 0), "basis": f"Rs {f['amount']:,} on the new plan, Rs {old.get(f['code'], 0):,} on the old one"}
                for f in fees_for(s, a.route, with_detail(a, x, built_up_sqm=wants["builtUpSqm"]))[1] if f["amount"] > old.get(f["code"], 0)]
        at = now - 5 * DAY
        c = BpmChange(tenant_id=tenant, change_no=f"{tenant}-BPC-{await next_number(db, tenant, 'change'):07d}", app_no=a.app_no, kind="REVISE", state="OFFICE", wants_json=json.dumps({**wants, "reason": "A scan room is added on the first floor"}), before_json=json.dumps(before),
                      checks_json=a.scrutiny_json, fee_json=json.dumps(fee), fee=Decimal(sum(f["amount"] for f in fee)), asked_by=a.applicant_name, asked_at=at, paid_at=at + DAY / 4, due_at=at + 15 * DAY)
        db.add(c)
        c.receipt_no = (await book.bring_in(db, a, [(f["code"], Decimal(f["amount"])) for f in fee], c.paid_at, None)).receipt_no
        _note(a, at, a.applicant_name, "CHANGE_ASKED", f"Revised plan asked for, {c.change_no}: A scan room is added on the first floor")
        _note(a, c.paid_at, a.applicant_name, "CHANGE_PAID", f"Revised plan: fee paid, receipt {c.receipt_no}. To be decided by {c.due_at:%d %b %Y}")

    # buildings that stood already
    free = (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == tenant, PtxProperty.status == "ACTIVE", PtxProperty.latitude.isnot(None), PtxProperty.building_permission_no.is_(None)).order_by(PtxProperty.upin.desc()).limit(3))).scalars().all()
    spots = [("K. Vasudha", 210.0, "Balasamudram, Hanamkonda", 14, 18.0052, 79.5688), ("Sri Venkateswara Kalyana Mandapam", 640.0, "Girmajipet, Warangal", 35, 17.9719, 79.6012), ("N. Srinivas", 165.0, "Kakaji Colony, Hanamkonda", 48, 18.0108, 79.5515)]
    season = datetime.date(now.year, 4, 1)
    for i, (who, roof, where, ward, lat, lng) in enumerate(spots):
        p = free[i] if i < len(free) else None
        r = await rain(roof, owner_name=who, owner_mobile=f"900000040{i}", address=p.address if p is not None else where, ward_no=ward, lat=p.latitude if p is not None else lat, lng=p.longitude if p is not None else lng, asked_at=now - (500 if i else 6) * DAY, state="ASKED")
        if i == 0:
            r.due_at, r.upin = now + DAY, p.upin if p is not None else None  # Property Tax hears of it once it is certified
            continue
        await certificate(r, now - 490 * DAY, officer, season - (200 * DAY))
        if i == 2:
            r.state, r.remark, r.season_on = "STOPPED", "The pit is full of silt and takes no water", (now - 20 * DAY).date()
    mine = await rain(150.0, owner_name="K. Venkateshwarlu", username=CITIZEN, address="Plot 9, Excise colony, Hanamkonda", ward_no=48, lat=18.0121, lng=79.5423, asked_at=now - 60 * DAY, state="ASKED")
    await certificate(mine, now - 52 * DAY, officer, now.date())
    await db.commit()
    logger.info("Building Permissions demo: professionals, visits, changes, rainwater structures and trees added.")


async def seed_bpm_drawing(db: AsyncSession, tenant: str) -> None:
    """The plan of the school as a drawing: four floors round a courtyard, with the bays between the pillars of the ground floor."""
    if await db.scalar(select(BpmDrawing.id).where(BpmDrawing.tenant_id == tenant).limit(1)):
        return
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant, BpmApplication.project_name == "Little Angels School", BpmApplication.status == "INSPECTION"))
    if a is None or (a.plot_sqm, a.ground_cover_sqm, a.floors) != (3200, 1500, 4):
        return
    s = await settings_of(db, tenant)
    name = {x["code"]: x["name"] for x in s["drawing"]["layers"]}

    def box(code: str, x: float, y: float, w: float, h: float, after: str = "") -> Shape:
        return Shape(name[code] + after, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)

    def line(code: str, *points: Any) -> Shape:
        return Shape(name[code], list(points), False)
    court = (2464 - 1500) / 24  # 44 by 56 m round a courtyard 24 m wide
    bays = [box("PARKING", x, 5.4 + i * 2.5, 5, 2.5) for x in (3, 8, 37, 42) for i in range(22)] + [box("PARKING", 14 + i * 2.5, 55, 2.5, 5) for i in range(a.parking_slots - 88)]
    shapes = [box("PLOT", 0, 0, 50, 64), line("ROAD", (-6, -9), (56, -9)), box("BUILDING", 3, 5, 44, 56), box("BUILDING", 13, 13, 24, court), *bays, *[Shape(name["EV"], b.points, True) for b in bays[:20]],
              line("EXIT", (22, 5), (25, 5)), line("EXIT", (34, 61), (36, 61)), *[box("RAIN", 4 + i * 5, 1.2, 2, 2) for i in range(8)], box("SOLAR", 15, 54.5, 30, 6), box("SOLAR", 4, 14, 8, 20),
              *[x for after, left in (("_0", 70), ("_1_TO_3", 124)) for x in (box("FLOOR", left, 5, 44, 56, after), box("FLOOR", left + 10, 13, 24, court, after))], line("STAIR", (72, 8), (73.8, 8)), line("STAIR", (110, 58), (111.8, 58)), line("HEIGHT", (178, 0), (178, a.height_m))]
    text = write(shapes).encode()
    m = plan_drawing.measure(read(text), s["drawing"]["layers"])
    ref, folder = f"{uuid.uuid4().hex}.dxf", STORAGE_DIR / tenant
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(text)
    d = BpmDrawing(tenant_id=tenant, username=a.applicant_username or "demo", added_by=a.applicant_name, added_at=a.created_at, app_no=a.app_no, file_ref=ref, file_name="little-angels-school.dxf", unit=m["unit"], shapes_json=json.dumps({"shapes": m.pop("shapes"), "fronts": m.pop("fronts")}),
                   measured_json=json.dumps(m))
    rows = [r for r in loads(a.scrutiny_json, []) if not r["code"].startswith("DRAWN-")] + drawn_rows(s, d, a.building_use, None)
    a.scrutiny_json = d.report_json = json.dumps(rows)
    db.add(d)
    _note(a, a.created_at, a.applicant_name, "DRAWING_READ", f"The drawing was measured: {m['builtUpSqm']:g} sq m on {m['floors']} floors, {m['heightM']:g} m tall")
    await db.commit()


async def seed_bpm_survey(db: AsyncSession, tenant: str, officer: str) -> None:
    """A drone flight over the city, once Town Planning has its map: some buildings as permitted, some larger, some with no permit at all."""
    if await db.scalar(select(BpmSurvey.id).where(BpmSurvey.tenant_id == tenant).limit(1)):
        return
    apps = {a.project_name: a for a in (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == tenant, BpmApplication.lat.is_not(None)))).scalars().all()}

    def outline(lat: float, lng: float, wide: float, area: float, height: Optional[float], name: Optional[str] = None) -> Dict[str, Any]:
        x, y = wide / 2 / 105_900, area / wide / 2 / 110_600
        return {"type": "Feature", "properties": {"name": name, "height_m": height}, "geometry": {"type": "Polygon", "coordinates": [[[lng - x, lat - y], [lng + x, lat - y], [lng + x, lat + y], [lng - x, lat + y], [lng - x, lat - y]]]}}
    # how much of the permitted footprint and height stands there
    seen = [("Sri Sai Residency", 1.0, 1.0), ("Sai Ganesh Apartments", 1.08, 0.6), ("Small house, Rangampet", 1.45, 1.35), ("Prasad Clinic", 0.4, 0.3)]
    feats = [outline(a.lat, a.lng, round(a.ground_cover_sqm ** 0.5, 1), a.ground_cover_sqm * wide, round(a.height_m * tall, 1)) for name, wide, tall in seen if (a := apps.get(name)) is not None]
    feats += [outline(17.99655, 79.5815, 14, 210, 7.2, "Two floors by the lake"), outline(17.9871, 79.5642, 11, 130, 6.4, "House behind the bus depot"), outline(18.0066, 79.5331, 9, 95, None, "Shed on the bypass")]
    ctx: Any = SimpleNamespace(tenant_id=tenant, name=officer, staff=True)
    await take_in(db, ctx, SurveyIn(kind="DRONE", source="City drone unit, wards 14 to 56", taken_on=today() - 6 * DAY, features={"type": "FeatureCollection", "features": feats}))
    f = await db.scalar(select(BpmSurveyFind).where(BpmSurveyFind.tenant_id == tenant, BpmSurveyFind.name == "Shed on the bypass"))
    if f is not None:
        f.answer, f.note, f.answered_by, f.answered_at = "LEFT", "A bus shelter of the city, no permit needed", officer, utcnow() - 2 * DAY
    await db.commit()
