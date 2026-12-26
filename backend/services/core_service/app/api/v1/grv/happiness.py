"""
The Citizen Happiness Index (SRS GRV-FR-030): one number from 0 to 100 for the city, its wards, departments and services, made of
how people's dealings felt, how well complaints were really resolved, and what people say of their ward in surveys. Every dealing
asks the same question with three answers. The weights are a setting. A part with nothing to go on is left out and the others
carry its weight, and the screen says so, rather than showing a number that looks surer than it is.
"""
import datetime
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, literal, null, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvCommitteeReport, GrvTouchRating
from app.db.grv_models import GrvTicket, utcnow
from app.db.ptx_models import PtxReceipt
from app.db.session import get_read_db, get_write_db
from app.db.tpl_money_models import TplReceipt
from app.db.trl_models import TrlReceipt
from app.db.uch_models import UchReceipt
from app.db.water_models import WaterReceipt
from app.schemas.grv import CounterVisitIn, TouchFeedbackIn

from .common import HAPPINESS, GrvContext, bad_request, categories, conflict, departments, get_setting, grv_context, happiness, not_found, page, ward_maps
from .facts import Fact, Month, answers, before, gather, mean, month_of, net_happiness, quality_parts, tally
from .quality import _names
from .status import my_things
from .surveys import ward_scores
from .taxonomy import kind_rules, module_names

router = APIRouter()
ASK_DAYS = 30  # a dealing is asked about for this long, while it is still remembered
RECEIPTS = {"PTX": PtxReceipt, "WTR": WaterReceipt, "TRL": TrlReceipt, "UCH": UchReceipt, "TPL": TplReceipt}


# ------------------------------------------------------------------------------------------------
# The one question, at every dealing
# ------------------------------------------------------------------------------------------------

async def _dealings(db: AsyncSession, ctx: GrvContext) -> List[Dict[str, Any]]:
    """A citizen's own payments and finished applications of the last weeks that they have not yet said anything about."""
    since = utcnow() - datetime.timedelta(days=ASK_DAYS)
    out = []
    for module, R in RECEIPTS.items():
        for no, ward, at in (await db.execute(select(R.receipt_no, R.ward_id, R.created_at).where(
                R.tenant_id == ctx.tenant_id, func.lower(R.collected_by) == ctx.username.lower(), R.status == "VALID", R.created_at >= since))).all():
            out.append({"kind": "PAYMENT", "moduleCode": module, "reference": no, "title": "Payment", "at": at, "wardId": ward})
    for x in await my_things(db, ctx.tenant_id, ctx.username):
        if x["kind"] in ("APPLICATION", "RTI") and x["finished"] and isinstance(x["finishedAt"], datetime.datetime) and x["finishedAt"] >= since:
            out.append({"kind": "APPLICATION", "moduleCode": x["moduleCode"], "reference": x["number"], "title": x["title"], "at": x["finishedAt"], "wardId": None})
    V = GrvTouchRating
    said = {(k, r) for k, r in (await db.execute(select(V.kind, V.reference).where(V.tenant_id == ctx.tenant_id, V.reference.in_([x["reference"] for x in out] or ["-"])))).all()}
    return sorted((x for x in out if (x["kind"], x["reference"]) not in said), key=lambda x: x["at"], reverse=True)


