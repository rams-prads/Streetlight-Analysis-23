"""
Module 5 (TRL) start-up data.

Always: the 26 Trade Licence processes in the module catalogue. In development only: sample fee classes, trades and two
fee schedules (rates revised from 1 April 2023), licensing sign-ins, and a sample register of 2,117 trades spread over the
city's own wards, with each trade's licence years since it was first licensed, so every screen has something real to show.
The figures match the prototype the module was designed on: 1,846 licences ended on 31 March, of which 1,401 renewed on
time, 158 with a 25% late fee, 73 with 50% and 214 not yet; and 271 new this year. A few trades sit in Property Tax demo
properties, so their records show the property and its dues. A production deployment sets its own classes and notified
rates under Fee schedule.
"""
import datetime
import logging
import random
import re
import uuid
import zlib
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.module_kit import dumps, today, utcnow
from app.core.security import hash_password
from app.core.trl_calc import (
    concession_applies, late_percent, licence_year_of, rupees, validate_rules, work_out, working_json, year_end, year_label, year_start,
)
from app.db.models import ComponentModel, ModuleModel, User, Ward
from app.db.trl_models import TrlCounter, TrlEstablishment, TrlFeeSchedule, TrlLicenceYear, TrlTradeCategory, TrlTradeClass

logger = logging.getLogger("urban-trl")

TENANT = "GWMC"
SEED_ACTOR = "system.seed"
DEMO_PASSWORD = "Licence@123"

# SRS v2 and docs/MODULE_COMPONENTS_CATALOGUE.md: (code, name, kind, screen)
TRL_COMPONENTS = [
    ("TRL-T01", "New trade licence", "Process", "applications"),
    ("TRL-T02", "Part-area licence", "Process", "applications"),
    ("TRL-T03", "Temporary and seasonal licence", "Process", "applications"),
    ("TRL-T04", "PG, hostel, co-living and homestay licence", "Process", "applications"),
    ("TRL-T05", "Fee set-up", "Workflow", "fees"),
    ("TRL-T06", "Rebates, exemptions and penalties", "Service", "renewals"),
    ("TRL-T07", "Renewal and auto-renewal", "Process", "renewals"),
    ("TRL-T08", "Change of trade, area, partners or owner", "Process", "applications"),
    ("TRL-T09", "Shifting of premises", "Process", "applications"),
    ("TRL-T10", "Suspension and cancellation", "Process", "trades"),
    ("TRL-T11", "Surrender and closure", "Process", "applications"),
    ("TRL-T12", "Monthly verification drive", "Process", "unlicensed"),
    ("TRL-T13", "Detection of unlicensed trades", "Service", "unlicensed"),
    ("TRL-T14", "Risk-based inspection", "Process", "inspections"),
    ("TRL-T15", "Revision petitions and appeals", "Process", "applications"),
    ("TRL-T16", "Fire NOC check", "Service", "applications"),
    ("TRL-T17", "Other statutory registrations", "Service", "applications"),
    ("TRL-T18", "Establishment master publication", "Service", "trades"),
    ("TRL-T19", "Payment, GST and Finance posting", "Service", "trades"),
    ("TRL-T20", "Dashboards", "Report", "home"),
    ("TRL-T21", "Industry, MSME and startup licensing", "Process", "applications"),
    ("TRL-T22", "Vendor survey and Town Vending Committee", "Process", "vending"),
    ("TRL-T23", "Vending plan and zones", "Workflow", "vending"),
    ("TRL-T24", "Certificate of vending and ID card", "Process", "vending"),
    ("TRL-T25", "Food trucks, mobile food courts and night markets", "Process", "vending"),
    ("TRL-T26", "Vending enforcement, relocation and disputes", "Process", "vending"),
]

TRL_USERS = [
    ("licensing.officer@gwmc.gov.in", "K. Lavanya (Licensing Officer)", "licensing_officer"),
    ("licensing.inspector@gwmc.gov.in", "K. Naresh (Licensing Inspector)", "licensing_inspector"),
    ("licensing.inspector2@gwmc.gov.in", "M. Swapna (Licensing Inspector)", "licensing_inspector"),
    ("licensing.inspector3@gwmc.gov.in", "P. Anil (Licensing Inspector)", "licensing_inspector"),
]
# people who already have a sign-in for other modules and also work in Trade Licences
ALSO_TRL = ["commissioner@gwmc.gov.in", "cashier@gwmc.gov.in"]

