"""
Disputes on a property's tax (SRS PTX-FR-026, 027): objections, revision petitions, appeals and court cases in one list, each with the
amount it holds out of recovery, hearing dates, stay orders and the outcome. A disputed amount stays payable but is not chased; a
stay stops recovery on the property until it ends. Kept here until Legal Case Management is built.
"""
import datetime
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import money, period_share
from app.db.ptx_dispute_models import PtxDispute
from app.db.ptx_models import PtxApplication, PtxAssessment, PtxDemand, PtxProperty, PtxTimeline, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx_disputes import CourtCaseCreate, DisputeClose, DisputeEvent
from .assess import effective_period_start
from .common import (
    PtxAPIRoute, PtxContext, audit, bad_request, balances, bulk_balances, dues_total, get_setting, load_property, new_doc_no, not_found, notify, page,
    paginate, ptx_context, timeline, today, ward_maps,
)
from .revise import actor_name, apply_order, day, owner_names, tell_owners

router = APIRouter(route_class=PtxAPIRoute)

KIND = {"OBJECTION": "Objection", "REVISION_PETITION": "Revision petition", "APPEAL": "Appeal", "COURT_CASE": "Court case"}
AUTHORITY = {"OBJECTION": "Revenue Officer", "REVISION_PETITION": "Municipal Commissioner", "APPEAL": "Appellate authority"}


def stay_active(d: PtxDispute) -> bool:
    return bool(d.status == "OPEN" and d.stay_order_no and d.stay_lifted_on is None and (d.stay_until is None or d.stay_until >= today()))


# ------------------------------------------------------------------------------------------------
# What is held out of recovery (used by reminders, notices, ageing and recovery)
# ------------------------------------------------------------------------------------------------

async def holds(db: AsyncSession, tenant_id: str, property_ids: Optional[Iterable[str]] = None) -> Dict[str, Dict]:
    """property id -> {"amount": held, "stay": dispute with an active stay or None}, for properties with an open dispute."""
    stmt = select(PtxDispute).where(PtxDispute.tenant_id == tenant_id, PtxDispute.status == "OPEN")
    if property_ids is not None:
        stmt = stmt.where(PtxDispute.property_id.in_(list(property_ids) or ["__none__"]))
    out: Dict[str, Dict] = {}
    for d in (await db.execute(stmt)).scalars().all():
        h = out.setdefault(d.property_id, {"amount": Decimal("0.00"), "stay": None, "disputes": []})
        h["amount"] = money(h["amount"] + money(d.held_amount))
        h["disputes"].append(d.dispute_no)
        if stay_active(d):
            h["stay"] = d
    return out


def recoverable(due: Decimal, hold: Optional[Dict]) -> Decimal:
    """What may be chased now: the dues less what is in dispute, or nothing under a stay."""
    if hold is None:
        return max(due, Decimal("0.00"))
    if hold["stay"] is not None:
        return Decimal("0.00")
    return max(money(due - hold["amount"]), Decimal("0.00"))


async def disputed_amount(db: AsyncSession, prop: PtxProperty, app: PtxApplication) -> Decimal:
    """The part of the bills raised so far that comes from the assessment being questioned, never more than is still due."""
    a = await db.scalar(select(PtxAssessment).where(PtxAssessment.application_id == app.id, PtxAssessment.property_id == prop.id,
                                                    PtxAssessment.status == "FINAL").order_by(PtxAssessment.created_at.desc()).limit(1))
    if a is None:
        return Decimal("0.00")
    before = await db.scalar(select(PtxAssessment).where(PtxAssessment.property_id == prop.id, PtxAssessment.created_at < a.created_at,
                                                         PtxAssessment.status.in_(["SUPERSEDED", "REPLACED"]),
                                                         or_(PtxAssessment.application_id.is_(None), PtxAssessment.application_id != app.id))
                             .order_by(PtxAssessment.created_at.desc()).limit(1))
    more = money(a.annual_tax) - (money(before.annual_tax) if before else Decimal("0"))
    if more <= 0:
        return Decimal("0.00")
    periods = (await db.execute(select(PtxDemand.period).where(PtxDemand.property_id == prop.id, PtxDemand.period_from >= a.effective_from))).scalars().all()
    held = sum((period_share(more, p) for p in periods), Decimal("0"))
    return money(min(held, max(dues_total(await balances(db, prop.tenant_id, prop.id)), Decimal("0"))))


