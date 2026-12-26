"""
Old layouts (SRS TPL-FR-011): a plot bought in a layout that never had approval is made regular. The land is checked against government land and protected
areas, the charge follows the size of the plot and the value of the land, and a rebate runs between two dates. Applications come from the person, from the
state's portal or from the sub-registrar, one at a time or as a list.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, loads, today
from app.core.tpl_calc import ZERO, inr, share_of, sqm
from app.core.tpl_charges import charge_lines, lrs_lines, rebate_on, total
from app.core.tpl_rules import LAND_OWNERS
from app.db.session import get_write_db
from app.db.tpl_models import TplCase
from app.schemas.tpl import CamelModel

from .cases import COMMON_ENDS, COMMON_WAITS, OFFICE, Act, Flow, charge, common_acts, details, inform, issue, keep, land_asks, land_names, land_of, move, new_case, pay_or, person_asks, ref_of, refuse_act, register, row, section, send_back_act, verdict
from .common import TplContext, day_te, day_text, get_setting, new_doc_no, note, post, take_off, tpl_context
from .forms import ask, option, read
from .jobs import JOBS
from .uploads import keep_papers
from .visits import visit_act

router = APIRouter()
SOURCES = [option("DESK", "At the counter"), option("STATE", "The state's LRS portal"), option("REGISTRAR", "The sub-registrar, when the plot was registered")]


async def _asks(db: AsyncSession, ctx: TplContext, last: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    rules = await get_setting(db, ctx.tenant_id, "lrs")
    before = datetime.date.fromisoformat(rules["soldBefore"])
    office = [] if ctx.is_citizen else [ask("from", "Where it comes from", "select", value="DESK", options=SOURCES), ask("fromNo", "Their number for it", when={"from": ("STATE", "REGISTRAR")}, min=3, max=80)]
    return [*office, *land_asks(), ask("areaSqm", "Size of the plot (sq m)", "number", te="ప్లాటు పరిమాణం (చ.మీ.)", min=20, max=100000, hint="As written in the sale deed"), ask("plotNo", "Plot number in the old layout", te="పాత లేఅవుట్‌లో ప్లాటు నంబరు", optional=True, max=40),
            ask("deedNo", "Sale deed number", te="అమ్మకం దస్తావేజు నంబరు", min=3, max=80), ask("deedOn", "Date of the sale deed", "date", te="దస్తావేజు తేదీ", max="today", hint=f"The sale must be before {day_text(before)}"),
            ask("value", "Value of the land for each sq m (₹)", "money", te="చ.మీ.కు భూమి విలువ (₹)", min=1, max=10000000, hint="The government value on the day of the sale deed"), ask("openSpace", "The old layout left its open space", "tick", te="పాత లేఅవుట్‌లో ఖాళీ స్థలం వదిలారు", optional=True),
            *person_asks(not ctx.is_citizen), ask("papers", "Sale deed", "files", te="అమ్మకం దస్తావేజు")]


async def _lines(db: AsyncSession, ctx: TplContext, area: float, value: Any, open_space: bool):
    rules = await get_setting(db, ctx.tenant_id, "lrs")
    out = lrs_lines(rules, area, value, open_space) + [x for x in charge_lines(await get_setting(db, ctx.tenant_id, "charges"), "LRS", area)]
    window = rebate_on(rules["rebates"], today())
    base = total([x for x in out if x.component in ("REGULARISATION", "OPEN_SPACE")])
    return out, window, share_of(base, window["percent"]) if window else ZERO


def _in_time(rules: Dict[str, Any], deed_on: datetime.date) -> None:
    before = datetime.date.fromisoformat(rules["soldBefore"])
    if deed_on >= before:
        raise bad_request(f"Only plots sold before {day_text(before)} can be regularised. A later sale needs an approved layout.")


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    rules = await get_setting(db, ctx.tenant_id, "lrs")
    _in_time(rules, v["deedOn"])
    lines, window, off = await _lines(db, ctx, float(v["areaSqm"]), v["value"], bool(v.get("openSpace")))
    rows = [{"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(rules["applicationFee"]), "strong": True}, *[{"label": x.text, "labelTe": x.text_te, "value": inr(x.amount)} for x in lines]]
    if window:
        rows.append({"label": f"Rebate of {window['percent']:g}% until {day_text(datetime.date.fromisoformat(window['to']))}", "labelTe": f"{day_te(datetime.date.fromisoformat(window['to']))} వరకు {window['percent']:g}% రాయితీ", "value": f"-{inr(off)}"})
    return {"rows": [*rows, {"label": "To pay if it is approved", "labelTe": "ఆమోదిస్తే చెల్లించాలి", "value": inr(total(lines) - off), "strong": True}]}


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    rules = await get_setting(db, ctx.tenant_id, "lrs")
    _in_time(rules, v["deedOn"])
    spot = await land_of(db, ctx, v)
    if await db.scalar(select(TplCase.id).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind == "LRS", TplCase.source_no == f"{v['deedNo']}/{v['deedOn']:%Y}", TplCase.state.not_in(("REFUSED", "WITHDRAWN")))):
        raise bad_request("There is already an application on this sale deed.")
    name, name_te = land_names(spot)
    label, label_te = (f"plot {v['plotNo']}, {name}", f"ప్లాటు {v['plotNo']}, {name_te}") if v.get("plotNo") else (name, name_te)
    more = {"plotNo": v.get("plotNo"), "deedNo": v["deedNo"], "deedOn": v["deedOn"], "value": str(v["value"]), "openSpace": bool(v.get("openSpace")), "sizeSqm": float(v["areaSqm"]), "from": v.get("from") or "ONLINE", "fromNo": v.get("fromNo")}
    source = {"STATE": "STATE", "REGISTRAR": "REGISTRAR"}.get(v.get("from") or "")
    said = {"STATE": f"Received from the state's portal as {v.get('fromNo')}", "REGISTRAR": f"Received from the sub-registrar as {v.get('fromNo')}"}.get(source or "")
    case = await new_case(db, ctx, "LRS", title=f"Regularise {label}", title_te=f"{label_te} క్రమబద్ధీకరణ", state="OFFICE", spot=spot, v=v, more=more, source=source, source_no=f"{v['deedNo']}/{v['deedOn']:%Y}", said=said)
    case.area_sqm = float(v["areaSqm"])
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "DEED", "Sale deed")
    await charge(db, ctx, case, "LAYOUT_FEE", rules["applicationFee"], "Application to regularise a plot")
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, rules, a = details(case), await get_setting(db, ctx.tenant_id, "lrs"), loads(case.checks_json, {})
    out = [verdict("ok", "Date of sale", f"Sold on {day_text(datetime.date.fromisoformat(d['deedOn']))}, before {day_text(datetime.date.fromisoformat(rules['soldBefore']))}.", "LRS rules",
                   "అమ్మకం తేదీ", f"{day_te(datetime.date.fromisoformat(d['deedOn']))}న కొనుగోలు, గడువు {day_te(datetime.date.fromisoformat(rules['soldBefore']))} కంటే ముందు.")]
    stops = [x for x in a.get("land") or [] if x["stops"]]
    land = lambda state, text, te: verdict(state, "Prohibited land", text, "Land records", "నిషేధిత భూమి", te)  # noqa: E731
    out.append(land("warn" if stops[0]["approximate"] else "fail", f"Survey number {stops[0]['surveyNo']} is on record as {stops[0]['ownerName'].lower()}.", f"సర్వే నంబరు {stops[0]['surveyNo']} రికార్డుల్లో {LAND_OWNERS.get(stops[0]['owner'], ('', stops[0]['ownerName']))[1]}.")
               if stops else land("ok", "Not on record as government or other prohibited land.", "ప్రభుత్వ లేదా నిషేధిత భూమిగా రికార్డుల్లో లేదు.")
               if a.get("land") else land("warn", "The land records do not cover this place. Check the register.", "భూమి రికార్డుల్లో ఈ స్థలం లేదు. రిజిస్టరు చూడాలి."))
    if case.geometry:
        from app.core import geo
        drawn = geo.area_m2(case.geometry)
        far = abs(drawn - d["sizeSqm"]) / d["sizeSqm"] > 0.1
        out.append(verdict("warn" if far else "ok", "Size", f"The deed says {sqm(d['sizeSqm'])}, the map shows {sqm(drawn)}.", "Sale deed", "పరిమాణం", f"దస్తావేజులో {sqm(d['sizeSqm'])}, మ్యాప్‌లో {sqm(drawn)}."))
    return out


async def _approve_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    return [ask("areaSqm", "Size to charge for (sq m)", "number", min=20, max=100000, value=d["sizeSqm"]), ask("value", "Value of the land for each sq m (₹)", "money", min=1, value=d["value"]), ask("openSpace", "The old layout left its open space", "tick", value=d["openSpace"], optional=True),
            ask("remark", "Remark", "long", optional=True, max=1000)]


async def _blocked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    bad = [c for c in await _checks(db, ctx, case) if c["state"] == "fail"]
    return f"It cannot be regularised. {bad[0]['text']}" if bad else "The plot check says nothing may be built here, so it cannot be regularised." if loads(case.checks_json, {}).get("verdict") == "NO" else None


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    area = float(v["areaSqm"])
    lines, window, off = await _lines(db, ctx, area, v["value"], bool(v.get("openSpace")))
    for x in lines:
        await charge(db, ctx, case, x.component, x.amount, f"{x.text}: {x.how}")
    until = None
    if off > 0:
        until = datetime.date.fromisoformat(window["to"])
        await take_off(db, ctx, ref_of(case), off, "REBATE", "REBATE", f"Rebate of {window['percent']:g}% for payment until {day_text(until)} ({window['order']})")
    case.area_sqm = area
    keep(case, sizeSqm=area, value=str(v["value"]), openSpace=bool(v.get("openSpace")), remark=v.get("remark"), signedBy=ctx.username, rebate=str(off) if off > 0 else None, rebateUntil=until, how=[f"{x.text}: {x.how}, {inr(x.amount)}" for x in lines])
    note(db, ctx, "CASE", case.case_no, "Approved by the planning office" + (f", with a rebate of {inr(off)} if paid by {day_text(until)}" if until else ""), te="ప్రణాళికా కార్యాలయం ఆమోదించింది" + (f", {day_te(until)} లోపు చెల్లిస్తే {inr(off)} రాయితీ" if until else ""))
    await pay_or(db, ctx, case, "DONE", at="CHARGES")
    due = total(lines) - off
    await inform(db, case, "CHARGES", f"Your plot can be regularised ({case.case_no}). Pay {inr(due)}" + (f" by {day_text(until)} to keep the rebate." if until else "."), f"మీ ప్లాటు క్రమబద్ధీకరించవచ్చు ({case.case_no}). {inr(due)} చెల్లించండి" + (f", రాయితీ {day_te(until)} వరకు." if until else "."))
    return f"Approved. {inr(due)} is to be paid."


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
    elif case.state == "CHARGES":
        issue(case, await new_doc_no(db, ctx.tenant_id, "TRG", "lrs-order"))
        case.state, case.waits_for, case.due_on, case.closed_on = "DONE", "NONE", None, today()
        note(db, ctx, "CASE", case.case_no, f"Regularised: proceedings {case.document_no}", te=f"క్రమబద్ధీకరించారు: ఉత్తర్వు {case.document_no}")
        await inform(db, case, "LRS_OUT", f"Your plot is regularised. Proceedings {case.document_no}, code {case.document_code}.", f"మీ ప్లాటు క్రమబద్ధీకరించబడింది. ఉత్తర్వు {case.document_no}, కోడ్ {case.document_code}.")


async def rebates_over(db: AsyncSession, ctx: TplContext) -> int:
    """Nightly: a rebate whose last day has passed unpaid is charged again."""
    n = 0
    for case in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind == "LRS", TplCase.state == "CHARGES"))).scalars().all():
        d = details(case)
        if d.get("rebateUntil") and d["rebateUntil"] < today().isoformat():
            back = Decimal(d["rebate"])
            await post(db, ctx, ref_of(case), "REBATE", "REBATE", "FEE", back, narration="The rebate ended before payment")
            keep(case, rebate=None, rebateUntil=None)
            note(db, ctx, "CASE", case.case_no, f"The rebate of {inr(back)} ended on {day_text(datetime.date.fromisoformat(d['rebateUntil']))}", te=f"{inr(back)} రాయితీ గడువు ముగిసింది")
            await inform(db, case, "REBATE_OVER", f"The rebate on {case.case_no} is over. The full charge is now to be paid.", f"{case.case_no} రాయితీ గడువు ముగిసింది. పూర్తి ఛార్జీ చెల్లించాలి.", once=f"rebate:{case.case_no}")
            n += 1
    return n


JOBS["rebatesOver"] = rebates_over


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    return [section("The plot", [row("Plot in the old layout", d.get("plotNo"), "పాత లేఅవుట్ ప్లాటు"), row("Size", sqm(d["sizeSqm"]), "పరిమాణం"), row("Sale deed", f"{d['deedNo']}, {day_text(datetime.date.fromisoformat(d['deedOn']))}", "అమ్మకం దస్తావేజు"), row("Value of the land", f"{inr(d['value'])} a sq m", "భూమి విలువ"),
                                 row("Open space in the old layout", "Left as it should be" if d["openSpace"] else "Not left", "పాత లేఅవుట్ ఖాళీ స్థలం"), row("Address", case.address, "చిరునామా"), row("Came from", next((o["text"] for o in SOURCES if o["value"] == d["from"]), None) and f"{next(o['text'] for o in SOURCES if o['value'] == d['from'])}{', ' + d['fromNo'] if d.get('fromNo') else ''}")], "ప్లాటు"),
            section("How the charge was worked out", [row(x.split(":")[0], x.split(": ", 1)[1]) for x in d.get("how") or []] + [row("Rebate", d.get("rebate") and f"{inr(d['rebate'])}, if paid by {day_text(datetime.date.fromisoformat(d['rebateUntil']))}", "రాయితీ"), row("Remark", d.get("remark"), "వ్యాఖ్య")], "ఛార్జీ లెక్క")]


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    return {"title": "Proceedings: plot regularised", "titleTe": "ఉత్తర్వు: ప్లాటు క్రమబద్ధీకరణ", "says": "The plot below, sold in a layout without approval, is regularised.",
            "rows": [x for x in (row("Plot", d.get("plotNo"), "ప్లాటు"), row("Size", sqm(d["sizeSqm"]), "పరిమాణం"), row("Sale deed", f"{d['deedNo']}, {day_text(datetime.date.fromisoformat(d['deedOn']))}", "అమ్మకం దస్తావేజు"), row("Remark", d.get("remark"))) if x["value"]], "signedBy": d.get("signedBy"),
            "notes": ["A building on this plot still needs its own building permission.", "This does not prove who owns the land."]}


register(Flow(
    "LRS", "TLR", "Regularise a plot (LRS)", "ప్లాటు క్రమబద్ధీకరణ (LRS)", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("CHARGES", "Pay the charge", "ఛార్జీ చెల్లించండి"), ("DONE", "Regularised", "క్రమబద్ధీకరించబడింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "LRS"), "CHARGES": ("PERSON", "PAY")}, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks, paper=_paper, preview=_preview, preview_of=("areaSqm", "deedOn", "value"), reopens=True,
    acts=[Act("APPROVE", "Approve and charge", ("OFFICE",), "cases.work", _approve, _approve_asks, "main", locked=_blocked, intro="The charge is worked out from the size and the value below."), visit_act("OFFICE"), send_back_act("OFFICE"), refuse_act("OFFICE"), *common_acts("PAY", "OFFICE", "CHARGES")],
    about="A plot bought in a layout that never had approval, made regular on payment.", about_te="అనుమతి లేని లేఅవుట్‌లో కొన్న ప్లాటును చెల్లింపుతో క్రమబద్ధీకరించడం."))


class ListIn(CamelModel):
    source: str = Field(pattern="^(STATE|REGISTRAR)$")
    rows: List[Dict[str, Any]] = Field(min_length=1, max_length=500)


@router.post("/lrs/list")
async def take_list(p: ListIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """A list from the state's portal or the sub-registrar. Each line stands alone: the good ones open, the rest come back with what is wrong. Sending it twice opens nothing twice."""
    ctx.require("cases.open")
    fields = [dict(f, optional=True) if f["key"] == "papers" else f for f in await _asks(db, ctx) if f["key"] not in ("plot", "from")]
    opened, wrong = [], []
    for i, line in enumerate(p.rows, start=1):
        try:
            async with db.begin_nested():
                v = read(fields, {**line, "from": p.source}, ctx.tenant_id)
                case = await _start(db, ctx, {**v, "from": p.source, "plot": None})
                opened.append(case.case_no)
        except HTTPException as exc:
            wrong.append({"line": i, "number": str(line.get("fromNo") or line.get("deedNo") or ""), "problem": str(exc.detail)})
    await db.commit()
    return {"opened": opened, "wrong": wrong, "message": f"{len(opened)} opened" + (f", {len(wrong)} {'needs' if len(wrong) == 1 else 'need'} a change." if wrong else ".")}
