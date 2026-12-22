"""
What happened to complaints and what people said, counted once for both the good governance dashboard and the Citizen Happiness
Index (SRS GRV-FR-029, 030), so the two can never disagree. Everything is a fact with a name, a number and where it belongs
(ward, department, service, kind, officer, channel); the screens only group and divide.
"""
import datetime
from collections import Counter, defaultdict
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvTouchRating
from app.db.grv_models import GrvAudit, GrvReopen, GrvTicket, GrvTicketEvent, utcnow

from .common import IST, OPEN_STATES, bad_request, get_setting, happiness
from .taxonomy import kind_rules, request_type_is



class Month(NamedTuple):
    code: str
    label: str
    start: datetime.datetime  # as the database keeps moments
    end: datetime.datetime
    running: bool


def month_of(code: Optional[str] = None, back: int = 0) -> Month:
    """A calendar month of the city, by its code (2026-12) or some months before now."""
    now = utcnow()
    local = now + IST
    index = local.year * 12 + local.month - 1 - back
    if code:
        try:
            index = int(code[:4]) * 12 + int(code[5:7]) - 1
        except ValueError:
            raise bad_request("Choose a month.")
        if not 1 <= int(code[5:7]) <= 12 or index > local.year * 12 + local.month - 1:
            raise bad_request("Choose a month up to this one.")
    first = datetime.datetime(index // 12, index % 12 + 1, 1)
    after = datetime.datetime((index + 1) // 12, (index + 1) % 12 + 1, 1)
    return Month(f"{first:%Y-%m}", f"{first:%B %Y}", first - IST, after - IST, after - IST > now)


def before(m: Month) -> Month:
    return month_of(f"{(m.start + IST - datetime.timedelta(days=1)):%Y-%m}")


Fact = Tuple[str, float, Dict[str, Optional[str]]]


async def gather(db: AsyncSession, tenant_id: str, start: datetime.datetime, end: datetime.datetime) -> List[Fact]:
    T, E = GrvTicket, GrvTicketEvent
    rules = await kind_rules(db, tenant_id)
    ack = datetime.timedelta(hours=float((await get_setting(db, tenant_id, "governance"))["ackHours"]))
    complaint = await request_type_is(db, tenant_id, "COMPLAINT")
    now = min(utcnow(), end)
    out: List[Fact] = []

    def where(category: str, ward: Optional[str], department: Optional[str], channel: Optional[str], officer: Optional[str]) -> Dict[str, Optional[str]]:
        rule = rules.get(category)
        return {"ward": ward, "department": department, "service": (rule.module_code if rule else None) or "GRV", "category": category, "channel": channel, "officer": officer}

    def within(at: Optional[datetime.datetime]) -> bool:
        return at is not None and start <= at < end

    given = select(E.ticket_id, func.min(E.at).label("at")).where(E.tenant_id == tenant_id, E.action == "ASSIGNED").group_by(E.ticket_id).subquery()
    moved = exists().where(E.ticket_id == T.id, E.action.in_(("REASSIGNED", "TRANSFERRED")))
    rows = await db.execute(select(T.category_code, T.ward_id, T.department_code, T.channel, T.assigned_to, T.resolved_by, T.created_at, given.c.at, T.sla_due_at, T.resolved_at,
                                   T.resolved_within_sla, T.reopen_count, T.resolution_photo_ref, T.closed_at, T.close_reason, T.rating, T.status, moved)
                            .outerjoin(given, given.c.ticket_id == T.id)
                            .where(T.tenant_id == tenant_id, complaint, T.created_at < end, T.status.not_in(("REJECTED", "MERGED")),
                                   or_(T.created_at >= start, T.resolved_at >= start, T.closed_at >= start, T.status.in_(OPEN_STATES))))
    for cat, ward, dept, channel, holder, fixer, made, first, due, fixed, in_time, reopened, photo, closed, reason, rating, status, was_moved in rows.all():
        d = where(cat, ward, dept, channel, fixer or holder)
        if within(made):
            out.append(("received", 1, d))
            if first is not None and first - made <= ack:
                out.append(("acknowledged", 1, d))
        if within(fixed):
            out += [("fixed", 1, d), ("hours", (fixed - made).total_seconds() / 3600, d)]
            out += [(name, 1, d) for name, yes in (("inTime", in_time), ("firstTime", not was_moved and not reopened), ("evidence", photo)) if yes]
        if within(closed):
            out.append(("closed", 1, d))
            if reason == "NO_RESPONSE":
                out.append(("silent", 1, d))
            elif rating and happiness(rating) != "UNHAPPY":
                out.append(("confirmed", 1, d))
        if status in OPEN_STATES or (fixed is not None and fixed >= end):  # still open when the month ended
            out += [("open", 1, {**d, "officer": holder}), ("openDays", (now - made).total_seconds() / 86400, {**d, "officer": holder})]
            if due < now:
                out.append(("late", 1, {**d, "officer": holder}))

    R = GrvReopen
    for cat, ward, dept, channel, who in (await db.execute(select(R.category_code, R.ward_id, R.department_code, T.channel, R.closed_by).join(T, T.id == R.ticket_id)
                                                          .where(R.tenant_id == tenant_id, R.closed_as == "FIXED", R.at >= start, R.at < end))).all():
        out.append(("reopened", 1, where(cat, ward, dept, channel, who)))
    A = GrvAudit
    for cat, ward, dept, channel, who, result in (await db.execute(select(A.category_code, A.ward_id, A.department_code, T.channel, A.officer, A.result).join(T, T.id == A.ticket_id)
                                                                   .where(A.tenant_id == tenant_id, A.source == "SAMPLE", A.result != "NO_ANSWER", A.at >= start, A.at < end))).all():
        d = where(cat, ward, dept, channel, who)
        out.append(("checked", 1, d))
        if result == "PASSED":
            out.append(("passed", 1, d))

    # every answer to the one question, wherever it was asked
    for cat, ward, dept, channel, who, rating, in_time, reopened in (await db.execute(
            select(T.category_code, T.ward_id, T.department_code, T.channel, T.resolved_by, T.rating, T.resolved_within_sla, T.reopen_count)
            .where(T.tenant_id == tenant_id, T.rating.is_not(None), T.feedback_at >= start, T.feedback_at < end))).all():
        why = "REOPENED" if reopened else "LATE" if in_time is False else "WORK"
        out.append((happiness(rating).lower(), 1, {**where(cat, ward, dept, channel, who), "touch": "COMPLAINT", "why": why}))
    V = GrvTouchRating
    for kind, module, ward, channel, rating in (await db.execute(select(V.kind, V.module_code, V.ward_id, V.channel, V.rating).where(
            V.tenant_id == tenant_id, V.at >= start, V.at < end))).all():
        out.append((happiness(rating).lower(), 1, {"ward": ward, "department": None, "service": module, "category": None, "channel": channel, "officer": None, "touch": kind, "why": None}))
    return out


def tally(facts: List[Fact], by: Optional[str] = None) -> Dict[Optional[str], Counter]:
    """The facts added up: all together (under None), or for each ward, department and so on."""
    out: Dict[Optional[str], Counter] = defaultdict(Counter)
    for name, n, d in facts:
        key = d.get(by) if by else None
        if by is None or key:
            out[key][name] += n
    return out


def pct(part: float, whole: float) -> Optional[float]:
    return round(min(100.0, 100 * part / whole), 1) if whole else None


def answers(c: Counter) -> int:
    return int(c["happy"] + c["neutral"] + c["unhappy"])


def net_happiness(c: Counter) -> Optional[float]:
    """Happy % minus unhappy %: from -100 to 100."""
    n = answers(c)
    return round(100 * (c["happy"] - c["unhappy"]) / n, 1) if n else None


def quality_parts(c: Counter) -> Dict[str, Optional[float]]:
    """The four signs that a fix was a real one. Each is out of 100, and higher is better."""
    back = pct(c["reopened"], c["fixed"])
    return {"confirmed": pct(c["confirmed"], c["closed"]), "notReopened": None if back is None else round(100 - back, 1), "inTime": pct(c["inTime"], c["fixed"]), "audit": pct(c["passed"], c["checked"])}


def mean(values: List[Optional[float]]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 1) if known else None
