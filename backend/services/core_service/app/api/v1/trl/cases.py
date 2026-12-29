"""
Hearings (TRL-T10, T15): a licence is suspended or cancelled only after a show-cause notice and a hearing, and a trader may
petition against a late fee. The licensing officer raises a show-cause and advises on a petition; the Commissioner hears and
decides. Each case is registered with Legal (I-17, I-30); until that module is linked its number comes from this register.
A late fee reduced on petition is refunded through Finance, as a refund payable.
"""
import datetime
from decimal import Decimal
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.trl_calc import rupees, year_label
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlCase, TrlEstablishment, TrlLedger, TrlLicenceYear, TrlNotice, TrlTradeCategory
from app.schemas.trl import CaseDecisionIn, CaseNoteIn, RecommendIn, ShowCauseIn

from .common import TrlContext, account_head, audit, channel_text, get_setting, new_case_no, new_notice_no, person_label, trl_context
from .publish import publish

router = APIRouter()

PROPOSAL_TEXT = {"SUSPEND": "suspend the licence", "CANCEL": "cancel the licence"}
DECISION_TEXT = {"DROP": "Dropped: the licence continues", "SUSPEND": "Licence suspended", "CANCEL": "Licence cancelled",
                 "KEEP": "Late fee kept", "REDUCE": "Late fee reduced", "WAIVE": "Late fee waived"}


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


def _rs(amount) -> str:
    return f"₹{int(Decimal(str(amount or 0))):,}"


def case_row(c: TrlCase, est: TrlEstablishment, ward: Optional[Ward]) -> Dict:
    return {
        "id": c.id, "caseNo": c.case_no, "kind": c.kind, "kindText": "Show-cause" if c.kind == "SHOW_CAUSE" else "Revision petition",
        "status": c.status, "licenceNo": est.licence_no, "tradeName": est.name, "owner": est.owner_name, "licenceStatus": est.status,
        "wardNumber": ward.ward_number if ward else None, "wardName": ward.ward_name if ward else None, "filedOn": c.filed_on,
        "hearingOn": c.hearing_on, "replyBy": c.reply_by, "proposal": c.proposal, "year": c.year, "yearLabel": year_label(c.year) if c.year else None,
        "amount": float(c.amount) if c.amount is not None else None, "recommendation": c.recommendation, "recommendedPercent": c.recommended_percent,
        "decision": c.decision, "decisionText": DECISION_TEXT.get(c.decision or "", None), "decidedOn": c.decided_on,
        "refund": float(c.refund) if c.refund is not None else None, "suspendUntil": c.suspend_until,
    }


async def _case(db: AsyncSession, tenant_id: str, case_no: str, *, lock: bool = False):
    stmt = select(TrlCase).where(TrlCase.tenant_id == tenant_id, func.upper(TrlCase.case_no) == case_no.strip().upper())
    if lock:
        stmt = stmt.with_for_update()
    c = await db.scalar(stmt)
    if c is None:
        raise not_found(f"No case {case_no}.")
    return c


async def _note(db: AsyncSession, c: TrlCase, username: str, role: str, text: str) -> None:
    notes = loads(c.notes_json, [])
    notes.append({"by": await person_label(db, username, role), "at": utcnow().replace(tzinfo=datetime.timezone.utc).isoformat(), "text": text.strip()})
    c.notes_json = dumps(notes)


async def case_detail(db: AsyncSession, c: TrlCase) -> Dict:
    est = await db.get(TrlEstablishment, c.establishment_id)
    ward = await db.get(Ward, est.ward_id)
    cat = await db.get(TrlTradeCategory, est.category_id)
    notice = await db.get(TrlNotice, c.notice_id) if c.notice_id else None
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == c.year)) if c.year else None
    out = case_row(c, est, ward)
    out.update({
        "reason": c.reason, "found": c.found, "trade": cat.name if cat else "", "filedBy": c.filed_by, "recommendedBy": c.recommended_by,
        "decidedBy": c.decided_by, "notes": loads(c.notes_json, []),
        "notice": {"no": notice.notice_no, "issuedOn": notice.issued_on, "channel": notice.channel, "channelText": channel_text(notice.channel),
                   "text": notice.text} if notice else None,
        "licenceYear": {"fee": float(row.fee), "latePercent": row.late_percent, "lateFee": float(row.late_fee), "paidOn": row.paid_on,
                        "receiptNo": row.receipt_no} if row else None,
        "appeal": (await get_setting(db, c.tenant_id, "revision")).get("appeal") if c.kind == "REVISION" and c.status == "DECIDED" else None,
    })
    return out


