"""
What the city asks about the land, the people, the site and the green side of a building (SRS BPM-FR-004, 007, 008, 012, 014, 017, 020, 022, 024): the rules
as data, and what is worked out from them. Nothing here reads the database; the steps are in people.py, visits.py, changes.py, rain.py and trees.py.

An application from before these came in carries no BpmDetail: it is shown as it was and nothing new holds it up.
"""
import datetime
import hashlib
import math
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from app.core.module_kit import counted, local_day, today, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import document_code

from .more import More, loads

SITE_SETTINGS: Dict[str, Any] = {
    # who may be how far from the plot, and by when. A visit recorded from farther away needs a reason, and then the Commissioner approves
    "visits": {"isSample": True, "radiusM": 100, "gpsSlackM": 50, "siteDays": 7, "stageDays": 7, "certificateRoutes": ["SINGLE_WINDOW"],
               "risk": {"heightFromM": 15, "builtUpFromSqm": 2000, "byLotPct": 20}},
    "undertakings": [
        {"code": "TITLE", "en": "The land is mine, and nobody disputes it"},
        {"code": "TRUTH", "en": "Everything in this application is true. If it is not, the permit can be cancelled"},
        {"code": "PLAN", "en": "I will build only what the plan shows"},
        {"code": "SAFETY", "en": "I will keep the workers, the neighbours and the road safe while I build"},
    ],
    # Real Estate (Regulation and Development) Act, 2016, section 3(2)(a)
    "rera": {"plotAboveSqm": 500, "homesAbove": 8, "uses": ["APARTMENT", "MIXED", "COMMERCIAL"], "authority": "Telangana RERA"},
    "changes": {
        "isSample": True, "days": 15, "reviseFlat": 1000, "transferFlat": 2000,
        "extend": {"years": 1, "times": 2, "openDaysBefore": 180, "lateDays": 90, "pctOfPermitFee": 25},
        "transferPapers": [{"code": "DEED", "en": "Registered deed in the new owner's name"}, {"code": "CONSENT", "en": "Consent of the present owner"}],
    },
    "green": {
        "isSample": True, "maxRebatePct": 15, "maxFloorAreaPct": 10,
        "features": [
            {"code": "SOLAR", "en": "Solar panels on the roof", "rebatePct": 5, "floorAreaPct": 3},
            {"code": "EV", "en": "Parking ready for electric vehicles", "rebatePct": 5, "floorAreaPct": 3},
            {"code": "SORT", "en": "Separate space for wet, dry and hazardous waste", "rebatePct": 2.5, "floorAreaPct": 2},
            {"code": "REUSE", "en": "Used water cleaned and used again", "rebatePct": 5, "floorAreaPct": 3},
        ],
    },
    "rain": {
        "isSample": True, "aboveBuiltUpSqm": 200, "designRainMm": 30, "runoff": 0.85, "yearRainMm": 990, "capturedShare": 0.8, "inspectDays": 7, "validYears": 5,
        "seasonFrom": "04-01",
        # how much of a structure's volume holds water: a pit or a shaft is filled with gravel and sand
        "kinds": [{"code": "PIT", "en": "Recharge pit", "holds": 0.5}, {"code": "SHAFT", "en": "Recharge shaft", "holds": 0.5, "round": True}, {"code": "TANK", "en": "Storage tank", "holds": 1}],
    },
    "trees": {"isSample": True, "plantPerFelled": 3, "plantPerMoved": 1, "depositPerFelled": 5000, "depositPerMoved": 2500, "leaveDays": 90},
    "groundWater": {"isSample": True, "aboveM3Day": 20},
    "waste": {"isSample": True, "aboveBuiltUpSqm": 2000, "newTonnesPerSqm": 0.05, "demolishTonnesPerSqm": 0.4},
}

