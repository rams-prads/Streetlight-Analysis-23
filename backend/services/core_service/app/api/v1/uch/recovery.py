"""
Getting paid and being fair about it (SRS UCH-FR-011, 012, 013, 020): reminders and notices, cases against those who still do not pay, concessions
with an end date, and disputes, which arrive from the grievance desk (I-08) and are answered within the time limit.
"""
import datetime
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.grv.handoff import relay, tickets_of
from app.core.module_kit import bad_request, conflict, local_day, not_found, page, paginate, today, utcnow
from app.core.uch_calc import HALF_PAISA, ZERO, add_months, money, month_start, inr
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchBill, UchCase, UchConcession, UchDispute, UchLedger, UchNotice, UchReceipt, UchUser
from app.schemas.uch import CaseCloseIn, CaseIn, CaseStepIn, ConcessionIn, DecideIn, DisputeDecideIn, DisputeIn, NoticeIn, ReasonIn
from .common import (
    Ref, UchContext, audit, balances, day_text, get_setting, history, named, new_doc_no, note, owed, post, system_context, take_off, tell, uch_context, user_ref, ward_number, wards_of,
)
from .money import KINDS, load, settled_without_payment
from .rates import categories
from .uploads import keep_papers, papers_of
from .users import find_user, user_dict

router = APIRouter()
FROM_DESK = "DESK"
MOVES = ("PAYMENT", "REFUND", "ROLLOVER", "DEPOSIT_HELD")  # what is not a charge


# ------------------------------------------------------------------------------------------------
# Reminders and notices (UCH-FR-011)
# ------------------------------------------------------------------------------------------------

