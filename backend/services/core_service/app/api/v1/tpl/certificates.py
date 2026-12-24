"""The land-use certificate (SRS TPL-FR-003): what the plan and the rules say about a plot on the day, signed with a code anybody can check."""
from typing import Any, Dict, List

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import loads, today
from app.core.tpl_calc import metres, sqm
from app.core.tpl_calc import months_after
from app.db.tpl_models import TplCase

from .cases import COMMON_ENDS, COMMON_WAITS, OFFICE, Act, Flow, charge, check_again, common_acts, details, inform, issue, keep, land_asks, land_names, land_of, move, new_case, pay_or, person_asks, refuse_act, register, row, section, send_back_act
from .common import TplContext, day_te, day_text, get_setting, new_doc_no, note
from .forms import ask, option

PURPOSES = [option("SALE", "To buy or sell the land", "భూమి కొనుగోలు లేదా అమ్మకం"), option("BUILD", "To build on it", "నిర్మాణం కోసం"), option("LOAN", "For a loan", "రుణం కోసం"), option("OTHER", "Another reason", "ఇతర కారణం")]


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    return [*land_asks(), *person_asks(not ctx.is_citizen), ask("purpose", "What it is for", "select", te="దేని కోసం", options=PURPOSES)]


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    spot = await land_of(db, ctx, v)
    name, name_te = land_names(spot)
    fee = (await get_setting(db, ctx.tenant_id, "certificate"))["fee"]
    case = await new_case(db, ctx, "CERTIFICATE", title=f"Certificate for {name}", title_te=f"{name_te} ధృవపత్రం", state="OFFICE", spot=spot, v=v, more={"purpose": v["purpose"]})
    await charge(db, ctx, case, "CERTIFICATE_FEE", fee, "Land-use certificate fee")
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")


async def _issue(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    """The plot is asked again on the day of signing, so the certificate says what stands that day."""
    await check_again(db, ctx, case)
    months = (await get_setting(db, ctx.tenant_id, "certificate"))["validMonths"]
    issue(case, await new_doc_no(db, ctx.tenant_id, "LUC", "certificate"), months_after(today(), int(months)))
    keep(case, remark=v.get("remark"), signedBy=ctx.username)
    case.state, case.waits_for, case.due_on, case.closed_on = "ISSUED", "NONE", None, today()
    note(db, ctx, "CASE", case.case_no, f"Certificate {case.document_no} issued, valid until {day_text(case.valid_until)}", te=f"ధృవపత్రం {case.document_no} జారీ చేశారు, {day_te(case.valid_until)} వరకు చెల్లుతుంది")
    await inform(db, case, "CERTIFICATE", f"Your land-use certificate {case.document_no} is ready. Code {case.document_code}.", f"మీ భూ వినియోగ ధృవపత్రం {case.document_no} సిద్ధంగా ఉంది. కోడ్ {case.document_code}.")
    return f"Certificate {case.document_no} issued."


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    purpose = next((o for o in PURPOSES if o["value"] == details(case).get("purpose")), None)
    return [section("What was asked", [row("For", purpose and purpose["text"], "దేని కోసం"), row("Plot", case.upin or case.survey_no or "Marked on the map", "స్థలం"), row("Area", sqm(case.area_sqm) if case.area_sqm else None, "విస్తీర్ణం"),
                                       row("Address", case.address, "చిరునామా"), row("Note on the certificate", details(case).get("remark"))], "అడిగినది")]


async def paper_of_plot(case: TplCase) -> List[Dict[str, Any]]:
    """The plot check as lines of a paper."""
    a = loads(case.checks_json, {})
    limits, road = a.get("limits") or {}, a.get("road") or {}
    def named(answer: str) -> str:
        text = ", ".join(u["name"].lower() for u in a.get("uses") or [] if u["answer"] == answer)
        return text[:1].upper() + text[1:]

    lines = [row("Zone", " and ".join(z["name"] for z in a.get("zones") or []) or "Not covered by the plan", "జోన్"),
             row("Allowed", named("YES") or "No building", "అనుమతి ఉన్నవి"),
             row("Allowed if the planning officer agrees", named("ASK"), "అధికారి అంగీకరిస్తే"),
             row("Road", f"{road.get('name') or 'Road'}, {'about ' if road.get('approximate') else ''}{metres(road['widthM'])} wide" if road.get("widthM") else None, "రోడ్డు"),
             row("Greatest height", metres(limits["maxHeightM"]) if limits.get("maxHeightM") else None, "గరిష్ఠ ఎత్తు"),
             row("Most of the plot covered", f"{limits['coverPercent']:g}%" if limits.get("coverPercent") else None, "గరిష్ఠ నిర్మాణ విస్తీర్ణం")]
    lines += [row(c["what"], c["text"]) for c in a.get("conditions") or []] + [row(r["what"], r["text"]) for r in a.get("reasons") or [] if r["state"] in ("fail", "warn")]
    return [x for x in lines if x["value"]]


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    a = loads(case.checks_json, {})
    return {"title": "Land-use certificate", "titleTe": "భూ వినియోగ ధృవపత్రం", "says": f"This is to certify what the plan in force and the building rules say about the plot below on {day_text(case.issued_on)}.", "rows": await paper_of_plot(case), "signedBy": details(case).get("signedBy"),
            "notes": [x for x in (details(case).get("remark"), "Some shapes on the map are approximate. A survey settles any doubt." if a.get("approximate") else None, "This certificate is not a permission to build and does not prove who owns the land.") if x]}


register(Flow(
    "CERTIFICATE", "TLC", "Land-use certificate", "భూ వినియోగ ధృవపత్రం", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("ISSUED", "Issued", "జారీ చేయబడింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "CERTIFICATE")}, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, paper=_paper,
    acts=[Act("ISSUE", "Sign and issue", ("OFFICE",), "cases.work", _issue, (ask("remark", "A note on the certificate", "long", optional=True, max=500),), "main", intro="The plot is checked again as you sign, so the certificate says what stands today."),
          send_back_act("OFFICE"), refuse_act("OFFICE"), *common_acts("PAY", "OFFICE")],
    about="A signed paper that says which zone a plot is in, what may be built there and what limits it.", about_te="స్థలం ఏ జోన్‌లో ఉంది, అక్కడ ఏమి నిర్మించవచ్చు, ఏ పరిమితులు ఉన్నాయి అని తెలిపే సంతకం చేసిన పత్రం."))