# what a drawing has to show and on which layers, and what only a drawing can be checked for (SRS BPM-FR-005). Every number is a sample
SITE_SETTINGS["drawing"] = {
    "isSample": True, "floorHeightM": 3,
    "layers": [
        {"code": "PLOT", "name": "PLOT", "en": "The boundary of the plot, one closed line", "need": True},
        {"code": "ROAD", "name": "ROAD", "en": "The near edge of each road the plot stands on, a line", "need": True},
        {"code": "BUILDING", "name": "BUILDING", "en": "The outer walls on the ground, a closed line", "need": True},
        {"code": "FLOOR", "name": "FLOOR", "en": "The outer walls of each floor: FLOOR_0, FLOOR_1, or FLOOR_2_TO_5 for equal floors", "need": True},
        {"code": "HEIGHT", "name": "HEIGHT", "en": "A straight line as tall as the building", "need": True},
        {"code": "CELLAR", "name": "CELLAR", "en": "Each cellar: CELLAR_1, CELLAR_2"},
        {"code": "PARKING", "name": "PARKING", "en": "Each parking space, a closed line"},
        {"code": "EV", "name": "EV", "en": "The parking spaces with a charging point, drawn again here"},
        {"code": "STAIR", "name": "STAIR", "en": "A line across each staircase, as wide as its steps"},
        {"code": "EXIT", "name": "EXIT", "en": "A line across each way out on the ground floor"},
        {"code": "RAIN", "name": "RAINWATER", "en": "Each rainwater pit or tank, a closed line"},
        {"code": "SOLAR", "name": "SOLAR", "en": "The solar panels on the roof, closed lines"},
    ],
    "rules": {
        "baySqm": 11.5,
        # from this height up: how many, and how wide each. The first row that names the use, or names none, applies
        "stairs": [{"fromHeightM": 0, "least": 1, "widthM": 0.9}, {"fromHeightM": 10, "least": 1, "widthM": 1.2}, {"fromHeightM": 15, "least": 2, "widthM": 1.5}],
        "exits": [{"fromHeightM": 0, "least": 1, "widthM": 0.9}, {"fromHeightM": 15, "least": 2, "widthM": 1.5}],
        "solar": {"uses": ["APARTMENT", "COMMERCIAL", "MIXED", "INSTITUTIONAL", "ASSEMBLY", "INDUSTRIAL"], "fromBuiltUpSqm": 1000, "roofPct": 20},
        "ev": {"fromSlots": 10, "pct": 20},
    },
}
# how sure a survey from above is of a wall and of a height, unless the surveyor says so themself (SRS BPM-FR-013)
SITE_SETTINGS["survey"] = {"isSample": True, "DRONE": {"accuracyM": 0.1, "heightAccuracyM": 0.3}, "SATELLITE": {"accuracyM": 0.7, "heightAccuracyM": 2}, "GROUND": {"accuracyM": 0.05, "heightAccuracyM": 0.1}, "leastSqm": 10, "nearM": 25}

SITE_SOURCES: List[Dict[str, Any]] = [
    {"code": "VISITS", "en": "Site visits", "value": "The officer stands within 100 m of the plot and takes photos, within 7 days; 7 days again for each stage", "status": "sample",
     "source": "The distance and the days are the city's to set", "url": ""},
    {"code": "RERA", "en": "RERA registration", "value": "Buildings for sale on more than 500 sq m of land or with more than 8 homes", "status": "official",
     "source": "Real Estate (Regulation and Development) Act, 2016, section 3", "url": "https://www.indiacode.nic.in"},
    {"code": "CHANGES", "en": "Changes to a permit", "value": "Decided within 15 days; two extensions of a year each", "status": "sample", "source": "Fees and limits until the city enters its own", "url": ""},
    {"code": "RAINWATER", "en": "Rainwater harvesting", "value": "Buildings of more than 200 sq m built up", "status": "reported",
     "source": "Telangana Groundwater Rules, 2023, rule 16. The rainfall and the sizes here are samples", "url": ""},
    {"code": "GREEN", "en": "Green buildings", "value": "A rebate on the permit fee, or extra floor area", "status": "sample", "source": "The shares are the city's to set", "url": ""},
    {"code": "TREES", "en": "Trees", "value": "Leave to fell or move a tree, new trees planted, and a deposit until they grow", "status": "reported",
     "source": "Telangana WALTA Act, 2002. The numbers and deposits here are samples", "url": ""},
    {"code": "GROUNDWATER", "en": "Groundwater NOC", "value": "More than 20 cubic metres drawn a day", "status": "sample", "source": "Central Ground Water Authority guidelines, simplified", "url": ""},
    {"code": "DRAWING", "en": "Checks on a drawing", "value": "Parking space size, staircases, fire exits, rainwater, solar panels and charging points", "status": "sample",
     "source": "National Building Code 2016 and state orders, simplified; the city enters its own", "url": ""},
    {"code": "SURVEY", "en": "Surveys from above", "value": "A wall may be 0.1 m out in a drone survey and 0.7 m in a satellite picture before anything counts as a difference", "status": "sample",
     "source": "The surveyor's own accuracy is used where it is given", "url": ""},
    {"code": "WASTE", "en": "Building waste plan", "value": "Buildings of 2,000 sq m or more", "status": "sample", "source": "Construction and Demolition Waste Management Rules, 2016. The size here is a sample", "url": ""},
]

