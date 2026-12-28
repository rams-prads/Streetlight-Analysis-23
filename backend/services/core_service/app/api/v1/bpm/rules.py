"""
Building Permissions (module BPM), first slice in TS-bPASS mode:
  B01 intake, B02 instant approval on self-certification, B03 single window, B04 documents, B05 automatic plan check,
  B06 zoning, B07 NOCs from other departments, B08 site inspection, B09 fees, B10 permit with a QR anyone can check,
  B11 revocation, B12 stage inspections (plinth, roof), B13 commencement, B14 deviation and compounding penalty,
  B15 occupancy certificate, B22 dashboard.

Zones, uses, approval routes, building rules, NOC triggers, fees and checklists are data in bpm_settings, seeded per city
(DEFAULT_SETTINGS below is only the first-run default) and kept by the town planning section.

What is official and what is a sample: the three routes and their limits follow the TS-bPASS Act, 2020 (up to 75 sq yd and
7 m: registration for Re 1; up to 600 sq yd and 10 m: instant approval on self-certification; above that: single window,
decided within 21 days). Environmental clearance from 20,000 sq m built up follows the EIA Notification, 2006, and the
Fire NOC above 15 m matches the Fire NOC module. Setbacks, height by road width, coverage, parking, fees and the deviation
penalty are simplified sample rules, flagged `isSample`, until the city enters its own tables (G.O.Ms.No.168 of 2012 and
later amendments).

This file holds the city's rules and what is worked out from them. The pages are in desk.py, nocs.py (other departments), replies.py (the shortfall,
appeals and objections) and works.py (mortgage, completion, certificates, labour cess); the money is in money.py.
"""
import datetime
import json
import math
import secrets
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.tpl.rules import bpm_settings, set_on
from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import commas, utcnow
from app.core.tpl_calc import document_code
from app.db.bpm_models import BpmApplication, BpmCounter, BpmSetting

from .more import NOTHING, More, loads, more_of, paused, penalty_due, running
from .site import SITE_SETTINGS, SITE_SOURCES, approve_waits, far_visit, finish_waits, green_checks, green_owed, green_share, site_can, site_view, start_waits, unsigned, with_detail

