"""The fire cell's figures: what waits today, for the dashboard, and what was done between two days, for the report (SRS FNC-FR-017)."""
import datetime
from collections import Counter
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncAudit, FncBuilding, FncCase, FncFinding, FncFire, FncMessage, FncNotice, FncVisit
from app.db.session import get_read_db

from .more import finding_json, more_of
from .rules import GRADES, LASTING, Ctx, decision_due, fnc_ctx, need_staff, settings_of

router = APIRouter()
STAGES = ("FEE_DUE", "SCRUTINY", "INSPECTION")


async def _n(db: AsyncSession, model: Any, tenant_id: str, *where: Any) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id, *where)) or 0


async def standing(db: AsyncSession, s: Dict[str, Any], tenant_id: str, apps: List[FncApplication]) -> Dict[str, Any]:
    """The part of the dashboard about buildings that stand. `apps`: every application, loaded already."""
    B, F, V, X, C, A, day, now = FncBuilding, FncFinding, FncVisit, FncAudit, FncCase, FncApplication, today(), utcnow()
    on, todo = B.state != "GONE", V.state.in_(("DUE", "RETURNED"))
    covered = exists().where(and_(A.tenant_id == B.tenant_id, A.app_no == B.app_no, A.status == "ISSUED", A.valid_until >= now))
    more = await more_of(db, tenant_id, [a.app_no for a in apps if a.status in STAGES])
    stages = []
    for k in STAGES:
        rows = [a for a in apps if a.status == k]
        left = [(due - now).total_seconds() / 86400 for a in rows if (due := decision_due(s, a, more[a.app_no].waited(now))) is not None and a.deficiency_due_at is None]
        stages.append({"status": k, "count": len(rows), "late": sum(d < 0 for d in left), "soon": sum(0 <= d <= 2 for d in left), "asked": sum(more[a.app_no].question is not None for a in rows)})
    worst = (await db.execute(select(F, B).join(B, and_(B.tenant_id == F.tenant_id, B.building_no == F.building_no)).where(F.tenant_id == tenant_id, F.state == "OPEN", F.due_on < day).order_by(F.due_on).limit(6))).all()
    grades = dict((await db.execute(select(B.grade, func.count()).where(B.tenant_id == tenant_id, on).group_by(B.grade))).all())
    return {
        "buildings": await _n(db, B, tenant_id, on), "withoutNoc": await _n(db, B, tenant_id, on, ~covered), "grades": [{"grade": g, "count": grades.get(g, 0)} for g in GRADES],
        "visitsDue": await _n(db, V, tenant_id, todo), "visitsLate": await _n(db, V, tenant_id, todo, V.due_on < day), "toAccept": await _n(db, V, tenant_id, V.state == "REPORTED", V.purpose != "APPLICATION") + await _n(db, X, tenant_id, X.state == "REPORTED"),
        "missing": await _n(db, F, tenant_id, F.state != "CLOSED"), "missingLate": await _n(db, F, tenant_id, F.state == "OPEN", F.due_on < day), "saidFixed": await _n(db, F, tenant_id, F.state == "FIXED"),
        "auditsDue": await _n(db, B, tenant_id, on, B.audit_due <= day), "auditsOut": await _n(db, X, tenant_id, X.state.in_(("ASKED", "RETURNED"))), "cases": await _n(db, C, tenant_id, C.state != "CLOSED"), "sealed": await _n(db, C, tenant_id, C.state == "SEALED"),
        "fires": await _n(db, FncFire, tenant_id, FncFire.at >= now - datetime.timedelta(days=365)), "firesToReview": await _n(db, FncFire, tenant_id, FncFire.state == "REVIEW"),
        "events": sum(a.kind == "EVENT" and a.status == "ISSUED" and a.valid_until is not None and a.valid_until >= now for a in apps), "stages": stages,
        "worst": [{**finding_json(f), "name": b.name, "address": b.address, "grade": b.grade} for f, b in worst]}