PROFESSIONS = {"ARCHITECT": "Architect", "ENGINEER": "Engineer", "STRUCTURAL": "Structural engineer", "SURVEYOR": "Surveyor", "PLANNER": "Town planner", "INSPECTOR": "Inspection agency"}
STAGE_COMMENCE = "COMMENCE"


def _iso(d: Optional[datetime.datetime]) -> Optional[str]:
    return d.isoformat() + "Z" if d else None


def with_detail(a: Any, x: More, **new: Any) -> Any:
    """The application's plan with what the first form also asked, as the rules want to see it. `new`: figures that would change."""
    d = x.detail
    return SimpleNamespace(**{**{c.name: getattr(a, c.name) for c in a.__table__.columns}, "green": loads(d.green_json, None) if d is not None else None, "ground_water_m3": d.ground_water_m3 if d is not None else None,
                              "approved_layout": all(f.get("code") != "OPEN_SPACE" for f in loads(a.fee_lines_json, [])), **new})


def name_of(rows: List[Dict[str, Any]], code: str) -> str:
    return next((r["en"] for r in rows if r["code"] == code), code)


# ------------------------------------------------------------------------------------------------
# Rainwater
# ------------------------------------------------------------------------------------------------

def rain_needed(s: Dict[str, Any], built_up_sqm: float, drawn_m3: Optional[float] = None) -> bool:
    """A large building, and any that draws enough groundwater to need the department's NOC, puts rain back into the ground."""
    return built_up_sqm > float(s["rain"]["aboveBuiltUpSqm"]) or (drawn_m3 or 0) > float(s["groundWater"]["aboveM3Day"])


def rain_need_m3(s: Dict[str, Any], roof_sqm: float) -> float:
    """The rain of one hard shower on the roof, less what is lost on the way."""
    r = s["rain"]
    return round(roof_sqm * float(r["designRainMm"]) / 1000 * float(r["runoff"]), 1)


def rain_recharge_m3(s: Dict[str, Any], roof_sqm: float) -> float:
    r = s["rain"]
    return round(roof_sqm * float(r["yearRainMm"]) / 1000 * float(r["runoff"]) * float(r["capturedShare"]), 1)


def rain_holds_m3(s: Dict[str, Any], parts: List[Dict[str, Any]]) -> float:
    kinds, total = {k["code"]: k for k in s["rain"]["kinds"]}, 0.0
    for p in parts:
        k = kinds.get(p["kind"])
        if k is None:
            continue
        base = math.pi * (p["acrossM"] / 2) ** 2 if k.get("round") else p["acrossM"] * (p.get("wideM") or p["acrossM"])
        total += base * p["deepM"] * p["count"] * float(k["holds"])
    return round(total, 1)


def rain_short(a: Any, s: Dict[str, Any], x: More) -> Optional[str]:
    """What is wrong with the design, in words. None when none is needed or the design is enough."""
    if x.detail is None or not rain_needed(s, a.built_up_sqm, x.detail.ground_water_m3):
        return None
    if x.rain is None:
        return "The rainwater design has to be sent"
    need = rain_need_m3(s, a.ground_cover_sqm)
    return f"The rainwater design holds {x.rain.holds_m3:g} cubic metres and this roof needs {need:g}" if x.rain.holds_m3 + 0.05 < need and x.rain.state != "CERTIFIED" else None


