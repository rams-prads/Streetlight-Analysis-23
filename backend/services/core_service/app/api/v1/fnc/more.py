"""What an application carries besides its row and its fire plan: questions, visits, missing measures, a renewal's or an establishment's papers. Loaded for many
applications at once, so a list costs a few queries, not a few per row."""
import datetime
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import today
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncEstablishment, FncFinding, FncQuery, FncRenewal, FncVisit

from .rules import iso, loads


@dataclass
class More:
    queries: List[FncQuery] = field(default_factory=list)
    visits: List[FncVisit] = field(default_factory=list)
    findings: List[FncFinding] = field(default_factory=list)
    renewal: Optional[FncRenewal] = None
    establishment: Optional[FncEstablishment] = None
    renewed_by: Optional[str] = None   # a renewal of this NOC that was not refused

    @property
    def question(self) -> Optional[FncQuery]:
        return next((q for q in self.queries if q.answered_at is None), None)

    def waited(self, now: datetime.datetime) -> datetime.timedelta:
        return sum(((q.answered_at or now) - q.asked_at for q in self.queries), datetime.timedelta(0))


NOTHING = More()


async def more_of(db: AsyncSession, tenant_id: str, numbers: Iterable[str]) -> Dict[str, More]:
    numbers = list(numbers)
    out: Dict[str, More] = defaultdict(More)
    if not numbers:
        return out
    for model, name, order in ((FncQuery, "queries", FncQuery.asked_at), (FncVisit, "visits", FncVisit.at), (FncFinding, "findings", FncFinding.found_on)):
        for row in (await db.execute(select(model).where(model.tenant_id == tenant_id, model.app_no.in_(numbers)).order_by(order, model.id))).scalars().all():
            getattr(out[row.app_no], name).append(row)
    for model, name in ((FncRenewal, "renewal"), (FncEstablishment, "establishment")):
        for row in (await db.execute(select(model).where(model.tenant_id == tenant_id, model.app_no.in_(numbers)))).scalars().all():
            setattr(out[row.app_no], name, row)
    for old, new in (await db.execute(select(FncRenewal.from_app_no, FncRenewal.app_no).join(FncApplication, FncApplication.app_no == FncRenewal.app_no).where(
            FncRenewal.tenant_id == tenant_id, FncRenewal.from_app_no.in_(numbers), FncApplication.status != "REJECTED"))).all():
        out[old].renewed_by = new
    return out


def finding_json(f: FncFinding) -> Dict[str, Any]:
    day = today()
    return {"id": f.id, "buildingNo": f.building_no, "appNo": f.app_no, "source": f.source, "sourceNo": f.source_no, "code": f.code, "en": f.en, "note": f.note, "photo": f.photo, "foundOn": f.found_on, "dueOn": f.due_on, "state": f.state,
            "late": f.state == "OPEN" and f.due_on < day, "daysLeft": (f.due_on - day).days, "fixedNote": f.fixed_note, "fixedPapers": loads(f.fixed_json, []), "fixedBy": f.fixed_by, "fixedAt": iso(f.fixed_at), "closedBy": f.closed_by,
            "closedAt": iso(f.closed_at)}


def visit_json(v: FncVisit, items: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """`items`: code -> name, to put words to what was looked at."""
    found = loads(v.found_json, {})
    return {"visitNo": v.visit_no, "buildingNo": v.building_no, "appNo": v.app_no, "fireNo": v.fire_no, "purpose": v.purpose, "state": v.state, "why": v.why, "dueOn": v.due_on, "setFor": iso(v.set_for), "person": v.person, "at": iso(v.at),
            "visitLat": v.lat, "visitLng": v.lng, "awayM": v.away_m, "far": v.far, "photos": loads(v.photos_json, []), "remark": v.remark, "decidedBy": v.decided_by, "decidedAt": iso(v.decided_at), "decisionNote": v.decision_note,
            "found": [{"code": k, "en": f.get("en") or (items or {}).get(k, k), "ok": f.get("ok"), "note": f.get("note"), "reading": f.get("reading"), "unit": f.get("unit"), "photo": f.get("photo")} for k, f in found.items()],
            "missing": sum(1 for f in found.values() if f.get("ok") is False)}


def more_json(x: More) -> Dict[str, Any]:
    r, e = x.renewal, x.establishment
    return {"queries": [{"id": q.id, "question": q.question, "askedBy": q.asked_by, "askedAt": iso(q.asked_at), "answer": q.answer, "papers": loads(q.papers_json, []), "answeredBy": q.answered_by, "answeredAt": iso(q.answered_at)} for q in x.queries],
            "waitingForAnswer": x.question is not None, "visits": [visit_json(v) for v in x.visits], "findings": [finding_json(f) for f in x.findings if f.state != "CLOSED"], "renewedBy": x.renewed_by,
            "renewal": {"fromAppNo": r.from_app_no, "contractor": r.contractor, "contractNo": r.contract_no, "contractTo": r.contract_to, "testedOn": r.tested_on, "papers": loads(r.papers_json, [])} if r else None,
            "establishment": {"kind": e.kind, "part": e.part, "usageCode": e.usage_code, "beds": e.beds, "licenceNo": e.licence_no} if e else None}
