"""
Water's performance on one page (SRS WTR-FR-031): demand, collection and balance split into arrears, current and surcharge, metering,
losses by DMA, whether connections and calls keep their time limits, collection efficiency and the largest dues.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import money
from app.db.session import get_read_db
from app.db.water_call_models import WaterCall
from app.db.water_models import WaterApplication, WaterComplaint, WaterConnection, WaterLedger, utcnow
from app.db.water_network_models import WaterBalance, WaterConnectionPlace
from .arrears import arrears_ageing
from .calls import call_types
from .common import DUES_BUCKETS, WaterAPIRoute, WaterContext, get_setting, loads, local_day_start_utc, ward_maps, water_context
from .losses import balance_dicts
from .network import area_brief, areas_of
from .reports import DEMAND_TYPES, _efficiency, _period, _require_reports, dcb_by_ward

router = APIRouter(route_class=WaterAPIRoute)

HEADS = (("ARREAR", "Arrears"), ("CURRENT", "Current"), ("PENALTY", "Surcharge"), ("FEE", "Fees"))


def _share(part: int, whole: int) -> Optional[float]:
    return round(part / whole * 100, 1) if whole else None


async def _dcb(db: AsyncSession, ctx: WaterContext, start: datetime.date, end: datetime.date) -> Dict[str, Any]:
    """Each head's own movement. A bill unpaid past its date moves from current to arrears: those moves are in 'adjustments' and cancel out."""
    L = WaterLedger
    inside = and_(L.entry_date >= start, L.entry_date <= end)
    total = lambda cond: func.coalesce(func.sum(case((cond, L.amount), else_=0)), 0)  # noqa: E731
    rows = {r[0]: r[1:] for r in (await db.execute(select(L.bucket, total(L.entry_date < start), total(and_(inside, L.txn_type.in_(DEMAND_TYPES))), total(and_(inside, L.txn_type == "PAYMENT")), total(inside)).where(
        L.tenant_id == ctx.tenant_id, L.connection_id.is_not(None), L.bucket.in_(DUES_BUCKETS), ctx.ward_filter(L.ward_id), L.entry_date <= end).group_by(L.bucket))).all()}
    out, sums = [], [Decimal("0")] * 5
    for code, name in [*HEADS, *((b, b.replace("_", " ").capitalize()) for b in rows if b not in dict(HEADS))]:
        opening, demand, paid, moved = (money(x) for x in rows.get(code, (0, 0, 0, 0)))
        line = [opening, demand, -paid, money(moved - demand - paid), money(opening + moved)]
        sums = [a + b for a, b in zip(sums, line)]
        out.append({"code": code, "name": name, **dict(zip(("opening", "demand", "collection", "adjustments", "closing"), map(str, line)))})
    return {"rows": out, "total": dict(zip(("opening", "demand", "collection", "adjustments", "closing"), map(str, sums))), "efficiencyPercent": _efficiency(sums[2], sums[0], sums[1])}


async def _connections(db: AsyncSession, ctx: WaterContext, start: datetime.datetime, end: datetime.datetime) -> Dict[str, Any]:
    """Applications finished in the period against the time all their steps are allowed, and those now past a step's time."""
    A, kinds = WaterApplication, await get_setting(db, ctx.tenant_id, "performance.connectionTypes")
    rows = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.app_type.in_(kinds), ctx.ward_filter(A.ward_id)))).scalars().all()
    done, within, took, waiting, late, now = 0, 0, [], 0, 0, utcnow()
    for a in rows:
        steps = [s for s in loads(a.steps_json, []) if s.get("startedAt")]
        if a.status == "COMPLETED" and a.completed_at and start <= a.completed_at < end:
            done += 1
            hours = (a.completed_at - a.created_at).total_seconds() / 3600
            took.append(hours)
            within += hours <= sum(float(s.get("slaHours", 48)) for s in steps)
        elif a.status == "IN_PROGRESS":
            waiting += 1
            step = next((s for s in steps if s.get("status") == "CURRENT" and s.get("dueAt")), None)
            late += bool(step and datetime.datetime.fromisoformat(step["dueAt"]) < now)
    return {"done": done, "within": within, "withinPercent": _share(within, done), "averageDays": round(sum(took) / len(took) / 24, 1) if took else None, "waiting": waiting, "late": late}