# ------------------------------------------------------------------------------------------------
# Opened and closed with the objection or petition itself
# ------------------------------------------------------------------------------------------------

async def open_dispute(db: AsyncSession, actor, prop: PtxProperty, kind: str, ref_id: str, ref_no: str, subject: str,
                       app: Optional[PtxApplication] = None, held: Decimal = Decimal("0"), held_note: Optional[str] = None) -> PtxDispute:
    d = PtxDispute(tenant_id=prop.tenant_id, dispute_no=await new_doc_no(db, prop.tenant_id, "PDS", "dispute"), kind=kind, property_id=prop.id,
                   ward_id=prop.ward_id, ref_id=ref_id, ref_no=ref_no, application_id=app.id if app else None, subject=subject.strip(),
                   authority=AUTHORITY[kind], held_amount=money(held), held_note=held_note, opened_by=actor_name(actor))
    db.add(d)
    await db.flush()
    timeline(db, prop.tenant_id, "dispute", d.id, "OPENED", f"{KIND[kind]} {ref_no}", actor=actor_name(actor))
    return d


async def close_dispute_for(db: AsyncSession, tenant_id: str, kind: str, ref_id: str, outcome: str, actor, note: Optional[str], order_no: Optional[str] = None) -> None:
    for d in (await db.execute(select(PtxDispute).where(PtxDispute.tenant_id == tenant_id, PtxDispute.kind == kind, PtxDispute.ref_id == ref_id,
                                                        PtxDispute.status == "OPEN"))).scalars().all():
        _close(db, d, outcome, actor, note, order_no)


def _close(db: AsyncSession, d: PtxDispute, outcome: str, actor, note: Optional[str], order_no: Optional[str]) -> None:
    d.status, d.outcome, d.closed_by, d.closed_at, d.order_note, d.order_no = "CLOSED", outcome, actor_name(actor), utcnow(), note, order_no
    timeline(db, d.tenant_id, "dispute", d.id, f"CLOSED_{outcome}", note, actor=actor_name(actor))


# ------------------------------------------------------------------------------------------------
# Reading
# ------------------------------------------------------------------------------------------------

def dispute_dict(d: PtxDispute, upin: Optional[str], address: Optional[str], ward: Optional[Dict], application_no: Optional[str] = None) -> Dict:
    return {"disputeNo": d.dispute_no, "kind": d.kind, "kindName": KIND[d.kind], "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"),
            "refNo": d.ref_no, "applicationNo": application_no, "subject": d.subject, "authority": d.authority, "externalNo": d.external_no,
            "heldAmount": float(d.held_amount), "heldNote": d.held_note, "stayActive": stay_active(d), "stayOrderNo": d.stay_order_no, "stayFrom": d.stay_from,
            "stayUntil": d.stay_until, "stayLiftedOn": d.stay_lifted_on, "nextHearingOn": d.next_hearing_on, "status": d.status, "outcome": d.outcome,
            "orderNo": d.order_no, "orderNote": d.order_note, "openedBy": d.opened_by, "openedAt": d.opened_at, "closedBy": d.closed_by, "closedAt": d.closed_at}


async def load_dispute(db: AsyncSession, ctx: PtxContext, dispute_no: str, for_update: bool = False) -> PtxDispute:
    stmt = select(PtxDispute).where(PtxDispute.tenant_id == ctx.tenant_id, PtxDispute.dispute_no == dispute_no)
    d = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if d is None:
        raise not_found(f"Dispute {dispute_no} not found.")
    ctx.ensure_scope(d.ward_id)
    return d


