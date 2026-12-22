"""
The state's services guarantee law (SRS GRV-FR-015), for cities in a state that has one. It is off until the grievance cell names
the law and the day it counts from (the `guarantee` setting) and says which kinds of complaint it covers: the law's own time
limit in days, and the penalty for each day late up to a limit. This limit runs beside the city's own time limit and is not moved
by extra time, priority or transfer. A complaint past it is recorded with its days late and penalty, which grow until the
complaint is dealt with; the grievance cell or the Commissioner then imposes the penalty or waives it with a reason.
"""
import datetime
import math
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvCategory, GrvGuaranteeCase, GrvGuaranteeService, GrvReopen, GrvTicket, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import GuaranteeDecisionIn, GuaranteeServiceIn
from .common import (
    IST, OPEN_STATES, GrvContext, add_event, bad_request, categories, conflict, departments, get_setting, grv_context, ist_text,
    not_found, notify, page, people, short_name, tell_staff,
)

router = APIRouter(prefix="/guarantee")

DAY = datetime.timedelta(days=1)


# ------------------------------------------------------------------------------------------------
# The law and its clock
# ------------------------------------------------------------------------------------------------

def check_law(value: Dict[str, Any]) -> None:
    """The `guarantee` setting before it is saved: a law in force has a name and a start date."""
    text = value.get("fromDate") or ""
    if text:
        try:
            datetime.date.fromisoformat(text)
        except ValueError:
            raise bad_request("Give the date the law counts from, for example 2027-04-01.")
    if value.get("inForce") and not (value.get("law") or "").strip():
        raise bad_request("Name the law before switching it on.")
    if value.get("inForce") and not text:
        raise bad_request("Give the date the law counts from before switching it on.")


async def law_in_force(db: AsyncSession, tenant_id: str) -> Optional[Dict[str, Any]]:
    """The law's name and its first moment (UTC), or None where there is none."""
    law = await get_setting(db, tenant_id, "guarantee")
    if not law["inForce"]:
        return None
    first = datetime.datetime.fromisoformat(law["fromDate"]) - IST
    return {"name": law["law"].strip(), "from": first}


async def covered(db: AsyncSession, tenant_id: str) -> Dict[str, GrvGuaranteeService]:
    rows = (await db.execute(select(GrvGuaranteeService).where(GrvGuaranteeService.tenant_id == tenant_id,
                                                               GrvGuaranteeService.is_active.is_(True)))).scalars().all()
    return {s.category_code: s for s in rows}


async def clock_starts(db: AsyncSession, tickets: Iterable[GrvTicket]) -> Dict[str, datetime.datetime]:
    """When each complaint came in, or was last reopened."""
    tickets = list(tickets)
    again = [t.id for t in tickets if t.reopen_count]
    last: Dict[str, datetime.datetime] = {}
    for i in range(0, len(again), 500):
        last.update({k: v for k, v in (await db.execute(select(GrvReopen.ticket_id, func.max(GrvReopen.at)).where(
            GrvReopen.ticket_id.in_(again[i:i + 500])).group_by(GrvReopen.ticket_id))).all()})
    return {t.id: last.get(t.id, t.created_at) for t in tickets}


def days_past(due: datetime.datetime, at: datetime.datetime) -> int:
    """A part of a day counts as a day."""
    return max(0, math.ceil((at - due) / DAY))


def penalty_for(days: int, per_day: Decimal, most: Decimal) -> Decimal:
    return min(Decimal(days) * Decimal(per_day), Decimal(most)).quantize(Decimal("0.01"))


def _count(c: GrvGuaranteeCase, at: datetime.datetime) -> None:
    c.days_late = days_past(c.due_at, at)
    c.penalty = penalty_for(c.days_late, c.penalty_per_day, c.penalty_max)


async def _case(db: AsyncSession, t: GrvTicket) -> Optional[GrvGuaranteeCase]:
    return await db.scalar(select(GrvGuaranteeCase).where(GrvGuaranteeCase.tenant_id == t.tenant_id, GrvGuaranteeCase.ticket_id == t.id,
                                                          GrvGuaranteeCase.work_round == t.reopen_count))


def _open_case(db: AsyncSession, actor, t: GrvTicket, s: GrvGuaranteeService, start: datetime.datetime, law: str) -> GrvGuaranteeCase:
    c = GrvGuaranteeCase(tenant_id=t.tenant_id, ticket_id=t.id, work_round=t.reopen_count, category_code=t.category_code,
                         department_code=t.department_code, officer=t.assigned_to, started_at=start, due_at=start + DAY * s.days,
                         penalty_per_day=s.penalty_per_day, penalty_max=s.penalty_max, status="RUNNING")
    db.add(c)
    add_event(db, actor, t, "PAST_LAW", f"Past the {s.days}-day limit under {law}", internal=True, data={"dueAt": c.due_at})
    return c


