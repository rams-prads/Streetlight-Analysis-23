"""
Enforcement (SRS TPL-FR-013, 014, 017): building without permission, encroachments on public land and advertisements without permission. All three go the same
way: the site is seen, notices go out in the order the law sets, and only when the last one has run out does the city act. The next notice stays locked until
the one before it was served and its days are over. What it cost is charged to the owner, and may be moved to the property's dues.

Regularising a building (brs.py) and removal drives (drives.py) build on this.
"""
import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, not_found, today, utcnow
from app.core.tpl_calc import HALF_PAISA, document_code, inr, money, sqm, worth
from app.db.ptx_models import PtxCitizenLink, PtxParty, PtxProperty
from app.db.session import get_read_db
from app.db.tpl_land_models import TplGoods
from app.db.tpl_models import TplCase, TplNotice, TplVisit
from app.db.trl_models import TrlVendor

from .cases import (
    FIELD, FLOWS, HEAD, NONE, OFFICE, PERSON, Act, Flow, charge, close, details, get_case, inform, issue, keep, land_asks, land_names, land_of, move, new_case, pay_or, register, row, section, undo_unpaid, verdict, _add_papers,
)
from .check import Spot, find_spot
from .common import TplContext, day_te, day_text, get_setting, named, new_doc_no, note, system_context, tpl_context, ward_here, ward_number, wards_of
from .forms import ask, option, options_of
from .handoff import DELIVER, hand_over
from .jobs import JOBS
from .uploads import keep_papers
from .visits import inspectors, plan_visit, visit_act, waiting_visit

router = APIRouter()
N = TplNotice
KINDS = ("ILLEGAL", "ENCROACH", "ADVERT_OUT")
OPEN = ("FOUND", "NOTICES", "READY", "ORDER", "ACTION", "COST", "COURT", "BRS")
SERVED_HOW = {"HAND": ("Given by hand", "చేతికి ఇచ్చారు"), "PASTED": ("Pasted at the site", "స్థలంలో అతికించారు"), "POST": ("Sent by registered post", "రిజిస్టర్డ్ పోస్టులో పంపారు")}


# ------------------------------------------------------------------------------------------------
# Whose it is
# ------------------------------------------------------------------------------------------------

async def owner_of(db: AsyncSession, tenant_id: str, property_id: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """(name, mobile, sign-in) of a property's owner, as Property Tax has them."""
    if not property_id:
        return None, None, None
    p = (await db.execute(select(PtxParty.full_name, PtxParty.mobile_number).where(PtxParty.property_id == property_id, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)).order_by(PtxParty.id).limit(1))).first()
    user = await db.scalar(select(PtxCitizenLink.username).where(PtxCitizenLink.tenant_id == tenant_id, PtxCitizenLink.property_id == property_id).order_by(PtxCitizenLink.linked_at).limit(1))
    return (p[0], p[1], user) if p else (None, None, user)


async def tell_desk(db: AsyncSession, ctx: TplContext, case: TplCase, step: str, remark: str, visit: Optional[TplVisit] = None) -> None:
    """The complaint this came from hears what was done (I-08)."""
    if case.source != "GRV":
        return
    from app.api.v1.grv.handoff import relay
    from app.core.module_kit import loads
    photo = (loads(visit.photos_json, []) or [None])[0] if visit is not None else None
    await relay(db, ctx.tenant_id, "TPL", case.case_no, step, ctx.username, remark=remark, photo_ref=photo, lat=visit.seen_latitude if visit is not None else None, lng=visit.seen_longitude if visit is not None else None,
                distance=visit.away_m if visit is not None else None)


# ------------------------------------------------------------------------------------------------
# Notices, in their order
# ------------------------------------------------------------------------------------------------

async def notices_of(db: AsyncSession, tenant_id: str, ref_no: str) -> List[TplNotice]:
    await db.flush()
    return list((await db.execute(select(N).where(N.tenant_id == tenant_id, N.ref_no == ref_no).order_by(N.created_at, N.notice_no))).scalars().all())


async def ladder(db: AsyncSession, tenant_id: str, kind: str) -> List[Dict[str, Any]]:
    return (await get_setting(db, tenant_id, "notices"))[kind]


def _round(case: TplCase, sent: Sequence[TplNotice]) -> List[TplNotice]:
    """The notices that count: after a court or the Commissioner sent it back to the start, the order begins again."""
    after = details(case).get("noticesFrom")
    return [n for n in sent if not after or n.notice_no > after]


async def where_at(db: AsyncSession, tenant_id: str, case: TplCase) -> Tuple[Optional[Dict[str, Any]], Optional[TplNotice], Optional[str]]:
    """(the next notice of the order or None after the last, the last one sent, why nothing more may be done yet)."""
    steps, sent = await ladder(db, tenant_id, case.kind), _round(case, await notices_of(db, tenant_id, case.case_no))
    codes = {n.code for n in sent}
    following = next((s for s in steps if s["code"] not in codes), None)
    last = sent[-1] if sent else None
    if last is None:
        return following, None, None
    if last.served_on is None:
        return following, last, f"{last.title} {last.notice_no} is not served yet."
    if last.answer and (named(steps, last.code) or {}).get("mayAnswer"):
        return following, last, None  # heard: the city need not wait for the last day
    if last.answer_by and today() <= last.answer_by:
        return following, last, f"The owner has until {day_text(last.answer_by)}. This opens on {day_text(last.answer_by + datetime.timedelta(days=1))}."
    return following, last, None