CHIEF_ROLES = {"super_admin", "system_admin", "commissioner"}
STAFF_ROLES = CHIEF_ROLES | {"town_planner"}
FIELD_ROLES = {"building_inspector"}  # goes to the site and records what is there; decides nothing
FIELD_CAN = ("schedule", "inspect", "stage", "inspectFinished", "inspectRain", "checkTrees")
OPEN = ("FEE_DUE", "SCRUTINY", "INSPECTION")
DEEMED_BY = "Deemed approval (TS-bPASS, 21 days)"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "zones": [
        {"code": "R", "en": "Residential", "uses": ["HOUSE", "APARTMENT", "INSTITUTIONAL"]},
        {"code": "C", "en": "Commercial", "uses": ["COMMERCIAL", "MIXED", "APARTMENT", "ASSEMBLY", "INSTITUTIONAL"]},
        {"code": "M", "en": "Mixed use", "uses": ["HOUSE", "APARTMENT", "COMMERCIAL", "MIXED", "INSTITUTIONAL", "ASSEMBLY"]},
        {"code": "I", "en": "Industrial", "uses": ["INDUSTRIAL", "COMMERCIAL"]},
        {"code": "P", "en": "Public and semi-public", "uses": ["INSTITUTIONAL", "ASSEMBLY"]},
        {"code": "G", "en": "Recreational / green belt", "uses": []},
    ],
    "uses": [
        {"code": "HOUSE", "en": "Individual house", "parkingPer100Sqm": 0},
        {"code": "APARTMENT", "en": "Apartment block", "parkingPer100Sqm": 1},
        {"code": "COMMERCIAL", "en": "Shops and offices", "parkingPer100Sqm": 2},
        {"code": "MIXED", "en": "Shops below, homes above", "parkingPer100Sqm": 1.5},
        {"code": "INSTITUTIONAL", "en": "School, college or hospital", "parkingPer100Sqm": 1.5},
        {"code": "ASSEMBLY", "en": "Function hall, cinema or place of worship", "parkingPer100Sqm": 3},
        {"code": "INDUSTRIAL", "en": "Factory or workshop", "parkingPer100Sqm": 0.5},
    ],
    # TS-bPASS Act, 2020 (Act 8 of 2020): 75 sq yd = 63 sq m; instant approval up to 500 sq m (about 600 sq yd), individual houses only
    "routes": {
        "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html",
        "exemptMaxPlotSqm": 63, "exemptMaxHeightM": 7,
        "instantMaxPlotSqm": 500, "instantMaxHeightM": 10,
        # only individual houses may use registration or instant approval; every other building goes by single window
        "residentialUses": ["HOUSE"],
        "singleWindowDays": 21,
        # not decided in 21 days: approved by law; the Commissioner may revoke within 21 days if obtained by misrepresentation
        "deemedApproval": True, "deemedRevokeDays": 21,
        # instant permits are verified after issue (press reports: within about a fortnight)
        "postCheckDays": 14,
    },
    # sample building rules, simplified; the city replaces them with its own tables
    "rules": {
        "isSample": True, "source": "Sample rules, simplified from G.O.Ms.No.168 (2012); replace with the city's tables",
        # [height up to (m), front, rear, side] in metres
        "setbacks": [[7, 1.5, 1, 1], [10, 3, 1.5, 1.5], [15, 5, 3, 3], [18, 6, 5, 5], [30, 7, 7, 7], [45, 9, 9, 9], [999, 12, 12, 12]],
        # [road width up to (m), greatest height allowed (m)]
        "maxHeightByRoad": [[6, 7], [9, 10], [12, 15], [18, 21], [24, 30], [30, 45], [999, 120]],
        # [plot up to (sq m), greatest ground coverage (%)]
        "maxCoverage": [[200, 75], [500, 65], [1000, 55], [9999999, 50]],
    },
    "nocs": [
        # residential 24 m and above (raised from 18 m, October 2026 reports); other buildings above 15 m (Fire Services FAQ, as reported)
        {"code": "FIRE", "en": "Fire NOC (Telangana Fire Services)", "residentialFromM": 24, "otherAboveM": 15, "status": "reported"},
        {"code": "ENV", "en": "Environmental clearance (SEIAA)", "builtUpFromSqm": 20000, "status": "official"},
        {"code": "AAI", "en": "Height clearance (Airports Authority)", "heightAboveM": 30, "isSample": True, "status": "sample"},
        {"code": "IRRIGATION", "en": "Irrigation department NOC (lake or nala buffer)", "nearWaterBody": True, "status": "sample"},
    ],
    "fees": {
        "isSample": True, "source": "Sample rates until the city enters its schedule; Re 1 registration is from the TS-bPASS Act",
        "exemptRegistration": 1,
        "permitPerSqm": {"HOUSE": 15, "APARTMENT": 25, "COMMERCIAL": 40, "MIXED": 30, "INSTITUTIONAL": 20, "ASSEMBLY": 40, "INDUSTRIAL": 20},
        "developmentPerSqm": 30,
        "bettermentPerSqmPlot": 50,
        "scrutinyFlat": 1000,
        # city level impact fee: buildings that bring people and traffic, from a size upwards
        "impactPerSqm": {"COMMERCIAL": 50, "MIXED": 25, "ASSEMBLY": 50}, "impactFromSqm": 2000,
        # a plot outside an approved layout never gave land for parks, so it pays this share of the land's value instead
        "openSpacePct": 14, "landValuePerSqm": 5000,
        # labour welfare cess: 1% of the cost of construction (official rate); the cost per sq m used to estimate it is a sample
        "labourCessPct": 1, "constructionCostPerSqm": 20000,
    },
    # up to tolerancePct over the plan is let pass, up to compoundMaxPct is charged, beyond it goes to Town Planning (HMDA practice: 10%)
    "deviation": {"isSample": True, "tolerancePct": 5, "compoundingPerSqm": 1000, "compoundMaxPct": 10, "heightPerM": 20000, "setbackPerSide": 10000},
    # how long each department has, and whether silence counts as a yes; `default` covers a department not named
    "nocRules": {
        "isSample": True, "source": "Sample days until the city enters each department's own", "remindEveryDays": 7,
        "default": {"days": 15, "deemed": False, "authority": "The department"},
        "FIRE": {"days": 14, "deemed": False, "authority": "Fire Services", "module": "FNC"},
        "ENV": {"days": 60, "deemed": False, "authority": "State environment authority (SEIAA)"},
        "AAI": {"days": 30, "deemed": False, "authority": "Airports Authority of India"},
        "IRRIGATION": {"days": 15, "deemed": True, "authority": "Irrigation department"},
        "GROUNDWATER": {"days": 30, "deemed": False, "authority": "Ground Water Department"},
        "HIGHWAY": {"days": 30, "deemed": False, "authority": "Highway authority"},
        "RAILWAY": {"days": 30, "deemed": False, "authority": "Railway division"},
        "WETLAND": {"days": 60, "deemed": False, "authority": "State Wetland Authority"},
        "FLOOD": {"days": 21, "deemed": False, "authority": "Water resources and disaster management"},
        "FOREST": {"days": 45, "deemed": False, "authority": "State Forest Department"},
        "ECO": {"days": 60, "deemed": False, "authority": "Eco-sensitive zone committee"},
        "NMA": {"days": 45, "deemed": False, "authority": "National Monuments Authority"},
        "HERITAGE": {"days": 30, "deemed": False, "authority": "State heritage committee"},
        "POWER": {"days": 21, "deemed": False, "authority": "The power company"},
        "PIPELINE": {"days": 30, "deemed": False, "authority": "The pipeline's operator"},
        "DEFENCE": {"days": 60, "deemed": False, "authority": "Local Military Authority"},
        "PCB": {"days": 30, "deemed": False, "authority": "Pollution Control Board"},
        "PESO": {"days": 45, "deemed": False, "authority": "Factories department or PESO"},
    },
    "shortfall": {"askWithinDays": 10, "replyDays": 15},
    # permits given on the owner's own word stay on the public list this long
    "objections": {"days": 21},
    "appeal": {"isSample": True, "withinDays": 30, "decideDays": 30, "to": "Commissioner"},
    # Telangana practice: 10% of the built-up area is mortgaged to the city until the occupancy certificate
    "mortgage": {"pct": 10, "routes": ["SINGLE_WINDOW"], "source": "State practice; the share is the city's to set"},
    "completion": {
        "days": 15,
        "papers": [
            {"code": "DRAWINGS", "en": "As-built drawings", "file": True},
            {"code": "STRUCTURE", "en": "Structural stability certificate"},
            {"code": "LIFT", "en": "Lift safety certificate", "fromHeightM": 15},
            {"code": "POWER", "en": "Power backup certificate", "fromHeightM": 15},
        ],
        "checks": [
            {"code": "PARKING", "en": "Parking built and marked as on the plan"},
            {"code": "RAINWATER", "en": "Rainwater pit built and working"},
            {"code": "WATER", "en": "Water and sewer lines connected safely"},
            {"code": "ACCESS", "en": "Ramps, stairs and lifts safe to use"},
            {"code": "CLEAR", "en": "Building material cleared from the road and drains"},
        ],
    },
    # given back when an application is refused: component -> percent. The permit and scrutiny fees pay for the work done
    "refund": {"isSample": True, "onReject": {"DEVELOPMENT": 100, "BETTERMENT": 100, "IMPACT": 100, "OPEN_SPACE": 100, "LABOUR_CESS": 100}},
    "cess": {"sendWithinDays": 30, "payee": "Construction workers welfare board", "source": "Building and Other Construction Workers' Welfare Cess Act, 1996"},
    "validityYears": 3,
    "checklist": [
        {"code": "OWNERSHIP", "en": "Sale deed or title matches the applicant"},
        {"code": "EC", "en": "Encumbrance certificate checked"},
        {"code": "LAYOUT", "en": "Plot is in an approved layout or regularised (LRS)"},
        {"code": "BOUNDARY", "en": "Plot boundaries and size on site match the plan"},
        {"code": "ROAD", "en": "Road width on site matches the plan"},
        {"code": "ENCROACH", "en": "No encroachment on public land or drains"},
        {"code": "STRUCTURE", "en": "Structural stability certificate from a licensed engineer"},
        {"code": "PHOTOS", "en": "Geo-tagged site photos taken"},
    ],
    "stages": [
        {"code": "PLINTH", "en": "Plinth level", "measures": "groundCover"},
        {"code": "ROOF", "en": "Roof level (frame complete)", "measures": "builtUp"},
    ],
    # every rule the module applies, whether it is official, only reported, or a sample, and where it comes from
    "sources": [
        {"code": "EXEMPT", "en": "Registration only", "value": "Plots up to 75 sq yd (63 sq m), ground or ground + 1: no permission, registered for Re 1",
         "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "INSTANT", "en": "Instant approval", "value": "Individual houses on plots above 75 sq yd up to 500 sq m, up to 10 m tall: approved on the owner's self-certification",
         "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "SINGLE_WINDOW", "en": "Single window", "value": "Houses above 500 sq m or 10 m, and every non-residential building: decided within 21 days",
         "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "DEEMED", "en": "Deemed approval", "value": "Not decided in 21 days: approved by law. The Commissioner can revoke it within 21 days if it was got by misrepresentation",
         "status": "official", "source": "TS-bPASS enforcement FAQ", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "SHORTFALL", "en": "Shortfall query", "value": "One query for missing documents within 10 days; the applicant replies within 15 days",
         "status": "reported", "source": "Press reports of the TS-bPASS rules", "url": "https://housing.com/news/ts-bpass-all-you-need-to-know/"},
        {"code": "POSTCHECK", "en": "Check of instant permits", "value": "Instant permits are verified after issue, within about a fortnight; a false self-certification can lead to demolition",
         "status": "reported", "source": "Telangana Today, four-step process for instant permission", "url": "https://telanganatoday.com/four-step-process-for-instant-building-permission"},
        {"code": "BUILDNOW", "en": "Where to apply", "value": "Applications are now filed on the state BuildNow portal, which replaced TG-bPASS; the three routes are unchanged",
         "status": "reported", "source": "BuildNow portal and press reports", "url": "https://buildnow.telangana.gov.in"},
        {"code": "FIRE_RES", "en": "Fire NOC, homes", "value": "Residential buildings 24 m and above (raised from 18 m)",
         "status": "reported", "source": "Press reports, October 2026; the government order was not seen", "url": "https://www.deccanchronicle.com/amp/southern-states/telangana/fire-safety-protocols-mandatory-for-buildings-taller-than-24-mts-1994807"},
        {"code": "FIRE_OTHER", "en": "Fire NOC, other buildings", "value": "Commercial and other buildings above 15 m",
         "status": "reported", "source": "Telangana Fire Services FAQ, as reported", "url": "https://www.oneindia.com/hyderabad/telangana-changes-fire-noc-rules-for-residential-buildings-check-new-height-limit-8230181.html"},
        {"code": "HIGHRISE", "en": "High-rise building", "value": "18 m or more above ground level",
         "status": "official", "source": "Telangana Fire Service Act, 1999", "url": "https://www.indiacode.nic.in/bitstream/123456789/8640/1/act_15_of_1999.pdf"},
        {"code": "ENV", "en": "Environmental clearance", "value": "Built-up area of 20,000 sq m or more",
         "status": "official", "source": "EIA Notification, 2006, item 8(a)", "url": "https://parivesh.nic.in"},
        {"code": "AAI", "en": "Airport height clearance", "value": "Depends on the airport's colour-coded zoning map (NOCAS); 30 m here is a placeholder",
         "status": "sample", "source": "Placeholder; check AAI NOCAS for the site", "url": "https://nocas2.aai.aero"},
        {"code": "IRRIGATION", "en": "Irrigation NOC", "value": "Plots within the buffer of a lake or nala",
         "status": "sample", "source": "Buffer widths not confirmed from the rules", "url": ""},
        {"code": "SETBACKS", "en": "Setbacks, height and coverage", "value": "Tables simplified from the 2012 building rules",
         "status": "sample", "source": "G.O.Ms.No.168 (2012); the official tables could not be read and must be entered by the city", "url": "https://lrsbrs.hmda.gov.in/hmdaLMS/data/168.pdf"},
        {"code": "PARKING", "en": "Parking", "value": "Slots per 100 sq m by use", "status": "sample", "source": "Placeholder until the city enters its norms", "url": ""},
        {"code": "FEES", "en": "Permit, development, betterment and scrutiny fees", "value": "Rates per sq m",
         "status": "sample", "source": "No official GWMC fee schedule found; BuildNow calculates the real fee", "url": "https://buildnow.telangana.gov.in"},
        {"code": "REGISTRATION", "en": "Registration fee", "value": "Re 1", "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "CESS", "en": "Labour welfare cess", "value": "1% of the cost of construction (the cost per sq m used here is a sample)",
         "status": "official", "source": "Building and Other Construction Workers' Welfare Cess Act, 1996, section 3", "url": "https://www.indiacode.nic.in"},
        {"code": "DEVIATION", "en": "Deviation tolerance and penalty", "value": "5% tolerance, Rs 1,000 per extra sq m; more than 10% goes to Town Planning",
         "status": "sample", "source": "The 10% limit is HMDA practice; compounding rates come from the state's orders", "url": ""},
        {"code": "OBJECTIONS", "en": "Objections to self-certified permits", "value": "On the public list for 21 days",
         "status": "official", "source": "TS-bPASS Act, 2020", "url": "https://enforcement.tsbpass.telangana.gov.in/faq/en/index.html"},
        {"code": "MORTGAGE", "en": "Mortgage until the occupancy certificate", "value": "10% of the built-up area, single window permits",
         "status": "reported", "source": "Telangana practice", "url": ""},
        {"code": "NOC_DAYS", "en": "Time for each department", "value": "15 to 60 days; for the irrigation NOC, no reply counts as a yes",
         "status": "sample", "source": "Placeholder until the city enters each department's own days", "url": ""},
        {"code": "COMPLETION", "en": "Occupancy certificate", "value": "Within 15 days of a completion notice with as-built drawings and safety certificates",
         "status": "reported", "source": "HMDA occupancy procedure", "url": ""},
        {"code": "STAGES", "en": "Stage inspections", "value": "Plinth and roof level", "status": "sample", "source": "Simplified; not confirmed from the rules", "url": ""},
        {"code": "VALIDITY", "en": "Permit validity", "value": "3 years", "status": "sample", "source": "Not confirmed from the rules", "url": ""},
        *SITE_SOURCES,
    ],
    **SITE_SETTINGS,
}