# ---- sample fee rules -----------------------------------------------------------------------------------------------
# (code, name, basis, unit, examples, rates from 1 Apr 2023, rates before)
CLASSES = [
    ("A", "Shops and services", "AREA_ROAD", None, "Kirana, medical shop, mobiles", [1, 1.5, 2], [0.8, 1.2, 1.6]),
    ("B", "Food and lodging", "AREA_ROAD", None, "Tiffin centre, bakery, tea stall", [1.5, 2.25, 3], [1.2, 1.8, 2.4]),
    ("C", "Wholesale and storage", "AREA_ROAD", None, "Wholesale grocery, godown", [1.25, 1.75, 2.5], [1, 1.4, 2]),
    ("D", "Dangerous and offensive", "AREA_ROAD", None, "Fuel station, LPG godown, meat shop", [3, 4, 5], [2.4, 3.2, 4]),
    ("E", "Industry", "AREA_SCALE", None, "Rice mill, food processing, printing press", [4, 5.5, 7], [3.2, 4.4, 5.6]),
    ("H", "Hostels and paying guests", "PER_UNIT", "bed", "Hostels, paying guests, co-living", [150], [120]),
    ("S", "Homestays and short stays", "PER_UNIT", "room", "Homestays, guest houses, short-term rentals", [300], [240]),
]
SCHEDULE_START = datetime.date(2016, 4, 1)
REVISED = datetime.date(2023, 4, 1)


def _rules(revised: bool) -> Dict:
    return {
        "roadBands": [{"upTo": 20}, {"upTo": 30}, {"upTo": None}],
        "scales": [{"name": "Small", "upTo": 5000}, {"name": "Medium", "upTo": 15000}, {"name": "Large", "upTo": None}],
        "rates": {c[0]: (c[5] if revised else c[6]) for c in CLASSES},
        "minimumFee": 500 if revised else 400, "temporaryPerDay": 50 if revised else 40, "msmePercent": 50, "msmeYears": 3,
        "lateSteps": [{"from": "04-01", "percent": 25}, {"from": "07-01", "percent": 50}],
    }


# (code, name, class, risk, area range in sq ft, weight in the register, words for shop names)
TRADES = [
    ("kirana", "Kirana and general store", "A", "LOW", (120, 600), 16, ["Kirana", "General Stores", "Super Market"]),
    ("medical", "Medical shop", "A", "LOW", (150, 400), 7, ["Medicals", "Pharmacy"]),
    ("mobile", "Mobiles and electronics", "A", "LOW", (100, 500), 7, ["Mobiles", "Electronics"]),
    ("textile", "Textiles and garments", "A", "LOW", (200, 1500), 7, ["Textiles", "Garments", "Collections"]),
    ("salon", "Beauty parlour and salon", "A", "LOW", (120, 500), 5, ["Beauty Parlour", "Hair Salon"]),
    ("xerox", "Stationery and xerox", "A", "LOW", (80, 300), 4, ["Xerox", "Stationery"]),
    ("hardware", "Hardware and paints", "A", "LOW", (200, 1200), 4, ["Hardwares", "Paints"]),
    ("clinic", "Clinic and diagnostic centre", "A", "MEDIUM", (300, 2000), 4, ["Clinic", "Diagnostics"]),
    ("tailor", "Tailoring", "A", "LOW", (80, 300), 3, ["Tailors", "Ladies Tailors"]),
    ("jewel", "Jewellery", "A", "LOW", (200, 900), 3, ["Jewellers"]),
    ("coaching", "Coaching centre", "A", "LOW", (400, 2500), 3, ["Academy", "Coaching Centre"]),
    ("office", "Office and IT services", "A", "LOW", (300, 3000), 3, ["Technologies", "Consultants"]),
    ("tiffin", "Tiffin centre and restaurant", "B", "MEDIUM", (200, 1500), 9, ["Tiffin Centre", "Family Restaurant", "Tiffins"]),
    ("bakery", "Bakery and sweets", "B", "MEDIUM", (150, 800), 5, ["Bakery", "Sweets"]),
    ("tea", "Tea stall and juice centre", "B", "LOW", (60, 250), 5, ["Tea Point", "Juice Centre"]),
    ("lodge", "Lodge and hotel", "B", "HIGH", (1500, 9000), 2, ["Lodge", "Residency"]),
    ("hall", "Function hall", "B", "HIGH", (4000, 15000), 1, ["Function Hall", "Convention"]),
    ("hostel", "Paying guest and hostel", "H", "HIGH", (0, 0), 3, ["Ladies Hostel", "Mens Hostel", "PG"]),
    ("stay", "Homestay and short-term rental", "S", "MEDIUM", (0, 0), 1, ["Homestay", "Guest House"]),
    ("wholesale", "Wholesale grocery", "C", "LOW", (600, 4000), 3, ["Traders", "Agencies"]),
    ("godown", "Godown and cold storage", "C", "MEDIUM", (2000, 12000), 1, ["Cold Storage", "Warehouse"]),
    ("fuel", "Fuel station", "D", "HIGH", (3000, 9000), 1, ["Fuel Station", "Filling Station"]),
    ("lpg", "LPG cylinder godown", "D", "HIGH", (800, 2500), 1, ["Gas Agency"]),
    ("meat", "Meat and chicken shop", "D", "MEDIUM", (100, 400), 4, ["Chicken Centre", "Mutton Shop"]),
    ("fert", "Fertilisers and pesticides", "D", "HIGH", (300, 1500), 1, ["Fertilisers", "Agro Chemicals"]),
    ("workshop", "Automobile workshop", "D", "MEDIUM", (400, 2500), 3, ["Auto Works", "Motors"]),
    ("mill", "Rice mill and food processing", "E", "HIGH", (4000, 20000), 1, ["Rice Mill", "Foods"]),
    ("press", "Printing press", "E", "MEDIUM", (800, 4000), 1, ["Printers", "Offset Printers"]),
]
INSPECTED_FIRST = {"lodge", "hall"}


