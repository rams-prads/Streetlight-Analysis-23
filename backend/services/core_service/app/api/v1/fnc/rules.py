"""
Fire NOC (module FNC). SRS v0.35 process numbers (FNC-N01 to N17) are used below; the first slice was numbered differently.
  N02 applicability by occupancy and height (state pack, with effective dates) and issuing authority by height, plus risk grading;
  N03 provisional / N04 final / N05 renewal / N06 establishment / N12 event applications, linked to the property's UPIN;
  N07 inspection with checklist (fire tower and command room from 24 m); N08 deficiency notice with a deadline and re-inspection;
  N13 fee (exact rupees; the gateway is still a stand-in that posts nothing to Finance); N14 register with a QR anyone can check
  and a status check other modules can call by UPIN; N05 expiry reminders (expiring list); N15 risk map and City Map layers;
  N17 dashboard. The NOC is issued by a different officer from the one who inspected (a second check).

Occupancy kinds, risk points and bands, fees, validity, the checklist and the hydrant register are data in fnc_settings,
seeded per city (DEFAULT_SETTINGS below is only the first-run default) and kept by the fire cell.

This file holds the rules and what is worked out from them. The pages are in desk.py, the fire plan and live tests in plan.py, the tie to Building
Permissions and to the property in link.py, and the money in money.py.
"""
import datetime
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import commas, utcnow
from app.db.fnc_models import FncApplication, FncCounter, FncSetting
from app.db.fnc_work_models import FncDetail

