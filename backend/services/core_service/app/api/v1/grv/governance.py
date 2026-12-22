"""
The good governance dashboard (SRS GRV-FR-029): how quickly, how well and how openly the city deals with people, in six groups of
indicators, with league tables and the month's report for the Standing Committee. Figures are worked out live. When a month ends
its report is made once and kept as it was, so what the committee read never changes afterwards.
"""
import datetime
from collections import Counter
from types import SimpleNamespace
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.reports import dcb_rows
from app.api.v1.water.reports import dcb_by_ward
from app.core.ptx_calc import financial_year_start
from app.db.grv_insight_models import GrvCommitteeReport, GrvHotspot, GrvPreventiveOrder, GrvSuggestionReply, GrvSurvey, GrvSurveyAnswer
from app.db.grv_models import GrvRtiAppeal, GrvRtiApplication, GrvRtiDisclosure, GrvRtiEvent, GrvTicket, utcnow
from app.db.ptx_models import PtxApplication, PtxLedger
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlApplication
from app.db.water_models import WaterApplication, WaterComplaint
from app.schemas.grv import CommitteePlacedIn

from .common import IST, GrvContext, bad_request, dumps, get_setting, grv_context, loads, not_found, notify, page, people, short_name, ward_maps
from .facts import Fact, Month, before, gather, mean, month_of, net_happiness, pct, quality_parts, tally
from .happiness import index
from .quality import _names
from .taxonomy import module_names, request_type_is

router = APIRouter(prefix="/governance")
PILLARS = (("responsiveness", "Responsiveness"), ("timeliness", "Timeliness"), ("quality", "Quality"), ("transparency", "Transparency"), ("participation", "Participation"), ("outcomes", "Service outcomes"))


def _figure(key: str, label: str, value: Optional[float], unit: str = "%", of: Optional[str] = None, better: str = "up", connected: bool = True) -> Dict[str, Any]:
    """One indicator. `of` says what it is counted over; `better` says which way is good."""
    return {"key": key, "label": label, "value": value, "unit": unit, "of": of, "better": better, "state": "NOT_CONNECTED" if not connected else "NONE" if value is None else "OK"}


def _n(n: float, one: str, many: Optional[str] = None) -> str:
    return f"{int(n):,} {one if int(n) == 1 else many or one + 's'}"


async def _services_in_time(db: AsyncSession, tenant_id: str, m: Month) -> Counter:
    """Applications finished in the month, in every module that sets a time limit for them, and how many made it."""
    c: Counter = Counter()
    for A in (PtxApplication, WaterApplication):
        for steps, done in (await db.execute(select(A.steps_json, A.completed_at).where(A.tenant_id == tenant_id, A.completed_at >= m.start, A.completed_at < m.end))).all():
            limits = [s["dueAt"] for s in loads(steps, []) if s.get("dueAt")]
            if limits:
                c["done"] += 1
                c["inTime"] += done <= datetime.datetime.fromisoformat(max(limits)).replace(tzinfo=None)
    A, first, last = TrlApplication, (m.start + IST).date(), (m.end + IST).date()
    for due, decided in (await db.execute(select(A.due_on, A.decided_on).where(A.tenant_id == tenant_id, A.decided_on >= first, A.decided_on < last, A.due_on.is_not(None)))).all():
        c["done"] += 1
        c["inTime"] += decided <= due
    return c


async def _collection(db: AsyncSession, tenant_id: str, m: Month) -> Dict[str, Optional[float]]:
    """Collected against what was due, from April to the end of the month, by the rule of each module's own register."""
    every = SimpleNamespace(tenant_id=tenant_id, ward_filter=lambda column: true())
    last = min((m.end + IST).date() - datetime.timedelta(days=1), (utcnow() + IST).date())
    out = {}
    for name, rows in (("ptx", await dcb_rows(db, every, financial_year_start(last), last, PtxLedger.tenant_id)), ("wtr", await dcb_by_ward(db, every, financial_year_start(last), last))):
        due, got = sum(r["opening"] + r["demand"] for r in rows.values()), sum(r["collection"] for r in rows.values())
        out[name] = pct(float(got), float(due)) if due > 0 else None
    return out