def _general(code: str, cls: str) -> bool:
    return cls not in ("D", "E", "H", "S") and code not in INSPECTED_FIRST


def _decide_days(code: str, cls: str) -> int:
    return 0 if _general(code, cls) else 15 if cls in ("D", "E") else 7


# ---- sample register ------------------------------------------------------------------------------------------------
# roads are named after the ward they run through: (pattern, width in ft)
ROADS = [("{} Main Road", 40), ("{} Market Road", 30), ("{} Cross Road", 26), ("{} Bazaar Street", 22), ("{} 2nd Lane", 16),
         ("{} 3rd Lane", 12), ("{} Bypass Road", 60)]
PREFIX = ["Sri", "New", "Sai", "Lakshmi", "Balaji", "Sri Venkateswara", "Ganesh", "Annapurna", "Bharat", "Durga", "Krishna", "Royal", "Star",
          "Hanuman", "Vijaya", "Sree Rama", "Mahalakshmi", "Navya", "Sneha", "Global", "City", "Deccan", "Prime", "Janata", "Sunrise",
          "Om Sai", "Srinivasa", "Al-Noor", "Madina", "Bethel", "Kakatiya", "Bhadrakali"]
PEOPLE = [
    (["Ramesh", "Suresh", "Lakshmi", "Srinivas", "Padma", "Venkatesh", "Anjali", "Mahesh", "Kavitha", "Rajesh", "Sunitha", "Prakash", "Swapna",
      "Naresh", "Radhika", "Kiran", "Madhavi", "Ravi", "Shobha", "Anil", "Gopal", "Uma", "Vamshi", "Divya", "Harish"],
     ["Reddy", "Rao", "Goud", "Sharma", "Yadav", "Naidu", "Kumar", "Chary", "Varma", "Gupta", "Achari", "Patel"]),
    (["Farida", "Imran", "Salma", "Ayesha", "Mohammed", "Sameer", "Nazia"], ["Khan", "Ahmed", "Shaikh", "Siddiqui"]),
    (["Joseph", "Mary", "John", "Grace"], ["Thomas", "David", "Paul"]),
]
PAY_MODES = ["UPI", "UPI", "UPI", "CARD", "NETBANKING", "CASH", "CASH"]
# Property Tax demo properties that hold a trade:
# (owner name in Property Tax, trade, proprietor, outcome this year, first year, licensed area in sq ft)
LINKED = [
    ("Sri Venkateswara Textiles", "textile", "Gopal Gupta", "ON_TIME", 2016, 2200),
    ("Kakatiya Diagnostics", "clinic", "Swapna Reddy", "NOT_RENEWED", 2018, 3000),
    ("Hotel Kakatiya Residency", "lodge", "Imran Khan", "P50", 2019, 5200),
    ("Warangal Rice Mills", "mill", "Ravi Kumar", "ON_TIME", 2017, 8000),
    ("Sri Lakshmi Jewellers", "jewel", "Srinivas Rao", "P25", 2020, 1800),
]


async def _sync_components(db: AsyncSession) -> None:
    if not await db.scalar(select(ModuleModel.code).where(ModuleModel.code == "TRL")):
        return
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "TRL"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(TRL_COMPONENTS, start=1):
        row = rows.get(code)
        if row is None:
            db.add(ComponentModel(parent_module_code="TRL", code=code, name=name, description=f"{name} - Granular RBAC process under TRL",
                                  component_type=kind, route_path=f"/modules/trl/{screen}", frontend_permission_key=f"{code}:VIEW",
                                  backend_api_permission_key=f"TRL:{code}:EXECUTE",
                                  supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"],
                                  dependencies=[], status="Published", display_order=order))
        elif row.name != name or row.route_path != f"/modules/trl/{screen}":
            row.name, row.component_type, row.route_path, row.display_order = name, kind, f"/modules/trl/{screen}", order
            row.description = f"{name} - Granular RBAC process under TRL"
    await db.commit()


