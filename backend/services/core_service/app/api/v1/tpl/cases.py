"""
Applications and enforcement cases (SRS TPL-FR-004, 007 to 014, 017, 018): one engine for every kind.

A kind is a Flow: the steps it goes through, what each step asks for, who may take it and what it does. The page, the lists, the deadlines, the fee and the
history are the same for all, so a new kind is a new Flow and nothing else. Every step is checked here: the right person, the right state, the right answers.
"""
import datetime
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.tpl_calc import HALF_PAISA, ZERO, document_code, money
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplCase
from app.db.tpl_money_models import TplLedger, TplReceipt
from app.schemas.tpl import ActIn, OpenIn

from .check import Spot, facts_of, find_spot, look_up
from .common import (
    Ref, TplContext, audit, balances, charge_once, day_text, get_setting, history, mask_mobile, new_doc_no, note, owed, owed_by, tell, tpl_context, ward_number, wards_of,
)
from .forms import ask, read, settle
from .handoff import after_save
from .uploads import keep_papers, papers_of

router = APIRouter()

Fields = Union[Sequence[Dict[str, Any]], Callable[..., Awaitable[List[Dict[str, Any]]]]]
OWNER = "OWNER"
OFFICE, HEAD, FIELD, PERSON, NONE = "OFFICE", "HEAD", "FIELD", "PERSON", "NONE"
WAITS_TEXT = {OFFICE: "the planning office", HEAD: "the Commissioner", FIELD: "the building inspector", PERSON: "the applicant", NONE: "nobody"}


@dataclass
class Act:
    """A step somebody may take. `locked` says why it cannot be taken yet; it is then shown with that reason instead of being hidden."""
    code: str
    label: str
    states: Tuple[str, ...]
    who: str  # a permission, or OWNER
    run: Callable[..., Awaitable[str]]  # (db, ctx, case, answers) -> what to say
    fields: Fields = ()
    tone: str = "plain"  # main, plain, danger
    intro: Union[None, str, Callable[..., Awaitable[Optional[str]]]] = None
    locked: Optional[Callable[..., Awaitable[Optional[str]]]] = None
    show: Optional[Callable[..., Awaitable[bool]]] = None
    te: Optional[str] = None


@dataclass
class Flow:
    kind: str
    prefix: str
    label: str
    label_te: str
    group: str  # LAND, ADVERTS, ENFORCE: which part of the menu lists it
    steps: Sequence[Tuple[str, str, str]]  # the way to the end, in order
    ends: Dict[str, Tuple[str, str]]       # other states it can be in: words, Telugu words
    waits: Dict[str, Tuple[str, Optional[str]]]  # state -> (who it waits for, the time limit in settings)
    open_by: Tuple[str, ...]
    asks: Fields
    start: Callable[..., Awaitable[TplCase]]
    acts: List[Act] = field(default_factory=list)
    paid: Optional[Callable[..., Awaitable[None]]] = None
    unpaid: Optional[Callable[..., Awaitable[None]]] = None
    facts: Optional[Callable[..., Awaitable[List[Dict[str, Any]]]]] = None     # sections of the page
    checks: Optional[Callable[..., Awaitable[List[Dict[str, Any]]]]] = None    # its own rules beside the plot check
    extra: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None           # more for the page: plots, notices
    paper: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None           # the certificate or order it ends in
    visit_asks: Optional[Callable[..., Awaitable[List[Dict[str, Any]]]]] = None
    visited: Optional[Callable[..., Awaitable[str]]] = None
    preview: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None       # what the answers come to, before they are sent: rows, warnings, a problem, shapes
    preview_of: Tuple[str, ...] = ()  # the questions that have to be answered for it; "land" is a number or a drawing
    reopens: bool = False  # it ends when CHARGES are paid, so a cheque that comes back opens it again
    about: str = ""
    about_te: str = ""
    plot_check: bool = True

    def state_text(self, state: str) -> Tuple[str, str]:
        return next(((en, te) for s, en, te in self.steps if s == state), None) or self.ends.get(state) or (state.replace("_", " ").capitalize(), state)


FLOWS: Dict[str, Flow] = {}


def register(flow: Flow) -> Flow:
    FLOWS[flow.kind] = flow
    return flow


# ------------------------------------------------------------------------------------------------
# Building blocks for the flows
# ------------------------------------------------------------------------------------------------

