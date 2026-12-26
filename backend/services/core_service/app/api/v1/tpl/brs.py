"""
Regularising a building with deviations (SRS TPL-FR-012): what is over what was permitted, whether it is little enough to regularise, the penalty, and the
answer to whoever sent it. Property Tax sends buildings with less space around them than permitted, and hears the answer by itself (I-28). A case of
unauthorised construction on the same building waits while this is decided, but only once the application is paid for.
"""
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, loads, today
from app.core.tpl_calc import inr, sqm, worth
from app.db.tpl_land_models import TplHandoff
from app.db.tpl_models import TplCase, TplRuleSet

from .cases import (
    COMMON_ENDS, COMMON_WAITS, OFFICE, OWNER, REASON, Act, Flow, _refuse, _withdraw, charge, close, common_acts, details, inform, issue, keep, land_asks, land_names, land_of, move, new_case, pay_or, person_asks, register, row, section,
    send_back_act, verdict,
)
from .check import Spot, _of_property
from .common import TplContext, get_setting, new_doc_no, note, system_context
from .enforce import owner_of
from .forms import ask, option
from .handoff import DELIVER, _robot, hand_over
from .uploads import keep_papers
from .visits import last_visit, plan_visit, visit_act

logger = logging.getLogger(__name__)
USES = {"HOUSE": ("House", "ఇల్లు"), "APARTMENT": ("Flats", "అపార్ట్‌మెంట్"), "COMMERCIAL": ("Shops or offices", "దుకాణాలు లేదా కార్యాలయాలు"), "MIXED": ("Shops and homes", "దుకాణాలు, ఇళ్లు"), "INSTITUTIONAL": ("School or clinic", "పాఠశాల లేదా క్లినిక్"),
        "ASSEMBLY": ("Hall or cinema", "హాల్ లేదా సినిమా"), "INDUSTRIAL": ("Factory or godown", "ఫ్యాక్టరీ లేదా గోదాము")}


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    rates = (await get_setting(db, ctx.tenant_id, "brs"))["perSqm"]
    return [*land_asks(), ask("use", "What the building is used for", "select", te="భవనం వినియోగం", options=[option(k, *USES.get(k, (k.capitalize(), None))) for k in rates]),
            ask("permitNo", "Building permission number", te="భవన అనుమతి నంబరు", max=40, min=3, hint="Without a permission a building cannot be regularised here."), ask("permittedSqm", "Built-up area permitted (sq m)", "number", te="అనుమతించిన విస్తీర్ణం (చ.మీ.)", min=1, max=1_000_000),
            ask("builtSqm", "Built-up area now (sq m)", "number", te="ప్రస్తుత విస్తీర్ణం (చ.మీ.)", min=1, max=1_000_000), ask("why", "What is different from the permission", "long", te="అనుమతికి, నిర్మాణానికి తేడా", min=10, max=2000),
            *person_asks(not ctx.is_citizen), ask("papers", "Permission, drawing and photos", "files", te="అనుమతి, డ్రాయింగ్, ఫోటోలు")]