async def _seed_users(db: AsyncSession) -> None:
    for username, name, role in TRL_USERS:
        if not await db.scalar(select(User.id).where(User.username == username)):
            db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD),
                        full_name=name, role=role, assigned_modules="TRL"))
    for username in ALSO_TRL:
        user = await db.scalar(select(User).where(User.username == username))
        if user is not None and "TRL" not in (user.assigned_modules or "").split(","):
            user.assigned_modules = ",".join(filter(None, [user.assigned_modules, "TRL"]))
    await db.commit()


async def _seed_rules(db: AsyncSession) -> bool:
    """Sample classes, trades and fee schedules. Returns False when the city already has its classes."""
    if await db.scalar(select(TrlTradeClass.id).where(TrlTradeClass.tenant_id == TENANT).limit(1)):
        return False
    for order, (code, name, basis, unit, examples, _, _) in enumerate(CLASSES, start=1):
        db.add(TrlTradeClass(tenant_id=TENANT, code=code, name=name, basis=basis, unit=unit, examples=examples, display_order=order))
    for order, (code, name, cls, risk, _, _, _) in enumerate(TRADES, start=1):
        db.add(TrlTradeCategory(tenant_id=TENANT, code=code, name=name, class_code=cls, risk=risk, is_general=_general(code, cls),
                                decide_days=_decide_days(code, cls), display_order=order))
    bases = {c[0]: c[2] for c in CLASSES}
    for start, revised, reference in ((SCHEDULE_START, False, "Sample rates, 2016 (not the council's notified rates)"),
                                      (REVISED, True, "Sample rates, revised 2023 (not the council's notified rates)")):
        db.add(TrlFeeSchedule(tenant_id=TENANT, effective_from=start, reference=reference, source="SAMPLE",
                              rules_json=dumps(validate_rules(_rules(revised), bases)), created_by=SEED_ACTOR,
                              note="Sample rates for the demonstration city. Load the council's notified rates as a new schedule."))
    await db.commit()
    return True


def _road_names(ward: Ward) -> List[tuple]:
    base = re.sub(r"\s+(Road|Street|Lane)$", "", ward.ward_name.strip())
    return [(pattern.format(base), width) for pattern, width in ROADS]