def details(case: TplCase) -> Dict[str, Any]:
    return loads(case.details_json, {})


def keep(case: TplCase, **more: Any) -> None:
    """Adds to what only this kind has."""
    case.details_json = dumps({**details(case), **more})


def ref_of(case: TplCase) -> Ref:
    return Ref("CASE", case.case_no, case.ward_id, case.person or "", case.mobile, f"{FLOWS[case.kind].label.lower()} {case.case_no}")


async def move(db: AsyncSession, ctx: TplContext, case: TplCase, state: str, *, days: Optional[int] = None) -> None:
    """Goes to a state: who it now waits for, and by which day."""
    waits, limit = FLOWS[case.kind].waits.get(state, (NONE, None))
    case.state, case.waits_for = state, waits
    if days is None and limit:
        days = (await get_setting(db, ctx.tenant_id, "days"))[limit]
    case.due_on = today() + datetime.timedelta(days=days) if days is not None else None
    case.updated_at = utcnow()


def close(case: TplCase, state: str) -> None:
    case.state, case.waits_for, case.due_on, case.closed_on = state, NONE, None, today()


async def inform(db: AsyncSession, case: TplCase, template: str, en: str, te: str, once: Optional[str] = None) -> None:
    await tell(db, case.tenant_id, case.mobile, template, en, te, ref=("CASE", case.case_no), once=once)


def land_asks(draw: str = "area", optional: bool = True, hint: str = "Give a number, or mark the plot on the map below.") -> List[Dict[str, Any]]:
    return [ask("number", "Property, land or survey number", te="ఆస్తి, భూమి లేదా సర్వే నంబరు", hint=hint, optional=True, max=80),
            ask("plot", "The plot on the map" if draw == "area" else "The place on the map", "shape", te="మ్యాప్‌లో స్థలం", shape=draw, optional=optional, hint="Not needed when the number is already on the map." if optional else None)]


def person_asks(office: bool) -> List[Dict[str, Any]]:
    return [ask("person", "Applicant's name" if office else "Your name", te="పేరు", min=3, max=200), ask("mobile", "Mobile number", "mobile", te="మొబైల్ నంబరు")]


