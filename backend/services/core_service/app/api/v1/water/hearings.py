"""
Being heard before a penalty or a cut (SRS WTR-FR-013 and 019).

TAMPER: a meter found interfered with. A show-cause notice first, the reply and a hearing, then an order by another officer; only the order
puts the penalty and the charge for unmeasured water on the account.
DISCONNECTION: the consumer answers a disconnection notice. The connection is not listed for disconnection until the answer is decided:
confirmed (the notice runs on) or time given. A notice nobody answers is listed as before.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import compute_slab_charges, money, qty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterConnection, WaterMeter, WaterOrder, utcnow
from app.db.water_service_models import WaterHearing
from app.schemas.water_service import HearingHeld, HearingOrder, HearingReply, HearingWhen, ReasonIn, TamperIn
from .billing import tariff_in_force
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, conflict, dumps, get_setting, load_connection, loads, local_date, new_doc_no, not_found, notify, page, paginate, post_ledger,
    timeline, to_utc_naive, today, ward_maps, water_context,
)
from .property_link import citizen_may_open

router = APIRouter(route_class=WaterAPIRoute)

OPEN = ("DRAFT", "ISSUED", "REPLIED", "HEARING", "HEARD")
OUTCOME_TEXT = {"CONFIRMED": "Confirmed", "REDUCED": "Reduced", "DROPPED": "Dropped", "TIME_GIVEN": "Time given to pay"}


def _state(h: WaterHearing) -> Tuple[str, List[str]]:
    """(where it stands in plain words, what staff can do now)"""
    if h.state == "DRAFT":
        return "Reported, notice not sent", ["issue", "cancel"]
    if h.state == "ISSUED":
        late = h.reply_by and h.reply_by < today()
        return ("No reply by the last day" if late else f"Waiting for a reply until {h.reply_by.day} {h.reply_by:%b %Y}"), ["reply", "schedule", *(["decide"] if late else []), "cancel"]
    if h.state == "REPLIED":
        return "Reply received", ["schedule", "decide", "cancel"]
    if h.state == "HEARING":
        return "Hearing fixed", ["schedule", "held", "cancel"]
    if h.state == "HEARD":
        return "Heard, order to be passed", ["decide"]
    return ("Withdrawn" if h.state == "CANCELLED" else f"Decided: {OUTCOME_TEXT.get(h.outcome, '').lower()}"), []


def _allowed(ctx: WaterContext, h: WaterHearing, actions: List[str]) -> List[str]:
    need = {"issue": "hearing.manage", "cancel": "hearing.manage", "schedule": "hearing.manage", "held": "hearing.manage", "reply": "hearing.reply", "decide": "hearing.decide"}
    return [a for a in actions if ctx.can(need[a]) and not (a == "decide" and ctx.username in (h.issued_by, h.created_by) and h.purpose == "TAMPER")]


def hearing_dict(h: WaterHearing, conn: WaterConnection, wards: Dict, ctx: Optional[WaterContext] = None) -> Dict[str, Any]:
    text, actions = _state(h)
    num = lambda v: float(v) if v is not None else None  # noqa: E731
    out = {"caseNo": h.case_no, "purpose": h.purpose, "consumerNo": conn.consumer_no, "consumerName": conn.consumer_name, "address": conn.address,
           "wardNumber": (wards.get(h.ward_id) or {}).get("wardNumber"), "refNo": h.ref_no, "grounds": h.grounds, "photoRef": h.photo_ref, "latitude": h.latitude, "longitude": h.longitude,
           "penalty": float(h.penalty or 0), "assessedKl": num(h.assessed_kl), "assessedCharge": float(h.assessed_charge or 0), "state": h.state, "stateText": text, "issuedAt": h.issued_at,
           "replyBy": h.reply_by, "replyText": h.reply_text, "replyDocuments": loads(h.reply_documents_json, []), "repliedAt": h.replied_at, "hearingAt": h.hearing_at,
           "hearingPlace": h.hearing_place, "attended": h.attended, "hearingNote": h.hearing_note, "outcome": h.outcome, "outcomeText": OUTCOME_TEXT.get(h.outcome or ""),
           "orderText": h.order_text, "finalPenalty": num(h.final_penalty), "finalCharge": num(h.final_charge), "timeUntil": h.time_until, "decidedAt": h.decided_at, "createdAt": h.created_at}
    if ctx is not None:
        out.update(actions=_allowed(ctx, h, actions), createdBy=h.created_by, issuedBy=h.issued_by, repliedBy=h.replied_by, decidedBy=h.decided_by)
    return out


async def assess(db: AsyncSession, conn: WaterConnection, kl: Optional[Decimal]) -> Tuple[Decimal, Decimal]:
    """(kL, charge) for water a tampered meter did not measure: the officer's figure, or the assessed monthly use for the months the city sets."""
    rule, limit = await get_setting(db, conn.tenant_id, "hearing"), await get_setting(db, conn.tenant_id, "billing.averageLimit")
    months = int(rule.get("assessMonths") or 0)
    if kl is None:
        kl = Decimal(str((limit.get("assessedKlPerMonth") or {}).get(conn.category_code, 0))) * months
    tariff = await tariff_in_force(db, conn.tenant_id, conn.category_code, today())
    if tariff is None or kl <= 0:
        return qty(kl), Decimal("0.00")
    # month by month, so three months' use is not charged as if it were one
    per_month = kl / max(months, 1)
    return qty(kl), money(compute_slab_charges(per_month, loads(tariff.slabs_json, []), Decimal("0"))[0] * max(months, 1))


