"""
Show-cause notices and hearings (SRS PTX-FR-008, 013, 014, 027). Nothing is charged for an under-declared self-assessment, an earlier
year or a setback, and no warrant, attachment or sealing goes ahead, until the owner has been given a notice, time to answer and a
hearing, and somebody other than the sender has decided. Steps: draft, sent and served, reply, hearing, decision.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import document_code, money
from app.db.ptx_dispute_models import PtxShowCause
from app.db.ptx_models import PtxApplication, PtxNotice, PtxProperty, PtxRecoveryCase, PtxTimeline, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx import ReasonIn
from app.schemas.ptx_disputes import HearingRecord, HearingSet, ShowCauseCreate, ShowCauseDecision, ShowCauseIssue, ShowCauseReply
from .assess import effective_period_start
from .common import (
    BUSINESS_UTC_OFFSET, PtxAPIRoute, PtxContext, audit, bad_request, conflict, dumps, get_setting, load_property, loads, local_date,
    new_doc_no, not_found, notify, page, paginate, post_ledger, ptx_context, timeline, to_utc_naive, today, ward_maps,
)
from .revise import actor_name, assessment_in_force, day, owner_names, reassess_now, revision_estimate, sheet_line, sheet_of, tell_owners

router = APIRouter(route_class=PtxAPIRoute)

PURPOSE = {
    "UNDER_DECLARATION": ("Under-declared self-assessment", "స్వీయ మదింపులో తక్కువ ప్రకటన"),
    "BACK_ASSESSMENT": ("Tax for earlier years", "గత సంవత్సరాల పన్ను"),
    "SETBACK_PENALTY": ("Setback shortfall", "సెట్‌బ్యాక్ లోటు"),
    "RAINWATER_PENALTY": ("No rainwater harvesting", "వర్షపు నీటి సేకరణ లేదు"),
    "RECOVERY": ("Before recovery action", "వసూలు చర్యకు ముందు"),
}
STAGE_NAME = {"DISTRAINT_WARRANT": "a distraint warrant (movable property can be taken)", "ATTACHMENT": "attachment of the property",
              "SEALING": "sealing of the premises"}
OUTCOMES = {"UNDER_DECLARATION": ("CONFIRMED", "REDUCED", "DROPPED"), "BACK_ASSESSMENT": ("CONFIRMED", "REDUCED", "DROPPED"),
            "SETBACK_PENALTY": ("CONFIRMED", "DROPPED"), "RAINWATER_PENALTY": ("CONFIRMED", "DROPPED"), "RECOVERY": ("CONFIRMED", "DROPPED")}
OPEN = ("DRAFT", "ISSUED", "REPLIED", "HEARING", "HEARD")
SETBACK_WARNING = "Paying this penalty does not make the building regular. Town Planning can still act on the deviation."


def _now() -> datetime.datetime:
    return utcnow()


def when(utc: datetime.datetime) -> str:
    return (utc + BUSINESS_UTC_OFFSET).strftime("%d-%m-%Y at %I:%M %p")


# ------------------------------------------------------------------------------------------------
# Opening one: by the system when it finds a reason, or by an officer
# ------------------------------------------------------------------------------------------------

async def latest_for(db: AsyncSession, tenant_id: str, purpose: str, ref_id: str, stage: Optional[str] = None) -> Optional[PtxShowCause]:
    stmt = select(PtxShowCause).where(PtxShowCause.tenant_id == tenant_id, PtxShowCause.purpose == purpose, PtxShowCause.ref_id == ref_id,
                                      PtxShowCause.status != "CANCELLED")
    if stage:
        stmt = stmt.where(PtxShowCause.stage == stage)
    return await db.scalar(stmt.order_by(PtxShowCause.created_at.desc()).limit(1))


async def draft(db: AsyncSession, actor, prop: PtxProperty, purpose: str, ref_id: str, ref_no: str, grounds: str, proposed: str,
                amount: Optional[Decimal] = None, facts: Optional[Dict] = None, stage: Optional[str] = None) -> PtxShowCause:
    """A draft for an officer to check and send. One at a time for the same matter."""
    existing = await latest_for(db, prop.tenant_id, purpose, ref_id, stage)
    if existing is not None and existing.status in OPEN:
        return existing
    rule = await get_setting(db, prop.tenant_id, "showCause")
    sc = PtxShowCause(tenant_id=prop.tenant_id, case_no=await new_doc_no(db, prop.tenant_id, "PSC", "showcause"), purpose=purpose, stage=stage,
                      property_id=prop.id, ward_id=prop.ward_id, ref_id=ref_id, ref_no=ref_no, grounds=grounds, proposed_text=proposed,
                      proposed_amount=money(amount) if amount is not None else None, facts_json=dumps(facts or {}),
                      reply_days=int(rule.get("replyDays", 15)), created_by=actor_name(actor))
    db.add(sc)
    await db.flush()
    timeline(db, prop.tenant_id, "showcause", sc.id, "DRAFTED", grounds, actor=actor_name(actor))
    return sc


async def draft_under_declaration(db: AsyncSession, actor, prop: PtxProperty, app: PtxApplication) -> Optional[PtxShowCause]:
    """After a self-assessment is checked on site: a declared tax well below the verified tax needs an explanation (SRS PTX-FR-008)."""
    declared = (loads(app.details_json, {}).get("declared") or {}).get("annualTax")
    if declared is None or app.proposed_annual_tax is None:
        return None
    rule = await get_setting(db, app.tenant_id, "selfAssessment")
    declared, verified = money(declared), money(app.proposed_annual_tax)
    gap = money(verified - declared)
    if gap <= 0 or gap <= verified * Decimal(str(rule.get("tolerancePercent", 10))) / 100:
        return None
    pct = Decimal(str(rule.get("underDeclarationPenaltyPercent", 25)))
    if pct <= 0:
        return None
    penalty = money(gap * pct / 100)
    return await draft(db, actor, prop, "UNDER_DECLARATION", app.id, app.application_no,
                       f"In self-assessment {app.application_no} the yearly tax worked out from your own details was Rs {declared}. "
                       f"After the property was measured it is Rs {verified}, which is Rs {gap} more.",
                       f"A penalty of Rs {penalty} ({pct.normalize():f}% of the Rs {gap} of tax that was not declared).", penalty,
                       {"declaredAnnualTax": float(declared), "verifiedAnnualTax": float(verified), "difference": float(gap), "penaltyPercent": float(pct)})


async def draft_back_assessment(db: AsyncSession, actor, prop: PtxProperty, app: PtxApplication) -> PtxShowCause:
    """Before earlier years are charged: what was found, from when, and about how much (SRS PTX-FR-013)."""
    details = loads(app.details_json, {})
    current = await assessment_in_force(db, prop.id)
    now_tax = money(current.annual_tax) if current else Decimal("0.00")
    more = await revision_estimate(db, prop, app.proposed_annual_tax, app.effective_from)
    return await draft(db, actor, prop, "BACK_ASSESSMENT", app.id, app.application_no,
                       f"{(details.get('reason') or 'The earlier assessment was too low').rstrip('.')}. The yearly tax should have been "
                       f"Rs {money(app.proposed_annual_tax)} instead of Rs {now_tax} from {day(app.effective_from)}.",
                       f"The tax is corrected from {day(app.effective_from)}. About Rs {max(more, Decimal('0'))} more becomes payable for the periods up to now.",
                       max(more, Decimal("0")), {"currentAnnualTax": float(now_tax), "proposedAnnualTax": float(app.proposed_annual_tax),
                                                 "from": app.effective_from, "estimate": float(more)})


async def draft_setback(db: AsyncSession, actor, prop: PtxProperty, sheet: Dict, ref_no: Optional[str] = None) -> Optional[PtxShowCause]:
    """A setback shortfall found at an assessment (SRS PTX-FR-014). Not raised twice for the same measurement."""
    line = sheet_line(sheet, "SETBACK_NOTICE")
    if line is None:
        return None
    earlier = (await db.execute(select(PtxShowCause).where(PtxShowCause.tenant_id == prop.tenant_id, PtxShowCause.property_id == prop.id,
                                                           PtxShowCause.purpose == "SETBACK_PENALTY", PtxShowCause.status != "CANCELLED"))).scalars().all()
    for e in earlier:
        facts = loads(e.facts_json, {})
        if e.status in OPEN or (facts.get("approvedFt"), facts.get("measuredFt")) == (line["approvedFt"], line["measuredFt"]):
            return e
    return await draft(db, actor, prop, "SETBACK_PENALTY", prop.id, ref_no or prop.upin,
                       f"The approved setback is {line['approvedFt']:g} ft, but {line['measuredFt']:g} ft was measured on site: "
                       f"short by {line['shortfallFt']:g} ft.",
                       f"A penalty of {line['percentOfTax']:g}% of the property tax, Rs {line['amount']} a year, until the building is regularised.",
                       Decimal(str(line["amount"])), {k: line[k] for k in ("approvedFt", "measuredFt", "shortfallFt", "percentOfTax", "amount")})


async def draft_rainwater(db: AsyncSession, actor, prop: PtxProperty, why: str) -> Optional[PtxShowCause]:
    """A rainwater structure is required and there is no certificate (SRS PTX-FR-037)."""
    pct = Decimal(str((await get_setting(db, prop.tenant_id, "rainwater")).get("penaltyPercent", 0)))
    current = await assessment_in_force(db, prop.id)
    parts = loads(current.components_json, {}) if current else {}
    tax = Decimal(str(parts.get("PROPERTY_TAX", parts.get("VACANT_LAND_TAX", 0))))
    if pct <= 0 or tax <= 0:
        return None
    return await draft(db, actor, prop, "RAINWATER_PENALTY", prop.id, prop.upin,
                       f"A rainwater harvesting structure is required on this property and no certificate has been received. {why.strip().rstrip('.')}.",
                       f"A penalty of {pct.normalize():f}% of the property tax, about Rs {money(tax * pct / 100)} a year, until a certificate is received.",
                       money(tax * pct / 100), {"percentOfTax": float(pct)})


# ------------------------------------------------------------------------------------------------
# Reading
# ------------------------------------------------------------------------------------------------

def reply_until(sc: PtxShowCause, notice: Optional[PtxNotice]) -> Optional[datetime.date]:
    """The days to answer run from the day the notice was served."""
    if notice is None or notice.service_status != "SERVED" or notice.served_at is None:
        return None
    return local_date(notice.served_at) + datetime.timedelta(days=sc.reply_days)


def _state(sc: PtxShowCause, notice: Optional[PtxNotice]) -> Tuple[str, List[str]]:
    """What happens next in plain words, and what can be done now."""
    until = reply_until(sc, notice)
    replied = sc.replied_at is not None
    if sc.status == "DRAFT":
        return "Check the reasons, then send the notice.", ["ISSUE", "CANCEL"]
    if sc.status == "CANCELLED":
        return "Cancelled.", []
    if sc.status == "DECIDED":
        return {"CONFIRMED": "Decided: confirmed.", "REDUCED": "Decided: reduced.", "DROPPED": "Decided: dropped."}[sc.outcome], []
    if not replied and notice is not None and notice.service_status == "NOT_SERVED":
        return f"The notice could not be served: {notice.not_served_reason}. Send it again.", ["ISSUE", "REPLY", "CANCEL"]
    if not replied and until is None:
        return "Waiting for the notice to be served.", ["REPLY", "CANCEL"]
    if sc.status in ("ISSUED", "REPLIED"):
        if replied:
            return "The owner has replied. Fix a hearing.", ["SET_HEARING", "CANCEL"]
        if today() <= until:
            return f"The owner can reply until {day(until)}. A hearing can be fixed now.", ["REPLY", "SET_HEARING", "CANCEL"]
        return f"No reply came by {day(until)}. Fix a hearing.", ["REPLY", "SET_HEARING", "CANCEL"]
    more = [] if replied else ["REPLY"]
    if sc.status == "HEARING":
        if _now() < sc.hearing_at:
            return f"Hearing on {when(sc.hearing_at)}, {sc.hearing_place}.", more + ["SET_HEARING", "CANCEL"]
        return "The hearing time has passed. Record what happened.", more + ["RECORD_HEARING", "SET_HEARING", "CANCEL"]
    if replied or (until is not None and today() > until):
        return f"Ready for a decision, by someone other than {sc.issued_by}.", more + ["DECIDE", "CANCEL"]
    return f"The decision can be given after {day(until)}, when the time to reply ends.", more + ["CANCEL"]


ACTION_PERMISSION = {"ISSUE": "showcause.manage", "CANCEL": "showcause.manage", "SET_HEARING": "showcause.manage", "RECORD_HEARING": "showcause.manage",
                     "REPLY": "case.create", "DECIDE": "showcause.decide"}


def show_cause_dict(sc: PtxShowCause, notice: Optional[PtxNotice], upin: Optional[str], address: Optional[str], ward: Optional[Dict],
                    ctx: Optional[PtxContext] = None, public: bool = False) -> Dict:
    text, actions = _state(sc, notice)
    if public:
        actions = [a for a in actions if a == "REPLY"]
    elif ctx is not None:
        actions = [a for a in actions if ctx.can(ACTION_PERMISSION[a]) and not (a == "DECIDE" and sc.issued_by == ctx.username)]
    out = {"caseNo": sc.case_no, "purpose": sc.purpose, "purposeName": PURPOSE[sc.purpose][0], "purposeNameTe": PURPOSE[sc.purpose][1], "stage": sc.stage,
           "upin": upin, "address": address, "wardNumber": (ward or {}).get("wardNumber"), "wardName": (ward or {}).get("wardName"),
           "refNo": sc.ref_no, "grounds": sc.grounds, "proposed": sc.proposed_text,
           "proposedAmount": float(sc.proposed_amount) if sc.proposed_amount is not None else None, "facts": loads(sc.facts_json, {}),
           "status": sc.status, "statusText": text, "actions": actions, "replyDays": sc.reply_days,
           "noticeNo": notice.notice_no if notice else None, "issuedAt": sc.issued_at,
           "serviceStatus": notice.service_status if notice else None, "servedAt": notice.served_at if notice else None,
           "notServedReason": notice.not_served_reason if notice else None, "replyUntil": reply_until(sc, notice),
           "replyText": sc.reply_text, "replyDocuments": loads(sc.reply_documents_json, []), "repliedAt": sc.replied_at,
           "hearingAt": sc.hearing_at, "hearingPlace": sc.hearing_place, "attended": sc.attended, "heardAt": sc.heard_at,
           "outcome": sc.outcome, "orderNo": sc.order_no, "orderText": sc.order_text,
           "finalAmount": float(sc.final_amount) if sc.final_amount is not None else None, "decidedAt": sc.decided_at,
           "appliesFrom": sc.applies_from, "endedOn": sc.ended_on, "warning": SETBACK_WARNING if sc.purpose == "SETBACK_PENALTY" else None,
           "outcomes": list(OUTCOMES[sc.purpose]), "createdAt": sc.created_at}
    if not public:
        out.update({"issuedBy": sc.issued_by, "repliedBy": sc.replied_by, "hearingNote": sc.hearing_note, "decidedBy": sc.decided_by, "createdBy": sc.created_by})
    return out


async def notice_of(db: AsyncSession, sc: PtxShowCause) -> Optional[PtxNotice]:
    return await db.get(PtxNotice, sc.notice_id) if sc.notice_id else None


async def load_show_cause(db: AsyncSession, ctx: PtxContext, case_no: str, for_update: bool = False) -> PtxShowCause:
    stmt = select(PtxShowCause).where(PtxShowCause.tenant_id == ctx.tenant_id, PtxShowCause.case_no == case_no)
    sc = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if sc is None:
        raise not_found(f"Show-cause notice {case_no} not found.")
    return sc


async def _detail(db: AsyncSession, ctx: PtxContext, sc: PtxShowCause) -> Dict:
    prop = await db.get(PtxProperty, sc.property_id)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    data = show_cause_dict(sc, await notice_of(db, sc), prop.upin, prop.address, wards.get(sc.ward_id), ctx)
    events = (await db.execute(select(PtxTimeline).where(PtxTimeline.tenant_id == ctx.tenant_id, PtxTimeline.entity_type == "showcause",
                                                         PtxTimeline.entity_id == sc.id).order_by(PtxTimeline.at))).scalars().all()
    return {**data, "ownerNames": await owner_names(db, prop.id),
            "timeline": [{"action": e.action, "remark": e.remark, "actor": e.actor, "at": e.at} for e in events]}


@router.get("/show-causes")
async def list_show_causes(search: Optional[str] = Query(None), status: Optional[str] = Query(None), purpose: Optional[str] = Query(None),
                           ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                           ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """Notices by step. status=OPEN lists everything not yet decided."""
    ctx.require("case.view")
    stmt = select(PtxShowCause, PtxNotice, PtxProperty.upin, PtxProperty.address).join(PtxProperty, PtxProperty.id == PtxShowCause.property_id).outerjoin(
        PtxNotice, PtxNotice.id == PtxShowCause.notice_id).where(PtxShowCause.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxShowCause.ward_id))
    if status:
        stmt = stmt.where(PtxShowCause.status.in_(OPEN) if status.upper() == "OPEN" else PtxShowCause.status == status.upper())
    if purpose:
        stmt = stmt.where(PtxShowCause.purpose == purpose.upper())
    if ward_id:
        stmt = stmt.where(PtxShowCause.ward_id == ward_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxShowCause.case_no.ilike(like), PtxShowCause.ref_no.ilike(like), PtxProperty.upin.ilike(like),
                              PtxProperty.address.ilike(like), PtxShowCause.grounds.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxShowCause.created_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([show_cause_dict(sc, n, upin, address, wards.get(sc.ward_id), ctx) for sc, n, upin, address in rows], total, skip, limit)


@router.get("/show-causes/summary")
async def show_cause_summary(ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """How many notices wait at each step."""
    ctx.require("case.view")
    counts = {s: n for s, n in (await db.execute(select(PtxShowCause.status, func.count()).where(
        PtxShowCause.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxShowCause.ward_id)).group_by(PtxShowCause.status))).all()}
    return {"toSend": counts.get("DRAFT", 0), "waiting": counts.get("ISSUED", 0), "replied": counts.get("REPLIED", 0),
            "hearing": counts.get("HEARING", 0), "toDecide": counts.get("HEARD", 0), "decided": counts.get("DECIDED", 0),
            "open": sum(counts.get(s, 0) for s in OPEN)}


@router.get("/show-causes/{case_no}")
async def get_show_cause(case_no: str, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    sc = await load_show_cause(db, ctx, case_no)
    ctx.ensure_scope(sc.ward_id)
    return await _detail(db, ctx, sc)


# ------------------------------------------------------------------------------------------------
# Officer: start, send, hear, decide
# ------------------------------------------------------------------------------------------------

@router.post("/show-causes", status_code=201)
async def create_show_cause(payload: ShowCauseCreate, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Starts a draft for a recovery step, an earlier-years case, a self-assessment or a setback shortfall."""
    ctx.require("showcause.manage")
    if payload.purpose == "RECOVERY":
        from .arrears import next_recovery_stage, recoverable_now  # imported here: arrears builds on this module
        c = await db.scalar(select(PtxRecoveryCase).where(PtxRecoveryCase.tenant_id == ctx.tenant_id, PtxRecoveryCase.case_no == (payload.case_no or "")))
        if c is None:
            raise bad_request("Give the recovery case this notice is for.")
        ctx.ensure_scope(c.ward_id)
        if c.status != "OPEN":
            raise bad_request("This recovery case is already closed.")
        stage = await next_recovery_stage(db, ctx.tenant_id, c)
        if stage is None or stage not in (await get_setting(db, ctx.tenant_id, "showCause")).get("recoveryStages", []):
            raise bad_request("The next step of this case does not need a show-cause notice.")
        prop = await db.get(PtxProperty, c.property_id)
        due = await recoverable_now(db, prop)
        sc = await draft(db, ctx, prop, "RECOVERY", c.id, c.case_no,
                         payload.grounds or f"Property tax of Rs {due} on {prop.upin} is unpaid after the demand, reminder and final notices.",
                         f"If it is not paid, the next step is {STAGE_NAME.get(stage, stage.replace('_', ' ').lower())}.", due, {"due": float(due)}, stage)
    elif payload.purpose in ("BACK_ASSESSMENT", "UNDER_DECLARATION"):
        app = await db.scalar(select(PtxApplication).where(PtxApplication.tenant_id == ctx.tenant_id, PtxApplication.application_no == (payload.application_no or "")))
        if app is None or app.property_id is None:
            raise bad_request("Give the application this notice is for.")
        ctx.ensure_scope(app.ward_id)
        prop = await db.get(PtxProperty, app.property_id)
        if payload.purpose == "BACK_ASSESSMENT":
            if app.app_type != "BACK_ASSESSMENT" or app.status != "IN_PROGRESS":
                raise bad_request("This is not an open case for earlier years.")
            sc = await draft_back_assessment(db, ctx, prop, app)
        else:
            sc = await draft_under_declaration(db, ctx, prop, app)
            if sc is None:
                raise bad_request("The declared tax is within the allowed difference, so there is nothing to explain.")
    else:
        prop = await load_property(db, ctx, upin=payload.upin or "")
        ctx.ensure_scope(prop.ward_id)
        sc = await draft_setback(db, ctx, prop, sheet_of(await assessment_in_force(db, prop.id)))
        if sc is None:
            raise bad_request("No setback shortfall is recorded for this property. Record the measured setback through a reassessment first.")
    await db.commit()
    return await _detail(db, ctx, sc)


