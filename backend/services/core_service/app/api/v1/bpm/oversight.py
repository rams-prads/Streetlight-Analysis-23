"""
Looking over Building Permissions (SRS BPM-FR-018, BPM-FR-019): the report for a period (days to a permit by kind of building, how long each department takes,
changes to the plan, what was collected), and the public register of permits and occupancy certificates with its map. The register never names an owner.
"""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmLedger, BpmNocRequest
from app.db.models import Tenant
from app.db.session import get_read_db

from .money import PARTS
from .more import loads, more_of, paused
from .rules import DEEMED_BY, Ctx, bpm_ctx, iso, need_staff, settings_of

router = APIRouter()
DAY = datetime.timedelta(days=1)


def _mean(values: List[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if values else None


def _days(a: Any, b: Any) -> float:
    return max(0.0, (b - a).total_seconds() / 86400)


@router.get("/report")
async def report(from_: Optional[datetime.date] = Query(None, alias="from"), to: Optional[datetime.date] = Query(None), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """Everything here counts what happened between the two days; without them, the financial year so far."""
    need_staff(ctx)
    end = to or today()
    start = from_ or datetime.date(end.year if end.month > 3 else end.year - 1, 4, 1)
    if start > end:
        raise bad_request("The first day has to come before the last.")
    s, t, now = await settings_of(db, ctx.tenant_id), ctx.tenant_id, utcnow()
    # the city's days, on times kept in UTC
    lo, hi = datetime.datetime.combine(start, datetime.time.min) - BUSINESS_UTC_OFFSET, datetime.datetime.combine(end + DAY, datetime.time.min) - BUSINESS_UTC_OFFSET

    def within(at: Optional[datetime.datetime]) -> bool:
        return at is not None and lo <= at < hi

    apps = (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == t))).scalars().all()
    more = await more_of(db, t, [a.app_no for a in apps])
    kinds = []
    for u in s["uses"]:
        mine = [a for a in apps if a.building_use == u["code"]]
        given = [a for a in mine if within(a.approved_at)]
        row = {"code": u["code"], "en": u["en"], "received": sum(within(a.created_at) for a in mine), "permits": len(given), "deemed": sum(a.approved_by_name == DEEMED_BY for a in given), "refused": sum(a.status == "REJECTED" and within(a.updated_at) for a in mine),
               "certificates": sum(within(c.issued_at) for a in mine for c in more[a.app_no].completions if c.state == "ISSUED"), "open": sum(a.status in ("FEE_DUE", "SCRUTINY", "INSPECTION") for a in mine),
               "building": sum(a.status in ("APPROVED", "CONSTRUCTION") for a in mine),
               # days that were the office's own: the time the applicant had the file is left out
               "avgDays": _mean([max(0.0, _days(a.fee_paid_at, a.approved_at) - paused(more[a.app_no], a.approved_at).total_seconds() / 86400) for a in given if a.route == "SINGLE_WINDOW" and a.fee_paid_at])}
        if any(row[k] for k in ("received", "permits", "refused", "certificates", "open", "building")):
            kinds.append(row)

    offices: Dict[str, Dict[str, Any]] = {}
    for r in (await db.execute(select(BpmNocRequest).where(BpmNocRequest.tenant_id == t, BpmNocRequest.asked_at < hi))).scalars().all():
        if r.state == "CLOSED" or not (within(r.asked_at) or within(r.answered_at) or r.state == "ASKED"):
            continue
        o = offices.setdefault(r.authority, {"authority": r.authority, "asked": 0, "answered": 0, "deemed": 0, "refused": 0, "waiting": 0, "late": 0, "longest": 0, "_took": [], "_allowed": []})
        o["asked"] += within(r.asked_at)
        if r.state == "ASKED":
            o["waiting"] += 1
            if r.due_at < now:
                o["late"] += 1
                o["longest"] = max(o["longest"], (now - r.due_at).days + 1)
        elif within(r.answered_at):
            o["deemed" if r.state == "DEEMED" else "refused" if r.state == "REFUSED" else "answered"] += 1
            if r.state != "DEEMED":
                o["_took"].append(_days(r.asked_at, r.answered_at))
                o["_allowed"].append(r.answered_at <= r.due_at)
    agencies = [{**{k: v for k, v in o.items() if not k.startswith("_")}, "avgDays": _mean(o["_took"]), "inTimePct": round(sum(o["_allowed"]) / len(o["_allowed"]) * 100) if o["_allowed"] else None} for o in offices.values()]
    agencies.sort(key=lambda o: (-o["late"], -(o["avgDays"] or 0)))

    L = BpmLedger
    got = (await db.execute(select(L.component, func.extract("year", L.entry_date), func.extract("month", L.entry_date), func.sum(L.amount)).where(L.tenant_id == t, L.txn_type.in_(("PAYMENT", "REVERSAL")), L.component.in_(list(PARTS)), L.entry_date >= start, L.entry_date <= end)
                            .group_by(L.component, func.extract("year", L.entry_date), func.extract("month", L.entry_date)))).all()
    heads, months = defaultdict(lambda: Decimal("0")), defaultdict(lambda: Decimal("0"))
    for component, y, m, total in got:
        heads[component] -= money(total)
        if component not in ("LABOUR_CESS", "TREE_DEPOSIT"):  # never the city's own money
            months[f"{int(y)}-{int(m):02d}"] -= money(total)
    changed = [y | {"appNo": a.app_no, "projectName": a.project_name} for a in apps for y in loads(a.stages_json, []) if not y["ok"] and start.isoformat() <= y["at"][:10] <= end.isoformat()]
    changed += [{"en": "Final inspection", "deviationPct": max(r["pct"] for r in rows), "penalty": float(c.charge or 0), "at": iso(c.inspected_at), "appNo": a.app_no, "projectName": a.project_name}
                for a in apps for c in more[a.app_no].completions if within(c.inspected_at) for rows in [[r for r in loads(c.deviations_json, []) if r["state"] != "OK"]] if rows]
    changed.sort(key=lambda y: y["at"], reverse=True)
    own = sum((v for k, v in heads.items() if k not in ("LABOUR_CESS", "TREE_DEPOSIT")), Decimal("0"))
    return {"from": start, "to": end, "kinds": kinds, "agencies": agencies, "limitDays": s["routes"]["singleWindowDays"],
            "collected": {"own": own, "cess": heads.get("LABOUR_CESS", Decimal("0")), "held": heads.get("TREE_DEPOSIT", Decimal("0")), "heads": [{"code": k, "en": PARTS[k].en, "amount": v} for k, v in sorted(heads.items(), key=lambda h: -h[1]) if v],
                          "months": [{"month": k, "amount": months[k]} for k in sorted(months)]},
            "deviations": changed[:50], "deviationsTotal": len(changed),
            "changes": {k: sum(c.kind == k and c.state == "DONE" and within(c.decided_at) for x in more.values() for c in x.changes) for k in ("REVISE", "EXTEND", "TRANSFER")}}


# ------------------------------------------------------------------------------------------------
# The public register
# ------------------------------------------------------------------------------------------------

VIEWS = {"PERMIT": "Building allowed", "OC": "Finished, may be lived in", "REGISTERED": "Small house, registered"}


@router.get("/public/register")
async def public_register(tenant: str = Query(..., min_length=2, max_length=50), search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_read_db)):
    """Every permit in force and every finished building, for anyone, with places for the map. No sign-in."""
    A = BpmApplication
    s, city = await settings_of(db, tenant), await db.scalar(select(Tenant.name).where(Tenant.tenant_id == tenant))
    base = select(A).where(A.tenant_id == tenant, A.permit_no.isnot(None), A.status.in_(("APPROVED", "CONSTRUCTION", "OC_ISSUED")))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(A.permit_no.ilike(like), A.oc_no.ilike(like), A.project_name.ilike(like), A.address.ilike(like), A.survey_no.ilike(like)))
    small, done = A.route == "EXEMPT", A.status == "OC_ISSUED"
    views = {"PERMIT": [~small, ~done], "OC": [done], "REGISTERED": [small, ~done]}
    counts = {k: (await paginate(db, base.where(*v), 0, 1))[1] for k, v in views.items()}
    base = base.where(*views[kind]) if kind in views else base
    uses = {u["code"]: u["en"] for u in s["uses"]}

    def of(a: Any) -> str:
        return "OC" if a.status == "OC_ISSUED" else "REGISTERED" if a.route == "EXEMPT" else "PERMIT"

    rows, total = await paginate(db, base.order_by(A.approved_at.desc()), skip, limit)
    pins = (await db.execute(base.where(A.lat.isnot(None), A.lng.isnot(None)).order_by(A.approved_at.desc()).limit(2000))).scalars().all()
    return {**page([{"kind": of(a), "permitNo": a.permit_no, "ocNo": a.oc_no, "projectName": a.project_name, "address": a.address, "wardNo": a.ward_no, "useEn": uses.get(a.building_use, a.building_use), "plotSqm": a.plot_sqm, "floors": a.floors, "heightM": a.height_m,
                     "builtUpSqm": a.built_up_sqm, "approvedAt": iso(a.approved_at), "validUntil": iso(a.valid_until), "ocIssuedAt": iso(a.oc_issued_at), "lat": a.lat, "lng": a.lng} for a, in rows], total, skip, limit),
            "counts": counts, "kinds": [{"code": k, "en": v} for k, v in VIEWS.items()], "cityName": city, "map": [{"permitNo": a.permit_no, "kind": of(a), "name": a.project_name, "lat": a.lat, "lng": a.lng} for a in pins]}