async def pillars(db: AsyncSession, tenant_id: str, m: Month, facts: List[Fact]) -> List[Dict[str, Any]]:
    c, by_service = tally(facts)[None], tally(facts, "service")
    q = quality_parts(c)

    async def count(*where: Any) -> int:
        return await db.scalar(select(func.count()).where(*where)) or 0

    R, P, D, T = GrvRtiApplication, GrvRtiAppeal, GrvRtiDisclosure, GrvTicket
    now = min(utcnow(), m.end)
    replied = [R.tenant_id == tenant_id, R.replied_at >= m.start, R.replied_at < m.end]
    answered, answered_in_time = await count(*replied), await count(*replied, R.replied_in_time.is_(True))
    refused = await count(GrvRtiEvent.tenant_id == tenant_id, GrvRtiEvent.action == "DEEMED_REFUSAL", GrvRtiEvent.at >= m.start, GrvRtiEvent.at < m.end)
    decided = [P.tenant_id == tenant_id, P.level == 1, P.decided_at >= m.start, P.decided_at < m.end]
    appeals, reversed_ = await count(*decided), await count(*decided, P.decision.in_(("ALLOWED", "PARTLY")))
    published, current = await count(D.tenant_id == tenant_id), await count(D.tenant_id == tenant_id, D.published.is_(True), D.review_due_at >= now)
    ideas = select(T.id).where(T.tenant_id == tenant_id, T.created_at >= m.start, T.created_at < m.end, T.status != "MERGED", await request_type_is(db, tenant_id, "SUGGESTION"))
    given, taken = await count(T.id.in_(ideas)), await count(GrvSuggestionReply.tenant_id == tenant_id, GrvSuggestionReply.ticket_id.in_(ideas))
    S, asked, wards = GrvSurvey, 0, len(await ward_maps(db, tenant_id))
    ran = (await db.execute(select(S).where(S.tenant_id == tenant_id, S.status != "DRAFT", S.opens_on < (m.end + IST).date(), S.closes_on >= (m.start + IST).date()))).scalars().all()
    for s in ran:
        asked += s.target_per_ward * (len(loads(s.ward_ids_json, [])) or wards)
    heard = await count(GrvSurveyAnswer.survey_id.in_([s.id for s in ran] or ["-"]), GrvSurveyAnswer.at < m.end)
    service, money = await _services_in_time(db, tenant_id, m), await _collection(db, tenant_id, m)
    W = WaterComplaint
    water, lights = by_service.get("WTR", Counter()), by_service.get("SLM", Counter())
    own = [W.tenant_id == tenant_id, W.status == "CLOSED", W.closed_at >= m.start, W.closed_at < m.end]
    water_fixed, water_in_time = water["fixed"] + await count(*own), water["inTime"] + await count(*own, W.closed_at <= W.sla_due_at)
    ack = (await get_setting(db, tenant_id, "governance"))["ackHours"]
    fixed, closed = _n(c["fixed"], "complaint fixed", "complaints fixed"), _n(c["closed"], "complaint closed", "complaints closed")
    groups = {
        "responsiveness": [_figure("ack", f"Given to someone within {ack:g} hour{'' if ack == 1 else 's'}", pct(c["acknowledged"], c["received"]), of=_n(c["received"], "complaint received", "complaints received")),
                           _figure("first", "Fixed by the first person who got it", pct(c["firstTime"], c["fixed"]), of=fixed)],
        "timeliness": [_figure("inTime", "Fixed within the time limit", q["inTime"], of=fixed),
                       _figure("days", "Average time to fix", round(c["hours"] / c["fixed"] / 24, 1) if c["fixed"] else None, "days", fixed, "down"),
                       _figure("age", "Average age of open complaints", round(c["openDays"] / c["open"], 1) if c["open"] else None, "days", f"{int(c['open']):,} open, {int(c['late']):,} late", "down"),
                       _figure("services", "Applications decided within the time limit", pct(service["inTime"], service["done"]), of=_n(service["done"], "application") + " in Property Tax, Water and Trade Licences")],
        "quality": [_figure("evidence", "Fixed with a photo of the work", pct(c["evidence"], c["fixed"]), of=fixed), _figure("confirmed", "Citizen said it is fixed", q["confirmed"], of=closed),
                    _figure("reopened", "Opened again", pct(c["reopened"], c["fixed"]), of=fixed, better="down"), _figure("audit", "Passed the random check", q["audit"], of=_n(c["checked"], "check")),
                    _figure("silent", "Closed without an answer", pct(c["silent"], c["closed"]), of=closed, better="down")],
        "transparency": [_figure("rti", "RTI replies within the time limit", pct(answered_in_time, answered), of=_n(answered, "reply", "replies")),
                         _figure("refusals", "RTI requests with no reply in time", float(refused), "", "the law treats these as refused", "down"),
                         _figure("appeals", "First appeals that changed the reply", pct(reversed_, appeals), of=_n(appeals, "appeal decided", "appeals decided"), better="down"),
                         _figure("disclosures", "Section 4 disclosures up to date", pct(current, published), of=_n(published, "item"))],
        "participation": [_figure("suggestions", "Suggestions answered", pct(taken, given), of=_n(given, "suggestion received", "suggestions received")),
                          _figure("surveys", "Survey answers against the target", pct(heard, asked), of=f"{_n(heard, 'answer')} of {asked:,}"),
                          _figure("social", "Swachhata and social media", None, connected=False)],
        "outcomes": [_figure("ptx", "Property tax collected this year", money["ptx"], of="of what was due since April"), _figure("wtr", "Water charges collected this year", money["wtr"], of="of what was due since April"),
                     _figure("water", "Water complaints fixed in time", pct(water_in_time, water_fixed), of=_n(water_fixed, "complaint")), _figure("lights", "Street-light complaints fixed in time", pct(lights["inTime"], lights["fixed"]), of=_n(lights["fixed"], "complaint")),
                     _figure("garbage", "Missed garbage collection", None, connected=False), _figure("swachhata", "Swachhata complaints resolved", None, connected=False)],
    }
    return [{"key": k, "label": label, "indicators": groups[k]} for k, label in PILLARS]