def rain_view(r: Any, s: Dict[str, Any], staff: bool = True) -> Dict[str, Any]:
    now, day = utcnow(), today()
    kinds, season = s["rain"]["kinds"], season_start(s, day)
    parts = [{**p, "en": name_of(kinds, p["kind"])} for p in loads(r.parts_json, [])]
    out = {"rainNo": r.rain_no, "appNo": r.app_no, "upin": r.upin, "ownerName": r.owner_name, "address": r.address, "wardNo": r.ward_no, "lat": r.lat, "lng": r.lng, "roofSqm": r.roof_sqm, "needM3": r.need_m3, "holdsM3": r.holds_m3,
           "rechargeM3": r.recharge_m3, "parts": parts, "firstFlush": r.first_flush, "engineerName": r.engineer_name, "engineerLicence": r.engineer_licence, "state": r.state, "askedAt": _iso(r.asked_at), "dueAt": _iso(r.due_at),
           "late": r.state == "ASKED" and r.due_at is not None and r.due_at < now, "daysLeft": (r.due_at - now).days if r.state == "ASKED" and r.due_at else None, "inspectedAt": _iso(r.inspected_at), "inspectedBy": r.inspected_by, "awayM": r.away_m, "photos": loads(r.photos_json, []),
           "built": [{**p, "en": name_of(kinds, p["kind"])} for p in loads(r.built_json, None) or []], "remark": r.remark, "certificateNo": r.certificate_no, "verifyCode": r.verify_code,
           "seal": document_code("RAINWATER", r.certificate_no, f"{r.holds_m3:g}|{r.valid_to}") if r.certificate_no else None, "issuedAt": _iso(r.issued_at), "validTo": r.valid_to, "seasonOn": r.season_on,
           "checkDue": r.state == "CERTIFIED" and (r.season_on or local_day(r.issued_at)) < season, "ranOut": r.state == "CERTIFIED" and r.valid_to is not None and r.valid_to < day}
    if staff:
        out.update(ownerMobile=r.owner_mobile, taxTold=r.tax_told, taxNote=r.tax_note)
    return out


def season_start(s: Dict[str, Any], day: datetime.date) -> datetime.date:
    """The day this year's check before the monsoon begins; last year's until then."""
    month, date = (int(v) for v in s["rain"]["seasonFrom"].split("-"))
    start = datetime.date(day.year, month, date)
    return start if day >= start else datetime.date(day.year - 1, month, date)


# ------------------------------------------------------------------------------------------------
# Green features
# ------------------------------------------------------------------------------------------------

def green_share(s: Dict[str, Any], green: Optional[Dict[str, Any]], way: str) -> float:
    """The percent a building gets for the features it promises, in the way it asked for: REBATE or FLOOR_AREA."""
    if not green or green.get("way") != way:
        return 0.0
    g, key, most = s["green"], *(("rebatePct", "maxRebatePct") if way == "REBATE" else ("floorAreaPct", "maxFloorAreaPct"))
    return min(sum(float(f[key]) for f in g["features"] if f["code"] in green["features"]), float(g[most]))


def green_checks(s: Dict[str, Any], x: More) -> List[Dict[str, Any]]:
    """What was promised for a rebate or more floor area is looked at with the finished building."""
    green = loads(x.detail.green_json, None) if x.detail is not None else None
    return [{"code": f"GREEN_{f['code']}", "en": f"{f['en']}, as promised"} for f in s["green"]["features"] if green and f["code"] in green["features"] and f["code"] not in green.get("dropped", [])]


def green_owed(x: More) -> Decimal:
    green = loads(x.detail.green_json, None) if x.detail is not None else None
    return money(green.get("back", 0)) if green and not green.get("backPaid") else Decimal("0.00")


# ------------------------------------------------------------------------------------------------
# Building waste, RERA, risk
# ------------------------------------------------------------------------------------------------

def waste_needed(s: Dict[str, Any], built_up_sqm: float) -> bool:
    return built_up_sqm >= float(s["waste"]["aboveBuiltUpSqm"])


def waste_tonnes(s: Dict[str, Any], built_up_sqm: float, demolish_sqm: float) -> float:
    w = s["waste"]
    return round(built_up_sqm * float(w["newTonnesPerSqm"]) + demolish_sqm * float(w["demolishTonnesPerSqm"]), 1)


def rera_why(s: Dict[str, Any], use: str, plot_sqm: float, homes: Optional[int], for_sale: bool) -> Optional[str]:
    """Why a project has to register with RERA before it sells. None when it need not."""
    r = s["rera"]
    if not for_sale or use not in r["uses"]:
        return None
    why = [f"{plot_sqm:g} sq m of land, more than {r['plotAboveSqm']}"] if plot_sqm > r["plotAboveSqm"] else []
    why += [f"{homes} homes, more than {r['homesAbove']}"] if (homes or 0) > r["homesAbove"] else []
    return " and ".join(why) or None