@router.get("/report")
async def report(from_: Optional[datetime.date] = Query(None, alias="from"), to: Optional[datetime.date] = Query(None), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """What was done between two days, both included. Without them, this financial year so far."""
    need_staff(ctx)
    day, t = today(), ctx.tenant_id
    end = to or day
    start = from_ or datetime.date(end.year if end.month > 3 else end.year - 1, 4, 1)
    if start > end or (end - start).days > 1100:
        raise bad_request("Choose a first day before the last one, at most three years apart.")
    s, A, V, F, X, C, W = await settings_of(db, t), FncApplication, FncVisit, FncFinding, FncAudit, FncCase, FncFire
    a0, a1 = datetime.datetime.combine(start, datetime.time.min), datetime.datetime.combine(end + datetime.timedelta(days=1), datetime.time.min)

    def within(x: Any) -> bool:
        return x is not None and a0 <= x < a1
    apps = (await db.execute(select(A).where(A.tenant_id == t, A.created_at < a1))).scalars().all()
    more = await more_of(db, t, [a.app_no for a in apps if within(a.issued_at)])
    kinds = []
    for k in ("PROVISIONAL", "FINAL", "RENEWAL", "ESTABLISHMENT", "EVENT"):
        rows = [a for a in apps if a.kind == k]
        given = [a for a in rows if within(a.issued_at) and a.fee_paid_at]
        dues = [(a, decision_due(s, a, more[a.app_no].waited(a.issued_at))) for a in given]
        timed = [a.issued_at <= due for a, due in dues if due is not None]
        kinds.append({"kind": k, "received": sum(within(a.created_at) for a in rows), "issued": sum(within(a.issued_at) for a in rows), "rejected": sum(a.status == "REJECTED" and within(a.updated_at) for a in rows), "inTimePct": round(100 * sum(timed) / len(timed)) if timed else None,
                      "avgDays": round(sum((a.issued_at - a.fee_paid_at).total_seconds() for a in given) / 86400 / len(given), 1) if given else None, "fees": sum((Decimal(a.fee or 0) for a in rows if within(a.fee_paid_at)), Decimal("0"))})
    lasting = [a for a in apps if a.kind in LASTING and a.valid_until is not None and a.issued_at is not None]
    fires = (await db.execute(select(W).where(W.tenant_id == t, W.at >= a0, W.at < a1))).scalars().all()
    names = {c["code"]: c["en"] for c in s["fires"]["causes"]}
    reached = [(x.reached_at - x.at).total_seconds() / 60 for x in fires if x.reached_at]
    measures = (await db.execute(select(F.en, func.count()).where(F.tenant_id == t, F.found_on >= start, F.found_on <= end).group_by(F.en).order_by(func.count().desc()).limit(8))).all()
    return {
        "from": start, "to": end, "kinds": kinds, "ended": sum(within(a.valid_until) and a.valid_until < utcnow() for a in lasting), "renewed": sum(a.kind == "RENEWAL" and within(a.issued_at) for a in apps),
        "reminders": await _n(db, FncMessage, t, FncMessage.template == "NOC_ENDING", FncMessage.at >= a0, FncMessage.at < a1),
        "visits": [{"purpose": p, "count": await _n(db, V, t, V.purpose == p, V.at >= a0, V.at < a1)} for p in ("APPLICATION", "PERIODIC", "RECHECK", "AFTER_FIRE")],
        "measures": {"found": await _n(db, F, t, F.found_on >= start, F.found_on <= end), "closed": await _n(db, F, t, F.closed_at >= a0, F.closed_at < a1), "often": [{"en": en, "count": n} for en, n in measures]},
        "audits": {"asked": await _n(db, X, t, X.asked_at >= a0, X.asked_at < a1), "accepted": await _n(db, X, t, X.state == "ACCEPTED", X.decided_at >= a0, X.decided_at < a1)},
        "action": {"opened": await _n(db, C, t, C.opened_at >= a0, C.opened_at < a1), "notices": await _n(db, FncNotice, t, FncNotice.given_at >= a0, FncNotice.given_at < a1), "ordered": await _n(db, C, t, C.ordered_at >= a0, C.ordered_at < a1),
                   "sealed": await _n(db, C, t, C.sealed_at >= a0, C.sealed_at < a1), "closed": await _n(db, C, t, C.closed_at >= a0, C.closed_at < a1)},
        "fires": {"count": len(fires), "hurt": sum(x.hurt for x in fires), "died": sum(x.died for x in fires), "loss": sum((x.loss or Decimal("0") for x in fires), Decimal("0")), "withoutNoc": sum(x.noc_then in ("NONE", "ENDED", "WITHDRAWN") for x in fires),
                  "minutesToReach": round(sum(reached) / len(reached), 1) if reached else None, "causes": [{"en": names.get(c, c), "count": n} for c, n in Counter(x.cause for x in fires).most_common()]},
        "fees": sum((k["fees"] for k in kinds), Decimal("0"))}
