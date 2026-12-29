"""
Action on unsafe buildings (SRS FNC-FR-011): notices in the order the law asks for, the Commissioner's order to close, sealing with photos at the place, requests
to cut power and water, and what the court has of it. A step stays closed until the days of the one before are over; only a danger to life lets the Commissioner
skip them, with the reason on record. The public list names a building only while its case is open and only when the Commissioner says so.

Legal Cases and the electricity company have no link yet, so their side is written down here by hand.
"""
import datetime
import json
import secrets
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, counted, day_text, forbidden, not_found, page, paginate, today, utcnow
from app.db.fnc_safety_models import FncBuilding, FncCase, FncFinding, FncNotice
from app.db.models import Tenant
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .register import get_building, noc_of, noc_state, note, rate, tell_owner
from .rules import Ctx, add_event, fnc_ctx, iso, loads, need_staff, next_number, settings_of
from .visits import SpotIn, at_place

router = APIRouter()
GROUNDS = {"OVERDUE": "Missing safety measures not put right in time", "NO_NOC": "Used without a Fire NOC", "ENDED": "Fire NOC ended and not renewed", "DANGER": "Danger to life", "OTHER": "Another breach of fire safety rules"}
SERVED = {"HAND": "Given by hand", "PASTED": "Pasted on the building", "POST": "Sent by registered post"}


async def notices_of(db: AsyncSession, tenant_id: str, numbers: Iterable[str]) -> Dict[str, List[FncNotice]]:
    out, numbers, N = defaultdict(list), list(numbers), FncNotice
    for n in (await db.execute(select(N).where(N.tenant_id == tenant_id, N.case_no.in_(numbers)).order_by(N.given_at))).scalars().all() if numbers else []:
        out[n.case_no].append(n)
    return out


def next_step(s: Dict[str, Any], c: FncCase, given: List[FncNotice]) -> Dict[str, Any]:
    """The step that comes now, and why it is still closed when it is. `code`: a notice's, or ORDER, SEAL or nothing more."""
    if c.state == "CLOSED":
        return {"code": None, "en": None, "locked": False, "why": None}
    if c.state == "SEALED":
        return {"code": None, "en": "Sealed. It opens again when the case is closed", "locked": False, "why": None}
    if c.state == "ORDERED":
        return {"code": "SEAL", "en": "Seal the building", "locked": False, "why": None}
    ladder, last = s["enforce"]["notices"], given[-1] if given else None
    step = ladder[len(given)] if len(given) < len(ladder) else {"code": "ORDER", "en": "Order to close and seal"}
    locked = last is not None and last.until >= today()
    return {"code": step["code"], "en": step["en"], "days": step.get("days"), "says": step.get("says"), "locked": locked, "opensOn": last.until + datetime.timedelta(days=1) if locked else None,
            "why": f"The {last.en.lower()} runs until {day_text(last.until)}" if locked else None}


def notice_json(n: FncNotice, own: bool = True) -> Dict[str, Any]:
    return {"noticeNo": n.notice_no, "code": n.code, "en": n.en, "text": n.text, "checkCode": n.check_code, "servedHow": n.served_how, "servedEn": SERVED.get(n.served_how, n.served_how), "servedOn": n.served_on, "until": n.until, "over": n.until < today(),
            "photo": n.photo, "givenBy": n.given_by, "givenAt": iso(n.given_at), "answer": n.answer, "answerPapers": loads(n.answer_json, []), "answeredAt": iso(n.answered_at)}


