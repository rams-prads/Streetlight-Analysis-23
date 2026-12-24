"""
Splitting and joining plots (SRS TPL-FR-010): the pieces are drawn and measured here, and Property Tax opens the new properties with their outlines, sizes and
addresses filled in, so nobody types them again.
"""
from typing import Any, Dict, List, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core import tpl_layout as drawing
from app.core.module_kit import bad_request, today
from app.core.tpl_calc import inr, metres, sqm
from app.core.tpl_charges import charge_lines, total
from app.db.tpl_models import TplCase

from .cases import COMMON_ENDS, COMMON_WAITS, OFFICE, Act, Flow, charge, common_acts, details, inform, issue, keep, move, new_case, pay_or, person_asks, refuse_act, register, row, section, send_back_act, spot_of
from .check import Spot, find_spot, look_up
from .common import TplContext, get_setting, new_doc_no, note
from .forms import ask, option
from .handoff import hand_over, plots_of
from .layouts import _mark, piece_dict, put_pieces
from .uploads import keep_papers
from .visits import visit_act

WHAT = [option("EQUAL", "Split into equal parts", "సమాన భాగాలుగా విభజించడం"), option("LINE", "Split along a line I draw", "నేను గీసిన గీత వెంట విభజించడం"), option("JOIN", "Join plots into one", "ప్లాట్లను కలపడం")]


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    one = {"what": ("EQUAL", "LINE")}
    return [ask("what", "What you want", "choice", te="మీకు కావాల్సినది", options=WHAT, value="EQUAL"), ask("number", "Property or survey number", te="ఆస్తి లేదా సర్వే నంబరు", when=one, min=2, max=80, hint="The plot must be on the map with its boundary."),
            ask("parts", "How many parts", "number", te="ఎన్ని భాగాలు", when={"what": "EQUAL"}, min=2, max=20, value=2), ask("line", "The line to cut along", "shape", te="విభజించే గీత", shape="line", when={"what": "LINE"}, hint="Start and end the line outside the plot."),
            ask("numbers", "Property or survey numbers to join", "long", te="కలపాల్సిన నంబర్లు", when={"what": "JOIN"}, min=5, max=500, hint="With commas between them"), *person_asks(not ctx.is_citizen), ask("papers", "Ownership papers", "files", te="యాజమాన్య పత్రాలు")]


async def _whole(db: AsyncSession, ctx: TplContext, no: str) -> Spot:
    spot = await find_spot(db, ctx.tenant_id, number=no)
    if spot.is_point:
        raise bad_request(f"The boundary of {no} is not on the map yet. Ask for a survey first.")
    return spot