@router.get("/feedback/asks")
async def to_ask(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("feedback.give")
    names = await module_names(db)
    found = [{**{k: v for k, v in x.items() if k != "wardId"}, "moduleName": names.get(x["moduleCode"], x["moduleCode"])} for x in await _dealings(db, ctx)]
    if (search or "").strip():
        word = search.strip().lower()
        found = [x for x in found if word in f"{x['reference']} {x['title']} {x['moduleName']}".lower()]
    return page(found[skip:skip + limit], len(found), skip, limit)


@router.post("/feedback", status_code=201)
async def say(payload: TouchFeedbackIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("feedback.give")
    number = payload.reference.strip().upper()
    mine = next((x for x in await _dealings(db, ctx) if x["kind"] == payload.kind and x["reference"].upper() == number), None)
    if mine is None:
        if await db.scalar(select(GrvTouchRating.id).where(GrvTouchRating.tenant_id == ctx.tenant_id, GrvTouchRating.kind == payload.kind, func.upper(GrvTouchRating.reference) == number, GrvTouchRating.given_by == ctx.username)):
            raise conflict("You have already told us about this. Thank you.")
        raise not_found("We could not find that payment or application among yours from the last 30 days.")
    db.add(GrvTouchRating(tenant_id=ctx.tenant_id, kind=mine["kind"], module_code=mine["moduleCode"], reference=mine["reference"], rating=HAPPINESS[payload.level],
                          comment=(payload.comment or "").strip() or None, channel="PORTAL", ward_id=mine["wardId"], given_by=ctx.username, at=utcnow()))
    try:
        await db.commit()
    except IntegrityError:  # pressed twice
        await db.rollback()
        raise conflict("You have already told us about this. Thank you.")
    return {"reference": mine["reference"], "level": payload.level}


@router.post("/feedback/counter", status_code=201)
async def counter_visit(payload: CounterVisitIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The question put to someone as they leave a counter. Nothing about the person is kept."""
    ctx.require("feedback.counter")
    names = await module_names(db)
    if payload.module_code not in names:
        raise bad_request("Choose what the visit was about.")
    if payload.ward_id and payload.ward_id not in await ward_maps(db, ctx.tenant_id):
        raise bad_request("Choose a ward of this city.")
    db.add(GrvTouchRating(tenant_id=ctx.tenant_id, kind="COUNTER", module_code=payload.module_code, reference=uuid.uuid4().hex, rating=HAPPINESS[payload.level],
                          comment=(payload.comment or "").strip() or None, channel="COUNTER", ward_id=payload.ward_id, given_by=ctx.username, at=utcnow()))
    await db.commit()
    return {"level": payload.level}


# ------------------------------------------------------------------------------------------------
# The index
# ------------------------------------------------------------------------------------------------

def score(c: Counter, perception: Optional[float], weights: Dict[str, Any]) -> Dict[str, Any]:
    """The index and its three parts, each from 0 to 100."""
    net = net_happiness(c)
    values = {"transaction": None if net is None else round((net + 100) / 2, 1), "quality": mean(list(quality_parts(c).values())), "perception": perception}
    used = {k: float(weights[k]) for k, v in values.items() if v is not None and float(weights[k]) > 0}
    total = sum(used.values())
    return {"score": round(sum(values[k] * w for k, w in used.items()) / total, 1) if total else None, "parts": values}


async def _perception(db: AsyncSession, tenant_id: str, m: Month, rule: Dict[str, Any]) -> Dict[str, Any]:
    """Ward survey scores of the last months up to this one: surveys are not run every month."""
    first = (m.end - datetime.timedelta(days=30.44 * float(rule["surveyMonths"])))
    return await ward_scores(db, tenant_id, first, m.end)


def _city_view(scores: Dict[str, Any]) -> Optional[float]:
    n = sum(k for _, k in scores.values())
    return round(sum(float(s) * k for s, k in scores.values()) / n, 1) if n else None


async def index(db: AsyncSession, tenant_id: str, m: Month, facts: List[Fact]) -> Dict[str, Any]:
    rule = await get_setting(db, tenant_id, "happiness")
    seen = await _perception(db, tenant_id, m, rule)
    all_ = tally(facts)[None]
    city = score(all_, _city_view(seen), rule)
    least = int(rule["leastAnswers"])
    names = {"ward": await _names(db, tenant_id, "ward", []), "department": {k: (d.name_en, d.name_te, None) for k, d in (await departments(db, tenant_id)).items()},
             "service": {k: (n, None, None) for k, n in (await module_names(db)).items()}}
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for by, of in names.items():
        rows = []
        for key, c in tally(facts, by).items():
            if key in of and answers(c) >= least:  # a few voices never speak for a ward or a department
                view = seen.get(key) if by == "ward" else None
                rows.append({"key": key, "name": of[key][0], "answers": answers(c), "net": net_happiness(c), **score(c, float(view[0]) if view else None, rule)})
        groups[by] = sorted(rows, key=lambda r: (-r["score"], -r["answers"], r["name"]))
    cats = await categories(db, tenant_id)
    unhappy = [d for name, _, d in facts if name == "unhappy"]
    by_reason: Dict[Any, Counter] = {}
    for d in unhappy:
        by_reason.setdefault((d["touch"], d["category"] or d["service"]), Counter())[d["why"] or "DEALING"] += 1
    drivers = [{"touch": touch, "key": key, "name": cats[key].name_en if key in cats else names["service"].get(key, (key,))[0], "unhappy": sum(w.values()), "late": w["LATE"], "reopened": w["REOPENED"]}
               for (touch, key), w in sorted(by_reason.items(), key=lambda x: (-sum(x[1].values()), str(x[0])))[:6]]
    return {**city, "weights": {k: rule[k] for k in ("transaction", "quality", "perception")}, "net": net_happiness(all_), "answers": answers(all_), "leastAnswers": least,
            "levels": {k: int(all_[k]) for k in ("happy", "neutral", "unhappy")}, "quality": quality_parts(all_), "surveyAnswers": sum(n for _, n in seen.values()),
            "touches": [{"touch": t, "answers": answers(c), "net": net_happiness(c)} for t in ("COMPLAINT", "APPLICATION", "PAYMENT", "COUNTER") for c in [tally(facts, "touch").get(t, Counter())]],
            "wards": groups["ward"], "departments": groups["department"], "services": groups["service"], "drivers": drivers}


@router.get("/happiness")
async def happiness_index(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The index for a month, how it moved, and what pulls it down. Past months of the trend come from the reports kept for them."""
    ctx.require("governance.view")
    m = month_of(month)
    now = await index(db, ctx.tenant_id, m, await gather(db, ctx.tenant_id, m.start, m.end))
    kept = {r: float(s) if s is not None else None for r, s in (await db.execute(select(GrvCommitteeReport.month, GrvCommitteeReport.score).where(
        GrvCommitteeReport.tenant_id == ctx.tenant_id, GrvCommitteeReport.month < m.code).order_by(GrvCommitteeReport.month.desc()).limit(11))).all()}
    last = before(m)
    if last.code not in kept:
        kept[last.code] = (await index(db, ctx.tenant_id, last, await gather(db, ctx.tenant_id, last.start, last.end)))["score"]
    trend = [{"month": code, "label": month_of(code).label, "score": s} for code, s in sorted(kept.items())] + [{"month": m.code, "label": m.label, "score": now["score"]}]
    was = kept[last.code]
    return {"month": m.code, "label": m.label, "running": m.running, "lastMonth": last.label, "change": round(now["score"] - was, 1) if now["score"] is not None and was is not None else None, "trend": trend[-12:], **now}


@router.get("/happiness/answers")
async def every_answer(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"), level: Optional[str] = Query(None, pattern="^(HAPPY|NEUTRAL|UNHAPPY|)$"), touch: Optional[str] = Query(None),
                       ward_id: Optional[str] = Query(None, alias="wardId"), department_code: Optional[str] = Query(None, alias="departmentCode"), module_code: Optional[str] = Query(None, alias="moduleCode"),
                       category_code: Optional[str] = Query(None, alias="categoryCode"), channel: Optional[str] = Query(None), officer: Optional[str] = Query(None), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The answers behind the index, down to the complaint: by ward, department, service, channel or officer."""
    ctx.require("governance.view")
    m = month_of(month)
    T, V = GrvTicket, GrvTouchRating
    rules = await kind_rules(db, ctx.tenant_id)
    cats = await categories(db, ctx.tenant_id)
    t = select(literal("COMPLAINT").label("touch"), T.ticket_no.label("reference"), T.category_code.label("about"), T.rating.label("rating"), T.feedback.label("comment"), T.ward_id.label("ward"),
               T.channel.label("channel"), T.resolved_by.label("officer"), T.feedback_at.label("at")).where(T.tenant_id == ctx.tenant_id, T.rating.is_not(None), T.feedback_at >= m.start, T.feedback_at < m.end)
    v = select(V.kind, V.reference, V.module_code, V.rating, V.comment, V.ward_id, V.channel, null(), V.at).where(V.tenant_id == ctx.tenant_id, V.at >= m.start, V.at < m.end)
    if level:
        t, v = t.where(T.rating.in_([r for r in range(1, 6) if happiness(r) == level])), v.where(V.rating == HAPPINESS[level])
    if ward_id:
        t, v = t.where(T.ward_id == ward_id), v.where(V.ward_id == ward_id)
    if channel:
        t, v = t.where(T.channel == channel.upper()), v.where(V.channel == channel.upper())
    if module_code:
        code = module_code.upper()
        t = t.where(T.category_code.in_([c for c in cats if ((rules[c].module_code if c in rules else None) or "GRV") == code] or ["-"]))
        v = v.where(V.module_code == code)
    if (search or "").strip():
        like = f"%{search.strip()}%"
        t, v = t.where(or_(T.ticket_no.ilike(like), T.feedback.ilike(like))), v.where(or_(V.comment.ilike(like), and_(V.kind != "COUNTER", V.reference.ilike(like))))
    for value, column in ((department_code, T.department_code), (category_code, T.category_code), (officer, T.resolved_by)):
        if value:  # only complaints belong to a department, a kind or an officer
            t, v = t.where(column == value), v.where(literal(False))
    if touch:
        t, v = (t if touch == "COMPLAINT" else t.where(literal(False))), v.where(V.kind == touch)
    both = union_all(t, v).subquery()
    total = await db.scalar(select(func.count()).select_from(both)) or 0
    rows = (await db.execute(select(both).order_by(both.c.at.desc(), both.c.reference).offset(skip).limit(limit))).mappings().all()
    wards, modules = await ward_maps(db, ctx.tenant_id), await module_names(db)
    officers = await _names(db, ctx.tenant_id, "officer", [r["officer"] for r in rows if r["officer"]])
    return page([{"touch": r["touch"], "reference": None if r["touch"] == "COUNTER" else r["reference"], "about": cats[r["about"]].name_en if r["touch"] == "COMPLAINT" and r["about"] in cats else modules.get(r["about"], r["about"]),
                  "level": happiness(r["rating"]), "comment": r["comment"], "wardNumber": wards.get(r["ward"] or "", {}).get("wardNumber"), "wardName": wards.get(r["ward"] or "", {}).get("wardName"),
                  "channel": r["channel"], "officerName": officers[r["officer"]][0] if r["officer"] else None, "at": r["at"]} for r in rows], total, skip, limit)