async def _overdue(db: AsyncSession, ctx: UchContext, only: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Everyone past the last day to pay, how long, and the next step the city's schedule allows. Disputed money is left out."""
    rules, day = await get_setting(db, ctx.tenant_id, "recovery"), today()
    steps = rules["steps"]
    bucket = func.sum(UchLedger.amount)
    rows = (await db.execute(select(UchLedger.user_id, bucket).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT").group_by(UchLedger.user_id).having(bucket > HALF_PAISA))).all()
    due = {uid: money(v) for uid, v in rows}
    disputed = dict((await db.execute(select(UchDispute.user_id, func.sum(UchDispute.amount)).where(UchDispute.tenant_id == ctx.tenant_id, UchDispute.ref_type == "USER", UchDispute.state.in_(["OPEN", "WORKING"]))
                                      .group_by(UchDispute.user_id))).all())
    ids = list(due)
    if not ids:
        return []
    stmt = select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.id.in_(select(UchLedger.user_id).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER")), ctx.in_scope(UchUser.ward_id))
    if only:
        stmt = stmt.where(UchUser.user_no.in_(only))
    users = {u.id: u for u in (await db.execute(stmt)).scalars().all() if u.id in due}
    bills: Dict[str, List[Any]] = defaultdict(list)
    # only what is needed of the bills of those who owe: there are many
    owing = select(UchLedger.user_id).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT").group_by(UchLedger.user_id).having(bucket > HALF_PAISA)
    for b in (await db.execute(select(UchBill.user_id, UchBill.current, UchBill.due_date).where(UchBill.tenant_id == ctx.tenant_id, UchBill.user_id.in_(owing)).order_by(UchBill.period_from.desc()))).all():
        bills[b.user_id].append(b)
    sent: Dict[str, List[UchNotice]] = defaultdict(list)
    for n in (await db.execute(select(UchNotice).where(UchNotice.tenant_id == ctx.tenant_id).order_by(UchNotice.sent_at))).scalars().all():
        sent[n.user_id].append(n)
    cases = set((await db.execute(select(UchCase.ref_no).where(UchCase.tenant_id == ctx.tenant_id, UchCase.ref_type == "USER", UchCase.state == "OPEN", UchCase.kind == "DEFAULT"))).scalars().all())
    out = []
    for uid, u in users.items():
        left = due[uid] - money(disputed.get(uid) or 0)
        if left < money(rules.get("leastAmount") or 0):
            continue
        oldest, covered = None, ZERO
        for b in bills[uid]:  # the newest bills are the ones left unpaid, as money goes to the oldest first
            oldest, covered = b, covered + b.current
            if covered >= due[uid]:
                break
        if oldest is None or oldest.due_date >= day:
            continue
        days = (day - oldest.due_date).days
        mine = [n for n in sent[uid] if local_day(n.sent_at) >= oldest.due_date]
        done = {n.step for n in mine}
        step = next((s for s in steps if s["code"] not in done), None)
        waits = mine[-1].answer_by if mine and mine[-1].answer_by >= day else None
        ready = step is not None and waits is None and days >= int(step["afterDays"]) and u.user_no not in cases
        out.append({"user": u, "owed": left, "since": oldest.due_date, "days": days, "last": mine[-1] if mine else None, "step": step, "ready": ready, "waitsTo": waits, "inCase": u.user_no in cases,
                    "forCase": step is None and waits is None and u.user_no not in cases})
    return sorted(out, key=lambda x: (-x["days"], x["user"].user_no))


def _next_text(x: Dict[str, Any]) -> str:
    if x["inCase"]:
        return "A recovery case is open"
    if x["forCase"]:
        return "Every notice has gone: open a case"
    if x["waitsTo"]:
        return f"Has until {day_text(x['waitsTo'])} to answer"
    if x["ready"]:
        return f"{x['step']['name']} can go now"
    return f"{x['step']['name']} from {day_text(x['since'] + datetime.timedelta(days=int(x['step']['afterDays'])))}" if x["step"] else ""


@router.get("/overdue")
async def overdue(group: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                  db: AsyncSession = Depends(get_read_db)):
    """`group`: READY (a notice can go), WAITING, CASE (every notice has gone)."""
    ctx.require("bills.view")
    rows = await _overdue(db, ctx)
    if search and search.strip():
        s = search.strip().lower()
        rows = [x for x in rows if any(s in (v or "").lower() for v in (x["user"].user_no, x["user"].name, x["user"].mobile, x["user"].address, x["user"].upin, x["user"].licence_no))]
    tests = {"READY": lambda x: x["ready"], "CASE": lambda x: x["forCase"], "WAITING": lambda x: not x["ready"] and not x["forCase"]}
    counts = {k: sum(1 for x in rows if t(x)) for k, t in tests.items()}
    if group and group.upper() in tests:
        rows = [x for x in rows if tests[group.upper()](x)]
    names, wards = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)
    items = [{**user_dict(x["user"], names, wards, x["owed"]), "since": x["since"], "daysLate": x["days"], "lastStep": x["last"].step if x["last"] else None, "lastSentAt": x["last"].sent_at if x["last"] else None,
              "nextStep": x["step"]["code"] if x["step"] else None, "ready": x["ready"], "forCase": x["forCase"], "nextText": _next_text(x)} for x in rows[skip:skip + limit]]
    return {**page(items, len(rows), skip, limit), "counts": counts, "owedInAll": money(sum((x["owed"] for x in rows), ZERO))}


async def send_notices(db: AsyncSession, ctx: UchContext, rows: List[Dict[str, Any]]) -> int:
    for x in rows:
        u, step = x["user"], x["step"]
        by = today() + datetime.timedelta(days=int(step["answerDays"]))
        n = UchNotice(tenant_id=ctx.tenant_id, notice_no=await new_doc_no(db, ctx.tenant_id, "UNT", "notice"), user_id=u.id, ward_id=u.ward_id, step=step["code"], amount=x["owed"], answer_by=by, sent_by=ctx.username)
        db.add(n)
        note(db, ctx, "USER", u.user_no, f"{step['name']} {n.notice_no} sent for {inr(x['owed'])}, to be paid by {day_text(by)}")
        await tell(db, ctx.tenant_id, u.mobile, f"DUES_{step['code']}", f"{step['name']}: Rs {x['owed']} in user charges is owed on {u.user_no}, {x['days']} days late. Pay by {day_text(by)}. {n.notice_no}.",
                   f"{u.user_no} పై రూ. {x['owed']} వినియోగ రుసుము బకాయి ఉంది. {day_text(by)} లోగా చెల్లించండి. {n.notice_no}.", ref=("USER", u.user_no), once=f"notice:{n.notice_no}")
    return len(rows)


@router.post("/notices", status_code=201)
async def send(p: NoticeIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """Sends each of them the next step of the schedule: a reminder, a notice or the final notice."""
    ctx.require("recovery.manage")
    if not p.everyone and not p.user_nos:
        raise bad_request("Choose who to send it to.")
    rows = [x for x in await _overdue(db, ctx, None if p.everyone else p.user_nos) if x["ready"]]
    if not rows:
        raise bad_request("No notice can go to them now.")
    count = await send_notices(db, ctx, rows)
    audit(db, ctx, "NOTICES_SENT", "notices", None, None, {"count": count})
    await db.commit()
    return {"sent": count, "message": f"{count} {'notice' if count == 1 else 'notices'} sent."}


@router.get("/notices")
async def notices(step: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                  db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    base = select(UchNotice, UchUser).join(UchUser, UchUser.id == UchNotice.user_id).where(UchNotice.tenant_id == ctx.tenant_id, ctx.in_scope(UchNotice.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchNotice.notice_no, UchUser.user_no, UchUser.name, UchUser.mobile, UchUser.address)]))
    steps = {s["code"]: s["name"] for s in (await get_setting(db, ctx.tenant_id, "recovery"))["steps"]}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(UchNotice.step == k).with_only_columns(UchNotice.id).subquery())) for k in steps}
    rows, total = await paginate(db, (base.where(UchNotice.step == step.upper()) if step else base).order_by(UchNotice.sent_at.desc(), UchNotice.notice_no.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([_notice_dict(n, u, wards, steps) for n, u in rows], total, skip, limit), "counts": counts}


def _notice_dict(n: UchNotice, u: UchUser, wards: Dict, steps: Dict[str, str]) -> Dict:
    return {"noticeNo": n.notice_no, "step": n.step, "stepText": steps.get(n.step, n.step), "amount": n.amount, "answerBy": n.answer_by, "sentAt": n.sent_at, "sentBy": n.sent_by, "userNo": u.user_no, "name": u.name,
            "address": u.address, "mobile": u.mobile, "wardNumber": ward_number(wards, u.ward_id)}


@router.get("/notices/{no}")
async def one_notice(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """A notice to print."""
    row = (await db.execute(select(UchNotice, UchUser).join(UchUser, UchUser.id == UchNotice.user_id).where(UchNotice.tenant_id == ctx.tenant_id, UchNotice.notice_no == no))).first()
    if row is None:
        raise not_found("This notice was not found.")
    if not ctx.can("bills.view"):
        ctx.require("portal.use")
        from .citizen import is_mine
        if not await is_mine(db, ctx, "USER", row[1].user_no):
            raise not_found("This notice was not found.")
    steps = {s["code"]: s["name"] for s in (await get_setting(db, ctx.tenant_id, "recovery"))["steps"]}
    return _notice_dict(*row, await wards_of(db, ctx.tenant_id), steps)


# ------------------------------------------------------------------------------------------------
# Cases, until Legal Cases is built (UCH-FR-011, 020; I-17)
# ------------------------------------------------------------------------------------------------

CASE_TEXT = {"DEFAULT": "Did not pay", "DAMAGE": "Damage beyond the deposit", "CONTRACTOR": "Parking contractor's dues", "APPEAL": "Appeal against a decision"}
OUTCOME_TEXT = {"RECOVERED": "Recovered", "REDUCED": "Reduced by the order", "DROPPED": "Dropped by the order"}


async def open_case(db: AsyncSession, ctx: UchContext, ref: Ref, kind: str, amount: Any, grounds: str) -> UchCase:
    c = UchCase(tenant_id=ctx.tenant_id, case_no=await new_doc_no(db, ctx.tenant_id, "UCS", "case"), kind=kind, ref_type=ref.type, ref_no=ref.no, ward_id=ref.ward_id, party=ref.name or ref.no, amount=money(amount),
                grounds=grounds, opened_by=ctx.username)
    db.add(c)
    note(db, ctx, ref.type, ref.no, f"Case {c.case_no} opened for {inr(c.amount)}")
    note(db, ctx, "CASE", c.case_no, f"Opened: {grounds}")
    audit(db, ctx, "CASE_OPENED", "case", c.case_no, None, {"ref": ref.no, "kind": kind, "amount": c.amount})
    await db.flush()
    return c


def _case_dict(c: UchCase, wards: Dict) -> Dict:
    text = "The decision stands" if c.kind == "APPEAL" and c.outcome == "RECOVERED" else OUTCOME_TEXT.get(c.outcome or "")
    return {"caseNo": c.case_no, "kind": c.kind, "kindText": CASE_TEXT[c.kind], "refType": c.ref_type, "refNo": c.ref_no, "refText": KINDS[c.ref_type][2], "party": c.party, "amount": c.amount, "grounds": c.grounds,
            "courtRef": c.court_ref, "nextDate": c.next_date, "state": c.state, "outcome": c.outcome, "outcomeText": text, "allowed": c.allowed, "outcomeNote": c.outcome_note, "wardNumber": ward_number(wards, c.ward_id),
            "openedBy": c.opened_by, "openedAt": c.opened_at, "closedBy": c.closed_by, "closedAt": c.closed_at}


@router.post("/cases", status_code=201)
async def new_case(p: CaseIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("recovery.manage")
    ref, _ = await load(db, ctx.tenant_id, p.ref_type, p.ref_no)
    due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
    if due <= 0:
        raise bad_request("Nothing is owed on this.")
    if await db.scalar(select(UchCase.id).where(UchCase.tenant_id == ctx.tenant_id, UchCase.ref_type == ref.type, UchCase.ref_no == ref.no, UchCase.state == "OPEN")):
        raise conflict("A case is already open for this.")
    if ref.type == "USER":
        row = next(iter(await _overdue(db, ctx, [ref.no])), None)
        if row is None or not row["forCase"]:
            raise bad_request("Send every notice first and wait for the last one's date to pass.")
        due = row["owed"]
    c = await open_case(db, ctx, ref, {"LEASE": "CONTRACTOR", "BOOKING": "DAMAGE", "EVENT": "DAMAGE"}.get(ref.type, "DEFAULT"), due, p.grounds)
    await db.commit()
    return {"caseNo": c.case_no, "message": f"Case {c.case_no} opened."}


@router.get("/cases")
async def list_cases(state: Optional[str] = Query(None), search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    base = select(UchCase).where(UchCase.tenant_id == ctx.tenant_id, ctx.in_scope(UchCase.ward_id))
    if kind:
        base = base.where(UchCase.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchCase.case_no, UchCase.ref_no, UchCase.party, UchCase.court_ref)]))
    counts = {s: await db.scalar(select(func.count()).select_from(base.where(UchCase.state == s).subquery())) for s in ("OPEN", "CLOSED")}
    rows, total = await paginate(db, (base.where(UchCase.state == state.upper()) if state else base).order_by(UchCase.next_date.is_(None), UchCase.next_date, UchCase.opened_at.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([_case_dict(c, wards) for c, in rows], total, skip, limit), "counts": counts}


async def _case(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> UchCase:
    stmt = select(UchCase).where(UchCase.tenant_id == ctx.tenant_id, UchCase.case_no == no)
    c = await db.scalar(stmt.with_for_update() if lock else stmt)
    if c is None:
        raise not_found("This case was not found.")
    return c


@router.get("/cases/{no}")
async def one_case(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    c = await _case(db, ctx, no)
    return {**_case_dict(c, await wards_of(db, ctx.tenant_id)), "owedNow": max(owed(await balances(db, ctx.tenant_id, c.ref_type, c.ref_no)), ZERO), "history": await history(db, ctx.tenant_id, "CASE", no)}


@router.post("/cases/{no}/step")
async def case_step(no: str, p: CaseStepIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("recovery.manage")
    c = await _case(db, ctx, no, lock=True)
    if c.state != "OPEN":
        raise bad_request("This case is closed.")
    if p.next_date and p.next_date < today():
        raise bad_request("The next date cannot be in the past.")
    c.court_ref, c.next_date = p.court_ref or c.court_ref, p.next_date
    note(db, ctx, "CASE", no, p.note + (f". Next date {day_text(p.next_date)}" if p.next_date else ""))
    audit(db, ctx, "CASE_STEP", "case", no, None, p.model_dump())
    await db.commit()
    return {"message": "Saved."}


@router.post("/cases/{no}/close")
async def case_close(no: str, p: CaseCloseIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """The outcome goes back to the dues: what an order takes off is posted, and what it leaves is collected as usual."""
    ctx.require("recovery.manage")
    c = await _case(db, ctx, no, lock=True)
    if c.state != "OPEN":
        raise bad_request("This case is closed.")
    ref, obj = await load(db, ctx.tenant_id, c.ref_type, c.ref_no, lock=True)
    due = max(owed(await balances(db, ctx.tenant_id, ref.type, ref.no)), ZERO)
    if p.outcome == "RECOVERED" and c.kind != "APPEAL" and due > 0:
        raise bad_request(f"{inr(due)} is still owed. Take the payment first, or record what the order takes off.")
    if p.outcome == "REDUCED" and not p.allowed:
        raise bad_request("Enter how much the order takes off.")
    if p.outcome != "RECOVERED":
        off = money(p.allowed) if p.outcome == "REDUCED" else min(c.amount, await _charged(db, ctx.tenant_id, ref))
        c.allowed = await reduce_dues(db, ctx, ref, obj, off, f"Order in case {no}")
    c.state, c.outcome, c.outcome_note, c.closed_by, c.closed_at, c.next_date = "CLOSED", p.outcome, p.note, ctx.username, utcnow(), None
    note(db, ctx, "CASE", no, f"Closed: {_case_dict(c, {})['outcomeText']}. {p.note}")
    note(db, ctx, ref.type, ref.no, f"Case {no} closed: {_case_dict(c, {})['outcomeText'].lower()}")
    audit(db, ctx, "CASE_CLOSED", "case", no, None, p.model_dump())
    await db.commit()
    return {"message": f"Case {no} closed."}


async def _charged(db: AsyncSession, tenant_id: str, ref: Ref) -> Decimal:
    """Everything charged on it so far, less what was taken off; deposits are not charges."""
    total = await db.scalar(select(func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.ref_type == ref.type, UchLedger.ref_no == ref.no, UchLedger.txn_type.notin_(MOVES), UchLedger.component != "DEPOSIT"))
    return money(total or 0)


async def reduce_dues(db: AsyncSession, ctx: UchContext, ref: Ref, obj: Any, amount: Any, text: str) -> Decimal:
    """Takes a wrong charge off. What was paid already becomes an advance, which can be used or paid back."""
    if ref.type == "FINE" and obj.state == "ADDED":  # the fine is on the account now
        u = await db.get(UchUser, obj.user_id)
        ref, obj = user_ref(u), u
    amount, most = money(amount), await _charged(db, ctx.tenant_id, ref)
    if amount > most:
        raise bad_request(f"{inr(most)} was charged. Take off that much or less.")
    done = await take_off(db, ctx, ref, amount, "CORRECTION", "DEMAND_REVISION", text)
    if amount > done:
        await post(db, ctx, ref, "DEMAND_REVISION", "CORRECTION", "ADVANCE", -(amount - done), narration=f"{text}: paid already, now an advance")
    await settled_without_payment(db, ctx, ref)
    return amount


# ------------------------------------------------------------------------------------------------
# Concessions with an end date (UCH-FR-012)
# ------------------------------------------------------------------------------------------------

async def concessions_of(db: AsyncSession, tenant_id: str, user_ids: List[str]) -> List[UchConcession]:
    return list((await db.execute(select(UchConcession).where(UchConcession.tenant_id == tenant_id, UchConcession.user_id.in_(user_ids or [""])).order_by(UchConcession.asked_at.desc()))).scalars().all())


def concession_dict(c: UchConcession, u: UchUser, wards: Dict, kinds: Optional[List[Dict]] = None) -> Dict:
    k = named(kinds or [], c.code)
    return {"concessionNo": c.concession_no, "code": c.code, "name": k["name"] if k else c.code.capitalize(), "nameTe": k["nameTe"] if k else None, "percent": c.percent, "proofNo": c.proof_no, "validFrom": c.valid_from,
            "validTo": c.valid_to, "state": c.state, "decideBy": c.decide_by, "late": c.state == "ASKED" and c.decide_by < today(), "askedBy": c.asked_by, "askedAt": c.asked_at, "decidedBy": c.decided_by, "decidedAt": c.decided_at,
            "note": c.note, "userNo": u.user_no, "userName": u.name, "address": u.address, "wardNumber": ward_number(wards, u.ward_id)}


@router.post("/concessions", status_code=201)
async def ask_concession(p: ConcessionIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("concession.ask", "portal.use")
    u = await find_user(db, ctx, p.user_no, lock=True)
    if not ctx.can("concession.ask"):
        from .citizen import is_mine
        if not await is_mine(db, ctx, "USER", u.user_no):
            raise not_found(f"Account {p.user_no} was not found.")
        if not p.files:
            raise bad_request("Attach a photo or scan of the proof.")
    rules = await get_setting(db, ctx.tenant_id, "concessions")
    k, cat = named(rules["kinds"], p.code), (await categories(db, ctx.tenant_id)).get(u.category_code)
    if k is None or u.status != "ACTIVE":
        raise bad_request("Choose a concession from the list, for an open account.")
    if cat and cat.grp not in k["groups"]:
        raise bad_request(f"{k['name']} is not for {cat.name_en.lower()}.")
    if p.valid_to >= add_months(p.valid_from.replace(day=1), int(k["maxMonths"]) + 1) or p.valid_to < today():
        raise bad_request(f"It can be given for {k['maxMonths']} months at most, and must not have ended.")
    if await db.scalar(select(UchConcession.id).where(UchConcession.tenant_id == ctx.tenant_id, UchConcession.user_id == u.id, or_(
            UchConcession.state == "ASKED", (UchConcession.state == "GIVEN") & (UchConcession.valid_to >= p.valid_from)))):
        raise conflict("This account already has a concession for these dates, or one waiting for a decision.")
    c = UchConcession(tenant_id=ctx.tenant_id, concession_no=await new_doc_no(db, ctx.tenant_id, "UCN", "concession"), user_id=u.id, ward_id=u.ward_id, code=k["code"], percent=Decimal(str(k["percent"])), proof_no=p.proof_no,
                      valid_from=p.valid_from, valid_to=p.valid_to, decide_by=today() + datetime.timedelta(days=int(rules["decideDays"])), asked_by=ctx.username)
    db.add(c)
    keep_papers(db, ctx, "CONCESSION", c.concession_no, p.files, "PROOF", k["proof"])
    note(db, ctx, "USER", u.user_no, f"{k['name']} concession asked, {c.concession_no}")
    audit(db, ctx, "CONCESSION_ASKED", "concession", c.concession_no, None, p.model_dump())
    await db.commit()
    return {"concessionNo": c.concession_no, "message": f"Request {c.concession_no} made. It is decided by {day_text(c.decide_by)}."}


@router.get("/concessions")
async def list_concessions(state: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                           db: AsyncSession = Depends(get_read_db)):
    ctx.require("concession.ask", "concession.decide", "bills.view")
    base = select(UchConcession, UchUser).join(UchUser, UchUser.id == UchConcession.user_id).where(UchConcession.tenant_id == ctx.tenant_id, ctx.in_scope(UchConcession.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchConcession.concession_no, UchConcession.proof_no, UchUser.user_no, UchUser.name, UchUser.mobile)]))
    counts = {s: await db.scalar(select(func.count()).select_from(base.where(UchConcession.state == s).with_only_columns(UchConcession.id).subquery())) for s in ("ASKED", "GIVEN", "REFUSED", "ENDED")}
    rows, total = await paginate(db, (base.where(UchConcession.state == state.upper()) if state else base).order_by(UchConcession.decide_by, UchConcession.concession_no), skip, limit)
    wards, kinds = await wards_of(db, ctx.tenant_id), (await get_setting(db, ctx.tenant_id, "concessions"))["kinds"]
    return {**page([concession_dict(c, u, wards, kinds) for c, u in rows], total, skip, limit), "counts": counts}


@router.get("/concessions/{no}")
async def one_concession(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("concession.ask", "concession.decide", "bills.view")
    row = (await db.execute(select(UchConcession, UchUser).join(UchUser, UchUser.id == UchConcession.user_id).where(UchConcession.tenant_id == ctx.tenant_id, UchConcession.concession_no == no))).first()
    if row is None:
        raise not_found("This request was not found.")
    return {**concession_dict(*row, await wards_of(db, ctx.tenant_id), (await get_setting(db, ctx.tenant_id, "concessions"))["kinds"]), "papers": await papers_of(db, ctx.tenant_id, "CONCESSION", no)}


@router.post("/concessions/{no}/decide")
async def decide_concession(no: str, p: DecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("concession.decide")
    c = await db.scalar(select(UchConcession).where(UchConcession.tenant_id == ctx.tenant_id, UchConcession.concession_no == no).with_for_update())
    if c is None:
        raise not_found("This request was not found.")
    if c.state != "ASKED":
        raise bad_request("This is already decided.")
    if c.asked_by == ctx.username:
        raise bad_request("Somebody else has to decide what you asked for.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    u = await db.get(UchUser, c.user_id)
    c.state, c.decided_by, c.decided_at, c.note = "GIVEN" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    if p.approve:
        en, te = f"Your concession of {c.percent:g}% on {u.user_no} is given until {day_text(c.valid_to)}.", f"{u.user_no} పై {c.percent:g}% రాయితీ {day_text(c.valid_to)} వరకు మంజూరైంది."
    else:
        en, te = f"The concession asked for {u.user_no} is not given: {p.note}", f"{u.user_no} కోసం కోరిన రాయితీ మంజూరు కాలేదు: {p.note}"
    await tell(db, ctx.tenant_id, u.mobile, "CONCESSION_DECIDED", en, te, ref=("USER", u.user_no), once=f"concession:{no}")
    note(db, ctx, "USER", u.user_no, f"Concession {no} {'given: ' + format(c.percent, 'g') + '% until ' + day_text(c.valid_to) if p.approve else 'refused: ' + (p.note or '')}")
    audit(db, ctx, f"CONCESSION_{c.state}", "concession", no, None, {"note": p.note})
    await db.commit()
    return {"message": "Concession given. The next bill uses it." if p.approve else "Concession refused."}


@router.post("/concessions/{no}/end")
async def end_concession(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("concession.decide")
    c = await db.scalar(select(UchConcession).where(UchConcession.tenant_id == ctx.tenant_id, UchConcession.concession_no == no).with_for_update())
    if c is None or c.state != "GIVEN":
        raise bad_request("Only a concession in force can be ended.")
    u = await db.get(UchUser, c.user_id)
    c.state, c.valid_to, c.note = "ENDED", min(c.valid_to, today()), p.reason
    note(db, ctx, "USER", u.user_no, f"Concession {no} ended: {p.reason}")
    audit(db, ctx, "CONCESSION_ENDED", "concession", no, None, {"reason": p.reason})
    await db.commit()
    return {"message": "Concession ended."}


async def end_old_concessions(db: AsyncSession, ctx: UchContext) -> int:
    """Those past their last day stop by themselves; a month before, the person is told to renew."""
    day, ended = today(), 0
    for c, u in (await db.execute(select(UchConcession, UchUser).join(UchUser, UchUser.id == UchConcession.user_id).where(UchConcession.tenant_id == ctx.tenant_id, UchConcession.state == "GIVEN"))).all():
        if c.valid_to < day:
            c.state = "ENDED"
            note(db, ctx, "USER", u.user_no, f"Concession {c.concession_no} ended on {day_text(c.valid_to)}")
            ended += 1
        elif c.valid_to <= day + datetime.timedelta(days=30):
            await tell(db, ctx.tenant_id, u.mobile, "CONCESSION_ENDING", f"Your concession on {u.user_no} ends on {day_text(c.valid_to)}. Ask again with your proof to keep it.",
                       f"{u.user_no} పై మీ రాయితీ {day_text(c.valid_to)} న ముగుస్తుంది. కొనసాగించడానికి రుజువుతో మళ్లీ దరఖాస్తు చేయండి.", ref=("USER", u.user_no), once=f"concession-ending:{c.concession_no}")
    return ended


# ------------------------------------------------------------------------------------------------
# Disputes (UCH-FR-013, I-08)
# ------------------------------------------------------------------------------------------------

DISPUTE_TEXT = {"OPEN": "To be looked at", "WORKING": "Being looked at", "DECIDED": "Decided", "RETURNED": "Sent back"}
ANSWER_TEXT = {"CORRECT": "The charge is right", "REDUCED": "The charge is reduced", "REMOVED": "The charge is removed"}


def _dispute_dict(d: UchDispute, kinds: List[Dict], wards: Dict) -> Dict:
    k = named(kinds, d.work_code)
    return {"disputeNo": d.dispute_no, "workCode": d.work_code, "about": k["name"] if k else d.work_code, "aboutTe": k["nameTe"] if k else None, "refType": d.ref_type, "refNo": d.ref_no, "refText": KINDS[d.ref_type][2], "grounds": d.grounds,
            "amount": d.amount, "channel": d.channel, "state": d.state, "stateText": DISPUTE_TEXT[d.state], "dueAt": d.due_at, "late": d.state in ("OPEN", "WORKING") and d.due_at < utcnow(), "level": d.level, "outcome": d.outcome,
            "outcomeText": ANSWER_TEXT.get(d.outcome or ""), "allowed": d.allowed, "answer": d.answer, "wardNumber": ward_number(wards, d.ward_id), "filedBy": d.filed_by, "createdAt": d.created_at, "decidedBy": d.decided_by,
            "decidedAt": d.decided_at, "ticketNos": []}


async def _disputed_amount(db: AsyncSession, tenant_id: str, ref: Ref, work_code: str) -> Decimal:
    """What is held out of notices and late fees meanwhile: the latest charge, or all that is owed when a payment is missing."""
    due = max(owed(await balances(db, tenant_id, ref.type, ref.no)), ZERO)
    if ref.type != "USER" or work_code == "PAYMENT":
        return due
    last = await db.scalar(select(UchBill.current).where(UchBill.tenant_id == tenant_id, UchBill.user_id == ref.user_id).order_by(UchBill.period_from.desc()).limit(1))
    return min(money(last or 0), due) or due


async def _open(db: AsyncSession, ctx: UchContext, ref: Ref, work_code: str, grounds: str, channel: str, filed_by: str, due_at: Optional[datetime.datetime] = None) -> UchDispute:
    limit = utcnow() + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "disputes"))["decideDays"]))
    d = UchDispute(tenant_id=ctx.tenant_id, dispute_no=await new_doc_no(db, ctx.tenant_id, "UDP", "dispute"), work_code=work_code, ref_type=ref.type, ref_no=ref.no, user_id=ref.user_id, ward_id=ref.ward_id, grounds=grounds,
                   amount=await _disputed_amount(db, ctx.tenant_id, ref, work_code), channel=channel, due_at=min(limit, due_at) if due_at else limit, filed_by=filed_by)
    db.add(d)
    await db.flush()
    note(db, ctx, ref.type, ref.no, f"Disputed, {d.dispute_no}. {inr(d.amount)} is left out of notices until it is decided")
    note(db, ctx, "DISPUTE", d.dispute_no, "Received from the grievance desk" if channel == FROM_DESK else "Received at the counter")
    return d


@router.post("/disputes", status_code=201)
async def add_dispute(p: DisputeIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """At the counter. A citizen uses the grievance portal, which sends it here."""
    ctx.require("dispute.decide", "concession.ask")
    if named((await get_setting(db, ctx.tenant_id, "disputes"))["kinds"], p.work_code) is None:
        raise bad_request("Choose what is wrong from the list.")
    ref, _ = await load(db, ctx.tenant_id, p.ref_type, p.ref_no)
    if await _open_on(db, ctx.tenant_id, ref, p.work_code):
        raise conflict("The same is already being looked at.")
    d = await _open(db, ctx, ref, p.work_code, p.grounds, "COUNTER", ctx.username)
    await tell(db, ctx.tenant_id, ref.mobile, "DISPUTE_RECEIVED", f"Your dispute {d.dispute_no} about {ref.label} is received. You will hear by {day_text(d.due_at.date())}.",
               f"{ref.no} గురించి మీ అభ్యంతరం {d.dispute_no} అందింది. {day_text(d.due_at.date())} లోగా తెలియజేస్తాము.", ref=(ref.type, ref.no), once=f"dispute:{d.dispute_no}")
    audit(db, ctx, "DISPUTE_FILED", "dispute", d.dispute_no, None, p.model_dump())
    await db.commit()
    return {"disputeNo": d.dispute_no, "message": f"Dispute {d.dispute_no} recorded. To be answered by {day_text(d.due_at.date())}."}


async def _open_on(db: AsyncSession, tenant_id: str, ref: Ref, work_code: str) -> Optional[UchDispute]:
    return await db.scalar(select(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.ref_type == ref.type, UchDispute.ref_no == ref.no, UchDispute.work_code == work_code, UchDispute.state.in_(["OPEN", "WORKING"]))
                           .order_by(UchDispute.created_at).limit(1))


@router.get("/disputes")
async def list_disputes(state: Optional[str] = Query(None), search: Optional[str] = Query(None), work: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`state`: OPEN (all that wait for an answer), LATE, DECIDED or RETURNED."""
    ctx.require("dispute.decide", "bills.view")
    base = select(UchDispute).where(UchDispute.tenant_id == ctx.tenant_id, ctx.in_scope(UchDispute.ward_id))
    if work:
        base = base.where(UchDispute.work_code == work.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchDispute.dispute_no, UchDispute.ref_no, UchDispute.grounds)]))
    waiting = UchDispute.state.in_(["OPEN", "WORKING"])
    tests = {"OPEN": waiting, "LATE": waiting & (UchDispute.due_at < utcnow()), "DECIDED": UchDispute.state == "DECIDED", "RETURNED": UchDispute.state == "RETURNED"}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchDispute.due_at, UchDispute.dispute_no), skip, limit)
    kinds, wards = (await get_setting(db, ctx.tenant_id, "disputes"))["kinds"], await wards_of(db, ctx.tenant_id)
    items = [_dispute_dict(d, kinds, wards) for d, in rows]
    tickets = await tickets_of(db, ctx.tenant_id, "UCH", [x["disputeNo"] for x in items])
    for x in items:
        x["ticketNos"] = tickets.get(x["disputeNo"], [])
    return {**page(items, total, skip, limit), "counts": counts}


async def _dispute(db: AsyncSession, tenant_id: str, no: str, lock: bool = False) -> UchDispute:
    stmt = select(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.dispute_no == no)
    d = await db.scalar(stmt.with_for_update() if lock else stmt)
    if d is None:
        raise not_found("This dispute was not found.")
    return d


@router.get("/disputes/{no}")
async def one_dispute(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("dispute.decide", "bills.view")
    d, rules = await _dispute(db, ctx.tenant_id, no), await get_setting(db, ctx.tenant_id, "disputes")
    ref, _ = await load(db, ctx.tenant_id, d.ref_type, d.ref_no)
    out = {**_dispute_dict(d, rules["kinds"], await wards_of(db, ctx.tenant_id)), "name": ref.name, "mobile": ref.mobile, "owedNow": max(owed(await balances(db, ctx.tenant_id, ref.type, ref.no)), ZERO),
           "charged": await _charged(db, ctx.tenant_id, ref), "appealText": rules["appeal"], "history": await history(db, ctx.tenant_id, "DISPUTE", no)}
    out["ticketNos"] = (await tickets_of(db, ctx.tenant_id, "UCH", [no])).get(no, [])
    out["appealNo"] = await db.scalar(select(UchCase.case_no).where(UchCase.tenant_id == ctx.tenant_id, UchCase.kind == "APPEAL", UchCase.grounds.like(f"%{no}%")))
    return out


@router.post("/disputes/{no}/start")
async def start_dispute(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dispute.decide")
    d = await _dispute(db, ctx.tenant_id, no, lock=True)
    if d.state != "OPEN":
        raise bad_request(f"This is already {DISPUTE_TEXT[d.state].lower()}.")
    d.state = "WORKING"
    note(db, ctx, "DISPUTE", no, "Being looked at")
    await relay(db, ctx.tenant_id, "UCH", no, "STARTED", ctx.username, remark="The revenue section is checking the charge")
    await db.commit()
    return {"message": "Marked as being looked at."}


@router.post("/disputes/{no}/decide")
async def decide_dispute(no: str, p: DisputeDecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dispute.decide")
    d = await _dispute(db, ctx.tenant_id, no, lock=True)
    if d.state not in ("OPEN", "WORKING"):
        raise bad_request("This is already decided.")
    if p.outcome == "REDUCED" and not p.allowed:
        raise bad_request("Enter how much is taken off.")
    ref, obj = await load(db, ctx.tenant_id, d.ref_type, d.ref_no, lock=True)
    if p.outcome != "CORRECT":
        off = money(p.allowed) if p.outcome == "REDUCED" else (d.amount or await _charged(db, ctx.tenant_id, ref))
        d.allowed = await reduce_dues(db, ctx, ref, obj, off, f"Dispute {no}")
    d.state, d.outcome, d.answer, d.decided_by, d.decided_at = "DECIDED", p.outcome, p.answer, ctx.username, utcnow()
    said = ANSWER_TEXT[p.outcome] + (f" by {inr(d.allowed)}" if p.outcome == "REDUCED" else "")
    appeal = (await get_setting(db, ctx.tenant_id, "disputes"))["appeal"]
    note(db, ctx, "DISPUTE", no, f"{said}. {p.answer}")
    note(db, ctx, d.ref_type, d.ref_no, f"Dispute {no} decided. {said}")
    await relay(db, ctx.tenant_id, "UCH", no, "RESOLVED", ctx.username, remark=f"{said}. {p.answer.rstrip('.')}. {appeal}")
    if d.channel != FROM_DESK:  # otherwise the person hears from the grievance desk
        await tell(db, ctx.tenant_id, ref.mobile, "DISPUTE_DECIDED", f"Dispute {no}: {said.lower()}. {appeal}", f"అభ్యంతరం {no} పై నిర్ణయం తీసుకోబడింది. 30 రోజుల్లో కమిషనర్‌కు అప్పీలు చేయవచ్చు.", ref=(ref.type, ref.no),
                   once=f"dispute-decided:{no}:{d.decided_at:%Y%m%d%H%M%S}")
    audit(db, ctx, "DISPUTE_DECIDED", "dispute", no, None, p.model_dump())
    await db.commit()
    return {"message": f"{said}. The person is told."}


@router.post("/disputes/{no}/return")
async def return_dispute(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """Not a matter of user charges: back to the grievance desk."""
    ctx.require("dispute.decide")
    d = await _dispute(db, ctx.tenant_id, no, lock=True)
    if d.channel != FROM_DESK or d.state not in ("OPEN", "WORKING"):
        raise bad_request("Only an open dispute from the grievance desk can be sent back to it.")
    d.state, d.answer, d.decided_by, d.decided_at = "RETURNED", p.reason, ctx.username, utcnow()
    note(db, ctx, "DISPUTE", no, f"Sent back to the grievance desk: {p.reason}")
    await relay(db, ctx.tenant_id, "UCH", no, "RETURNED", ctx.username, remark=p.reason)
    await db.commit()
    return {"message": "Sent back to the grievance desk."}


@router.post("/disputes/{no}/appeal", status_code=201)
async def appeal(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """An appeal against a decision is followed as a case."""
    ctx.require("recovery.manage")
    d = await _dispute(db, ctx.tenant_id, no)
    if d.state != "DECIDED":
        raise bad_request("There is no decision to appeal against yet.")
    if await db.scalar(select(UchCase.id).where(UchCase.tenant_id == ctx.tenant_id, UchCase.kind == "APPEAL", UchCase.grounds.like(f"%{no}%"))):
        raise conflict("An appeal is already recorded.")
    ref, _ = await load(db, ctx.tenant_id, d.ref_type, d.ref_no)
    c = await open_case(db, ctx, ref, "APPEAL", d.amount - (d.allowed or 0) if d.amount > (d.allowed or 0) else d.amount, f"Appeal against the decision on {no}: {p.reason}")
    note(db, ctx, "DISPUTE", no, f"Appealed, case {c.case_no}")
    await db.commit()
    return {"caseNo": c.case_no, "message": f"Appeal recorded as case {c.case_no}."}


async def climb(db: AsyncSession, ctx: UchContext) -> int:
    """Disputes past their time go up a level each day they are late, and the Commissioner's list shows them."""
    count = 0
    for d in (await db.execute(select(UchDispute).where(UchDispute.tenant_id == ctx.tenant_id, UchDispute.state.in_(["OPEN", "WORKING"]), UchDispute.due_at < utcnow(), UchDispute.channel != FROM_DESK, UchDispute.level < 1))).scalars().all():
        d.level = 1
        note(db, ctx, "DISPUTE", d.dispute_no, "Past its time limit: raised to the Commissioner")
        count += 1
    return count


# ------------------------------------------------------------------------------------------------
# From the grievance desk
# ------------------------------------------------------------------------------------------------

async def _find(db: AsyncSession, tenant_id: str, number: Optional[str], text: str, mobile: Optional[str], citizen: Optional[str]) -> Tuple[Optional[Ref], str]:
    """What it is about: the number given, one written in the complaint, else the one account that is theirs. A number that does not exist is not replaced by a guess."""
    given = (number or "").strip().upper()
    for key in ([given] if given else re.findall(rf"\bUC[0-9]{{7}}\b|\bU[A-Z]{{2}}-{re.escape(tenant_id)}-[0-9]{{6}}-[0-9]{{6}}\b", (text or "").upper())):
        for ref_type, (table, column, *_) in KINDS.items():
            if await db.scalar(select(table.id).where(table.tenant_id == tenant_id, column == key)):
                return (await load(db, tenant_id, ref_type, key))[0], "from the number given"
        receipt = await db.scalar(select(UchReceipt).where(UchReceipt.tenant_id == tenant_id, UchReceipt.receipt_no == key))
        if receipt:
            return (await load(db, tenant_id, receipt.ref_type, receipt.ref_no))[0], "from the receipt given"
        u = await db.scalar(select(UchUser).join(UchBill, UchBill.user_id == UchUser.id).where(UchBill.tenant_id == tenant_id, UchBill.bill_no == key))
        if u:
            return user_ref(u), "from the bill given"
    if given:
        return None, ""
    from .citizen import users_of
    mine = await users_of(db, tenant_id, citizen) if citizen else []
    if len(mine) == 1:
        return user_ref(mine[0]), "the one on their account"
    digits = re.sub(r"\D", "", mobile or "")[-10:]
    if digits:
        found = (await db.execute(select(UchUser).where(UchUser.tenant_id == tenant_id, UchUser.mobile == digits, UchUser.status == "ACTIVE").limit(2))).scalars().all()
        if len(found) == 1:
            return user_ref(found[0]), "the one under their mobile"
    return None, ""


async def receive(db: AsyncSession, tenant_id: str, *, ticket_no: str, category: str, number: Optional[str], text: str, mobile: Optional[str], citizen: Optional[str],
                  due_at: datetime.datetime) -> Tuple[Optional[UchDispute], str, Optional[str]]:
    """Takes a dispute handed over: (dispute, how it was found, the number it is about). An open one about the same thing takes this in."""
    ctx = system_context(tenant_id, "grievance desk")
    ref, how = await _find(db, tenant_id, number, text, mobile, citizen)
    if ref is None or named((await get_setting(db, tenant_id, "disputes"))["kinds"], category) is None:
        return None, "", None
    d = await _open_on(db, tenant_id, ref, category)
    if d is None:
        d = await _open(db, ctx, ref, category, text, FROM_DESK, "grievance desk", due_at)
    else:
        d.due_at = min(d.due_at, due_at)
        note(db, ctx, "DISPUTE", d.dispute_no, f"{ticket_no} came in about the same thing: {text}")
    return d, how, ref.no


async def desk_reopened(db: AsyncSession, tenant_id: str, no: str, reason: str, due_at: datetime.datetime) -> None:
    d = await db.scalar(select(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.dispute_no == no).with_for_update())
    if d and d.state == "DECIDED":
        d.state, d.outcome, d.due_at, d.level = "OPEN", None, due_at, 0
        note(db, system_context(tenant_id, "grievance desk"), "DISPUTE", no, f"Opened again: {reason}")


async def desk_withdrew(db: AsyncSession, tenant_id: str, no: str, reason: str) -> None:
    d = await db.scalar(select(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.dispute_no == no).with_for_update())
    if d and d.state in ("OPEN", "WORKING") and d.channel == FROM_DESK:
        d.state, d.answer, d.decided_at = "RETURNED", f"Taken back by the grievance desk. {reason}", utcnow()
        note(db, system_context(tenant_id, "grievance desk"), "DISPUTE", no, reason)


async def desk_changed(db: AsyncSession, tenant_id: str, no: str, *, due_at: Optional[datetime.datetime] = None, level: Optional[int] = None, note: Optional[str] = None) -> None:
    from .common import note as line
    d = await db.scalar(select(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.dispute_no == no).with_for_update())
    if d is None:
        return
    if due_at is not None and d.channel == FROM_DESK:
        d.due_at = due_at
    if level is not None:
        d.level = max(d.level, level)
    if note:
        line(db, system_context(tenant_id, "grievance desk"), "DISPUTE", no, note)


async def recovery_sums(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    """For the home page: disputes and cases that wait."""
    first = month_start(today())
    late = await db.scalar(select(func.count()).select_from(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.state.in_(["OPEN", "WORKING"]), UchDispute.due_at < utcnow()))
    waiting = await db.scalar(select(func.count()).select_from(UchDispute).where(UchDispute.tenant_id == tenant_id, UchDispute.state.in_(["OPEN", "WORKING"])))
    cases = await db.scalar(select(func.count()).select_from(UchCase).where(UchCase.tenant_id == tenant_id, UchCase.state == "OPEN"))
    sent = await db.scalar(select(func.count()).select_from(UchNotice).where(UchNotice.tenant_id == tenant_id, UchNotice.sent_at >= datetime.datetime.combine(first, datetime.time())))
    return {"disputes": waiting or 0, "disputesLate": late or 0, "cases": cases or 0, "noticesThisMonth": sent or 0}