async def _detail(db: AsyncSession, ctx: PtxContext, d: PtxDispute) -> Dict:
    prop = await db.get(PtxProperty, d.property_id)
    app = await db.get(PtxApplication, d.application_id) if d.application_id else None
    wards, _ = await ward_maps(db, ctx.tenant_id)
    events = (await db.execute(select(PtxTimeline).where(PtxTimeline.tenant_id == ctx.tenant_id, PtxTimeline.entity_type == "dispute",
                                                         PtxTimeline.entity_id == d.id).order_by(PtxTimeline.at))).scalars().all()
    due = dues_total(await balances(db, ctx.tenant_id, prop.id))
    hold = (await holds(db, ctx.tenant_id, [prop.id])).get(prop.id)
    return {**dispute_dict(d, prop.upin, prop.address, wards.get(d.ward_id), app.application_no if app else None),
            "ownerNames": await owner_names(db, prop.id), "totalDue": float(max(due, Decimal("0"))), "recoverable": float(recoverable(due, hold)),
            "canManage": d.status == "OPEN" and ctx.can("dispute.manage"), "effectiveFrom": app.effective_from if app else None,
            "timeline": [{"action": e.action, "remark": e.remark, "actor": e.actor, "at": e.at} for e in events]}


@router.get("/disputes")
async def list_disputes(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                        ward_id: Optional[str] = Query(None, alias="wardId"), stayed: bool = Query(False),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """Open disputes first, the nearest hearing on top."""
    ctx.require("case.view")
    stmt = select(PtxDispute, PtxProperty.upin, PtxProperty.address, PtxApplication.application_no).join(PtxProperty, PtxProperty.id == PtxDispute.property_id).outerjoin(
        PtxApplication, PtxApplication.id == PtxDispute.application_id).where(PtxDispute.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxDispute.ward_id))
    if status:
        stmt = stmt.where(PtxDispute.status == status.upper())
    if kind:
        stmt = stmt.where(PtxDispute.kind == kind.upper())
    if ward_id:
        stmt = stmt.where(PtxDispute.ward_id == ward_id)
    if stayed:
        stmt = stmt.where(PtxDispute.status == "OPEN", PtxDispute.stay_order_no.isnot(None), PtxDispute.stay_lifted_on.is_(None),
                          or_(PtxDispute.stay_until.is_(None), PtxDispute.stay_until >= today()))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxDispute.dispute_no.ilike(like), PtxDispute.ref_no.ilike(like), PtxDispute.external_no.ilike(like),
                              PtxDispute.authority.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxDispute.status.desc(), PtxDispute.next_hearing_on.is_(None), PtxDispute.next_hearing_on,
                                                   PtxDispute.opened_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([dispute_dict(d, upin, address, wards.get(d.ward_id), no) for d, upin, address, no in rows], total, skip, limit)