async def _notice_shown(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
    return (await where_at(db, ctx.tenant_id, case))[0] is not None


async def _all_sent(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
    return (await where_at(db, ctx.tenant_id, case))[0] is None


async def _wait(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    return (await where_at(db, ctx.tenant_id, case))[2]


async def _notice_intro(db: AsyncSession, ctx: TplContext, case: TplCase) -> str:
    following = (await where_at(db, ctx.tenant_id, case))[0]
    return f"{following['name']}. " + (f"{following['days']} days run from the day it is served." if following["days"] else "")


async def _notice_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    following, last, _ = await where_at(db, ctx.tenant_id, case)
    heard = [ask("considered", "What you found on the owner's answer", "long", hint=f"They said: {last.answer}", min=10, max=2000)] if last is not None and last.answer else []
    return [*heard, ask("text", "What the notice says", "long", value=f"{what_found(case)} {following['says']}", min=30, max=3000)]


def what_found(case: TplCase) -> str:
    d, place = details(case), case.address or case.upin or (f"survey number {case.survey_no}" if case.survey_no else "the place marked on the map")
    if case.kind == "ILLEGAL":
        size = f" of {sqm(d['areaSqm'])}" if d.get("areaSqm") else ""
        return f"Construction{size} without or beyond permission was found at {place}{_seen(d)}."
    if case.kind == "ENCROACH":
        size = f" Public land taken: {sqm(d['areaSqm'])}." if d.get("areaSqm") else ""
        return f"An encroachment on public land was found at {place}{_seen(d)}.{size}"
    return f"An advertisement without permission stands at {place}{_seen(d)}."


def _seen(d: Dict[str, Any]) -> str:
    return f" on {day_text(datetime.date.fromisoformat(d['seenOn']))}" if d.get("seenOn") else ""


async def _send_notice(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    step, last, _ = await where_at(db, ctx.tenant_id, case)
    if v.get("considered"):
        note(db, ctx, "CASE", case.case_no, f"The owner's answer to {last.notice_no} was considered: {v['considered']}", te=f"{last.notice_no}కు యజమాని సమాధానం పరిశీలించారు: {v['considered']}")
    n = TplNotice(tenant_id=ctx.tenant_id, notice_no=await new_doc_no(db, ctx.tenant_id, "TNT", "notice"), ref_type="CASE", ref_no=case.case_no, code=step["code"], title=step["name"], text=v["text"], answer_days=int(step["days"]), code_check="-",
                  issued_by=ctx.username, issued_on=today())
    n.code_check = document_code("NOTICE", n.notice_no, n.issued_on.isoformat())
    db.add(n)
    case.waits_for, case.due_on = FIELD, today() + datetime.timedelta(days=2)
    note(db, ctx, "CASE", case.case_no, f"{step['name']} {n.notice_no} sent out to be served", te=f"{step.get('nameTe') or step['name']} {n.notice_no} అందజేయడానికి పంపారు")
    return f"{n.notice_no} is ready. The building inspector serves it."


def _unserved(served: bool):
    async def shown(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
        last = (await where_at(db, ctx.tenant_id, case))[1]
        return last is not None and (last.served_on is not None) == served and (not served or last.answer is None)
    return shown


SERVE = (ask("how", "How it was served", "choice", options=[option(k, *x) for k, x in SERVED_HOW.items()]), ask("proof", "Photo of it given or pasted", "proof", when={"how": ["HAND", "PASTED"]}),
         ask("postNo", "Registered post number", when={"how": "POST"}, min=5, max=60), ask("servedOn", "Received on", "date", when={"how": "POST"}, max="today", value="today"))


async def _served(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    n = (await where_at(db, ctx.tenant_id, case))[1]
    n.served_on, n.served_how, n.served_photo = v.get("servedOn") or today(), v["how"], v.get("photoRef")
    if n.served_on < n.issued_on:
        raise bad_request(f"It was issued on {day_text(n.issued_on)}, so it cannot have been received before.")
    n.answer_by = n.served_on + datetime.timedelta(days=n.answer_days)
    case.waits_for, case.due_on = PERSON, n.answer_by
    how, how_te = SERVED_HOW[v["how"]]
    note(db, ctx, "CASE", case.case_no, f"{n.title} {n.notice_no} served: {how.lower()}" + (f" ({v['postNo']})" if v.get("postNo") else "") + f". Time until {day_text(n.answer_by)}", te=f"నోటీసు {n.notice_no}: {how_te}. గడువు {day_te(n.answer_by)}")
    await inform(db, case, "NOTICE", f"{n.title} {n.notice_no} for {case.address or case.case_no}. You have until {day_text(n.answer_by)}. Code {n.code_check}.", f"నోటీసు {n.notice_no}: {day_te(n.answer_by)} వరకు గడువు. కోడ్ {n.code_check}.")
    # the person who complained is told now: from here on the time belongs to the law, not to the desk
    await tell_desk(db, ctx, case, "RESOLVED", f"The site was checked and a notice was served on {day_text(n.served_on)}. The case goes on as {case.case_no} until it is put right.")
    return f"Served. The owner has until {day_text(n.answer_by)}."


async def _answered(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    n = (await where_at(db, ctx.tenant_id, case))[1]
    n.answer, n.answered_at, n.answer_file = v["answer"], utcnow(), (v.get("papers") or [None])[0]
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "REPLY", f"Answer to {n.notice_no}")
    case.waits_for = OFFICE
    note(db, ctx, "CASE", case.case_no, f"Owner's answer to {n.notice_no}: {v['answer']}", te=f"{n.notice_no}కు యజమాని సమాధానం: {v['answer']}")
    return "Your answer is with the planning office."


def notice_dict(n: TplNotice, public: bool = False) -> Dict[str, Any]:
    how = SERVED_HOW.get(n.served_how or "")
    return {"noticeNo": n.notice_no, "code": n.code, "title": n.title, "text": n.text, "days": n.answer_days, "issuedOn": n.issued_on, "issuedBy": None if public else n.issued_by, "servedOn": n.served_on, "servedHow": how[0] if how else None,
            "servedHowTe": how[1] if how else None, "photo": n.served_photo, "answerBy": n.answer_by, "answer": n.answer, "answeredAt": n.answered_at, "over": bool(n.answer_by and n.answer_by < today())}


async def notice_paper(db: AsyncSession, tenant_id: str, n: TplNotice, case: TplCase) -> Dict[str, Any]:
    step = named(await ladder(db, tenant_id, case.kind), n.code) or {}
    rows = [row("Case", case.case_no, "కేసు"), row("Days to act", f"{n.answer_days} from the day it is served" if n.answer_days else None, "గడువు రోజులు"), row("Served", f"{SERVED_HOW[n.served_how][0]}, {day_text(n.served_on)}" if n.served_on else None, "అందజేసినది"),
            row("Last day", day_text(n.answer_by) if n.answer_by else None, "చివరి రోజు")]
    return {"documentNo": n.notice_no, "code": n.code_check, "issuedOn": n.issued_on, "validUntil": None, "caseNo": case.case_no, "person": case.person, "firm": case.firm, "address": case.address, "wardNumber": ward_number(await wards_of(db, tenant_id), case.ward_id),
            "surveyNo": case.survey_no, "upin": case.upin, "areaSqm": case.area_sqm, "plot": case.geometry, "title": n.title, "titleTe": step.get("nameTe") or n.title, "says": n.text, "rows": [r for r in rows if r["value"]], "signedBy": n.issued_by,
            "notes": ["You may answer in writing at the planning office, or online if the property is in your sign-in.", "Scan the code to check that this notice is genuine."]}


@router.get("/notices/{notice_no}/paper")
async def print_notice(notice_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view", "portal.use")
    n = await db.scalar(select(N).where(N.tenant_id == ctx.tenant_id, N.notice_no == notice_no.strip().upper(), N.ref_type == "CASE"))
    if n is None:
        raise not_found("This notice was not found.")
    return await notice_paper(db, ctx.tenant_id, n, await get_case(db, ctx, n.ref_no))


async def notices_over(db: AsyncSession, ctx: TplContext) -> int:
    """Nightly: when an owner's time is over the case is the office's again; after the last notice an encroachment goes on the removal list."""
    n = 0
    for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind.in_(KINDS), TplCase.state == "NOTICES", TplCase.waits_for == PERSON))).scalars().all():
        following, last, why = await where_at(db, ctx.tenant_id, c)
        if why or last is None:
            continue
        if following is None and c.kind != "ILLEGAL":
            await _to_ready(db, ctx, c)
        else:
            c.waits_for, c.due_on = OFFICE, today() + datetime.timedelta(days=(await get_setting(db, ctx.tenant_id, "days"))["ILLEGAL"])
        n += 1
    return n


JOBS["noticesOver"] = notices_over


# ------------------------------------------------------------------------------------------------
# Opening a case
# ------------------------------------------------------------------------------------------------

ILLEGAL_WHAT = [option("NO_PERMIT", "Building with no permission"), option("BEYOND", "More floors or area than permitted"), option("SETBACK", "Gaps around the building taken up"), option("USE", "Used for something not permitted")]


async def _asks(db: AsyncSession, ctx: TplContext, kind: str) -> List[Dict[str, Any]]:
    if kind == "ILLEGAL":
        land = land_asks("area", hint="Give a property or survey number, or mark the building on the map below.")
        what = [ask("what", "What is wrong", "select", options=ILLEGAL_WHAT), ask("permitNo", "Building permission number", optional=True, max=40, hint="When there is one")]
    elif kind == "ENCROACH":
        land = [ask("plot", "The place on the map", "shape", shape="point")]
        what = [ask("what", "What is taken up", "select", options=options_of((await get_setting(db, ctx.tenant_id, "encroach"))["kinds"])), ask("address", "Where it is", min=5, max=300)]
    else:
        land = [ask("plot", "The place on the map", "shape", shape="point")]
        what = [ask("what", "What stands there", "select", options=options_of((await get_setting(db, ctx.tenant_id, "adverts"))["kinds"])), ask("address", "Where it is", min=5, max=300), ask("firm", "Company named on it", optional=True, max=200)]
    return [*land, *what, ask("says", "What was seen or reported", "long", min=10, max=2000), ask("person", "Owner or person responsible", optional=True, max=200, hint="Left empty, the owner is taken from the property"),
            ask("mobile", "Their mobile", "mobile", optional=True), ask("photos", "Photos", "files", optional=True)]


async def open_case(db: AsyncSession, ctx: TplContext, kind: str, spot: Optional[Spot], v: Dict[str, Any], *, source: Optional[str] = None, source_no: Optional[str] = None, said: Optional[str] = None) -> TplCase:
    """A case at its first step, with the visit it needs already on the inspector's list."""
    name, mobile, user = await owner_of(db, ctx.tenant_id, spot.property_id if spot else None)
    v = {**v, "person": v.get("person") or name, "mobile": v.get("mobile") or mobile}
    place = v.get("address") or (spot.address if spot else None) or (land_names(spot)[0] if spot else "a place to be found")
    what = {"ILLEGAL": "Construction", "ENCROACH": "Encroachment", "ADVERT_OUT": "Advertisement"}[kind]
    case = await new_case(db, ctx, kind, title=f"{what} at {place}", title_te=f"{FLOWS[kind].label_te}: {place}", state="FOUND", spot=spot, v=v, more={"what": v.get("what"), "says": v.get("says"), "permitNo": v.get("permitNo")}, source=source, source_no=source_no,
                          said=said or "Reported", said_te="నమోదైంది")
    case.username = user
    keep_papers(db, ctx, "CASE", case.case_no, v.get("photos"), "PHOTO", "When it was reported")
    await plan_visit(db, ctx, case, "SITE", today() + datetime.timedelta(days=1), None)
    return case


def _starter(kind: str):
    async def start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
        spot = await land_of(db, ctx, v)
        again = await near_case(db, ctx.tenant_id, kind, spot)
        if again is not None:
            raise bad_request(f"{again.case_no} is already open for this place. Add what you know to it.")
        return await open_case(db, ctx, kind, spot, v)
    return start


async def near_case(db: AsyncSession, tenant_id: str, kind: str, spot: Optional[Spot]) -> Optional[TplCase]:
    """An open case of this kind for the same property, or within 15 m."""
    if spot is None:
        return None
    lng, lat = spot.middle
    C, reach = TplCase, 0.002
    rows = (await db.execute(select(C).where(C.tenant_id == tenant_id, C.kind == kind, C.state.in_(OPEN), C.latitude.between(lat - reach, lat + reach), C.longitude.between(lng - reach, lng + reach)).order_by(C.created_at))).scalars().all()
    for c in rows:
        if (spot.property_id and c.property_id == spot.property_id) or (not (spot.property_id and c.property_id) and geo.distance_from(c.geometry or {"type": "Point", "coordinates": [c.longitude, c.latitude]}, lng, lat) <= 15):
            return c
    return None


def _opener(kind: str):
    async def asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
        return await _asks(db, ctx, kind)
    return asks


# ------------------------------------------------------------------------------------------------
# What the inspector reports
# ------------------------------------------------------------------------------------------------

STAGES = [option("GROUND", "Foundation"), option("WALLS", "Walls and pillars"), option("ROOF", "Roof laid"), option("DONE", "Finished")]
RESULT = [option("REMOVED", "Removed"), option("SEALED", "Sealed"), option("OWNER", "The owner had already put it right"), option("NOT_DONE", "Not done today")]


async def _visit_asks(db: AsyncSession, ctx: TplContext, case: TplCase, purpose: str) -> List[Dict[str, Any]]:
    if purpose == "REMOVAL":
        return [ask("result", "What was done", "choice", options=[o for o in RESULT if case.kind == "ILLEGAL" or o["value"] != "SEALED"]),
                ask("cost", "What it cost the city (₹)", "money", when={"result": ["REMOVED", "SEALED"]}, min=0, max=10_000_000, value=None if case.kind == "ILLEGAL" else await _usual_cost(db, ctx, case), hint="Machines, workers and transport")]
    if purpose == "STOPPED":
        return [ask("going", "What you found", "choice", options=[option("STOPPED", "Work has stopped"), option("GOING", "Work is going on"), option("PUT_RIGHT", "The owner has put it right")])]
    if case.kind == "ILLEGAL":
        return [ask("found", "What you found", "choice", options=[option("UNAUTH", "Built without or beyond permission"), option("OK", "Nothing unlawful")]), ask("areaSqm", "Unauthorised area (sq m)", "number", when={"found": "UNAUTH"}, min=1, max=100_000),
                ask("stage", "How far it is built", "select", options=STAGES, when={"found": "UNAUTH"}), ask("going", "Is work going on now", "choice", options=[option("GOING", "Yes"), option("STOPPED", "No")], when={"found": "UNAUTH"})]
    if case.kind == "ENCROACH":
        return [ask("found", "What you found", "choice", options=[option("BUILT", "A building, wall or step on public land"), option("GOODS", "A shop's goods or boards"), option("VENDOR", "A street vendor"), option("OK", "No encroachment")]),
                ask("covNo", "Vending certificate or survey number", when={"found": "VENDOR"}, optional=True, max=30, hint="On the vendor's card. Leave empty when they have none"), ask("areaSqm", "Public land taken (sq m)", "number", when={"found": ["BUILT", "GOODS"]}, min=0.1, max=100_000),
                ask("person", "Who is responsible", when={"found": ["BUILT", "GOODS", "VENDOR"]}, optional=True, max=200, value=case.person), ask("mobile", "Their mobile", "mobile", when={"found": ["BUILT", "GOODS", "VENDOR"]}, optional=True, value=case.mobile)]
    return [ask("found", "What you found", "choice", options=[option("OUT", "It stands without permission"), option("OK", "It has permission, or is gone")]), ask("areaSqm", "Its size (sq m)", "number", when={"found": "OUT"}, min=0.1, max=1000)]


async def _visited(db: AsyncSession, ctx: TplContext, case: TplCase, visit: TplVisit, found: Dict[str, Any]) -> Optional[str]:
    if visit.purpose == "REMOVAL":
        return await removed(db, ctx, case, found["result"], found.get("cost"), visit)
    if found.get("going") == "PUT_RIGHT":
        return await _put_right(db, ctx, case, "The inspector saw that it was put right", visit)
    if case.state != "FOUND":
        keep(case, going=found.get("going"))
        if case.waits_for == FIELD:
            case.waits_for = OFFICE
        return None
    if found["found"] == "OK":
        return await _nothing(db, ctx, case, "Nothing unlawful was found at the site", visit)
    if found["found"] == "VENDOR":
        said = await _vendor(db, ctx, case, found, visit)
        if said:
            return said
    case.person, case.mobile = found.get("person") or case.person, found.get("mobile") or case.mobile
    keep(case, seenOn=today(), areaSqm=found.get("areaSqm"), stage=found.get("stage"), going=found.get("going"), found=found["found"])
    await move(db, ctx, case, "NOTICES")
    await tell_desk(db, ctx, case, "STARTED", "The site was checked and a notice is being sent.", visit)
    return "Reported. The office sends the notice."


async def _vendor(db: AsyncSession, ctx: TplContext, case: TplCase, found: Dict[str, Any], visit: TplVisit) -> Optional[str]:
    """A vendor who was counted in the survey is protected by the Street Vendors Act: the vending section deals with them, not a removal drive."""
    no = (found.get("covNo") or "").strip().upper()
    x = await db.scalar(select(TrlVendor).where(TrlVendor.tenant_id == ctx.tenant_id, (TrlVendor.cov_no == no) | (TrlVendor.survey_no == no), TrlVendor.status.in_(("CERTIFIED", "WAITING")))) if no else None
    if no and x is None:
        raise bad_request(f"{no} is not a vendor in the survey. Check the card, or leave the number empty.")
    if x is None:
        return None
    case.person, case.mobile = x.name, x.mobile
    keep(case, vendorNo=x.cov_no or x.survey_no, seenOn=today())
    close(case, "VENDING")
    await hand_over(db, ctx, "TRL", "VENDOR", case.case_no, f"{x.name}, {x.cov_no or x.survey_no}, found at {case.address or 'the place on the map'}", case_no=case.case_no, ward_id=case.ward_id, details={"vendorNo": x.cov_no or x.survey_no, "note": visit.note})
    note(db, ctx, "CASE", case.case_no, f"{x.name} is a street vendor in the survey ({x.cov_no or x.survey_no}): passed to the vending section", te=f"{x.name} సర్వేలో ఉన్న వీధి వ్యాపారి: వెండింగ్ విభాగానికి పంపారు")
    await tell_desk(db, ctx, case, "RESOLVED", "The person is a registered street vendor. The vending section will move them to their place or settle it with them.", visit)
    return "The vendor is in the survey, so the vending section takes it from here."


async def _to_vending(db: AsyncSession, ctx: TplContext, h: Any) -> str:
    """A written warning in the vendor's record, where the vending section works."""
    from app.api.v1.trl.common import TrlContext
    from app.api.v1.trl.places import _inside_city
    from app.api.v1.trl.vending import record_action
    from app.core.module_kit import loads
    from app.schemas.trl import VendActionIn
    d = loads(h.details_json, {})
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == h.case_no))
    inside = case.latitude is not None and await _inside_city(db, ctx.tenant_id, case.longitude, case.latitude)  # that module takes no place outside the wards on its map
    said = await record_action(VendActionIn.model_validate({"kind": "WARNING", "vendor": d["vendorNo"], "place": (case.address or "Seen by the building inspector")[:200], "reason": f"Found on public land, {case.case_no}", "note": d.get("note"),
                                                            "latitude": case.latitude if inside else None, "longitude": case.longitude if inside else None}), TrlContext(tenant_id=ctx.tenant_id, user={}, username="town-planning-link", roles={"super_admin"}), db)
    return f"warning {said['action']['refNo']} recorded for the vendor"


DELIVER[("TRL", "VENDOR")] = _to_vending


# ------------------------------------------------------------------------------------------------
# How it ends
# ------------------------------------------------------------------------------------------------

async def _nothing(db: AsyncSession, ctx: TplContext, case: TplCase, why: str, visit: Optional[TplVisit] = None) -> str:
    close(case, "NOTHING")
    case.decision_note = why
    note(db, ctx, "CASE", case.case_no, f"Closed: {why}", te=f"ముగిసింది: {why}")
    await tell_desk(db, ctx, case, "RESOLVED", f"{why}.", visit)
    return "Closed. There is nothing to act on."


async def _put_right(db: AsyncSession, ctx: TplContext, case: TplCase, how: str, visit: Optional[TplVisit] = None) -> str:
    await undo_unpaid(db, ctx, case)
    close(case, "FIXED")
    note(db, ctx, "CASE", case.case_no, f"Closed: {how}", te="యజమాని సరిచేశారు: కేసు ముగిసింది")
    await tell_desk(db, ctx, case, "RESOLVED", "It was put right.", visit)
    await inform(db, case, "FIXED", f"Case {case.case_no} is closed: it was put right.", f"కేసు {case.case_no} ముగిసింది: సరిచేయబడింది.")
    return "Closed. It was put right."


async def _usual_cost(db: AsyncSession, ctx: TplContext, case: TplCase) -> Any:
    return (await get_setting(db, ctx.tenant_id, "adverts" if case.kind == "ADVERT_OUT" else "encroach"))["removalCost"]


async def removed(db: AsyncSession, ctx: TplContext, case: TplCase, result: str, cost: Any, visit: Optional[TplVisit] = None, goods: int = 0) -> str:
    """The city acted, or could not: the cost and the fine go to the owner; without a known owner the city bears it."""
    if result == "OWNER":
        return await _put_right(db, ctx, case, "The owner had already put it right", visit)
    if result == "NOT_DONE":
        case.waits_for = OFFICE
        note(db, ctx, "CASE", case.case_no, "Not done that day; to be planned again", te="ఆ రోజు పూర్తి కాలేదు; మళ్లీ నిర్ణయిస్తారు")
        return "Reported. The office plans it again."
    done = "Sealed" if result == "SEALED" else "Removed"
    keep(case, result=result, doneOn=today(), cost=money(cost or 0))
    note(db, ctx, "CASE", case.case_no, f"{done} by the city" + (f" at a cost of {inr(cost)}" if cost else ""), te=f"నగరపాలక సంస్థ {'సీలు వేసింది' if result == 'SEALED' else 'తొలగించింది'}" + (f", ఖర్చు {inr(cost)}" if cost else ""))
    await tell_desk(db, ctx, case, "RESOLVED", f"{done} by the city on {day_text(today())}.", visit)
    if not (case.person or case.firm):
        close(case, "DONE")
        note(db, ctx, "CASE", case.case_no, "Nobody is known to be responsible, so nothing is charged")
        return f"{done}. Nobody is known to be responsible, so nothing is charged."
    if cost:
        await charge(db, ctx, case, "REMOVAL_COST", cost, f"{done} by the city on {day_text(today())}")
    d = details(case)
    if case.kind == "ILLEGAL" and d.get("areaSqm"):
        rate = (await get_setting(db, ctx.tenant_id, "illegal"))["finePerSqm"]
        await charge(db, ctx, case, "PENALTY", worth(rate, d["areaSqm"]), f"Unauthorised area {sqm(d['areaSqm'])} at Rs {rate:g}")
    if case.kind == "ADVERT_OUT":
        await charge(db, ctx, case, "PENALTY", (await get_setting(db, ctx.tenant_id, "adverts"))["outFine"], "Advertisement without permission")
    if goods:
        await charge(db, ctx, case, "GOODS_CHARGE", (await get_setting(db, ctx.tenant_id, "encroach"))["returnCharge"], "Goods taken away and kept")
    if await pay_or(db, ctx, case, "DONE", at="COST"):
        from .cases import due_of
        due = await due_of(db, case)
        await inform(db, case, "COST", f"The city acted at {case.address or case.case_no}. {inr(due)} is to be paid by {day_text(case.due_on)}: case {case.case_no}.", f"కేసు {case.case_no}: {inr(due)} {day_te(case.due_on)} లోపు చెల్లించాలి.")
        return f"{done}. {inr(due)} is charged to the owner."
    close(case, "DONE")
    return f"{done}. The case is closed."


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "COST":
        close(case, "DONE")
        kept = (await db.execute(select(TplGoods.goods_no).where(TplGoods.tenant_id == ctx.tenant_id, TplGoods.case_no == case.case_no, TplGoods.state == "KEPT"))).scalars().all()
        note(db, ctx, "CASE", case.case_no, "Paid in full" + (". The goods may be collected" if kept else ""), te="పూర్తిగా చెల్లించారు" + (". వస్తువులు తీసుకోవచ్చు" if kept else ""))


async def _unpaid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "DONE":
        case.closed_on = None
        await move(db, ctx, case, "COST")
        note(db, ctx, "CASE", case.case_no, "The payment did not stand: it is owed again", te="చెల్లింపు చెల్లలేదు: మళ్లీ చెల్లించాలి")


async def _to_dues(db: AsyncSession, ctx: TplContext, case: TplCase, _: Dict[str, Any]) -> str:
    await hand_over(db, ctx, "PTX", "DUES", case.case_no, f"Enforcement cost of {case.case_no} on {case.upin}", case_no=case.case_no, ward_id=case.ward_id)
    return "Sent to Property Tax. It is collected with the property's tax."


async def _dues_locked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    return f"The owner has until {day_text(case.due_on)} to pay." if case.due_on and today() <= case.due_on else None


async def _has_property(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
    return bool(case.property_id)


async def _dues_to_property(db: AsyncSession, ctx: TplContext, h: Any) -> str:
    """The money owed moves from this ledger to the property's, both in one saving, so it is never owed twice or lost."""
    from app.api.v1.ptx.common import post_ledger
    from .cases import due_of, ref_of
    from .common import take_off
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == h.case_no).with_for_update())
    prop = await db.get(PtxProperty, case.property_id)
    due = await due_of(db, case)
    if due <= HALF_PAISA:
        return "nothing was owed any more"
    if prop is None or prop.status != "ACTIVE":
        raise bad_request(f"{case.upin} is no longer an active property.")
    await take_off(db, ctx, ref_of(case), due, "CORRECTION", "ADJUSTMENT", f"Moved to the dues of property {prop.upin}")
    await post_ledger(db, "town-planning-link", prop=prop, txn_type="FEE", component="FEES", bucket="FEE", amount=due, reference_no=case.case_no, narration=f"Town Planning enforcement {case.case_no}", dedupe_key=f"tpl-dues:{case.case_no}")
    close(case, "DONE")
    note(db, ctx, "CASE", case.case_no, f"{inr(due)} added to the dues of property {prop.upin}", te=f"{inr(due)} ఆస్తి {prop.upin} బకాయిలకు చేర్చారు")
    return f"{inr(due)} added to the property's dues"


DELIVER[("PTX", "DUES")] = _dues_to_property


# ------------------------------------------------------------------------------------------------
# Steps
# ------------------------------------------------------------------------------------------------

async def _to_ready(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    await move(db, ctx, case, "READY")
    note(db, ctx, "CASE", case.case_no, "The time of the last notice is over: on the removal list", te="చివరి నోటీసు గడువు ముగిసింది: తొలగింపు జాబితాలో ఉంది")


async def _ready(db: AsyncSession, ctx: TplContext, case: TplCase, _: Dict[str, Any]) -> str:
    await _to_ready(db, ctx, case)
    return "On the removal list. Add it to a drive, or plan its removal."


async def _ask_order(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    last = (await where_at(db, ctx.tenant_id, case))[1]
    if v.get("considered"):
        note(db, ctx, "CASE", case.case_no, f"The owner's answer to {last.notice_no} was considered: {v['considered']}", te=f"యజమాని సమాధానం పరిశీలించారు: {v['considered']}")
    keep(case, advice=v["advice"], wanted=v["wanted"])
    await move(db, ctx, case, "ORDER")
    note(db, ctx, "CASE", case.case_no, f"Sent to the Commissioner to order it: {v['advice']}", te="కమిషనర్ ఉత్తర్వు కోసం పంపారు", public=False)
    return "Sent to the Commissioner."


async def _order_wanted(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    last = (await where_at(db, ctx.tenant_id, case))[1]
    heard = [ask("considered", "What you found on the owner's answer", "long", hint=f"They said: {last.answer}", min=10, max=2000)] if last is not None and last.answer else []
    return [*heard, ask("wanted", "What should be done", "choice", options=WHAT_ORDER), ask("advice", "Your note to the Commissioner", "long", min=10, max=2000)]


WHAT_ORDER = [option("SEAL", "Seal the building"), option("DEMOLISH", "Demolish the unauthorised part")]


async def _order_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    return [ask("order", "The order", "choice", options=WHAT_ORDER, value=details(case).get("wanted")), ask("on", "Day it is done", "date", min="tomorrow", max=(today() + datetime.timedelta(days=60)).isoformat()),
            ask("who", "Inspector in charge", "select", options=await inspectors(db, ctx.tenant_id), optional=True, none="Any inspector of the ward"), ask("police", "Police station told", min=3, max=200), ask("engineer", "Engineering team or contractor", min=3, max=200),
            ask("remark", "Remark", "long", optional=True, max=1000)]


async def _order(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, order=v["order"], orderFor=v["on"], police=v["police"], engineer=v["engineer"], signedBy=ctx.username)
    issue(case, await new_doc_no(db, ctx.tenant_id, "TDO", "enforcement-order"))
    await move(db, ctx, case, "ACTION")
    case.due_on = v["on"]
    word = "Sealing" if v["order"] == "SEAL" else "Demolition"
    await plan_visit(db, ctx, case, "REMOVAL", v["on"], v.get("who"), f"{word}: {case.address or case.title}")
    note(db, ctx, "CASE", case.case_no, f"{word} ordered for {day_text(v['on'])}: {case.document_no}", te=f"{'సీలు' if v['order'] == 'SEAL' else 'కూల్చివేత'} ఉత్తర్వు {case.document_no}, {day_te(v['on'])}")
    await inform(db, case, "ORDER", f"{word} at {case.address or case.case_no} is ordered for {day_text(v['on'])}: order {case.document_no}. You may put it right yourself before then.", f"ఉత్తర్వు {case.document_no}: {day_te(v['on'])}న చర్య తీసుకుంటారు. అంతకు ముందే మీరు సరిచేయవచ్చు.")
    return f"Order {case.document_no} signed for {day_text(v['on'])}."


async def _not_ordered(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    if v["again"] == "AGAIN":
        sent = await notices_of(db, ctx.tenant_id, case.case_no)
        keep(case, noticesFrom=sent[-1].notice_no if sent else None)
    await move(db, ctx, case, "NOTICES")
    note(db, ctx, "CASE", case.case_no, f"The Commissioner did not order it: {v['reason']}" + (" Notices start again." if v["again"] == "AGAIN" else ""), te=f"కమిషనర్ ఉత్తర్వు ఇవ్వలేదు: {v['reason']}", public=False)
    return "Sent back to the planning office."


async def _court(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "COURT", f"Court order {v['courtNo']}")
    keep(case, court=v["court"], courtNo=v["courtNo"], courtFrom=case.state)
    case.state, case.waits_for, case.due_on = "COURT", NONE, None
    await hand_over(db, ctx, "LGL", "LEGAL", v["courtNo"], f"{case.title}: stopped by {v['court']}", case_no=case.case_no, ward_id=case.ward_id, details={"court": v["court"], "says": v["says"]})
    note(db, ctx, "CASE", case.case_no, f"Stopped by {v['court']}, case {v['courtNo']}: {v['says']}", te=f"కోర్టు నిలిపివేసింది: {v['court']}, కేసు {v['courtNo']}")
    return "Recorded. Nothing more is done until the court decides."


async def _court_over(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "COURT", "The court's decision")
    note(db, ctx, "CASE", case.case_no, f"The court decided: {v['says']}", te=f"కోర్టు నిర్ణయం: {v['says']}")
    if v["outcome"] == "DROP":
        await undo_unpaid(db, ctx, case)
        return await _nothing(db, ctx, case, "The court decided for the owner")
    if v["outcome"] == "AGAIN":
        sent = await notices_of(db, ctx.tenant_id, case.case_no)
        keep(case, noticesFrom=sent[-1].notice_no if sent else None)
    await move(db, ctx, case, "NOTICES" if v["outcome"] == "AGAIN" else details(case)["courtFrom"])
    if case.state == "ACTION" and not await waiting_visit(db, ctx.tenant_id, case.case_no):
        await plan_visit(db, ctx, case, "REMOVAL", today() + datetime.timedelta(days=3), None)
    return "The case goes on from where it was stopped." if v["outcome"] == "ON" else "The notices start again."


async def _fixed(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v["photos"], "PHOTO", "After it was put right")
    return await _put_right(db, ctx, case, v["how"])


async def _drop(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    return await _nothing(db, ctx, case, v["reason"].rstrip("."))


REPLY = (ask("answer", "Your answer to the notice", "long", te="నోటీసుకు మీ సమాధానం", min=10, max=3000), ask("papers", "Papers", "files", te="పత్రాలు", optional=True, hint="Your building permission, for example"))
COURT = (ask("court", "Which court", min=3, max=150), ask("courtNo", "Case number", min=2, max=60), ask("says", "What it ordered", "long", min=5, max=1000), ask("papers", "The order", "files", optional=True))
COURT_END = (ask("outcome", "What follows", "choice", options=[option("ON", "The case may go on"), option("AGAIN", "Notices must be given again"), option("DROP", "The case is dropped")]), ask("says", "What the court decided", "long", min=5, max=1000), ask("papers", "The decision", "files", optional=True))


def _acts(kind: str) -> List[Act]:
    alive = ("NOTICES", "READY", "ORDER", "ACTION")
    last = [Act("ASK_ORDER", "Ask the Commissioner for an order", ("NOTICES",), "cases.work", _ask_order, _order_wanted, "main", show=_all_sent, locked=_wait),
            Act("ORDER", "Sign the order", ("ORDER",), "cases.approve", _order, _order_asks, "main", intro="The owner is told. The inspector finds it on the day's list."),
            Act("NOT_ORDERED", "Send back", ("ORDER",), "cases.approve", _not_ordered, (ask("again", "What the office does", "choice", options=[option("LOOK", "Look at the case again"), option("AGAIN", "Give the notices again")]), ask("reason", "Why", "long", min=5, max=1000)))]
    ready = [Act("READY", "Put on the removal list", ("NOTICES",), "cases.work", _ready, (), "main", show=_all_sent, locked=_wait), visit_act("READY", purpose="REMOVAL", label="Plan its removal", tone="main")]
    return [Act("SERVED", "Notice served", ("NOTICES",), "visits.do", _served, SERVE, "main", show=_unserved(False)), Act("NOTICE", "Send the next notice", ("NOTICES",), "cases.work", _send_notice, _notice_asks, "main", intro=_notice_intro, show=_notice_shown, locked=_wait),
            Act("ANSWER", "Answer the notice", ("NOTICES",), "portal.use", _answered, REPLY, "main", te="నోటీసుకు సమాధానం ఇవ్వండి", show=_unserved(True)), *(last if kind == "ILLEGAL" else ready),
            Act("ANSWER_IN", "Record the owner's answer", ("NOTICES",), "cases.work", _answered, REPLY, show=_unserved(True)),
            Act("TO_DUES", "Add to the property's dues", ("COST",), "cases.work", _to_dues, (), "main", show=_has_property, locked=_dues_locked, intro="What is owed here moves to Property Tax and is collected with the property's tax."),
            visit_act("FOUND"), visit_act("NOTICES", purpose="STOPPED", label="See whether work stopped"), *([visit_act("ACTION", purpose="REMOVAL", label="Plan the day again", tone="main")] if kind == "ILLEGAL" else []),
            Act("FIXED", "The owner put it right", ("NOTICES", "READY", "ACTION"), "cases.work", _fixed, (ask("how", "What was done", "long", min=5, max=500), ask("photos", "Photos", "files"))),
            Act("COURT", "Stopped by a court", (*alive, "COST"), "cases.work", _court, COURT), Act("COURT_OVER", "Record the court's decision", ("COURT",), "cases.work", _court_over, COURT_END, "main"),
            Act("PAPERS", "Add papers", OPEN, "cases.work", _add_papers, (ask("title", "What they are", min=3, max=100), ask("papers", "Papers", "files"))),
            Act("DROP", "Nothing to act on", ("FOUND", *alive), "cases.work", _drop, (ask("reason", "Why", "long", min=10, max=1000),), "danger", intro="Closes the case. Use it when permission exists or the report was wrong.")]


# ------------------------------------------------------------------------------------------------
# The page
# ------------------------------------------------------------------------------------------------

async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    if case.kind == "ILLEGAL":
        what = next((o["text"] for o in ILLEGAL_WHAT if o["value"] == d.get("what")), None)
    else:
        what = (named((await get_setting(db, ctx.tenant_id, "adverts" if case.kind == "ADVERT_OUT" else "encroach"))["kinds"], d.get("what") or "") or {}).get("name")
    stage, day = next((o["text"] for o in STAGES if o["value"] == d.get("stage")), None), lambda k: day_text(datetime.date.fromisoformat(d[k])) if d.get(k) else None
    order = {"SEAL": "Sealing", "DEMOLISH": "Demolition"}.get(d.get("order") or "")
    # who reported it is never shown to the owner
    return [section("What was reported", [row("What", what, "ఏమిటి"), row("In words", None if ctx.is_citizen else d.get("says"), "వివరాలు"), row("Building permission", d.get("permitNo"), "భవన అనుమతి"), row("Address", case.address, "చిరునామా"),
                                          row("Complaint", None if ctx.is_citizen or case.source != "GRV" else case.source_no, "ఫిర్యాదు"),
                                          row("Sent by", f"Building Permissions, {case.source_no}" if case.source == "BPM" else None, "పంపినవారు")], "నమోదైనది"),
            section("What was found", [row("Seen on", day("seenOn"), "చూసిన తేదీ"), row("Area", sqm(d["areaSqm"]) if d.get("areaSqm") else None, "విస్తీర్ణం"), row("Built up to", stage, "నిర్మాణ దశ"),
                                       row("Work", {"GOING": "Going on", "STOPPED": "Stopped"}.get(d.get("going") or ""), "పని"), row("Vendor", d.get("vendorNo"), "వ్యాపారి")], "కనుగొన్నది"),
            section("The order", [row("Order", order, "ఉత్తర్వు"), row("For", day("orderFor"), "తేదీ"), row("Police", None if ctx.is_citizen else d.get("police"), "పోలీసు"), row("Engineering", None if ctx.is_citizen else d.get("engineer"), "ఇంజినీరింగ్"),
                                  row("Done on", day("doneOn"), "పూర్తయిన తేదీ")], "ఉత్తర్వు"),
            section("In court", [row("Court", d.get("court"), "కోర్టు"), row("Case", d.get("courtNo"), "కేసు నంబరు")], "కోర్టులో")]


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, out = details(case), []
    if case.kind == "ILLEGAL" and not ctx.is_citizen:
        from .link_bpm import permits_at
        found = await permits_at(db, ctx.tenant_id, case, d.get("permitNo"))
        if found:
            out += [verdict("info" if x["live"] else "warn", "Building permission", f"{x['appNo']}, {x['statusText'].lower()}: {x['floors']} floors, {sqm(x['builtUpSqm'])} for {x['name']}.", "Building Permissions") for x in found[:3]]
        else:
            out.append(verdict("fail", "Building permission", f"{d['permitNo']} was not found." if d.get("permitNo") else "No permission was found for this place.", "Building Permissions"))
    if case.kind == "ADVERT_OUT" and case.latitude is not None:
        near = await _permitted_near(db, ctx.tenant_id, case)
        out.append(verdict("warn", "Permission", f"{near.case_no} is permitted here until {day_text(near.valid_until)}. Compare the two before acting.", "Hoardings") if near else verdict("fail", "Permission", "No permission was given within 20 m of this place.", "Hoardings"))
    return out


async def _permitted_near(db: AsyncSession, tenant_id: str, case: TplCase) -> Optional[TplCase]:
    C = TplCase
    rows = (await db.execute(select(C).where(C.tenant_id == tenant_id, C.kind == "HOARDING", C.state == "LIVE", C.latitude.between(case.latitude - 0.001, case.latitude + 0.001), C.longitude.between(case.longitude - 0.001, case.longitude + 0.001)))).scalars().all()
    return next((c for c in rows if geo.distance_m((c.longitude, c.latitude), (case.longitude, case.latitude)) <= 20), None)


async def _extra(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    sent, steps = await notices_of(db, ctx.tenant_id, case.case_no), await ladder(db, ctx.tenant_id, case.kind)
    counted = {n.code for n in _round(case, sent)}
    ahead = [] if case.closed_on else [{"code": s["code"], "title": s["name"], "titleTe": s.get("nameTe"), "days": s["days"]} for s in steps if s["code"] not in counted]
    goods = (await db.execute(select(TplGoods).where(TplGoods.tenant_id == ctx.tenant_id, TplGoods.case_no == case.case_no).order_by(TplGoods.goods_no))).scalars().all()
    from .drives import goods_dict
    return {"notices": [notice_dict(n, ctx.is_citizen) for n in sent], "noticesAhead": ahead, "goods": [goods_dict(g) for g in goods]}


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    word, te = ("Order to seal", "సీలు ఉత్తర్వు") if d["order"] == "SEAL" else ("Order to demolish", "కూల్చివేత ఉత్తర్వు")
    sent = await notices_of(db, ctx.tenant_id, case.case_no)
    return {"title": word, "titleTe": te, "says": f"{what_found(case)} The notices below were served and their time is over. The unauthorised part is to be {'sealed' if d['order'] == 'SEAL' else 'demolished'} on {day_text(datetime.date.fromisoformat(d['orderFor']))}.",
            "rows": [*[row(n.title, f"{n.notice_no}, served {day_text(n.served_on)}", None) for n in sent if n.served_on], row("Police", d.get("police"), "పోలీసు"), row("Engineering", d.get("engineer"), "ఇంజినీరింగ్")], "signedBy": d.get("signedBy"),
            "notes": ["The cost of the work and the fine are charged to the owner.", "You may put it right yourself before the day above."]}


ENDS = {"READY": ("Ready to remove", "తొలగింపునకు సిద్ధం"), "NOTHING": ("Nothing to act on", "చర్య అవసరం లేదు"), "FIXED": ("Put right by the owner", "యజమాని సరిచేశారు"), "COURT": ("In court", "కోర్టులో"), "BRS": ("Being regularised", "క్రమబద్ధీకరణలో"),
        "VENDING": ("With the vending section", "వెండింగ్ విభాగంలో")}


def _waits(kind: str) -> Dict[str, Tuple[str, Optional[str]]]:
    return {"FOUND": (FIELD, kind), "NOTICES": (OFFICE, "ILLEGAL"), "READY": (OFFICE, "ENCROACH"), "ORDER": (HEAD, "ILLEGAL"), "ACTION": (FIELD, None), "COST": (PERSON, "PAY"), "COURT": (NONE, None), "BRS": (NONE, None)}


FIRST = [("FOUND", "Look at the site", "స్థల పరిశీలన"), ("NOTICES", "Notices", "నోటీసులు")]
LAST = [("COST", "Cost to pay", "ఖర్చు చెల్లించాలి"), ("DONE", "Closed", "ముగిసింది")]


def _enforcement(kind: str, prefix: str, label: str, label_te: str, middle: List[Tuple[str, str, str]], about: str, about_te: str, plot_check: bool = False) -> Flow:
    ends = {k: x for k, x in ENDS.items() if k not in {s for s, *_ in middle}}
    return register(Flow(kind, prefix, label, label_te, "ENFORCE", steps=[*FIRST, *middle, *LAST], ends=ends, waits=_waits(kind), open_by=("enforce.open",), asks=_opener(kind), start=_starter(kind), acts=_acts(kind), paid=_paid, unpaid=_unpaid, facts=_facts,
                         checks=_checks, extra=_extra, paper=_paper if kind == "ILLEGAL" else None, visit_asks=_visit_asks, visited=_visited, about=about, about_te=about_te, plot_check=plot_check))


_enforcement("ILLEGAL", "TUC", "Unauthorised construction", "అనుమతి లేని నిర్మాణం", [("ORDER", "Commissioner's order", "కమిషనర్ ఉత్తర్వు"), ("ACTION", "Sealing or demolition", "సీలు లేదా కూల్చివేత")],
             "A building going up without permission, or beyond what was permitted.", "అనుమతి లేకుండా లేదా అనుమతికి మించి జరుగుతున్న నిర్మాణం.", plot_check=True)
_enforcement("ENCROACH", "TEN", "Encroachment", "ఆక్రమణ", [("READY", "Ready to remove", "తొలగింపునకు సిద్ధం")], "Something put or built on a road, footpath, drain, park or other public land.", "రోడ్డు, ఫుట్‌పాత్, కాలువ, పార్కు లేదా ఇతర ప్రభుత్వ స్థలంపై ఆక్రమణ.")
_enforcement("ADVERT_OUT", "TUH", "Advertisement without permission", "అనుమతి లేని ప్రకటన", [("READY", "Ready to remove", "తొలగింపునకు సిద్ధం")], "A hoarding, screen or banner nobody gave permission for.", "అనుమతి లేని హోర్డింగ్, తెర లేదా బ్యానర్.")


# ------------------------------------------------------------------------------------------------
# Complaints from the grievance desk (GRV-FR-011, I-08)
# ------------------------------------------------------------------------------------------------

async def receive(db: AsyncSession, tenant_id: str, *, ticket_no: str, work_code: str, number: Optional[str], text: str, lat: Optional[float], lng: Optional[float], ward_id: Optional[str], address: Optional[str], photo_ref: Optional[str]) -> Optional[TplCase]:
    """Takes a complaint: a case of its own, or one more voice on the case already open there. None when neither a place nor a number says where."""
    ctx = system_context(tenant_id, "grievance desk")
    if work_code not in KINDS:
        return None
    spot: Optional[Spot] = None
    if (number or "").strip():
        try:
            spot = await find_spot(db, tenant_id, number=number)
        except Exception:
            spot = None
    if spot is None and lat is not None and lng is not None:
        spot = Spot({"type": "Point", "coordinates": [lng, lat]}, True, ward_id=ward_id or await ward_here(db, tenant_id, lat, lng), address=address)
    if spot is None:
        return None
    case = await near_case(db, tenant_id, work_code, spot)
    if case is not None:
        note(db, ctx, "CASE", case.case_no, f"{ticket_no} came in about the same place: {text}", public=False)
        return case
    return await open_case(db, ctx, work_code, spot, {"says": text, "address": address or spot.address, "photos": [photo_ref] if photo_ref else None}, source="GRV", source_no=ticket_no, said=f"Complaint {ticket_no}")


async def from_permit(db: AsyncSession, tenant_id: str, *, app_no: str, permit_no: Optional[str], text: str, lat: Optional[float], lng: Optional[float], address: Optional[str],
                      person: Optional[str], mobile: Optional[str], kind: str = "ILLEGAL", what: Optional[str] = None) -> Optional[str]:
    """
    Building Permissions hands over a building that breaks its permit, whose permit was got by a false statement or that has none (SRS I-21), or something that
    stands on public land or in a protected strip (`kind` ENCROACH, `what` from the city's list). None when it has no place.
    """
    if lat is None or lng is None:
        return None
    ctx = system_context(tenant_id, "building permissions")
    spot = Spot({"type": "Point", "coordinates": [lng, lat]}, True, ward_id=await ward_here(db, tenant_id, lat, lng), address=address)
    case = await near_case(db, tenant_id, kind, spot)
    if case is not None:
        note(db, ctx, "CASE", case.case_no, f"{app_no}: {text}", public=False)
        return case.case_no
    case = await open_case(db, ctx, kind, spot, {"what": what, "says": text, "permitNo": permit_no, "address": address, "person": person, "mobile": mobile}, source="BPM", source_no=app_no, said=f"Building permission {app_no}" if permit_no or "-BPM-" in app_no else f"Survey {app_no}")
    return case.case_no


async def _of_desk(db: AsyncSession, tenant_id: str, no: str) -> Optional[TplCase]:
    return await db.scalar(select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.case_no == no).with_for_update())


async def desk_reopened(db: AsyncSession, tenant_id: str, no: str, reason: str, due_at: datetime.datetime) -> None:
    case, ctx = await _of_desk(db, tenant_id, no), system_context(tenant_id, "grievance desk")
    if case is None:
        return
    note(db, ctx, "CASE", no, f"The complaint was opened again: {reason}", public=False)
    if case.closed_on is not None:
        case.closed_on = None
        await move(db, ctx, case, "FOUND")
        await plan_visit(db, ctx, case, "SITE", today() + datetime.timedelta(days=1), None)


async def desk_withdrew(db: AsyncSession, tenant_id: str, no: str, reason: str) -> None:
    case, ctx = await _of_desk(db, tenant_id, no), system_context(tenant_id, "grievance desk")
    if case is not None:  # a wrong stays wrong when the person who told of it takes it back: only a case nobody has looked at yet ends
        note(db, ctx, "CASE", no, reason, public=False)
        if case.state == "FOUND" and case.source == "GRV":
            visit = await db.scalar(select(TplVisit).where(TplVisit.tenant_id == tenant_id, TplVisit.ref_no == no, TplVisit.state == "PLANNED"))
            if visit is not None:
                visit.state, visit.note = "CALLED_OFF", reason
            close(case, "NOTHING")


async def desk_changed(db: AsyncSession, tenant_id: str, no: str, *, due_at: Optional[datetime.datetime] = None, level: Optional[int] = None, note: Optional[str] = None) -> None:
    from .common import note as line
    case = await _of_desk(db, tenant_id, no)
    if case is None:
        return
    if due_at is not None and case.state == "FOUND" and case.due_on is not None:
        case.due_on = min(case.due_on, due_at.date())
    if note:
        line(db, system_context(tenant_id, "grievance desk"), "CASE", no, note, public=False)
