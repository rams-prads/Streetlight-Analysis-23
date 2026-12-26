"""
Layouts (SRS TPL-FR-007 to 010): land cut into plots. The drawing is measured against the city's rules and the map, a draft is approved with some plots held
as security, each stage of works that passes a visit frees a share of them, and after the final release the plots go to Property Tax and the open spaces
to the city. A layout already approved on the state's portal is only taken in, and goes on from the works.
"""
import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core import tpl_layout as drawing
from app.core.module_kit import bad_request, counted, page, paginate, today
from app.core.tpl_calc import inr, months_after, sqm, worth
from app.core.tpl_charges import charge_lines
from app.db.session import get_read_db
from app.db.tpl_land_models import TplPlot
from app.db.tpl_models import TplCase

from .cases import (
    COMMON_ENDS, COMMON_WAITS, FIELD, HEAD, OFFICE, OWNER, PERSON, Act, Flow, charge, common_acts, details, inform, issue, keep, land_asks, land_of, move, new_case, pay_or, person_asks, refuse_act, register, row, section, send_back_act,
)
from .check import look_up
from .common import TplContext, day_te, day_text, get_setting, new_doc_no, note, tpl_context, ward_number, wards_of
from .forms import ask, option
from .handoff import hand_over, plots_of
from .uploads import keep_papers
from .visits import plan_visit, visit_act, waiting_visit

router = APIRouter()
P = TplPlot
MOST_PIECES = 600
HOW = [option("DRAW", "Draw equal plots for me", "సమాన ప్లాట్లు గీయండి", help="A first drawing from the sizes you give"), option("FILE", "I have the surveyor's drawing", "సర్వేయర్ డ్రాయింగ్ ఉంది", help="A GeoJSON file saved from the drawing")]


# ------------------------------------------------------------------------------------------------
# The drawing
# ------------------------------------------------------------------------------------------------

def _drawing_asks() -> List[Dict[str, Any]]:
    draw = {"how": "DRAW"}
    return [ask("how", "The plots", "choice", te="ప్లాట్లు", options=HOW, value="DRAW"),
            ask("frontM", "Width of a plot (m)", "number", te="ప్లాటు వెడల్పు (మీ.)", when=draw, min=3, max=60, value=9), ask("depthM", "Depth of a plot (m)", "number", te="ప్లాటు లోతు (మీ.)", when=draw, min=5, max=100, value=15),
            ask("roadM", "Width of the roads inside (m)", "number", te="లోపలి రోడ్ల వెడల్పు (మీ.)", when=draw, min=3, max=60, value=9),
            ask("drawing", "The drawing", "mapfile", te="డ్రాయింగ్", when={"how": "FILE"}, hint="Each shape has a plot_no and a kind: plot, road, open space or amenity. A road also has width_m.")]


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    from_state = {"from": "STATE"}
    office = [] if ctx.is_citizen else [ask("from", "Where it comes from", "choice", value="DESK", options=[option("DESK", "A new application at the counter"), option("STATE", "Already approved on the state's portal", help="It is only taken in here, and goes on from the works")]),
                                        ask("stateNo", "Number on the state's portal", when=from_state, min=3, max=80), ask("stateOn", "Approved on", "date", when=from_state, max="today")]
    return [*office, ask("name", "Name of the layout", te="లేఅవుట్ పేరు", min=3, max=120), *land_asks(hint="Give a number, or draw the land on the map below."), *_drawing_asks(), *person_asks(not ctx.is_citizen), ask("firm", "Company", te="సంస్థ", optional=True, max=150),
            ask("planner", "Licensed planner or surveyor", te="లైసెన్స్ పొందిన ప్లానర్ లేదా సర్వేయర్", min=3, max=150), ask("licenceNo", "Their licence number", te="వారి లైసెన్సు నంబరు", min=3, max=60), ask("papers", "Ownership papers", "files", te="యాజమాన్య పత్రాలు")]