def risk_of(s: Dict[str, Any], a: Any, stage: str, measured: float, approved: float) -> List[str]:
    """Why someone from the city has to look at this stage. Empty: the professional's certificate is enough."""
    r, why = s["visits"]["risk"], []
    if a.height_m >= float(r["heightFromM"]):
        why.append(f"{r['heightFromM']} m or taller")
    if a.built_up_sqm >= float(r["builtUpFromSqm"]):
        why.append(f"{r['builtUpFromSqm']:,} sq m or more")
    if any(not y["ok"] for y in loads(a.stages_json, [])):
        why.append("built more than the plan before")
    if measured > approved * (1 + float(s["deviation"]["tolerancePct"]) / 100):
        why.append("the certificate itself shows more than the plan")
    if not why and int(hashlib.sha256(f"{a.app_no}|{stage}".encode()).hexdigest(), 16) % 100 < float(r["byLotPct"]):
        why.append("picked by lot")
    return why


# ------------------------------------------------------------------------------------------------
# What still holds an application up
# ------------------------------------------------------------------------------------------------

def unsigned(x: More) -> bool:
    return x.detail is not None and x.detail.signed_at is None


def far_visit(x: More) -> Optional[Any]:
    """The latest site visit, when it was not made at the plot."""
    v = next((v for v in reversed(x.visits) if v.purpose == "SITE"), None)
    return v if v is not None and loads(v.facts_json, {}).get("far") else None


def tree_case(x: More) -> Optional[Any]:
    return x.trees[-1] if x.trees else None


def approve_waits(a: Any, s: Dict[str, Any], x: More) -> List[str]:
    out = ["The owner has to sign the undertakings"] if unsigned(x) else []
    if x.detail is None:
        return out
    out += [f["text"] for f in loads(x.detail.facts_json, []) if f["state"] == "NO"]
    seen = next((loads(v.facts_json, {}) for v in reversed(x.visits) if v.purpose == "SITE"), {})
    if seen.get("breaks"):
        out.append(f"With the road measured at {seen['roadWidthM']:g} m, the plan breaks: {', '.join(seen['breaks'])}")
    out += [t for t in (rain_short(a, s, x),) if t]
    if waste_needed(s, a.built_up_sqm) and not x.detail.waste_json:
        out.append("The building waste plan has to be sent")
    return out


def start_waits(a: Any, s: Dict[str, Any], x: More) -> List[str]:
    """Before work begins on an approved permit."""
    if a.status != "APPROVED":
        return []
    out = [f"The permit ran out on {a.valid_until:%d %b %Y}. Ask for more time first"] if a.valid_until and a.valid_until < utcnow() else []
    if x.detail is None:
        return out
    out += ["The new owner has to sign the undertakings"] if unsigned(x) else []
    out += [t for t in (rain_short(a, s, x),) if t]
    if waste_needed(s, a.built_up_sqm) and not x.detail.waste_json:
        out.append("The building waste plan has to be sent")
    case, seen = tree_case(x), max((int(loads(v.facts_json, {}).get("trees") or 0) for v in x.visits if v.purpose == "SITE"), default=0)
    if case is None and seen:
        out.append(f"The {counted(seen, 'tree')} on the plot {'has' if seen == 1 else 'have'} to be listed")
    elif case is not None and case.state in ("ASKED", "DEPOSIT"):
        out.append("The office has to answer about the trees" if case.state == "ASKED" else "The deposit for the trees has to be paid")
    return out


def finish_waits(a: Any, s: Dict[str, Any], x: More) -> List[str]:
    """Before the occupancy certificate."""
    if x.detail is None:
        return []
    out = ["The new owner has to sign the undertakings"] if unsigned(x) else []
    if x.notice is not None and x.notice.kind == "FULL":
        if rain_needed(s, a.built_up_sqm, x.detail.ground_water_m3) and (x.rain is None or x.rain.state != "CERTIFIED"):
            out.append("The rainwater structure has to get its certificate")
        case = tree_case(x)
        if case is not None and case.state == "GIVEN":
            out.append(f"{counted(case.to_plant, 'new tree')} {'has' if case.to_plant == 1 else 'have'} to be planted")
    if green_owed(x) > 0:
        out.append("The rebate for a green feature that was not built has to be paid back")
    if any(c.state in ("FEE_DUE", "OFFICE") and c.kind == "REVISE" for c in x.changes):
        out.append("The revised plan has to be decided first")
    return out


# ------------------------------------------------------------------------------------------------
# As JSON
# ------------------------------------------------------------------------------------------------