async def settle(db: AsyncSession, ctx: GrvContext, t: GrvTicket) -> None:
    """The complaint is dealt with (fixed, closed without action, or joined to another): the days late stop here."""
    now = utcnow()
    c = await _case(db, t)
    if c is None and t.status != "MERGED":  # it may have passed the limit since the timed work last ran
        law = await law_in_force(db, t.tenant_id)
        s = (await covered(db, t.tenant_id)).get(t.category_code) if law else None
        if s:
            start = (await clock_starts(db, [t]))[t.id]
            if start >= law["from"] and now > start + DAY * s.days:
                c = _open_case(db, ctx, t, s, start, law["name"])
    if c is None or c.status != "RUNNING":
        return
    _count(c, now)
    c.finished_at, c.officer, c.department_code = now, t.assigned_to or c.officer, t.department_code
    c.status = "WITHDRAWN" if t.status == "MERGED" else "TO_DECIDE"  # the complaint it was joined to carries its own


async def run_guarantee(db: AsyncSession, tenant_id: str, actor: str) -> int:
    """Records open complaints newly past the law's limit, and brings the days late and penalties up to date."""
    now = utcnow()
    law = await law_in_force(db, tenant_id)
    C = GrvGuaranteeCase
    running = {c.ticket_id: c for c in (await db.execute(select(C).where(C.tenant_id == tenant_id, C.status == "RUNNING"))).scalars().all()}
    for c in running.values():
        _count(c, now)
    services = await covered(db, tenant_id) if law else {}
    if not services:
        return 0
    first_due = now - DAY * min(s.days for s in services.values())
    tickets = (await db.execute(select(GrvTicket).where(
        GrvTicket.tenant_id == tenant_id, GrvTicket.status.in_(OPEN_STATES), GrvTicket.category_code.in_(sorted(services)),
        GrvTicket.created_at < first_due))).scalars().all()
    starts = await clock_starts(db, tickets)
    new = 0
    for t in tickets:
        if t.id in running:
            running[t.id].officer = t.assigned_to or running[t.id].officer
            continue
        s, start = services[t.category_code], starts[t.id]
        if start < law["from"] or now <= start + DAY * s.days or await _case(db, t):
            continue
        c = _open_case(db, actor, t, s, start, law["name"])
        _count(c, now)
        await tell_staff(db, t, t.assigned_to, "PAST_LAW", f"past its limit under {law['name']}; a penalty is being counted for each day late",
                         dedupe_key=f"grv-law:{t.id}:{t.reopen_count}")
        new += 1
    return new


async def ticket_guarantee(db: AsyncSession, t: GrvTicket, public: bool) -> Optional[Dict]:
    """The law's limit on one complaint, for its page. The citizen sees the limit; staff see the days late and the penalty too."""
    c = await _case(db, t)
    law = await law_in_force(db, t.tenant_id)
    if c is None:
        s = (await covered(db, t.tenant_id)).get(t.category_code) if law else None
        if s is None or t.status == "MERGED":
            return None
        start = (await clock_starts(db, [t]))[t.id]
        if start < law["from"]:
            return None
        due = start + DAY * s.days
        ended = t.resolved_at or t.closed_at
        late = (ended or utcnow()) > due
        return {"law": law["name"], "dueAt": due, "late": late, "daysLate": days_past(due, ended or utcnow())}
    data: Dict[str, Any] = {"law": law["name"] if law else (await get_setting(db, t.tenant_id, "guarantee"))["law"], "dueAt": c.due_at,
                            "late": True, "daysLate": days_past(c.due_at, c.finished_at or utcnow())}
    if not public:
        data.update({"status": c.status, "penalty": penalty_for(data["daysLate"], c.penalty_per_day, c.penalty_max),
                     "decidedAmount": c.decided_amount, "reason": c.reason})
    return data


# ------------------------------------------------------------------------------------------------
# The screens: what the law covers, and the complaints past it
# ------------------------------------------------------------------------------------------------