async def _seed_register(db: AsyncSession) -> None:
    """The sample register of 2,117 trades, each with its licence years. Only when the city has no trades yet."""
    if await db.scalar(select(TrlEstablishment.id).where(TrlEstablishment.tenant_id == TENANT).limit(1)):
        return
    wards = (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all()
    if not wards:
        logger.warning("Trade licence sample register skipped: the city has no wards.")
        return
    cats = {c.code: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT))).scalars().all()}
    classes = {c.code: c for c in (await db.execute(select(TrlTradeClass).where(TrlTradeClass.tenant_id == TENANT))).scalars().all()}
    schedules = (await db.execute(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == TENANT)
                                  .order_by(TrlFeeSchedule.effective_from))).scalars().all()
    if not cats or not schedules:
        return
    from app.core.module_kit import loads

    rules_of = [(s.effective_from, s.id, loads(s.rules_json, {})) for s in schedules]

    def schedule_for(d: datetime.date):
        found = None
        for start, sid, rules in rules_of:
            if start <= d:
                found = (sid, rules)
        return found

    rnd = random.Random(46021)
    now = today()
    year = licence_year_of(now)
    roads = {w.id: _road_names(w) for w in wards}
    trades = [t for t in TRADES if t[0] in cats]
    weights = [t[5] for t in trades]

    def person() -> str:
        x = rnd.random()
        first, last = PEOPLE[0] if x < 0.82 else PEOPLE[1] if x < 0.94 else PEOPLE[2]
        return f"{rnd.choice(first)} {rnd.choice(last)}"

    def road_for(code: str, ward: Ward):
        options = roads[ward.id]
        if code in ("fuel", "lpg"):
            options = [r for r in options if r[1] >= 40]
        elif code in ("mill", "press", "godown", "hall", "lodge"):
            options = [r for r in options if r[1] >= 26]
        else:
            wide = rnd.random() < 0.72
            options = [r for r in options if (r[1] >= 24) == wide] or options
        return rnd.choice(options)

    def day_in(start: datetime.date, span: int, power: float = 1.0) -> datetime.date:
        return start + datetime.timedelta(days=int(span * rnd.random() ** power))

    def charge(est: Dict, y: int, paid_on: Optional[datetime.date], outcome: str) -> Dict:
        """One licence year: the fee on the rules in force when the year began, any late fee, and the payment."""
        sid, rules = schedule_for(max(year_start(y), SCHEDULE_START))
        cls = classes[est["_cls"]]
        w = work_out(rules, cls.basis, cls.code, area=est["area_sqft"], width=est["road_width_ft"], units=est["units"],
                     concession=concession_applies(rules, est["is_msme"], est["first_year"], y))
        fee = w["total"]
        percent = late_percent(rules, y, paid_on) if paid_on and outcome != "NEW" else 0
        late = rupees(fee * percent / 100)
        return {"id": str(uuid.uuid4()), "tenant_id": TENANT, "establishment_id": est["id"], "year": y, "outcome": outcome, "fee": fee,
                "late_percent": percent, "late_fee": late, "paid": fee + late if paid_on else Decimal("0"), "paid_on": paid_on,
                "receipt_no": None, "pay_mode": rnd.choice(PAY_MODES) if paid_on else None, "schedule_id": sid,
                "working_json": dumps(working_json(w))}

    def make(code: str, ward: Ward, *, name=None, owner=None, area=None, road=None, door=None, first=None, msme=None) -> Dict:
        t = next(x for x in TRADES if x[0] == code)
        cls = t[2]
        rname, rwidth = road or road_for(code, ward)
        if cls in ("H", "S"):
            units, sqft = (rnd.randint(12, 60) if cls == "H" else rnd.randint(2, 6)), rnd.randint(1500, 6000)
        else:
            units, sqft = 0, area or int(round(rnd.randint(t[4][0], t[4][1]) / 10.0) * 10)
        return {"id": str(uuid.uuid4()), "tenant_id": TENANT, "licence_no": "", "name": name or f"{rnd.choice(PREFIX)} {rnd.choice(t[6])}",
                "owner_name": owner or person(), "owner_mobile": f"9100{rnd.randint(100000, 999999)}" if rnd.random() > 0.08 else None,
                "category_id": cats[code].id, "ward_id": ward.id, "door_no": door or f"{ward.ward_number}-{rnd.randint(1, 40)}/{rnd.randint(1, 12)}",
                "road_name": rname, "road_width_ft": float(rwidth), "area_sqft": sqft, "units": units, "ptx_property_id": None,
                "property_upin": None, "is_msme": msme if msme is not None else (cls == "E" and rnd.random() < 0.5), "status": "IN_FORCE",
                "first_year": first if first is not None else rnd.randint(2016, year - 1), "valid_to": None, "closed_on": None,
                "_cls": cls, "_seq": 0}

    outcomes = ["ON_TIME"] * 1401 + ["P25"] * 158 + ["P50"] * 73 + ["NOT_RENEWED"] * 214
    rnd.shuffle(outcomes)

    # the trades that sit in Property Tax demo properties take the place of generated ones with the same outcome
    from app.db.ptx_models import PtxParty, PtxProperty
    linked = []
    for owner_in_ptx, code, proprietor, outcome, first, area in LINKED:
        prop = await db.scalar(select(PtxProperty).join(PtxParty, PtxParty.property_id == PtxProperty.id)
                               .where(PtxProperty.tenant_id == TENANT, PtxParty.full_name == owner_in_ptx).limit(1))
        ward = next((w for w in wards if prop is not None and w.id == prop.ward_id), None)
        if prop is None or ward is None or code not in cats or outcome not in outcomes:
            continue
        outcomes.remove(outcome)
        # the address reads "door, street, area": the street is the first part that is not the door number
        parts = [p.strip() for p in prop.address.split(",") if p.strip() and p.strip() != (prop.door_no or "") and not p.strip()[0].isdigit()]
        street = parts[0] if parts else _road_names(ward)[0][0]
        width = 40 if "Main Road" in street else 30
        est = make(code, ward, name=owner_in_ptx, owner=proprietor, area=area, road=(street, width), door=prop.door_no, first=first, msme=False)
        est["ptx_property_id"], est["property_upin"] = prop.id, prop.upin
        linked.append((est, outcome))

    ests: List[tuple] = []
    for i, outcome in enumerate(outcomes):
        code = rnd.choices(trades, weights)[0][0]
        ests.append((make(code, wards[i % len(wards)] if rnd.random() < 0.6 else rnd.choice(wards)), outcome))
    ests.extend(linked)
    for i in range(271):
        code = rnd.choices(trades, weights)[0][0]
        est = make(code, rnd.choice(wards), first=year)
        ests.append((est, "NEW"))
    for i, (est, _) in enumerate(ests):
        est["_seq"] = i

    # licence numbers run in the order trades were first licensed, oldest first
    ests.sort(key=lambda p: (p[0]["first_year"], p[0]["_seq"]))
    for n, (est, _) in enumerate(ests, start=1):
        est["licence_no"] = f"TL-{100000 + n}"

    year_rows: List[Dict] = []
    for est, outcome in ests:
        first = est["first_year"]
        # every year before this one
        for y in range(first, year):
            if y == first:
                paid_on = day_in(year_start(y), 200)
                year_rows.append(charge(est, y, paid_on, "NEW"))
                continue
            x = rnd.random()
            if x < 0.8:
                paid_on, kind = day_in(datetime.date(y, 1, 2), 88, 0.6), "ON_TIME"
            elif x < 0.92:
                paid_on, kind = day_in(year_start(y), 90, 2), "LATE"
            else:
                paid_on, kind = day_in(datetime.date(y, 7, 1), 150, 1.8), "LATE"
            year_rows.append(charge(est, y, paid_on, kind))
        # this year
        if outcome == "NEW":
            paid_on = min(day_in(year_start(year), 250), now)
            year_rows.append(charge(est, year, paid_on, "NEW"))
        elif outcome == "ON_TIME":
            year_rows.append(charge(est, year, day_in(datetime.date(year, 1, 2), 88, 1 / 1.7), "ON_TIME"))
        elif outcome in ("P25", "P50"):
            paid_on = day_in(year_start(year), 90, 2) if outcome == "P25" else day_in(datetime.date(year, 7, 1), 159, 1.8)
            if paid_on > now:
                outcome = "NOT_RENEWED"
            else:
                year_rows.append(charge(est, year, paid_on, "LATE"))
        if outcome == "NOT_RENEWED":
            year_rows.append(charge(est, year, None, "NOT_RENEWED"))
            est["status"], est["valid_to"] = "NOT_RENEWED", year_end(year - 1)
        else:
            est["valid_to"] = year_end(year)

    # receipts are numbered in the order they were paid, per licence year
    per_year: Dict[int, int] = {}
    for row in sorted((r for r in year_rows if r["paid_on"]), key=lambda r: (r["paid_on"], r["id"])):
        per_year[row["year"]] = per_year.get(row["year"], 0) + 1
        row["receipt_no"] = f"TLR/{year_label(row['year'])}/{per_year[row['year']]:06d}"

    clean = [{k: v for k, v in est.items() if not k.startswith("_")} for est, _ in ests]
    await db.execute(insert(TrlEstablishment), clean)
    for start in range(0, len(year_rows), 2000):
        await db.execute(insert(TrlLicenceYear), year_rows[start:start + 2000])
    db.add(TrlCounter(tenant_id=TENANT, name="licence", value=100000 + len(ests)))
    await db.commit()
    logger.info("Trade licence sample register seeded: %s trades, %s licence years (development only).", len(ests), len(year_rows))