async def _load(db: AsyncSession, ctx: WaterContext, case_no: str, lock: bool = False) -> Tuple[WaterHearing, WaterConnection]:
    stmt = select(WaterHearing).where(WaterHearing.tenant_id == ctx.tenant_id, WaterHearing.case_no == case_no)
    h = await db.scalar(stmt.with_for_update() if lock else stmt)
    if h is None:
        raise not_found(f"Case {case_no} not found.")
    return h, await db.get(WaterConnection, h.connection_id)


async def _step(db: AsyncSession, ctx: WaterContext, case_no: str, action: str, permission: str) -> Tuple[WaterHearing, WaterConnection]:
    ctx.require(permission)
    h, conn = await _load(db, ctx, case_no, lock=True)
    ctx.ensure_scope(h.ward_id)
    text, actions = _state(h)
    if action not in actions:
        raise bad_request(f"This cannot be done now. {text}.")
    return h, conn


async def _saved(db: AsyncSession, ctx: WaterContext, h: WaterHearing, conn: WaterConnection, action: str, note: Optional[str], message: str) -> Dict[str, Any]:
    timeline(db, ctx, "hearing", h.id, action, note)
    audit(db, ctx, f"HEARING_{action}", "hearing", h.id, None, {"caseNo": h.case_no, "consumerNo": conn.consumer_no, "note": note})
    await db.commit()
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return {"message": message, "case": hearing_dict(h, conn, wards, ctx)}


