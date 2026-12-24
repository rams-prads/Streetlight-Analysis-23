"""
Check a plot (SRS TPL-FR-003, 019, 023, 024): what may be built on a piece of land, and why.

The plot is found by its place, its drawn shape, or a number (property, land parcel, survey number, door). The answer names the zone, the uses, the greatest
height and the gaps, the road and the part it will take, and every protected area whose limit reaches the plot, each with the rule it comes from.
A shape nobody has surveyed never says no by itself: the answer is then "probably not, have it measured".
"""
import re
import datetime
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, not_found, today
from app.core.tpl_calc import WHOLE, building_limits, metres, owner_stops, reach_of, road_takes, sqm, touched, zone_shares
from app.core.tpl_rules import ASK, LAND_OWNERS, NO, YES
from app.db.ptx_models import PtxProperty
from app.db.ptx_parcel_models import PtxParcel, PtxUnitId
from app.db.session import get_read_db
from app.db.tpl_models import TplPlan, TplPlanFeature
from app.schemas.tpl import CheckIn

from .common import TplContext, get_setting, tpl_context, ward_here, ward_number, wards_of
from .rules import rules_on
from .shapes import area_facts, area_shape, areas_near, on_day, parcel_at, parcel_shape, piece_facts, piece_shape, pieces_near

router = APIRouter()

HEADLINES = {
    "YES": ("You can build here", "ఇక్కడ నిర్మించవచ్చు"),
    "CONDITIONS": ("You can build here, with {n}", "{n} ఇక్కడ నిర్మించవచ్చు"),
    "DOUBT": ("Probably not: the land has to be measured first", "బహుశా వీలుకాదు: ముందు భూమిని కొలవాలి"),
    "NO": ("You cannot build here", "ఇక్కడ నిర్మించకూడదు"),
    "UNKNOWN": ("The plan does not cover this place yet", "ఈ ప్రదేశం ఇంకా ప్రణాళికలో లేదు"),
}
#: a sliver of a plot in the next zone does not change its zone
SLIVER = 0.05


@dataclass
class Spot:
    """A piece of land: its shape, or only a point on it."""
    shape: Dict[str, Any]
    approximate: bool = True
    property_id: Optional[str] = None
    upin: Optional[str] = None
    parcel_no: Optional[str] = None
    survey_no: Optional[str] = None
    ward_id: Optional[str] = None
    address: Optional[str] = None
    door_no: Optional[str] = None

    @property
    def is_point(self) -> bool:
        return self.shape["type"] == "Point"

    @property
    def middle(self) -> Tuple[float, float]:
        return (self.shape["coordinates"][0], self.shape["coordinates"][1]) if self.is_point else geo.middle(self.shape)

    @property
    def area_sqm(self) -> Optional[float]:
        return None if self.is_point else round(geo.area_m2(self.shape), 1)


async def _of_property(db: AsyncSession, tenant_id: str, prop: PtxProperty) -> Spot:
    shape, rough = await parcel_shape(db, tenant_id, prop.id)
    if shape is None:
        if prop.latitude is None or prop.longitude is None or prop.location_pending:
            raise not_found(f"{prop.upin} has no place on the map yet. Click its plot on the map.")
        shape, rough = {"type": "Point", "coordinates": [prop.longitude, prop.latitude]}, True
    no = await db.scalar(select(PtxParcel.parcel_no).join(PtxUnitId, PtxUnitId.parcel_id == PtxParcel.id).where(PtxUnitId.tenant_id == tenant_id, PtxUnitId.property_id == prop.id))
    return Spot(shape, rough, prop.id, prop.upin, no, None, prop.ward_id, prop.address, prop.door_no)


SURVEY_WORDS = re.compile(r"^(?:survey|sy|s)\.?\s*(?:number|no)\.?[\s:]*(?=\S)", re.I)  # "Sy. No. 312", "Survey No 312"