async def _work_out(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Tuple[Spot, List[Dict[str, Any]], List[str]]:
    """The land, the new plots on it and the property numbers they come from."""
    if v["what"] == "JOIN":
        numbers = list(dict.fromkeys(x.strip() for x in v["numbers"].replace("\n", ",").split(",") if x.strip()))
        if not 2 <= len(numbers) <= 10:
            raise bad_request("Give two to ten numbers, with commas between them.")
        spots = [await _whole(db, ctx, no) for no in numbers]
        if len({s.ward_id for s in spots}) > 1:
            raise bad_request("The plots are in different wards. They cannot be joined.")
        shape, touching = geo.join_polygons([s.shape for s in spots])
        if not touching:
            raise bad_request("These plots do not touch each other on the map.")
        spot = Spot(shape, any(s.approximate for s in spots), None, None, None, ", ".join(s.survey_no for s in spots if s.survey_no) or None, spots[0].ward_id, spots[0].address)
        return spot, [{"plotNo": "1", "kind": "PLOT", "geometry": shape, "areaSqm": round(geo.area_m2(shape), 2)}], [s.upin for s in spots if s.upin]
    spot = await _whole(db, ctx, v["number"])
    try:
        shapes = drawing.cut_equal(spot.shape, int(v["parts"])) if v["what"] == "EQUAL" else geo.split_polygon(spot.shape, tuple(v["line"]["coordinates"][0][:2]), tuple(v["line"]["coordinates"][-1][:2]))
    except ValueError as exc:
        raise bad_request(str(exc))
    if len(shapes) < 2:
        raise bad_request("The line does not cut the plot. Start and end it outside the plot.")
    return spot, [{"plotNo": str(i), "kind": "PLOT", "geometry": s, "areaSqm": round(geo.area_m2(s), 2)} for i, s in enumerate(shapes, start=1)], [spot.upin] if spot.upin else []


async def _measured(db: AsyncSession, ctx: TplContext, site: Spot, pieces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rules, answer, out = await get_setting(db, ctx.tenant_id, "plots"), await look_up(db, ctx.tenant_id, site), []
    small = [p["plotNo"] for p in pieces if p["areaSqm"] < float(rules["leastPlotSqm"]) - 0.5]
    out.append(drawing.line("fail" if small else "ok", "Plot sizes", "ప్లాట్ల పరిమాణం", f"Part {drawing.names_of(small)} {'is' if len(small) == 1 else 'are'} smaller than {sqm(rules['leastPlotSqm'])}." if small else f"Each part is {sqm(rules['leastPlotSqm'])} or more.",
                            f"భాగం {drawing.names_te(small)}: {rules['leastPlotSqm']:g} చ.మీ. కంటే చిన్నది." if small else f"ప్రతి భాగం {rules['leastPlotSqm']:g} చ.మీ. లేదా ఎక్కువ.", "Rules for splitting plots"))
    road = answer.get("road")
    if not road or not road.get("widthM"):
        out.append(drawing.line("warn", "Way to each plot", "ప్రతి ప్లాటుకు దారి", "The plan shows no road here. See on site how each part is reached.", "ప్రణాళికలో ఇక్కడ రోడ్డు లేదు. స్థలంలో పరిశీలించండి.", "Rules for splitting plots"))
        return out
    rough = bool(road["approximate"]) or site.approximate
    ok = road["widthM"] >= float(rules["leastRoadM"]) - 0.05
    out.append(drawing.line("ok" if ok else "warn" if rough else "fail", "Road", "రోడ్డు", f"{road.get('name') or 'The road'} is {'about ' if rough else ''}{metres(road['widthM'])} wide; {metres(rules['leastRoadM'])} is needed.", f"రోడ్డు వెడల్పు {road['widthM']:g} మీ.; {rules['leastRoadM']:g} మీ. కావాలి.", "Rules for splitting plots"))
    shapes = [r["geometry"] for r in answer["shapes"]["roads"] if r.get("geometry")]
    # a drawn plot often stands a little back from the drawn road: a side counts when it is as near as the whole plot is
    ways = [(g, geo.shape_gap_m(site.shape, g) + 2.0) for g in shapes if geo.shape_gap_m(site.shape, g) <= road["awayM"] + 12]
    fronts = {p["plotNo"]: drawing.front_on(p["geometry"], ways) for p in pieces}
    shut = [no for no, w in fronts.items() if w < 1]
    narrow = [no for no, w in fronts.items() if 1 <= w < float(rules["leastFrontM"]) - 0.1]
    bad = "warn" if rough else "fail"
    out.append(drawing.line(bad if shut or narrow else "ok", "Way to each plot", "ప్రతి ప్లాటుకు దారి", f"Part {drawing.names_of(shut)} would have no road. It needs a passage." if shut else f"Part {drawing.names_of(narrow)} would have less than {metres(rules['leastFrontM'])} on the road." if narrow else "Every part is on a road.",
                            f"భాగం {drawing.names_te(shut)}కు రోడ్డు ఉండదు." if shut else f"భాగం {drawing.names_te(narrow)}: రోడ్డు వైపు {rules['leastFrontM']:g} మీ. కంటే తక్కువ." if narrow else "ప్రతి భాగానికి రోడ్డు ఉంది.", "Rules for splitting plots"))
    return out


async def _lines(db: AsyncSession, ctx: TplContext, size: float):
    return charge_lines(await get_setting(db, ctx.tenant_id, "charges"), "PLOTS", size)


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    if v["what"] == "LINE" and not v.get("line"):  # the plot is shown first, so that a line can be drawn across it
        spot = await _whole(db, ctx, v["number"])
        return {"rows": [{"label": "The plot now", "labelTe": "ఇప్పటి ప్లాటు", "value": sqm(geo.area_m2(spot.shape))}], "marked": [_mark({"plotNo": "", "kind": "PLOT", "geometry": spot.shape, "areaSqm": geo.area_m2(spot.shape)})]}
    spot, pieces, _ = await _work_out(db, ctx, v)
    checks, fee = await _measured(db, ctx, spot, pieces), (await get_setting(db, ctx.tenant_id, "plots"))["fee"]
    return {"rows": [*[{"label": f"Part {p['plotNo']}" if len(pieces) > 1 else "Joined plot", "labelTe": f"భాగం {p['plotNo']}" if len(pieces) > 1 else "కలిపిన ప్లాటు", "value": sqm(p["areaSqm"])} for p in pieces], {"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(fee), "strong": True},
                     {"label": "To pay if it is approved", "labelTe": "ఆమోదిస్తే చెల్లించాలి", "value": inr(total(await _lines(db, ctx, geo.area_m2(spot.shape))))}],
            "warn": [f"{c['what']}: {c['text']}" for c in checks if c["state"] == "fail"], "warnTe": [f"{c['whatTe']}: {c['textTe']}" for c in checks if c["state"] == "fail"], "marked": [_mark(p) for p in pieces]}


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    spot, pieces, upins = await _work_out(db, ctx, v)
    join = v["what"] == "JOIN"
    what = ", ".join(upins) or spot.survey_no or v.get("number") or "the plots"
    case = await new_case(db, ctx, "PLOTS", title=f"Join {what}" if join else f"Split {what} into {len(pieces)}", title_te=f"{what}: కలపడం" if join else f"{what}: {len(pieces)} భాగాలుగా విభజన", state="OFFICE", spot=spot, v=v, more={"what": v["what"], "upins": upins, "join": join})
    put_pieces(db, ctx.tenant_id, case.case_no, pieces)
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "DEED", "Ownership papers")
    await charge(db, ctx, case, "LAYOUT_FEE", (await get_setting(db, ctx.tenant_id, "plots"))["fee"], "Fee for joining plots" if join else "Fee for splitting a plot")
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    if case.state not in ("PAY", "OFFICE", "SENT_BACK"):
        return []
    return await _measured(db, ctx, spot_of(case), [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)])


async def _approve_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    fails = [c["what"] for c in await _checks(db, ctx, case) if c["state"] == "fail"]
    return [ask("remark", "Remark", "long", optional=True, max=1000), *([ask("why", "Why it can go on although a check failed", "long", min=15, max=1000, hint=", ".join(fails))] if fails else [])]


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    for x in await _lines(db, ctx, geo.area_m2(case.geometry)):
        await charge(db, ctx, case, x.component, x.amount, f"{x.text}: {x.how}")
    keep(case, remark=v.get("remark"), although=v.get("why"), signedBy=ctx.username)
    note(db, ctx, "CASE", case.case_no, "Approved by the planning office", te="ప్రణాళికా కార్యాలయం ఆమోదించింది")
    if v.get("why"):
        note(db, ctx, "CASE", case.case_no, f"Approved although a check failed: {v['why']}", public=False)
    if await pay_or(db, ctx, case, "DONE", at="CHARGES"):
        await inform(db, case, "CHARGES", f"{case.case_no} is approved. Pay the charge and the proceedings are ready.", f"{case.case_no} ఆమోదం పొందింది. ఛార్జీ చెల్లిస్తే ఉత్తర్వు సిద్ధమవుతుంది.")
        return "Approved. The applicant has been told what to pay."
    await _finish(db, ctx, case)
    return f"Approved. Proceedings {case.document_no} issued."


async def _finish(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    d = details(case)
    issue(case, await new_doc_no(db, ctx.tenant_id, "TSP", "plots-order"))
    case.state, case.waits_for, case.due_on, case.closed_on = "DONE", "NONE", None, today()
    if d["upins"] and (not d["join"] or len(d["upins"]) > 1):
        n = len(await plots_of(db, ctx.tenant_id, case.case_no))
        await hand_over(db, ctx, "PTX", "MERGE" if d["join"] else "SPLIT", case.case_no, f"Join {', '.join(d['upins'])}" if d["join"] else f"Split {d['upins'][0]} into {n}", case_no=case.case_no, ward_id=case.ward_id,
                        details={"upins": d["upins"]} if d["join"] else {"upin": d["upins"][0], "name": case.address})
    note(db, ctx, "CASE", case.case_no, f"Proceedings {case.document_no} issued", te=f"ఉత్తర్వు {case.document_no} జారీ చేశారు")
    await inform(db, case, "PLOTS_OUT", f"{case.case_no} is done: proceedings {case.document_no}, code {case.document_code}.", f"{case.case_no} పూర్తయింది: ఉత్తర్వు {case.document_no}, కోడ్ {case.document_code}.")


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
    elif case.state == "CHARGES":
        await _finish(db, ctx, case)


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, pieces = details(case), await plots_of(db, ctx.tenant_id, case.case_no)
    what = next((o for o in WHAT if o["value"] == d["what"]), None)
    return [section("What was asked", [row("What", what and what["text"], "కావాల్సినది"), row("Properties", ", ".join(d["upins"]) or case.survey_no, "ఆస్తులు"), row("Land", sqm(geo.area_m2(case.geometry)), "భూమి"), row("Parts", ", ".join(sqm(p.area_sqm) for p in pieces) if not d["join"] else None, "భాగాలు"),
                                       row("Address", case.address, "చిరునామా"), row("Remark", d.get("remark"), "వ్యాఖ్య"), row("Although a check failed", None if ctx.is_citizen else d.get("although"))], "అడిగినది")]


async def _extra(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    pieces = await plots_of(db, ctx.tenant_id, case.case_no)
    return {"marked": [_mark(piece_dict(p)) for p in pieces], "plots": [{**{k: v for k, v in piece_dict(p).items() if k != "geometry"}, "kindText": "Plot", "kindTextTe": "ప్లాటు", "held": False, "releasedOn": None, "upin": p.upin, "deedNo": None} for p in pieces]}


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d, pieces = details(case), [piece_dict(p) for p in await plots_of(db, ctx.tenant_id, case.case_no)]
    return {"title": "Proceedings: plots joined" if d["join"] else "Proceedings: plot split", "titleTe": "ఉత్తర్వు: ప్లాట్లు కలపడం" if d["join"] else "ఉత్తర్వు: ప్లాటు విభజన",
            "says": f"The plots {', '.join(d['upins']) or case.survey_no} are joined into one." if d["join"] else f"The plot {', '.join(d['upins']) or case.survey_no} is split into {len(pieces)} plots.",
            "rows": [row(f"Plot {p['plotNo']}", sqm(p["areaSqm"])) for p in pieces], "marked": [_mark(p) for p in pieces], "signedBy": d.get("signedBy"), "notes": ["Property Tax gives the new property numbers."]}


register(Flow(
    "PLOTS", "TSD", "Split or join plots", "ప్లాట్ల విభజన లేదా కలయిక", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("CHARGES", "Pay the charge", "ఛార్జీ చెల్లించండి"), ("DONE", "Done", "పూర్తయింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "PLOTS"), "CHARGES": ("PERSON", "PAY")}, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks, extra=_extra, paper=_paper, preview=_preview, preview_of=("what", "number", "numbers", "parts"), reopens=True,
    acts=[Act("APPROVE", "Approve", ("OFFICE",), "cases.work", _approve, _approve_asks, "main"), visit_act("OFFICE"), send_back_act("OFFICE"), refuse_act("OFFICE"), *common_acts("PAY", "OFFICE")],
    about="One plot cut into two or more, or plots side by side made into one.", about_te="ఒక ప్లాటును భాగాలుగా విభజించడం, లేదా పక్కపక్క ప్లాట్లను కలపడం."))