async def seed_trl_data(db: AsyncSession) -> None:
    await _sync_components(db)
    if settings.ENVIRONMENT != "development":
        return
    await _seed_users(db)
    await _seed_rules(db)
    await _seed_register(db)
    from app.db.fin_seed import seed_module_posting
    from app.db.trl_seed_desk import seed_desk, seed_needs
    await seed_needs(db)
    await seed_desk(db)
    from app.db.trl_seed_desk import seed_phase3
    await seed_phase3(db)
    from app.db.trl_seed_field import seed_phase4
    await seed_phase4(db)
    from app.db.trl_seed_vending import seed_phase5
    await seed_phase5(db)
    from app.db.trl_seed_desk import seed_gst
    await seed_gst(db)
    from app.db.trl_seed_more import seed_more
    await seed_more(db)
    await seed_module_posting(db, "TRL")


# ------------------------------------------------------------------------------------------------
# Trades on the map (GIS phase G1): sample positions for the demonstration city
# ------------------------------------------------------------------------------------------------

def _spread(key: str) -> float:
    """A fixed number between 0 and 1 for a text, the same on every run (Python's own hash changes between runs)."""
    return (zlib.crc32(key.encode("utf-8")) % 10007) / 10007


def sample_road_line(shape: dict, road: str) -> tuple:
    """
    A road as a line across its ward, for the demonstration city only: the longest of a few chords between points inside the
    ward's outline, the same on every run.
    """
    from app.core import geo
    box = geo.bbox(shape)
    rnd = random.Random(f"{box}:{road}")  # not the ward's id: that differs in every new database
    inside = []
    for _ in range(400):
        pt = (rnd.uniform(box[0], box[2]), rnd.uniform(box[1], box[3]))
        if geo.contains(shape, *pt):
            inside.append(pt)
        if len(inside) >= 8:
            break
    if len(inside) < 2:
        c = geo.centroid(shape)
        inside = [c, c]
    pairs = [(a, b) for i, a in enumerate(inside) for b in inside[i + 1:]]
    return max(pairs, key=lambda ab: geo.distance_m(*ab))