async def spot_by_number(db: AsyncSession, tenant_id: str, number: str) -> Spot:
    """A property number, land number (ULPIN), old assessment number, door number or survey number."""
    n = number.strip()
    P = PtxProperty
    base = select(P).where(P.tenant_id == tenant_id, P.status == "ACTIVE")
    bare = SURVEY_WORDS.sub("", n)
    said_survey = bare != n
    prop = None if said_survey else await db.scalar(base.where(or_(func.upper(P.upin) == n.upper(), P.old_assessment_no == n, func.upper(P.door_no) == n.upper())).order_by((func.upper(P.upin) != n.upper()), P.upin).limit(1))
    if prop is None and not said_survey:
        prop = await db.scalar(base.join(PtxUnitId, PtxUnitId.property_id == P.id).join(PtxParcel, PtxParcel.id == PtxUnitId.parcel_id).where(func.upper(PtxParcel.parcel_no) == n.upper()).order_by(P.upin).limit(1))
    if prop is not None:
        return await _of_property(db, tenant_id, prop)
    F = TplPlanFeature
    f = await db.scalar(select(F).where(F.tenant_id == tenant_id, F.layer == "SURVEY", func.upper(F.feature_key).in_({n.upper(), bare.upper(), f"SY. NO. {bare.upper()}"}), *on_day(F, today())).order_by(F.feature_key).limit(1))
    if f is not None:
        return Spot(f.geometry, f.is_approximate, survey_no=f.feature_key)
    raise not_found(f"{n} was not found. Give a property, land or survey number, or click the plot on the map.")


async def find_spot(db: AsyncSession, tenant_id: str, *, number: Optional[str] = None, geometry: Optional[Dict[str, Any]] = None, lat: Optional[float] = None, lng: Optional[float] = None) -> Spot:
    if geometry is not None and geometry["type"] == "Point":
        lng, lat, geometry = geometry["coordinates"][0], geometry["coordinates"][1], None
    if geometry is not None:
        spot = Spot(geometry, True)
    elif (number or "").strip():
        spot = await spot_by_number(db, tenant_id, number)
    else:
        g = await parcel_at(db, tenant_id, lng, lat)
        prop = await db.get(PtxProperty, g.ref_id) if g else None
        spot = await _of_property(db, tenant_id, prop) if prop is not None and prop.status == "ACTIVE" else Spot({"type": "Point", "coordinates": [lng, lat]}, True)
    if spot.ward_id is None:
        lng, lat = spot.middle
        spot.ward_id = await ward_here(db, tenant_id, lat, lng)
    return spot


def _say(what: str, text: str, te: str, source: Optional[str], state: str = "info", **more: Any) -> Dict[str, Any]:
    return {"what": what, "text": text, "textTe": te, "source": source, "state": state, **more}