def _check(ctx: PtxContext, sc: PtxShowCause, notice: Optional[PtxNotice], action: str) -> None:
    ctx.require(ACTION_PERMISSION[action])
    ctx.ensure_scope(sc.ward_id)
    text, actions = _state(sc, notice)
    if action not in actions:
        raise bad_request(f"This cannot be done now. {text}")


@router.post("/show-causes/{case_no}/issue")
async def issue_show_cause(case_no: str, payload: ShowCauseIssue, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Sends the notice. It joins the ward's notices to serve, and the days to answer start when it is served."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "ISSUE")
    prop = await db.get(PtxProperty, sc.property_id)
    sc.grounds = payload.grounds.strip()
    if payload.reply_days:
        sc.reply_days = payload.reply_days
    n = PtxNotice(tenant_id=ctx.tenant_id, notice_no=await new_doc_no(db, ctx.tenant_id, "PSN", "notice"), notice_type="SHOW_CAUSE",
                  property_id=prop.id, ward_id=prop.ward_id, amount=sc.proposed_amount, verification_code="PENDING", issued_by=ctx.username,
                  content_json=dumps({"caseNo": sc.case_no, "purpose": sc.purpose, "purposeName": PURPOSE[sc.purpose][0], "purposeNameTe": PURPOSE[sc.purpose][1],
                                      "refNo": sc.ref_no, "grounds": sc.grounds, "proposed": sc.proposed_text, "facts": loads(sc.facts_json, {}),
                                      "replyDays": sc.reply_days, "ownerNames": await owner_names(db, prop.id),
                                      "warning": SETBACK_WARNING if sc.purpose == "SETBACK_PENALTY" else None}))
    db.add(n)
    await db.flush()
    n.verification_code = document_code("NOTICE", n.notice_no, n.amount or 0)
    sc.notice_id, sc.status, sc.issued_by, sc.issued_at = n.id, "ISSUED", ctx.username, _now()
    timeline(db, ctx, "showcause", sc.id, "ISSUED", f"Notice {n.notice_no}, {sc.reply_days} days to answer")
    audit(db, ctx, "SHOW_CAUSE_ISSUED", "showcause", sc.id, None, {"caseNo": sc.case_no, "noticeNo": n.notice_no, "purpose": sc.purpose})
    await tell_owners(db, prop, "SHOW_CAUSE", f"showcause:{n.id}", n.notice_no,
                      f"show-cause notice {n.notice_no} for {prop.upin}. {sc.grounds} You have {sc.reply_days} days to answer after you receive it.",
                      f"{prop.upin} కు షోకాజ్ నోటీసు {n.notice_no}. అందిన {sc.reply_days} రోజుల్లో మీ వివరణ ఇవ్వండి.")
    await db.commit()
    return await _detail(db, ctx, sc)


async def record_reply(db: AsyncSession, ctx: PtxContext, sc: PtxShowCause, payload: ShowCauseReply, who: str) -> None:
    sc.reply_text, sc.reply_documents_json, sc.replied_by, sc.replied_at = payload.text.strip(), dumps(payload.documents), who, _now()
    if sc.status == "ISSUED":
        sc.status = "REPLIED"
    timeline(db, ctx, "showcause", sc.id, "REPLIED", sc.reply_text, actor=who)
    audit(db, ctx, "SHOW_CAUSE_REPLIED", "showcause", sc.id, None, {"caseNo": sc.case_no, "documents": len(payload.documents)})
    await notify(db, ctx.tenant_id, recipient=sc.issued_by, channel="EMAIL", template="SHOW_CAUSE_REPLY", property_id=sc.property_id, ref_no=sc.case_no,
                 dedupe_key=f"showcause-reply:{sc.id}", message_en=f"The owner has answered show-cause notice {sc.case_no}.",
                 message_te=f"షోకాజ్ నోటీసు {sc.case_no} కు యజమాని సమాధానం ఇచ్చారు.")


@router.post("/show-causes/{case_no}/reply")
async def staff_reply(case_no: str, payload: ShowCauseReply, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """A written answer handed in at a counter."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "REPLY")
    await record_reply(db, ctx, sc, payload, ctx.username)
    await db.commit()
    return await _detail(db, ctx, sc)


@router.post("/show-causes/{case_no}/hearing")
async def set_hearing(case_no: str, payload: HearingSet, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Fixes the hearing, or moves it; the owner is told each time."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "SET_HEARING")
    at = to_utc_naive(payload.at)
    ahead = int((await get_setting(db, ctx.tenant_id, "showCause")).get("hearingNoticeDays", 3))
    if local_date(at) < today() + datetime.timedelta(days=ahead):
        raise bad_request(f"Give the owner at least {ahead} days' notice of the hearing.")
    moved = sc.hearing_at is not None
    sc.hearing_at, sc.hearing_place, sc.status = at, payload.place.strip(), "HEARING"
    prop = await db.get(PtxProperty, sc.property_id)
    timeline(db, ctx, "showcause", sc.id, "HEARING_MOVED" if moved else "HEARING_FIXED", f"{when(at)}, {sc.hearing_place}")
    audit(db, ctx, "SHOW_CAUSE_HEARING", "showcause", sc.id, None, {"caseNo": sc.case_no, "at": at, "place": sc.hearing_place})
    await tell_owners(db, prop, "HEARING_FIXED", f"hearing:{sc.id}:{at.isoformat()}", sc.case_no,
                      f"the hearing on {sc.case_no} for {prop.upin} is on {when(at)} at {sc.hearing_place}. Bring your papers.",
                      f"{prop.upin} ({sc.case_no}) విచారణ {when(at)}, {sc.hearing_place}. మీ పత్రాలు తీసుకురండి.")
    await db.commit()
    return await _detail(db, ctx, sc)


@router.post("/show-causes/{case_no}/heard")
async def record_hearing(case_no: str, payload: HearingRecord, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """What was said at the hearing, or that the owner did not come."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "RECORD_HEARING")
    sc.attended, sc.hearing_note, sc.heard_at, sc.status = payload.attended, payload.note.strip(), _now(), "HEARD"
    timeline(db, ctx, "showcause", sc.id, "HEARD" if payload.attended else "OWNER_ABSENT", sc.hearing_note)
    audit(db, ctx, "SHOW_CAUSE_HEARD", "showcause", sc.id, None, {"caseNo": sc.case_no, "attended": payload.attended})
    await db.commit()
    return await _detail(db, ctx, sc)


@router.post("/show-causes/{case_no}/decide")
async def decide_show_cause(case_no: str, payload: ShowCauseDecision, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """A reasoned order, by someone who did not send the notice. It takes effect at once on the record it belongs to."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "DECIDE")
    if sc.issued_by == ctx.username:
        raise bad_request("You sent this notice, so someone else must decide it.")
    if payload.outcome not in OUTCOMES[sc.purpose]:
        raise bad_request("This notice can only be confirmed or dropped: the amount follows from the rules." if sc.purpose != "RECOVERY"
                          else "This notice can only be confirmed or dropped.")
    prop = await db.get(PtxProperty, sc.property_id)
    sc.outcome, sc.status, sc.order_text = payload.outcome, "DECIDED", payload.order_text.strip()
    sc.order_no, sc.decided_by, sc.decided_at = await new_doc_no(db, ctx.tenant_id, "PSO", "showcause.order"), ctx.username, _now()
    effect = await _apply_decision(db, ctx, sc, prop, payload)
    timeline(db, ctx, "showcause", sc.id, f"DECIDED_{sc.outcome}", sc.order_text)
    audit(db, ctx, "SHOW_CAUSE_DECIDED", "showcause", sc.id, None, {"caseNo": sc.case_no, "outcome": sc.outcome, "orderNo": sc.order_no,
                                                                   "amount": float(sc.final_amount) if sc.final_amount is not None else None})
    await tell_owners(db, prop, "SHOW_CAUSE_DECIDED", f"showcause-order:{sc.id}", sc.order_no,
                      f"order {sc.order_no} on {sc.case_no} for {prop.upin}: {effect}",
                      f"{prop.upin} ({sc.case_no}) పై ఉత్తర్వు {sc.order_no} జారీ అయింది.")
    await db.commit()
    return {**await _detail(db, ctx, sc), "effect": effect}


async def _apply_decision(db: AsyncSession, ctx: PtxContext, sc: PtxShowCause, prop: PtxProperty, payload: ShowCauseDecision) -> str:
    """Carries the order out. Returns what it means for the owner in one sentence."""
    dropped = sc.outcome == "DROPPED"
    if sc.purpose == "UNDER_DECLARATION":
        if dropped:
            sc.final_amount = Decimal("0.00")
            return "your explanation was accepted; no penalty."
        amount = money(sc.proposed_amount or 0)
        if sc.outcome == "REDUCED":
            if payload.amount is None or not (Decimal("0") < money(payload.amount) < amount):
                raise bad_request(f"Give the reduced penalty, more than zero and less than Rs {amount}.")
            amount = money(payload.amount)
        sc.final_amount = amount
        await post_ledger(db, ctx, prop=prop, txn_type="FEE", component="UNDER_DECLARATION_PENALTY", bucket="FEE", amount=amount,
                          reference_no=sc.order_no, dedupe_key=f"showcause:{sc.id}",
                          narration=f"Penalty for under-declared self-assessment {sc.ref_no}, order {sc.order_no}")
        return f"a penalty of Rs {amount} is payable."
    if sc.purpose == "BACK_ASSESSMENT":
        from .cases import back_assessment_order  # imported here: cases builds on this module
        app = await db.get(PtxApplication, sc.ref_id)
        if app is None or app.status != "IN_PROGRESS":
            raise conflict("The case for earlier years is no longer open.")
        sc.final_amount = await back_assessment_order(db, ctx, app, prop, sc, payload.effective_from)
        if dropped:
            return "earlier years will not be charged."
        return f"the tax will be corrected from {day(app.effective_from)}; an assessment notice follows."
    if sc.purpose == "RAINWATER_PENALTY":
        if dropped:
            sc.final_amount = Decimal("0.00")
            return "no rainwater harvesting penalty."
        sc.applies_from = await effective_period_start(db, ctx.tenant_id, today())
        await db.flush()
        line = sheet_line(sheet_of(await reassess_now(db, ctx, prop, "RAINWATER_PENALTY", sc.applies_from, "No rainwater harvesting certificate",
                                                      f"Rainwater harvesting penalty by order {sc.order_no}")), "RAINWATER")
        sc.final_amount = money(line["amount"]) if line else Decimal("0.00")
        return f"a penalty of Rs {sc.final_amount} a year from {day(sc.applies_from)}, until a certificate is received."
    if sc.purpose == "SETBACK_PENALTY":
        if dropped:
            sc.final_amount = Decimal("0.00")
            return "no setback penalty."
        sc.applies_from = await effective_period_start(db, ctx.tenant_id, today())
        await db.flush()
        a = await reassess_now(db, ctx, prop, "SETBACK_PENALTY", sc.applies_from, "Setback penalty after a show-cause notice",
                               f"Setback penalty by order {sc.order_no}")
        line = sheet_line(sheet_of(a), "SETBACK")
        if line is None:
            raise conflict("The setback shortfall is no longer on record, so no penalty can be charged. Drop this notice.")
        sc.final_amount = money(line["amount"])
        return f"a setback penalty of Rs {sc.final_amount} a year from {day(sc.applies_from)}. {SETBACK_WARNING}"
    sc.final_amount = sc.proposed_amount
    step = STAGE_NAME.get(sc.stage, (sc.stage or "").replace("_", " ").lower())
    return f"there will be no {step}." if dropped else f"unless the dues are paid, the next step is {step}."


@router.post("/show-causes/{case_no}/cancel")
async def cancel_show_cause(case_no: str, payload: ReasonIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Takes back a notice sent or drafted by mistake."""
    sc = await load_show_cause(db, ctx, case_no, for_update=True)
    _check(ctx, sc, await notice_of(db, sc), "CANCEL")
    sent = sc.status != "DRAFT"
    sc.status = "CANCELLED"
    prop = await db.get(PtxProperty, sc.property_id)
    timeline(db, ctx, "showcause", sc.id, "CANCELLED", payload.reason)
    audit(db, ctx, "SHOW_CAUSE_CANCELLED", "showcause", sc.id, None, {"caseNo": sc.case_no, "reason": payload.reason})
    if sent:
        await tell_owners(db, prop, "SHOW_CAUSE_CANCELLED", f"showcause-cancel:{sc.id}", sc.case_no,
                          f"show-cause notice {sc.case_no} for {prop.upin} is withdrawn.", f"{prop.upin} కు ఇచ్చిన షోకాజ్ నోటీసు {sc.case_no} ఉపసంహరించబడింది.")
    await db.commit()
    return await _detail(db, ctx, sc)


async def end_setback_penalty(db: AsyncSession, ctx: PtxContext, prop: PtxProperty, on: datetime.date) -> bool:
    """The deviation is gone or allowed: open and confirmed setback notices end. True if a penalty was being charged."""
    charged = False
    for sc in (await db.execute(select(PtxShowCause).where(PtxShowCause.tenant_id == prop.tenant_id, PtxShowCause.property_id == prop.id,
                                                           PtxShowCause.purpose == "SETBACK_PENALTY", PtxShowCause.ended_on.is_(None)))).scalars().all():
        if sc.status in OPEN:
            sc.status = "CANCELLED"
            timeline(db, ctx, "showcause", sc.id, "CANCELLED", "The setback is now in order")
        elif sc.outcome == "CONFIRMED":
            sc.ended_on, charged = on, True
            timeline(db, ctx, "showcause", sc.id, "PENALTY_ENDED", f"From {day(on)}")
    current = await assessment_in_force(db, prop.id)
    return charged or (current is not None and "SETBACK_PENALTY" in loads(current.components_json, {}))


# ------------------------------------------------------------------------------------------------
# Daily reminders
# ------------------------------------------------------------------------------------------------

async def run_show_cause_reminders(db: AsyncSession, tenant_id: str) -> int:
    """Three days before the time to answer ends, and two days before a hearing."""
    sent = 0
    rows = (await db.execute(select(PtxShowCause, PtxNotice, PtxProperty).join(PtxNotice, PtxNotice.id == PtxShowCause.notice_id).join(
        PtxProperty, PtxProperty.id == PtxShowCause.property_id).where(PtxShowCause.tenant_id == tenant_id,
                                                                      PtxShowCause.status.in_(["ISSUED", "HEARING"])))).all()
    for sc, n, prop in rows:
        until = reply_until(sc, n)
        if sc.replied_at is None and until and 0 <= (until - today()).days <= 3:
            await tell_owners(db, prop, "SHOW_CAUSE_REMINDER", f"showcause-rem:{n.id}", n.notice_no,
                              f"your answer to show-cause notice {n.notice_no} for {prop.upin} is due by {day(until)}.",
                              f"{prop.upin} షోకాజ్ నోటీసు {n.notice_no} కు సమాధానం {day(until)} లోగా ఇవ్వండి.")
            sent += 1
        if sc.status == "HEARING" and 0 <= (local_date(sc.hearing_at) - today()).days <= 2:
            await tell_owners(db, prop, "HEARING_REMINDER", f"hearing-rem:{sc.id}:{sc.hearing_at.isoformat()}", sc.case_no,
                              f"reminder: the hearing on {sc.case_no} is on {when(sc.hearing_at)} at {sc.hearing_place}.",
                              f"గుర్తు: {sc.case_no} విచారణ {when(sc.hearing_at)}, {sc.hearing_place}.")
            sent += 1
    return sent