CHIEF_ROLES = {"super_admin", "system_admin", "commissioner"}
STAFF_ROLES = CHIEF_ROLES | {"fire_officer"}
KINDS = {"PROVISIONAL", "FINAL", "RENEWAL", "ESTABLISHMENT", "EVENT"}
LASTING = {"FINAL", "RENEWAL", "ESTABLISHMENT"}  # a NOC for a building that stands, so it goes on the register of buildings
GRADES = ["LOW", "MODERATE", "HIGH", "SEVERE"]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "occupancies": [
        {"code": "RESIDENTIAL_HIGHRISE", "en": "Residential high-rise", "te": "నివాస బహుళ అంతస్తు", "points": 20},
        {"code": "COMMERCIAL", "en": "Shops, offices and malls", "te": "దుకాణాలు, కార్యాలయాలు, మాల్స్", "points": 30},
        {"code": "EDUCATIONAL", "en": "Schools and colleges", "te": "పాఠశాలలు, కళాశాలలు", "points": 30},
        {"code": "HOTEL", "en": "Hotels and lodges", "te": "హోటళ్లు, లాడ్జీలు", "points": 35},
        {"code": "STORAGE", "en": "Godowns and storage", "te": "గోదాములు", "points": 35},
        {"code": "ASSEMBLY", "en": "Cinemas, function halls, places of worship", "te": "సినిమా హాళ్లు, ఫంక్షన్ హాళ్లు", "points": 40},
        {"code": "INDUSTRIAL", "en": "Factories and workshops", "te": "కర్మాగారాలు", "points": 40},
        {"code": "HOSPITAL", "en": "Hospitals and nursing homes", "te": "ఆసుపత్రులు", "points": 45},
        {"code": "EVENT", "en": "Event or temporary structure", "te": "కార్యక్రమం / తాత్కాలిక నిర్మాణం", "points": 30},
    ],
    # points added when a measure is over a threshold (the highest band that applies counts)
    "risk.points": {
        "heightM": [[15, 10], [24, 20], [45, 30]],
        "occupants": [[50, 5], [300, 10], [1000, 20]],
        "builtUpSqm": [[2000, 5], [10000, 10]],
        "hazardousStorage": 20,
    },
    # a score below the first number is LOW, below the second MODERATE, below the third HIGH, otherwise SEVERE
    "risk.bands": [40, 60, 80],
    # Fire precaution fee as published by the Telangana State Disaster Response & Fire Services Department (TS-iPASS guidelines,
    # page last updated 30-10-2025; Telangana Fire Service Act 1999 s.25 allows Rs 5-10 per sq m on high-rise buildings).
    # Above highRiseFromM: perSqmHighRise on the total built-up area, parking cellars included. Below it: a flat fee, "medium"
    # for the uses listed in mediumOccupancies (factories, godowns), "small" otherwise. An occupancy (final) NOC after a
    # provisional one, and a second inspection, cost inspectionShare of that fee, at most inspectionCap (G.O.Ms.No. 71 Home,
    # 1-4-2010). The department publishes no renewal or event fee: renewal is charged as an inspection, event stays a sample.
    "fees": {
        "version": 2, "source": "TSDRFS TS-iPASS guidelines (last updated 30-10-2025)",
        "highRiseFromM": 15, "perSqmHighRise": 10,
        "flatBelowHighRise": {"small": 500, "medium": 5000}, "mediumOccupancies": ["INDUSTRIAL", "STORAGE"],
        "inspectionShare": 0.10, "inspectionCap": 50000,
        "event": 3000, "eventIsSample": True,
    },
    "validityYears": {"LOW": 3, "MODERATE": 2, "HIGH": 1, "SEVERE": 1},
    "checklist": [
        {"code": "EXTINGUISHERS", "en": "Fire extinguishers, serviced and tagged", "from": "LOW"},
        {"code": "EXIT_SIGNS", "en": "Exit signs and emergency lights", "from": "LOW"},
        {"code": "ELECTRICAL", "en": "Electrical safety audit within a year", "from": "LOW"},
        {"code": "DETECTION", "en": "Smoke detection and manual call points", "from": "MODERATE"},
        {"code": "HOSE_REEL", "en": "Hose reels on every floor", "from": "MODERATE"},
        {"code": "TWO_STAIRS", "en": "Two separate staircases", "from": "MODERATE"},
        {"code": "SPRINKLERS", "en": "Automatic sprinklers", "from": "HIGH"},
        {"code": "WATER_TANK", "en": "Fire water tank and pump", "from": "HIGH"},
        {"code": "PA_SYSTEM", "en": "Public address system", "from": "HIGH"},
        {"code": "REFUGE", "en": "Refuge area and fire lift", "from": "SEVERE"},
        # Telangana, from 7 Oct 2026: every building 24 m and above needs a fire tower and a fire command centre room (SRS FNC-N02)
        {"code": "FIRE_TOWER", "en": "Fire tower and fire command centre room", "from": "LOW", "fromHeightM": 24},
    ],
    "reminderDays": 60,
    # The city's hydrant register (id, name, lat, lng): kept per city in fnc_settings, never in the code. It stays empty until the
    # city's hydrants are entered (or arrive from Water, I-39).
    "hydrants": [],
    # FNC-N02 (Telangana pack example, SRS v0.35): residential buildings need a NOC from 24 m (from 7 Oct 2026; 18 m before);
    # notified establishments need one whatever their height (FNC-N06); other buildings above 15 m (as Building Permissions uses);
    # events always. Thresholds other than the residential one are [confirm] in the SRS.
    "applicability": {
        "source": "SRS v0.35 FNC-N02 (Telangana revision of 7 Oct 2026); other thresholds to be confirmed with the state pack",
        "residential": ["RESIDENTIAL_HIGHRISE"],
        "residentialFromM": [{"from": "2026-10-07", "heightM": 24}, {"from": "1900-01-01", "heightM": 18}],
        "always": ["HOSPITAL", "HOTEL", "ASSEMBLY", "EDUCATIONAL", "STORAGE", "INDUSTRIAL", "EVENT"],
        "otherAboveM": 15,
    },
    # who issues the NOC, by height (SRS FNC-N02): above 15 m the Director General, 10 to 15 m the Regional Fire Officer, below 10 m
    # the District Fire Officer
    "authority": {"dgAboveM": 15, "rfoFromM": 10, "dg": "Director General, Fire Services", "rfo": "Regional Fire Officer",
                  "dfo": "District Fire Officer"},
    # FNC-N08: days the owner has to put missing safety measures in place, by risk grade [configure]
    "deficiencyDays": {"LOW": 30, "MODERATE": 21, "HIGH": 14, "SEVERE": 7},
    # a second check: the officer who inspected does not also issue the NOC
    "separateIssuer": True,
    # days to decide from the day the fee is paid (SRS FNC-N03 and N04)
    "decisionDays": {"PROVISIONAL": {"upToM": 15, "low": 7, "high": 14}, "FINAL": 15},
    # The fire plan is checked block by block against these (FNC-N03). The figures follow Part 4 of the National Building Code in a simple form.
    "nbc": {
        "isSample": True, "source": "National Building Code 2016, Part 4, in a simple form; the fire cell confirms the figures",
        "exits": 2, "stairs": {"min": 2, "fromHeightM": 15, "fromFloorSqm": 500, "otherwise": 1},
        "travelM": {"default": 30, "INDUSTRIAL": 45}, "travelWithSprinklers": 1.5,
        "stairWidthM": {"default": 1.5, "RESIDENTIAL_HIGHRISE": 1.25, "HOSPITAL": 2.0, "ASSEMBLY": 2.0},
        "refuge": {"aboveM": 24, "everyM": 15}, "fireLiftFromM": 15, "hydrantFromM": 15,
        "sprinklers": {"fromHeightM": {"default": 15, "RESIDENTIAL_HIGHRISE": 45}, "fromSqm": {"STORAGE": 500, "INDUSTRIAL": 500, "COMMERCIAL": 1000}},
        "alarm": {"fromHeightM": 15, "always": ["HOSPITAL", "HOTEL", "ASSEMBLY", "EDUCATIONAL"]},
        "access": {"fromHeightM": 15, "roadM": 12, "gateM": 6, "drivewayM": 6, "turningM": 9},
        # to grade a building that comes from Building Permissions, which does not ask how many people will use it
        "sqmPerPerson": {"default": 10, "RESIDENTIAL_HIGHRISE": 12.5, "HOSPITAL": 15, "EDUCATIONAL": 4, "ASSEMBLY": 1.5, "STORAGE": 30},
        "fromBuildingUse": {"HOUSE": "RESIDENTIAL_HIGHRISE", "APARTMENT": "RESIDENTIAL_HIGHRISE", "COMMERCIAL": "COMMERCIAL", "MIXED": "COMMERCIAL", "INSTITUTIONAL": "EDUCATIONAL", "ASSEMBLY": "ASSEMBLY",
                            "INDUSTRIAL": "INDUSTRIAL"},
    },
    # systems switched on and tried in front of the inspector before a final NOC (FNC-N04); `needs` ties a test to what the building must have
    "liveTests": [
        {"code": "ALARM", "en": "Fire alarm heard on every floor", "needs": "ALARM"},
        {"code": "HYDRANT", "en": "Hydrant pressure at the top floor", "needs": "HYDRANT", "unit": "kg per sq cm", "least": 3.5},
        {"code": "PUMP", "en": "Fire pump and its diesel standby start by themselves", "needs": "HYDRANT"},
        {"code": "SPRINKLER", "en": "Sprinklers flow at the test valve", "needs": "SPRINKLERS"},
        {"code": "FIRE_LIFT", "en": "Fire lift comes to the ground floor when called", "needs": "FIRE_LIFT"},
        {"code": "PRESSURE", "en": "Staircases stay free of smoke (pressurisation)", "fromHeightM": 24},
        {"code": "REFUGE", "en": "Refuge areas open, lit and clear", "needs": "REFUGE"},
        {"code": "COMMAND", "en": "Fire tower and command centre working", "fromHeightM": 24},
    ],
    # given back when an application is refused, as a share of the fee: work already done is paid for
    "refund": {"isSample": True, "beforeVisitPct": 75, "afterVisitPct": 0},

    # ---- Once the building stands (FNC-N05 to N09, N11, N15, N16). Every figure below is a sample until the fire cell confirms it, but the 7 days. ----

    # measures looked at besides the ones above, by what the building is used for; `measure`: a figure is taken, and `least` or `most` decides
    "checklist.more": [
        {"code": "PATIENTS", "en": "Way to move patients who cannot walk", "occupancies": ["HOSPITAL"]},
        {"code": "OXYGEN", "en": "Oxygen kept apart, aired and marked", "occupancies": ["HOSPITAL"]},
        {"code": "DRILL", "en": "Fire drill held in the last 6 months", "occupancies": ["EDUCATIONAL", "HOSPITAL", "HOTEL"]},
        {"code": "ASSEMBLY_POINT", "en": "Open place to gather, clear and marked", "occupancies": ["EDUCATIONAL", "INDUSTRIAL"]},
        {"code": "EXIT_WIDTH", "en": "Exit doors wide enough and opening outwards", "occupancies": ["ASSEMBLY", "EVENT"], "measure": {"en": "Narrowest exit", "unit": "m", "least": 1.5}},
        {"code": "AISLES", "en": "Aisles clear and seats fixed", "occupancies": ["ASSEMBLY"]},
        {"code": "ROOM_PLAN", "en": "Way out shown inside every room", "occupancies": ["HOTEL"]},
        {"code": "KITCHEN_GAS", "en": "Kitchen gas can be shut off from outside", "occupancies": ["HOTEL", "HOSPITAL"]},
        {"code": "STACKS", "en": "Goods stacked clear of lights and sprinklers", "occupancies": ["STORAGE"], "measure": {"en": "Gap above the stack", "unit": "m", "least": 0.5}},
        {"code": "FLAMMABLES", "en": "Flammable liquids within limits, in a store of their own", "occupancies": ["INDUSTRIAL", "STORAGE"]},
        {"code": "STALL_GAP", "en": "Gap between stalls for a fire engine", "occupancies": ["EVENT"], "measure": {"en": "Narrowest gap", "unit": "m", "least": 3}},
        {"code": "WIRING", "en": "Temporary wiring safe, with a cut-off switch", "occupancies": ["EVENT"]},
    ],
    # days to decide for the kinds added since (a renewal: Telangana's charter time, SRS FNC-FR-005)
    "decisionDays.more": {"RENEWAL": 7, "ESTABLISHMENT": 15},
    # owners are reminded this many days before a NOC ends, and on the day after it has
    "reminders": [60, 30, 7],
    # what a licensed trade is used as, by its kind in Trade Licences, when it is put on the register of buildings
    "tradeUse": {"hall": "ASSEMBLY", "clinic": "HOSPITAL", "fuel": "STORAGE", "lpg": "STORAGE", "godown": "STORAGE", "mill": "INDUSTRIAL", "lodge": "HOTEL", "hostel": "HOTEL"},
    # FNC-N06: establishments the state has notified. One without a `from` needs a NOC whatever its size; otherwise from any one of the limits.
    "establishments": [
        {"code": "HOTEL", "en": "Hotel or lodge", "te": "హోటల్ లేదా లాడ్జి", "occupancy": "HOTEL", "beds": True},
        {"code": "HOSTEL", "en": "Hostel or paying-guest house", "te": "హాస్టల్ లేదా పేయింగ్ గెస్ట్", "occupancy": "HOTEL", "beds": True, "from": {"beds": 26, "heightM": 10}},
        {"code": "HOSPITAL", "en": "Hospital, nursing home or clinic", "te": "ఆసుపత్రి, నర్సింగ్ హోమ్ లేదా క్లినిక్", "occupancy": "HOSPITAL", "beds": True, "from": {"beds": 1, "sqm": 500}},
        {"code": "SCHOOL", "en": "School, college or coaching centre", "te": "పాఠశాల, కళాశాల లేదా కోచింగ్ సెంటర్", "occupancy": "EDUCATIONAL"},
        {"code": "CINEMA", "en": "Cinema, function hall or theatre", "te": "సినిమా హాలు లేదా ఫంక్షన్ హాలు", "occupancy": "ASSEMBLY"},
        {"code": "GODOWN", "en": "Godown or cold store", "te": "గోదాము లేదా కోల్డ్ స్టోరేజీ", "occupancy": "STORAGE", "from": {"sqm": 465}},
        {"code": "FACTORY", "en": "Factory, mill or workshop", "te": "కర్మాగారం లేదా మిల్లు", "occupancy": "INDUSTRIAL", "from": {"sqm": 930}},
        {"code": "FUEL", "en": "Fuel station or gas store", "te": "పెట్రోల్ బంకు లేదా గ్యాస్ గోదాము", "occupancy": "STORAGE"},
    ],
    # visits: how often by risk, how near the place they are recorded, and by when a second look or the one after a fire is due
    "visits": {"everyMonths": {"LOW": 24, "MODERATE": 12, "HIGH": 6, "SEVERE": 3}, "aheadDays": 14, "radiusM": 100, "gpsSlackM": 60, "recheckDays": 7, "afterFireDays": 7},
    # points a building's rating gains for what is found there; they go once it is put right
    "risk.found": {"open": 4, "late": 4, "most": 25, "fire": 10, "fireMonths": 24, "noNoc": 10},
    # third-party audits: which buildings need them, and how often (the shortest that applies)
    "audits": {"grades": ["HIGH", "SEVERE"], "occupancies": ["HOSPITAL"], "everyMonths": 12, "shorter": [{"grade": "SEVERE", "months": 6}, {"occupancy": "HOSPITAL", "months": 6}, {"occupantsFrom": 1000, "months": 6}], "reportDays": 21},
    # action on an unsafe building, in the order the law asks for: each step stays closed until the days of the one before are over
    "enforce": {
        "source": "Order of steps after the Telangana Fire Service Act, 1999; the days are samples for the city's law officer to confirm",
        "notices": [
            {"code": "FIRST", "en": "First notice", "te": "మొదటి నోటీసు", "days": 15, "says": "You have to put right what is listed below. If you do not agree, answer within the same days."},
            {"code": "FINAL", "en": "Final notice", "te": "తుది నోటీసు", "days": 7, "says": "The first notice was not followed. If this is not put right in time, the building can be closed and sealed, and its power and water cut."},
        ],
        "cuts": [{"code": "POWER", "en": "Electricity", "to": "The electricity company"}, {"code": "WATER", "en": "Water", "to": "The city's water supply"}],
    },
    # how soon an engine can be there: distance as the crow flies, times how much roads wind, at a city speed
    "response": {"kmph": 25, "winding": 1.4, "readyMinutes": 1, "goodMinutes": 6, "lateMinutes": 10, "engineRoadM": 4.5, "hydrantReachM": 500, "goodBar": 3.0},
    "fires": {"repeat": 2, "causes": [
        {"code": "ELECTRICAL", "en": "Electrical fault"}, {"code": "GAS", "en": "Gas leak"}, {"code": "KITCHEN", "en": "Cooking"}, {"code": "FLAMMABLE", "en": "Chemicals or fuel"}, {"code": "WASTE", "en": "Burning waste"},
        {"code": "CARELESS", "en": "Cigarette, lamp or candle"}, {"code": "FIREWORKS", "en": "Fireworks"}, {"code": "ARSON", "en": "Set on purpose"}, {"code": "UNKNOWN", "en": "Not known yet"}]},
    # trades shown on the map as hazardous, by their code in Trade Licences
    "map.trades": ["fuel", "lpg", "fert", "crackers", "chemicals", "timber", "mill"],
}