async def land_of(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Spot:
    """The land an application is about, from what was typed or drawn. A drawing wins; the number then only names it."""
    if v.get("plot") is None and not v.get("number"):
        raise bad_request("Give the plot's number, or mark it on the map.")
    spot = await find_spot(db, ctx.tenant_id, number=v.get("number"), geometry=v.get("plot"))
    if v.get("plot") is not None and v.get("number"):
        try:
            known = await find_spot(db, ctx.tenant_id, number=v["number"])
        except Exception:
            spot.survey_no = v["number"]
        else:
            if geo.shape_gap_m(known.shape, spot.shape) > 200:
                raise bad_request(f"The place on the map is far from {v['number']}. Check the number, or leave it out.")
            for name in ("property_id", "upin", "parcel_no", "survey_no", "address", "door_no"):
                setattr(spot, name, getattr(known, name))
    if spot.ward_id is None:
        raise bad_request("This place is outside the city's wards.")
    return spot


def spot_of(case: TplCase) -> Optional[Spot]:
    shape = case.geometry or ({"type": "Point", "coordinates": [case.longitude, case.latitude]} if case.latitude is not None else None)
    return Spot(shape, bool(case.is_approximate), case.property_id, case.upin, None, case.survey_no, case.ward_id, case.address) if shape else None


def land_names(spot: Spot) -> Tuple[str, str]:
    """What to call a piece of land in the title of its application, in English and Telugu."""
    if spot.upin:
        return spot.upin, spot.upin
    if spot.survey_no:
        return f"survey number {spot.survey_no}", f"సర్వే సంఖ్య {spot.survey_no}"
    return "a marked plot", "మ్యాప్‌లో గుర్తించిన స్థలం"


async def new_case(db: AsyncSession, ctx: TplContext, kind: str, *, title: str, state: str, spot: Optional[Spot], v: Dict[str, Any], more: Dict[str, Any], use: Optional[str] = None, height_m: Optional[float] = None, source: Optional[str] = None,
                   source_no: Optional[str] = None, said: Optional[str] = None, title_te: Optional[str] = None, said_te: Optional[str] = None) -> TplCase:
    flow = FLOWS[kind]
    citizen = ctx.is_citizen
    case = TplCase(tenant_id=ctx.tenant_id, case_no=await new_doc_no(db, ctx.tenant_id, flow.prefix, f"case:{kind}"), kind=kind, state=state, title=title[:200], title_te=(title_te or title)[:200], person=v.get("person"), mobile=v.get("mobile"), firm=v.get("firm"),
                   username=ctx.username if citizen else None, details_json=dumps(more), source=source or ("ONLINE" if citizen else "DESK"), source_no=source_no, opened_on=today(), created_by=ctx.username)
    if spot is not None:
        lng, lat = spot.middle
        case.ward_id, case.address, case.survey_no, case.upin, case.property_id = spot.ward_id, (v.get("address") or spot.address), spot.survey_no, spot.upin, spot.property_id
        case.latitude, case.longitude, case.geometry, case.is_approximate, case.area_sqm = lat, lng, None if spot.is_point else spot.shape, spot.approximate, spot.area_sqm
    ctx.ensure_scope(case.ward_id)
    db.add(case)
    await move(db, ctx, case, state)
    if spot is not None and flow.plot_check:
        await check_again(db, ctx, case, spot, use=use, height_m=height_m)
    note(db, ctx, "CASE", case.case_no, said or ("Applied online" if citizen else "Taken in at the office"), te=said_te or (None if said else "ఆన్‌లైన్‌లో దరఖాస్తు చేశారు" if citizen else "కార్యాలయంలో స్వీకరించారు"))
    audit(db, ctx, "CASE_OPENED", "case", case.case_no, None, {"kind": kind, "title": title})
    await db.flush()
    return case


async def check_again(db: AsyncSession, ctx: TplContext, case: TplCase, spot: Optional[Spot] = None, *, use: Optional[str] = None, height_m: Optional[float] = None) -> Dict[str, Any]:
    old = loads(case.checks_json, {})
    answer = facts_of(await look_up(db, ctx.tenant_id, spot or spot_of(case), use=use or old.get("use"), height_m=height_m or old.get("heightM"), shapes=False))
    case.checks_json, case.checked_at = dumps(answer), utcnow()
    return answer


async def due_of(db: AsyncSession, case: TplCase):
    return owed(await balances(db, case.tenant_id, "CASE", case.case_no))


async def charge(db: AsyncSession, ctx: TplContext, case: TplCase, component: str, amount: Any, text: str, *, gst: Any = 0, deposit: Any = 0) -> None:
    await charge_once(db, ctx, ref_of(case), component, amount, gst=gst, deposit=deposit, text=text)


async def pay_or(db: AsyncSession, ctx: TplContext, case: TplCase, then: str, at: str = "PAY") -> bool:
    """Waits for payment when there is anything to pay, or goes on. True when it waits."""
    if await due_of(db, case) > HALF_PAISA:
        keep(case, payState=at)
        await move(db, ctx, case, at)
        return True
    await move(db, ctx, case, then)
    return False


def issue(case: TplCase, prefix_no: str, valid_until: Optional[datetime.date] = None) -> None:
    """Gives the case its document: a number, the day and a code anybody can check."""
    case.document_no, case.issued_on, case.valid_until = prefix_no, today(), valid_until
    case.document_code = document_code(case.kind, prefix_no, case.issued_on.isoformat())


# steps most kinds share

async def _refuse(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    close(case, "REFUSED")
    case.decision_note = v["reason"]
    note(db, ctx, "CASE", case.case_no, f"Refused: {v['reason']}", te=f"తిరస్కరించారు: {v['reason']}")
    await undo_unpaid(db, ctx, case)
    await inform(db, case, "REFUSED", f"Your {ref_of(case).label} was refused: {v['reason']}", f"మీ దరఖాస్తు {case.case_no} తిరస్కరించబడింది: {v['reason']}")
    return "Refused. The applicant has been told why."


async def undo_unpaid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """A case that ends owes nothing more: what was charged and not paid is taken back."""
    from .common import take_off
    from .tdr import give_back
    await give_back(db, ctx, case)
    due = await due_of(db, case)
    if due > HALF_PAISA:
        await take_off(db, ctx, ref_of(case), due, "CORRECTION", "ADJUSTMENT", "Charge taken back: the application ended")


async def _send_back(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, back={"to": case.state, "ask": v["what"], "on": today()})
    await move(db, ctx, case, "SENT_BACK", days=v.get("days") and int(v["days"]) or 15)
    note(db, ctx, "CASE", case.case_no, f"Sent back: {v['what']}", te=f"తిరిగి పంపారు: {v['what']}")
    await inform(db, case, "SENT_BACK", f"{ref_of(case).label.capitalize()}: something is needed from you by {day_text(case.due_on)}. {v['what']}", f"దరఖాస్తు {case.case_no}: {day_text(case.due_on)} లోపు మీ సమాధానం కావాలి. {v['what']}")
    return "Sent back to the applicant."


async def _reply(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v.get("papers"), "REPLY", "Reply")
    await move(db, ctx, case, (details(case).get("back") or {}).get("to") or "OFFICE")
    note(db, ctx, "CASE", case.case_no, f"Applicant's answer: {v['answer']}", te=f"దరఖాస్తుదారు జవాబు: {v['answer']}")
    return "Sent to the planning office."


async def _withdraw(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    close(case, "WITHDRAWN")
    await undo_unpaid(db, ctx, case)
    note(db, ctx, "CASE", case.case_no, f"Withdrawn by the applicant: {v['reason']}", te=f"దరఖాస్తుదారు ఉపసంహరించుకున్నారు: {v['reason']}")
    return "Your application is withdrawn."


async def _add_papers(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v["papers"], "MORE", v["title"])
    note(db, ctx, "CASE", case.case_no, f"Papers added: {v['title']}", te=f"పత్రాలు చేర్చారు: {v['title']}")
    return "Papers added."


REASON = ask("reason", "Reason", "long", te="కారణం", min=5, max=1000)


def refuse_act(*states: str, who: str = "cases.work") -> Act:
    return Act("REFUSE", "Refuse", states, who, _refuse, (ask("reason", "Why it is refused", "long", hint="The applicant reads this.", min=10, max=1000),), "danger")


def send_back_act(*states: str) -> Act:
    return Act("SEND_BACK", "Ask the applicant", states, "cases.work", _send_back, (ask("what", "What is needed", "long", min=5, max=1000), ask("days", "Days to answer", "number", min=3, max=60, value=15)))


def common_acts(*open_states: str) -> List[Act]:
    """What the applicant can always do, and papers anybody working on it can add."""
    return [Act("REPLY", "Answer", ("SENT_BACK",), OWNER, _reply, (ask("answer", "Your answer", "long", te="మీ సమాధానం", min=3, max=2000), ask("papers", "Papers", "files", te="పత్రాలు", optional=True)), "main", te="సమాధానం పంపండి"),
            Act("WITHDRAW", "Withdraw", tuple(s for s in open_states if s != "HEAD") + ("SENT_BACK",), OWNER, _withdraw, (REASON,), "danger", te="ఉపసంహరించుకోండి", intro="The application ends here. A fee already paid is not returned."),
            Act("PAPERS", "Add papers", tuple(open_states) + ("SENT_BACK",), "cases.work", _add_papers, (ask("title", "What they are", min=3, max=100), ask("papers", "Papers", "files")))]


COMMON_ENDS = {"SENT_BACK": ("Waiting for the applicant", "దరఖాస్తుదారు సమాధానం కోసం"), "REFUSED": ("Refused", "తిరస్కరించబడింది"), "WITHDRAWN": ("Withdrawn", "ఉపసంహరించబడింది")}
COMMON_WAITS: Dict[str, Tuple[str, Optional[str]]] = {"PAY": (PERSON, "PAY"), "SENT_BACK": (PERSON, None)}


def row(label: str, value: Any, te: Optional[str] = None) -> Dict[str, Any]:
    return {"label": label, "labelTe": te, "value": value}


def section(title: str, rows: Sequence[Dict[str, Any]], te: Optional[str] = None) -> Dict[str, Any]:
    return {"title": title, "titleTe": te, "rows": [r for r in rows if r["value"] not in (None, "", [])]}


def verdict(state: str, what: str, text: str, source: Optional[str] = None, what_te: Optional[str] = None, text_te: Optional[str] = None) -> Dict[str, Any]:
    """One line of the page's checks: ok, fail, warn or info."""
    return {"state": state, "what": what, "whatTe": what_te, "text": text, "textTe": text_te, "source": source}


# ------------------------------------------------------------------------------------------------
# Opening one
# ------------------------------------------------------------------------------------------------

def _flow(kind: str) -> Flow:
    flow = FLOWS.get(kind.upper())
    if flow is None:
        raise not_found("This kind of application is not known.")
    return flow


async def _fields(db: AsyncSession, ctx: TplContext, fields: Fields, *args: Any) -> List[Dict[str, Any]]:
    return settle(await fields(db, ctx, *args) if callable(fields) else fields)


@router.get("/case-kinds")
async def case_kinds(ctx: TplContext = Depends(tpl_context)):
    """What this person may open, in the order of the menu."""
    ctx.require("cases.view", "portal.use")
    return [{"kind": f.kind, "name": f.label, "nameTe": f.label_te, "group": f.group, "about": f.about, "aboutTe": f.about_te, "open": any(ctx.can(p) for p in f.open_by)} for f in FLOWS.values()
            if not ctx.is_citizen or "portal.use" in f.open_by]


@router.get("/case-kinds/{kind}/form")
async def case_form(kind: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    flow = _flow(kind)
    ctx.require(*flow.open_by)
    return {"kind": flow.kind, "name": flow.label, "nameTe": flow.label_te, "about": flow.about, "aboutTe": flow.about_te, "preview": list(flow.preview_of) if flow.preview else None, "fields": await _fields(db, ctx, flow.asks)}


@router.post("/case-kinds/{kind}/preview")
async def preview_case(kind: str, p: OpenIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What the answers so far come to: the charges, the plots drawn, what does not fit. Papers are not looked at, and nothing is kept."""
    flow = _flow(kind)
    ctx.require(*flow.open_by)
    if flow.preview is None:
        raise not_found("There is nothing to show before it is sent.")
    try:
        fields = [f if f["key"] in flow.preview_of else dict(f, optional=True) for f in await _fields(db, ctx, flow.asks)]
        return await flow.preview(db, ctx, read(fields, {k: v for k, v in p.values.items() if k not in ("person", "mobile")}, ctx.tenant_id))
    except HTTPException as exc:
        return {"rows": [], "problem": str(exc.detail)}


@router.post("/case-kinds/{kind}/open", status_code=201)
async def open_case(kind: str, p: OpenIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    flow = _flow(kind)
    ctx.require(*flow.open_by)
    values = read(await _fields(db, ctx, flow.asks), p.values, ctx.tenant_id)
    case = await flow.start(db, ctx, values)
    due = await due_of(db, case)
    await inform(db, case, "RECEIVED", f"Your {ref_of(case).label} was received." + (f" Rs {due} is to be paid." if due > HALF_PAISA else ""), f"మీ దరఖాస్తు {case.case_no} అందింది." + (f" రూ. {due} చెల్లించాలి." if due > HALF_PAISA else ""))
    await db.commit()
    await after_save(db, ctx)
    return {"caseNo": case.case_no, "due": max(due, ZERO), "message": f"{flow.label} {case.case_no} opened."}


# ------------------------------------------------------------------------------------------------
# Lists and the page
# ------------------------------------------------------------------------------------------------

C = TplCase


def case_dict(c: TplCase, wards: Dict[str, Any], due: Any = ZERO, citizen: bool = False) -> Dict[str, Any]:
    flow = FLOWS[c.kind]
    en, te = flow.state_text(c.state)
    late = (today() - c.due_on).days if c.due_on and c.closed_on is None and c.due_on < today() else 0
    return {"caseNo": c.case_no, "kind": c.kind, "kindText": flow.label, "kindTextTe": flow.label_te, "group": flow.group, "state": c.state, "stateText": en, "stateTextTe": te, "title": c.title, "titleTe": c.title_te or c.title, "person": c.person, "firm": c.firm,
            "mobile": mask_mobile(c.mobile) if citizen else c.mobile, "wardNumber": ward_number(wards, c.ward_id), "address": c.address, "surveyNo": c.survey_no, "upin": c.upin, "latitude": c.latitude, "longitude": c.longitude, "areaSqm": c.area_sqm,
            "source": c.source, "sourceNo": c.source_no, "waitsFor": c.waits_for, "waitsText": "the owner" if c.waits_for == PERSON and flow.group == "ENFORCE" else WAITS_TEXT[c.waits_for], "dueOn": c.due_on, "daysLate": late, "openedOn": c.opened_on, "closedOn": c.closed_on, "documentNo": c.document_no,
            "issuedOn": c.issued_on, "validUntil": c.valid_until, "assignedTo": None if citizen else c.assigned_to, "due": max(due, ZERO), "verdict": (loads(c.checks_json, {}) or {}).get("verdict") if FLOWS[c.kind].group != "ADVERTS" else None}


def _mine(ctx: TplContext) -> List[Any]:
    if ctx.is_citizen:
        return [C.username == ctx.username]
    return [ctx.in_scope(C.ward_id)]


def waits_for_me(ctx: TplContext) -> List[str]:
    out = []
    if ctx.can("cases.work"):
        out.append(OFFICE)
    if ctx.can("cases.approve"):
        out.append(HEAD)
    if ctx.can("visits.do") and not ctx.can("cases.work"):
        out.append(FIELD)
    return out


@router.get("/cases")
async def list_cases(search: Optional[str] = Query(None), kinds: Optional[str] = Query(None), group: Optional[str] = Query(None), state: Optional[str] = Query(None), view: str = Query("all"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: mine (waits for me), late, open, person (waits for the applicant), done or all. A citizen sees only their own."""
    ctx.require("cases.view", "portal.use")
    base = select(C).where(C.tenant_id == ctx.tenant_id, *_mine(ctx))
    if kinds or group:
        want = {k.strip().upper() for k in (kinds or "").split(",") if k.strip()} | {f.kind for f in FLOWS.values() if group and f.group == group.upper()}
        base = base.where(C.kind.in_(want))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[x.ilike(like) for x in (C.case_no, C.title, C.person, C.firm, C.mobile, C.address, C.survey_no, C.upin, C.document_no, C.source_no)]))
    is_open = C.closed_on.is_(None)
    views = {"all": [], "open": [is_open], "mine": [is_open, C.waits_for.in_(waits_for_me(ctx) or [PERSON])], "late": [is_open, C.due_on < today(), C.waits_for != PERSON], "person": [is_open, C.waits_for == PERSON], "done": [C.closed_on.is_not(None)]}
    if view not in views:
        raise bad_request("This list is not known.")
    counts = {name: await db.scalar(select(func.count()).select_from(base.where(*w).subquery())) or 0 for name, w in views.items()}
    stmt = base.where(*views[view])
    if state:
        stmt = stmt.where(C.state == state)
    rows, total = await paginate(db, stmt.order_by(C.closed_on.is_not(None), C.due_on.is_(None), C.due_on, C.created_at.desc(), C.case_no.desc()), skip, limit)
    cases = [c for c, in rows]
    due, wards = await owed_by(db, ctx.tenant_id, "CASE", [c.case_no for c in cases]), await wards_of(db, ctx.tenant_id)
    return {**page([case_dict(c, wards, due.get(c.case_no, ZERO), ctx.is_citizen) for c in cases], total, skip, limit), "counts": counts}


async def get_case(db: AsyncSession, ctx: TplContext, case_no: str, lock: bool = False) -> TplCase:
    stmt = select(C).where(C.tenant_id == ctx.tenant_id, C.case_no == case_no.strip().upper())
    case = await db.scalar(stmt.with_for_update() if lock else stmt)
    if case is None or (ctx.is_citizen and case.username != ctx.username):
        raise not_found("This application was not found.")
    if not ctx.is_citizen:
        ctx.ensure_scope(case.ward_id)
    return case


def may(ctx: TplContext, act: Act, case: TplCase) -> bool:
    if act.who == OWNER:  # an application taken in at the office has no sign-in of its own: the office acts for it
        return (ctx.is_citizen and case.username == ctx.username) or (case.username is None and ctx.can("cases.work"))
    return ctx.can(act.who)


async def _actions(db: AsyncSession, ctx: TplContext, case: TplCase, flow: Flow) -> List[Dict[str, Any]]:
    out = []
    for a in flow.acts:
        if case.state not in a.states or not may(ctx, a, case) or (a.show and not await a.show(db, ctx, case)):
            continue
        why = await a.locked(db, ctx, case) if a.locked else None
        out.append({"code": a.code, "label": a.label, "labelTe": a.te, "tone": a.tone, "locked": why, "intro": await a.intro(db, ctx, case) if callable(a.intro) else a.intro,
                    "fields": [] if why else await _fields(db, ctx, a.fields, case)})
    return out


COMPONENTS = {
    "CERTIFICATE_FEE": ("Certificate fee", "ధృవపత్ర రుసుము"), "LAND_USE_FEE": ("Change of land use", "భూ వినియోగ మార్పు"), "LAYOUT_FEE": ("Layout scrutiny fee", "లేఅవుట్ పరిశీలన రుసుము"), "DEVELOPMENT": ("Development charge", "అభివృద్ధి ఛార్జీ"),
    "IMPACT": ("Impact fee", "ప్రభావ రుసుము"), "BETTERMENT": ("Betterment charge", "మెరుగుదల ఛార్జీ"), "OPEN_SPACE": ("Open space charge", "ఖాళీ స్థల ఛార్జీ"), "REGULARISATION": ("Regularisation charge", "క్రమబద్ధీకరణ ఛార్జీ"),
    "ADVERT_FEE": ("Yearly advertisement fee", "వార్షిక ప్రకటన రుసుము"), "TOWER_FEE": ("Permission fee", "అనుమతి రుసుము"), "RESTORATION": ("Road restoration", "రోడ్డు పునరుద్ధరణ"), "PENALTY": ("Penalty", "జరిమానా"),
    "REMOVAL_COST": ("Cost of removal", "తొలగింపు ఖర్చు"), "GOODS_CHARGE": ("Charge for goods kept", "వస్తువుల ఛార్జీ"), "CHEQUE_RETURN": ("Returned cheque charge", "చెక్కు తిరిగి వచ్చిన ఛార్జీ"), "GST": ("GST", "జీఎస్టీ"),
    "DEPOSIT": ("Refundable deposit", "తిరిగి ఇచ్చే డిపాజిట్"), "REBATE": ("Rebate", "రాయితీ"), "TDR_USED": ("Paid with development rights", "అభివృద్ధి హక్కులతో చెల్లింపు"), "WRITE_OFF": ("Written off", "రద్దు"), "CORRECTION": ("Taken back", "ఉపసంహరణ"),
}


async def money_of(db: AsyncSession, tenant_id: str, case_no: str) -> Dict[str, Any]:
    """What was charged and taken off, what is left and the receipts."""
    L = TplLedger
    rows = (await db.execute(select(L.component, func.sum(L.amount)).where(L.tenant_id == tenant_id, L.ref_type == "CASE", L.ref_no == case_no, L.txn_type.not_in(("PAYMENT", "DEPOSIT_HELD", "REFUND")), L.bucket != "DEPOSIT").group_by(L.component))).all()
    lines = [{"component": c, "text": COMPONENTS.get(c, (c, c))[0], "textTe": COMPONENTS.get(c, (c, c))[1], "amount": money(v)} for c, v in rows if abs(money(v)) > 0]
    bal = await balances(db, tenant_id, "CASE", case_no)
    receipts = (await db.execute(select(TplReceipt).where(TplReceipt.tenant_id == tenant_id, TplReceipt.ref_no == case_no).order_by(TplReceipt.created_at.desc()))).scalars().all()
    return {"lines": sorted(lines, key=lambda x: (x["amount"] < 0, x["component"] in ("GST", "DEPOSIT"), x["component"])), "due": max(owed(bal), ZERO), "paid": money(sum((r.amount for r in receipts if r.status == "VALID"), ZERO)), "deposit": -bal.get("DEPOSIT", ZERO),
            "receipts": [{"receiptNo": r.receipt_no, "amount": r.amount, "date": r.receipt_date, "mode": r.payment_mode, "status": r.status} for r in receipts]}


@router.get("/cases/{case_no}")
async def one_case(case_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Everything the three-column page shows: what was asked, the map, and what this person may do next."""
    ctx.require("cases.view", "portal.use")
    case = await get_case(db, ctx, case_no)
    flow, wards, citizen = FLOWS[case.kind], await wards_of(db, ctx.tenant_id), ctx.is_citizen
    purse = await money_of(db, ctx.tenant_id, case.case_no)
    order = [s for s, *_ in flow.steps]
    reached = details(case).get("back", {}).get("to") if case.state == "SENT_BACK" else details(case).get("lastStep") if case.state not in order else case.state
    at = order.index(reached) if reached in order else None
    spot = spot_of(case)
    answer = loads(case.checks_json, None) if flow.group != "ADVERTS" else None  # what may be built says nothing about a hoarding or a tower
    drawn: Dict[str, Any] = {"plot": case.geometry, "point": [case.longitude, case.latitude] if case.latitude is not None else None, "shapes": None}
    if spot is not None:  # the map shows what stands around it today
        drawn["shapes"] = (await look_up(db, ctx.tenant_id, spot))["shapes"]
    own = await flow.checks(db, ctx, case) if flow.checks else []
    from .visits import visits_of
    return {
        **case_dict(case, wards, purse["due"], citizen), "steps": [{"code": s, "label": en, "labelTe": te, "done": at is not None and (i < at or (i == at and i == len(order) - 1 and case.issued_on is not None)), "now": i == at} for i, (s, en, te) in enumerate(flow.steps)],
        "about": flow.about, "sections": await flow.facts(db, ctx, case) if flow.facts else [], "answer": answer, "checkedAt": case.checked_at, "checks": own, "money": purse, "papers": await papers_of(db, ctx.tenant_id, "CASE", case.case_no),
        "map": drawn, "visits": await visits_of(db, ctx.tenant_id, case.case_no, public=citizen), "decisionNote": case.decision_note, "ask": details(case).get("back", {}).get("ask") if case.state == "SENT_BACK" else None,
        "hasPaper": bool(case.document_no and flow.paper), "actions": await _actions(db, ctx, case, flow), "history": await history(db, ctx.tenant_id, "CASE", case.case_no, public=citizen), **(await flow.extra(db, ctx, case) if flow.extra else {}),
    }


@router.post("/cases/{case_no}/act/{code}")
async def act(case_no: str, code: str, p: ActIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Takes one step. Nothing is trusted from the page: person, state, reasons to wait and answers are all checked again."""
    ctx.require("cases.view", "portal.use")
    case = await get_case(db, ctx, case_no, lock=True)
    flow = FLOWS[case.kind]
    known = [a for a in flow.acts if a.code == code.upper()]
    if not known:
        raise not_found("This step is not known.")
    a = next((a for a in known if case.state in a.states), None)
    if a is None or (a.show and not await a.show(db, ctx, case)):
        raise bad_request("This step is not open now. Someone may have moved it on: open the page again.")
    if not may(ctx, a, case):
        raise forbidden("Your role does not allow this step.")
    why = await a.locked(db, ctx, case) if a.locked else None
    if why:
        raise bad_request(why)
    before = case.state
    said = await a.run(db, ctx, case, read(await _fields(db, ctx, a.fields, case), p.values, ctx.tenant_id))
    order = [s for s, *_ in flow.steps]
    if case.state in order or before in order:
        keep(case, lastStep=case.state if case.state in order else before)
    audit(db, ctx, f"CASE_{a.code}", "case", case.case_no, {"state": before}, {"state": case.state})
    state = case.state
    await db.commit()
    await after_save(db, ctx)
    return {"caseNo": case_no.strip().upper(), "state": state, "message": said}


@router.get("/cases/{case_no}/paper")
async def paper(case_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The certificate, order or proceedings, to print."""
    ctx.require("cases.view", "portal.use")
    case = await get_case(db, ctx, case_no)
    flow = FLOWS[case.kind]
    if not case.document_no or flow.paper is None:
        raise bad_request("There is nothing to print yet.")
    wards = await wards_of(db, ctx.tenant_id)
    return {"documentNo": case.document_no, "code": case.document_code, "issuedOn": case.issued_on, "validUntil": case.valid_until, "caseNo": case.case_no, "person": case.person, "firm": case.firm, "address": case.address, "wardNumber": ward_number(wards, case.ward_id),
            "surveyNo": case.survey_no, "upin": case.upin, "areaSqm": case.area_sqm, "plot": case.geometry, **await flow.paper(db, ctx, case)}


async def opened_from(db: AsyncSession, tenant_id: str, source: str, source_no: str) -> Optional[TplCase]:
    return await db.scalar(select(C).where(C.tenant_id == tenant_id, C.source == source, C.source_no == source_no).order_by(C.created_at.desc()).limit(1))
