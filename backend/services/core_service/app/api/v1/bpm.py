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
"""
import datetime
import json
import math
import secrets
from collections import Counter
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.occupancy import open_by_link, receive_certificate
from app.api.v1.tpl.link import plan_at, remember, remembered
from app.api.v1.tpl.rules import bpm_settings, set_on
from app.core.auth import get_current_tenant, get_current_user
from app.db.bpm_models import BpmApplication, BpmCounter, BpmSetting
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

router = APIRouter(prefix="/bpm", tags=["Building Permissions"])

STAFF_ROLES = {"town_planner", "super_admin", "system_admin", "commissioner"}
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
        # labour welfare cess: 1% of the cost of construction (official rate); the cost per sq m used to estimate it is a sample
        "labourCessPct": 1, "constructionCostPerSqm": 20000,
    },
    "deviation": {"isSample": True, "tolerancePct": 5, "compoundingPerSqm": 1000},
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
        {"code": "DEVIATION", "en": "Deviation tolerance and penalty", "value": "5% tolerance, Rs 1,000 per extra sq m",
         "status": "sample", "source": "Placeholder; compounding rates come from the state's orders", "url": ""},
        {"code": "STAGES", "en": "Stage inspections", "value": "Plinth and roof level", "status": "sample", "source": "Simplified; not confirmed from the rules", "url": ""},
        {"code": "VALIDITY", "en": "Permit validity", "value": "3 years", "status": "sample", "source": "Not confirmed from the rules", "url": ""},
    ],
}


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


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
        self.staff = bool(roles & STAFF_ROLES)


async def bpm_ctx(tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                  x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID")) -> Ctx:
    return Ctx(tenant_id, (x_sub_tenant_id or "").strip().upper() or None, user)


def need_staff(ctx: Ctx) -> None:
    if not ctx.staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the town planning section can do this.")


async def settings_of(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    rows = (await db.execute(select(BpmSetting).where(BpmSetting.tenant_id == tenant_id))).scalars().all()
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        out[r.key] = loads(r.value_json, out.get(r.key))
    planning = await set_on(db, tenant_id)  # zones, uses and building rules are Town Planning's once it has a set in force (SRS I-01)
    if planning is not None:
        out.update(bpm_settings(loads(planning.rules_json, {})))
    return out


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.get(BpmCounter, (tenant_id, name))
    if row is None:
        row = BpmCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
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
                                                         "setback_front_m", "setback_rear_m", "setback_side_m", "parking_slots")})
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
        have = b.built_up_sqm / b.plot_sqm if b.plot_sqm else 0
        out.append({"code": "FLOOR_AREA", "en": "All floors together, against the plot", "required": f"up to {ratio:g} times", "proposed": f"{have:.2f} times", "ok": have <= ratio + 1e-9})
    need_slots = math.ceil(b.built_up_sqm / 100 * float(use["parkingPer100Sqm"]))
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
    for n in (plan or {}).get("nocs", []):  # a monument, a railway, an airport's height zone and so on, from the map
        if all(n["code"] != x["code"] for x in out):
            why = next((a["name"] for a in plan["areas"] if a["noc"] and a["noc"]["code"] == n["code"]), n["authority"])
            out.append({"code": n["code"], "en": n["name"], "why": f"Because of {why}", "ref": None, "at": None})
    return out


def fees_for(s: Dict[str, Any], route: str, b: Any) -> Tuple[float, List[Dict[str, Any]]]:
    f = s["fees"]
    if route == "EXEMPT":
        lines = [{"en": "Registration", "amount": float(f["exemptRegistration"]), "basis": "Flat, TS-bPASS Act"}]
    else:
        rate = float(f["permitPerSqm"].get(b.building_use, 0))
        lines = [
            {"en": "Building permit fee", "amount": round(rate * b.built_up_sqm), "basis": f"Rs {rate:g} per sq m on {b.built_up_sqm:,.0f} sq m built up"},
            {"en": "Development charge", "amount": round(float(f["developmentPerSqm"]) * b.built_up_sqm),
             "basis": f"Rs {float(f['developmentPerSqm']):g} per sq m built up"},
            {"en": "Betterment charge", "amount": round(float(f["bettermentPerSqmPlot"]) * b.plot_sqm),
             "basis": f"Rs {float(f['bettermentPerSqmPlot']):g} per sq m of plot"},
        ]
        if route == "SINGLE_WINDOW":
            lines.append({"en": "Scrutiny fee", "amount": float(f["scrutinyFlat"]), "basis": "Flat, single window"})
        if f.get("labourCessPct"):
            cost = float(f["constructionCostPerSqm"]) * b.built_up_sqm
            lines.append({"en": "Labour welfare cess", "amount": round(cost * float(f["labourCessPct"]) / 100),
                          "basis": f"{float(f['labourCessPct']):g}% of an estimated Rs {cost:,.0f} construction cost"})
    return float(sum(l["amount"] for l in lines)), lines


def checklist_for(s: Dict[str, Any], a: BpmApplication) -> List[Dict[str, Any]]:
    checks = loads(a.checklist_json, {})
    return [{"code": c["code"], "en": c["en"], "ok": checks.get(c["code"])} for c in s["checklist"]]


def add_event(a: BpmApplication, by: str, action: str, remark: str) -> None:
    ev = loads(a.events_json, [])
    ev.append({"at": iso(utcnow()), "by": by, "action": action, "remark": remark})
    a.events_json = json.dumps(ev)
    a.updated_at = utcnow()


def _issue_permit(a: BpmApplication, s: Dict[str, Any], n: int, by: str, tenant: str) -> None:
    now = utcnow()
    a.permit_no = f"{tenant}/BP/{now:%Y}/{n:05d}"
    a.verify_code = secrets.token_hex(5).upper()
    a.approved_at, a.approved_by_name, a.status = now, by, "APPROVED"
    a.valid_until = now + datetime.timedelta(days=365 * int(s["validityYears"]))


def describe(a: BpmApplication, s: Dict[str, Any], ctx: Optional[Ctx] = None) -> Dict[str, Any]:
    zone = next((z for z in s["zones"] if z["code"] == a.zone), {"en": a.zone})
    use = next((u for u in s["uses"] if u["code"] == a.building_use), {"en": a.building_use})
    scrutiny = loads(a.scrutiny_json, [])
    nocs = loads(a.nocs_json, [])
    stages = loads(a.stages_json, [])
    items = checklist_for(s, a)
    done_stages = {x["stage"] for x in stages}
    next_stage = next((st for st in s["stages"] if st["code"] not in done_stages), None)
    penalty_due = a.penalty > 0 and not a.penalty_paid_at
    out = {
        "id": a.id, "appNo": a.app_no, "route": a.route, "projectName": a.project_name, "address": a.address, "wardNo": a.ward_no,
        "surveyNo": a.survey_no, "lat": a.lat, "lng": a.lng, "zone": a.zone, "zoneEn": zone["en"], "use": a.building_use, "useEn": use["en"],
        "plotSqm": a.plot_sqm, "roadWidthM": a.road_width_m, "nearWaterBody": bool(a.near_water_body), "heightM": a.height_m,
        "floors": a.floors, "cellars": a.cellars, "builtUpSqm": a.built_up_sqm, "groundCoverSqm": a.ground_cover_sqm,
        "setbackFrontM": a.setback_front_m, "setbackRearM": a.setback_rear_m, "setbackSideM": a.setback_side_m, "parkingSlots": a.parking_slots,
        "applicantName": a.applicant_name, "applicantMobile": a.applicant_mobile, "architectName": a.architect_name,
        "architectLicence": a.architect_licence, "channel": a.channel,
        "scrutiny": scrutiny, "scrutinyOk": all(r["ok"] for r in scrutiny), "nocs": nocs, "nocsPending": sum(1 for n in nocs if not n.get("ref")),
        "fee": a.fee, "feeLines": loads(a.fee_lines_json, []), "feePaidAt": iso(a.fee_paid_at), "feeRef": a.fee_ref, "status": a.status,
        "inspectionAt": iso(a.inspection_at), "inspectorName": a.inspector_name, "inspectedAt": iso(a.inspected_at),
        "inspectionRemark": a.inspection_remark, "checklist": items, "decisionRemark": a.decision_remark,
        "permitNo": a.permit_no, "verifyCode": a.verify_code, "approvedAt": iso(a.approved_at), "approvedByName": a.approved_by_name,
        "validUntil": iso(a.valid_until), "commencedAt": iso(a.commenced_at), "stages": stages,
        "nextStage": next_stage, "penalty": a.penalty, "penaltyPaidAt": iso(a.penalty_paid_at),
        "ocNo": a.oc_no, "ocIssuedAt": iso(a.oc_issued_at), "events": loads(a.events_json, []), "createdAt": iso(a.created_at),
        "daysOpen": (utcnow() - (a.fee_paid_at or a.created_at)).days if a.status in OPEN else None,
    }
    r = s["routes"]
    events = out["events"]
    out["deemed"] = a.approved_by_name == DEEMED_BY
    out["deemedRevokeBy"] = iso(a.approved_at + datetime.timedelta(days=int(r.get("deemedRevokeDays", 21)))) if out["deemed"] else None
    out["decisionDue"] = (iso(a.fee_paid_at + datetime.timedelta(days=int(r["singleWindowDays"])))
                          if a.route == "SINGLE_WINDOW" and a.status in ("SCRUTINY", "INSPECTION") and a.fee_paid_at else None)
    out["daysLeft"] = (int(r["singleWindowDays"]) - (utcnow() - a.fee_paid_at).days) if out["decisionDue"] else None
    checked = next((e for e in events if e["action"] == "POST_CHECKED"), None)
    out["postCheckedAt"] = checked["at"] if checked else None
    out["postCheckBy"] = (iso(a.approved_at + datetime.timedelta(days=int(r.get("postCheckDays", 14))))
                          if a.route == "INSTANT" and a.approved_at and not checked else None)
    out["postCheckDue"] = bool(out["postCheckBy"]) and a.status in ("APPROVED", "CONSTRUCTION")
    if ctx is not None:
        allok = bool(items) and all(i["ok"] for i in items)
        sw = a.route == "SINGLE_WINDOW"
        out["can"] = {
            "pay": a.status == "FEE_DUE" or penalty_due,
            "schedule": ctx.staff and sw and a.status in ("SCRUTINY", "INSPECTION") and not a.inspected_at,
            "inspect": ctx.staff and sw and a.status == "INSPECTION",
            "noc": ctx.staff and a.status in ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION") and out["nocsPending"] > 0,
            "approve": ctx.staff and sw and a.status == "INSPECTION" and a.inspected_at is not None and allok and out["nocsPending"] == 0 and not _stopped(a),
            "reject": ctx.staff and a.status in ("SCRUTINY", "INSPECTION"),
            "commence": a.status == "APPROVED",
            "stage": ctx.staff and a.status == "CONSTRUCTION" and next_stage is not None,
            "oc": ctx.staff and a.status == "CONSTRUCTION" and next_stage is None and not penalty_due and out["nocsPending"] == 0,
            "revoke": ctx.staff and a.status in ("APPROVED", "CONSTRUCTION"),
            "postcheck": ctx.staff and out["postCheckDue"],
        }
    return out


async def grant_deemed(db: AsyncSession, tenant_id: str) -> int:
    """TS-bPASS deemed approval: a single-window application not decided within 21 days of payment is approved by law. Run by the
    background job (and at start-up); the Commissioner may still revoke it within 21 days if it was got by misrepresentation."""
    s = await settings_of(db, tenant_id)
    r = s["routes"]
    if not r.get("deemedApproval"):
        return 0
    cutoff = utcnow() - datetime.timedelta(days=int(r["singleWindowDays"]))
    rows = (await db.execute(select(BpmApplication).where(
        BpmApplication.tenant_id == tenant_id, BpmApplication.route == "SINGLE_WINDOW",
        BpmApplication.status.in_(("SCRUTINY", "INSPECTION")), BpmApplication.fee_paid_at <= cutoff))).scalars().all()
    rows = [a for a in rows if not _stopped(a)]  # no permit by lapse of time where the plan allows no building; it stays on the late list
    for a in rows:
        _issue_permit(a, s, await next_number(db, tenant_id, "permit"), DEEMED_BY, tenant_id)
        pending = sum(1 for n in loads(a.nocs_json, []) if not n.get("ref"))
        add_event(a, DEEMED_BY, "DEEMED_APPROVED",
                  f"Not decided within {r['singleWindowDays']} days of payment: approved by law, permit {a.permit_no}. "
                  f"The Commissioner can revoke it within {r.get('deemedRevokeDays', 21)} days if it was got by misrepresentation"
                  + (f". {pending} NOC still to come in before the occupancy certificate" if pending else ""))
    if rows:
        await db.commit()
    return len(rows)


async def planning_changed(db: AsyncSession, tenant_id: str, app_no: str, why: str, changes: List[str], plan: Dict[str, Any]) -> Optional[str]:
    """
    Town Planning's answer about this place is different now (I-29). The application gets the new NOCs and limits and a line in its history; nothing is
    refused here. Returns the project's name, or None once it is decided.
    """
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.app_no == app_no).with_for_update())
    if a is None or a.status not in OPEN:
        return None
    s = await settings_of(db, tenant_id)
    site, rows, doubts = on_plan(s, a, plan)
    a.scrutiny_json = json.dumps([r for r in loads(a.scrutiny_json, []) if not r["code"].startswith(PLAN_ROW)] + rows)
    had = {n["code"]: n for n in loads(a.nocs_json, [])}
    need = nocs_for(s, site, plan)
    a.nocs_json = json.dumps([had.get(n["code"], n) for n in need] + [n for code, n in had.items() if n.get("ref") and all(code != x["code"] for x in need)])
    a.route, _ = _seen_by_officer(a.route, "", doubts or [r["en"] for r in rows])
    add_event(a, "Town Planning", "PLAN_CHANGED", f"Checked again because {why[0].lower() + why[1:]}: " + ". ".join(changes))
    return a.project_name


async def get_app(db: AsyncSession, ctx: Ctx, no: str) -> BpmApplication:
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id, BpmApplication.app_no == no))
    if a is None or (not ctx.staff and a.applicant_username != ctx.username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such application.")
    return a


# ------------------------------------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------------------------------------

@router.get("/setup")
async def setup(ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    s = await settings_of(db, ctx.tenant_id)
    return {"zones": s["zones"], "uses": s["uses"], "routes": s["routes"], "rules": s["rules"], "nocs": s["nocs"], "fees": s["fees"],
            "deviation": s["deviation"], "checklist": s["checklist"], "stages": s["stages"], "validityYears": s["validityYears"], "sources": s.get("sources", []), "staff": ctx.staff}


class ApplyIn(CamelModel):
    project_name: str = Field(min_length=3, max_length=200)
    address: str = Field(min_length=5, max_length=300)
    ward_no: Optional[int] = None
    survey_no: Optional[str] = Field(None, max_length=60)
    lat: Optional[float] = None
    lng: Optional[float] = None
    zone: str
    building_use: str
    plot_sqm: float = Field(gt=0, le=1_000_000)
    road_width_m: float = Field(gt=0, le=200)
    near_water_body: bool = False
    height_m: float = Field(gt=0, le=300)
    floors: int = Field(ge=1, le=120)
    cellars: int = Field(0, ge=0, le=10)
    built_up_sqm: float = Field(gt=0, le=5_000_000)
    ground_cover_sqm: float = Field(gt=0, le=1_000_000)
    setback_front_m: float = Field(ge=0, le=200)
    setback_rear_m: float = Field(ge=0, le=200)
    setback_side_m: float = Field(ge=0, le=200)
    parking_slots: int = Field(0, ge=0, le=100_000)
    applicant_name: str = Field(min_length=2, max_length=150)
    applicant_mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    architect_name: Optional[str] = Field(None, max_length=150)
    architect_licence: Optional[str] = Field(None, max_length=60)
    self_certified: bool = False


def _sane(b: ApplyIn) -> None:
    if b.ground_cover_sqm > b.plot_sqm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The footprint cannot be bigger than the plot.")
    if b.built_up_sqm < b.ground_cover_sqm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The built-up area cannot be smaller than the footprint.")


@router.post("/preview")
async def preview(body: ApplyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """The route, plan check, NOCs, fees and documents the application would get, before it is sent."""
    _sane(body)
    s = await settings_of(db, ctx.tenant_id)
    plan = await plan_at(db, ctx.tenant_id, body.lat, body.lng, use=body.building_use, height_m=body.height_m)
    site, rows, doubts = on_plan(s, body, plan)
    route, why = _seen_by_officer(*route_for(s, body.plot_sqm, body.height_m, body.building_use), doubts)
    checks = plan_check(s, site) + rows
    fee, lines = fees_for(s, route, body)
    return {"route": route, "routeWhy": why, "scrutiny": checks, "scrutinyOk": all(c["ok"] for c in checks), "nocs": nocs_for(s, site, plan), "planning": _plan_view(plan, doubts),
            "fee": fee, "feeLines": lines, "feesAreSample": bool(s["fees"].get("isSample")) and route != "EXEMPT",
            "rulesAreSample": bool(s["rules"].get("isSample")), "checklist": s["checklist"] if route == "SINGLE_WINDOW" else []}


@router.post("/applications")
async def apply(body: ApplyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    _sane(body)
    s = await settings_of(db, ctx.tenant_id)
    plan = await plan_at(db, ctx.tenant_id, body.lat, body.lng, use=body.building_use, height_m=body.height_m)
    site, rows, doubts = on_plan(s, body, plan)
    route, _ = _seen_by_officer(*route_for(s, body.plot_sqm, body.height_m, body.building_use), doubts)
    checks = plan_check(s, site) + rows
    failed = [c["en"] for c in checks if not c["ok"]]
    if failed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The plan breaks these building rules: " + "; ".join(failed) + ". Fix the plan and send it again.")
    if route == "INSTANT" and not body.self_certified:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Instant approval needs the owner's self-certification.")
    fee, lines = fees_for(s, route, body)
    n = await next_number(db, ctx.tenant_id, "application")
    now = utcnow()
    a = BpmApplication(
        tenant_id=ctx.tenant_id, sub_tenant_id=ctx.sub_tenant_id, app_no=f"{ctx.tenant_id}-BPM-{n:07d}", route=route,
        project_name=body.project_name.strip(), address=body.address.strip(), ward_no=body.ward_no, survey_no=(body.survey_no or "").strip() or None,
        lat=body.lat, lng=body.lng, zone=site.zone, building_use=body.building_use, plot_sqm=body.plot_sqm, road_width_m=site.road_width_m,
        near_water_body=1 if site.near_water_body else 0, height_m=body.height_m, floors=body.floors, cellars=body.cellars,
        built_up_sqm=body.built_up_sqm, ground_cover_sqm=body.ground_cover_sqm, setback_front_m=body.setback_front_m,
        setback_rear_m=body.setback_rear_m, setback_side_m=body.setback_side_m, parking_slots=body.parking_slots,
        applicant_name=body.applicant_name.strip(), applicant_mobile=body.applicant_mobile,
        applicant_username=None if ctx.staff else ctx.username, architect_name=(body.architect_name or "").strip() or None,
        architect_licence=(body.architect_licence or "").strip() or None, channel="COUNTER" if ctx.staff else "PORTAL",
        scrutiny_json=json.dumps(checks), nocs_json=json.dumps(nocs_for(s, site, plan)), fee=fee, fee_lines_json=json.dumps(lines),
        status="FEE_DUE", checklist_json="{}", stages_json="[]", events_json="[]", created_at=now, updated_at=now)
    word = {"EXEMPT": "registration only", "INSTANT": "instant approval", "SINGLE_WINDOW": "single window"}[route]
    add_event(a, ctx.name, "RECEIVED", f"Plan check passed all {len(checks)} rules; {word}; fee Rs {fee:,.0f}"
              + (" (self-certified by the owner)" if route == "INSTANT" else ""))
    if doubts:
        add_event(a, "Town Planning", "TO_CONFIRM", "To confirm on site: " + " ".join(doubts))
    db.add(a)
    if plan is not None:
        await remember(db, ctx.tenant_id, "BPM", a.app_no, plan)
    await db.commit()
    return {**describe(a, s, ctx), "planning": _plan_view(plan, doubts)}


@router.get("/place")
async def place(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180), use: Optional[str] = Query(None), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """What Town Planning's map says of a place, with the shapes to draw. `known` is false in a city that has not set it up."""
    plan = await plan_at(db, ctx.tenant_id, lat, lng, use=use, shapes=True)
    return {"known": plan is not None, "plan": plan}


