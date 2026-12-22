"""
Suggestions for the city (SRS GRV-FR-027). A suggestion comes in like a complaint, of the suggestion sort, so it has a number, a
time limit and reminders. Here it is sent to the department it concerns without losing its sort, and answered: taken up, being
looked at, or not taken up, always with a reason the citizen reads.
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvSuggestionReply
from app.db.grv_models import GrvTicket, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import SuggestionReplyIn, SuggestionSendIn

from .common import (
    OPEN_STATES, GrvContext, add_event, bad_request, departments, describe, grv_context, page, people, short_name, tell_citizen, tell_staff,
)
from .taxonomy import request_type_is

router = APIRouter(prefix="/suggestions")

OUTCOMES = {"ADOPTED": ("taken up", "స్వీకరించారు"), "CONSIDERED": ("being looked at", "పరిశీలనలో ఉంది"), "DECLINED": ("not taken up", "స్వీకరించలేదు")}


async def replies(db: AsyncSession, ticket_ids: List[str]) -> Dict[str, GrvSuggestionReply]:
    if not ticket_ids:
        return {}
    return {r.ticket_id: r for r in (await db.execute(select(GrvSuggestionReply).where(GrvSuggestionReply.ticket_id.in_(ticket_ids)))).scalars()}


async def _dicts(db: AsyncSession, ctx: GrvContext, rows: List[GrvTicket]) -> List[Dict[str, Any]]:
    items = await describe(db, ctx.tenant_id, rows, public=ctx.is_citizen_only)
    said = await replies(db, [t.id for t in rows])
    names = await people(db, [r.replied_by for r in said.values()])
    for t, x in zip(rows, items):
        r = said.get(t.id)
        x["reply"] = {"outcome": r.outcome, "outcomeText": OUTCOMES[r.outcome][0], "text": r.reply, "at": r.replied_at,
                      **({} if ctx.is_citizen_only else {"byName": short_name(names.get(r.replied_by)) or r.replied_by})} if r else None
        x["mayReply"] = bool(not r and not ctx.is_citizen_only and t.status in OPEN_STATES and _answers(ctx, t))
    return items


def _answers(ctx: GrvContext, t: GrvTicket) -> bool:
    return ctx.can("ticket.work") and (ctx.manages(t.department_code) or t.assigned_to == ctx.username)


@router.get("")
async def list_suggestions(search: Optional[str] = Query(None), state: Optional[str] = Query(None, pattern="^(waiting|answered|)$"),
                           outcome: Optional[str] = Query(None, pattern="^(ADOPTED|CONSIDERED|DECLINED|)$"), department_code: Optional[str] = Query(None, alias="departmentCode"),
                           skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """A citizen's own suggestions, or the ones a person at work may see; the one due soonest first among those waiting."""
    T, R = GrvTicket, GrvSuggestionReply
    if not ctx.is_citizen_only:
        ctx.require("suggestion.view")
    answered = select(R.ticket_id).where(R.tenant_id == ctx.tenant_id)
    conds = [T.tenant_id == ctx.tenant_id, ctx.ticket_filter(), T.status != "MERGED", await request_type_is(db, ctx.tenant_id, "SUGGESTION")]
    if state:
        conds.append(T.status.in_(OPEN_STATES) if state == "waiting" else T.status.not_in(OPEN_STATES))
    if outcome:
        conds.append(T.id.in_(answered.where(R.outcome == outcome)))
    if department_code:
        conds.append(T.department_code == department_code.upper())
    if (search or "").strip():
        like = f"%{search.strip()}%"
        conds.append(or_(T.description.ilike(like), T.ticket_no.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(T).where(*conds)) or 0
    order = [T.sla_due_at] if state == "waiting" else [T.created_at.desc()]
    rows = list((await db.execute(select(T).where(*conds).order_by(*order).offset(skip).limit(limit))).scalars().all())
    return page(await _dicts(db, ctx, rows), total, skip, limit)


async def _suggestion(db: AsyncSession, ctx: GrvContext, ticket_no: str) -> GrvTicket:
    from .tickets import load_ticket
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if not await db.scalar(select(GrvTicket.id).where(GrvTicket.id == t.id, await request_type_is(db, ctx.tenant_id, "SUGGESTION"))):
        raise bad_request("This is not a suggestion.")
    if t.status not in OPEN_STATES:
        raise bad_request("This suggestion has already been answered.")
    return t


@router.post("/{ticket_no}/send")
async def send_on(ticket_no: str, payload: SuggestionSendIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """To the department it concerns. It stays a suggestion, with the time limit it had."""
    ctx.require("ticket.transfer")
    t = await _suggestion(db, ctx, ticket_no)
    if not ctx.manages(t.department_code):
        raise bad_request("Only the department's officer or the grievance cell can send this to another department.")
    depts = await departments(db, ctx.tenant_id)
    target, old = depts.get(payload.department_code.strip().upper()), depts.get(t.department_code)
    if target is None or not target.is_active:
        raise bad_request("Choose the department to send it to.")
    if target.code == t.department_code:
        raise bad_request("It is already with that department.")
    before = t.status
    t.department_code, t.assigned_to = target.code, target.officer_username
    t.assigned_at = utcnow() if t.assigned_to else None
    t.status = "ASSIGNED" if t.assigned_to else "OPEN"
    t.escalation_level, t.escalated_to = 0, None
    add_event(db, ctx, t, "TRANSFERRED", (payload.note or "").strip() or f"For {target.name_en} to answer", from_status=before, to_status=t.status,
              data={"from": old.code if old else None, "to": target.code, "assignedTo": t.assigned_to})
    await tell_staff(db, t, t.assigned_to, "SUGGESTION_IN", "a citizen's suggestion for your department to answer.")
    await db.commit()
    return (await _dicts(db, ctx, [t]))[0]


@router.post("/{ticket_no}/reply")
async def reply(ticket_no: str, payload: SuggestionReplyIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("ticket.work")
    t = await _suggestion(db, ctx, ticket_no)
    if not _answers(ctx, t):
        raise bad_request("Only the department it is with, or the grievance cell, can answer this suggestion.")
    now, before, said = utcnow(), t.status, OUTCOMES[payload.outcome]
    db.add(GrvSuggestionReply(tenant_id=ctx.tenant_id, ticket_id=t.id, outcome=payload.outcome, reply=payload.text, replied_by=ctx.username, replied_at=now))
    t.status, t.resolution_remark = "RESOLVED", payload.text
    t.resolved_at, t.resolved_by, t.resolved_within_sla = now, ctx.username, now <= t.sla_due_at
    add_event(db, ctx, t, "ANSWERED", f"{said[0].capitalize()}: {payload.text}", from_status=before, to_status="RESOLVED", data={"outcome": payload.outcome})
    await tell_citizen(db, t, "SUGGESTION_ANSWERED", f"your suggestion is {said[0]}: {payload.text}", f"మీ సూచన {said[1]}: {payload.text}")
    await db.commit()
    return (await _dicts(db, ctx, [t]))[0]


async def suggestion_work(db: AsyncSession, ctx: GrvContext) -> Dict[str, Dict[str, int]]:
    waiting = [GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter(), GrvTicket.status.in_(OPEN_STATES), await request_type_is(db, ctx.tenant_id, "SUGGESTION")]
    n = await db.scalar(select(func.count()).select_from(GrvTicket).where(*waiting)) or 0
    late = await db.scalar(select(func.count()).select_from(GrvTicket).where(*waiting, GrvTicket.sla_due_at < utcnow())) or 0
    return {"suggestions": {"count": n, "late": late}}
