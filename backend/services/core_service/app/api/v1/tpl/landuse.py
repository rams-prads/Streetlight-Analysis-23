"""
Change of land use (SRS TPL-FR-004): the fee, what the change does to the land around it, a public notice with objections, the Council's resolution, the
state's answer, the charges, and then the order. When the order is signed the plan in force changes, so every later check follows it.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, loads, not_found, today
from app.core.tpl_calc import inr, metres, sqm, worth
from app.core.tpl_charges import charge_lines
from app.db.session import get_write_db
from app.db.tpl_models import TplCase, TplObjection
from app.schemas.tpl import ObjectionIn

from .cases import (
    COMMON_ENDS, COMMON_WAITS, HEAD, OFFICE, Act, Flow, charge, check_again, close, common_acts, details, inform, issue, keep, land_asks, land_names, land_of, move, new_case, pay_or, person_asks, refuse_act, register, row, section,
    send_back_act, undo_unpaid, verdict,
)
from .common import TplContext, day_te, day_text, get_setting, new_doc_no, note, tpl_context
from .forms import ask, option
from .objections import add_objection, objection_dict, open_objections
from .plans import change_use
from .rules import rules_on
from .shapes import pieces_near
from .uploads import keep_papers
from .visits import visit_act

router = APIRouter()
BIG = ("COMMERCIAL", "MIXED", "INDUSTRIAL")


async def uses_to_ask(db: AsyncSession, tenant_id: str) -> List[Dict[str, Any]]:
    """The land uses somebody may ask for: those the city has a rate for, by the names of the rules' zones."""
    rates, zones = (await get_setting(db, tenant_id, "landUse"))["perSqm"], (await rules_on(db, tenant_id))["zones"]
    out = []
    for code in rates:
        z = next((z for z in zones if code in z["landUses"]), None)
        if z:
            out.append(option(code, z["name"], z.get("nameTe")))
    return out


async def use_name(db: AsyncSession, tenant_id: str, code: Optional[str]) -> str:
    z = next((z for z in (await rules_on(db, tenant_id))["zones"] if code in z["landUses"]), None)
    return z["name"] if z else (code or "").capitalize()


async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    return [*land_asks(), ask("newUse", "What the land should become", "select", te="భూమి దేనిగా మారాలి", options=await uses_to_ask(db, ctx.tenant_id)), ask("why", "Why", "long", te="కారణం", hint="People near the land read this in the public notice.", min=15, max=1500),
            *person_asks(not ctx.is_citizen), ask("papers", "Ownership papers", "files", te="యాజమాన్య పత్రాలు", hint="Title deed or link documents, as photos or PDF")]


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    spot, rates = await land_of(db, ctx, v), await get_setting(db, ctx.tenant_id, "landUse")
    if spot.is_point:
        return {"rows": [], "problem": "Draw the land on the map: the change needs its boundary."}
    size = spot.area_sqm or 0
    lines = charge_lines(await get_setting(db, ctx.tenant_id, "charges"), "LAND_USE", size, v["newUse"])
    later = worth(rates["perSqm"][v["newUse"]], size) + sum(x.amount for x in lines)
    return {"rows": [{"label": "Land", "labelTe": "భూమి", "value": sqm(size)}, {"label": "To pay now", "labelTe": "ఇప్పుడు చెల్లించాలి", "value": inr(rates["applicationFee"]), "strong": True},
                     {"label": "To pay if it is approved", "labelTe": "ఆమోదిస్తే చెల్లించాలి", "value": f"About {inr(later)}"}]}


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    spot = await land_of(db, ctx, v)
    if spot.is_point:
        raise bad_request("Draw the land on the map: the change needs its boundary.")
    name, name_te = land_names(spot)
    new_name = await use_name(db, ctx.tenant_id, v["newUse"])
    case = await new_case(db, ctx, "LAND_USE", title=f"Change {name} to {new_name.lower()}", title_te=f"{name_te}: భూ వినియోగ మార్పు", state="OFFICE", spot=spot, v=v, more={"newUse": v["newUse"], "why": v["why"]})
    old = [z["name"] for z in loads(case.checks_json, {}).get("zones") or []]
    keep(case, oldUse=" and ".join(old) or "Not in the plan")
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "DEED", "Ownership papers")
    await charge(db, ctx, case, "LAND_USE_FEE", (await get_setting(db, ctx.tenant_id, "landUse"))["applicationFee"], "Application for change of land use")
    await pay_or(db, ctx, case, "OFFICE")
    return case


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "PAY":
        await move(db, ctx, case, "OFFICE")
    elif case.state == "CHARGES":
        await move(db, ctx, case, "ORDER")