def case_json(s: Dict[str, Any], ctx: Ctx, c: FncCase, b: FncBuilding, given: List[FncNotice], missing: int) -> Dict[str, Any]:
    step, open_ = next_step(s, c, given), c.state != "CLOSED"
    return {"caseNo": c.case_no, "buildingNo": c.building_no, "name": b.name, "address": b.address, "wardNo": b.ward_no, "grade": b.grade, "latitude": b.lat, "longitude": b.lng, "ownerName": b.owner_name, "ownerMobile": b.owner_mobile, "ground": c.ground,
            "groundEn": GROUNDS.get(c.ground, c.ground), "text": c.text, "danger": c.danger, "state": c.state, "openedBy": c.opened_by, "openedAt": iso(c.opened_at), "orderNo": c.order_no, "orderText": c.order_text, "orderedBy": c.ordered_by,
            "orderedAt": iso(c.ordered_at), "sealedAt": iso(c.sealed_at), "sealedBy": c.sealed_by, "sealPhoto": c.seal_photo, "publicFrom": iso(c.public_from), "cuts": loads(c.cuts_json, []), "court": loads(c.court_json, None), "closedBy": c.closed_by,
            "closedAt": iso(c.closed_at), "closedText": c.closed_text, "notices": [notice_json(n) for n in given], "next": step, "openFindings": missing, "days": (utcnow() - c.opened_at).days,
            "can": {"notice": ctx.staff and c.state == "NOTICE" and step["code"] != "ORDER" and not step["locked"], "order": ctx.chief and c.state == "NOTICE" and (c.danger or step["code"] == "ORDER" and not step["locked"]),
                    "seal": ctx.staff and c.state == "ORDERED", "cut": ctx.staff and c.state in ("ORDERED", "SEALED"), "court": ctx.staff and open_, "publish": ctx.chief and open_ and bool(given or c.ordered_at),
                    "close": ctx.staff and open_ and (ctx.chief or c.state == "NOTICE"), "answer": open_ and bool(given) and given[-1].answer is None and (not ctx.staff and b.owner_username == ctx.username)},
            "needsChief": ctx.staff and not ctx.chief and c.state == "NOTICE" and step["code"] == "ORDER" and not step["locked"]}


async def _case(db: AsyncSession, ctx: Ctx, no: str, lock: bool = False) -> "tuple[FncCase, FncBuilding]":
    stmt = select(FncCase).where(FncCase.tenant_id == ctx.tenant_id, FncCase.case_no == no)
    c = await db.scalar(stmt.with_for_update() if lock else stmt)
    if c is None:
        raise not_found("No such case.")
    return c, await get_building(db, ctx, c.building_no)


async def _missing(db: AsyncSession, b: FncBuilding) -> int:
    F = FncFinding
    return len((await db.execute(select(F.id).where(F.tenant_id == b.tenant_id, F.building_no == b.building_no, F.state != "CLOSED"))).all())


async def _told(db: AsyncSession, s: Dict[str, Any], ctx: Ctx, c: FncCase, b: FncBuilding) -> Dict[str, Any]:
    return case_json(s, ctx, c, b, (await notices_of(db, ctx.tenant_id, [c.case_no]))[c.case_no], await _missing(db, b))