async def _pieces(db: AsyncSession, ctx: TplContext, site: Dict[str, Any], v: Dict[str, Any], answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The plots, roads and open spaces: drawn here from the sizes given, or read from the surveyor's file."""
    if v["how"] == "FILE":
        out, problems = drawing.read_drawing(v["drawing"]["features"])
        if problems:
            raise bad_request("The drawing needs a change: " + "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else "") + ".")
    else:
        rules, road = await get_setting(db, ctx.tenant_id, "layout"), answer.get("road") or {}
        near = next((r["geometry"] for r in (answer.get("shapes") or {}).get("roads") or [] if r.get("key") == road.get("key")), None)
        to = _nearest_on(near, geo.middle(site)) if near else None
        try:
            out = drawing.draw_plots(site, float(v["frontM"]), float(v["depthM"]), float(v["roadM"]), rules["openSpacePercent"], rules["amenityPercent"], to)
        except ValueError as exc:
            raise bad_request(str(exc))
    if not any(p["kind"] == "PLOT" for p in out):
        raise bad_request("The drawing has no plots.")
    if len(out) > MOST_PIECES:
        raise bad_request(f"The drawing has {len(out)} pieces. Up to {MOST_PIECES} can be taken at once: send the layout in phases.")
    return out


def _nearest_on(line: Dict[str, Any], to: geo.Point) -> geo.Point:
    lines = [line["coordinates"]] if line["type"] == "LineString" else line["coordinates"]
    return min((geo.along(x, i / 40) for x in lines for i in range(41)), key=lambda p: geo.distance_m(p, to))


def keep_out(answer: Dict[str, Any]) -> List[Tuple[str, dict, float]]:
    """Protected areas nothing may be built in, with their distances, and only those the site touches."""
    drawn = {a.get("areaNo"): a for a in (answer.get("shapes") or {}).get("areas") or []}
    return [(a["name"], drawn[a["areaNo"]]["geometry"], float(a["limitM"])) for a in answer.get("areas") or [] if a["effect"] == "NO" and a["areaNo"] in drawn]


async def measured(db: AsyncSession, ctx: TplContext, site: Dict[str, Any], pieces: List[Dict[str, Any]], answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    road = answer.get("road") or {}
    wide = max(road.get("widthM") or 0, 0) or None
    out = drawing.measure(site, pieces, await get_setting(db, ctx.tenant_id, "layout"), wide, bool(road.get("approximate")), keep_out(answer))
    for t in answer.get("takes") or []:
        hit = [p["plotNo"] for p in pieces if p["kind"] == "PLOT" and _in_widening(p["geometry"], t, answer)]
        if hit:
            out.append(drawing.line("fail" if not t["approximate"] else "warn", "Road to be widened", "వెడల్పు చేయనున్న రోడ్డు", f"Plots {drawing.names_of(hit)} stand on land {t['road']} will take.", f"ప్లాట్లు {drawing.names_te(hit)}: {t['road']} వెడల్పుకు పోయే భూమిలో ఉన్నాయి.", "Road plan"))
    for land in answer.get("land") or []:
        if land["stops"]:
            out.append(drawing.line("warn" if land["approximate"] else "fail", "Land records", "భూమి రికార్డులు", f"Survey number {land['surveyNo']} is on record as {land['ownerName'].lower()}.", f"సర్వే నంబరు {land['surveyNo']} రికార్డుల్లో ప్రభుత్వ లేదా నిషేధిత భూమి.", "Land records"))
    return out


def _in_widening(plot: Dict[str, Any], take: Dict[str, Any], answer: Dict[str, Any]) -> bool:
    road = next((r for r in (answer.get("shapes") or {}).get("roads") or [] if r.get("key") == take["key"]), None)
    return bool(road) and geo.shape_gap_m(plot, road["geometry"]) < float(take["plannedWidthM"]) / 2 - 0.3


def put_pieces(db: AsyncSession, tenant_id: str, case_no: str, pieces: List[Dict[str, Any]]) -> None:
    for p in pieces:
        db.add(P(tenant_id=tenant_id, case_no=case_no, plot_no=p["plotNo"], kind=p["kind"], area_sqm=p["areaSqm"], width_m=p.get("widthM"), geometry=p["geometry"]))


def piece_dict(p: TplPlot) -> Dict[str, Any]:
    return {"plotNo": p.plot_no, "kind": p.kind, "areaSqm": float(p.area_sqm), "widthM": p.width_m, "geometry": p.geometry}


async def _land(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]):
    spot = await land_of(db, ctx, v)
    if spot.is_point:
        raise bad_request("Draw the land on the map: a layout needs its boundary.")
    return spot


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    spot = await _land(db, ctx, v)
    answer = await look_up(db, ctx.tenant_id, spot)
    pieces = await _pieces(db, ctx, spot.shape, v, answer)
    size, by, checks = geo.area_m2(spot.shape), drawing.totals(pieces, geo.area_m2(spot.shape)), await measured(db, ctx, spot.shape, pieces, answer)
    rules = await get_setting(db, ctx.tenant_id, "layout")
    taken_in = v.get("from") == "STATE"
    return {"rows": [{"label": "Land", "labelTe": "భూమి", "value": sqm(size)}, {"label": "Plots", "labelTe": "ప్లాట్లు", "value": f"{by['COUNT']} on {sqm(by['PLOT'])}"}, {"label": "Roads", "labelTe": "రోడ్లు", "value": sqm(by["ROAD"])},
                     {"label": "Open space", "labelTe": "ఖాళీ స్థలం", "value": f"{sqm(by['OPEN_SPACE'])}, {by['OPEN_SPACE'] / size * 100:.1f}%"}, *([] if taken_in else [{"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(worth(rules["scrutinyPerSqm"], size)), "strong": True}])],
            "warn": [f"{c['what']}: {c['text']}" for c in checks if c["state"] == "fail"], "warnTe": [f"{c['whatTe']}: {c['textTe']}" for c in checks if c["state"] == "fail"], "marked": [_mark(p) for p in pieces]}


def _mark(p: Dict[str, Any], held: bool = False) -> Dict[str, Any]:
    en, te = drawing.PIECE_NAMES[p["kind"]]
    label = f"{en} {p['plotNo']}" if p["kind"] == "PLOT" else en
    return {"id": p["plotNo"], "layer": "PLOT", "kind": p["kind"], "label": p["plotNo"] if p["kind"] == "PLOT" else "", "name": f"{label}, {sqm(p['areaSqm'])}" + (", held as security" if held else ""), "nameTe": f"{te} {p['plotNo']}, {p['areaSqm']:,.0f} చ.మీ.", "geometry": p["geometry"], "held": held}


# ------------------------------------------------------------------------------------------------
# The steps
# ------------------------------------------------------------------------------------------------

async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    spot = await _land(db, ctx, v)
    answer = await look_up(db, ctx.tenant_id, spot)
    pieces = await _pieces(db, ctx, spot.shape, v, answer)
    rules, taken_in = await get_setting(db, ctx.tenant_id, "layout"), v.get("from") == "STATE"
    more = {"name": v["name"], "planner": v["planner"], "licenceNo": v["licenceNo"], "how": v["how"], "works": {}}
    case = await new_case(db, ctx, "LAYOUT", title=v["name"], title_te=v["name"], state="OFFICE", spot=spot, v=v, more=more, source="STATE" if taken_in else None, source_no=v.get("stateNo"),
                          said=f"Taken in from the state's portal, approved there as {v.get('stateNo')}" if taken_in else None)
    put_pieces(db, ctx.tenant_id, case.case_no, pieces)
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "DEED", "Ownership papers")
    if taken_in:
        await db.flush()
        held = drawing.pick_mortgage([p for p in pieces if p["kind"] == "PLOT"], rules["mortgagePercent"])
        for p in await plots_of(db, ctx.tenant_id, case.case_no, "PLOT"):
            p.mortgaged = p.plot_no in held
        keep(case, draftOn=v["stateOn"], draftNo=v["stateNo"])
        await move(db, ctx, case, "WORKS", days=int(rules["worksMonths"]) * 30)
        return case
    await charge(db, ctx, case, "LAYOUT_FEE", worth(rules["scrutinyPerSqm"], geo.area_m2(spot.shape)), f"Scrutiny of the layout: {sqm(geo.area_m2(spot.shape))} at Rs {rules['scrutinyPerSqm']:g}")
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _redraw(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    answer = await look_up(db, ctx.tenant_id, _spot(case))
    pieces = await _pieces(db, ctx, case.geometry, v, answer)
    for p in await plots_of(db, ctx.tenant_id, case.case_no):
        await db.delete(p)
    await db.flush()
    put_pieces(db, ctx.tenant_id, case.case_no, pieces)
    keep(case, how=v["how"])
    await move(db, ctx, case, "OFFICE")
    note(db, ctx, "CASE", case.case_no, f"New drawing sent: {v['answer']}", te=f"కొత్త డ్రాయింగ్ పంపారు: {v['answer']}")
    return "The new drawing is with the planning office."


def _spot(case: TplCase):
    from .cases import spot_of
    return spot_of(case)


async def _redraw_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    return [*_drawing_asks(), ask("answer", "What you changed", "long", te="మార్చినది", min=3, max=1000)]


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    if case.state not in ("PAY", "OFFICE", "HEAD", "SENT_BACK"):
        return []
    return await measured(db, ctx, case.geometry, [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)], await look_up(db, ctx.tenant_id, _spot(case)))


async def _recommend_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    plots, rules = await plots_of(db, ctx.tenant_id, case.case_no, "PLOT"), await get_setting(db, ctx.tenant_id, "layout")
    fails = [c for c in await _checks(db, ctx, case) if c["state"] == "fail"]
    out = [ask("mortgage", "Plots held until the works are done", "many", options=[option(p.plot_no, f"{p.plot_no}, {sqm(p.area_sqm)}") for p in plots], value=drawing.pick_mortgage([piece_dict(p) for p in plots], rules["mortgagePercent"]),
               hint=f"At least {rules['mortgagePercent']:g}% of the plotted area"), ask("conditions", "Conditions", "long", optional=True, max=2000, hint="The developer reads these on the draft approval.")]
    if fails:
        out.append(ask("why", "Why it can go on although a check failed", "long", min=15, max=1000, hint=", ".join(c["what"] for c in fails)))
    return out


async def _recommend(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    plots, rules = await plots_of(db, ctx.tenant_id, case.case_no, "PLOT"), await get_setting(db, ctx.tenant_id, "layout")
    share = sum(float(p.area_sqm) for p in plots if p.plot_no in v["mortgage"]) / sum(float(p.area_sqm) for p in plots) * 100
    if share < float(rules["mortgagePercent"]) - 0.01:
        raise bad_request(f"The plots chosen are {share:.1f}% of the plotted area. Hold at least {rules['mortgagePercent']:g}%.")
    if len(v["mortgage"]) == len(plots):
        raise bad_request("Leave some plots free to be sold.")
    for p in plots:
        p.mortgaged = p.plot_no in v["mortgage"]
    keep(case, conditions=v.get("conditions"), although=v.get("why"), adviceBy=ctx.username)
    await move(db, ctx, case, "HEAD")
    note(db, ctx, "CASE", case.case_no, f"Recommended for draft approval, {counted(len(v['mortgage']), 'plot')} to be held as security" + (f". Although a check failed: {v['why']}" if v.get("why") else ""), public=False)
    return "Sent to the Commissioner."


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    rules, size = await get_setting(db, ctx.tenant_id, "layout"), geo.area_m2(case.geometry)
    pieces = [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)]
    short = drawing.short_open_space(pieces, size, rules["openSpacePercent"])
    for x in charge_lines(await get_setting(db, ctx.tenant_id, "charges"), "LAYOUT", size, "RESIDENTIAL", short):
        await charge(db, ctx, case, x.component, x.amount, f"{x.text}: {x.how}")
    keep(case, draftBy=ctx.username, draftRemark=v.get("remark"))
    note(db, ctx, "CASE", case.case_no, "Draft layout approved by the Commissioner", te="కమిషనర్ ముసాయిదా లేఅవుట్‌ను ఆమోదించారు")
    if await pay_or(db, ctx, case, "WORKS", at="CHARGES"):
        await inform(db, case, "CHARGES", f"Your layout {case.case_no} is approved as a draft. Pay the charges to get the approval and start the works.", f"మీ లేఅవుట్ {case.case_no} ముసాయిదా ఆమోదం పొందింది. ఛార్జీలు చెల్లించి పనులు ప్రారంభించండి.")
        return "Approved. The developer has been told what to pay."
    await _to_works(db, ctx, case)
    return f"Approved. Draft approval {case.document_no} issued."


async def _to_works(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """The draft approval: works may start, plots held as security may not be sold."""
    months = int((await get_setting(db, ctx.tenant_id, "layout"))["worksMonths"])
    issue(case, await new_doc_no(db, ctx.tenant_id, "TLA", "layout-draft"), months_after(today(), months))
    keep(case, draftNo=case.document_no, draftOn=today())
    await move(db, ctx, case, "WORKS")
    case.due_on = case.valid_until
    note(db, ctx, "CASE", case.case_no, f"Draft approval {case.document_no} issued. Finish the works by {day_text(case.valid_until)}", te=f"ముసాయిదా ఆమోదం {case.document_no} జారీ. {day_te(case.valid_until)} లోపు పనులు పూర్తి చేయండి")


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
    elif case.state == "CHARGES":
        await _to_works(db, ctx, case)
        await inform(db, case, "DRAFT_OUT", f"Draft approval {case.document_no} of your layout is ready. Tell us as each stage of works is done.", f"మీ లేఅవుట్ ముసాయిదా ఆమోదం {case.document_no} సిద్ధం. ఒక్కో దశ పని పూర్తయ్యాక తెలియజేయండి.")


# works, and the plots they free

async def _stages(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    done = details(case).get("works") or {}
    return [{**w, "state": "WAITING", **(done.get(w["code"]) or {})} for w in (await get_setting(db, ctx.tenant_id, "layout"))["works"]]


async def _report_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    left = [w for w in await _stages(db, ctx, case) if w["state"] in ("WAITING", "FAILED")]
    return [ask("stages", "What is finished", "many", te="పూర్తయిన పనులు", options=[option(w["code"], w["name"], w.get("nameTe")) for w in left]), ask("note", "Anything the inspector should know", "long", te="ఇన్‌స్పెక్టర్ తెలుసుకోవాల్సినవి", optional=True, max=1000), ask("photos", "Photos of the works", "files", te="పనుల ఫోటోలు", optional=True)]


async def _nothing_left(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    return None if any(w["state"] in ("WAITING", "FAILED") for w in await _stages(db, ctx, case)) else "All works are reported."


async def _report(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    works, names = details(case).get("works") or {}, {w["code"]: w for w in await _stages(db, ctx, case)}
    if not v["stages"]:
        raise bad_request("Tick what is finished.")
    for code in v["stages"]:
        works[code] = {"state": "TO_CHECK", "on": today()}
    keep(case, works=works)
    keep_papers(db, ctx, "CASE", case.case_no, v.get("photos"), "WORKS", "Photos of the works")
    said = ", ".join(names[c]["name"].lower() for c in v["stages"])
    note(db, ctx, "CASE", case.case_no, f"Works reported finished: {said}" + (f". {v['note']}" if v.get("note") else ""), te=f"పూర్తయిన పనులు: {', '.join(names[c].get('nameTe') or names[c]['name'] for c in v['stages'])}")
    if not await waiting_visit(db, ctx.tenant_id, case.case_no):
        await plan_visit(db, ctx, case, "WORKS", today() + datetime.timedelta(days=3), None, f"Check the works: {case.title}")
    case.waits_for = FIELD
    return "The building inspector will come and look."


async def _visit_asks(db: AsyncSession, ctx: TplContext, case: TplCase, purpose: str) -> List[Dict[str, Any]]:
    if purpose != "WORKS":
        return []
    out = []
    for w in await _stages(db, ctx, case):
        if w["state"] == "TO_CHECK":
            out += [ask(f"stage_{w['code']}", w["name"], "choice", options=[option("PASS", "Done as approved"), option("FAIL", "Not yet")]), ask(f"left_{w['code']}", f"{w['name']}: what is left", "long", when={f"stage_{w['code']}": "FAIL"}, min=5, max=500)]
    return out


async def _visited(db: AsyncSession, ctx: TplContext, case: TplCase, visit: Any, found: Dict[str, Any]) -> Optional[str]:
    works, names = details(case).get("works") or {}, {w["code"]: w for w in await _stages(db, ctx, case)}
    passed, failed = [], []
    for code, w in names.items():
        said = found.get(f"stage_{code}")
        if said:
            works[code] = {"state": "PASSED" if said == "PASS" else "FAILED", "on": today(), "visitNo": visit.visit_no, "left": found.get(f"left_{code}")}
            (passed if said == "PASS" else failed).append(w)
    if not passed and not failed:
        return None
    keep(case, works=works)
    case.waits_for = OFFICE if passed else PERSON
    parts = ([f"passed: {', '.join(w['name'].lower() for w in passed)}"] if passed else []) + ([f"not yet: {', '.join(w['name'].lower() for w in failed)}"] if failed else [])
    note(db, ctx, "CASE", case.case_no, "Works checked, " + "; ".join(parts), te=f"పనులు పరిశీలించారు: {len(passed)} ఆమోదం, {len(failed)} మిగిలి ఉన్నాయి")
    await inform(db, case, "WORKS_CHECKED", f"The works of layout {case.case_no} were checked, {'; '.join(parts)}.", f"లేఅవుట్ {case.case_no} పనులు పరిశీలించారు: {len(passed)} ఆమోదం, {len(failed)} మిగిలి ఉన్నాయి.")
    return "Reported. " + ("The office can now release plots." if passed else "The developer has been told what is left.")


async def _held(db: AsyncSession, ctx: TplContext, case: TplCase) -> Tuple[List[TplPlot], List[str]]:
    """The plots held as security, and those the works passed so far allow to be released."""
    held = [p for p in await plots_of(db, ctx.tenant_id, case.case_no, "PLOT") if p.mortgaged]
    freed = sum(float(w["freesPercent"]) for w in await _stages(db, ctx, case) if w["state"] == "PASSED")
    return held, drawing.may_release([piece_dict(p) for p in held], [p.plot_no for p in held if p.released_on], freed)


async def _release_locked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    held, may = await _held(db, ctx, case)
    if all(p.released_on for p in held):
        return "Every plot is released."
    return None if may else "No more plots can be released before another stage of works passes."


async def _release_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    held, may = await _held(db, ctx, case)
    size = {p.plot_no: p.area_sqm for p in held}
    return [ask("plots", "Plots to release", "many", options=[option(no, f"{no}, {sqm(size[no])}") for no in may], value=may, hint="As many as the works passed so far allow")]


async def _release(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    if not v["plots"]:
        raise bad_request("Choose the plots to release.")
    held, _ = await _held(db, ctx, case)
    for p in held:
        if p.plot_no in v["plots"]:
            p.released_on = today()
    case.waits_for = OFFICE if not await _deed_locked(db, ctx, case) else PERSON
    names = drawing.names_of(v["plots"])
    note(db, ctx, "CASE", case.case_no, f"Plots released from security: {names}", te=f"తాకట్టు నుండి విడుదలైన ప్లాట్లు: {drawing.names_te(v['plots'])}")
    await inform(db, case, "PLOTS_FREE", f"Layout {case.case_no}: plots {names} are released and may be sold.", f"లేఅవుట్ {case.case_no}: ప్లాట్లు {drawing.names_te(v['plots'])} విడుదలయ్యాయి, అమ్ముకోవచ్చు.")
    return f"{counted(len(v['plots']), 'plot')} released."


# the city's own share, and the end

async def _deed_locked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    left = [w["name"].lower() for w in await _stages(db, ctx, case) if w["state"] != "PASSED"]
    return f"Still to pass: {', '.join(left)}." if left else None


async def _deed(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    """Roads, open spaces and sites for public use become the city's by one registered deed."""
    given = [p for p in await plots_of(db, ctx.tenant_id, case.case_no) if p.kind in drawing.GIVEN]
    for p in given:
        p.deed_no, p.deed_on = v["deedNo"], v["deedOn"]
    keep_papers(db, ctx, "CASE", case.case_no, v["papers"], "GIFT_DEED", f"Deed {v['deedNo']} to the city")
    keep(case, deedNo=v["deedNo"], deedOn=v["deedOn"])
    await move(db, ctx, case, "FINAL")
    note(db, ctx, "CASE", case.case_no, f"Roads and open spaces given to the city by deed {v['deedNo']}: {sqm(sum(float(p.area_sqm) for p in given))}", te=f"రోడ్లు, ఖాళీ స్థలాలు నగరానికి అప్పగించారు: దస్తావేజు {v['deedNo']}")
    return "Recorded. The Commissioner can now release the layout."


async def _final(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    d, pieces = details(case), await plots_of(db, ctx.tenant_id, case.case_no)
    for p in pieces:
        if p.mortgaged and not p.released_on:
            p.released_on = today()
    issue(case, await new_doc_no(db, ctx.tenant_id, "TLF", "layout-final"))
    keep(case, finalBy=ctx.username)
    case.state, case.waits_for, case.due_on, case.closed_on = "DONE", "NONE", None, today()
    plots = [p for p in pieces if p.kind == "PLOT"]
    await hand_over(db, ctx, "PTX", "PLOTS", case.case_no, f"{counted(len(plots), 'plot')} of {d['name']}", case_no=case.case_no, ward_id=case.ward_id, details={"upin": case.upin, "name": d["name"]})
    for kind, module in (("OPEN_SPACE", "PRK"), ("AMENITY", "MPM")):
        for p in (x for x in pieces if x.kind == kind):
            await hand_over(db, ctx, module, "OPEN_SPACE", f"{case.case_no}/{p.plot_no}", f"{drawing.PIECE_NAMES[kind][0]} {p.plot_no} of {d['name']}, {sqm(p.area_sqm)}", case_no=case.case_no, ward_id=case.ward_id,
                            details={"deedNo": p.deed_no, "deedOn": p.deed_on, "areaSqm": float(p.area_sqm), "geometry": p.geometry})
    note(db, ctx, "CASE", case.case_no, f"Final layout {case.document_no} released. Every plot may be sold", te=f"తుది లేఅవుట్ {case.document_no} విడుదల. అన్ని ప్లాట్లు అమ్ముకోవచ్చు")
    await inform(db, case, "LAYOUT_OUT", f"Your layout {d['name']} is finally approved: {case.document_no}, code {case.document_code}.", f"మీ లేఅవుట్ {d['name']} తుది ఆమోదం పొందింది: {case.document_no}, కోడ్ {case.document_code}.")
    return f"Final layout {case.document_no} released. The plots go to Property Tax."


# ------------------------------------------------------------------------------------------------
# What the page shows
# ------------------------------------------------------------------------------------------------

async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, pieces = details(case), [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)]
    size = geo.area_m2(case.geometry) if case.geometry else float(case.area_sqm or 0)
    by = drawing.totals(pieces, size)
    share = lambda k: f"{sqm(by[k])}, {by[k] / size * 100:.1f}%" if size and by[k] else None  # noqa: E731
    day = lambda k: day_text(datetime.date.fromisoformat(d[k])) if d.get(k) else None  # noqa: E731
    return [section("The layout", [row("Land", sqm(size), "భూమి"), row("Plots", f"{by['COUNT']} on {sqm(by['PLOT'])}", "ప్లాట్లు"), row("Roads", share("ROAD"), "రోడ్లు"), row("Open space", share("OPEN_SPACE"), "ఖాళీ స్థలం"), row("Sites for public use", share("AMENITY"), "ప్రజా అవసరాల స్థలాలు"),
                                   row("Planner or surveyor", f"{d.get('planner')}, licence {d.get('licenceNo')}", "ప్లానర్ లేదా సర్వేయర్"), row("Address", case.address, "చిరునామా"), row("On the state's portal", case.source_no if case.source == "STATE" else None, "రాష్ట్ర పోర్టల్ నంబరు")], "లేఅవుట్"),
            section("What was decided", [row("Conditions", d.get("conditions"), "షరతులు"), row("Draft approval", d.get("draftNo") and f"{d['draftNo']}, {day('draftOn')}", "ముసాయిదా ఆమోదం"), row("Deed to the city", d.get("deedNo") and f"{d['deedNo']}, {day('deedOn')}", "నగరానికి దస్తావేజు"),
                                         row("Although a check failed", None if ctx.is_citizen else d.get("although"))], "నిర్ణయించినది")]


def held(p: TplPlot) -> bool:
    """Kept by the city as security until the works are done."""
    return bool(p.mortgaged and not p.released_on)


async def _extra(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    pieces = await plots_of(db, ctx.tenant_id, case.case_no)
    out: Dict[str, Any] = {"marked": [_mark(piece_dict(p), held(p)) for p in pieces if p.geometry],
                           "plots": [{**{k: v for k, v in piece_dict(p).items() if k != "geometry"}, "kindText": drawing.PIECE_NAMES[p.kind][0], "kindTextTe": drawing.PIECE_NAMES[p.kind][1], "held": held(p), "releasedOn": p.released_on, "upin": p.upin, "deedNo": p.deed_no} for p in pieces]}
    if case.state in ("WORKS", "FINAL", "DONE"):
        out["works"] = await _stages(db, ctx, case)
    return out


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d, pieces = details(case), [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)]
    final, size = case.state == "DONE", geo.area_m2(case.geometry)
    by = drawing.totals(pieces, size)
    held = [p.plot_no for p in await plots_of(db, ctx.tenant_id, case.case_no, "PLOT") if p.mortgaged and not p.released_on]
    return {"title": "Final layout approval" if final else "Draft layout approval", "titleTe": "తుది లేఅవుట్ ఆమోదం" if final else "ముసాయిదా లేఅవుట్ ఆమోదం",
            "says": f"The layout {d['name']} is approved{'. The works are done and every plot may be sold.' if final else '. The developer may start the works. Plots held as security may not be sold before they are released.'}",
            "rows": [row("Land", sqm(size), "భూమి"), row("Plots", f"{by['COUNT']} on {sqm(by['PLOT'])}", "ప్లాట్లు"), row("Roads", sqm(by["ROAD"]), "రోడ్లు"), row("Open space", sqm(by["OPEN_SPACE"]), "ఖాళీ స్థలం"), row("Sites for public use", sqm(by["AMENITY"]), "ప్రజా అవసరాల స్థలాలు"),
                     row("Planner or surveyor", f"{d['planner']}, licence {d['licenceNo']}"), *([row("Deed to the city", d.get("deedNo"))] if final else [row("Held as security", drawing.names_of(held, 40))]), *([row("Conditions", d["conditions"])] if d.get("conditions") else [])],
            "marked": [_mark(p) for p in pieces], "signedBy": d.get("finalBy") if final else d.get("draftBy"), "notes": ["Each building still needs its own building permission."] + (["Some shapes on the map are approximate. A survey settles any doubt."] if case.is_approximate else [])}


register(Flow(
    "LAYOUT", "TLP", "Layout", "లేఅవుట్", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("HEAD", "Draft approval", "ముసాయిదా ఆమోదం"), ("CHARGES", "Pay the charges", "ఛార్జీలు చెల్లించండి"), ("WORKS", "Works on site", "అభివృద్ధి పనులు"),
           ("FINAL", "Final release", "తుది విడుదల"), ("DONE", "Approved", "ఆమోదించబడింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "LAYOUT"), "HEAD": (HEAD, "CERTIFICATE"), "CHARGES": ("PERSON", "PAY"), "WORKS": ("PERSON", None), "FINAL": (HEAD, "WORKS")},
    open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks, extra=_extra, paper=_paper, preview=_preview, preview_of=("land", "how", "frontM", "depthM", "roadM", "drawing"), visit_asks=_visit_asks, visited=_visited,
    acts=[Act("RECOMMEND", "Recommend approval", ("OFFICE",), "cases.work", _recommend, _recommend_asks, "main"), Act("APPROVE", "Approve the draft", ("HEAD",), "cases.approve", _approve, (ask("remark", "Remark", "long", optional=True, max=1000),), "main", intro="Works may start once the charges are paid. The plots held as security cannot be sold before they are released."),
          Act("REPORT_WORKS", "Report finished works", ("WORKS",), OWNER, _report, _report_asks, "main", locked=_nothing_left, te="పూర్తయిన పనులు తెలపండి"), Act("RELEASE", "Release plots", ("WORKS",), "cases.work", _release, _release_asks, "main", locked=_release_locked),
          Act("DEED", "Record the deed to the city", ("WORKS",), "cases.work", _deed, (ask("deedNo", "Registered deed number", min=3, max=80), ask("deedOn", "Registered on", "date", max="today"), ask("papers", "The deed", "files")), locked=_deed_locked,
              intro="One registered deed gives the city the roads, the open spaces and the sites for public use."),
          Act("FINAL", "Release the final layout", ("FINAL",), "cases.approve", _final, (), "main", intro="Every plot still held is released, the plots go to Property Tax and the open spaces to the city."),
          Act("REDRAW", "Send a new drawing", ("SENT_BACK",), OWNER, _redraw, _redraw_asks, te="కొత్త డ్రాయింగ్ పంపండి"), visit_act("OFFICE"), send_back_act("OFFICE"), refuse_act("OFFICE"), refuse_act("HEAD", who="cases.approve"), *common_acts("PAY", "OFFICE", "HEAD")],
    about="Land divided into plots with roads and open spaces.", about_te="భూమిని రోడ్లు, ఖాళీ స్థలాలతో ప్లాట్లుగా విభజించడం."))


# ------------------------------------------------------------------------------------------------
# The list buyers look at
# ------------------------------------------------------------------------------------------------

PUBLIC_STATES = {"WORKS": "Draft approved, works going on", "FINAL": "Works done, final release next", "DONE": "Finally approved"}
PUBLIC_STATES_TE = {"WORKS": "ముసాయిదా ఆమోదం, పనులు జరుగుతున్నాయి", "FINAL": "పనులు పూర్తి, తుది విడుదల తర్వాత", "DONE": "తుది ఆమోదం"}


async def layout_list(db: AsyncSession, tenant_id: str, search: Optional[str], state: Optional[str], skip: int, limit: int) -> Dict[str, Any]:
    """Approved layouts with their plots, for buyers: the plots held as security are named. Nothing about the developer's phone or papers."""
    C = TplCase
    base = select(C).where(C.tenant_id == tenant_id, C.kind == "LAYOUT", C.state.in_(PUBLIC_STATES))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(C.title.ilike(like), C.case_no.ilike(like), C.document_no.ilike(like), C.address.ilike(like), C.survey_no.ilike(like), C.firm.ilike(like)))
    counts = {"all": 0, "DONE": 0, "WORKS": 0, "FINAL": 0}
    for s, n in (await db.execute(base.with_only_columns(C.state, func.count()).group_by(C.state))).all():
        counts[s] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(C.state == state) if state in PUBLIC_STATES else base).order_by(C.issued_on.desc(), C.case_no.desc()), skip, limit)
    cases, wards = [c for c, in rows], await wards_of(db, tenant_id)
    plots: Dict[str, List[TplPlot]] = {}
    for p in (await db.execute(select(P).where(P.tenant_id == tenant_id, P.case_no.in_([c.case_no for c in cases])))).scalars().all() if cases else []:
        plots.setdefault(p.case_no, []).append(p)
    out = []
    for c in cases:
        mine, d = plots.get(c.case_no, []), details(c)
        sold = [p for p in mine if p.kind == "PLOT"]
        kept = sorted((p.plot_no for p in sold if held(p)), key=lambda x: (len(x), x))
        out.append({"caseNo": c.case_no, "name": c.title, "by": c.firm or None, "wardNumber": ward_number(wards, c.ward_id), "address": c.address, "surveyNo": c.survey_no, "areaSqm": c.area_sqm, "state": c.state, "stateText": PUBLIC_STATES[c.state], "stateTextTe": PUBLIC_STATES_TE[c.state], "documentNo": c.document_no or d.get("draftNo"),
                    "issuedOn": c.issued_on or d.get("draftOn"), "plots": len(sold), "held": kept, "openSpaceSqm": round(sum(float(p.area_sqm) for p in mine if p.kind == "OPEN_SPACE"), 1), "latitude": c.latitude, "longitude": c.longitude})
    return {**page(out, total, skip, limit), "counts": counts}


@router.get("/layouts")
async def layouts(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("check.use")
    return await layout_list(db, ctx.tenant_id, search, state, skip, limit)