async def _worked_out(db: AsyncSession, tenant_id: str, use: str, permitted: Any, extra: Any) -> Dict[str, Any]:
    s = await get_setting(db, tenant_id, "brs")
    part = float(extra) / float(permitted) * 100
    free = part <= float(s["tolerancePercent"]) + 0.005
    return {"percent": round(part, 1), "free": free, "tooMuch": part > float(s["mostPercent"]) + 0.005, "most": s["mostPercent"], "allowed": s["tolerancePercent"], "rate": s["perSqm"][use], "penalty": worth(0 if free else s["perSqm"][use], round(float(extra), 2))}


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    if v["builtSqm"] <= v["permittedSqm"]:
        return {"rows": [], "problem": "The building is not larger than permitted, so there is nothing to regularise."}
    w, fee = await _worked_out(db, ctx.tenant_id, v["use"], v["permittedSqm"], v["builtSqm"] - v["permittedSqm"]), (await get_setting(db, ctx.tenant_id, "brs"))["applicationFee"]
    out = {"rows": [{"label": "Over the permission", "labelTe": "అనుమతికి మించి", "value": f"{sqm(v['builtSqm'] - v['permittedSqm'])}, {w['percent']:g}%"}, {"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(fee), "strong": True},
                    {"label": "Penalty if it is approved", "labelTe": "ఆమోదిస్తే జరిమానా", "value": f"About {inr(w['penalty'])}"}]}
    if w["tooMuch"]:
        out["problem"] = f"It is {w['percent']:g}% over the permission. At most {w['most']:g}% can be regularised."
    return out


async def _same(db: AsyncSession, tenant_id: str, property_id: Optional[str]) -> Optional[TplCase]:
    return await db.scalar(select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.kind == "BRS", TplCase.property_id == property_id, TplCase.closed_on.is_(None)).limit(1)) if property_id else None


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    if v["builtSqm"] <= v["permittedSqm"]:
        raise bad_request("The building is not larger than permitted, so there is nothing to regularise.")
    spot = await land_of(db, ctx, v)
    again = await _same(db, ctx.tenant_id, spot.property_id)
    if again is not None:
        raise bad_request(f"{again.case_no} is already open for this building.")
    name, name_te = land_names(spot)
    case = await new_case(db, ctx, "BRS", title=f"Regularise the building at {name}", title_te=f"{name_te}: భవన క్రమబద్ధీకరణ", state="OFFICE", spot=spot, v=v, more={"use": v["use"], "permitNo": v["permitNo"], "permittedSqm": float(v["permittedSqm"]), "builtSqm": float(v["builtSqm"]), "why": v["why"]}, use=v["use"])
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "PERMIT", "Permission, drawing and photos")
    await charge(db, ctx, case, "REGULARISATION", (await get_setting(db, ctx.tenant_id, "brs"))["applicationFee"], "Application to regularise a building")
    if not await pay_or(db, ctx, case, "OFFICE"):
        await _received(db, ctx, case)
    return case


async def _violation(db: AsyncSession, case: TplCase, *states: str) -> Optional[TplCase]:
    """The case of unauthorised construction on the same building."""
    if not case.property_id:
        return None
    return await db.scalar(select(TplCase).where(TplCase.tenant_id == case.tenant_id, TplCase.kind == "ILLEGAL", TplCase.property_id == case.property_id, TplCase.state.in_(states)).with_for_update().limit(1))