# what the change does to its surroundings

async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, a, out = details(case), loads(case.checks_json, {}), []
    road, want = a.get("road") or {}, 12 if d.get("newUse") in BIG else 9
    wide = road.get("plannedWidthM") or road.get("widthM")
    if wide:
        ok = wide >= want - 0.05
        out.append(verdict("ok" if ok else "warn", "Road", f"{road.get('name') or 'The road'} is {'about ' if road.get('approximate') else ''}{metres(road.get('widthM') or wide)} wide{f', planned {metres(wide)}' if wide != road.get('widthM') else ''}. {metres(want)} suits this use.", "Road plan", "రోడ్డు",
                           f"{road.get('name') or 'రోడ్డు'}: వెడల్పు {'సుమారు ' if road.get('approximate') else ''}{metres(road.get('widthM') or wide)}{f', ప్రణాళికలో {metres(wide)}' if wide != road.get('widthM') else ''}. ఈ వినియోగానికి {metres(want)} తగినది."))
    else:
        out.append(verdict("warn", "Road", f"The plan shows no road here. {metres(want)} suits this use.", "Road plan", "రోడ్డు", f"ప్రణాళికలో ఇక్కడ రోడ్డు లేదు. ఈ వినియోగానికి {metres(want)} తగినది."))
    if case.geometry:
        beside: Dict[str, float] = {}
        telugu: Dict[str, str] = {}
        ring = geo.buffer(case.geometry, 60)
        zones = (await rules_on(db, ctx.tenant_id))["zones"]
        for f in await pieces_near(db, ctx.tenant_id, geo.shape_bbox(ring), layers=("LANDUSE",)):
            size = geo.overlap_m2(ring, f.geometry) - geo.overlap_m2(case.geometry, f.geometry)
            if size > 5:
                zone = next((z for z in zones if f.kind in z["landUses"]), {"name": f.kind})
                name = zone["name"]
                beside[name], telugu[name] = beside.get(name, 0) + size, zone.get("nameTe") or name
        whole = sum(beside.values())
        if whole:
            same = await use_name(db, ctx.tenant_id, d.get("newUse"))
            most, fits = sorted(beside.items(), key=lambda x: -x[1])[:4], beside.get(same, 0) / whole >= 0.2
            shares, shares_te = (", ".join(f"{round(v / whole * 100)}% {word(k)}" for k, v in most) for word in (str.lower, telugu.get))
            out.append(verdict("ok" if fits else "warn", "Land around it", f"Within 60 m: {shares}." + ("" if fits else f" Little of it is {same.lower()}: say in the note why the change fits."), "Plan in force",
                               "చుట్టూ ఉన్న భూమి", f"60 మీ. లోపు: {shares_te}."))
    return out


# the steps

