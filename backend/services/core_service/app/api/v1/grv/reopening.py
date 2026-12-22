"""
Reopening a complaint (SRS GRV-FR-018). A complaint that comes back goes to a higher level than the person who closed it: the
department's officer first, then up the department's own chain. Complaints, people and kinds of complaint that keep coming back
are flagged to the grievance cell.
"""
import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvReopen, GrvTicket, GrvTicketEvent, utcnow
from app.db.models import User
from .common import (
    NODAL, GrvContext, add_event, bad_request, categories, departments, get_setting, ist_text, notify, people, short_name,
    tell_citizen, tell_staff,
)
from .taxonomy import ticket_chain, ticket_hours


def closed_moment(t: GrvTicket) -> Optional[datetime.datetime]:
    """When it was fixed, or turned down: the reopening window counts from here. None when it cannot be reopened."""
    if t.status == "REJECTED":
        return t.closed_at
    if t.status in ("RESOLVED", "CLOSED") and t.close_reason != "MERGED":
        return t.resolved_at
    return None


def window_open(t: GrvTicket, days: float) -> bool:
    at = closed_moment(t)
    return at is not None and utcnow() <= at + datetime.timedelta(days=float(days))


async def _ladder(db: AsyncSession, t: GrvTicket) -> Tuple[List[str], List[str], Dict[str, str]]:
    """The people above the field staff, lowest first, leaving out accounts that are off; the chain as written; and each one's role."""
    dept = (await departments(db, t.tenant_id)).get(t.department_code)
    chain = await ticket_chain(db, t, dept)
    wanted = [u for u in dict.fromkeys([dept.officer_username if dept else None, *chain]) if u]
    rows = (await db.execute(select(User.username, User.role).where(User.tenant_id == t.tenant_id, User.is_active.is_(True),
                                                                    User.username.in_(wanted)))).all() if wanted else []
    roles = {u: r for u, r in rows}
    ladder = [u for u in wanted if u in roles]
    if not ladder:  # no officer set for this department: the grievance cell takes it
        cell = (await db.execute(select(User.username, User.role).where(User.tenant_id == t.tenant_id, User.role.in_(sorted(NODAL)),
                                                                        User.is_active.is_(True)).order_by(User.username))).all()
        ladder, roles = [u for u, _ in cell], {u: r for u, r in cell}
    return ladder, chain, roles


async def reopen(db: AsyncSession, ctx: GrvContext, t: GrvTicket, reason: str, source: str) -> None:
    before = t.status
    if before == "REJECTED":
        closed_by = await db.scalar(select(GrvTicketEvent.actor).where(GrvTicketEvent.ticket_id == t.id, GrvTicketEvent.action == "REJECTED")
                                    .order_by(GrvTicketEvent.at.desc()).limit(1))
    else:
        closed_by = t.resolved_by or t.assigned_to
    ladder, chain, roles = await _ladder(db, t)
    # above whoever closed it, and each further time at least one step above the time before
    at = min(max(ladder.index(closed_by) + 1 if closed_by in ladder else 0, t.reopen_count), len(ladder) - 1) if ladder else 0
    top = ladder[at] if ladder else None
    dept = (await departments(db, t.tenant_id)).get(t.department_code)
    # someone at the top who does not work complaints (the Commissioner) oversees it; the highest one below who does has it
    workers = [u for u in ladder[: at + 1] if (dept and u == dept.officer_username) or roles.get(u) in NODAL]
    holder = workers[-1] if workers else (closed_by if before != "REJECTED" else t.assigned_to)

    cat = (await categories(db, t.tenant_id)).get(t.category_code)
    hours = await ticket_hours(db, t, cat, t.priority) if cat else t.sla_hours
    now = utcnow()
    t.status = "REOPENED"
    t.assigned_to, t.assigned_at = holder, now
    t.sla_hours, t.sla_due_at = hours, now + datetime.timedelta(hours=hours)
    overseer = top if top and top != holder else None
    t.escalated_to = overseer
    t.escalation_level = chain.index(overseer) + 1 if overseer in chain else 0
    t.reopen_count += 1
    t.closed_at, t.close_reason = None, None
    t.resolved_at, t.resolved_within_sla = None, None  # it was not fixed after all
    t.rating, t.feedback_at = None, None
    if t.audit_status == "DUE":
        t.audit_status = None
    db.add(GrvReopen(tenant_id=t.tenant_id, ticket_id=t.id, at=now, source=source, reason=reason, closed_by=closed_by,
                     closed_as="REJECTED" if before == "REJECTED" else "FIXED", to_level=at + 1, to_person=top,
                     department_code=t.department_code, category_code=t.category_code, ward_id=t.ward_id))
    names = await people(db, [holder, overseer])
    add_event(db, ctx, t, "REOPENED", reason, from_status=before, to_status="REOPENED",
              data={"source": source, "level": at + 1, "assignedTo": holder, "overseenBy": overseer, "closedBy": closed_by})
    given = f"Given to {short_name(names.get(holder)) or holder or 'no one yet'}"
    add_event(db, ctx, t, "MOVED_UP", given + (f", overseen by {short_name(names.get(overseer)) or overseer}" if overseer else ""), internal=True)
    await tell_staff(db, t, holder, "REOPENED", f"reopened and now with you: {reason}")
    if overseer:
        await tell_staff(db, t, overseer, "REOPENED", f"reopened {t.reopen_count} times and needs your eye: {reason}")
    if closed_by not in (holder, overseer):
        await tell_staff(db, t, closed_by, "REOPENED", f"reopened after you closed it: {reason}")
    await tell_citizen(db, t, "REOPENED", f"reopened and given to a senior officer. It is to be fixed by {ist_text(t.sla_due_at)}.",
                       f"మళ్లీ తెరవబడింది, సీనియర్ అధికారికి ఇచ్చాం. పరిష్కార గడువు {ist_text(t.sla_due_at)}.")
    from .handoff import reopened  # the module that did the work does it again (SRS GRV-FR-014)
    await reopened(db, t, reason)
    await db.flush()
    await _flag(db, t, closed_by)