async def _received(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    await plan_visit(db, ctx, case, "SITE", today(), None)
    other = await _violation(db, case, "NOTICES", "ORDER")
    if other is not None:
        keep(other, brsFrom=other.state, brsNo=case.case_no)
        await move(db, ctx, other, "BRS")
        note(db, ctx, "CASE", other.case_no, f"Waits while {case.case_no} decides whether it can be regularised", te=f"క్రమబద్ధీకరణ దరఖాస్తు {case.case_no} నిర్ణయం వరకు ఆగింది")


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
        await _received(db, ctx, case)
    elif case.state == "CHARGES":
        await _finish(db, ctx, case)


async def _visit_asks(db: AsyncSession, ctx: TplContext, case: TplCase, purpose: str) -> List[Dict[str, Any]]:
    d, sent = details(case), case.source == "PTX"
    out = [ask("setbackFt", "Gap measured in front (ft)", "number", min=0, max=500, value=d.get("measuredFt"), hint=f"Permitted: {d['approvedFt']:g} ft")] if sent else []
    return [*out, ask("extraSqm", "Built over the permission (sq m)", "number", min=0, max=1_000_000, hint="0 when nothing is over")]


async def _visited(db: AsyncSession, ctx: TplContext, case: TplCase, visit: Any, found: Dict[str, Any]) -> Optional[str]:
    keep(case, extraSqm=float(found["extraSqm"]), **({"seenFt": float(found["setbackFt"])} if found.get("setbackFt") is not None else {}))
    return None


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, out = details(case), []
    if d.get("approvedFt") is not None:
        seen = d.get("seenFt", d["measuredFt"])
        out.append(verdict("ok" if seen >= d["approvedFt"] else "warn", "Gap in front", f"{seen:g} ft {'measured at the site' if 'seenFt' in d else 'measured by Property Tax'}, {d['approvedFt']:g} ft permitted.", "Property Tax", "ముందు ఖాళీ", f"{seen:g} అడుగులు, అనుమతి {d['approvedFt']:g} అడుగులు."))
    extra = d.get("extraSqm") if d.get("extraSqm") is not None else (d["builtSqm"] - d["permittedSqm"] if d.get("builtSqm") else None)
    if extra is not None and d.get("permittedSqm"):
        w = await _worked_out(db, ctx.tenant_id, d.get("use") or "HOUSE", d["permittedSqm"], extra)
        text = f"{sqm(extra)} over the {sqm(d['permittedSqm'])} permitted, {w['percent']:g}%. " + (f"At most {w['most']:g}% can be regularised." if w["tooMuch"] else f"Up to {w['allowed']:g}% carries no penalty." if w["free"] else f"Up to {w['most']:g}% can be regularised.")
        out.append(verdict("fail" if w["tooMuch"] else "ok" if w["free"] else "warn", "Over the permission", text, "Rules for deviations", "అనుమతికి మించి", f"{sqm(d['permittedSqm'])} అనుమతికి {sqm(extra)} ఎక్కువ, {w['percent']:g}%."))
    if d.get("permitNo") and not ctx.is_citizen:
        from .link_bpm import permits_at
        known = next((x for x in await permits_at(db, ctx.tenant_id, case, d["permitNo"]) if d["permitNo"].strip().upper() in (x["appNo"].upper(), (x["permitNo"] or "").upper())), None)
        out.append(verdict("ok", "Building permission", f"{d['permitNo']}: {sqm(known['builtUpSqm'])} permitted for {known['name']}.", "Building Permissions") if known else verdict("warn", "Building permission", f"{d['permitNo']} is not in this system. Check the paper.", "Building Permissions"))
    return out


async def _locked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    if await last_visit(db, ctx.tenant_id, case.case_no) is None:
        return "The building has to be seen first. Plan a visit."
    if loads(case.checks_json, {}).get("verdict") == "NO":
        return "The plot check says nothing may stand here, so it cannot be regularised."
    bad = [c for c in await _checks(db, ctx, case) if c["state"] == "fail"]
    return f"It cannot be regularised. {bad[0]['text']}" if bad else None


async def _approve_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, rates = details(case), (await get_setting(db, ctx.tenant_id, "brs"))["perSqm"]
    return [ask("use", "Used for", "select", options=[option(k, *USES.get(k, (k.capitalize(), None))) for k in rates], value=d.get("use")), ask("permittedSqm", "Permitted (sq m)", "number", min=1, max=1_000_000, value=d.get("permittedSqm")),
            ask("extraSqm", "Over the permission (sq m)", "number", min=0, max=1_000_000, value=d.get("extraSqm"), hint="As measured at the site"), ask("remark", "Remark", "long", optional=True, max=1000)]


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    w = await _worked_out(db, ctx.tenant_id, v["use"], v["permittedSqm"], v["extraSqm"])
    if w["tooMuch"]:
        raise bad_request(f"It is {w['percent']:g}% over the permission. At most {w['most']:g}% can be regularised.")
    keep(case, use=v["use"], permittedSqm=float(v["permittedSqm"]), extraSqm=float(v["extraSqm"]), percent=w["percent"], penalty=w["penalty"], remark=v.get("remark"), decidedBy=ctx.username)
    if w["penalty"]:
        await charge(db, ctx, case, "REGULARISATION", w["penalty"], f"{sqm(v['extraSqm'])} over the permission at Rs {w['rate']:g}")
    note(db, ctx, "CASE", case.case_no, f"May be regularised: {sqm(v['extraSqm'])} over, {w['percent']:g}%" + (f", penalty {inr(w['penalty'])}" if w["penalty"] else ", no penalty"), te=f"క్రమబద్ధీకరించవచ్చు: {w['percent']:g}% ఎక్కువ, జరిమానా {inr(w['penalty'])}")
    if await pay_or(db, ctx, case, "OFFICE", at="CHARGES"):
        await inform(db, case, "CHARGES", f"Your building can be regularised, {case.case_no}. Pay {inr(w['penalty'])} and the proceedings are issued.", f"మీ భవనాన్ని క్రమబద్ధీకరించవచ్చు, {case.case_no}. {inr(w['penalty'])} చెల్లించిన వెంటనే పత్రం జారీ అవుతుంది.")
        return f"Approved. {inr(w['penalty'])} is to be paid."
    await _finish(db, ctx, case)
    return f"Regularised: {case.document_no}."


async def _finish(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    issue(case, await new_doc_no(db, ctx.tenant_id, "TRB", "regularised-building"))
    close(case, "DONE")
    note(db, ctx, "CASE", case.case_no, f"Regularised: {case.document_no}", te=f"క్రమబద్ధీకరించబడింది: {case.document_no}")
    await inform(db, case, "REGULARISED", f"Your building is regularised: {case.document_no}, code {case.document_code}.", f"మీ భవనం క్రమబద్ధీకరించబడింది: {case.document_no}, కోడ్ {case.document_code}.")
    await _answer(db, ctx, case, "REGULARISED", case.document_no, f"Regularised by proceedings {case.document_no}")
    other = await _violation(db, case, "BRS")
    if other is not None:
        close(other, "FIXED")
        note(db, ctx, "CASE", other.case_no, f"Closed: regularised by {case.document_no}", te=f"ముగిసింది: {case.document_no} ద్వారా క్రమబద్ధీకరించబడింది")


async def _answer(db: AsyncSession, ctx: TplContext, case: TplCase, answer: str, ref: str, why: str) -> None:
    """Property Tax hears about a building it sent, Building Permissions about one of its permits."""
    d = details(case)
    if case.source == "PTX":
        await hand_over(db, ctx, "PTX", "SETBACK", case.source_no, f"Answer to {case.source_no}: {dict(REGULARISED='regularised', TO_BE_REMOVED='to be removed', NO_DEVIATION='nothing out of order')[answer]}", case_no=case.case_no, ward_id=case.ward_id,
                        details={"answer": answer, "ref": ref, "note": why, "seenFt": d.get("seenFt")})
    if d.get("permitNo"):
        await hand_over(db, ctx, "BPM", "STATUS", f"{d['permitNo'].strip().upper()} {case.case_no}"[:60], f"{d['permitNo']}: {why}", case_no=case.case_no, ward_id=case.ward_id, details={"permitNo": d["permitNo"], "says": why})


async def _go_on(db: AsyncSession, ctx: TplContext, case: TplCase, why: str) -> None:
    """Not regularised: the case of unauthorised construction goes on from where it stood."""
    other = await _violation(db, case, "BRS")
    if other is not None:
        await move(db, ctx, other, details(other).get("brsFrom") or "NOTICES")
        note(db, ctx, "CASE", other.case_no, f"Goes on: {case.case_no} {why}", te=f"కొనసాగుతోంది: {case.case_no} ముగిసింది")


async def _no(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    was = case.state
    said = await _refuse(db, ctx, case, v)
    if was != "PAY":
        await _answer(db, ctx, case, "TO_BE_REMOVED", case.case_no, v["reason"])
        await _go_on(db, ctx, case, "was refused")
    return said


async def _back_out(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    said = await _withdraw(db, ctx, case, v)
    await _go_on(db, ctx, case, "was withdrawn")
    return said


async def _in_order(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    d = details(case)
    if d.get("approvedFt") is not None and (d.get("seenFt") is None or d["seenFt"] < d["approvedFt"]):
        raise bad_request(f"The gap measured at the site is {d.get('seenFt', d['measuredFt']):g} ft, less than the {d['approvedFt']:g} ft permitted.")
    close(case, "IN_ORDER")
    case.decision_note = v["reason"]
    note(db, ctx, "CASE", case.case_no, f"Nothing is out of order: {v['reason']}", te=f"తేడా ఏమీ లేదు: {v['reason']}")
    await inform(db, case, "IN_ORDER", f"{case.case_no}: nothing is out of order with your building.", f"{case.case_no}: మీ భవనంలో తేడా ఏమీ లేదు.")
    await _answer(db, ctx, case, "NO_DEVIATION", case.case_no, v["reason"])
    return "Closed. Nothing is out of order."


async def _seen(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    return None if await last_visit(db, ctx.tenant_id, case.case_no) else "The building has to be seen first. Plan a visit."


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    use = USES.get(d.get("use") or "", (d.get("use"), None))
    return [section("The building", [row("Used for", use[0], "వినియోగం"), row("Building permission", d.get("permitNo"), "భవన అనుమతి"), row("Permitted", sqm(d["permittedSqm"]) if d.get("permittedSqm") else None, "అనుమతి"), row("Built", sqm(d["builtSqm"]) if d.get("builtSqm") else None, "నిర్మించినది"),
                                     row("What is different", d.get("why"), "తేడా"), row("Address", case.address, "చిరునామా"), row("Sent by", f"Property Tax, {case.source_no}" if case.source == "PTX" else None, "పంపినవారు")], "భవనం"),
            section("Measured at the site", [row("Over the permission", sqm(d["extraSqm"]) if d.get("extraSqm") is not None else None, "అనుమతికి మించి"), row("Gap in front", f"{d['seenFt']:g} ft" if d.get("seenFt") is not None else None, "ముందు ఖాళీ")], "స్థలంలో కొలిచినది")]


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    return {"title": "Proceedings regularising a building", "titleTe": "భవన క్రమబద్ధీకరణ పత్రం", "says": f"The building below stands {sqm(d['extraSqm'])} over what was permitted, {d['percent']:g}%. It is regularised as it stands today. Anything built after this day is not covered.",
            "rows": [row("Used for", USES.get(d.get("use") or "", (d.get("use"),))[0], "వినియోగం"), row("Building permission", d.get("permitNo"), "భవన అనుమతి"), row("Permitted", sqm(d["permittedSqm"]), "అనుమతి"), row("Regularised", sqm(d["extraSqm"]), "క్రమబద్ధీకరించినది"), row("Penalty", inr(d["penalty"]), "జరిమానా")],
            "signedBy": d.get("decidedBy"), "notes": ["This does not settle who owns the land."]}


async def receive_setback(db: AsyncSession, tenant_id: str, referral: Any, prop: Any) -> Optional[str]:
    """A building Property Tax sends: opened here with its visit planned and no fee. None when the city does not use Town Planning or the link is off."""
    link = (await get_setting(db, tenant_id, "integrationLinks")).get("I-28", {})
    if not link.get("enabled") or not await db.scalar(select(TplRuleSet.id).where(TplRuleSet.tenant_id == tenant_id, TplRuleSet.state == "IN_FORCE").limit(1)):
        return None
    ctx = system_context(tenant_id, "property tax")
    again = await _same(db, tenant_id, prop.id)
    if again is not None and again.source == "PTX":
        return again.case_no
    try:
        spot: Optional[Spot] = await _of_property(db, tenant_id, prop)
    except Exception:  # the property has no place on the map yet
        spot = None
    name, mobile, user = await owner_of(db, tenant_id, prop.id)
    case = await new_case(db, ctx, "BRS", title=f"Less space in front than permitted at {prop.upin}", title_te=f"{prop.upin}: ముందు ఖాళీ తక్కువ", state="OFFICE", spot=spot, v={"person": name, "mobile": mobile},
                          more={"approvedFt": float(referral.approved_ft), "measuredFt": float(referral.measured_ft), "why": referral.note}, source="PTX", source_no=referral.referral_no, said="Sent by Property Tax", said_te="ఆస్తి పన్ను విభాగం పంపింది")
    case.username, case.property_id, case.upin, case.ward_id, case.address = user, prop.id, prop.upin, prop.ward_id, prop.address
    await plan_visit(db, ctx, case, "SITE", today(), None)
    await db.commit()
    return case.case_no


async def _tell_property_tax(db: AsyncSession, ctx: TplContext, h: TplHandoff) -> str:
    from app.api.v1.ptx.setbacks import answer_referral
    from app.db.ptx_dispute_models import PtxPlanningReferral
    from app.schemas.ptx_disputes import ReferralAnswer
    d = loads(h.details_json, {})
    r = await db.scalar(select(PtxPlanningReferral).where(PtxPlanningReferral.tenant_id == ctx.tenant_id, PtxPlanningReferral.referral_no == h.ref_no))
    if r is None or r.status != "SENT":  # somebody there typed the answer in from the letter
        return f"{h.ref_no} already had its answer"
    note_ = d["note"] if len(d["note"]) >= 5 else f"Town Planning: {d['note']}"
    await answer_referral(h.ref_no, ReferralAnswer(answer=d["answer"], reference_no=d["ref"], note=note_[:2000], measured_setback_ft=d.get("seenFt") if d["answer"] == "NO_DEVIATION" else None), _robot(ctx.tenant_id), db)
    return f"{h.ref_no} answered" + (", the setback penalty ends" if d["answer"] != "TO_BE_REMOVED" else ", the penalty stays")


DELIVER[("PTX", "SETBACK")] = _tell_property_tax

register(Flow(
    "BRS", "TBR", "Regularise a building", "భవన క్రమబద్ధీకరణ", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Seen and checked", "పరిశీలన"), ("CHARGES", "Pay the penalty", "జరిమానా చెల్లించండి"), ("DONE", "Regularised", "క్రమబద్ధీకరించబడింది")],
    ends={**COMMON_ENDS, "IN_ORDER": ("Nothing out of order", "తేడా లేదు")}, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "BRS"), "CHARGES": ("PERSON", "PAY")}, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks,
    paper=_paper, visit_asks=_visit_asks, visited=_visited, preview=_preview, preview_of=("use", "permittedSqm", "builtSqm"), reopens=True,
    acts=[Act("APPROVE", "Approve and charge", ("OFFICE",), "cases.work", _approve, _approve_asks, "main", locked=_locked, intro="The penalty is worked out from the figures below."), visit_act("OFFICE"),
          Act("IN_ORDER", "Nothing is out of order", ("OFFICE",), "cases.work", _in_order, (ask("reason", "What was found", "long", min=5, max=1000),), locked=_seen), send_back_act("OFFICE"),
          Act("REFUSE", "Refuse", ("OFFICE",), "cases.work", _no, (ask("reason", "Why it cannot be regularised", "long", hint="The owner reads this.", min=10, max=1000),), "danger", intro="The part over the permission is then to be removed."),
          Act("WITHDRAW", "Withdraw", ("PAY", "OFFICE", "SENT_BACK"), OWNER, _back_out, (REASON,), "danger", te="ఉపసంహరించుకోండి", intro="The application ends here. A fee already paid is not returned."),
          *[a for a in common_acts("PAY", "OFFICE") if a.code != "WITHDRAW"]],
    about="A building larger than its permission, or with less space around it, made regular on payment.", about_te="అనుమతి కంటే పెద్దగా లేదా చుట్టూ తక్కువ ఖాళీతో కట్టిన భవనాన్ని చెల్లింపుతో క్రమబద్ధీకరించడం."))
