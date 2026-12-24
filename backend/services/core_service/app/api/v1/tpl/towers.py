"""
Telecom towers, poles and cables (SRS TPL-FR-018): the operator's fee, a structural certificate, distances and protected areas, the cost of mending the road,
and a permit. A tower on a roof goes to Property Tax as a part of that building with its own use. The national Right of Way portal is not connected: an
application made there is entered here with its number.
"""
import math
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, dumps, loads, today
from app.core.tpl_calc import inr, metres, sqm, worth
from app.db.tpl_land_models import TplHandoff
from app.db.tpl_models import TplCase

from .cases import COMMON_ENDS, COMMON_WAITS, NONE, OFFICE, Act, Flow, charge, common_acts, details, inform, issue, keep, land_names, move, new_case, pay_or, person_asks, refuse_act, register, row, section, send_back_act, verdict
from .check import Spot, find_spot
from .common import TplContext, get_setting, named, new_doc_no, note, tax_for
from .forms import ask, options_of
from .handoff import DELIVER, SQFT_PER_SQM, _robot, hand_over
from .uploads import keep_papers
from .visits import visit_act


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    rules = await get_setting(db, ctx.tenant_id, "towers")
    roof, cable, stands = {"what": "ROOF"}, {"what": "CABLE"}, {"what": ("GROUND", "ROOF", "POLE")}
    office = [] if ctx.is_citizen else [ask("portalNo", "Number on the Right of Way portal", optional=True, max=80, hint="When the operator applied there")]
    return [*office, ask("what", "What will be put up", "choice", te="ఏర్పాటు చేసేది", options=options_of(rules["kinds"]), value="GROUND"), ask("number", "Property number of the building", te="భవనం ఆస్తి నంబరు", when=roof, min=2, max=80),
            ask("plot", "The place on the map", "shape", te="మ్యాప్‌లో స్థలం", shape="point", when={"what": ("GROUND", "POLE")}), ask("line", "The way of the cable", "shape", te="కేబుల్ మార్గం", shape="line", when=cable, hint="Click along the road, then finish"),
            ask("surface", "What is dug up", "select", te="తవ్వే ఉపరితలం", when=cable, options=options_of(rules["surfaces"])), ask("heightM", "Height (m)", "number", te="ఎత్తు (మీ.)", when=stands, min=1, max=150), ask("areaSqm", "Space it takes (sq m)", "number", te="ఆక్రమించే స్థలం (చ.మీ.)", when=stands, min=0.5, max=2000),
            ask("floorNo", "Floors of the building", "number", te="భవనం అంతస్తులు", when=roof, min=1, max=60, value=1, hint="The tower stands above the top one"), ask("firm", "Telecom company", te="టెలికాం సంస్థ", min=3, max=150), ask("licenceNo", "Their registration number", te="వారి రిజిస్ట్రేషన్ నంబరు", min=3, max=80),
            *person_asks(not ctx.is_citizen), ask("structure", "Structural safety certificate", "files", te="నిర్మాణ భద్రతా ధృవపత్రం", when={"what": ("GROUND", "ROOF")}), ask("consent", "The owner's consent", "files", te="యజమాని సమ్మతి", when=roof)]