async def seed_trl_places(db: AsyncSession) -> None:
    """
    The demonstration city has only a few Property Tax properties, so most sample trades have no plot to stand on. Each one is
    given a sample position on its own road: every road a trade names is laid as a straight line across the trade's ward, and
    the trade stands beside it, on either side, by its door number. These positions are marked SAMPLE and drawn as approximate.
    Runs after the City Map outlines are drawn (main.py), in development only, and once.
    """
    if settings.ENVIRONMENT != "development":
        return
    from app.core import geo
    from app.db.gis_models import GisGeometry
    from app.db.trl_models import TrlApplication, TrlPlace, TrlSuspect

    if await db.scalar(select(TrlPlace.id).where(TrlPlace.tenant_id == TENANT, TrlPlace.source == "SAMPLE").limit(1)):
        return
    shapes = dict((await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
        GisGeometry.tenant_id == TENANT, GisGeometry.kind == "WARD"))).all())
    if not shapes:
        return
    lines: Dict[tuple, tuple] = {}

    def road_line(ward_id: str, road: str):
        if (ward_id, road) not in lines:
            lines[(ward_id, road)] = sample_road_line(shapes[ward_id], road)
        return lines[(ward_id, road)]

    def beside(ward_id: str, road: Optional[str], width_ft: float, door: str) -> Optional[tuple]:
        if ward_id not in shapes:
            return None
        (x1, y1), (x2, y2) = road_line(ward_id, road or "-")
        t = 0.06 + 0.88 * _spread(f"{road}:{door}")
        x, y = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
        length = geo.distance_m((x1, y1), (x2, y2)) or 1.0
        # across the road: half its width plus a shop's frontage, to the left or right
        off = ((width_ft or 20) * 0.3048) / 2 + 6 + 6 * _spread(f"depth:{door}")
        side = 1 if _spread(f"side:{door}") < 0.5 else -1
        ux, uy = (x2 - x1) / length * geo.m_per_deg_lng(y), (y2 - y1) / length * geo.M_PER_DEG_LAT  # metres per metre along the road
        nx, ny = -uy, ux
        norm = (nx ** 2 + ny ** 2) ** 0.5 or 1.0
        return (x + side * off * nx / norm / geo.m_per_deg_lng(y), y + side * off * ny / norm / geo.M_PER_DEG_LAT)

    rows: List[Dict] = []

    def add(kind: str, rid: str, spot: Optional[tuple]) -> None:
        if spot:
            rows.append({"id": str(uuid.uuid4()), "tenant_id": TENANT, "ref_kind": kind, "ref_id": rid, "latitude": round(spot[1], 7),
                         "longitude": round(spot[0], 7), "source": "SAMPLE", "accuracy_m": None, "set_by": SEED_ACTOR, "set_at": utcnow()})

    for e in (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == TENANT,
                                                              TrlEstablishment.ptx_property_id.is_(None)))).scalars().all():
        add("ESTABLISHMENT", e.id, beside(e.ward_id, e.road_name, e.road_width_ft, e.door_no or e.id))
    for s in (await db.execute(select(TrlSuspect).where(TrlSuspect.tenant_id == TENANT))).scalars().all():
        add("SUSPECT", s.id, beside(s.ward_id, s.road_name, 30, s.door_no or s.id))
    for a in (await db.execute(select(TrlApplication).where(TrlApplication.tenant_id == TENANT, TrlApplication.establishment_id.is_(None),
                                                            TrlApplication.ptx_property_id.is_(None)))).scalars().all():
        add("APPLICATION", a.id, beside(a.ward_id, a.road_name, a.road_width_ft, a.door_no or a.id))
    for i in range(0, len(rows), 500):
        await db.execute(insert(TrlPlace), rows[i:i + 500])
    await db.commit()
    logger.info("Trade licences: %d sample positions on the map.", len(rows))