def visit_view(v: Any) -> Dict[str, Any]:
    return {"id": v.id, "purpose": v.purpose, "ref": v.ref, "party": v.party, "person": v.person, "lat": v.lat, "lng": v.lng, "awayM": v.away_m, "facts": loads(v.facts_json, {}), "photos": loads(v.photos_json, []), "at": _iso(v.at)}


def notice_view(n: Any, s: Dict[str, Any]) -> Dict[str, Any]:
    now = utcnow()
    return {"id": n.id, "stage": n.stage, "en": "Start of work" if n.stage == STAGE_COMMENCE else name_of(s["stages"], n.stage), "measuredSqm": n.measured_sqm, "licenceNo": n.licence_no, "signedBy": n.signed_by, "givenAt": _iso(n.given_at),
            "dueAt": _iso(n.due_at), "late": n.state == "WAITING" and n.due_at < now, "daysLeft": (n.due_at - now).days if n.state == "WAITING" else None, "risk": n.risk, "why": n.why, "thirdParty": n.third_party,
            "thirdName": n.third_name, "state": n.state, "doneAt": _iso(n.done_at), "doneBy": n.done_by, "certificateNo": n.certificate_no}


def change_view(c: Any, x: More) -> Dict[str, Any]:
    now, asked = utcnow(), {r.id: r for r in x.requests}
    nocs = []
    for n in loads(c.nocs_json, []):
        r = asked.get(n.get("id"))
        nocs.append({"code": n["code"], "en": n["en"], "why": n["why"], **({"state": r.state, "ref": r.ref, "dueAt": _iso(r.due_at), "linkNo": r.link_no} if r is not None else {"state": "NOT_ASKED"})})
    return {"changeNo": c.change_no, "kind": c.kind, "state": c.state, "wants": loads(c.wants_json, {}), "before": loads(c.before_json, {}), "checks": loads(c.checks_json, []), "nocs": nocs, "papers": loads(c.papers_json, []),
            "feeLines": loads(c.fee_json, []), "fee": c.fee, "askedAt": _iso(c.asked_at), "paidAt": _iso(c.paid_at), "receiptNo": c.receipt_no, "dueAt": _iso(c.due_at), "late": c.state == "OFFICE" and c.due_at is not None and c.due_at < now,
            "daysLeft": (c.due_at - now).days if c.state == "OFFICE" and c.due_at else None, "decidedBy": c.decided_by, "decidedAt": _iso(c.decided_at), "remark": c.remark}


def tree_view(t: Any) -> Dict[str, Any]:
    return {"caseNo": t.case_no, "state": t.state, "trees": loads(t.trees_json, []), "reason": t.reason, "photos": loads(t.photos_json, []), "toPlant": t.to_plant, "deposit": t.deposit, "askedAt": _iso(t.asked_at), "decidedBy": t.decided_by,
            "decidedAt": _iso(t.decided_at), "remark": t.remark, "paidAt": _iso(t.paid_at), "leaveNo": t.leave_no, "leaveUntil": t.leave_until, "planted": loads(t.planted_json, []), "plantedAt": _iso(t.planted_at), "alive": t.alive,
            "closedAt": _iso(t.closed_at)}