async def look_up(db: AsyncSession, tenant_id: str, spot: Spot, *, use: Optional[str] = None, height_m: Optional[float] = None, on: Optional[datetime.date] = None, road_m: Optional[float] = None, shapes: bool = True,
                  rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Everything the plan, the rules and the protected areas say about a piece of land on a day."""
    on = on or today()
    rules = rules or await rules_on(db, tenant_id, on)
    settings = await get_setting(db, tenant_id, "check", on)
    kinds = {k["code"]: k for k in rules["protected"]}
    plot, box = spot.shape, geo.shape_bbox(spot.shape)
    blocks: List[bool] = []            # each reason to refuse, and whether it is certain
    conditions: List[Dict[str, Any]] = []
    reasons: List[Dict[str, Any]] = []
    near = await pieces_near(db, tenant_id, geo.grow_bbox(box, float(settings["nearM"])), on)

    # the zone
    shares = [(a, s) for a, s in zone_shares([{**piece_facts(f), "plan_id": f.plan_id} for f in near if f.layer == "LANDUSE"], plot) if s >= SLIVER]
    zones = []
    for a, s in shares:
        z = next((z for z in rules["zones"] if a["kind"] in z["landUses"]), None)
        if z:
            zones.append({"code": z["code"], "name": z["name"], "nameTe": z.get("nameTe"), "landUse": a["kind"], "share": round(s, 3), "approximate": bool(a["is_approximate"]), "place": a["name"], "planId": a["plan_id"], "uses": z["uses"]})
    zone = zones[0] if zones else None
    use_row = next((u for u in rules["uses"] if u["code"] == use), None) if use else None
    if use and use_row is None:
        raise bad_request("Choose what is to be built from the list.")
    order = [YES, ASK, NO]
    uses = [{"code": u["code"], "name": u["name"], "nameTe": u.get("nameTe"), "answer": max((z["uses"].get(u["code"], NO) for z in zones), key=order.index)} for u in rules["uses"]] if zones else []
    if zones:
        plan = await db.scalar(select(TplPlan).where(TplPlan.id == zone["planId"]))
        source = f"{plan.name}" + (f", resolution {plan.resolution_no}" if plan.resolution_no else "") if plan else "Land-use plan"
        rough = " (approximate)" if any(z["approximate"] for z in zones) else ""
        sure = not spot.approximate and not any(z["approximate"] for z in zones)
        reasons.append(_say("Zone", f"{zone['name']} zone{rough}", f"{zone['nameTe'] or zone['name']}", source))
        if len(zones) > 1:
            parts = ", ".join(f"{round(z['share'] * 100)}% {z['name'].lower()}" for z in zones)
            conditions.append(_say("Two zones", f"The plot lies in more than one zone: {parts}. The stricter rule applies to all of it.", "ఈ స్థలం ఒకటి కంటే ఎక్కువ జోన్లలో ఉంది. కఠినమైన నియమం వర్తిస్తుంది.", source, "warn", code="ZONES"))
        if use_row:
            answer = next(u["answer"] for u in uses if u["code"] == use)
            if answer == NO:
                blocks.append(sure)
                reasons.append(_say("Use", f"{use_row['name']} is not allowed in the {zone['name'].lower()} zone.", f"{zone['nameTe'] or zone['name']}లో {use_row.get('nameTe') or use_row['name']} అనుమతించబడదు.", source, "fail"))
            elif answer == ASK:
                conditions.append(_say("Use", f"{use_row['name']} is allowed here only if the planning officer agrees.", f"{use_row.get('nameTe') or use_row['name']} ప్రణాళిక అధికారి అంగీకరిస్తేనే అనుమతి.", source, "warn", code="USE"))
            else:
                reasons.append(_say("Use", f"{use_row['name']} is allowed in this zone.", f"ఈ జోన్‌లో {use_row.get('nameTe') or use_row['name']} అనుమతించబడుతుంది.", source, "ok"))
        elif all(u["answer"] == NO for u in uses):
            blocks.append(sure)
            reasons.append(_say("Use", f"No building is allowed in the {zone['name'].lower()} zone.", f"{zone['nameTe'] or zone['name']}లో ఏ నిర్మాణం అనుమతించబడదు.", source, "fail"))

    # the road it stands on, and what roads will take
    frontage = float(settings["frontageM"])
    roads = [(f, geo.shape_gap_m(plot, f.geometry)) for f in near if f.layer == "ROAD"]
    # the nearest road; of two about as near, as at a corner, the wider
    front = min((r for r in roads if r[1] <= frontage + (r[0].width_m or 0) / 2), key=lambda r: (r[0].is_approximate, round(max(0.0, r[1] - (r[0].width_m or 0) / 2) / 3), -(r[0].width_m or 0), r[1]), default=None)
    road = None
    if front:
        f, away = front
        road = {"key": f.feature_key, "name": f.name, "widthM": f.width_m, "plannedWidthM": f.planned_width_m, "approximate": f.is_approximate, "awayM": round(away, 1), "notified": f.notified}
        if f.width_m:
            reasons.append(_say("Road", f"{f.name or 'The road here'} is {'about ' if f.is_approximate else ''}{metres(f.width_m)} wide.", f"{f.name or 'ఇక్కడి రోడ్డు'} వెడల్పు {'సుమారు ' if f.is_approximate else ''}{f.width_m:g} మీ.", "Road plan"))
    takes = []
    for f, _ in roads:
        deep, size = road_takes(piece_facts(f), plot)
        if deep > 0 and (size >= 0.5 or spot.is_point):
            takes.append({"key": f.feature_key, "road": f.name or "the road", "widthM": f.width_m, "plannedWidthM": f.planned_width_m, "deepM": round(deep, 1), "areaSqm": round(size, 1), "approximate": f.is_approximate or spot.approximate})
            about = "About " if takes[-1]["approximate"] else ""
            much = f"{sqm(size)} of the plot" if not spot.is_point else f"{metres(deep)} of the plot's front"
            conditions.append(_say("Road widening", f"{about}{much} will go to {f.name or 'the road'} when it is widened to {metres(f.planned_width_m)}. Keep it free of building.",
                                   f"{f.name or 'రోడ్డు'} {f.planned_width_m:g} మీ.కు వెడల్పు చేసినప్పుడు సుమారు {f'{size:,.0f} చ.మీ.' if not spot.is_point else f'{deep:.1f} మీ.'} స్థలం పోతుంది. అక్కడ నిర్మించవద్దు.", "Road plan", "warn", code="ROAD"))

    # protected areas
    areas: List[Dict[str, Any]] = []
    drawn: List[Dict[str, Any]] = []
    height_cap: Optional[float] = None
    widest = max((reach_of(k, {}) if not k.get("by") else max(float(x["m"]) for x in k["limits"]) + float((k.get("beyond") or {}).get("m") or 0) for k in kinds.values()), default=0)
    for a in await areas_near(db, tenant_id, geo.grow_bbox(box, max(widest, float(settings["nearM"]), 1000)), on):
        k = kinds.get(a.kind)
        if k is None:
            continue
        facts = area_facts(a)
        hit = touched(k, facts, plot)
        if shapes and (hit or geo.shape_gap_m(plot, a.geometry) <= float(settings["nearM"])):
            drawn.append(area_shape(a, reach_of(k, facts) if hit and hit["ring"] == 2 else (hit or {}).get("limitM") or reach_of(k, facts) - float((k.get("beyond") or {}).get("m") or 0), k["name"], group=k["group"], touches=bool(hit), effect=k["effect"]))
        if hit is None:
            continue
        rough = a.is_approximate or spot.approximate
        noc = {"code": k["noc"], "name": k["nocName"], "authority": k["authority"]} if k.get("noc") else None
        row = {**hit, "areaNo": a.area_no, "kind": a.kind, "kindName": k["name"], "kindNameTe": k.get("nameTe"), "name": a.name, "nameTe": a.name_te, "group": k["group"], "approximate": rough, "authority": k["authority"], "noc": noc, "allowed": k["allowed"],
               "source": a.order_no or k["source"], "maxHeightM": a.max_height_m, "isSample": k["status"] == "SAMPLE" and not a.order_no}
        away = "inside" if hit["awayM"] == 0 else f"{metres(hit['awayM'])} from"
        nm, nmt = a.name, a.name_te or a.name
        if hit["effect"] == NO:
            if hit["share"] >= WHOLE:
                blocks.append(not rough)
                row["text"] = f"The plot is {away} {nm}. No building is allowed {'on it' if hit['limitM'] == 0 else f'within ' + metres(hit['limitM'])}."
                row["textTe"] = f"ఈ స్థలం {nmt}{' లోపల' if hit['awayM'] == 0 else f'కు {hit_m(hit)} దూరంలో'} ఉంది. {'అక్కడ' if hit['limitM'] == 0 else f'{hit['limitM']:g} మీ. లోపు'} నిర్మాణం నిషేధం."
                reasons.append(_say(k["name"], row["text"], row["textTe"], row["source"], "fail"))
            else:
                row["text"] = f"About {round(hit['share'] * 100)}% of the plot is {'inside' if hit['limitM'] == 0 else 'within ' + metres(hit['limitM']) + ' of'} {nm}. Keep that part free of building."
                row["textTe"] = f"స్థలంలో సుమారు {round(hit['share'] * 100)}% {nmt}{' లోపల' if hit['limitM'] == 0 else f'కు {hit['limitM']:g} మీ. లోపు'} ఉంది. ఆ భాగంలో నిర్మించవద్దు."
                conditions.append(_say(k["name"], row["text"], row["textTe"], row["source"], "warn", code=a.kind))
        elif hit["effect"] == "NOC":
            row["text"] = f"The plot is {away} {nm}. {noc['name'] if noc else 'Permission'} is needed first."
            row["textTe"] = f"ఈ స్థలం {nmt}{' లోపల' if hit['awayM'] == 0 else f'కు {hit_m(hit)} దూరంలో'} ఉంది. ముందుగా {k['authority']} అనుమతి కావాలి."
            conditions.append(_say(k["name"], row["text"], row["textTe"], row["source"], "warn", code=a.kind, noc=noc))
        elif hit["effect"] == "HEIGHT":
            cap = a.max_height_m
            if cap:
                height_cap = min(cap, height_cap) if height_cap else cap
            if height_m and cap and height_m <= cap:
                row["text"], row["textTe"] = f"{metres(height_m)} is within the {metres(cap)} allowed in {nm}.", f"{nmt}లో {cap:g} మీ. వరకు అనుమతి ఉంది."
                reasons.append(_say(k["name"], row["text"], row["textTe"], row["source"], "ok"))
            else:
                row["text"] = f"In {nm} a building above {metres(cap)} needs {noc['name'] if noc else 'permission'}." if cap else f"In {nm} the height needs {noc['name'] if noc else 'permission'}."
                row["textTe"] = f"{nmt}లో {f'{cap:g} మీ. కంటే ఎత్తైన' if cap else ''} భవనానికి {k['authority']} అనుమతి కావాలి."
                conditions.append(_say(k["name"], row["text"], row["textTe"], row["source"], "warn", code=a.kind, noc=noc))
        elif hit["effect"] == "NOTE":
            row["text"], row["textTe"] = f"The plot is in {nm}. {k['allowed']}.", f"ఈ స్థలం {nmt}లో ఉంది. నేల మట్టం వరద స్థాయి కంటే పైన ఉంచండి."
            reasons.append(_say(k["name"], row["text"], row["textTe"], row["source"], "warn"))
        else:
            row["text"], row["textTe"] = f"No hoardings are allowed in {nm}.", f"{nmt}లో హోర్డింగులు నిషేధం."
        areas.append(row)

    # whose land it is on record
    land = []
    for f in near:
        if f.layer == "SURVEY":
            size = geo.contains(f.geometry, *spot.middle) if spot.is_point else geo.overlap_m2(plot, f.geometry)
            if size is True or (size and size > max(2.0, (spot.area_sqm or 0) * SLIVER)):
                stops = owner_stops(f.kind)
                land.append({"surveyNo": f.feature_key, "owner": f.kind, "ownerName": LAND_OWNERS.get(f.kind or "PRIVATE", ("",))[0], "stops": stops, "approximate": f.is_approximate or spot.approximate})
                if stops:
                    en, te = LAND_OWNERS[f.kind]
                    blocks.append(not (f.is_approximate or spot.approximate))
                    reasons.append(_say("Land records", f"Survey number {f.feature_key} is on record as {en.lower()}.", f"సర్వే నంబరు {f.feature_key} రికార్డుల్లో {te}గా ఉంది.", "Land records", "fail"))

    # what the tables say
    width = road_m or (road or {}).get("widthM")
    limits = building_limits(rules, width, spot.area_sqm)
    if height_cap and (limits["maxHeightM"] is None or height_cap < limits["maxHeightM"]):
        limits["heightCapM"] = height_cap
    if limits["maxHeightM"]:
        reasons.append(_say("Height", f"On a road {metres(width)} wide a building may be up to {metres(limits['maxHeightM'])} tall.", f"{width:g} మీ. రోడ్డుపై భవనం ఎత్తు {limits['maxHeightM']:g} మీ. వరకు ఉండవచ్చు.", rules.get("source"),
                            "fail" if height_m and height_m > limits["maxHeightM"] else "info"))
        if height_m and height_m > limits["maxHeightM"]:
            blocks.append(bool(road_m) or not (road or {}).get("approximate", True))
    n = len(conditions)
    verdict = "NO" if any(blocks) else "DOUBT" if blocks else "UNKNOWN" if not zones else "CONDITIONS" if n else "YES"
    en, te = HEADLINES[verdict]
    lng, lat = spot.middle
    nocs = list({a["noc"]["code"]: a["noc"] for a in areas if a["noc"] and a["effect"] in ("NOC", "HEIGHT") and not (a["effect"] == "HEIGHT" and height_m and a["maxHeightM"] and height_m <= a["maxHeightM"])}.values())
    for z in zones:
        z.pop("uses"), z.pop("planId")
    return {
        "on": on, "verdict": verdict, "headline": en.format(n=f"{n} {'condition' if n == 1 else 'conditions'}"), "headlineTe": te.format(n=f"{n} {'షరతుతో' if n == 1 else 'షరతులతో'}"),
        "approximate": spot.approximate or any(z["approximate"] for z in zones) or bool(road and road["approximate"]) or any(a["approximate"] for a in areas),
        "place": {"latitude": lat, "longitude": lng, "areaSqm": spot.area_sqm, "upin": spot.upin, "parcelNo": spot.parcel_no, "surveyNo": spot.survey_no or (land[0]["surveyNo"] if land else None), "wardId": spot.ward_id, "isPoint": spot.is_point,
                  "approximate": spot.approximate},
        "zone": zone, "zones": zones, "uses": uses, "use": use, "heightM": height_m, "limits": limits, "road": road, "takes": takes, "areas": areas, "land": land, "nocs": nocs, "noAds": any(a["effect"] == "ADS" for a in areas),
        "conditions": conditions, "reasons": reasons, "rulesVersion": rules.get("version"), "rulesAreSample": bool(rules.get("isSample")),
        **({"plot": plot, "shapes": {"landUse": [piece_shape(f, kindName=next((z["name"] for z in rules["zones"] if f.kind in z["landUses"]), f.kind)) for f in near if f.layer == "LANDUSE"][:300],
                                     "roads": [piece_shape(f) for f in near if f.layer == "ROAD"][:300], "areas": drawn[:200]}} if shapes else {}),
    }


def hit_m(hit: Dict[str, Any]) -> str:
    return f"{hit['awayM']:g} మీ."


def facts_of(answer: Dict[str, Any]) -> Dict[str, Any]:
    """The part of an answer worth keeping with an application: everything but the shapes."""
    return {k: v for k, v in answer.items() if k not in ("plot", "shapes")}


@router.post("/check")
async def check(p: CheckIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What may be built on a plot. Anyone signed in may ask; the answer holds nothing about its owner."""
    ctx.require("check.use")
    return await answer_for(db, ctx.tenant_id, p, staff=ctx.can("cases.view"))


async def answer_for(db: AsyncSession, tenant_id: str, p: CheckIn, staff: bool = False) -> Dict[str, Any]:
    if p.on and p.on > today():
        raise bad_request("Choose today or an earlier day.")
    spot = await find_spot(db, tenant_id, number=p.number, geometry=p.geometry, lat=p.latitude, lng=p.longitude)
    out = await look_up(db, tenant_id, spot, use=p.use, height_m=p.height_m, on=p.on)
    wards = await wards_of(db, tenant_id)
    out["place"].update(wardNumber=ward_number(wards, spot.ward_id), wardName=wards[spot.ward_id].ward_name if spot.ward_id in wards else None)
    if staff:
        out["place"].update(address=spot.address, doorNo=spot.door_no)
    return out


@router.get("/check/choices")
async def check_choices(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("check.use")
    return await choices_for(db, ctx.tenant_id)


async def choices_for(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    from app.api.v1.grv.common import ward_centres
    rules = await rules_on(db, tenant_id)
    spots = list((await ward_centres(db, tenant_id)).values())
    centre = [sum(p[0] for p in spots) / len(spots), sum(p[1] for p in spots) / len(spots)] if spots else None
    fee = await get_setting(db, tenant_id, "certificate")
    return {"uses": [{"code": u["code"], "name": u["name"], "nameTe": u.get("nameTe")} for u in rules["uses"]],
            "landUses": [{"code": u, "name": z["name"], "nameTe": z.get("nameTe")} for z in rules["zones"] for u in z["landUses"]], "centre": centre, "certificateFee": fee["fee"], "certificateMonths": fee["validMonths"]}


@router.get("/find")
async def find(search: str = Query(..., min_length=2, max_length=80), limit: int = Query(8, ge=1, le=20), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Suggestions while a number or address is typed. A citizen gets numbers and wards only, never whose they are."""
    ctx.require("check.use")
    like, P = f"%{re.sub(r'(?i)^(sy[.]? *no[.]?|survey (no[.]?|number)) *(?=[^ ])', '', search.strip())}%", PtxProperty
    wards = await wards_of(db, ctx.tenant_id)
    texts = [P.upin.ilike(like), P.door_no.ilike(like), P.old_assessment_no.ilike(like)] + ([P.address.ilike(like)] if ctx.can("cases.view") else [])
    out = [{"number": p.upin, "text": f"{p.upin}, door {p.door_no}" if p.door_no else p.upin, "detail": f"Ward {ward_number(wards, p.ward_id)}" + (f", {p.address}" if ctx.can("cases.view") else ""), "kind": "PROPERTY"}
           for p in (await db.execute(select(P).where(P.tenant_id == ctx.tenant_id, P.status == "ACTIVE", or_(*texts)).order_by(P.upin).limit(limit))).scalars().all()]
    F = TplPlanFeature
    out += [{"number": f.feature_key, "text": f"Survey number {f.feature_key}", "detail": LAND_OWNERS.get(f.kind or "PRIVATE", ("",))[0], "kind": "SURVEY"}
            for f in (await db.execute(select(F).where(F.tenant_id == ctx.tenant_id, F.layer == "SURVEY", or_(F.feature_key.ilike(like), F.name.ilike(like)), *on_day(F, today())).order_by(F.feature_key).limit(limit))).scalars().all()]
    out += [{"number": no, "text": f"Land number {no}", "detail": "", "kind": "PARCEL"} for no in (await db.execute(select(PtxParcel.parcel_no).where(
        PtxParcel.tenant_id == ctx.tenant_id, PtxParcel.status == "ACTIVE", PtxParcel.parcel_no.ilike(like)).order_by(PtxParcel.parcel_no).limit(limit))).scalars().all()]
    return {"items": out[:limit]}