@router.post("/applications/{no}/pay")
async def pay(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a = await get_app(db, ctx, no)
    s = await settings_of(db, ctx.tenant_id)
    ref = "SIM-PG-" + secrets.token_hex(4).upper()  # stand-in gateway: no money moves
    if a.status == "FEE_DUE" and _stopped(a):
        raise HTTPException(status.HTTP_409_CONFLICT, "The city's plan changed after this was sent and no longer allows building here. Ask the town planning office before paying.")
    if a.status == "FEE_DUE":
        a.fee_paid_at, a.fee_ref = utcnow(), ref
        add_event(a, ctx.name, "FEE_PAID", f"Fee of Rs {a.fee:,.0f} paid ({ref})")
        if a.route in ("EXEMPT", "INSTANT"):
            _issue_permit(a, s, await next_number(db, ctx.tenant_id, "permit"), "TS-bPASS (automatic)", ctx.tenant_id)
            word = "Registered" if a.route == "EXEMPT" else "Approved instantly on self-certification"
            add_event(a, "TS-bPASS (automatic)", "APPROVED", f"{word}; permit {a.permit_no}, valid until {a.valid_until:%d %b %Y}")
        else:
            a.status = "SCRUTINY"
    elif a.penalty > 0 and not a.penalty_paid_at:
        a.penalty_paid_at = utcnow()
        add_event(a, ctx.name, "PENALTY_PAID", f"Compounding penalty of Rs {a.penalty:,.0f} paid ({ref})")
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to pay on this application.")
    await db.commit()
    return describe(a, s, ctx)


@router.get("/applications")
async def list_applications(
    search: Optional[str] = Query(None), status_: Optional[str] = Query(None, alias="status"), route: Optional[str] = Query(None),
    view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
    ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db),
):
    q = select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id)
    if not ctx.staff:
        q = q.where(BpmApplication.applicant_username == ctx.username)
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(BpmApplication.app_no.ilike(like), BpmApplication.project_name.ilike(like), BpmApplication.address.ilike(like),
                        BpmApplication.applicant_name.ilike(like), BpmApplication.permit_no.ilike(like), BpmApplication.survey_no.ilike(like)))
    if status_:
        q = q.where(BpmApplication.status == status_)
    if route:
        q = q.where(BpmApplication.route == route)
    s = await settings_of(db, ctx.tenant_id)
    if view == "due":
        # single-window applications in their last week before deemed approval
        limit_days = s["routes"]["singleWindowDays"]
        q = q.where(BpmApplication.route == "SINGLE_WINDOW", BpmApplication.status.in_(("SCRUTINY", "INSPECTION")),
                    BpmApplication.fee_paid_at <= utcnow() - datetime.timedelta(days=limit_days - 7))
    elif view == "deemed":
        q = q.where(BpmApplication.approved_by_name == DEEMED_BY)
    elif view == "postcheck":
        q = q.where(BpmApplication.route == "INSTANT", BpmApplication.status.in_(("APPROVED", "CONSTRUCTION")),
                    ~BpmApplication.events_json.contains('"POST_CHECKED"'))
    elif view == "construction":
        q = q.where(BpmApplication.status.in_(("APPROVED", "CONSTRUCTION")))
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(BpmApplication.created_at.desc()).offset(skip).limit(limit))).scalars().all()
    return {"items": [describe(a, s, ctx) for a in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/applications/{no}")
async def get_application(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    a, s = await get_app(db, ctx, no), await settings_of(db, ctx.tenant_id)
    plan = await remembered(db, ctx.tenant_id, "BPM", a.app_no)
    return {**describe(a, s, ctx), "planning": _plan_view(plan, on_plan(s, a, plan)[2])}


class ActionIn(CamelModel):
    action: str  # SCHEDULE, INSPECT, NOC, APPROVE, REJECT, COMMENCE, STAGE, OC, POSTCHECK, REVOKE
    inspection_at: Optional[datetime.datetime] = None
    checklist: Optional[Dict[str, bool]] = None
    noc_code: Optional[str] = None
    noc_ref: Optional[str] = Field(None, max_length=80)
    measured_sqm: Optional[float] = Field(None, gt=0)
    remark: Optional[str] = Field(None, max_length=2000)


@router.post("/applications/{no}/actions")
async def act(no: str, body: ActionIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a = await get_app(db, ctx, no)
    s = await settings_of(db, ctx.tenant_id)
    can = describe(a, s, ctx)["can"]
    if body.action != "COMMENCE":
        need_staff(ctx)
    remark, for_tax = (body.remark or "").strip(), None
    now = utcnow()
    if body.action == "SCHEDULE":
        if not can["schedule"] or not body.inspection_at:
            raise HTTPException(status.HTTP_409_CONFLICT, "A site inspection cannot be set now.")
        a.inspection_at = body.inspection_at.replace(tzinfo=None)
        a.inspector_username, a.inspector_name, a.status = ctx.username, ctx.name, "INSPECTION"
        add_event(a, ctx.name, "INSPECTION_SET", f"Site inspection on {a.inspection_at:%d %b %Y}" + (f". {remark}" if remark else ""))
    elif body.action == "INSPECT":
        if not can["inspect"] or body.checklist is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "The inspection cannot be recorded now.")
        codes = {c["code"] for c in s["checklist"]}
        a.checklist_json = json.dumps({k: bool(v) for k, v in body.checklist.items() if k in codes})
        missing = [c["en"] for c in s["checklist"] if not body.checklist.get(c["code"])]
        a.inspected_at, a.inspection_remark = now, remark or None
        add_event(a, ctx.name, "INSPECTED", "Site and documents in order" if not missing else f"{len(missing)} not in order: " + "; ".join(missing))
    elif body.action == "NOC":
        nocs = loads(a.nocs_json, [])
        hit = next((n for n in nocs if n["code"] == body.noc_code and not n.get("ref")), None)
        ref = (body.noc_ref or "").strip()
        if not can["noc"] or hit is None or not ref:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reference number of the NOC.")
        hit["ref"], hit["at"] = ref, iso(now)
        a.nocs_json = json.dumps(nocs)
        add_event(a, ctx.name, "NOC_RECEIVED", f"{hit['en']} received ({ref})")
    elif body.action == "APPROVE":
        if _stopped(a):
            raise HTTPException(status.HTTP_409_CONFLICT, "Town Planning allows no building here. " + "; ".join(_stopped(a)) + ". Reject it, or have the map corrected first.")
        if not can["approve"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "The site, documents and every NOC must be in order before approval.")
        _issue_permit(a, s, await next_number(db, ctx.tenant_id, "permit"), ctx.name, ctx.tenant_id)
        a.decision_remark = remark or None
        add_event(a, ctx.name, "APPROVED", f"Building permit {a.permit_no} issued, valid until {a.valid_until:%d %b %Y}")
    elif body.action == "REJECT":
        if not can["reject"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for rejecting.")
        a.status, a.decision_remark = "REJECTED", remark
        add_event(a, ctx.name, "REJECTED", remark)
    elif body.action == "COMMENCE":
        if not can["commence"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Work can be started only on an approved permit.")
        a.commenced_at, a.status = now, "CONSTRUCTION"
        add_event(a, ctx.name, "COMMENCED", "Work commencement notice given" + (f". {remark}" if remark else ""))
    elif body.action == "STAGE":
        stage = describe(a, s, ctx)["nextStage"]
        if not can["stage"] or stage is None or not body.measured_sqm:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the area measured on site.")
        approved = a.ground_cover_sqm if stage["measures"] == "groundCover" else a.built_up_sqm
        dev_pct = round((body.measured_sqm - approved) / approved * 100, 1)
        tol = float(s["deviation"]["tolerancePct"])
        ok = dev_pct <= tol
        stages = loads(a.stages_json, [])
        entry = {"stage": stage["code"], "en": stage["en"], "at": iso(now), "by": ctx.name, "approvedSqm": approved,
                 "measuredSqm": body.measured_sqm, "deviationPct": dev_pct, "ok": ok, "remark": remark or None, "penalty": 0}
        if not ok:
            extra = body.measured_sqm - approved * (1 + tol / 100)
            entry["penalty"] = round(max(0.0, extra) * float(s["deviation"]["compoundingPerSqm"]))
            a.penalty = (a.penalty or 0) + entry["penalty"]
            a.penalty_paid_at = None
        stages.append(entry)
        a.stages_json = json.dumps(stages)
        add_event(a, ctx.name, "STAGE_CHECKED", f"{stage['en']}: " + (f"within the plan ({dev_pct:+g}%)" if ok else
                  f"{dev_pct:+g}% over the plan, beyond the {tol:g}% allowed; compounding penalty Rs {entry['penalty']:,.0f}"))
    elif body.action == "OC":
        from app.api.v1.tpl.tdr import rights_waiting
        if not can["oc"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Every stage must be checked, the penalty paid and every NOC in before the occupancy certificate.")
        rights = await rights_waiting(db, ctx.tenant_id, a.app_no)
        if rights:
            raise HTTPException(status.HTTP_409_CONFLICT, rights)
        n = await next_number(db, ctx.tenant_id, "oc")
        a.oc_no, a.oc_issued_at, a.status = f"{ctx.tenant_id}/OC/{now:%Y}/{n:05d}", now, "OC_ISSUED"
        add_event(a, ctx.name, "OC_ISSUED", f"Occupancy certificate {a.oc_no} issued")
        for_tax = (await receive_certificate(db, a)).id  # Property Tax starts the first assessment from it (SRS PTX-FR-002)
    elif body.action == "POSTCHECK":
        if not can["postcheck"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "This permit has no self-certification to verify.")
        add_event(a, ctx.name, "POST_CHECKED", "Self-certified plan verified on site: it matches" + (f". {remark}" if remark else ""))
    elif body.action == "REVOKE":
        if not can["revoke"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for revoking the permit.")
        a.status, a.decision_remark = "REVOKED", remark
        add_event(a, ctx.name, "REVOKED", remark)
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown action.")
    await db.commit()
    result = describe(a, s, ctx)
    if for_tax:
        await open_by_link(db, ctx.tenant_id, ctx.sub_tenant_id, for_tax)
    return result


@router.get("/dashboard")
async def dashboard(ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    s = await settings_of(db, ctx.tenant_id)
    rows = (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id))).scalars().all()
    now = utcnow()
    by_status = Counter(a.status for a in rows)
    limit_days = s["routes"]["singleWindowDays"]
    due = sorted([a for a in rows if a.route == "SINGLE_WINDOW" and a.status in ("SCRUTINY", "INSPECTION") and a.fee_paid_at
                  and (now - a.fee_paid_at).days >= limit_days - 7], key=lambda a: a.fee_paid_at)
    deemed = [a for a in rows if a.approved_by_name == DEEMED_BY]
    post_checks = [a for a in rows if a.route == "INSTANT" and a.status in ("APPROVED", "CONSTRUCTION") and '"POST_CHECKED"' not in (a.events_json or "")]
    approved = [a for a in rows if a.approved_at]
    sw_days = [(a.approved_at - a.fee_paid_at).total_seconds() / 86400 for a in approved if a.route == "SINGLE_WINDOW" and a.fee_paid_at]
    months = []
    for i in range(5, -1, -1):
        y, m = now.year, now.month - i
        while m <= 0:
            m, y = m + 12, y - 1
        months.append({"month": f"{y}-{m:02d}", "received": sum(1 for a in rows if a.created_at.year == y and a.created_at.month == m),
                       "approved": sum(1 for a in approved if a.approved_at.year == y and a.approved_at.month == m)})
    noc_names = {n["code"]: n["en"] for n in s["nocs"]}
    pending_nocs = Counter(n["code"] for a in rows if a.status not in ("REJECTED", "REVOKED") for n in loads(a.nocs_json, []) if not n.get("ref"))
    deviations = [a for a in rows if any(not x["ok"] for x in loads(a.stages_json, []))]
    return {
        "figures": {
            "total": len(rows), "inProgress": sum(by_status[k] for k in OPEN), "inspections": by_status["INSPECTION"],
            "construction": by_status["APPROVED"] + by_status["CONSTRUCTION"], "ocIssued": by_status["OC_ISSUED"], "due": len(due),
            "deemed": len(deemed), "postChecks": len(post_checks),
            "feesCollected": sum(a.fee for a in rows if a.fee_paid_at) + sum(a.penalty for a in rows if a.penalty_paid_at),
            "penaltiesDue": sum(a.penalty for a in rows if a.penalty and not a.penalty_paid_at),
            "avgDaysSingleWindow": round(sum(sw_days) / len(sw_days), 1) if sw_days else None, "singleWindowDays": limit_days,
        },
        "pipeline": [{"status": k, "count": by_status[k]} for k in ("FEE_DUE", "SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION", "OC_ISSUED")],
        "routes": [{"route": r, "count": sum(1 for a in rows if a.route == r)} for r in ("EXEMPT", "INSTANT", "SINGLE_WINDOW")],
        "nocs": [{"code": k, "en": noc_names.get(k, k), "count": v} for k, v in pending_nocs.most_common()],
        "months": months,
        "due": [describe(a, s) for a in due[:5]],
        "deemedList": [describe(a, s) for a in sorted(deemed, key=lambda a: a.approved_at, reverse=True)[:5]],
        "upcoming": [describe(a, s) for a in sorted([a for a in rows if a.status == "INSPECTION" and not a.inspected_at and a.inspection_at],
                                                     key=lambda a: a.inspection_at)[:5]],
        "deviations": [describe(a, s) for a in deviations[:5]],
        "map": [{"appNo": a.app_no, "name": a.project_name, "lat": a.lat, "lng": a.lng, "route": a.route, "status": a.status}
                for a in rows if a.lat and a.lng],
    }


@router.get("/verify/{code}")
async def verify(code: str, db: AsyncSession = Depends(get_read_db)):
    """What the QR on a permit opens: anyone can check a building permit is genuine. No sign-in."""
    a = await db.scalar(select(BpmApplication).where(BpmApplication.verify_code == code.strip().upper()))
    if a is None or not a.permit_no:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No building permit has this code.")
    return {"permitNo": a.permit_no, "projectName": a.project_name, "address": a.address, "floors": a.floors, "heightM": a.height_m,
            "builtUpSqm": a.built_up_sqm, "status": a.status, "approvedAt": iso(a.approved_at), "validUntil": iso(a.valid_until),
            "ocNo": a.oc_no, "valid": a.status in ("APPROVED", "CONSTRUCTION", "OC_ISSUED")}
