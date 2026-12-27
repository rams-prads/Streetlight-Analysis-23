"""What an application carries besides its own row: NOC requests, the shortfall, appeals, objections, the mortgage and completion notices. Loaded for many
applications at once, so a list costs a few queries, not a few per row. Also the clock of the 21 days, which stands still while the applicant has the file."""
import datetime
import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import money
from app.db.bpm_site_models import BpmChange, BpmDetail, BpmRain, BpmStageNotice, BpmTreeCase, BpmVisit
from app.db.bpm_work_models import BpmAppeal, BpmCompletion, BpmLedger, BpmMortgage, BpmNocRequest, BpmObjection, BpmRefund, BpmShortfall

DAY = datetime.timedelta(days=1)


@dataclass
class More:
    requests: List[BpmNocRequest] = field(default_factory=list)
    shortfalls: List[BpmShortfall] = field(default_factory=list)
    appeals: List[BpmAppeal] = field(default_factory=list)
    objections: List[BpmObjection] = field(default_factory=list)
    completions: List[BpmCompletion] = field(default_factory=list)
    refunds: List[BpmRefund] = field(default_factory=list)
    visits: List[BpmVisit] = field(default_factory=list)
    notices: List[BpmStageNotice] = field(default_factory=list)
    changes: List[BpmChange] = field(default_factory=list)
    trees: List[BpmTreeCase] = field(default_factory=list)
    detail: Optional[BpmDetail] = None  # None: an application from before the site rules came in
    rain: Optional[BpmRain] = None
    mortgage: Optional[BpmMortgage] = None
    penalty_owed: Optional[Decimal] = None  # None: nothing about a penalty is in the books (an application from before them)

    @property
    def asked(self) -> Optional[BpmShortfall]:
        """The shortfall that is with the applicant now."""
        return next((s for s in self.shortfalls if s.state == "OPEN"), None)

    @property
    def notice(self) -> Optional[BpmCompletion]:
        """The completion notice being worked on."""
        return next((c for c in self.completions if c.state != "ISSUED"), None)

    def request(self, code: str, phase: str = "PERMIT") -> Optional[BpmNocRequest]:
        """The latest question asked about one NOC."""
        return next((r for r in reversed(self.requests) if r.code == code and r.phase == phase), None)

    def final_fire(self, completion_id: str) -> Optional[BpmNocRequest]:
        return next((r for r in reversed(self.requests) if r.completion_id == completion_id), None)


NOTHING = More()


async def more_of(db: AsyncSession, tenant_id: str, numbers: Iterable[str]) -> Dict[str, More]:
    numbers = list(numbers)
    out: Dict[str, More] = defaultdict(More)
    if not numbers:
        return out
    for model, name, order in ((BpmNocRequest, "requests", BpmNocRequest.asked_at), (BpmShortfall, "shortfalls", BpmShortfall.raised_at), (BpmAppeal, "appeals", BpmAppeal.filed_at),
                               (BpmObjection, "objections", BpmObjection.filed_at), (BpmCompletion, "completions", BpmCompletion.notice_at), (BpmVisit, "visits", BpmVisit.at),
                               (BpmStageNotice, "notices", BpmStageNotice.given_at), (BpmChange, "changes", BpmChange.asked_at), (BpmTreeCase, "trees", BpmTreeCase.asked_at)):
        for row in (await db.execute(select(model).where(model.tenant_id == tenant_id, model.app_no.in_(numbers)).order_by(order, model.id))).scalars().all():
            getattr(out[row.app_no], name).append(row)
    for model, name in ((BpmMortgage, "mortgage"), (BpmDetail, "detail"), (BpmRain, "rain")):
        for row in (await db.execute(select(model).where(model.tenant_id == tenant_id, model.app_no.in_(numbers)))).scalars().all():
            setattr(out[row.app_no], name, row)
    for row in (await db.execute(select(BpmRefund).where(BpmRefund.tenant_id == tenant_id, BpmRefund.ref_no.in_(numbers)).order_by(BpmRefund.asked_at))).scalars().all():
        out[row.ref_no].refunds.append(row)
    L = BpmLedger
    for no, total in (await db.execute(select(L.ref_no, func.sum(L.amount)).where(L.tenant_id == tenant_id, L.ref_no.in_(numbers), L.component == "PENALTY").group_by(L.ref_no))).all():
        out[no].penalty_owed = money(total)
    return out


def penalty_due(a: Any, x: More) -> Decimal:
    if x.penalty_owed is not None:
        return max(x.penalty_owed, Decimal("0.00"))
    return money(a.penalty) if a.penalty and not a.penalty_paid_at else Decimal("0.00")


def paused(x: More, now: datetime.datetime) -> datetime.timedelta:
    """Time that does not count: while a shortfall is with the applicant, and between a rejection and the appeal that undid it (BPM-FR-011)."""
    total = datetime.timedelta(0)
    for s in x.shortfalls:
        total += (s.replied_at or now) - s.raised_at
    for p in x.appeals:
        if p.state == "ALLOWED" and p.against == "REJECTED":
            total += p.decided_at - p.against_at
    return total


def running(a: Any, x: More, now: datetime.datetime) -> datetime.timedelta:
    """How long the office has had the application since its fee was paid."""
    return now - a.fee_paid_at - paused(x, now)


def loads(text: Optional[str], default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default