async def league(db: AsyncSession, tenant_id: str, facts: List[Fact], by: str) -> List[Dict[str, Any]]:
    """Best first. The score is the average of what is known: fixed in time, confirmed, not reopened, random checks and how people
    felt. With only a few complaints fixed a place is not ranked: it would swing on one case."""
    least = int((await get_setting(db, tenant_id, "governance"))["leagueLeast"])
    counts = tally(facts, by)
    if by == "service":
        names = {k: (n, None, None) for k, n in (await module_names(db)).items()}
    elif by == "department":
        from .common import departments
        names = {k: (d.name_en, d.name_te, None) for k, d in (await departments(db, tenant_id)).items()}
    elif by == "channel":
        names = {k: (k.replace("_", " ").capitalize(), None, None) for k in counts}
    else:
        names = await _names(db, tenant_id, by, list(counts))
    rows = []
    for key, c in counts.items():
        if key not in names or not (c["received"] or c["fixed"] or c["open"]):
            continue
        q, net = quality_parts(c), net_happiness(c)
        ranked = c["fixed"] >= least
        rows.append({"key": key, "name": names[key][0], "note": names[key][2], "received": int(c["received"]), "fixed": int(c["fixed"]), "late": int(c["late"]), **q,
                     "days": round(c["hours"] / c["fixed"] / 24, 1) if c["fixed"] else None, "net": net, "score": mean([*q.values(), None if net is None else (net + 100) / 2]) if ranked else None})
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["late"], r["name"]))
    place = 0
    for i, r in enumerate(rows):
        if r["score"] is not None:
            place = place if i and rows[i - 1]["score"] == r["score"] else i + 1
        r["place"] = place if r["score"] is not None else None
    return rows