@router.get("/cases")
async def list_cases(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """Without `state`, every open case, the oldest first."""
    need_staff(ctx)
    s, C, B = await settings_of(db, ctx.tenant_id), FncCase, FncBuilding
    base = select(C, B).join(B, and_(B.tenant_id == C.tenant_id, B.building_no == C.building_no)).where(C.tenant_id == ctx.tenant_id)
    if search and search.strip():
        base = base.where(or_(*[c.ilike(f"%{search.strip()}%") for c in (C.case_no, C.building_no, C.order_no, B.name, B.address, B.owner_name)]))
    counts = {"OPEN": (await paginate(db, base.where(C.state != "CLOSED"), 0, 1))[1], **{k: (await paginate(db, base.where(C.state == k), 0, 1))[1] for k in ("NOTICE", "ORDERED", "SEALED", "CLOSED")}}
    q = base.where(C.state == state) if state in ("NOTICE", "ORDERED", "SEALED", "CLOSED") else base.where(C.state != "CLOSED")
    rows, total = await paginate(db, q.order_by(C.closed_at.desc() if state == "CLOSED" else C.opened_at), skip, limit)
    given = await notices_of(db, ctx.tenant_id, [c.case_no for c, _ in rows])
    return {**page([case_json(s, ctx, c, b, given[c.case_no], await _missing(db, b)) for c, b in rows], total, skip, limit), "counts": counts}


@router.get("/cases/{no}")
async def one_case(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    c, b = await _case(db, ctx, no)
    return await _told(db, await settings_of(db, ctx.tenant_id), ctx, c, b)


class CaseIn(CamelModel):
    ground: str
    text: str = Field(min_length=10, max_length=1000)
    danger: bool = False


@router.post("/buildings/{no}/cases", status_code=201)
async def open_case(no: str, p: CaseIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    s, b, C = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, no, lock=True), FncCase
    if p.ground not in GROUNDS:
        raise bad_request("Choose why the building is unsafe.")
    if b.state == "GONE":
        raise conflict("This building is off the register.")
    if await db.scalar(select(C.id).where(C.tenant_id == ctx.tenant_id, C.building_no == no, C.state != "CLOSED").limit(1)):
        raise conflict("There is an open case on this building already.")
    state, day, F = noc_state(s, b, await noc_of(db, b)), today(), FncFinding
    # a ground has to be true on the record, so no owner gets a notice for something the register does not show
    if p.ground == "OVERDUE" and await db.scalar(select(F.id).where(F.tenant_id == ctx.tenant_id, F.building_no == no, F.state == "OPEN", F.due_on < day).limit(1)) is None:
        raise bad_request("No missing measure at this building is past its days yet.")
    if p.ground == "NO_NOC" and state != "NONE" or p.ground == "ENDED" and state != "ENDED":
        raise bad_request({"VALID": "This building has a Fire NOC in force.", "ASKED": "An application for this building is being decided.", "NOT_NEEDED": "This building does not need a Fire NOC.", "ENDED": "This building had a NOC that has ended. Choose that ground.",
                           "NONE": "This building never had a NOC. Choose that ground."}.get(state, "The register does not show that."))
    c = C(tenant_id=ctx.tenant_id, case_no=f"{ctx.tenant_id}-FC-{await next_number(db, ctx.tenant_id, 'case'):05d}", building_no=no, ground=p.ground, text=p.text.strip(), danger=p.danger or p.ground == "DANGER", state="NOTICE", opened_by=ctx.name, opened_at=utcnow(),
          cuts_json="[]")
    db.add(c)
    b.state = "UNSAFE"
    note(db, ctx.tenant_id, no, "CASE", f"Case {c.case_no} opened: {GROUNDS[p.ground].lower()}", ctx.name)
    await db.commit()
    return await _told(db, s, ctx, c, b)


class NoticeIn(CamelModel):
    text: str = Field(min_length=10, max_length=1500)
    served_how: str
    served_on: datetime.date
    photo: Optional[str] = Field(None, max_length=60)


@router.post("/cases/{no}/notices", status_code=201)
async def give_notice(no: str, p: NoticeIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The next notice of the ladder. Its days run from the day it reached the owner."""
    need_staff(ctx)
    c, b = await _case(db, ctx, no, lock=True)
    s, given = await settings_of(db, ctx.tenant_id), (await notices_of(db, ctx.tenant_id, [no]))[no]
    step = next_step(s, c, given)
    if c.state != "NOTICE" or step["code"] == "ORDER":
        raise conflict("Every notice has been given. The next step is the Commissioner's order.")
    if step["locked"]:
        raise conflict(f"{step['why']}. The next notice can go after that.")
    if p.served_how not in SERVED:
        raise bad_request("Say how the notice reached the owner.")
    if p.served_on > today() or p.served_on < (given[-1].until if given else c.opened_at.date() - datetime.timedelta(days=1)):
        raise bad_request("The day the notice was served lies between the last step and today.")
    if p.served_how == "PASTED" and not p.photo:
        raise bad_request("Add a photo of the notice pasted on the building.")
    await need_files(db, ctx.tenant_id, [b.building_no], [p.photo])
    n = FncNotice(tenant_id=ctx.tenant_id, notice_no=f"{ctx.tenant_id}-FN-{await next_number(db, ctx.tenant_id, 'notice'):05d}", case_no=no, code=step["code"], en=step["en"], text=f"{p.text.strip()}\n{step['says']}", check_code=secrets.token_hex(5).upper(),
                  served_how=p.served_how, served_on=p.served_on, until=p.served_on + datetime.timedelta(days=int(step["days"])), photo=p.photo, given_by=ctx.name, given_at=utcnow(), answer_json="[]")
    db.add(n)
    te = next(x["te"] for x in s["enforce"]["notices"] if x["code"] == step["code"])
    note(db, ctx.tenant_id, b.building_no, "CASE", f"{n.en} {n.notice_no}, {SERVED[p.served_how].lower()}, runs until {day_text(n.until)}", ctx.name)
    await tell_owner(db, b, "NOTICE", f"{n.en} {n.notice_no} on fire safety at {b.name}. Act or answer by {day_text(n.until)} on your Fire NOC page.", f"{b.name} అగ్నిమాపక భద్రతపై {te} {n.notice_no}. {n.until:%d-%m-%Y} లోపు సరిచేయండి లేదా సమాధానం ఇవ్వండి.")
    await db.commit()
    return await _told(db, s, ctx, c, b)


class AnswerIn(CamelModel):
    answer: str = Field(min_length=10, max_length=2000)
    papers: List[str] = Field(default_factory=list, max_length=8)


@router.post("/cases/{no}/answer")
async def answer_notice(no: str, p: AnswerIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The owner's answer to the last notice, or one an officer writes down that came on paper."""
    c, b = await _case(db, ctx, no, lock=True)
    s, given = await settings_of(db, ctx.tenant_id), (await notices_of(db, ctx.tenant_id, [no]))[no]
    if c.state == "CLOSED" or not given or given[-1].answer is not None:
        raise conflict("There is no notice waiting for an answer.")
    n = given[-1]
    n.answer, n.answer_json, n.answered_at = p.answer.strip(), json.dumps(await need_files(db, ctx.tenant_id, [b.building_no], p.papers)), utcnow()
    note(db, ctx.tenant_id, b.building_no, "CASE", f"Answer to {n.notice_no}: {n.answer}", ctx.name)
    await db.commit()
    return await _told(db, s, ctx, c, b)


class OrderIn(CamelModel):
    text: str = Field(min_length=20, max_length=1000)


@router.post("/cases/{no}/order")
async def order(no: str, p: OrderIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The Commissioner orders the building closed. Its NOC stops counting the same moment, so nothing that rests on it goes on."""
    c, b = await _case(db, ctx, no, lock=True)
    if not ctx.chief:
        raise forbidden("Only the Commissioner can order a building closed.")
    s, given = await settings_of(db, ctx.tenant_id), (await notices_of(db, ctx.tenant_id, [no]))[no]
    step = next_step(s, c, given)
    if c.state != "NOTICE":
        raise conflict("The order has been given already." if c.state != "CLOSED" else "This case is closed.")
    early = step["code"] != "ORDER" or step["locked"]
    if early and not c.danger:
        raise conflict((step["why"] or f"The {step['en'].lower()} has not been given yet") + ". Only a danger to life lets you order it closed before that.")
    c.state, c.ordered_by, c.ordered_at, c.order_text = "ORDERED", ctx.name, utcnow(), p.text.strip()
    c.order_no = f"{ctx.tenant_id}/FIRE/{c.ordered_at:%Y}/{await next_number(db, ctx.tenant_id, 'order'):04d}"
    a = await noc_of(db, b)
    if a is not None and a.status == "ISSUED":
        a.status = "WITHDRAWN"
        add_event(a, ctx.name, "WITHDRAWN", f"Order {c.order_no}: the NOC does not count while the building is closed")
    note(db, ctx.tenant_id, b.building_no, "CASE", f"Order {c.order_no} to close and seal" + (", before the notices ran out because of the danger" if early else ""), ctx.name)
    await tell_owner(db, b, "CLOSE_ORDER", f"{b.name} is ordered closed for fire safety ({c.order_no}). Empty the building now; it will be sealed.", f"అగ్నిమాపక భద్రత కారణంగా {b.name} మూసివేయాలని ఆదేశం ({c.order_no}). వెంటనే భవనం ఖాళీ చేయండి; సీలు వేయబడుతుంది.")
    await rate(db, s, b, ctx.name)
    await db.commit()
    return await _told(db, s, ctx, c, b)


class SealIn(CamelModel):
    spot: Optional[SpotIn] = None
    photo: str = Field(max_length=60)
    remark: Optional[str] = Field(None, max_length=500)


@router.post("/cases/{no}/seal")
async def seal(no: str, p: SealIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    c, b = await _case(db, ctx, no, lock=True)
    if c.state != "ORDERED":
        raise conflict("A building is sealed on the Commissioner's order.")
    s = await settings_of(db, ctx.tenant_id)
    _, far = at_place(s, b.lat, b.lng, p.spot, [p.photo], "")
    await need_files(db, ctx.tenant_id, [b.building_no], [p.photo])
    c.state, c.sealed_at, c.sealed_by, c.seal_photo = "SEALED", utcnow(), ctx.name, p.photo
    c.seal_lat, c.seal_lng = (p.spot.lat, p.spot.lng) if p.spot else (None, None)
    b.state = "SEALED"
    note(db, ctx.tenant_id, b.building_no, "CASE", "Building sealed" + (f": {p.remark.strip()}" if p.remark and p.remark.strip() else ""), ctx.name)
    await db.commit()
    return await _told(db, s, ctx, c, b)


class CutIn(CamelModel):
    code: str
    letter_no: str = Field(min_length=2, max_length=60)
    sent_on: datetime.date
    done_on: Optional[datetime.date] = None
    restored_on: Optional[datetime.date] = None


@router.post("/cases/{no}/cuts")
async def cut(no: str, p: CutIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """A letter asking to cut power or water, and when it was done and given back. Sent again, it brings the same request up to date."""
    need_staff(ctx)
    c, b = await _case(db, ctx, no, lock=True)
    s = await settings_of(db, ctx.tenant_id)
    kind = next((x for x in s["enforce"]["cuts"] if x["code"] == p.code), None)
    if kind is None:
        raise bad_request("Choose what is to be cut.")
    if c.state not in ("ORDERED", "SEALED"):
        raise conflict("Power and water can be cut once the building is ordered closed.")
    days = [d for d in (c.ordered_at.date() - datetime.timedelta(days=1), p.sent_on, p.done_on, p.restored_on, today()) if d is not None]
    if days != sorted(days) or p.restored_on and not p.done_on:
        raise bad_request("Check the days: the order, the letter, the cut and the return come in that order, and none after today.")
    rows = [x for x in loads(c.cuts_json, []) if x["code"] != p.code]
    c.cuts_json = json.dumps(rows + [{"code": p.code, "en": kind["en"], "to": kind["to"], "letterNo": p.letter_no.strip(), "sentOn": p.sent_on, "doneOn": p.done_on, "restoredOn": p.restored_on, "by": ctx.name}], default=str)
    note(db, ctx.tenant_id, b.building_no, "CASE", f"{kind['en']}: " + (f"given back on {day_text(p.restored_on)}" if p.restored_on else f"cut on {day_text(p.done_on)}" if p.done_on else f"asked to be cut, letter {p.letter_no.strip()}"), ctx.name)
    await db.commit()
    return await _told(db, s, ctx, c, b)


class CourtIn(CamelModel):
    court: str = Field(min_length=3, max_length=150)
    case_no: str = Field(min_length=1, max_length=60)
    filed_on: datetime.date
    next_on: Optional[datetime.date] = None
    outcome: Optional[str] = Field(None, max_length=1000)


@router.post("/cases/{no}/court")
async def court(no: str, p: CourtIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    c, b = await _case(db, ctx, no, lock=True)
    if c.state == "CLOSED":
        raise conflict("This case is closed.")
    if p.filed_on > today() or p.next_on and p.next_on < p.filed_on:
        raise bad_request("Check the days: the case is filed by today, and the next hearing comes after that.")
    c.court_json = json.dumps({"court": p.court.strip(), "caseNo": p.case_no.strip(), "filedOn": p.filed_on, "nextOn": p.next_on, "outcome": (p.outcome or "").strip() or None, "by": ctx.name}, default=str, ensure_ascii=False)
    note(db, ctx.tenant_id, b.building_no, "CASE", f"Court case {p.case_no.strip()}, {p.court.strip()}" + (f": {p.outcome.strip()}" if p.outcome and p.outcome.strip() else f", next hearing {day_text(p.next_on)}" if p.next_on else ""), ctx.name)
    await db.commit()
    return await _told(db, await settings_of(db, ctx.tenant_id), ctx, c, b)


class PublishIn(CamelModel):
    on: bool


@router.post("/cases/{no}/publish")
async def publish(no: str, p: PublishIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Puts the building on the public list, or takes it off."""
    if not ctx.chief:
        raise forbidden("Only the Commissioner can put a building on the public list.")
    c, b = await _case(db, ctx, no, lock=True)
    if c.state == "CLOSED" or p.on and not c.ordered_at and not (await notices_of(db, ctx.tenant_id, [no]))[no]:
        raise conflict("A building goes on the public list after its first notice, while its case is open.")
    c.public_from = (c.public_from or utcnow()) if p.on else None
    note(db, ctx.tenant_id, b.building_no, "CASE", "Put on the public list of unsafe buildings" if p.on else "Taken off the public list", ctx.name)
    await db.commit()
    return await _told(db, await settings_of(db, ctx.tenant_id), ctx, c, b)


class CloseIn(CamelModel):
    text: str = Field(min_length=10, max_length=1000)


@router.post("/cases/{no}/close")
async def close(no: str, p: CloseIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Put right, so the case ends and the building opens. The register has to show it; the Commissioner alone lifts an order."""
    need_staff(ctx)
    c, b = await _case(db, ctx, no, lock=True)
    s = await settings_of(db, ctx.tenant_id)
    if c.state == "CLOSED":
        raise conflict("This case is closed already.")
    if c.state != "NOTICE" and not ctx.chief:
        raise forbidden("The Commissioner ordered this building closed, so only the Commissioner can lift it.")
    missing, a = await _missing(db, b), await noc_of(db, b)
    if missing:
        raise conflict(f"{counted(missing, 'safety measure')} still missing. Have the building looked at again first.")
    state = "VALID" if a is not None and a.status == "WITHDRAWN" and a.valid_until and a.valid_until >= utcnow() else noc_state(s, b, a)
    if c.ground in ("NO_NOC", "ENDED") and state != "VALID":
        raise conflict("The building still has no Fire NOC in force.")
    waiting = [x["en"].lower() for x in loads(c.cuts_json, []) if x["doneOn"] and not x["restoredOn"]]
    c.state, c.closed_by, c.closed_at, c.closed_text, c.public_from = "CLOSED", ctx.name, utcnow(), p.text.strip(), None
    b.state = "OK"
    if a is not None and a.status == "WITHDRAWN":
        a.status = "ISSUED"
        add_event(a, ctx.name, "RESTORED", f"Order {c.order_no} lifted; the NOC counts again")
    note(db, ctx.tenant_id, b.building_no, "CASE", f"Case {c.case_no} closed: {c.closed_text}", ctx.name)
    more = f" Ask for the {' and '.join(waiting)} to be given back." if waiting else ""
    await tell_owner(db, b, "CASE_CLOSED", f"The fire safety case on {b.name} is closed. You may use the building again.", f"{b.name} పై అగ్నిమాపక భద్రత కేసు ముగిసింది. భవనాన్ని మళ్లీ ఉపయోగించవచ్చు.")
    await rate(db, s, b, ctx.name)
    await db.commit()
    return {**await _told(db, s, ctx, c, b), "message": f"The case is closed.{more}"}


# ------------------------------------------------------------------------------------------------
# For anyone
# ------------------------------------------------------------------------------------------------

PUBLIC = {"NOTICE": "Notice given", "ORDERED": "Ordered closed", "SEALED": "Closed and sealed"}


@router.get("/public/unsafe")
async def public_unsafe(tenant: str = Query(..., min_length=2, max_length=50), search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_read_db)):
    """Buildings the Commissioner has named as unsafe. The place, why and since when; no owner's name. No sign-in."""
    C, B = FncCase, FncBuilding
    s, city = await settings_of(db, tenant), await db.scalar(select(Tenant.name).where(Tenant.tenant_id == tenant))
    base = select(C, B).join(B, and_(B.tenant_id == C.tenant_id, B.building_no == C.building_no)).where(C.tenant_id == tenant, C.public_from.isnot(None), C.state != "CLOSED")
    if search and search.strip():
        base = base.where(or_(B.name.ilike(f"%{search.strip()}%"), B.address.ilike(f"%{search.strip()}%")))
    counts = {k: (await paginate(db, base.where(C.state == k), 0, 1))[1] for k in PUBLIC}
    uses = {o["code"]: o["en"] for o in s["occupancies"]}

    def row(c: FncCase, b: FncBuilding) -> Dict[str, Any]:
        return {"caseNo": c.case_no, "name": b.name, "address": b.address, "wardNo": b.ward_no, "useEn": uses.get(b.occupancy, b.occupancy), "state": c.state, "stateEn": PUBLIC[c.state], "groundEn": GROUNDS.get(c.ground, c.ground), "since": iso(c.public_from),
                "sealedAt": iso(c.sealed_at), "lat": b.lat, "lng": b.lng}
    q = base.where(C.state == state) if state in PUBLIC else base
    rows, total = await paginate(db, q.order_by(C.public_from.desc()), skip, limit)
    pins = [row(c, b) for c, b in (await db.execute(q.order_by(C.public_from.desc()).limit(1000))).all() if b.lat is not None and b.lng is not None]
    return {**page([row(c, b) for c, b in rows], total, skip, limit), "counts": counts, "states": [{"code": k, "en": v} for k, v in PUBLIC.items()], "cityName": city, "map": pins}


@router.get("/public/notice/{code}")
async def public_notice(code: str, db: AsyncSession = Depends(get_read_db)):
    """What the code on a notice opens: whether it is genuine, and until when it runs. No sign-in."""
    N, C, B = FncNotice, FncCase, FncBuilding
    row = (await db.execute(select(N, C, B).join(C, and_(C.tenant_id == N.tenant_id, C.case_no == N.case_no)).join(B, and_(B.tenant_id == C.tenant_id, B.building_no == C.building_no)).where(N.check_code == code.strip().upper()))).first()
    if row is None:
        raise not_found("No fire safety notice has this code.")
    n, c, b = row
    return {"noticeNo": n.notice_no, "en": n.en, "buildingName": b.name, "address": b.address, "servedOn": n.served_on, "until": n.until, "closed": c.state == "CLOSED"}
