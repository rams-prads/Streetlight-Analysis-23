"""
Grievance dashboard (GRV-G26): what is open and late, how fast each department fixes complaints, where they come from (ward by
ward, for the heat map), what they are about, through which channel, the daily trend and how happy citizens are with the work. Also the
"needs your attention" counts on the home page.
"""
import datetime
from collections import Counter, defaultdict
from typing import Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_handoff_models import GrvHandoff
from app.db.grv_models import GrvExtension, GrvGuaranteeCase, GrvTicket, utcnow
from app.db.session import get_read_db
from .common import (
    HAPPINESS, IST, OPEN_STATES, GrvContext, categories, departments, get_setting, grv_context, happiness, ward_centres, ward_maps,
)

router = APIRouter()


def _pct(part: int, whole: int):
    return round(100 * part / whole) if whole else None


@router.get("/dashboard/work")
async def my_work(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Counts for the home page's "needs your attention" list, each with how many are late."""
    now = utcnow()
    scope = [GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter()]

    async def count(*conds):
        return await db.scalar(select(func.count()).select_from(GrvTicket).where(*scope, *conds)) or 0

    late = GrvTicket.sla_due_at < now
    is_open = GrvTicket.status.in_(OPEN_STATES)
    work: Dict[str, Dict[str, int]] = {}
    if ctx.can("ticket.work"):
        work["mine"] = {"count": await count(is_open, GrvTicket.assigned_to == ctx.username),
                        "late": await count(is_open, GrvTicket.assigned_to == ctx.username, late)}
    if not ctx.is_citizen_only:
        work["late"] = {"count": await count(is_open, late), "late": await count(is_open, late)}
    if ctx.can("ticket.assign"):
        work["unassigned"] = {"count": await count(GrvTicket.status == "OPEN"), "late": await count(GrvTicket.status == "OPEN", late)}
        work["repeats"] = {"count": await count(is_open, GrvTicket.possible_duplicate_of.is_not(None)), "late": 0}
        stuck = GrvTicket.id.in_(select(GrvHandoff.ticket_id).where(GrvHandoff.tenant_id == ctx.tenant_id, GrvHandoff.status.in_(("NEEDS_NUMBER", "RETURNED"))))
        work["toHandOver"] = {"count": await count(is_open, stuck), "late": await count(is_open, stuck, late)}
        often = GrvTicket.reopen_count >= (await get_setting(db, ctx.tenant_id, "reopen.flag")).get("ticketTimes", 2)
        work["reopened"] = {"count": await count(is_open, often), "late": await count(is_open, often, late)}
    if ctx.can("ticket.priority"):
        work["vip"] = {"count": await count(is_open, GrvTicket.is_vip.is_(True)), "late": await count(is_open, GrvTicket.is_vip.is_(True), late)}
    if ctx.can("extension.decide"):
        pending = await db.scalar(select(func.count()).select_from(GrvExtension).where(
            GrvExtension.tenant_id == ctx.tenant_id, GrvExtension.status == "PENDING")) or 0
        work["extensions"] = {"count": pending, "late": 0}
    if ctx.can("audit.do"):
        work["checks"] = {"count": await count(GrvTicket.audit_status == "DUE"), "late": 0}
    if not ctx.is_citizen_only:
        work["waitingRating"] = {"count": await count(GrvTicket.status == "RESOLVED"), "late": 0}
    if ctx.can("guarantee.decide"):
        work["guarantee"] = {"count": await db.scalar(select(func.count()).select_from(GrvGuaranteeCase).where(
            GrvGuaranteeCase.tenant_id == ctx.tenant_id, GrvGuaranteeCase.status == "TO_DECIDE")) or 0, "late": 0}
    if ctx.can("referral.manage"):
        from .referrals import letters_due
        work["letters"] = {"count": len(await letters_due(db, ctx.tenant_id)), "late": 0}
    if ctx.can("hotspot.view"):
        from .hotspots import hotspot_work
        work.update(await hotspot_work(db, ctx))
    if ctx.can("suggestion.view"):
        from .suggestions import suggestion_work
        work.update(await suggestion_work(db, ctx))
    if ctx.can("knowledge.manage"):
        from .knowledge import knowledge_work
        work.update(await knowledge_work(db, ctx))
    from .petitions import petition_work
    work.update(await petition_work(db, ctx))
    from .rti import rti_work
    work.update(await rti_work(db, ctx))
    return work


@router.get("/dashboard")
async def dashboard(days: int = Query(30, ge=7, le=365), department_code: str = Query("", alias="departmentCode"),
                    ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("dashboard.view")
    now = utcnow()
    since = now - datetime.timedelta(days=days)
    stmt = select(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter(), GrvTicket.status != "MERGED")
    if department_code:
        stmt = stmt.where(GrvTicket.department_code == department_code.upper())
    tickets = (await db.execute(stmt)).scalars().all()
    depts = await departments(db, ctx.tenant_id)
    cats = await categories(db, ctx.tenant_id)
    wards = await ward_maps(db, ctx.tenant_id)
    centres = await ward_centres(db, ctx.tenant_id)

    open_ = [t for t in tickets if t.status in OPEN_STATES]
    late = [t for t in open_ if now > t.sla_due_at]
    received = [t for t in tickets if t.created_at >= since]
    resolved = [t for t in tickets if t.resolved_at and t.resolved_at >= since]
    in_time = [t for t in resolved if t.resolved_within_sla]
    rated = [t for t in tickets if t.rating and t.feedback_at and t.feedback_at >= since]
    fix_hours = [(t.resolved_at - t.created_at).total_seconds() / 3600 for t in resolved]

    def avg(xs):
        return round(sum(xs) / len(xs), 1) if xs else None

    by_dept = []
    for d in depts.values():
        mine = [t for t in tickets if t.department_code == d.code]
        if not mine and not d.is_active:
            continue
        r = [t for t in mine if t.resolved_at and t.resolved_at >= since]
        by_dept.append({
            "code": d.code, "nameEn": d.name_en, "nameTe": d.name_te,
            "open": sum(t.status in OPEN_STATES for t in mine), "late": sum(t.status in OPEN_STATES and now > t.sla_due_at for t in mine),
            "received": sum(t.created_at >= since for t in mine), "resolved": len(r),
            "withinLimitPct": _pct(sum(bool(t.resolved_within_sla) for t in r), len(r)),
            "happyPct": _pct(sum(t.department_code == d.code and happiness(t.rating) == "HAPPY" for t in rated),
                             sum(t.department_code == d.code for t in rated)),
            "avgHoursToFix": avg([(t.resolved_at - t.created_at).total_seconds() / 3600 for t in r]),
        })
    by_dept.sort(key=lambda x: (-x["late"], -x["open"]))

    ward_rows = []
    for wid, w in wards.items():
        mine = [t for t in tickets if t.ward_id == wid]
        rec = sum(t.created_at >= since for t in mine)
        op = sum(t.status in OPEN_STATES for t in mine)
        if not mine:
            continue
        c = centres.get(wid)
        ward_rows.append({"wardId": wid, "wardNumber": w["wardNumber"], "wardName": w["wardName"], "zoneName": w["zoneName"],
                          "received": rec, "open": op, "late": sum(t.status in OPEN_STATES and now > t.sla_due_at for t in mine),
                          "latitude": c[1] if c else None, "longitude": c[0] if c else None})
    ward_rows.sort(key=lambda x: x["wardNumber"])

    cat_count = Counter(t.category_code for t in received)
    by_cat = [{"code": code, "nameEn": cats[code].name_en if code in cats else code, "nameTe": cats[code].name_te if code in cats else None,
               "departmentCode": cats[code].department_code if code in cats else None, "received": n,
               "open": sum(t.category_code == code and t.status in OPEN_STATES for t in tickets)}
              for code, n in cat_count.most_common(10)]

    channel_count = Counter(t.channel for t in received)
    trend_days = min(days, 90)
    start = (now + IST).date() - datetime.timedelta(days=trend_days - 1)
    rec_by_day, res_by_day = defaultdict(int), defaultdict(int)
    for t in tickets:
        rec_by_day[(t.created_at + IST).date()] += 1
        if t.resolved_at:
            res_by_day[(t.resolved_at + IST).date()] += 1
    trend: List[Dict] = []
    for i in range(trend_days):
        day = start + datetime.timedelta(days=i)
        trend.append({"date": day.isoformat(), "received": rec_by_day.get(day, 0), "resolved": res_by_day.get(day, 0)})

    levels = Counter(happiness(t.rating) for t in rated)
    return {
        "days": days, "scope": "city" if ctx.city_wide else "department",
        "figures": {
            "open": len(open_), "late": len(late), "received": len(received), "resolved": len(resolved),
            "withinLimitPct": _pct(len(in_time), len(resolved)), "ratedCount": len(rated),
            "happyPct": _pct(levels["HAPPY"], len(rated)), "unhappyPct": _pct(levels["UNHAPPY"], len(rated)),
            "noFeedback": sum(t.close_reason == "NO_RESPONSE" and t.closed_at is not None and t.closed_at >= since for t in tickets),
            "avgHoursToFix": avg(fix_hours), "reopened": sum(1 for t in received if t.reopen_count),
            "vipOpen": sum(1 for t in open_ if t.is_vip), "escalated": sum(1 for t in open_ if t.escalation_level),
        },
        "departments": by_dept,
        "wards": ward_rows,
        "categories": by_cat,
        "channels": [{"channel": ch, "count": n} for ch, n in channel_count.most_common()],
        "trend": trend,
        "ratings": [{"level": level, "count": levels[level]} for level in HAPPINESS],
    }