async def reopen_counts(db: AsyncSession, tenant_id: str, column, days: float) -> Dict[str, int]:
    """How often each person's (or kind's, or ward's) closed complaints came back within the last days."""
    since = utcnow() - datetime.timedelta(days=float(days))
    rows = (await db.execute(select(column, func.count()).where(GrvReopen.tenant_id == tenant_id, GrvReopen.at >= since, column.is_not(None))
                             .group_by(column))).all()
    return {k: n for k, n in rows}


async def _flag(db: AsyncSession, t: GrvTicket, closed_by: Optional[str]) -> None:
    """Tells the grievance cell, once a month for each, when a complaint, a person or a kind of complaint keeps coming back."""
    rule = await get_setting(db, t.tenant_id, "reopen.flag")
    days = rule.get("days", 90)
    month = utcnow().strftime("%Y-%m")
    flags: List[Tuple[str, str]] = []
    if t.reopen_count >= rule.get("ticketTimes", 2):
        flags.append((f"ticket:{t.id}:{t.reopen_count}", f"Complaint {t.ticket_no} has been reopened {t.reopen_count} times."))
    if closed_by:
        n = (await reopen_counts(db, t.tenant_id, GrvReopen.closed_by, days)).get(closed_by, 0)
        if n >= rule.get("officerTimes", 3):
            name = short_name((await people(db, [closed_by])).get(closed_by)) or closed_by
            flags.append((f"officer:{closed_by}:{month}", f"{n} complaints closed by {name} were reopened in the last {days:g} days."))
    n = (await reopen_counts(db, t.tenant_id, GrvReopen.category_code, days)).get(t.category_code, 0)
    if n >= rule.get("categoryTimes", 5):
        cat = (await categories(db, t.tenant_id)).get(t.category_code)
        flags.append((f"category:{t.category_code}:{month}", f"{n} complaints about \u201c{cat.name_en if cat else t.category_code}\u201d were reopened in the last {days:g} days."))
    if not flags:
        return
    cell = (await db.execute(select(User.username).where(User.tenant_id == t.tenant_id, User.role.in_(sorted(NODAL)),
                                                         User.is_active.is_(True)))).scalars().all()
    for key, text in flags:
        for who in cell:
            await notify(db, t.tenant_id, recipient=who, template="REOPEN_FLAG", ticket_no=t.ticket_no, channel="IN_APP", message_en=text,
                         dedupe_key=f"grv-flag:{key}:{who}"[:120])


async def check_reopen(db: AsyncSession, t: GrvTicket) -> None:
    """The citizen's own reopening: only a fixed or turned-down complaint, within the window."""
    if closed_moment(t) is None:
        raise bad_request("Only a complaint marked fixed, or closed without action, can be reopened.")
    days = await get_setting(db, t.tenant_id, "reopen.days")
    if not window_open(t, days):
        raise bad_request(f"A complaint can be reopened within {days} days of being closed. File a new complaint instead.")