async def _where(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Tuple[Spot, float]:
    """The place, and for a cable its length. The land records, not the drawing, name a building."""
    if v["what"] == "ROOF":
        spot = await find_spot(db, ctx.tenant_id, number=v["number"])
        if not spot.upin:
            raise bad_request("Give the property number of the building, so that Property Tax knows of the tower.")
        return spot, 0
    if v["what"] == "CABLE":
        line = v["line"]["coordinates"]
        length = sum(geo.distance_m(a, b) for a, b in zip(line, line[1:]))
        if not 1 <= length <= 20000:
            raise bad_request("Draw the way of the cable along the road, up to 20 km.")
        mid = geo.along(line, 0.5)
        spot = await find_spot(db, ctx.tenant_id, geometry={"type": "Point", "coordinates": list(mid)})
        spot.shape = v["line"]
    else:
        length, spot = 0, await find_spot(db, ctx.tenant_id, geometry=v["plot"])
    if spot.ward_id is None:
        raise bad_request("This place is outside the city's wards.")
    return spot, length


def _mending(rules: Dict[str, Any], surface: Optional[str], length: float):
    return worth(rules["restorePerM"][surface], math.ceil(length)) if surface else worth(0, 0)


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    rules = await get_setting(db, ctx.tenant_id, "towers")
    _, length = await _where(db, ctx, v)
    fee = worth(rules["fees"][v["what"]], 1)
    out = [{"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(fee + (await tax_for(db, ctx, "TOWER", fee))[1]), "strong": True}]
    if length:
        out = [{"label": "Length", "labelTe": "పొడవు", "value": metres(math.ceil(length))}, *out, {"label": "To mend the road, if it is approved", "labelTe": "ఆమోదిస్తే రోడ్డు మరమ్మతుకు", "value": inr(_mending(rules, v["surface"], length))}]
    return {"rows": out}


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    rules, (spot, length) = await get_setting(db, ctx.tenant_id, "towers"), await _where(db, ctx, v)
    kind = named(rules["kinds"], v["what"])
    number = lambda k: float(v[k]) if v.get(k) is not None else None  # noqa: E731
    line = spot.shape if v["what"] == "CABLE" else None
    if line is not None:  # the plot check looks at the middle of the way; the whole way is checked against protected areas below
        spot.shape = {"type": "Point", "coordinates": list(geo.along(line["coordinates"], 0.5))}
    name, name_te = land_names(spot) if v["what"] == "ROOF" else (f"{metres(math.ceil(length))} long", metres(math.ceil(length))) if line else ("", "")
    case = await new_case(db, ctx, "TOWER", title=f"{kind['name']}{': ' + name if name else ''}", title_te=f"{kind.get('nameTe') or kind['name']}{': ' + name_te if name_te else ''}", state="OFFICE", spot=spot, v=v, height_m=number("heightM"), source_no=v.get("portalNo"),
                          more={"what": v["what"], "surface": v.get("surface"), "lengthM": math.ceil(length) if line else None, "heightM": number("heightM"), "sizeSqm": number("areaSqm"), "floorNo": int(v["floorNo"]) if v.get("floorNo") else None, "licenceNo": v["licenceNo"]})
    if line is not None:
        case.geometry, case.area_sqm = line, None
    elif v["what"] != "ROOF":
        case.geometry, case.area_sqm = None, number("areaSqm")
    keep_papers(db, ctx, "CASE", case.case_no, v.get("structure"), "SAFETY", "Structural safety certificate")
    keep_papers(db, ctx, "CASE", case.case_no, v.get("consent"), "CONSENT", "The owner's consent")
    fee = worth(rules["fees"][v["what"]], 1)
    await charge(db, ctx, case, "TOWER_FEE", fee, f"Permission fee: {kind['name'].lower()}", gst=(await tax_for(db, ctx, "TOWER", fee))[1])
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, out = details(case), []
    if case.state not in ("PAY", "OFFICE", "SENT_BACK"):
        return out
    if d["what"] == "CABLE":
        from .rules import rules_on
        from .shapes import areas_near
        kinds = {k["code"]: k for k in (await rules_on(db, ctx.tenant_id))["protected"]}
        crossed = [a.name for a in await areas_near(db, ctx.tenant_id, geo.grow_bbox(geo.shape_bbox(case.geometry), 5)) if a.kind in kinds and geo.shape_gap_m(case.geometry, a.geometry) < 1]
        out.append(verdict("warn", "What it crosses", f"{', '.join(sorted(set(crossed))[:5])}. The authority of each must agree.", "Protected areas", "దాటే ప్రాంతాలు", f"{', '.join(sorted(set(crossed))[:5])}. సంబంధిత అధికారుల అనుమతి కావాలి.") if crossed else
                   verdict("ok", "What it crosses", "It crosses no protected area.", "Protected areas", "దాటే ప్రాంతాలు", "రక్షిత ప్రాంతాలను దాటదు."))
    else:
        beside = await _beside(db, ctx, case)
        out.append(verdict("info" if beside else "ok", "Near it", f"Within 100 m: {', '.join(beside[:4])}." if beside else "No school or hospital within 100 m.", "City Map", "సమీపంలో", f"100 మీ. లోపు: {', '.join(beside[:4])}." if beside else "100 మీ. లోపు పాఠశాల లేదా ఆసుపత్రి లేదు."))
    return out


async def _beside(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[str]:
    """Schools and hospitals people will ask about."""
    from sqlalchemy import select
    from app.db.gis_models import GisFeature
    box = geo.grow_bbox((case.longitude, case.latitude, case.longitude, case.latitude), 100)
    rows = (await db.execute(select(GisFeature).where(GisFeature.tenant_id == ctx.tenant_id, GisFeature.layer == "PLACE", GisFeature.min_lng <= box[2], GisFeature.max_lng >= box[0], GisFeature.min_lat <= box[3], GisFeature.max_lat >= box[1]).limit(500))).scalars().all()
    return sorted({f.name for f in rows if f.name and any(w in str(f.kind or "").upper() for w in ("SCHOOL", "HOSPITAL", "COLLEGE", "CLINIC")) and geo.distance_from(f.geometry, case.longitude, case.latitude) <= 100})


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    d, rules = details(case), await get_setting(db, ctx.tenant_id, "towers")
    keep(case, conditions=v.get("conditions"), signedBy=ctx.username)
    note(db, ctx, "CASE", case.case_no, "Approved by the planning office", te="ప్రణాళికా కార్యాలయం ఆమోదించింది")
    if d["what"] == "CABLE":
        surface = named(rules["surfaces"], d["surface"])
        await charge(db, ctx, case, "RESTORATION", _mending(rules, d["surface"], d["lengthM"]), f"Mending the road: {d['lengthM']} m of {surface['name'].lower()}")
    if await pay_or(db, ctx, case, "DONE", at="CHARGES"):
        await inform(db, case, "CHARGES", f"{case.case_no} is approved. Pay the cost of mending the road and the permit is ready.", f"{case.case_no} ఆమోదం పొందింది. రోడ్డు మరమ్మతు ఖర్చు చెల్లిస్తే అనుమతి సిద్ధమవుతుంది.")
        return "Approved. The company has been told what to pay."
    await _finish(db, ctx, case)
    return f"Approved. Permit {case.document_no} issued."


async def _finish(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    d = details(case)
    issue(case, await new_doc_no(db, ctx.tenant_id, "TPT", "tower-permit"))
    case.state, case.waits_for, case.due_on, case.closed_on = "DONE", NONE, None, today()
    note(db, ctx, "CASE", case.case_no, f"Permit {case.document_no} issued", te=f"అనుమతి {case.document_no} జారీ చేశారు")
    if d["what"] == "ROOF":
        await hand_over(db, ctx, "PTX", "TOWER", case.case_no, f"Tower on {case.upin}, {sqm(d['sizeSqm'])}", case_no=case.case_no, ward_id=case.ward_id, details={"upin": case.upin, "areaSqm": d["sizeSqm"], "floorNo": d["floorNo"], "firm": case.firm})
    await inform(db, case, "PERMIT_OUT", f"Permit {case.document_no} is ready for {case.case_no}, code {case.document_code}.", f"{case.case_no} అనుమతి {case.document_no} సిద్ధం, కోడ్ {case.document_code}.")


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
    elif case.state == "CHARGES":
        await _finish(db, ctx, case)


async def _tower(db: AsyncSession, ctx: TplContext, row: TplHandoff) -> str:
    """The roof's new use, assessed by Property Tax as a part of the building."""
    from app.api.v1.ptx.segments import add_segment
    from app.schemas.ptx_parcels import SegmentIn
    d = loads(row.details_json, {})
    said = await add_segment(SegmentIn(upin=d["upin"], kind="ROOFTOP", floor_no=int(d["floorNo"]), area_sqft=round(float(d["areaSqm"]) * SQFT_PER_SQM, 1), rooftop_type="MOBILE_TOWER", occupancy="TENANT", occupant=d["firm"], start_on=today()), _robot(ctx.tenant_id), db)
    row.details_json = dumps({**d, "segmentNo": said["segmentNo"]})
    return f"the tower is part {said['segmentNo']} of {d['upin']} and taxed from this period"


DELIVER[("PTX", "TOWER")] = _tower


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, rules = details(case), await get_setting(db, ctx.tenant_id, "towers")
    return [section("What was asked", [row("What", (named(rules["kinds"], d["what"]) or {}).get("name"), "ఏర్పాటు"), row("Company", f"{case.firm}, registration {d['licenceNo']}", "సంస్థ"), row("Height", d.get("heightM") and metres(d["heightM"]), "ఎత్తు"), row("Space it takes", d.get("sizeSqm") and sqm(d["sizeSqm"]), "స్థలం"),
                                       row("Length", d.get("lengthM") and metres(d["lengthM"]), "పొడవు"), row("Dug up", d.get("surface") and named(rules["surfaces"], d["surface"])["name"], "తవ్వే ఉపరితలం"), row("Building", case.upin if d["what"] == "ROOF" else None, "భవనం"), row("Address", case.address, "చిరునామా"),
                                       row("Right of Way portal", case.source_no), row("Conditions", d.get("conditions"), "షరతులు")], "అడిగినది")]


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d, rules = details(case), await get_setting(db, ctx.tenant_id, "towers")
    kind = named(rules["kinds"], d["what"]) or {}
    return {"title": "Permit for telecom works", "titleTe": "టెలికాం పనుల అనుమతి", "says": f"{case.firm} may put up: {kind.get('name', '').lower()}.",
            "rows": [x for x in (row("Height", d.get("heightM") and metres(d["heightM"])), row("Space it takes", d.get("sizeSqm") and sqm(d["sizeSqm"])), row("Length", d.get("lengthM") and metres(d["lengthM"])), row("Building", case.upin if d["what"] == "ROOF" else None), row("Conditions", d.get("conditions"))) if x["value"]],
            "signedBy": d.get("signedBy"), "notes": ["The company keeps the structure safe and insured.", *(["The road is mended by the city from the amount paid."] if d["what"] == "CABLE" else [])]}


register(Flow(
    "TOWER", "TTW", "Telecom tower or cable", "టెలికాం టవర్ లేదా కేబుల్", "ADVERTS",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("CHARGES", "Pay for the road", "రోడ్డు ఖర్చు చెల్లించండి"), ("DONE", "Permitted", "అనుమతించబడింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "TOWER"), "CHARGES": ("PERSON", "PAY")}, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks, paper=_paper, preview=_preview, preview_of=("what", "number", "plot", "line", "surface"), reopens=True,
    acts=[Act("APPROVE", "Approve", ("OFFICE",), "cases.work", _approve, (ask("conditions", "Conditions", "long", optional=True, max=1000),), "main"), visit_act("OFFICE"), send_back_act("OFFICE"), refuse_act("OFFICE"), *common_acts("PAY", "OFFICE", "CHARGES")],
    about="A tower, pole or cable of a telecom company.", about_te="టెలికాం సంస్థ టవర్, స్తంభం లేదా కేబుల్."))