def iso(d: Optional[datetime.datetime]) -> Optional[str]:
    return d.isoformat() + "Z" if d else None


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
        self.field = bool(roles & FIELD_ROLES) and not self.staff
        self.sees = self.staff or self.field  # may open what is not their own
        self.cashier = "cashier" in roles


async def bpm_ctx(tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                  x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID")) -> Ctx:
    return Ctx(tenant_id, (x_sub_tenant_id or "").strip().upper() or None, user)


def need_staff(ctx: Ctx) -> None:
    if not ctx.staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the town planning section can do this.")


def need_visitor(ctx: Ctx) -> None:
    if not ctx.sees:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the town planning section can do this.")


def on_site(ctx: Ctx, owner: Optional[str]) -> bool:
    """May record what a visit found: the office, and an inspector where the building is not their own."""
    return ctx.staff or (ctx.field and owner != ctx.username)


async def settings_of(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    rows = (await db.execute(select(BpmSetting).where(BpmSetting.tenant_id == tenant_id))).scalars().all()
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        out[r.key] = loads(r.value_json, out.get(r.key))
    # a city set up earlier keeps its own values and gets what was added to these lists since
    out["nocRules"] = {**DEFAULT_SETTINGS["nocRules"], **out["nocRules"]}
    out["sources"] = out["sources"] + [x for x in DEFAULT_SETTINGS["sources"] if x["code"] not in {y["code"] for y in out["sources"]}]
    planning = await set_on(db, tenant_id)  # zones, uses and building rules are Town Planning's once it has a set in force (SRS I-01)
    if planning is not None:
        out.update(bpm_settings(loads(planning.rules_json, {})))
    return out


async def save_setting(db: AsyncSession, tenant_id: str, key: str, value: Any) -> None:
    row = await db.get(BpmSetting, (tenant_id, key))
    if row is None:
        db.add(BpmSetting(tenant_id=tenant_id, key=key, value_json=json.dumps(value)))
    else:
        row.value_json = json.dumps(value)


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.get(BpmCounter, (tenant_id, name))
    if row is None:
        row = BpmCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()  # so a second number of the same new series finds it
    row.value += 1
    return row.value


# ------------------------------------------------------------------------------------------------
# Rules: route, plan check, NOCs, fees
# ------------------------------------------------------------------------------------------------

def _first(table: List[List[float]], value: float) -> List[float]:
    """The first row whose upper limit covers the value (tables are in rising order)."""
    for row in table:
        if value <= row[0]:
            return row
    return table[-1]


def _m(x: float) -> str:
    return f"{x:g} m"


PLAN_ROW = "PLAN"  # plan-check rows that come from Town Planning's map start with this


def on_plan(s: Dict[str, Any], b: Any, plan: Optional[Dict[str, Any]]) -> Tuple[Any, List[Dict[str, Any]], List[str]]:
    """
    The same building with what Town Planning knows of the place: (the building, extra plan-check rows, what an officer has to confirm on site).
    Surveyed facts replace what was typed. An approximate map never replaces or refuses anything: it is a question for the site visit.
    """
    if plan is None:
        return b, [], []
    site = SimpleNamespace(**{k: getattr(b, k) for k in ("zone", "building_use", "plot_sqm", "road_width_m", "near_water_body", "height_m", "built_up_sqm", "ground_cover_sqm",
                                                         "setback_front_m", "setback_rear_m", "setback_side_m", "parking_slots")}, green=getattr(b, "green", None), ground_water_m3=getattr(b, "ground_water_m3", None))
    rows: List[Dict[str, Any]] = []
    doubts: List[str] = []
    zone, road, loose = plan.get("zone"), plan.get("road"), plan["place"]["approximate"]
    names = {z["code"]: z["en"] for z in s["zones"]}
    if zone and zone["code"] != b.zone:
        if zone["approximate"] or loose:
            doubts.append(f"The city's plan shows about here a {zone['name'].lower()} zone, not {names.get(b.zone, b.zone).lower()}.")
        else:
            site.zone = zone["code"]
    if road and road.get("widthM") and abs(road["widthM"] - b.road_width_m) > 0.05:
        if not (road["approximate"] or loose):
            site.road_width_m = road["widthM"]
        elif b.road_width_m > road["widthM"] * 1.1:
            doubts.append(f"{road['name'] or 'The road in front'} is about {_m(road['widthM'])} wide on the city's plan, not {_m(b.road_width_m)}.")
    for a in plan["areas"]:
        if a["group"] == "WATER" and a["effect"] != "NOTE":
            site.near_water_body = True
        if a["effect"] == "NO" and a["share"] >= 0.95:
            if a["approximate"]:
                doubts.append(a["text"])
            else:
                rows.append({"code": f"{PLAN_ROW}-{a['areaNo']}", "en": f"Outside the limit of {a['name']}", "required": f"{_m(a['limitM'])} or more away" if a["limitM"] else "not inside it",
                             "proposed": f"{_m(a['awayM'])} away" if a["awayM"] else "inside", "ok": False})
        elif a["effect"] == "NO":
            doubts.append(a["text"])
            # nothing may stand on the protected part, so the building has to fit on the rest
            free = round(b.plot_sqm * (1 - a["share"]), 1)
            if b.ground_cover_sqm > free:
                if a["approximate"]:
                    doubts.append(f"Only about {free:g} sq m of the plot is left outside {a['name']}, and the building covers {b.ground_cover_sqm:g}.")
                else:
                    rows.append({"code": f"{PLAN_ROW}-{a['areaNo']}", "en": f"Room for the building outside the limit of {a['name']}", "required": f"up to {free:g} sq m", "proposed": f"{b.ground_cover_sqm:g} sq m", "ok": False})
    for land in plan["land"]:
        if land["stops"]:
            text = f"Survey number {land['surveyNo']} is on record as {land['ownerName'].lower()}."
            if land["approximate"]:
                doubts.append(text)
            else:
                rows.append({"code": f"{PLAN_ROW}-{land['surveyNo']}", "en": "Land that may be built on", "required": "private land", "proposed": land["ownerName"].lower(), "ok": False})
    doubts += [f"About {take['areaSqm']:g} sq m will go to {take['road']} when it is widened." if take["areaSqm"] else f"{take['road']} will be widened." for take in plan["takes"]]
    return site, rows, doubts


def _seen_by_officer(route: str, why: str, doubts: List[str]) -> Tuple[str, str]:
    """A plan with something to confirm on site is not approved by itself."""
    if doubts and route != "SINGLE_WINDOW":
        return "SINGLE_WINDOW", "An officer has to confirm something on site first, so it goes by single window"
    return route, why


def _stopped(a: BpmApplication) -> List[str]:
    """What Town Planning's map says no to."""
    return [f"{r['en']}: {r['proposed']}" for r in loads(a.scrutiny_json, []) if r["code"].startswith(PLAN_ROW) and not r["ok"]]


def _plan_view(plan: Optional[Dict[str, Any]], doubts: List[str]) -> Optional[Dict[str, Any]]:
    if plan is None:
        return None
    keep = ("verdict", "headline", "headlineTe", "approximate", "zone", "road", "takes", "place", "conditions", "rulesVersion")
    return {**{k: plan.get(k) for k in keep}, "doubts": doubts}


def route_for(s: Dict[str, Any], plot_sqm: float, height_m: float, use: str = "HOUSE") -> Tuple[str, str]:
    r = s["routes"]
    if use not in r.get("residentialUses", ["HOUSE"]):
        return "SINGLE_WINDOW", f"Only individual houses can use registration or instant approval: every other building goes by single window, decided within {r['singleWindowDays']} days ({r['source']})"
    if plot_sqm <= r["exemptMaxPlotSqm"] and height_m <= r["exemptMaxHeightM"]:
        return "EXEMPT", f"Plot up to {r['exemptMaxPlotSqm']} sq m and height up to {r['exemptMaxHeightM']} m: registration only ({r['source']})"
    if plot_sqm <= r["instantMaxPlotSqm"] and height_m <= r["instantMaxHeightM"]:
        return "INSTANT", f"Plot up to {r['instantMaxPlotSqm']} sq m and height up to {r['instantMaxHeightM']} m: instant approval on self-certification ({r['source']})"
    return "SINGLE_WINDOW", f"Above {r['instantMaxPlotSqm']} sq m or {r['instantMaxHeightM']} m: single window, decided within {r['singleWindowDays']} days ({r['source']})"


def slots_needed(use: Dict[str, Any], built_up_sqm: float) -> int:
    return math.ceil(built_up_sqm / 100 * float(use["parkingPer100Sqm"]))


def plan_check(s: Dict[str, Any], b: Any) -> List[Dict[str, Any]]:
    """The automatic plan check: each building rule, what it requires, what the plan proposes, and whether it passes."""
    rules = s["rules"]
    zone = next((z for z in s["zones"] if z["code"] == b.zone), None)
    use = next((u for u in s["uses"] if u["code"] == b.building_use), None)
    if zone is None or use is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown zone or use.")
    uses_en = {u["code"]: u["en"] for u in s["uses"]}
    out: List[Dict[str, Any]] = []
    allowed = zone["uses"]
    out.append({"code": "ZONE", "en": f"Use allowed in the {zone['en'].lower()} zone",
                "required": ", ".join(uses_en[u] for u in allowed) if allowed else "No building allowed",
                "proposed": use["en"], "ok": b.building_use in allowed})
    _, hmax = _first(rules["maxHeightByRoad"], b.road_width_m)
    out.append({"code": "HEIGHT", "en": f"Height allowed on a {_m(b.road_width_m)} road", "required": f"up to {_m(hmax)}",
                "proposed": _m(b.height_m), "ok": b.height_m <= hmax})
    _, pct = _first(rules["maxCoverage"], b.plot_sqm)
    cover = b.ground_cover_sqm / b.plot_sqm * 100 if b.plot_sqm else 0
    out.append({"code": "COVERAGE", "en": "Ground coverage of the plot", "required": f"up to {pct:g}%", "proposed": f"{cover:.0f}%", "ok": cover <= pct + 1e-9})
    _, front, rear, side = _first(rules["setbacks"], b.height_m)
    for code, en, need, have in (("FRONT", "Front setback", front, b.setback_front_m), ("REAR", "Rear setback", rear, b.setback_rear_m),
                                 ("SIDE", "Side setbacks", side, b.setback_side_m)):
        out.append({"code": code, "en": en, "required": f"at least {_m(need)}", "proposed": _m(have), "ok": have >= need})
    if rules.get("maxFloorArea"):
        _, ratio = _first(rules["maxFloorArea"], b.road_width_m)
        ratio = round(ratio * (1 + green_share(s, getattr(b, "green", None), "FLOOR_AREA") / 100), 2)
        have = b.built_up_sqm / b.plot_sqm if b.plot_sqm else 0
        out.append({"code": "FLOOR_AREA", "en": "All floors together, against the plot", "required": f"up to {ratio:g} times", "proposed": f"{have:.2f} times", "ok": have <= ratio + 1e-9})
    need_slots = slots_needed(use, b.built_up_sqm)
    out.append({"code": "PARKING", "en": "Parking", "required": f"at least {need_slots} {'slot' if need_slots == 1 else 'slots'}",
                "proposed": f"{b.parking_slots} {'slot' if b.parking_slots == 1 else 'slots'}", "ok": b.parking_slots >= need_slots})
    return out


def nocs_for(s: Dict[str, Any], b: Any, plan: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    out = []
    for n in s["nocs"]:
        why = None
        residential = b.building_use in s["routes"].get("residentialUses", ["HOUSE"]) or b.building_use == "APARTMENT"
        if n.get("residentialFromM") is not None and residential and b.height_m >= n["residentialFromM"]:
            why = f"Residential, {n['residentialFromM']} m or taller"
        elif n.get("otherAboveM") is not None and not residential and b.height_m > n["otherAboveM"]:
            why = f"Non-residential, above {n['otherAboveM']} m"
        elif n.get("heightAboveM") is not None and b.height_m > n["heightAboveM"]:
            why = f"Height above {n['heightAboveM']} m"
        elif b.building_use in (n.get("usesFromSqm") or {}) and b.built_up_sqm >= n["usesFromSqm"][b.building_use]:
            why = f"Use with {n['usesFromSqm'][b.building_use]:,} sq m or more"
        elif n.get("builtUpFromSqm") is not None and b.built_up_sqm >= n["builtUpFromSqm"]:
            why = f"{n['builtUpFromSqm']:,} sq m or more built up"
        elif n.get("nearWaterBody") and b.near_water_body:
            why = "Within the buffer of a lake or nala"
        if why:
            out.append({"code": n["code"], "en": n["en"], "why": why, "ref": None, "at": None})
    drawn = getattr(b, "ground_water_m3", None) or 0
    if drawn > float(s["groundWater"]["aboveM3Day"]):
        out.append({"code": "GROUNDWATER", "en": "Groundwater NOC", "why": f"{drawn:g} cubic metres drawn a day, more than {s['groundWater']['aboveM3Day']}", "ref": None, "at": None})
    for n in (plan or {}).get("nocs", []):  # a monument, a railway, an airport's height zone and so on, from the map
        if all(n["code"] != x["code"] for x in out):
            why = next((a["name"] for a in plan["areas"] if a["noc"] and a["noc"]["code"] == n["code"]), n["authority"])
            out.append({"code": n["code"], "en": n["name"], "why": f"Because of {why}", "authority": n["authority"], "ref": None, "at": None})
    for a in (plan or {}).get("areas", []):  # part of the plot is in a strip where nothing may stand: its keeper is asked about the rest
        if a["effect"] == "NO" and a["noc"] and all(a["noc"]["code"] != x["code"] for x in out):
            out.append({"code": a["noc"]["code"], "en": a["noc"]["name"], "why": f"Because of {a['name']}", "authority": a["noc"]["authority"], "ref": None, "at": None})
    return out


def measured_row(s: Dict[str, Any], code: str, en: str, approved: float, measured: float, *, least: bool = False) -> Dict[str, Any]:
    """
    One measure of a building against its permit: within tolerance (OK), to be charged (CHARGE), or past what a charge can put right (BEYOND), which is Town
    Planning's to deal with. `least`: a gap, which may be larger than approved and not smaller.
    """
    rule = s["deviation"]
    tolerance, limit = float(rule["tolerancePct"]), float(rule.get("compoundMaxPct", 10))
    over = approved - measured if least else measured - approved
    pct = round(max(0.0, over / approved * 100), 1) if approved else 0.0
    state = "OK" if pct <= tolerance else "CHARGE" if pct <= limit else "BEYOND"
    charge = Decimal(0)
    if state == "CHARGE":
        if least:
            charge = _d(rule.get("setbackPerSide"))
        elif code == "HEIGHT":
            charge = _d(round(over, 2)) * _d(rule.get("heightPerM"))
        else:
            charge = _d(round(max(0.0, measured - approved * (1 + tolerance / 100)), 2)) * _d(rule["compoundingPerSqm"])
    return {"code": code, "en": en, "approved": approved, "measured": measured, "pct": pct, "state": state, "charge": int(rupees(charge))}


def rupees(value: Any) -> Decimal:
    """Fees are charged in whole rupees, half a rupee up."""
    return Decimal(str(value or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _d(value: Any) -> Decimal:
    return Decimal(str(value or 0))


#: the kind of money each fee line is, for lines written before they carried their own code
FEE_CODES = {"Registration": "REGISTRATION", "Building permit fee": "PERMIT", "Development charge": "DEVELOPMENT", "Betterment charge": "BETTERMENT", "Scrutiny fee": "SCRUTINY", "Labour welfare cess": "LABOUR_CESS"}


def fees_for(s: Dict[str, Any], route: str, b: Any) -> Tuple[int, List[Dict[str, Any]]]:
    """Every fee with how it was worked out. Whole rupees, so they stay exact wherever they are kept."""
    f, built, lines = s["fees"], _d(b.built_up_sqm), []

    def line(code: str, en: str, amount: Any, basis: str) -> None:
        if rupees(amount) > 0:
            lines.append({"code": code, "en": en, "amount": int(rupees(amount)), "basis": basis})

    if route == "EXEMPT":
        line("REGISTRATION", "Registration", f["exemptRegistration"], "Flat, TS-bPASS Act")
        return sum(x["amount"] for x in lines), lines
    rate = _d(f["permitPerSqm"].get(b.building_use, 0))
    cut = _d(green_share(s, getattr(b, "green", None), "REBATE"))
    line("PERMIT", "Building permit fee", rate * built * (100 - cut) / 100, f"Rs {rate:g} per sq m on {built:,.0f} sq m built up" + (f", less {cut:g}% for the green features" if cut else ""))
    line("DEVELOPMENT", "Development charge", _d(f["developmentPerSqm"]) * built, f"Rs {_d(f['developmentPerSqm']):g} per sq m built up")
    line("BETTERMENT", "Betterment charge", _d(f["bettermentPerSqmPlot"]) * _d(b.plot_sqm), f"Rs {_d(f['bettermentPerSqmPlot']):g} per sq m of plot")
    impact = _d((f.get("impactPerSqm") or {}).get(b.building_use, 0))
    if impact and built >= _d(f.get("impactFromSqm")):
        line("IMPACT", "City level impact fee", impact * built, f"Rs {impact:g} per sq m, for a building of {_d(f.get('impactFromSqm')):,.0f} sq m or more")
    if f.get("openSpacePct") and not getattr(b, "approved_layout", True):
        value = _d(f.get("landValuePerSqm")) * _d(b.plot_sqm)
        line("OPEN_SPACE", "Open space charge", value * _d(f["openSpacePct"]) / 100, f"{_d(f['openSpacePct']):g}% of the land's value of Rs {commas(value)}, because the plot is not in an approved layout")
    if route == "SINGLE_WINDOW":
        line("SCRUTINY", "Scrutiny fee", f["scrutinyFlat"], "Flat, single window")
    if f.get("labourCessPct"):
        cost = _d(f["constructionCostPerSqm"]) * built
        line("LABOUR_CESS", "Labour welfare cess", cost * _d(f["labourCessPct"]) / 100, f"{_d(f['labourCessPct']):g}% of an estimated Rs {commas(cost)} construction cost")
    return sum(x["amount"] for x in lines), lines


def checklist_for(s: Dict[str, Any], a: BpmApplication) -> List[Dict[str, Any]]:
    checks = loads(a.checklist_json, {})
    return [{"code": c["code"], "en": c["en"], "ok": checks.get(c["code"])} for c in s["checklist"]]


def add_event(a: BpmApplication, by: str, action: str, remark: str, user: Optional[str] = None) -> None:
    """`user`: the sign-in of whoever decided, kept where someone else has to decide next."""
    ev = loads(a.events_json, [])
    ev.append({"at": iso(utcnow()), "by": by, "action": action, "remark": remark, **({"user": user} if user else {})})
    a.events_json = json.dumps(ev)
    a.updated_at = utcnow()


def seal_of(a: BpmApplication) -> Optional[str]:
    """The permit's signature: worked out from what the permit says, so a changed paper or a changed record no longer matches it."""
    if not a.permit_no:
        return None
    return document_code("BUILDING_PERMIT", a.permit_no, f"{a.built_up_sqm:g}|{a.height_m:g}|{a.floors}|{a.approved_at:%Y-%m-%d}")


def _issue_permit(a: BpmApplication, s: Dict[str, Any], n: int, by: str, tenant: str) -> None:
    now = utcnow()
    a.permit_no = f"{tenant}/BP/{now:%Y}/{n:05d}"
    a.verify_code = secrets.token_hex(5).upper()
    a.approved_at, a.approved_by_name, a.status = now, by, "APPROVED"
    a.valid_until = now + datetime.timedelta(days=365 * int(s["validityYears"]))


# ------------------------------------------------------------------------------------------------
# An application as JSON, with what each person may do next
# ------------------------------------------------------------------------------------------------

def noc_views(a: BpmApplication, x: More) -> List[Dict[str, Any]]:
    """Every NOC the application needs, with how the question to that department stands (BPM-FR-006)."""
    now, out = utcnow(), []
    for n in loads(a.nocs_json, []):
        r = x.request(n["code"])
        out.append({**n, "state": "RECEIVED" if n.get("ref") and (r is None or r.state != "DEEMED") else r.state if r else "NOT_ASKED", **(request_view(r, now) if r else {})})
    return out


def request_view(r: Any, now: datetime.datetime) -> Dict[str, Any]:
    return {"id": r.id, "authority": r.authority, "askedAt": iso(r.asked_at), "dueAt": iso(r.due_at), "late": r.state == "ASKED" and r.due_at < now, "daysLeft": (r.due_at - now).days if r.state == "ASKED" else None,
            "reminders": r.reminders, "answeredAt": iso(r.answered_at), "remark": r.remark, "linkNo": r.link_no, "state": r.state, "ref": r.ref}


def needs_fire(a: BpmApplication) -> bool:
    return any(n["code"] == "FIRE" for n in loads(a.nocs_json, []))


def mortgage_view(a: BpmApplication, s: Dict[str, Any], x: More) -> Optional[Dict[str, Any]]:
    """The part of the building to be mortgaged, from the day the permit is given. None where the city asks for none."""
    rule, m = s["mortgage"], x.mortgage
    if m is None and (a.route not in rule.get("routes", []) or not rule.get("pct") or a.approved_at is None or a.commenced_at is not None):
        return None
    needed = round(a.built_up_sqm * float(rule["pct"]) / 100, 1)
    if m is None:
        return {"state": "DUE", "pct": rule["pct"], "neededSqm": needed}
    return {"state": m.state, "pct": rule["pct"], "neededSqm": m.needed_sqm, "areaSqm": m.area_sqm, "where": m.where_text, "deedNo": m.deed_no, "deedDate": m.deed_date, "office": m.office, "paper": m.paper,
            "givenBy": m.given_by, "checkedBy": m.checked_by, "checkedAt": iso(m.checked_at), "remark": m.remark, "releasedAt": iso(m.released_at), "releaseNo": m.release_no}


def completion_view(c: Any, a: BpmApplication, s: Dict[str, Any], x: More) -> Dict[str, Any]:
    now, uses = utcnow(), {u["code"]: u["en"] for u in s["uses"]}
    names, checks, fire = {p["code"]: p["en"] for p in s["completion"]["papers"]}, loads(c.checks_json, {}), x.final_fire(c.id)
    return {"id": c.id, "kind": c.kind, "partName": c.part_name, "units": [{**u, "useEn": uses.get(u["use"], u["use"])} for u in loads(c.units_json, [])],
            "papers": [{**p, "en": names.get(p["code"], p["code"])} for p in loads(c.papers_json, [])], "declaredSqm": c.declared_sqm, "heightM": c.height_m, "noticeAt": iso(c.notice_at), "dueAt": iso(c.due_at),
            "daysLeft": (c.due_at - now).days if c.state != "ISSUED" else None, "state": c.state, "inspectedAt": iso(c.inspected_at), "inspectedBy": c.inspected_by, "measured": loads(c.measured_json, None),
            "checks": [{"code": k["code"], "en": k["en"], "ok": checks.get(k["code"])} for k in s["completion"]["checks"] + green_checks(s, x)], "photos": loads(c.photos_json, []), "deviations": loads(c.deviations_json, []),
            "charge": c.charge, "remark": c.remark, "conditions": c.conditions, "planningCase": c.planning_case, "certificateNo": c.certificate_no, "verifyCode": c.verify_code, "issuedAt": iso(c.issued_at), "issuedBy": c.issued_by,
            "fire": request_view(fire, now) if fire else None}


def shortfall_view(f: Any) -> Dict[str, Any]:
    return {"items": loads(f.items_json, []), "raisedBy": f.raised_by, "raisedAt": iso(f.raised_at), "replyBy": iso(f.reply_by), "repliedAt": iso(f.replied_at), "state": f.state, "late": f.state == "OPEN" and f.reply_by < utcnow()}


def appeal_view(p: Any) -> Dict[str, Any]:
    return {"appealNo": p.appeal_no, "against": p.against, "grounds": p.grounds, "papers": loads(p.papers_json, []), "filedAt": iso(p.filed_at), "dueAt": iso(p.due_at), "state": p.state, "decision": p.decision,
            "decidedBy": p.decided_by, "decidedAt": iso(p.decided_at)}


def appeal_until(a: BpmApplication, s: Dict[str, Any], x: More) -> Optional[datetime.datetime]:
    """The last day a refusal or a cancelled permit can still be appealed. None when it cannot be, or no longer."""
    if a.status not in ("REJECTED", "REVOKED") or x.appeals or any(f.state == "APPROVED" for f in x.refunds if "TREE_DEPOSIT" not in f.parts_json):
        return None
    ended = next((e for e in reversed(loads(a.events_json, [])) if e["action"] in (a.status, "DECISION_ACCEPTED")), None)
    if ended is None or ended["action"] == "DECISION_ACCEPTED":
        return None
    until = datetime.datetime.fromisoformat(ended["at"].rstrip("Z")) + datetime.timedelta(days=int(s["appeal"]["withinDays"]))
    return until if utcnow() <= until else None


def approval_waits(a: BpmApplication, s: Dict[str, Any], x: More) -> List[str]:
    """What still stands between a single window application and its permit, in words."""
    if a.route != "SINGLE_WINDOW" or a.status not in ("SCRUTINY", "INSPECTION"):
        return []
    items = checklist_for(s, a)
    out = _stopped(a) + approve_waits(a, s, x)
    if x.asked:
        out.append("The applicant has to reply to the shortfall")
    if a.inspected_at is None:
        out.append("The site inspection has to be done" if a.inspection_at else "A site inspection has to be set")
    else:
        out += [f"Not in order: {i['en']}" for i in items if not i["ok"]]
    return out + [f"{n['en']} is not in" if n["state"] != "REFUSED" else f"{n['en']} was refused" for n in noc_views(a, x) if not n.get("ref")]


def certificate_waits(a: BpmApplication, s: Dict[str, Any], x: More) -> List[str]:
    """What still stands between a finished building and its occupancy certificate."""
    c = x.notice
    if c is None or a.status != "CONSTRUCTION":
        return []
    out = []
    if c.state == "NOTICE":
        out.append("The finished building has to be inspected")
    elif c.state == "FIX":
        out.append("What the inspection found has to be put right and inspected again")
    if penalty_due(a, x) > 0:
        out.append("The charge for building more than the plan has to be paid")
    if needs_fire(a):
        fire = x.final_fire(c.id)
        if fire is None or fire.state != "RECEIVED":
            out.append("The final Fire NOC was refused" if fire is not None and fire.state == "REFUSED" else "The final Fire NOC is not in")
    return out + finish_waits(a, s, x) + [f"{n['en']} is not in" for n in noc_views(a, x) if not n.get("ref")]


def describe(a: BpmApplication, s: Dict[str, Any], ctx: Optional[Ctx] = None, x: More = NOTHING) -> Dict[str, Any]:
    zone = next((z for z in s["zones"] if z["code"] == a.zone), {"en": a.zone})
    use = next((u for u in s["uses"] if u["code"] == a.building_use), {"en": a.building_use})
    scrutiny, stages, events = loads(a.scrutiny_json, []), loads(a.stages_json, []), loads(a.events_json, [])
    nocs, items, r, now = noc_views(a, x), checklist_for(s, a), s["routes"], utcnow()
    done_stages = {y["stage"] for y in stages}
    next_stage = next((st for st in s["stages"] if st["code"] not in done_stages), None)
    owed = penalty_due(a, x)
    single, open_ = a.route == "SINGLE_WINDOW", a.status in ("SCRUTINY", "INSPECTION")
    ticking = single and open_ and a.fee_paid_at is not None
    deemed = a.approved_by_name == DEEMED_BY
    checked = next((e for e in events if e["action"] == "POST_CHECKED"), None)
    window = a.approved_at + datetime.timedelta(days=int(s["objections"]["days"])) if a.route == "INSTANT" and a.approved_at else None
    to_answer = sum(1 for o in x.objections if o.state == "OPEN")
    out = {
        "id": a.id, "appNo": a.app_no, "route": a.route, "projectName": a.project_name, "address": a.address, "wardNo": a.ward_no,
        "surveyNo": a.survey_no, "lat": a.lat, "lng": a.lng, "zone": a.zone, "zoneEn": zone["en"], "use": a.building_use, "useEn": use["en"],
        "plotSqm": a.plot_sqm, "roadWidthM": a.road_width_m, "nearWaterBody": bool(a.near_water_body), "heightM": a.height_m,
        "floors": a.floors, "cellars": a.cellars, "builtUpSqm": a.built_up_sqm, "groundCoverSqm": a.ground_cover_sqm,
        "setbackFrontM": a.setback_front_m, "setbackRearM": a.setback_rear_m, "setbackSideM": a.setback_side_m, "parkingSlots": a.parking_slots,
        "applicantName": a.applicant_name, "applicantMobile": a.applicant_mobile, "architectName": a.architect_name,
        "architectLicence": a.architect_licence, "channel": a.channel,
        "scrutiny": scrutiny, "scrutinyOk": all(y["ok"] for y in scrutiny), "nocs": nocs, "nocsPending": sum(1 for n in nocs if not n.get("ref")), "nocsLate": sum(1 for n in nocs if n.get("late")),
        "fee": a.fee, "feeLines": loads(a.fee_lines_json, []), "feePaidAt": iso(a.fee_paid_at), "feeRef": a.fee_ref, "status": a.status,
        "inspectionAt": iso(a.inspection_at), "inspectorName": a.inspector_name, "inspectedAt": iso(a.inspected_at),
        "inspectionRemark": a.inspection_remark, "checklist": items, "decisionRemark": a.decision_remark,
        "permitNo": a.permit_no, "verifyCode": a.verify_code, "seal": seal_of(a), "approvedAt": iso(a.approved_at), "approvedByName": a.approved_by_name,
        "validUntil": iso(a.valid_until), "commencedAt": iso(a.commenced_at), "stages": stages,
        "nextStage": next_stage, "penalty": a.penalty, "penaltyDue": owed, "penaltyPaidAt": iso(a.penalty_paid_at),
        "ocNo": a.oc_no, "ocIssuedAt": iso(a.oc_issued_at), "events": [{k: v for k, v in e.items() if k != "user"} for e in events], "createdAt": iso(a.created_at),
        "daysOpen": (now - (a.fee_paid_at or a.created_at)).days if a.status in OPEN else None,
        "deemed": deemed, "deemedRevokeBy": iso(a.approved_at + datetime.timedelta(days=int(r.get("deemedRevokeDays", 21)))) if deemed else None,
        "decisionDue": iso(a.fee_paid_at + datetime.timedelta(days=int(r["singleWindowDays"])) + paused(x, now)) if ticking else None,
        "daysLeft": int(r["singleWindowDays"]) - running(a, x, now).days if ticking else None, "paused": bool(ticking and x.asked), "daysPaused": paused(x, now).days,
        "postCheckedAt": checked["at"] if checked else None,
        "postCheckBy": iso(a.approved_at + datetime.timedelta(days=int(r.get("postCheckDays", 14)))) if a.route == "INSTANT" and a.approved_at and not checked else None,
        "objectionsUntil": iso(window), "objections": len(x.objections), "objectionsOpen": to_answer,
        "shortfall": shortfall_view(x.shortfalls[-1]) if x.shortfalls else None, "appeal": appeal_view(x.appeals[-1]) if x.appeals else None,
        "mortgage": mortgage_view(a, s, x), "completions": [completion_view(c, a, s, x) for c in x.completions],
        "waits": approval_waits(a, s, x) or certificate_waits(a, s, x) or start_waits(a, s, x), "site": site_view(a, s, x, ctx is None or ctx.sees),
    }
    out["postCheckDue"] = bool(out["postCheckBy"]) and a.status in ("APPROVED", "CONSTRUCTION")
    if ctx is not None:
        mortgage, notice, appealed = out["mortgage"], x.notice, x.appeals[-1] if x.appeals else None
        appeal_by = appeal_until(a, s, x)
        rule = s["shortfall"]
        out["can"] = {
            "pay": (a.status == "FEE_DUE" and not unsigned(x)) or (a.status not in ("FEE_DUE", "REJECTED", "REVOKED") and (owed > 0 or bool(also_due(x)))),
            "schedule": on_site(ctx, a.applicant_username) and single and open_ and not a.inspected_at,
            "inspect": on_site(ctx, a.applicant_username) and single and a.status == "INSPECTION",
            "noc": ctx.staff and a.status in ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION") and (out["nocsPending"] > 0 or any(r.phase == "REVISED" and r.state == "ASKED" for r in x.requests)),
            "approve": ctx.staff and single and a.status == "INSPECTION" and not approval_waits(a, s, x) and (ctx.chief or far_visit(x) is None),
            "reject": ctx.staff and open_,
            "commence": a.status == "APPROVED" and (mortgage is None or mortgage["state"] == "REGISTERED") and not start_waits(a, s, x),
            "stage": on_site(ctx, a.applicant_username) and a.status == "CONSTRUCTION" and next_stage is not None and owed == 0,
            "oc": ctx.staff and a.status == "CONSTRUCTION" and notice is not None and notice.state == "READY" and not certificate_waits(a, s, x),
            "revoke": ctx.staff and a.status in ("APPROVED", "CONSTRUCTION"),
            "postcheck": ctx.staff and out["postCheckDue"] and to_answer == 0,
            "ask": ctx.staff and ticking and not x.shortfalls and running(a, x, now).days <= int(rule["askWithinDays"]),
            "reply": x.asked is not None,
            "mortgage": mortgage is not None and mortgage["state"] in ("DUE", "SENT_BACK"),
            "checkMortgage": ctx.staff and mortgage is not None and mortgage["state"] == "GIVEN",
            "complete": [] if a.status != "CONSTRUCTION" or notice is not None or not stages else ["FULL", "PART"] if next_stage is None else ["PART"],
            "inspectFinished": on_site(ctx, a.applicant_username) and a.status == "CONSTRUCTION" and notice is not None,
            "appeal": appeal_by is not None,
            "accept": appeal_by is not None and any(f.state == "ASKED" for f in x.refunds if "TREE_DEPOSIT" not in f.parts_json),
            "decideAppeal": ctx.chief and appealed is not None and appealed.state == "FILED" and appealed.against_by != ctx.username,
        }
        out["can"].update(site_can(a, s, x, ctx, next_stage, owed))
        if ctx.field and a.applicant_username != ctx.username:  # the owner's steps and the office's decisions are not the inspector's
            out["can"] = {k: v if k in FIELD_CAN else [] if isinstance(v, list) else None if v is None or isinstance(v, str) else False for k, v in out["can"].items()}
        out["appealBy"] = iso(appeal_by)
    return out


def also_due(x: More) -> List[Tuple[str, Decimal]]:
    """What can be owed besides the first fee and a penalty: a change that was asked for, a deposit for trees, a rebate to pay back."""
    lines = [(f["code"], Decimal(str(f["amount"]))) for c in x.changes if c.state == "FEE_DUE" for f in loads(c.fee_json, [])]
    lines += [("TREE_DEPOSIT", t.deposit) for t in x.trees if t.state == "DEPOSIT"]
    back = green_owed(x)
    return lines + ([("GREEN_BACK", back)] if back > 0 else [])


async def tell_all(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], ctx: Optional[Ctx]) -> Dict[str, Any]:
    """`describe` with everything around the application read afresh."""
    return describe(a, s, ctx, (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no])


async def grant_deemed(db: AsyncSession, tenant_id: str) -> int:
    """TS-bPASS deemed approval: a single-window application not decided within 21 days of payment is approved by law. Days the applicant had the file
    do not count. Run by the background job (and at start-up); the Commissioner may still revoke it within 21 days if it was got by misrepresentation."""
    s = await settings_of(db, tenant_id)
    from .people import after_permit
    r = s["routes"]
    if not r.get("deemedApproval"):
        return 0
    now, limit = utcnow(), datetime.timedelta(days=int(r["singleWindowDays"]))
    rows = (await db.execute(select(BpmApplication).where(
        BpmApplication.tenant_id == tenant_id, BpmApplication.route == "SINGLE_WINDOW",
        BpmApplication.status.in_(("SCRUTINY", "INSPECTION")), BpmApplication.fee_paid_at <= now - limit))).scalars().all()
    more = await more_of(db, tenant_id, [a.app_no for a in rows])
    # no permit by lapse of time where the plan allows no building; it stays on the late list
    rows = [a for a in rows if not _stopped(a) and more[a.app_no].asked is None and running(a, more[a.app_no], now) >= limit]
    for a in rows:
        _issue_permit(a, s, await next_number(db, tenant_id, "permit"), DEEMED_BY, tenant_id)
        pending = sum(1 for n in loads(a.nocs_json, []) if not n.get("ref"))
        add_event(a, DEEMED_BY, "DEEMED_APPROVED",
                  f"Not decided within {r['singleWindowDays']} days of payment: approved by law, permit {a.permit_no}. "
                  f"The Commissioner can revoke it within {r.get('deemedRevokeDays', 21)} days if it was got by misrepresentation"
                  + (f". {pending} NOC still to come in before the occupancy certificate" if pending else ""))
        await after_permit(db, a, s)
    if rows:
        await db.commit()
    return len(rows)


async def planning_changed(db: AsyncSession, tenant_id: str, app_no: str, why: str, changes: List[str], plan: Dict[str, Any]) -> Optional[str]:
    """
    Town Planning's answer about this place is different now (I-29). The application gets the new NOCs and limits and a line in its history; nothing is
    refused here. Returns the project's name, or None once it is decided.
    """
    from .nocs import ask_departments
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.app_no == app_no).with_for_update())
    if a is None or a.status not in OPEN:
        return None
    s = await settings_of(db, tenant_id)
    site, rows, doubts = on_plan(s, with_detail(a, (await more_of(db, tenant_id, [app_no]))[app_no]), plan)
    a.scrutiny_json = json.dumps([r for r in loads(a.scrutiny_json, []) if not r["code"].startswith(PLAN_ROW)] + rows)
    had = {n["code"]: n for n in loads(a.nocs_json, [])}
    need = nocs_for(s, site, plan)
    a.nocs_json = json.dumps([had.get(n["code"], n) for n in need] + [n for code, n in had.items() if n.get("ref") and all(code != x["code"] for x in need)])
    a.route, _ = _seen_by_officer(a.route, "", doubts or [r["en"] for r in rows])
    add_event(a, "Town Planning", "PLAN_CHANGED", f"Checked again because {why[0].lower() + why[1:]}: " + ". ".join(changes))
    if a.fee_paid_at is not None:
        await ask_departments(db, a, s)
    return a.project_name


async def get_app(db: AsyncSession, ctx: Ctx, no: str, lock: bool = False, visit: bool = False) -> BpmApplication:
    """An application this person may open. An inspector reads them all, and changes one (lock) only by recording a visit."""
    stmt = select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id, BpmApplication.app_no == no)
    a = await db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None or not (ctx.sees or a.applicant_username == ctx.username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such application.")
    if ctx.field and lock and visit == (a.applicant_username == ctx.username):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Another officer has to inspect your own building." if visit else "The town planning section does this.")
    return a