async def _tell(db: AsyncSession, h: WaterHearing, conn: WaterConnection, template: str, en: str, te: str) -> None:
    await notify(db, h.tenant_id, recipient=conn.mobile_number, template=template, connection_id=conn.id, ref_no=h.case_no, message_en=f"GWMC Water: {en}",
                 message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {te}", dedupe_key=f"{template}:{h.id}:{utcnow():%Y%m%d%H%M%S}")


@router.get("/hearings")
async def list_hearings(purpose: Optional[str] = Query(None), state: Optional[str] = Query(None, description="OPEN or CLOSED, or one state"), search: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    H, C = WaterHearing, WaterConnection
    mine = (H.tenant_id == ctx.tenant_id, ctx.ward_filter(H.ward_id))
    stmt = select(H, C).join(C, C.id == H.connection_id).where(*mine)
    if purpose:
        stmt = stmt.where(H.purpose == purpose.upper())
    if state:
        s = state.upper()
        stmt = stmt.where(H.state.in_(OPEN) if s == "OPEN" else H.state.not_in(OPEN) if s == "CLOSED" else H.state == s)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(H.case_no.ilike(like), C.consumer_no.ilike(like), C.consumer_name.ilike(like), H.ref_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(H.created_at.desc()), skip, limit)
    counts = dict((await db.execute(select(H.state, func.count()).where(*mine).group_by(H.state))).all())
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return {**page([hearing_dict(h, c, wards, ctx) for h, c in rows], total, skip, limit), "open": sum(counts.get(s, 0) for s in OPEN), "counts": counts}


@router.get("/hearings/{case_no}")
async def get_hearing(case_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    h, conn = await _load(db, ctx, case_no)
    ctx.ensure_scope(h.ward_id)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return hearing_dict(h, conn, wards, ctx)


@router.post("/hearings/tampering", status_code=201)
async def report_tampering(payload: TamperIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A reader or crew member found the meter interfered with. Nothing is charged: an officer reads it and sends the notice."""
    ctx.require("hearing.report")
    conn = await load_connection(db, ctx, consumer_no=payload.consumer_no)
    if conn.status == "CLOSED":
        raise bad_request("This connection is permanently closed.")
    if await db.scalar(select(WaterHearing.id).where(WaterHearing.connection_id == conn.id, WaterHearing.purpose == "TAMPER", WaterHearing.state.in_(OPEN))):
        raise conflict("A tampering case is already open for this connection.")
    meter = await db.scalar(select(WaterMeter).where(WaterMeter.connection_id == conn.id, WaterMeter.status.in_(["ACTIVE", "FAULTY"])))
    if meter is None:
        raise bad_request("This connection has no meter. Report an illegal connection instead.")
    penalty = money(((await get_setting(db, ctx.tenant_id, "hearing")).get("penalty") or {}).get(conn.category_code) or 0)
    kl, charge = await assess(db, conn, payload.assessed_kl)
    h = WaterHearing(tenant_id=ctx.tenant_id, case_no=await new_doc_no(db, ctx.tenant_id, "WSC", "hearing"), purpose="TAMPER", connection_id=conn.id, ward_id=conn.ward_id, ref_id=meter.id,
                     ref_no=meter.serial_no, grounds=payload.grounds.strip(), photo_ref=payload.photo_ref, latitude=payload.latitude, longitude=payload.longitude, penalty=penalty,
                     assessed_kl=kl, assessed_charge=charge, created_by=ctx.username)
    db.add(h)
    await db.flush()
    return await _saved(db, ctx, h, conn, "REPORTED", None, f"Case {h.case_no} opened. An officer will send the notice.")


@router.post("/hearings/{case_no}/issue")
async def issue(case_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    h, conn = await _step(db, ctx, case_no, "issue", "hearing.manage")
    days = int((await get_setting(db, ctx.tenant_id, "hearing")).get("replyDays") or 7)
    h.state, h.issued_by, h.issued_at, h.reply_by = "ISSUED", ctx.username, utcnow(), today() + datetime.timedelta(days=days)
    await _tell(db, h, conn, "SHOW_CAUSE", f"notice {h.case_no} about the meter of {conn.consumer_no}. Please reply by {h.reply_by:%d-%m-%Y}; nothing is charged before you are heard.",
                f"{conn.consumer_no} మీటరు గురించి నోటీసు {h.case_no}. {h.reply_by:%d-%m-%Y} లోపు సమాధానం ఇవ్వండి; మీ వాదన వినకముందు ఏ జరిమానా విధించము.")
    return await _saved(db, ctx, h, conn, "ISSUED", None, f"Notice sent. The reply is due by {h.reply_by.day} {h.reply_by:%b %Y}.")


def _put_reply(ctx: WaterContext, h: WaterHearing, payload: HearingReply) -> None:
    h.reply_text, h.reply_documents_json, h.replied_by, h.replied_at = payload.reply.strip(), dumps(payload.documents), ctx.username, utcnow()
    if h.state != "HEARING":  # a reply before the hearing already fixed does not undo it
        h.state = "REPLIED"


async def answer_notice(db: AsyncSession, ctx: WaterContext, order_no: str, conn: WaterConnection, payload: HearingReply) -> WaterHearing:
    notice = await db.scalar(select(WaterOrder).where(WaterOrder.tenant_id == ctx.tenant_id, WaterOrder.order_no == order_no, WaterOrder.connection_id == conn.id,
                                                      WaterOrder.order_type == "NOTICE").with_for_update())
    if notice is None:
        raise not_found(f"Notice {order_no} not found.")
    if notice.status != "OPEN":
        raise bad_request("This notice can no longer be answered. Please contact the water office.")
    h = await db.scalar(select(WaterHearing).where(WaterHearing.ref_id == notice.id))
    if h is not None:
        raise bad_request("This notice has already been answered.")
    h = WaterHearing(tenant_id=ctx.tenant_id, case_no=await new_doc_no(db, ctx.tenant_id, "WSC", "hearing"), purpose="DISCONNECTION", connection_id=conn.id, ward_id=conn.ward_id,
                     ref_id=notice.id, ref_no=notice.order_no, grounds=f"Dues of ₹{notice.dues_at_issue} by {notice.notice_until:%d-%m-%Y}", issued_by=notice.created_by,
                     issued_at=notice.created_at, reply_by=notice.notice_until, state="ISSUED", created_by=ctx.username)
    _put_reply(ctx, h, payload)
    db.add(h)
    await db.flush()
    return h


@router.post("/orders/{order_no}/answer", status_code=201)
async def staff_answer(order_no: str, payload: HearingReply, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A disconnection notice answered at the counter or by letter."""
    ctx.require("connection.view")
    ctx.require("hearing.reply")
    conn = await db.scalar(select(WaterConnection).join(WaterOrder, WaterOrder.connection_id == WaterConnection.id).where(WaterOrder.tenant_id == ctx.tenant_id, WaterOrder.order_no == order_no))
    if conn is None:
        raise not_found(f"Notice {order_no} not found.")
    ctx.ensure_scope(conn.ward_id)
    h = await answer_notice(db, ctx, order_no, conn, payload)
    return await _saved(db, ctx, h, conn, "REPLIED", None, "Answer recorded. The supply stays on until it is decided.")


@router.post("/hearings/{case_no}/reply")
async def staff_reply(case_no: str, payload: HearingReply, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.view")
    h, conn = await _step(db, ctx, case_no, "reply", "hearing.reply")
    _put_reply(ctx, h, payload)
    return await _saved(db, ctx, h, conn, "REPLIED", None, "Reply recorded")


@router.post("/hearings/{case_no}/schedule")
async def schedule(case_no: str, payload: HearingWhen, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    h, conn = await _step(db, ctx, case_no, "schedule", "hearing.manage")
    at, days = to_utc_naive(payload.hearing_at), int((await get_setting(db, ctx.tenant_id, "hearing")).get("hearingNoticeDays") or 0)
    if local_date(at) < today() + datetime.timedelta(days=days):
        raise bad_request(f"Give at least {days} days' notice of the hearing.")
    h.state, h.hearing_at, h.hearing_place, h.attended = "HEARING", at, payload.place.strip(), None
    when = at + datetime.timedelta(hours=5, minutes=30)
    await _tell(db, h, conn, "HEARING_FIXED", f"your hearing in {h.case_no} is on {when:%d-%m-%Y at %H:%M}, {h.hearing_place}.", f"{h.case_no} విచారణ {when:%d-%m-%Y %H:%M}కు, {h.hearing_place}.")
    return await _saved(db, ctx, h, conn, "SCHEDULED", h.hearing_place, "Hearing fixed and the consumer told")


@router.post("/hearings/{case_no}/held")
async def held(case_no: str, payload: HearingHeld, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    h, conn = await _step(db, ctx, case_no, "held", "hearing.manage")
    if h.hearing_at > utcnow():
        raise bad_request("The hearing has not taken place yet.")
    h.state, h.attended, h.hearing_note = "HEARD", payload.attended, payload.note.strip()
    return await _saved(db, ctx, h, conn, "HELD", h.hearing_note, "Hearing recorded")


@router.post("/hearings/{case_no}/cancel")
async def cancel(case_no: str, payload: ReasonIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    h, conn = await _step(db, ctx, case_no, "cancel", "hearing.manage")
    if h.purpose == "DISCONNECTION":
        raise bad_request("An answer from the consumer must be decided, not withdrawn.")
    h.state, h.order_text = "CANCELLED", payload.reason
    if h.issued_at:
        await _tell(db, h, conn, "SHOW_CAUSE_CLOSED", f"notice {h.case_no} is withdrawn. Nothing is charged.", f"నోటీసు {h.case_no} ఉపసంహరించబడింది. ఏ ఛార్జీ లేదు.")
    return await _saved(db, ctx, h, conn, "CANCELLED", payload.reason, "Case withdrawn")


@router.post("/hearings/{case_no}/decide")
async def decide(case_no: str, payload: HearingOrder, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The order. Whoever reported the tampering or sent the notice cannot also decide it."""
    h, conn = await _step(db, ctx, case_no, "decide", "hearing.decide")
    order = payload.order_text.strip()
    if h.purpose == "TAMPER":
        if ctx.username in (h.issued_by, h.created_by):
            raise bad_request("Another officer must decide this case: you reported it or sent the notice.")
        if payload.outcome == "TIME_GIVEN":
            raise bad_request("Choose confirmed, reduced or dropped.")
        penalty, charge = money(h.penalty), money(h.assessed_charge)
        if payload.outcome == "DROPPED":
            penalty = charge = Decimal("0.00")
        elif payload.outcome == "REDUCED":
            new_penalty, new_charge = money(payload.penalty if payload.penalty is not None else penalty), money(payload.charge if payload.charge is not None else charge)
            if new_penalty > penalty or new_charge > charge or new_penalty + new_charge >= penalty + charge:
                raise bad_request("The new amounts must be less than the ones in the notice.")
            penalty, charge = new_penalty, new_charge
        for component, amount, label in (("TAMPER_PENALTY", penalty, "Penalty for a tampered meter"), ("ASSESSED_CHARGE", charge, f"{h.assessed_kl} kL not measured")):
            if amount > 0:
                await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="FEE", component=component, bucket="FEE", amount=amount, ward_id=conn.ward_id,
                                  reference_no=h.case_no, narration=f"{label}, order in {h.case_no}")
        h.final_penalty, h.final_charge = penalty, charge
        en, te = ((f"your case {h.case_no} is decided: Rs {penalty + charge} is added to {conn.consumer_no}.", f"మీ కేసు {h.case_no} తీర్పు: {conn.consumer_no}కు రూ. {penalty + charge} జోడించబడింది.")
                  if penalty + charge > 0 else (f"your case {h.case_no} is dropped. Nothing is charged.", f"మీ కేసు {h.case_no} కొట్టివేయబడింది. ఏ ఛార్జీ లేదు."))
    else:
        if payload.outcome not in ("CONFIRMED", "TIME_GIVEN"):
            raise bad_request("Choose to confirm the notice or to give time to pay.")
        notice = await db.get(WaterOrder, h.ref_id)
        if payload.outcome == "TIME_GIVEN":
            if not payload.time_until or payload.time_until <= max(notice.notice_until, today()):
                raise bad_request("Give a new last day to pay, later than the notice's and later than today.")
            notice.notice_until = h.time_until = payload.time_until
            timeline(db, ctx, "order", notice.id, "TIME_GIVEN", f"{h.case_no}: until {payload.time_until:%d-%m-%Y}")
        until = max(notice.notice_until, today())
        en, te = f"your answer to notice {notice.order_no} is decided. Please pay by {until:%d-%m-%Y} to keep the supply.", f"నోటీసు {notice.order_no}కు మీ సమాధానంపై నిర్ణయం అయింది. సరఫరా కొనసాగాలంటే {until:%d-%m-%Y} లోపు చెల్లించండి."
    h.state, h.outcome, h.order_text, h.decided_by, h.decided_at = "DECIDED", payload.outcome, order, ctx.username, utcnow()
    await _tell(db, h, conn, "HEARING_ORDER", en, te)
    return await _saved(db, ctx, h, conn, "DECIDED", order, f"Order passed: {OUTCOME_TEXT[payload.outcome].lower()}")


async def held_back(db: AsyncSession, tenant_id: str, notice_ids: List[str]) -> set:
    """Disconnection notices whose answer is not decided yet: these are not listed (arrears.py)."""
    if not notice_ids:
        return set()
    return set((await db.execute(select(WaterHearing.ref_id).where(WaterHearing.tenant_id == tenant_id, WaterHearing.purpose == "DISCONNECTION", WaterHearing.state.in_(OPEN)))).scalars().all()) & set(notice_ids)


# ------------------------------------------------------------------------------------------------
# The consumer
# ------------------------------------------------------------------------------------------------

async def _own(db: AsyncSession, ctx: WaterContext, conn: Optional[WaterConnection], mobile: Optional[str]) -> WaterConnection:
    ctx.require("payment.online")
    if not await citizen_may_open(db, ctx, conn, mobile):
        raise not_found("Consumer number and registered mobile number do not match our records.")
    return conn


@router.post("/citizen/notices/{order_no}/answer", status_code=201)
async def citizen_answer(order_no: str, payload: HearingReply, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    conn = await db.scalar(select(WaterConnection).join(WaterOrder, WaterOrder.connection_id == WaterConnection.id).where(WaterOrder.tenant_id == ctx.tenant_id, WaterOrder.order_no == order_no))
    conn = await _own(db, ctx, conn, payload.mobile)
    h = await answer_notice(db, ctx, order_no, conn, payload)
    return {"message": (await _saved(db, ctx, h, conn, "REPLIED", None, "Your answer is with the water office. The supply stays on until it is decided."))["message"], "caseNo": h.case_no}


@router.post("/citizen/hearings/{case_no}/reply")
async def citizen_reply(case_no: str, payload: HearingReply, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    h, conn = await _load(db, ctx, case_no, lock=True)
    await _own(db, ctx, conn, payload.mobile)
    if h.state not in ("ISSUED", "HEARING") or (h.state == "HEARING" and h.reply_text):
        raise bad_request("This notice cannot be answered any more.")
    _put_reply(ctx, h, payload)
    return {"message": (await _saved(db, ctx, h, conn, "REPLIED", None, "Your reply is sent to the water office."))["message"]}


async def cases_of(db: AsyncSession, conn: WaterConnection) -> Dict[str, Any]:
    """What the consumer sees: the open disconnection notice, and their cases (a report not yet sent as a notice is not shown)."""
    wards, _ = await ward_maps(db, conn.tenant_id)
    rows = (await db.execute(select(WaterHearing).where(WaterHearing.connection_id == conn.id, WaterHearing.issued_at.is_not(None)).order_by(WaterHearing.created_at.desc()).limit(5))).scalars().all()
    notice = await db.scalar(select(WaterOrder).where(WaterOrder.connection_id == conn.id, WaterOrder.order_type == "NOTICE", WaterOrder.status == "OPEN").order_by(WaterOrder.created_at.desc()).limit(1))
    cases = []
    for h in rows:
        d = hearing_dict(h, conn, wards)
        for hide in ("photoRef", "latitude", "longitude"):
            d.pop(hide)
        cases.append({**d, "canReply": h.state == "ISSUED" or (h.state == "HEARING" and not h.reply_text)})
    return {"notice": {"orderNo": notice.order_no, "until": notice.notice_until, "dues": float(notice.dues_at_issue or 0), "answered": any(h.ref_id == notice.id for h in rows)} if notice else None,
            "cases": cases}