@router.get("/cases")
async def list_cases(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TrlContext = Depends(trl_context),
                     db: AsyncSession = Depends(get_read_db)):
    """Show-cause and revision cases: those still to be heard first, earliest hearing first."""
    ctx.require("cases.view")
    C, E = TrlCase, TrlEstablishment
    stmt = select(C, E, Ward).join(E, E.id == C.establishment_id).outerjoin(Ward, Ward.id == E.ward_id).where(C.tenant_id == ctx.tenant_id)
    if status == "OPEN":
        stmt = stmt.where(C.status.in_(["OPEN", "RECOMMENDED"]))
    elif status:
        stmt = stmt.where(C.status == status.upper())
    if kind:
        stmt = stmt.where(C.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.case_no.ilike(like), E.name.ilike(like), E.licence_no.ilike(like), E.owner_name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((C.status == "DECIDED"), C.hearing_on, C.case_no), skip, limit)
    return page([case_row(c, e, w) for c, e, w in rows], total, skip, limit)


@router.get("/cases/setup")
async def cases_setup(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The grounds for a show-cause and its days, as the city has set them, for the forms."""
    ctx.require("cases.view")
    show_cause = await get_setting(db, ctx.tenant_id, "showCause")
    now = today()
    return {**show_cause, "replyBy": now + datetime.timedelta(days=int(show_cause.get("replyDays") or 7)),
            "hearingOn": now + datetime.timedelta(days=int(show_cause.get("hearingDays") or 15))}


@router.get("/cases/summary")
async def cases_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    C, now = TrlCase, today()
    open_ = await db.scalar(select(func.count(C.id)).where(C.tenant_id == ctx.tenant_id, C.status.in_(["OPEN", "RECOMMENDED"]))) or 0
    week = await db.scalar(select(func.count(C.id)).where(C.tenant_id == ctx.tenant_id, C.status.in_(["OPEN", "RECOMMENDED"]),
                                                         C.hearing_on <= now + datetime.timedelta(days=7))) or 0
    advised = await db.scalar(select(func.count(C.id)).where(C.tenant_id == ctx.tenant_id, C.status == "RECOMMENDED")) or 0
    return {"open": open_, "hearingsThisWeek": week, "advised": advised}


@router.get("/cases/{case_no}")
async def get_case(case_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    return await case_detail(db, await _case(db, ctx.tenant_id, case_no))


@router.post("/establishments/{licence_no}/show-cause", status_code=201)
async def show_cause(licence_no: str, payload: ShowCauseIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Issues a show-cause notice proposing to suspend or cancel a licence, and registers the hearing. The licence stays in force
    until the Commissioner decides.
    """
    ctx.require("cases.raise")
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == ctx.tenant_id,
                                                         func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper()).with_for_update())
    if est is None:
        raise not_found(f"No trade holds licence {licence_no}.")
    if est.status != "IN_FORCE":
        raise conflict("Only a licence in force can be suspended or cancelled.")
    if await db.scalar(select(TrlCase.case_no).where(TrlCase.establishment_id == est.id, TrlCase.kind == "SHOW_CAUSE",
                                                     TrlCase.status.in_(["OPEN", "RECOMMENDED"]))):
        raise conflict("A show-cause case for this licence is already open.")
    settings = await get_setting(db, ctx.tenant_id, "showCause")
    if payload.reason not in settings.get("reasons", []):
        raise bad_request("Choose why from the list.")
    now = today()
    reply_by = now + datetime.timedelta(days=int(settings.get("replyDays") or 7))
    hearing = now + datetime.timedelta(days=int(settings.get("hearingDays") or 15))
    channel = "SMS_POST" if est.owner_mobile else "POST"
    text = (f"Show-cause notice to {est.owner_name}, {est.name}, licence {est.licence_no}. The licensing section proposes to "
            f"{PROPOSAL_TEXT[payload.proposal]}" + (f" for {settings.get('suspendDays')} days" if payload.proposal == "SUSPEND" else "") +
            f" because: {payload.reason.lower()}. What was found: {payload.found.strip()} Reply in writing by {_day(reply_by)}. "
            f"The hearing before the Commissioner is on {_day(hearing)}. The licence stays in force until then.")
    notice = TrlNotice(tenant_id=ctx.tenant_id, establishment_id=est.id, kind="SHOW_CAUSE", notice_no=await new_notice_no(db, ctx.tenant_id, "SHOW_CAUSE"),
                       issued_on=now, channel=channel, reply_by=reply_by, text=text, created_by=ctx.username)
    db.add(notice)
    await db.flush()
    case = TrlCase(tenant_id=ctx.tenant_id, case_no=await new_case_no(db, ctx.tenant_id), kind="SHOW_CAUSE", establishment_id=est.id, notice_id=notice.id,
                   status="OPEN", reason=payload.reason, proposal=payload.proposal, found=payload.found.strip(), filed_on=now, reply_by=reply_by,
                   hearing_on=hearing, filed_by=ctx.username, notes_json="[]")
    db.add(case)
    audit(db, ctx, "SHOW_CAUSE", "establishment", est.id, None, {"caseNo": case.case_no, "proposal": payload.proposal})
    await db.commit()
    return {"case": await case_detail(db, case),
            "message": f"Show-cause notice {notice.notice_no} issued to {est.owner_name} by {channel_text(channel)}. The hearing on {_day(hearing)} "
                       f"is case {case.case_no}. The licence stays in force until then."}