def iso(d: Optional[datetime.datetime]) -> Optional[str]:
    return d.isoformat() + "Z" if d else None


def loads(s: Optional[str], default):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


# ------------------------------------------------------------------------------------------------
# Context
# ------------------------------------------------------------------------------------------------

class Ctx:
    def __init__(self, tenant_id: str, sub: Optional[str], user: Dict):
        roles = set(user.get("realm_access", {}).get("roles", []) or [])
        if user.get("role"):
            roles.add(user["role"])
        self.tenant_id = tenant_id
        self.sub_tenant_id = sub
        self.username = user.get("preferred_username") or user.get("email") or "unknown"
        self.name = user.get("name") or self.username
        self.roles = roles
        self.staff = bool(roles & STAFF_ROLES)
        self.chief = bool(roles & CHIEF_ROLES)
        self.cashier = "cashier" in roles


def system_ctx(tenant_id: str) -> Ctx:
    """For what runs by itself at night."""
    return Ctx(tenant_id, None, {"preferred_username": "system", "name": "Fire NOC", "role": "fire_officer"})


async def fnc_ctx(tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                  x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID")) -> Ctx:
    return Ctx(tenant_id, (x_sub_tenant_id or "").strip().upper() or None, user)


def need_staff(ctx: Ctx) -> None:
    if not ctx.staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the fire cell can do this.")


async def settings_of(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    rows = (await db.execute(select(FncSetting).where(FncSetting.tenant_id == tenant_id))).scalars().all()
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        out[r.key] = loads(r.value_json, out.get(r.key))
    return out


async def save_setting(db: AsyncSession, tenant_id: str, key: str, value: Any) -> None:
    row = await db.get(FncSetting, (tenant_id, key))
    if row is None:
        db.add(FncSetting(tenant_id=tenant_id, key=key, value_json=json.dumps(value)))
    else:
        row.value_json = json.dumps(value)


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.get(FncCounter, (tenant_id, name))
    if row is None:
        row = FncCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
    row.value += 1
    return row.value


# ------------------------------------------------------------------------------------------------
# Rules: risk grade, fee, checklist, validity
# ------------------------------------------------------------------------------------------------

def _band(value: float, steps: List[List[float]]) -> int:
    pts = 0
    for limit, p in steps:
        if value > limit:
            pts = p
    return pts


def grade(s: Dict[str, Any], occupancy: str, height_m: float, occupants: int, built_up: float, hazardous: bool):
    occ = next((o for o in s["occupancies"] if o["code"] == occupancy), None)
    if occ is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown kind of building.")
    rp = s["risk.points"]
    parts = [(occ["en"], occ["points"]), (f"Height {height_m:g} m", _band(height_m, rp["heightM"])),
             (f"{occupants} people at a time", _band(occupants, rp["occupants"])),
             (f"{built_up:,.0f} sq m built up", _band(built_up, rp["builtUpSqm"]))]
    if hazardous:
        parts.append(("Stores hazardous material", rp["hazardousStorage"]))
    score = sum(p for _, p in parts)
    bands = s["risk.bands"]
    g = GRADES[sum(1 for b in bands if score >= b)]
    reasons = [{"text": t, "points": p} for t, p in parts if p]
    return score, g, reasons


def rupees(value) -> Decimal:
    """An exact whole-rupee amount (fees are charged in whole rupees), rounded half up like the other modules' money."""
    return Decimal(str(value or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def statutory_fee(s: Dict[str, Any], height_m: float, built_up: float, occupancy: str) -> Tuple[Decimal, str]:
    """The fire precaution fee for a building, and how it was worked out, in words."""
    f = s["fees"]
    if Decimal(str(height_m or 0)) > Decimal(str(f["highRiseFromM"])):
        rate = Decimal(str(f["perSqmHighRise"]))
        area = Decimal(str(built_up or 0))
        return rupees(rate * area), f"Rs {rate:g} per sq m on {area:,.0f} sq m (above {f['highRiseFromM']} m)"
    size = "medium" if occupancy in f.get("mediumOccupancies", []) else "small"
    return rupees(f["flatBelowHighRise"][size]), f"Flat fee for a {size} building up to {f['highRiseFromM']} m"


def fee_detail(s: Dict[str, Any], kind: str, height_m: float, built_up: float, occupancy: str) -> Tuple[Decimal, str]:
    f = s["fees"]
    if kind == "EVENT":
        return rupees(f["event"]), "Flat event fee (sample; the department publishes none)"
    base, how = statutory_fee(s, height_m, built_up, occupancy)
    if kind in ("FINAL", "RENEWAL"):
        share, cap = Decimal(str(f["inspectionShare"])), rupees(f["inspectionCap"])
        amount = min(cap, rupees(base * share))
        word = "Occupancy inspection" if kind == "FINAL" else "Renewal inspection"
        return amount, f"{word}: {share:.0%} of the fire precaution fee ({how}), at most Rs {commas(cap)}"
    return base, how


def fee_for(s: Dict[str, Any], kind: str, height_m: float, built_up: float, occupancy: str) -> Decimal:
    return fee_detail(s, kind, height_m, built_up, occupancy)[0]


def checklist_for(s: Dict[str, Any], g: str, height_m: float = 0, occupancy: Optional[str] = None) -> List[Dict[str, Any]]:
    """The safety measures checked for this grade, those that apply from a height (the fire tower from 24 m), and those of this kind of building."""
    level = GRADES.index(g)
    return [c for c in s["checklist"] if GRADES.index(c["from"]) <= level
            and float(height_m or 0) >= float(c.get("fromHeightM") or 0)] + [c for c in s["checklist.more"] if occupancy in c["occupancies"]]


def items_of(s: Dict[str, Any], a: FncApplication) -> List[Dict[str, Any]]:
    """What is looked at for one application. One inspected before a measure was added is not held to it until its next visit."""
    done = loads(a.checklist_json, {}) if a.inspected_at is not None else None
    return [c for c in checklist_for(s, a.risk_grade, a.height_m, a.occupancy) if done is None or "occupancies" not in c or c["code"] in done]


def applicability(s: Dict[str, Any], occupancy: str, height_m: float, on: Optional[datetime.date] = None) -> Tuple[bool, str]:
    """FNC-N02: whether this building needs a Fire NOC, and why, under the state pack's rules in force on the given day."""
    rules = s.get("applicability") or {}
    on = on or utcnow().date()
    h = float(height_m or 0)
    if occupancy in rules.get("residential", []):
        bands = sorted(rules.get("residentialFromM", []), key=lambda r: r["from"], reverse=True)
        band = next((r for r in bands if r["from"] <= on.isoformat()), None)
        if band is None:
            return True, "No residential threshold is set; the fire cell decides"
        limit = float(band["heightM"])
        if h >= limit:
            return True, f"Residential building of {h:g} m: a NOC is needed from {limit:g} m"
        return False, f"Residential building of {h:g} m: a NOC is needed only from {limit:g} m"
    if occupancy in rules.get("always", []):
        return True, "This kind of building needs a Fire NOC whatever its height"
    above = rules.get("otherAboveM")
    if above is None:
        return True, "No threshold is set for this kind of building; the fire cell decides"
    if h > float(above):
        return True, f"Building of {h:g} m: a NOC is needed above {float(above):g} m"
    return False, f"Building of {h:g} m: a NOC is needed only above {float(above):g} m"


def issuing_authority(s: Dict[str, Any], height_m: float) -> str:
    """FNC-N02: who issues the NOC, by the building's height."""
    a = s.get("authority") or DEFAULT_SETTINGS["authority"]
    h = float(height_m or 0)
    if h > float(a["dgAboveM"]):
        return a["dg"]
    if h >= float(a["rfoFromM"]):
        return a["rfo"]
    return a["dfo"]


def add_event(a: FncApplication, by: str, action: str, remark: str) -> None:
    ev = loads(a.events_json, [])
    ev.append({"at": iso(utcnow()), "by": by, "action": action, "remark": remark})
    a.events_json = json.dumps(ev)
    a.updated_at = utcnow()


def decision_due(s: Dict[str, Any], a: FncApplication, waited: datetime.timedelta = datetime.timedelta(0)) -> Optional[datetime.datetime]:
    """The day the fire cell has to decide by, for the kinds that have one. `waited`: time a question lay with the applicant, which does not count."""
    rule = s["decisionDays"].get(a.kind, s["decisionDays.more"].get(a.kind))
    if rule is None or a.fee_paid_at is None or a.status not in ("SCRUTINY", "INSPECTION"):
        return None
    days = rule if not isinstance(rule, dict) else rule["low"] if float(a.height_m or 0) <= float(rule["upToM"]) else rule["high"]
    return a.fee_paid_at + datetime.timedelta(days=int(days)) + waited


async def details_of(db: AsyncSession, tenant_id: str, numbers: Iterable[str]) -> Dict[str, FncDetail]:
    numbers = list(numbers)
    rows = (await db.execute(select(FncDetail).where(FncDetail.tenant_id == tenant_id, FncDetail.app_no.in_(numbers)))).scalars().all() if numbers else []
    return {d.app_no: d for d in rows}


def describe(a: FncApplication, s: Dict[str, Any], ctx: Optional[Ctx] = None, d: Optional[FncDetail] = None, x: Any = None) -> Dict[str, Any]:
    from .more import NOTHING, more_json
    from .plan import plan_rows, tests_for
    x = x or NOTHING
    occ = next((o for o in s["occupancies"] if o["code"] == a.occupancy), {"en": a.occupancy, "te": a.occupancy})
    checks = loads(a.checklist_json, {})
    items = [{"code": c["code"], "en": c["en"], "ok": checks.get(c["code"]), "measure": c.get("measure")} for c in items_of(s, a)]
    now = utcnow()
    needed, why = applicability(s, a.occupancy, a.height_m, (a.created_at or now).date())
    out = {
        "id": a.id, "appNo": a.app_no, "kind": a.kind, "buildingName": a.building_name, "address": a.address, "wardNo": a.ward_no,
        "lat": a.lat, "lng": a.lng, "occupancy": a.occupancy, "occupancyEn": occ["en"], "occupancyTe": occ.get("te"),
        "propertyUpin": a.property_upin, "nocRequired": needed, "applicabilityReason": why,
        "issuingAuthority": issuing_authority(s, a.height_m), "deficiencyDueAt": iso(a.deficiency_due_at),
        "heightM": a.height_m, "floors": a.floors, "builtUpSqm": a.built_up_sqm, "occupants": a.occupants,
        "hazardousStorage": a.hazardous_storage, "eventFrom": iso(a.event_from), "eventTo": iso(a.event_to),
        "applicantName": a.applicant_name, "applicantMobile": a.applicant_mobile, "channel": a.channel,
        "riskScore": a.risk_score, "riskGrade": a.risk_grade, "riskReasons": loads(a.risk_reasons_json, []),
        "fee": a.fee, "feePaidAt": iso(a.fee_paid_at), "feeRef": a.fee_ref, "status": a.status,
        "inspectionAt": iso(a.inspection_at), "inspectorName": a.inspector_name, "inspectedAt": iso(a.inspected_at),
        "inspectionRemark": a.inspection_remark, "checklist": items, "decisionRemark": a.decision_remark,
        "certificateNo": a.certificate_no, "verifyCode": a.verify_code, "issuedAt": iso(a.issued_at),
        "issuedByName": a.issued_by_name, "validUntil": iso(a.valid_until),
        "expiresInDays": (a.valid_until - now).days if a.valid_until else None,
        "events": loads(a.events_json, []), "createdAt": iso(a.created_at),
    }
    due = decision_due(s, a, x.waited(now))
    out.update(more_json(x))
    plan, tried = loads(d.plan_json, None) if d else None, loads(d.tests_json, {}) if d else {}
    rows = plan_rows(s, a.occupancy, plan) if plan else []
    wanted = tests_for(s, a) if a.kind == "FINAL" else []
    tests = [{**t, "ok": tried.get(t["code"], {}).get("ok"), "reading": tried.get(t["code"], {}).get("reading")} for t in wanted]
    from_plan = a.kind == "PROVISIONAL"  # nothing is built yet: the plan is what is judged
    plan_ok = bool(rows) and all(r["state"] == "OK" for r in rows)
    out.update({"decisionDue": iso(due), "daysLeft": (due - now).days if due else None, "permitAppNo": d.permit_app_no if d else None, "plan": plan, "planChecks": rows, "planOk": plan_ok, "planAt": iso(d.plan_at) if d else None,
                "planNeeded": from_plan, "tests": tests})
    if ctx is not None:
        visited = a.inspected_at is not None
        allok = bool(items) and all(i["ok"] for i in items) and all(t["ok"] for t in tests)
        ready = plan_ok and (allok if visited else a.inspection_at is None) if from_plan else visited and allok
        # a second check: whoever recorded the inspection does not also issue the NOC (separateIssuer)
        second = bool(s.get("separateIssuer", True)) and bool(a.inspector_username) and a.inspector_username == ctx.username
        asked = x.question is not None
        out["can"] = {
            "pay": a.status == "FEE_DUE",
            "ask": ctx.staff and a.status in ("SCRUTINY", "INSPECTION") and not asked,
            "answer": asked and (ctx.staff or a.applicant_username == ctx.username),
            # a renewal can be asked for once the NOC is near its end, or over
            "renew": a.kind in LASTING and a.status == "ISSUED" and x.renewed_by is None and a.valid_until is not None and (a.valid_until - now).days <= int(s["reminderDays"]),
            "schedule": ctx.staff and a.status in ("SCRUTINY", "INSPECTION") and not a.inspected_at,
            "inspect": ctx.staff and a.status == "INSPECTION",
            "issue": ctx.staff and a.status in (("SCRUTINY", "INSPECTION") if from_plan else ("INSPECTION",)) and ready and not second and not asked,
            "plan": from_plan and a.status in ("FEE_DUE", "SCRUTINY", "INSPECTION"),
            "reject": ctx.staff and a.status in ("SCRUTINY", "INSPECTION"),
            # failed items fixed: the inspection is booked again (FNC-N08)
            "reinspect": ctx.staff and a.status == "INSPECTION" and a.inspected_at is not None and not allok,
        }
        out["issueNeedsAnotherOfficer"] = bool(ctx.staff and a.status == "INSPECTION" and visited and ready and second)
    return out


async def tell_all(db: AsyncSession, a: FncApplication, s: Dict[str, Any], ctx: Optional[Ctx]) -> Dict[str, Any]:
    """`describe` with the fire plan, the tests, where the application came from, and its questions, visits and papers."""
    from .more import more_of
    return describe(a, s, ctx, (await details_of(db, a.tenant_id, [a.app_no])).get(a.app_no), (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no])


async def get_app(db: AsyncSession, ctx: Ctx, no: str, lock: bool = False) -> FncApplication:
    stmt = select(FncApplication).where(FncApplication.tenant_id == ctx.tenant_id, FncApplication.app_no == no)
    a = await db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None or (not ctx.staff and a.applicant_username != ctx.username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such application.")
    return a