@router.get("/disputes/summary")
async def dispute_summary(ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    rows = (await db.execute(select(PtxDispute).where(PtxDispute.tenant_id == ctx.tenant_id, PtxDispute.status == "OPEN",
                                                      ctx.ward_filter(PtxDispute.ward_id)))).scalars().all()
    soon = today() + datetime.timedelta(days=14)
    # the same rule as the arrears page: a stay holds everything owed, a dispute only its own amount
    ids = sorted({d.property_id for d in rows})
    hold, dues = await holds(db, ctx.tenant_id, ids), await bulk_balances(db, ctx.tenant_id, ids)
    due = {i: max(dues_total(dues[i]), Decimal("0")) for i in ids}
    return {"open": len(rows), "courtCases": sum(1 for d in rows if d.kind == "COURT_CASE"), "held": float(sum((due[i] - recoverable(due[i], hold.get(i)) for i in ids), Decimal("0"))),
            "stays": sum(1 for d in rows if stay_active(d)), "hearingsSoon": sum(1 for d in rows if d.next_hearing_on and today() <= d.next_hearing_on <= soon)}


@router.get("/disputes/{dispute_no}")
async def get_dispute(dispute_no: str, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    return await _detail(db, ctx, await load_dispute(db, ctx, dispute_no))


# ------------------------------------------------------------------------------------------------
# Court cases, and what happens in any dispute
# ------------------------------------------------------------------------------------------------

@router.post("/disputes", status_code=201)
async def record_court_case(payload: CourtCaseCreate, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """A case filed in a court or tribunal. Objections, petitions and appeals open their own dispute when they are filed."""
    ctx.require("dispute.manage")
    prop = await load_property(db, ctx, upin=payload.upin)
    ctx.ensure_scope(prop.ward_id)
    number = payload.external_no.strip()
    if await db.scalar(select(PtxDispute.id).where(PtxDispute.tenant_id == ctx.tenant_id, PtxDispute.property_id == prop.id,
                                                   func.lower(PtxDispute.external_no) == number.lower(), PtxDispute.status == "OPEN")):
        raise bad_request(f"Case {number} is already recorded for this property.")
    app = None
    if payload.application_no:
        app = await db.scalar(select(PtxApplication).where(PtxApplication.tenant_id == ctx.tenant_id, PtxApplication.application_no == payload.application_no,
                                                           PtxApplication.property_id == prop.id))
        if app is None:
            raise bad_request("That application does not belong to this property.")
    _check_hold(payload.held_amount, dues_total(await balances(db, ctx.tenant_id, prop.id)))
    d = PtxDispute(tenant_id=ctx.tenant_id, dispute_no=await new_doc_no(db, ctx.tenant_id, "PDS", "dispute"), kind="COURT_CASE", property_id=prop.id,
                   ward_id=prop.ward_id, ref_no=number, external_no=number, authority=payload.authority.strip(), subject=payload.subject.strip(),
                   application_id=app.id if app else None, held_amount=money(payload.held_amount), next_hearing_on=payload.next_hearing_on, opened_by=ctx.username)
    db.add(d)
    await db.flush()
    timeline(db, ctx, "dispute", d.id, "OPENED", f"{d.authority}, case {number}")
    audit(db, ctx, "DISPUTE_OPENED", "dispute", d.id, None, {"disputeNo": d.dispute_no, "upin": prop.upin, "case": number, "held": float(d.held_amount)})
    await db.commit()
    return await _detail(db, ctx, d)


def _check_hold(amount: Decimal, due: Decimal) -> None:
    due = max(due, Decimal("0"))
    if money(amount) > due:
        raise bad_request(f"Only Rs {due} is due on this property, so no more than that can be held.")


@router.post("/disputes/{dispute_no}/events")
async def dispute_event(dispute_no: str, payload: DisputeEvent, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """A hearing date, a stay granted or lifted, an interim order, or a new disputed amount."""
    ctx.require("dispute.manage")
    d = await load_dispute(db, ctx, dispute_no, for_update=True)
    if d.status != "OPEN":
        raise bad_request("This dispute is closed.")
    prop = await db.get(PtxProperty, d.property_id)
    note = payload.note.strip()
    if payload.kind == "HEARING":
        d.next_hearing_on = payload.on
        text = f"{day(payload.on)}. {note}"
    elif payload.kind == "STAY":
        start = payload.on or today()
        if payload.until and payload.until < start:
            raise bad_request("The stay cannot end before it starts.")
        d.stay_order_no, d.stay_from, d.stay_until, d.stay_lifted_on = payload.order_no.strip(), start, payload.until, None
        text = f"Order {d.stay_order_no}, {'until ' + day(payload.until) if payload.until else 'until further orders'}. {note}"
    elif payload.kind == "STAY_LIFTED":
        if not stay_active(d):
            raise bad_request("There is no stay in force on this dispute.")
        d.stay_lifted_on = payload.on or today()
        text = f"From {day(d.stay_lifted_on)}. {note}"
    elif payload.kind == "HOLD":
        _check_hold(payload.amount, dues_total(await balances(db, ctx.tenant_id, prop.id)))
        text = f"Rs {money(d.held_amount)} to Rs {money(payload.amount)}. {note}"
        d.held_amount, d.held_note = money(payload.amount), note
    else:
        text = f"Order {payload.order_no.strip()}. {note}"
    timeline(db, ctx, "dispute", d.id, payload.kind, text)
    audit(db, ctx, f"DISPUTE_{payload.kind}", "dispute", d.id, None, {"disputeNo": d.dispute_no, "text": text})
    await db.commit()
    return await _detail(db, ctx, d)


@router.post("/disputes/{dispute_no}/close")
async def close_court_case(dispute_no: str, payload: DisputeClose, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The final order or settlement of a court case. If it changes the assessment, the tax is worked out again and bills are revised."""
    ctx.require("dispute.manage")
    d = await load_dispute(db, ctx, dispute_no, for_update=True)
    if d.status != "OPEN":
        raise bad_request("This dispute is closed.")
    if d.kind != "COURT_CASE":
        raise bad_request(f"This closes by itself when the {KIND[d.kind].lower()} is decided.")
    if payload.outcome != "WITHDRAWN" and not (payload.order_no or "").strip():
        raise bad_request("Give the number of the order or settlement.")
    prop = await db.get(PtxProperty, d.property_id)
    result: Dict = {}
    if payload.property or payload.floors:
        if payload.outcome not in ("ALLOWED", "PARTLY_ALLOWED", "SETTLED"):
            raise bad_request("The assessment changes only when the case is allowed or settled.")
        app = await db.get(PtxApplication, d.application_id) if d.application_id else None
        start = app.effective_from if app else (await effective_period_start(db, ctx.tenant_id, payload.effective_from) if payload.effective_from else None)
        if start is None:
            raise bad_request("Give the date from which the corrected details apply.")
        a = await apply_order(db, ctx, prop, start, "COURT_ORDER", f"Order {payload.order_no.strip()} in {d.external_no}", payload, app.id if app else None)
        result = {"assessmentNo": a.assessment_no, "annualTax": float(a.annual_tax), "effectiveFrom": start}
    _close(db, d, payload.outcome, ctx, payload.note.strip(), (payload.order_no or "").strip() or None)
    audit(db, ctx, "DISPUTE_CLOSED", "dispute", d.id, {"status": "OPEN"}, {"disputeNo": d.dispute_no, "outcome": payload.outcome, **result})
    await tell_owners(db, prop, "DISPUTE_CLOSED", f"dispute-closed:{d.id}", d.dispute_no,
                      f"case {d.external_no} on {prop.upin} is closed." + (f" The yearly tax is now Rs {result['annualTax']}." if result else ""),
                      f"{prop.upin} పై కేసు {d.external_no} ముగిసింది." + (f" వార్షిక పన్ను రూ. {result['annualTax']}." if result else ""))
    await db.commit()
    return {**await _detail(db, ctx, d), "result": result or None}


async def run_dispute_reminders(db: AsyncSession, tenant_id: str) -> int:
    """Staff are reminded three days before a hearing, and a week before a stay ends."""
    sent = 0
    for d in (await db.execute(select(PtxDispute).where(PtxDispute.tenant_id == tenant_id, PtxDispute.status == "OPEN"))).scalars().all():
        due: List = []
        if d.next_hearing_on and 0 <= (d.next_hearing_on - today()).days <= 3:
            due.append((f"dispute-hearing:{d.id}:{d.next_hearing_on}", f"hearing in {d.ref_no} before {d.authority} on {day(d.next_hearing_on)}"))
        if stay_active(d) and d.stay_until and 0 <= (d.stay_until - today()).days <= 7:
            due.append((f"dispute-stay:{d.id}:{d.stay_until}", f"the stay in {d.ref_no} ends on {day(d.stay_until)}"))
        for key, text in due:
            if await notify(db, tenant_id, recipient=(await get_setting(db, tenant_id, "escalation"))[0], channel="EMAIL", template="DISPUTE_REMINDER",
                            property_id=d.property_id, ref_no=d.dispute_no, dedupe_key=key, message_en=f"Reminder: {text}.", message_te=f"గుర్తు: {d.dispute_no}. {text}."):
                sent += 1
    return sent