async def _calls(db: AsyncSession, ctx: WaterContext, start: datetime.datetime, end: datetime.datetime) -> Dict[str, Any]:
    """Calls for service that came in the period: finished in time, or late whether finished or not."""
    C, now, kinds = WaterComplaint, utcnow(), await call_types(db, ctx.tenant_id)
    groups: Dict[str, List[Any]] = {}
    for c, call in (await db.execute(select(C, WaterCall).join(WaterCall, WaterCall.complaint_id == C.id).where(C.tenant_id == ctx.tenant_id, C.created_at >= start, C.created_at < end,
                                                                                                                ctx.ward_filter(C.ward_id), WaterCall.returned.is_(False)))).all():
        groups.setdefault(call.call_code, []).append(c)
    rows = []
    for code, found in groups.items():
        closed = [c for c in found if c.closed_at]
        within, late = sum(1 for c in closed if c.closed_at <= c.sla_due_at), sum(1 for c in found if (c.closed_at or now) > c.sla_due_at)
        kind = kinds.get(code)
        rows.append({"callCode": code, "nameEn": kind.name_en if kind else code, "nameTe": kind.name_te if kind else None, "allowedHours": kind.resolve_hours if kind else None, "calls": len(found),
                     "closed": len(closed), "within": within, "late": late, "withinPercent": _share(within, within + late),
                     "averageHours": round(sum((c.closed_at - c.created_at).total_seconds() for c in closed) / len(closed) / 3600, 1) if closed else None})
    rows.sort(key=lambda r: (-r["calls"], r["nameEn"]))
    within, late = sum(r["within"] for r in rows), sum(r["late"] for r in rows)
    return {"rows": rows, "calls": sum(r["calls"] for r in rows), "within": within, "late": late, "withinPercent": _share(within, within + late)}


@router.get("/performance")
async def performance(date_from: Optional[datetime.date] = Query(None, alias="from"), date_to: Optional[datetime.date] = Query(None, alias="to"),
                      ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    _require_reports(ctx)
    start, end = _period(date_from, date_to)
    first, after = local_day_start_utc(start), local_day_start_utc(end + datetime.timedelta(days=1))
    areas, (wards, _), P, C = await areas_of(db, ctx.tenant_id), await ward_maps(db, ctx.tenant_id), WaterConnectionPlace, WaterConnection
    meters: Dict[Optional[str], List[int]] = {}
    for dma_id, metered, n in (await db.execute(select(P.dma_id, C.is_metered, func.count()).select_from(C).outerjoin(P, P.connection_id == C.id).where(
            C.tenant_id == ctx.tenant_id, C.status != "CLOSED", ctx.ward_filter(C.ward_id)).group_by(P.dma_id, C.is_metered))).all():
        row = meters.setdefault(dma_id if dma_id in areas else None, [0, 0])
        row[0] += n
        row[1] += n if metered else 0
    total, metered = sum(r[0] for r in meters.values()), sum(r[1] for r in meters.values())
    month = await db.scalar(select(func.max(WaterBalance.month)).where(WaterBalance.tenant_id == ctx.tenant_id, WaterBalance.loss_percent.is_not(None), WaterBalance.month <= end.strftime("%Y-%m")))
    losses = [r for r in await balance_dicts(db, ctx.tenant_id, (await db.execute(select(WaterBalance).where(WaterBalance.tenant_id == ctx.tenant_id, WaterBalance.month == month))).scalars().all())
              if r["kind"] == "DMA"] if month else []
    owed = await arrears_ageing(ward_id=None, min_due=0, search=None, skip=0, limit=10, ctx=ctx, db=db)
    by_ward = await dcb_by_ward(db, ctx, start, end)
    return {
        "from": start, "to": end, "dcb": await _dcb(db, ctx, start, end),
        "metering": {"connections": total, "metered": metered, "percent": _share(metered, total),
                     "byDma": sorted(({"dma": area_brief(areas.get(k or "")), "connections": n, "metered": m, "percent": _share(m, n)} for k, (n, m) in meters.items()),
                                     key=lambda r: (r["dma"] is None, r["percent"] or 0))},
        "losses": {"month": month, "rows": losses, "alertPercent": (await get_setting(db, ctx.tenant_id, "losses.rule")).get("alertPercent", 20)},
        "connectionSla": await _connections(db, ctx, first, after), "callSla": await _calls(db, ctx, first, after),
        "efficiencyByWard": sorted(({"wardNumber": wards.get(w, {}).get("wardNumber"), "wardName": wards.get(w, {}).get("wardName"), "demand": str(money(r["opening"] + r["demand"])),
                                     "collection": str(r["collection"]), "percent": _efficiency(r["collection"], r["opening"], r["demand"])} for w, r in by_ward.items()),
                                   key=lambda r: (r["percent"] is None, r["percent"] or 0)),
        "defaulters": owed["defaulters"]["items"], "defaulterCount": owed["defaulterCount"],
    }