@router.get("")
async def dashboard(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The six groups of indicators for a month, each beside the month before."""
    ctx.require("governance.view")
    m = month_of(month)
    last = before(m)
    was = {i["key"]: i["value"] for p in await pillars(db, ctx.tenant_id, last, await gather(db, ctx.tenant_id, last.start, last.end)) for i in p["indicators"]}
    now = await pillars(db, ctx.tenant_id, m, await gather(db, ctx.tenant_id, m.start, m.end))
    for p in now:
        for i in p["indicators"]:
            i["change"] = round(i["value"] - was[i["key"]], 1) if i["value"] is not None and was[i["key"]] is not None else None
    return {"month": m.code, "label": m.label, "running": m.running, "lastMonth": last.label, "asOf": utcnow(), "pillars": now}


@router.get("/league")
async def league_table(by: Literal["ward", "department", "service", "officer", "category", "channel"] = Query("ward"), month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("governance.view")
    m = month_of(month)
    rows = await league(db, ctx.tenant_id, await gather(db, ctx.tenant_id, m.start, m.end), by)
    if (search or "").strip():
        word = search.strip().lower()
        rows = [r for r in rows if word in f"{r['name']} {r['note'] or ''}".lower()]
    return page(rows[skip:skip + limit], len(rows), skip, limit)


# ------------------------------------------------------------------------------------------------
# The Standing Committee's monthly report
# ------------------------------------------------------------------------------------------------

async def figures(db: AsyncSession, tenant_id: str, m: Month) -> Dict[str, Any]:
    facts = await gather(db, tenant_id, m.start, m.end)
    happy = await index(db, tenant_id, m, facts)
    wards = [r for r in await league(db, tenant_id, facts, "ward") if r["place"]]
    H, O = GrvHotspot, GrvPreventiveOrder

    async def count(*where: Any) -> int:
        return await db.scalar(select(func.count()).where(*where)) or 0

    return {"pillars": await pillars(db, tenant_id, m, facts), "departments": await league(db, tenant_id, facts, "department"),
            "bestWards": wards[:5], "worstWards": wards[5:][-5:][::-1],
            "happiness": {k: happy[k] for k in ("score", "parts", "weights", "net", "answers", "drivers")},
            "hotspots": {"found": await count(H.tenant_id == tenant_id, H.found_at >= m.start, H.found_at < m.end), "ordered": await count(O.tenant_id == tenant_id, O.ordered_at >= m.start, O.ordered_at < m.end),
                         "done": await count(O.tenant_id == tenant_id, O.done_at >= m.start, O.done_at < m.end)}}


async def make_reports(db: AsyncSession, tenant_id: str) -> int:
    """Makes the report of every month that has ended and has none, up to a year back. The caller commits."""
    first = await db.scalar(select(func.min(GrvTicket.created_at)).where(GrvTicket.tenant_id == tenant_id))
    if first is None:
        return 0
    done = set((await db.execute(select(GrvCommitteeReport.month).where(GrvCommitteeReport.tenant_id == tenant_id))).scalars())
    made = 0
    for m in (month_of(back=n) for n in range(12, 0, -1)):
        if m.code not in done and m.end > first:
            figs = await figures(db, tenant_id, m)
            db.add(GrvCommitteeReport(tenant_id=tenant_id, month=m.code, figures_json=dumps(figs), score=figs["happiness"]["score"], made_at=utcnow()))
            made += 1
            last = m
    if made:
        from .tickets import nodal_officers
        for who in (await nodal_officers(db, tenant_id))[:1]:
            await notify(db, tenant_id, recipient=who, template="COMMITTEE_REPORT", channel="IN_APP", dedupe_key=f"grv-committee:{last.code}",
                         message_en=f"The good governance report for {last.label} is ready for the Standing Committee.")
    return made


def _line(r: GrvCommitteeReport, names: Dict[str, str]) -> Dict[str, Any]:
    return {"month": r.month, "label": month_of(r.month).label, "score": float(r.score) if r.score is not None else None, "madeAt": r.made_at, "remarks": r.remarks, "placedOn": r.placed_on,
            "resolutionNo": r.resolution_no, "placedByName": (short_name(names.get(r.placed_by)) or r.placed_by) if r.placed_by else None}


@router.get("/reports")
async def list_reports(search: Optional[str] = Query(None), status: Optional[str] = Query(None, pattern="^(waiting|placed|)$"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("governance.view")
    R = GrvCommitteeReport
    conds = [R.tenant_id == ctx.tenant_id]
    if status:
        conds.append(R.placed_on.is_(None) if status == "waiting" else R.placed_on.is_not(None))
    rows = (await db.execute(select(R).where(*conds).order_by(R.month.desc()))).scalars().all()  # one a month: never many
    names = await people(db, [r.placed_by for r in rows])
    items = [_line(r, names) for r in rows]
    if (search or "").strip():
        word = search.strip().lower()
        items = [x for x in items if word in f"{x['label']} {x['resolutionNo'] or ''}".lower()]
    return page(items[skip:skip + limit], len(items), skip, limit)


async def _report(db: AsyncSession, ctx: GrvContext, month: str, lock: bool = False) -> GrvCommitteeReport:
    stmt = select(GrvCommitteeReport).where(GrvCommitteeReport.tenant_id == ctx.tenant_id, GrvCommitteeReport.month == month)
    r = await db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None:
        raise not_found("There is no report for that month. It is made once the month has ended.")
    return r


@router.get("/reports/{month}")
async def one_report(month: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("governance.view")
    r = await _report(db, ctx, month)
    return {**_line(r, await people(db, [r.placed_by])), "mayPlace": r.placed_on is None and ctx.can("governance.report"), "figures": loads(r.figures_json, {})}


@router.post("/reports/{month}/placed")
async def placed(month: str, payload: CommitteePlacedIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The report was placed before the committee: the meeting's date, its resolution, and any remarks. Its figures do not change."""
    ctx.require("governance.report")
    r = await _report(db, ctx, month, lock=True)
    if r.placed_on:
        raise bad_request("This report has already been placed before the committee.")
    if not (month_of(month).end + IST).date() <= payload.placed_on <= (utcnow() + IST).date():
        raise bad_request("Choose the meeting's date: after the month ended, and not in the future.")
    r.placed_on, r.resolution_no, r.remarks, r.placed_by = payload.placed_on, (payload.resolution_no or "").strip() or None, (payload.remarks or "").strip() or None, ctx.username
    await db.commit()
    return await one_report(month, ctx=ctx, db=db)