async def seed_city_layers(db: AsyncSession) -> None:
    """
    Sample city layers for the demonstration city (GIS phase G3): a road line for every road a trade or a property names, with
    the width its trades record; residential land with commercial strips along the trading roads and one industrial block; and
    a school in each ward. All marked approximate, until the city's own files are loaded. Development only, and once.
    """
    if settings.ENVIRONMENT != "development":
        return
    from app.api.v1.trl.licensing import road_from_address
    from app.core import geo
    from app.db.gis_models import GisFeature, GisGeometry
    from app.db.ptx_models import PtxProperty

    if await db.scalar(select(GisFeature.id).where(GisFeature.tenant_id == TENANT).limit(1)):
        return
    shapes = dict((await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
        GisGeometry.tenant_id == TENANT, GisGeometry.kind == "WARD"))).all())
    if not shapes:
        return
    keys = set()

    def add(layer: str, key: str, geometry: dict, **values) -> None:
        if key in keys:
            return
        keys.add(key)
        box = geo.line_bbox(geometry) or geo.bbox(geometry)
        if box is None:
            x, y = geometry["coordinates"]
            box = (x, y, x, y)
        db.add(GisFeature(tenant_id=TENANT, layer=layer, feature_key=key[:120], geometry=geometry, min_lng=box[0], min_lat=box[1],
                          max_lng=box[2], max_lat=box[3], source="DEMO_APPROX", is_approximate=True, updated_by=SEED_ACTOR, **values))

    def strip(a, b, half: float) -> dict:
        """A rectangle reaching `half` metres each side of a road segment."""
        kx, ky = geo.m_per_deg_lng(a[1]), geo.M_PER_DEG_LAT
        dx, dy = (b[0] - a[0]) * kx, (b[1] - a[1]) * ky
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        nx, ny = -dy / length * half / kx, dx / length * half / ky
        ring = [[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]]
        return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}

    widths: Dict[tuple, Dict[float, int]] = {}
    for ward_id, road, width in (await db.execute(select(TrlEstablishment.ward_id, TrlEstablishment.road_name, TrlEstablishment.road_width_ft)
                                                   .where(TrlEstablishment.tenant_id == TENANT, TrlEstablishment.road_width_ft > 0))).all():
        if road:
            tally = widths.setdefault((ward_id, road), {})
            tally[width] = tally.get(width, 0) + 1
    usual = {key: max(tally, key=lambda w: (tally[w], w)) for key, tally in widths.items()}

    for (ward_id, road), width in sorted(usual.items()):
        if ward_id not in shapes:
            continue
        a, b = sample_road_line(shapes[ward_id], road)
        add("ROAD", f"{road}@{ward_id[:8]}", {"type": "LineString", "coordinates": [list(a), list(b)]}, name=road, width_ft=width,
            notified="Main" in road)
        add("LANDUSE", f"shops {road}@{ward_id[:8]}", strip(a, b, 35.0), name=f"Along {road}", kind="COMMERCIAL")

    # the road in front of each property in Property Tax, so an application there has a road to be matched with
    props = (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == TENANT, PtxProperty.latitude.isnot(None))
                              .order_by(PtxProperty.upin))).scalars().all()
    for p in props:
        road = road_from_address(p) or "Colony Road"
        width = usual.get((p.ward_id, road), 30.0)
        dx, dy = 45.0 / geo.m_per_deg_lng(p.latitude), 9.0 / geo.M_PER_DEG_LAT
        add("ROAD", f"front {p.upin}", {"type": "LineString", "coordinates": [[p.longitude - dx, p.latitude - dy], [p.longitude + dx, p.latitude - dy]]},
            name=road, width_ft=width, notified="Main" in road)

    wards = (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all()
    for i, w in enumerate(wards):
        if w.id not in shapes:
            continue
        add("LANDUSE", f"homes {w.ward_number}", shapes[w.id], name=f"Ward {w.ward_number}", kind="RESIDENTIAL")
        cx, cy = geo.centroid(shapes[w.id])
        school = (cx + 120.0 / geo.m_per_deg_lng(cy), cy + 90.0 / geo.M_PER_DEG_LAT)
        add("PLACE", f"school {w.ward_number}", {"type": "Point", "coordinates": list(school)}, name=f"Government School, {w.ward_name}", kind="SCHOOL")
        if i == len(wards) - 1:
            x, y = cx - 200.0 / geo.m_per_deg_lng(cy), cy - 160.0 / geo.M_PER_DEG_LAT
            add("LANDUSE", "industry", strip((x - 90.0 / geo.m_per_deg_lng(y), y), (x + 90.0 / geo.m_per_deg_lng(y), y), 70.0),
                name=f"Industrial block, {w.ward_name}", kind="INDUSTRIAL")
    await db.commit()
    logger.info("Trade licences: %d sample city features on the map.", len(keys))