def site_view(a: Any, s: Dict[str, Any], x: More, staff: bool) -> Dict[str, Any]:
    d, rule = x.detail, s["visits"]
    needs_rain = d is not None and rain_needed(s, a.built_up_sqm, d.ground_water_m3)
    out: Dict[str, Any] = {
        "newRules": d is not None, "visits": [visit_view(v) for v in x.visits], "stageNotices": [notice_view(n, s) for n in x.notices], "changes": [change_view(c, x) for c in x.changes], "trees": [tree_view(t) for t in x.trees],
        "rain": {"needed": needs_rain or x.rain is not None, "needM3": rain_need_m3(s, a.ground_cover_sqm), "rechargeM3": rain_recharge_m3(s, a.ground_cover_sqm), "short": rain_short(a, s, x), **(rain_view(x.rain, s, staff) if x.rain else {"state": "NONE"})},
        "visitBy": _iso(a.fee_paid_at + datetime.timedelta(days=int(rule["siteDays"]))) if a.route == "SINGLE_WINDOW" and a.fee_paid_at and not a.inspected_at and a.status in ("SCRUTINY", "INSPECTION") else None,
        "far": bool(far_visit(x)) and a.status in ("SCRUTINY", "INSPECTION"), "startWaits": start_waits(a, s, x),
        "facts": [], "undertaking": None, "rera": None, "green": None, "waste": None, "homes": None, "landNo": None,
    }
    if d is None:
        return out
    why = rera_why(s, a.building_use, a.plot_sqm, d.homes, d.for_sale)
    green = loads(d.green_json, None)
    out.update(
        facts=loads(d.facts_json, []), landNo=d.land_no, upin=d.upin, homes=d.homes, forSale=d.for_sale, groundWaterM3=d.ground_water_m3,
        undertaking={"items": s["undertakings"], "signedAt": _iso(d.signed_at), "signedBy": d.signed_by, "how": d.signed_how, "seal": d.signed_seal},
        rera={"why": why, "authority": s["rera"]["authority"], "sentAt": _iso(d.rera_sent_at), "ack": d.rera_ack, "no": d.rera_no, "on": d.rera_on} if why else None,
        green={**green, "features": [{"code": c, "en": name_of(s["green"]["features"], c), "dropped": c in green.get("dropped", [])} for c in green["features"]], "owed": green_owed(x)} if green else None,
        waste=({"needed": True, "expectedT": waste_tonnes(s, a.built_up_sqm, 0), **(loads(d.waste_json, None) or {"sent": False})}) if waste_needed(s, a.built_up_sqm) or d.waste_json else None)
    return out


def site_can(a: Any, s: Dict[str, Any], x: More, ctx: Any, next_stage: Optional[Dict[str, Any]], owed: Decimal) -> Dict[str, Any]:
    """What this person may do next about the site. Whoever may open an application is its owner or the office."""
    d, live, case, now = x.detail, a.status in ("APPROVED", "CONSTRUCTION"), tree_case(x), utcnow()
    before_end = a.status in ("FEE_DUE", "SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION")
    waiting = next((n for n in x.notices if n.state == "WAITING"), None)
    busy = any(c.state in ("FEE_DUE", "OFFICE") for c in x.changes)
    ext, done = s["changes"]["extend"], sum(1 for c in x.changes if c.kind == "EXTEND" and c.state == "DONE")
    day = datetime.timedelta(days=1)
    may_extend = live and a.valid_until is not None and done < int(ext["times"]) and a.valid_until - int(ext["openDaysBefore"]) * day <= now <= a.valid_until + int(ext["lateDays"]) * day
    return {
        "sign": unsigned(x) and before_end,
        "rain": d is not None and before_end and rain_needed(s, a.built_up_sqm, d.ground_water_m3) and (x.rain is None or x.rain.state in ("DESIGN", "FIX")),
        "inspectRain": (ctx.staff or (ctx.field and a.applicant_username != ctx.username)) and a.status == "CONSTRUCTION" and x.rain is not None and x.rain.state in ("DESIGN", "ASKED", "FIX"),
        "waste": d is not None and before_end and waste_needed(s, a.built_up_sqm),
        "trees": a.status in ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION") and (case is None or case.state in ("LISTED", "REFUSED", "CLOSED", "PLANTED")),
        "decideTrees": ctx.staff and case is not None and case.state == "ASKED",
        "plantTrees": case is not None and case.state == "GIVEN",
        "checkTrees": (ctx.staff or (ctx.field and a.applicant_username != ctx.username)) and case is not None and case.state in ("GIVEN", "PLANTED"),
        "rainReady": a.status == "CONSTRUCTION" and x.rain is not None and x.rain.state in ("DESIGN", "FIX"),
        "stageNotice": a.status == "CONSTRUCTION" and next_stage is not None and waiting is None and owed == 0,
        "assign": ctx.staff and waiting is not None,
        "change": [k for k, ok in (("REVISE", live and x.notice is None), ("EXTEND", may_extend), ("TRANSFER", live)) if ok and not busy],
        "withdrawChange": next((c.change_no for c in x.changes if c.state == "FEE_DUE"), None),
        "decideChange": next((c.change_no for c in x.changes if c.state == "OFFICE"), None) if ctx.staff else None,
        "rera": live and d is not None and d.rera_sent_at is not None and d.rera_no is None,
        "dropGreen": ctx.staff and a.status == "CONSTRUCTION" and x.notice is not None and x.notice.state == "FIX" and bool(green_checks(s, x)) and loads(d.green_json, {}).get("way") == "REBATE" and not loads(d.green_json, {}).get("dropped"),
    }