@router.post("/cases/{case_no}/notes", status_code=201)
async def case_note(case_no: str, payload: CaseNoteIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """A note on the case: the trader's reply as received, what was said at the hearing."""
    if not (ctx.can("cases.raise") or ctx.can("cases.decide")):
        ctx.require("cases.raise")
    c = await _case(db, ctx.tenant_id, case_no, lock=True)
    if c.status == "DECIDED":
        raise conflict("This case is decided.")
    await _note(db, c, ctx.username, "Commissioner" if ctx.can("cases.decide") and not ctx.can("cases.raise") else "Licensing officer", payload.text)
    await db.commit()
    return await case_detail(db, c)


@router.post("/cases/{case_no}/recommend")
async def recommend(case_no: str, payload: RecommendIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The licensing officer's advice on a petition: keep the late fee, reduce it to a percentage, or waive it."""
    ctx.require("cases.raise")
    c = await _case(db, ctx.tenant_id, case_no, lock=True)
    if c.kind != "REVISION":
        raise bad_request("Advice is given on revision petitions; a show-cause goes straight to the hearing.")
    if c.status == "DECIDED":
        raise conflict("This case is decided.")
    percent = _percent(payload.recommendation, payload.percent, c)
    c.recommendation, c.recommended_percent, c.recommended_by, c.status = payload.recommendation, percent, ctx.username, "RECOMMENDED"
    await _note(db, c, ctx.username, "Licensing officer", f"Advice: {_advice(payload.recommendation, percent)}. {payload.note.strip()}")
    audit(db, ctx, "RECOMMEND", "case", c.id, None, {"recommendation": payload.recommendation, "percent": percent})
    await db.commit()
    return {"case": await case_detail(db, c), "message": f"Your advice on {c.case_no} has gone to the Commissioner."}


def _percent(choice: str, percent: Optional[int], c: TrlCase) -> Optional[int]:
    if choice == "WAIVE":
        return 0
    if choice == "REDUCE":
        if percent is None:
            raise bad_request("Give the late fee to reduce it to, as a percentage of the fee.")
        return percent
    return None


def _advice(choice: str, percent: Optional[int]) -> str:
    return {"KEEP": "keep the late fee", "WAIVE": "waive the late fee", "REDUCE": f"reduce the late fee to {percent}%"}[choice]


@router.post("/cases/{case_no}/decide")
async def decide(case_no: str, payload: CaseDecisionIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    The Commissioner's decision after the hearing. A show-cause is dropped, or the licence is suspended or cancelled. A petition
    keeps, reduces or waives the late fee; what is given back is a refund Finance pays.
    """
    ctx.require("cases.decide")
    c = await _case(db, ctx.tenant_id, case_no, lock=True)
    if c.status == "DECIDED":
        raise conflict("This case is already decided.")
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.id == c.establishment_id).with_for_update())
    now = today()
    if c.kind == "SHOW_CAUSE":
        if payload.decision not in ("DROP", "SUSPEND", "CANCEL"):
            raise bad_request("A show-cause is dropped, or the licence is suspended or cancelled.")
        if payload.decision == "SUSPEND":
            days = int((await get_setting(db, ctx.tenant_id, "showCause")).get("suspendDays") or 30)
            c.suspend_until = now + datetime.timedelta(days=days)
            est.status = "SUSPENDED"
            message = f"Licence {est.licence_no} is suspended to {_day(c.suspend_until)}."
        elif payload.decision == "CANCEL":
            est.status, est.closed_on = "CANCELLED", now
            from .field import cancel_visits
            await cancel_visits(db, est.id)
            message = f"Licence {est.licence_no} is cancelled from today."
        else:
            message = f"The show-cause is dropped. Licence {est.licence_no} continues."
    else:
        if payload.decision not in ("KEEP", "REDUCE", "WAIVE"):
            raise bad_request("A petition keeps, reduces or waives the late fee.")
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == c.year).with_for_update())
        if row is None:
            raise conflict("The licence year of this petition is no longer on record.")
        if payload.decision == "KEEP":
            message = f"The late fee of {_rs(row.late_fee)} is kept."
            c.refund = Decimal("0")
        else:
            percent = _percent(payload.decision, payload.percent, c)
            if percent >= row.late_percent:
                raise bad_request(f"The late fee is {row.late_percent}% now; a reduction must be below that.")
            new_late = rupees(Decimal(str(row.fee)) * percent / 100)
            refund = rupees(row.late_fee) - new_late
            await _refund(db, ctx, est, row, refund, c)
            row.late_percent, row.late_fee, row.paid = percent, new_late, Decimal(str(row.paid)) - refund
            c.refund, c.decided_percent = refund, percent
            message = (f"The late fee is {'waived' if percent == 0 else f'reduced to {percent}%'}. {_rs(refund)} is refunded to {est.owner_name}; "
                       f"Finance pays it as a refund payable.")
    c.decision, c.decided_by, c.decided_on, c.status = payload.decision, ctx.username, now, "DECIDED"
    await _note(db, c, ctx.username, "Commissioner", f"{DECISION_TEXT[payload.decision]}. {payload.note.strip()}")
    audit(db, ctx, "DECIDE", "case", c.id, None, {"decision": payload.decision, "refund": float(c.refund or 0)})
    if payload.decision == "CANCEL":
        from .ahead import refund_ahead
        message += await refund_ahead(db, est, ctx.username, c.case_no)
    if payload.decision in ("SUSPEND", "CANCEL"):
        await publish(db, est, ctx.username, "SUSPENDED" if payload.decision == "SUSPEND" else "CANCELLED")
    await db.commit()
    return {"case": await case_detail(db, c), "message": message}


async def _refund(db: AsyncSession, ctx: TrlContext, est: TrlEstablishment, row: TrlLicenceYear, amount: Decimal, c: TrlCase) -> None:
    """
    The part of a late fee given back: waived (it was owed, and paid), held for the trader, then made a refund payable that
    Finance pays out, the same three steps Water uses for an excess payment.
    """
    if amount <= 0:
        return
    now = today()
    common = dict(tenant_id=ctx.tenant_id, establishment_id=est.id, ward_id=est.ward_id, entry_date=now, created_by=ctx.username, reference_no=c.case_no)
    late_head = await account_head(db, ctx.tenant_id, "LATE_FEE")
    db.add(TrlLedger(**common, txn_type="WAIVER", component="LATE_FEE", bucket="PENALTY", account_head=await account_head(db, ctx.tenant_id, "WAIVER"),
                     amount=-amount, narration=f"Late fee for {year_label(row.year)} reduced on petition {c.case_no}, {est.name}"))
    db.add(TrlLedger(**common, txn_type="TRANSFER", component="LATE_FEE", bucket="PENALTY", account_head=late_head, amount=amount,
                     narration=f"Late fee paid and now given back, {est.licence_no}"))
    db.add(TrlLedger(**common, txn_type="TRANSFER", component="ADVANCE", bucket="ADVANCE", account_head=await account_head(db, ctx.tenant_id, "ADVANCE"),
                     amount=-amount, narration=f"Held for refund to {est.owner_name}, {est.licence_no}"))
    db.add(TrlLedger(**common, txn_type="REFUND", component="REFUND", bucket="ADVANCE", account_head=await account_head(db, ctx.tenant_id, "REFUND"),
                     amount=amount, narration=f"Refund to {est.owner_name} on petition {c.case_no}, {est.licence_no}"))


@router.post("/cases/{case_no}/lift")
async def lift_suspension(case_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Ends a suspension once its last day has passed; the licence is in force again to the end of its year."""
    ctx.require("cases.raise")
    c = await _case(db, ctx.tenant_id, case_no, lock=True)
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.id == c.establishment_id).with_for_update())
    if c.decision != "SUSPEND" or est.status != "SUSPENDED":
        raise conflict("This licence is not suspended.")
    if c.suspend_until and today() <= c.suspend_until:
        raise conflict(f"The suspension runs to {_day(c.suspend_until)}.")
    est.status = "IN_FORCE"
    await _note(db, c, ctx.username, "Licensing officer", "Suspension ended; the licence is in force again.")
    audit(db, ctx, "LIFT", "establishment", est.id, None, {"caseNo": c.case_no})
    await publish(db, est, ctx.username, "RESTORED")
    await db.commit()
    return {"case": await case_detail(db, c), "message": f"Licence {est.licence_no} is in force again."}