async def _publish(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    days = int((await get_setting(db, ctx.tenant_id, "objections"))["days"])
    until = today() + datetime.timedelta(days=days)
    keep(case, notice={"on": today(), "until": until, "text": v["text"]}, officeNote=v.get("note"))
    await move(db, ctx, case, "NOTICE", days=days + 1)
    note(db, ctx, "CASE", case.case_no, f"Public notice published. Objections until {day_text(until)}", te=f"బహిరంగ ప్రకటన ఇచ్చారు. అభ్యంతరాలు {day_te(until)} వరకు")
    await inform(db, case, "NOTICE_OUT", f"A public notice of your change of land use {case.case_no} is out. People may object until {day_text(until)}.", f"మీ భూ వినియోగ మార్పు {case.case_no} బహిరంగ ప్రకటన వెలువడింది. {day_te(until)} వరకు అభ్యంతరాలు స్వీకరిస్తారు.")
    return f"Published. Objections are open until {day_text(until)}."


async def _notice_text(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    text = f"{case.person} asks to change {sqm(case.area_sqm)} of land at {case.address or case.survey_no or 'the place on the map'} from {d.get('oldUse', '').lower()} to {(await use_name(db, ctx.tenant_id, d.get('newUse'))).lower()}. {d.get('why')}"
    return [ask("text", "The public notice", "long", value=text, min=30, max=3000), ask("note", "Note for the file", "long", optional=True, max=2000)]


async def _until(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    until = datetime.date.fromisoformat(details(case)["notice"]["until"])
    if today() <= until:
        return f"People may object until {day_text(until)}."
    n = await open_objections(db, ctx.tenant_id, "CASE", case.case_no)
    return f"{n} {'objection is' if n == 1 else 'objections are'} not answered yet." if n else None


async def _to_council(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, advice=v["advice"])
    await move(db, ctx, case, "COUNCIL")
    note(db, ctx, "CASE", case.case_no, f"Placed before the Council: {v['advice']}", te="పాలక మండలి ముందు ఉంచారు")
    return "Sent for the Council's resolution."


async def _resolve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, resolutionNo=v["resolutionNo"], resolutionOn=v["resolutionOn"])
    if v["decision"] == "NO":
        return await _turned_down(db, ctx, case, f"The Council did not agree (resolution {v['resolutionNo']}): {v.get('note') or 'no reason recorded'}")
    await move(db, ctx, case, "STATE")
    note(db, ctx, "CASE", case.case_no, f"The Council agreed: resolution {v['resolutionNo']} of {day_text(v['resolutionOn'])}. Sent to the state.", te=f"పాలక మండలి అంగీకరించింది: తీర్మానం {v['resolutionNo']}. రాష్ట్రానికి పంపారు.")
    return "Recorded. The file goes to the state for its approval."


async def _turned_down(db: AsyncSession, ctx: TplContext, case: TplCase, why: str) -> str:
    close(case, "REFUSED")
    case.decision_note = why
    await undo_unpaid(db, ctx, case)
    note(db, ctx, "CASE", case.case_no, why, te=f"తిరస్కరించబడింది: {why}")
    await inform(db, case, "REFUSED", f"Your change of land use {case.case_no} was not approved. {why}", f"మీ భూ వినియోగ మార్పు {case.case_no} ఆమోదించబడలేదు. {why}")
    return "Recorded. The applicant has been told."


async def _state_said(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "GO", f"State order {v['orderNo']}")
    keep(case, orderNo=v["orderNo"], orderOn=v["orderOn"])
    if v["decision"] == "NO":
        return await _turned_down(db, ctx, case, f"The state did not agree ({v['orderNo']}): {v.get('note') or 'no reason recorded'}")
    d, size = details(case), case.area_sqm or 0
    rate = (await get_setting(db, ctx.tenant_id, "landUse"))["perSqm"][d["newUse"]]
    await charge(db, ctx, case, "LAND_USE_FEE", worth(rate, size), f"Change of land use: {sqm(size)} at Rs {rate:g}")
    for x in charge_lines(await get_setting(db, ctx.tenant_id, "charges"), "LAND_USE", size, d["newUse"]):
        await charge(db, ctx, case, x.component, x.amount, f"{x.text}: {x.how}")
    note(db, ctx, "CASE", case.case_no, f"The state agreed: {v['orderNo']} of {day_text(v['orderOn'])}", te=f"రాష్ట్రం అంగీకరించింది: {v['orderNo']}, {day_te(v['orderOn'])}")
    if await pay_or(db, ctx, case, "ORDER", at="CHARGES"):
        await inform(db, case, "CHARGES", f"The state approved your change of land use {case.case_no}. Pay the charges and the order is signed.", f"మీ భూ వినియోగ మార్పు {case.case_no}ను రాష్ట్రం ఆమోదించింది. ఛార్జీలు చెల్లిస్తే ఉత్తర్వు జారీ అవుతుంది.")
        return "Recorded. The applicant has been told what to pay."
    return "Recorded. The order is ready to sign."


async def _sign(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    d = details(case)
    issue(case, await new_doc_no(db, ctx.tenant_id, "TLO", "land-use-order"))
    plan_no = await change_use(db, ctx, case_no=case.case_no, title=f"Land changed to {(await use_name(db, ctx.tenant_id, d['newUse'])).lower()}, {case.case_no}", geometry=case.geometry, land_use=d["newUse"], resolution_no=d["resolutionNo"], resolution_on=datetime.date.fromisoformat(d["resolutionOn"]),
                               notification_no=d["orderNo"], approximate=bool(case.is_approximate))
    keep(case, planNo=plan_no, signedBy=ctx.username)
    case.state, case.waits_for, case.due_on, case.closed_on = "DONE", "NONE", None, today()
    await db.flush()
    await check_again(db, ctx, case)
    ctx.extra["forget"] = True
    note(db, ctx, "CASE", case.case_no, f"Order {case.document_no} signed and the plan changed ({plan_no})", te=f"ఉత్తర్వు {case.document_no} జారీ చేశారు, ప్రణాళిక మారింది")
    await inform(db, case, "ORDER_OUT", f"The land use of your land is changed. Order {case.document_no}, code {case.document_code}.", f"మీ భూమి వినియోగం మార్చబడింది. ఉత్తర్వు {case.document_no}, కోడ్ {case.document_code}.")
    return f"Order {case.document_no} signed. The map now shows the new use."


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, n = details(case), details(case).get("notice") or {}
    return [section("What was asked", [row("Land", sqm(case.area_sqm) if case.area_sqm else None, "భూమి"), row("Now", d.get("oldUse"), "ఇప్పుడు"), row("To become", await use_name(db, ctx.tenant_id, d.get("newUse")), "మారాల్సినది"), row("Why", d.get("why"), "కారణం"),
                                       row("Address", case.address, "చిరునామా")], "అడిగినది"),
            section("What was decided", [row("Objections until", n.get("until") and day_text(datetime.date.fromisoformat(n["until"])), "అభ్యంతరాల గడువు"), row("Office's advice", d.get("advice"), "కార్యాలయ సిఫార్సు"),
                                         row("Council resolution", d.get("resolutionNo") and f"{d['resolutionNo']}, {day_text(datetime.date.fromisoformat(d['resolutionOn']))}", "పాలక మండలి తీర్మానం"),
                                         row("State order", d.get("orderNo") and f"{d['orderNo']}, {day_text(datetime.date.fromisoformat(d['orderOn']))}", "రాష్ట్ర ఉత్తర్వు"), row("Change to the plan", d.get("planNo"), "ప్రణాళిక మార్పు")], "నిర్ణయించినది")]


async def _extra(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    n = details(case).get("notice")
    if not n:
        return {}
    rows = (await db.execute(select(TplObjection).where(TplObjection.tenant_id == ctx.tenant_id, TplObjection.ref_type == "CASE", TplObjection.ref_no == case.case_no).order_by(TplObjection.created_at.desc()))).scalars().all()
    return {"notice": {**n, "open": case.state == "NOTICE" and today().isoformat() <= n["until"]}, "objections": [objection_dict(o, full=not ctx.is_citizen) for o in rows]}


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    return {"title": "Order changing the use of land", "titleTe": "భూ వినియోగ మార్పు ఉత్తర్వు", "says": f"The use of the land below is changed from {d.get('oldUse', '').lower()} to {(await use_name(db, ctx.tenant_id, d.get('newUse'))).lower()} from {day_text(case.issued_on)}.",
            "rows": [row("Land", sqm(case.area_sqm), "భూమి"), row("Council resolution", f"{d['resolutionNo']} of {day_text(datetime.date.fromisoformat(d['resolutionOn']))}", "పాలక మండలి తీర్మానం"), row("State order", f"{d['orderNo']} of {day_text(datetime.date.fromisoformat(d['orderOn']))}", "రాష్ట్ర ఉత్తర్వు"),
                     row("Change to the plan", d.get("planNo"), "ప్రణాళిక మార్పు")], "signedBy": d.get("signedBy"), "notes": ["A building on this land still needs its own building permission."]}


# the notice, for everybody

async def open_notices(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    """Changes of land use people may object to now, in the shape of a draft plan. The applicant's phone stays private."""
    out = []
    for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind == "LAND_USE", TplCase.state == "NOTICE"))).scalars().all():
        d = details(c)
        until = datetime.date.fromisoformat(d["notice"]["until"])
        if until < today():
            continue
        mine = (await db.execute(select(TplObjection).where(TplObjection.tenant_id == ctx.tenant_id, TplObjection.ref_no == c.case_no, TplObjection.username == ctx.username).order_by(TplObjection.created_at.desc()))).scalars().all() if ctx.is_citizen else []
        new = await use_name(db, ctx.tenant_id, d["newUse"])
        out.append({"refType": "CASE", "planNo": c.case_no, "name": f"Change of land use: {d['oldUse'].lower()} to {new.lower()}", "nameTe": "భూ వినియోగ మార్పు", "kind": "LAND_USE", "state": "OBJECTIONS", "about": d["notice"]["text"], "aboutTe": None, "publishedOn": d["notice"]["on"],
                    "objectionsUntil": until, "pieces": 1, "features": [{"id": c.case_no, "layer": "LANDUSE", "key": c.case_no, "name": c.address, "kind": d["newUse"], "kindName": new, "change": f"{sqm(c.area_sqm)} from {d['oldUse'].lower()} to {new.lower()}",
                                                                         "changeTe": f"{c.area_sqm or 0:,.0f} చ.మీ. భూ వినియోగ మార్పు", "geometry": c.geometry, "approximate": c.is_approximate}], "papers": [], "mine": [objection_dict(o) for o in mine]})
    return out


@router.post("/cases/{case_no}/object", status_code=201)
async def object_to_case(case_no: str, p: ObjectionIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Anybody may object while the notice runs; the applicant cannot object to their own."""
    ctx.require("portal.use", "plans.manage")
    c = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == case_no.strip().upper(), TplCase.kind == "LAND_USE"))
    if c is None or c.state != "NOTICE":
        raise not_found("This is not open for objections.")
    if ctx.is_citizen and c.username == ctx.username:
        raise bad_request("This is your own application.")
    o = await add_objection(db, ctx, "CASE", c.case_no, datetime.date.fromisoformat(details(c)["notice"]["until"]), p, f"the change of land use {c.case_no}")
    await db.commit()
    return {"objectionNo": o.objection_no, "message": f"Objection {o.objection_no} received."}


DECISION = ask("decision", "Decision", "choice", options=[option("YES", "Agreed"), option("NO", "Not agreed")])
WHY_NOT = ask("note", "Reason", "long", when={"decision": "NO"}, min=5, max=1000)

register(Flow(
    "LAND_USE", "TCU", "Change of land use", "భూ వినియోగ మార్పు", "LAND",
    steps=[("PAY", "Pay the fee", "రుసుము చెల్లించండి"), ("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("NOTICE", "Public notice", "బహిరంగ ప్రకటన"), ("COUNCIL", "Council resolution", "పాలక మండలి తీర్మానం"), ("STATE", "Sent to the state", "రాష్ట్రానికి పంపారు"),
           ("CHARGES", "Pay the charges", "ఛార్జీలు చెల్లించండి"), ("ORDER", "Order to sign", "ఉత్తర్వుపై సంతకం"), ("DONE", "Changed", "మార్చబడింది")],
    ends=COMMON_ENDS, waits={**COMMON_WAITS, "OFFICE": (OFFICE, "LAND_USE"), "NOTICE": (OFFICE, None), "COUNCIL": (HEAD, "LAND_USE"), "STATE": (OFFICE, "LAND_USE"), "CHARGES": ("PERSON", "PAY"), "ORDER": (HEAD, "CERTIFICATE")},
    open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, facts=_facts, checks=_checks, extra=_extra, paper=_paper, preview=_preview, preview_of=("land", "newUse"),
    acts=[Act("PUBLISH", "Publish the notice", ("OFFICE",), "cases.work", _publish, _notice_text, "main", intro="Anybody may object while the notice runs. The file cannot go to the Council before the time is over."),
          Act("COUNCIL", "Send to the Council", ("NOTICE",), "cases.work", _to_council, (ask("advice", "Your advice to the Council", "long", min=10, max=2000),), "main", locked=_until),
          Act("RESOLVE", "Record the resolution", ("COUNCIL",), "cases.approve", _resolve, (DECISION, ask("resolutionNo", "Resolution number", min=2, max=80), ask("resolutionOn", "Date of the resolution", "date", max="today"), WHY_NOT), "main"),
          Act("STATE", "Record the state's answer", ("STATE",), "cases.work", _state_said, (DECISION, ask("orderNo", "Order or letter number", min=2, max=80), ask("orderOn", "Date", "date", max="today"), WHY_NOT, ask("papers", "The order", "files", optional=True)), "main"),
          Act("SIGN", "Sign the order", ("ORDER",), "cases.approve", _sign, (), "main", intro="Signing changes the plan in force. Building Permissions and every later plot check follow it from today."),
          visit_act("OFFICE", "NOTICE"), send_back_act("OFFICE"), refuse_act("OFFICE", "NOTICE"), *common_acts("PAY", "OFFICE", "NOTICE")],
    about="Land kept for one use in the plan, such as homes, given another, such as shops.", about_te="ప్రణాళికలో ఒక వినియోగానికి ఉన్న భూమిని మరో వినియోగానికి మార్చడం."))
