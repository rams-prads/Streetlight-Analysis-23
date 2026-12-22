"""
Quality checks on closed complaints (SRS GRV-FR-019). At the start of each month a random sample of the complaints closed in the
month before is drawn; each is checked again by a phone call or a visit, and the results are scored by officer, by ward and by
kind of complaint. Complaints the citizen is unhappy with, and those that failed a check before, are always checked as well, but
the score counts the random sample only, so it stays a fair picture of all the work.
"""
import datetime
import math
import random
from collections import defaultdict
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvAudit, GrvAuditDraw, GrvReopen, GrvTicket, utcnow
from app.db.session import get_read_db
from .common import (
    IST, GrvContext, categories, departments, dumps, get_setting, grv_context, happiness, loads, page, people, short_name, ward_maps,
)
from .reopening import reopen_counts

router = APIRouter()


def month_start(now: datetime.datetime, back: int = 0) -> datetime.datetime:
    """The first moment of the city's calendar month, some months back, as the UTC the database keeps."""
    local = now + IST
    index = local.year * 12 + local.month - 1 - back
    return datetime.datetime(index // 12, index % 12 + 1, 1) - IST


async def draw_sample(db: AsyncSession, tenant_id: str, actor: str, start: datetime.datetime, end: datetime.datetime) -> int:
    """Picks the month's random sample, once. Returns how many complaints were picked (0 when it was already drawn)."""
    month = (start + IST).strftime("%Y-%m")
    if await db.scalar(select(GrvAuditDraw.id).where(GrvAuditDraw.tenant_id == tenant_id, GrvAuditDraw.month == month)):
        return 0
    closed = (await db.execute(select(GrvTicket).where(
        GrvTicket.tenant_id == tenant_id, GrvTicket.status == "CLOSED", GrvTicket.close_reason.in_(["RATED", "NO_RESPONSE"]),
        GrvTicket.closed_at >= start, GrvTicket.closed_at < end).order_by(GrvTicket.ticket_no))).scalars().all()
    rule = await get_setting(db, tenant_id, "audit")
    size = max(math.ceil(len(closed) * min(float(rule["samplePercent"]), 100) / 100), int(rule["sampleMinimum"]))
    # drawn from every closed complaint, also those already waiting for a check because the citizen is unhappy: leaving them out
    # would make the score look better than the work is
    waiting = [t for t in closed if t.audit_status in (None, "DUE")]
    picked = random.SystemRandom().sample(waiting, min(size, len(waiting)))
    try:
        async with db.begin_nested():
            db.add(GrvAuditDraw(tenant_id=tenant_id, month=month, population=len(closed), picked_json=dumps(sorted(t.id for t in picked)),
                                drawn_by=actor))
    except IntegrityError:  # another server drew it at the same moment
        return 0
    for t in picked:
        t.audit_status = "DUE"
    return len(picked)


async def draw_last_month(db: AsyncSession, tenant_id: str, actor: str) -> int:
    now = utcnow()
    return await draw_sample(db, tenant_id, actor, month_start(now, 1), month_start(now))


async def record_check(db: AsyncSession, ctx: GrvContext, t: GrvTicket, method: str, result: str, remark: Optional[str]) -> GrvAudit:
    """Keeps one check with the reason it was made. Called before a failed check reopens the complaint."""
    drawn = (await db.execute(select(GrvAuditDraw.picked_json).where(GrvAuditDraw.tenant_id == t.tenant_id)
                              .order_by(GrvAuditDraw.month.desc()).limit(12))).scalars().all()
    failed_before = await db.scalar(select(GrvAudit.id).where(GrvAudit.ticket_id == t.id, GrvAudit.result == "FAILED").limit(1))
    if failed_before:
        source = "RECHECK"
    elif any(t.id in loads(p, []) for p in drawn):
        source = "SAMPLE"
    else:
        source = "UNHAPPY" if happiness(t.rating) == "UNHAPPY" else "CHOSEN"
    row = GrvAudit(tenant_id=t.tenant_id, ticket_id=t.id, work_round=t.reopen_count, source=source, method=method, result=result, remark=remark,
                   officer=t.resolved_by, department_code=t.department_code, category_code=t.category_code, ward_id=t.ward_id,
                   audited_by=ctx.username, at=utcnow())
    db.add(row)
    await db.flush()
    return row


def _pct(part: int, whole: int) -> Optional[int]:
    return round(100 * part / whole) if whole else None


@router.get("/quality/summary")
async def quality_summary(days: int = Query(90, ge=7, le=365), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The latest sample and how far its checks have come, and the score over the period."""
    ctx.require("dashboard.view")
    draw = await db.scalar(select(GrvAuditDraw).where(GrvAuditDraw.tenant_id == ctx.tenant_id).order_by(GrvAuditDraw.month.desc()).limit(1))
    latest = None
    if draw is not None:
        ids = loads(draw.picked_json, [])
        done = await db.scalar(select(func.count(func.distinct(GrvAudit.ticket_id))).where(
            GrvAudit.tenant_id == ctx.tenant_id, GrvAudit.ticket_id.in_(ids), GrvAudit.result != "NO_ANSWER")) if ids else 0
        latest = {"month": draw.month, "population": draw.population, "picked": len(ids), "checked": done or 0, "drawnAt": draw.drawn_at}
    since = utcnow() - datetime.timedelta(days=days)
    rows = (await db.execute(select(GrvAudit.source, GrvAudit.method, GrvAudit.result, func.count()).join(GrvTicket, GrvTicket.id == GrvAudit.ticket_id)
                             .where(GrvAudit.tenant_id == ctx.tenant_id, GrvAudit.at >= since, ctx.ticket_filter())
                             .group_by(GrvAudit.source, GrvAudit.method, GrvAudit.result))).all()

    def total(**want: str) -> int:
        return sum(n for s, m, r, n in rows if all({"source": s, "method": m, "result": r}[k] == v for k, v in want.items()))

    sampled = total(source="SAMPLE", result="PASSED"), total(source="SAMPLE", result="FAILED")
    due = await db.scalar(select(func.count()).select_from(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter(),
                                                                             GrvTicket.audit_status == "DUE")) or 0
    return {"days": days, "latest": latest, "due": due, "score": _pct(sampled[0], sum(sampled)), "sampleChecked": sum(sampled),
            "checked": total(result="PASSED") + total(result="FAILED"), "failed": total(result="FAILED"),
            "byCall": sum(total(method="CALL", result=r) for r in ("PASSED", "FAILED")),
            "byVisit": sum(total(method="VISIT", result=r) for r in ("PASSED", "FAILED")), "noAnswer": total(result="NO_ANSWER")}


@router.get("/quality/scores")
async def quality_scores(by: Literal["officer", "ward", "category"] = Query("officer"), days: int = Query(90, ge=7, le=365),
                         search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Each officer, ward or kind of complaint: how much was fixed, how it scored in the random checks, and how often it came back."""
    ctx.require("dashboard.view")
    since = utcnow() - datetime.timedelta(days=days)
    ticket_col, audit_col, reopen_col = {
        "officer": (GrvTicket.resolved_by, GrvAudit.officer, GrvReopen.closed_by),
        "ward": (GrvTicket.ward_id, GrvAudit.ward_id, GrvReopen.ward_id),
        "category": (GrvTicket.category_code, GrvAudit.category_code, GrvReopen.category_code),
    }[by]
    rows: Dict[str, Dict[str, int]] = defaultdict(lambda: {"fixed": 0, "sampleChecked": 0, "samplePassed": 0, "otherChecked": 0, "otherPassed": 0,
                                                           "reopened": 0})
    for key, n in (await db.execute(select(ticket_col, func.count()).where(
            GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter(), GrvTicket.resolved_at >= since, ticket_col.is_not(None))
            .group_by(ticket_col))).all():
        rows[key]["fixed"] = n
    for key, source, result, n in (await db.execute(select(audit_col, GrvAudit.source, GrvAudit.result, func.count())
            .join(GrvTicket, GrvTicket.id == GrvAudit.ticket_id)
            .where(GrvAudit.tenant_id == ctx.tenant_id, ctx.ticket_filter(), GrvAudit.at >= since, GrvAudit.result != "NO_ANSWER", audit_col.is_not(None))
            .group_by(audit_col, GrvAudit.source, GrvAudit.result))).all():
        kind = "sample" if source == "SAMPLE" else "other"
        rows[key][f"{kind}Checked"] += n
        if result == "PASSED":
            rows[key][f"{kind}Passed"] += n
    for key, n in (await db.execute(select(reopen_col, func.count()).join(GrvTicket, GrvTicket.id == GrvReopen.ticket_id)
            .where(GrvReopen.tenant_id == ctx.tenant_id, ctx.ticket_filter(), GrvReopen.at >= since, reopen_col.is_not(None)).group_by(reopen_col))).all():
        rows[key]["reopened"] = n

    rule = await get_setting(db, ctx.tenant_id, "reopen.flag")
    limit_for = {"officer": rule["officerTimes"], "category": rule["categoryTimes"]}.get(by)
    often = await reopen_counts(db, ctx.tenant_id, reopen_col, rule["days"]) if limit_for else {}
    names = await _names(db, ctx.tenant_id, by, list(rows))
    items: List[Dict[str, Any]] = []
    for key, r in rows.items():
        name_en, name_te, note = names.get(key, (key, None, None))
        items.append({"key": key, "nameEn": name_en, "nameTe": name_te, "note": note, **r, "score": _pct(r["samplePassed"], r["sampleChecked"]),
                      "flagged": bool(limit_for) and often.get(key, 0) >= limit_for})
    text = (search or "").strip().lower()
    if text:
        items = [x for x in items if text in f"{x['nameEn']} {x['nameTe'] or ''} {x['note'] or ''}".lower()]
    # what needs looking at first: flagged, then the lowest score, then the most reopened
    items.sort(key=lambda x: (not x["flagged"], x["score"] if x["score"] is not None else 101, -x["reopened"], -x["fixed"], x["nameEn"]))
    return page(items[skip:skip + limit], len(items), skip, limit)


async def _names(db: AsyncSession, tenant_id: str, by: str, keys: List[str]) -> Dict[str, Tuple[str, Optional[str], Optional[str]]]:
    """key -> English name, Telugu name, and a second line that tells similar ones apart."""
    if by == "ward":
        return {k: (f"Ward {w['wardNumber']} \u00b7 {w['wardName']}", None, w["zoneName"]) for k, w in (await ward_maps(db, tenant_id)).items()}
    depts = await departments(db, tenant_id)
    if by == "category":
        cats = await categories(db, tenant_id)
        return {k: (c.name_en, c.name_te, depts[c.department_code].name_en if c.department_code in depts else None) for k, c in cats.items()}
    full = await people(db, keys)
    return {k: (short_name(full.get(k)) or k, None, full[k].split(" (", 1)[1].rstrip(")") if " (" in (full.get(k) or "") else None) for k in keys}