@router.get("/services")
async def list_services(search: Optional[str] = Query(None), covered_only: bool = Query(False, alias="covered"),
                        skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Every kind of complaint, and the law's terms for the ones it covers."""
    ctx.require("guarantee.view")
    K, S = GrvCategory, GrvGuaranteeService
    stmt = select(K, S).outerjoin(S, (S.tenant_id == K.tenant_id) & (S.category_code == K.code)).where(
        K.tenant_id == ctx.tenant_id, K.is_active.is_(True))
    if covered_only:
        stmt = stmt.where(S.is_active.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(K.name_en.ilike(like), K.name_te.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(K.id).order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.order_by(case((S.is_active.is_(True), 0), else_=1), K.sort_order, K.code)
                             .offset(skip).limit(limit))).all()
    depts = await departments(db, ctx.tenant_id)
    return page([service_dict(k, s, depts) for k, s in rows], total, skip, limit)


def service_dict(k: GrvCategory, s: Optional[GrvGuaranteeService], depts: Dict) -> Dict:
    d = depts.get(k.department_code)
    return {"categoryCode": k.code, "nameEn": k.name_en, "nameTe": k.name_te, "departmentEn": d.name_en if d else k.department_code,
            "slaHours": k.sla_hours, "covered": bool(s and s.is_active), "days": s.days if s else None,
            "penaltyPerDay": s.penalty_per_day if s else None, "penaltyMax": s.penalty_max if s else None}


@router.put("/services/{category_code}")
async def save_service(category_code: str, payload: GuaranteeServiceIn, ctx: GrvContext = Depends(grv_context),
                       db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    k = (await categories(db, ctx.tenant_id)).get(category_code.upper())
    if k is None:
        raise not_found("That kind of complaint was not found.")
    if payload.penalty_max < payload.penalty_per_day:
        raise bad_request("The most the penalty can reach has to be at least one day's penalty.")
    s = await db.scalar(select(GrvGuaranteeService).where(GrvGuaranteeService.tenant_id == ctx.tenant_id,
                                                          GrvGuaranteeService.category_code == k.code).with_for_update())
    if s is None:
        s = GrvGuaranteeService(tenant_id=ctx.tenant_id, category_code=k.code)
        db.add(s)
    s.days, s.penalty_per_day, s.penalty_max = payload.days, payload.penalty_per_day, payload.penalty_max
    s.is_active, s.updated_by = payload.is_active, ctx.username
    await db.commit()
    return service_dict(k, s, await departments(db, ctx.tenant_id))


def case_filter(ctx: GrvContext):
    if ctx.city_wide:
        return true()
    C = GrvGuaranteeCase
    return or_(C.officer == ctx.username, C.department_code.in_(sorted(ctx.departments or {"-"})))


VIEWS = {"open": ("RUNNING", "TO_DECIDE"), "to_decide": ("TO_DECIDE",), "running": ("RUNNING",), "decided": ("IMPOSED", "WAIVED")}


@router.get("/cases")
async def list_cases(view: str = Query("all", description="all, open, running, to_decide, decided"), search: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("guarantee.view")
    C = GrvGuaranteeCase
    stmt = select(C, GrvTicket).join(GrvTicket, GrvTicket.id == C.ticket_id).where(C.tenant_id == ctx.tenant_id, case_filter(ctx))
    if view in VIEWS:
        stmt = stmt.where(C.status.in_(VIEWS[view]))
    if search and search.strip():
        like = f"%{search.strip()}%"
        kinds = [k.code for k in (await categories(db, ctx.tenant_id)).values() if search.strip().lower() in k.name_en.lower()]
        stmt = stmt.where(or_(GrvTicket.ticket_no.ilike(like), GrvTicket.description.ilike(like), GrvTicket.address.ilike(like),
                              C.officer.ilike(like), C.category_code.in_(kinds or ["-"])))
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(C.id).order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.order_by(case((C.status == "TO_DECIDE", 0), (C.status == "RUNNING", 1), else_=2), C.due_at, C.id)
                             .offset(skip).limit(limit))).all()
    return page(await describe_cases(db, ctx, rows), total, skip, limit)


async def describe_cases(db: AsyncSession, ctx: GrvContext, rows: List) -> List[Dict]:
    cats, depts = await categories(db, ctx.tenant_id), await departments(db, ctx.tenant_id)
    names = await people(db, [x for c, _ in rows for x in (c.officer, c.decided_by)])
    now, out = utcnow(), []
    for c, t in rows:
        k, d = cats.get(c.category_code), depts.get(c.department_code)
        late = days_past(c.due_at, c.finished_at or now)
        out.append({
            "id": c.id, "ticketNo": t.ticket_no, "categoryEn": k.name_en if k else c.category_code, "categoryTe": k.name_te if k else None,
            "departmentEn": d.name_en if d else c.department_code, "address": t.address, "officerName": short_name(names.get(c.officer or "")) or c.officer,
            "startedAt": c.started_at, "dueAt": c.due_at, "finishedAt": c.finished_at, "daysLate": late,
            "penaltyPerDay": c.penalty_per_day, "penaltyMax": c.penalty_max, "penalty": penalty_for(late, c.penalty_per_day, c.penalty_max),
            "status": c.status, "decidedAmount": c.decided_amount, "reason": c.reason, "orderRef": c.order_ref, "decidedAt": c.decided_at,
            "decidedByName": short_name(names.get(c.decided_by or "")) or c.decided_by,
            "canDecide": c.status == "TO_DECIDE" and ctx.can("guarantee.decide") and c.officer != ctx.username,
        })
    return out


@router.get("/summary")
async def guarantee_summary(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("guarantee.view")
    C = GrvGuaranteeCase
    rows = (await db.execute(select(C.status, func.count(), func.sum(C.penalty), func.sum(C.decided_amount)).where(
        C.tenant_id == ctx.tenant_id, case_filter(ctx)).group_by(C.status))).all()
    by = {s: (n, p or Decimal(0), d or Decimal(0)) for s, n, p, d in rows}
    none = (0, Decimal(0), Decimal(0))
    return {
        "law": await get_setting(db, ctx.tenant_id, "guarantee"), "services": len(await covered(db, ctx.tenant_id)),
        "running": by.get("RUNNING", none)[0], "runningPenalty": by.get("RUNNING", none)[1],
        "toDecide": by.get("TO_DECIDE", none)[0], "toDecidePenalty": by.get("TO_DECIDE", none)[1],
        "imposed": by.get("IMPOSED", none)[0], "imposedAmount": by.get("IMPOSED", none)[2], "waived": by.get("WAIVED", none)[0],
    }


@router.post("/cases/{case_id}/decide")
async def decide_case(case_id: str, payload: GuaranteeDecisionIn, ctx: GrvContext = Depends(grv_context),
                      db: AsyncSession = Depends(get_write_db)):
    ctx.require("guarantee.decide")
    c = await db.scalar(select(GrvGuaranteeCase).where(GrvGuaranteeCase.tenant_id == ctx.tenant_id, GrvGuaranteeCase.id == case_id)
                        .with_for_update())
    if c is None:
        raise not_found("That case was not found.")
    if c.status == "RUNNING":
        raise conflict("The complaint is still open. The penalty is decided when it is dealt with.")
    if c.status != "TO_DECIDE":
        raise conflict("This penalty is already decided.")
    if c.officer == ctx.username:
        raise bad_request("This was your own complaint. Someone else has to decide the penalty.")
    reason = (payload.reason or "").strip()
    if payload.decision == "WAIVED" and len(reason) < 10:
        raise bad_request("Say why the penalty is waived (10 letters or more).")
    amount = payload.amount if payload.amount is not None else c.penalty
    if payload.decision == "IMPOSED":
        if amount <= 0:
            raise bad_request("There is no penalty to impose. Waive it instead.")
        if amount > c.penalty:
            raise bad_request(f"The penalty for {c.days_late} days late is Rs {c.penalty}; it cannot be more.")
        if amount < c.penalty and len(reason) < 10:
            raise bad_request("Say why the penalty is less than the law's amount (10 letters or more).")
        c.decided_amount = amount
    c.status, c.reason, c.order_ref = payload.decision, reason or None, (payload.order_ref or "").strip() or None
    c.decided_by, c.decided_at = ctx.username, utcnow()
    t = await db.get(GrvTicket, c.ticket_id)
    text = f"Penalty of Rs {amount} imposed for {c.days_late} days late" if payload.decision == "IMPOSED" else "Penalty waived"
    add_event(db, ctx, t, "LAW_PENALTY", text + (f": {reason}" if reason else ""), internal=True, data={"caseId": c.id, "amount": c.decided_amount})
    await notify(db, ctx.tenant_id, recipient=c.officer, template="LAW_PENALTY", ticket_no=t.ticket_no, channel="IN_APP",
                 message_en=f"Complaint {t.ticket_no}, due by {ist_text(c.due_at)} under the law: {text.lower()}" + (f". {reason}" if reason else ""))
    await db.commit()
    return (await describe_cases(db, ctx, [(c, t)]))[0]
