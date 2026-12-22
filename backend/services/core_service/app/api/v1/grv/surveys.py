"""
Perception surveys by ward (SRS GRV-FR-027). The grievance cell writes a few questions and opens the survey for some weeks; people
answer on the portal, or staff ask them at the door or by phone. One answer a person. A ward's score shows only once enough people
have answered there, so a handful of voices never speaks for a ward and no one's own answer can be read back.
"""
import datetime
import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_insight_models import GrvSurvey, GrvSurveyAnswer
from app.db.grv_models import utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import SurveyAnswerIn, SurveyIn

from .common import (
    HAPPINESS, IST, GrvContext, bad_request, conflict, dumps, get_setting, grv_context, loads, next_number, not_found, page, ward_maps,
)

router = APIRouter(prefix="/surveys")
FACES = {"HAPPY": 100, "NEUTRAL": 50, "UNHAPPY": 0}


def today() -> datetime.date:
    return (utcnow() + IST).date()


def state_of(s: GrvSurvey, on: datetime.date) -> str:
    """What the survey is today: its dates open and close it, so no one has to remember to."""
    if s.status != "OPEN":
        return s.status
    return "SCHEDULED" if on < s.opens_on else "CLOSED" if on > s.closes_on else "OPEN"


def _is_open(on: datetime.date):
    return and_(GrvSurvey.status == "OPEN", GrvSurvey.opens_on <= on, GrvSurvey.closes_on >= on)


def _dict(s: GrvSurvey, answers: int, on: datetime.date) -> Dict[str, Any]:
    return {"surveyNo": s.survey_no, "titleEn": s.title_en, "titleTe": s.title_te, "introEn": s.intro_en, "introTe": s.intro_te, "questions": loads(s.questions_json, []),
            "wardIds": loads(s.ward_ids_json, []), "targetPerWard": s.target_per_ward, "opensOn": s.opens_on, "closesOn": s.closes_on, "state": state_of(s, on), "answers": answers}


async def _counts(db: AsyncSession, ids: List[str]) -> Dict[str, int]:
    if not ids:
        return {}
    return dict((await db.execute(select(GrvSurveyAnswer.survey_id, func.count()).where(GrvSurveyAnswer.survey_id.in_(ids)).group_by(GrvSurveyAnswer.survey_id))).all())


async def _load(db: AsyncSession, ctx: GrvContext, survey_no: str, for_update: bool = False) -> GrvSurvey:
    stmt = select(GrvSurvey).where(GrvSurvey.tenant_id == ctx.tenant_id, GrvSurvey.survey_no == survey_no)
    s = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if s is None:
        raise not_found("That survey was not found.")
    return s


@router.get("")
async def list_surveys(search: Optional[str] = Query(None), state: Optional[str] = Query(None, pattern="^(DRAFT|SCHEDULED|OPEN|CLOSED|)$"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Staff see every survey. Citizens, and staff who only ask the questions, see the open ones."""
    S, on = GrvSurvey, today()
    conds = [S.tenant_id == ctx.tenant_id]
    viewer = ctx.can("survey.view")
    if not viewer:
        if not (ctx.can("survey.answer") or ctx.can("survey.ask")):
            ctx.require("survey.view")
        conds.append(_is_open(on))
    elif state:
        conds.append({"DRAFT": S.status == "DRAFT", "OPEN": _is_open(on), "SCHEDULED": and_(S.status == "OPEN", S.opens_on > on),
                      "CLOSED": or_(S.status == "CLOSED", and_(S.status == "OPEN", S.closes_on < on))}[state])
    if (search or "").strip():
        like = f"%{search.strip()}%"
        conds.append(or_(S.title_en.ilike(like), S.title_te.ilike(like), S.survey_no.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(S).where(*conds)) or 0
    rows = (await db.execute(select(S).where(*conds).order_by(S.opens_on.desc(), S.survey_no.desc()).offset(skip).limit(limit))).scalars().all()
    counts = await _counts(db, [s.id for s in rows])
    items = [_dict(s, counts.get(s.id, 0), on) for s in rows]
    if not viewer:
        done = set((await db.execute(select(GrvSurveyAnswer.survey_id).where(GrvSurveyAnswer.survey_id.in_([s.id for s in rows]), GrvSurveyAnswer.person_key == _key(ctx.tenant_id, username=ctx.username)))).scalars())
        for s, x in zip(rows, items):
            x.pop("answers")
            x["answered"] = s.id in done
    return page(items, total, skip, limit)


async def _fill(db: AsyncSession, ctx: GrvContext, s: GrvSurvey, p: SurveyIn) -> None:
    if p.closes_on < p.opens_on:
        raise bad_request("The last day cannot be before the first.")
    if p.closes_on < today():
        raise bad_request("The last day has already passed.")
    if not any(q.type == "FACES" for q in p.questions):
        raise bad_request("Ask at least one smiley question: the ward's score is made from them.")
    for q in p.questions:
        if q.type == "CHOICE" and len(q.options) < 2:
            raise bad_request(f"Give at least two choices for “{q.en}”.")
    wards = await ward_maps(db, ctx.tenant_id)
    if any(w not in wards for w in p.ward_ids):
        raise bad_request("Choose the wards from the list.")
    s.title_en, s.title_te, s.intro_en, s.intro_te = p.title_en.strip(), (p.title_te or "").strip() or None, (p.intro_en or "").strip() or None, (p.intro_te or "").strip() or None
    s.questions_json = dumps([{"id": f"q{i}", "type": q.type, "en": q.en.strip(), "te": (q.te or "").strip() or None,
                               "options": [{"en": o.en.strip(), "te": (o.te or "").strip() or None} for o in q.options] if q.type == "CHOICE" else []} for i, q in enumerate(p.questions, 1)])
    s.ward_ids_json, s.target_per_ward, s.opens_on, s.closes_on = dumps(sorted(set(p.ward_ids))), p.target_per_ward, p.opens_on, p.closes_on


@router.post("", status_code=201)
async def add_survey(payload: SurveyIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("survey.manage")
    s = GrvSurvey(tenant_id=ctx.tenant_id, created_by=ctx.username, created_at=utcnow(), status="DRAFT")
    await _fill(db, ctx, s, payload)
    s.survey_no = f"{ctx.tenant_id}-SV-{await next_number(db, ctx.tenant_id, 'survey'):04d}"
    db.add(s)
    await db.commit()
    return _dict(s, 0, today())


@router.put("/{survey_no}")
async def change_survey(survey_no: str, payload: SurveyIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("survey.manage")
    s = await _load(db, ctx, survey_no, for_update=True)
    if s.status != "DRAFT":
        raise bad_request("Only a draft can be changed: people have been told the questions of an open survey.")
    await _fill(db, ctx, s, payload)
    await db.commit()
    return _dict(s, 0, today())


@router.post("/{survey_no}/open")
async def open_survey(survey_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("survey.manage")
    s = await _load(db, ctx, survey_no, for_update=True)
    if s.status != "DRAFT":
        raise bad_request("This survey has already been opened.")
    if s.closes_on < today():
        raise bad_request("Its last day has passed. Change the dates first.")
    s.status, s.opened_at = "OPEN", utcnow()
    await db.commit()
    return _dict(s, 0, today())


@router.post("/{survey_no}/close")
async def close_survey(survey_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("survey.manage")
    s = await _load(db, ctx, survey_no, for_update=True)
    if state_of(s, today()) not in ("OPEN", "SCHEDULED"):
        raise bad_request("Only an open survey can be closed.")
    s.status, s.closed_at = "CLOSED", utcnow()
    await db.commit()
    return _dict(s, (await _counts(db, [s.id])).get(s.id, 0), today())


# ------------------------------------------------------------------------------------------------
# Answering
# ------------------------------------------------------------------------------------------------

def _key(tenant_id: str, *, username: Optional[str] = None, mobile: Optional[str] = None) -> str:
    return hashlib.sha256(f"{tenant_id}|{'u:' + username.lower() if username else 'm:' + str(mobile)}".encode()).hexdigest()


@router.post("/{survey_no}/answers", status_code=201)
async def answer_survey(survey_no: str, payload: SurveyAnswerIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    staff = not ctx.is_citizen_only
    ctx.require("survey.ask" if staff else "survey.answer")
    s = await _load(db, ctx, survey_no)
    if state_of(s, today()) != "OPEN":
        raise bad_request("This survey is not open.")
    if staff and not payload.mobile:
        raise bad_request("Enter the person's mobile number: it is only used to stop a second answer.")
    if payload.ward_id not in await ward_maps(db, ctx.tenant_id):
        raise bad_request("Choose the ward they live in." if staff else "Choose the ward you live in.")
    only = loads(s.ward_ids_json, [])
    if only and payload.ward_id not in only:
        raise bad_request("This survey is not being held in that ward.")
    answers: Dict[str, Any] = {}
    for q in loads(s.questions_json, []):
        given = payload.answers.get(q["id"])
        given = given.strip() if isinstance(given, str) else given
        if q["type"] == "TEXT":
            if given:
                answers[q["id"]] = str(given)[:1000]
        elif q["type"] == "FACES":
            if given not in FACES:
                raise bad_request(f"Choose a face for “{q['en']}”.")
            answers[q["id"]] = given
        else:
            if not isinstance(given, int) or not 0 <= given < len(q["options"]):
                raise bad_request(f"Choose an answer for “{q['en']}”.")
            answers[q["id"]] = given
    faces = [FACES[a] for a in answers.values() if isinstance(a, str) and a in FACES and a in HAPPINESS]
    score = (Decimal(sum(faces)) / len(faces)).quantize(Decimal("0.01"))
    words = " / ".join(answers[q["id"]] for q in loads(s.questions_json, []) if q["type"] == "TEXT" and q["id"] in answers)
    db.add(GrvSurveyAnswer(tenant_id=ctx.tenant_id, survey_id=s.id, ward_id=payload.ward_id, channel=payload.channel if staff else "PORTAL", answers_json=dumps(answers), comment=words[:1000] or None,
                           person_key=_key(ctx.tenant_id, mobile=payload.mobile) if staff else _key(ctx.tenant_id, username=ctx.username), score=score, taken_by=ctx.username if staff else None, at=utcnow()))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise conflict("This person has already answered this survey." if staff else "You have already answered this survey. Thank you.")
    return {"message": "Recorded" if staff else "Thank you. Your answers are in."}


# ------------------------------------------------------------------------------------------------
# Results
# ------------------------------------------------------------------------------------------------

async def ward_scores(db: AsyncSession, tenant_id: str, since: datetime.datetime, until: datetime.datetime) -> Dict[str, "tuple[Decimal, int]"]:
    """ward id -> (score out of 100, answers) from every survey answered in the time given; only wards with enough answers."""
    least = int((await get_setting(db, tenant_id, "survey"))["leastAnswers"])
    A = GrvSurveyAnswer
    rows = await db.execute(select(A.ward_id, func.avg(A.score), func.count()).where(A.tenant_id == tenant_id, A.at >= since, A.at < until).group_by(A.ward_id))
    return {w: (Decimal(str(avg)).quantize(Decimal("0.01")), n) for w, avg, n in rows.all() if n >= least}


@router.get("/{survey_no}/results")
async def results(survey_no: str, ward_id: Optional[str] = Query(None, alias="wardId"), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("survey.view")
    s = await _load(db, ctx, survey_no)
    least = int((await get_setting(db, ctx.tenant_id, "survey"))["leastAnswers"])
    rows = (await db.execute(select(GrvSurveyAnswer).where(GrvSurveyAnswer.survey_id == s.id))).scalars().all()
    wards = await ward_maps(db, ctx.tenant_id)
    by_ward: Dict[str, List[GrvSurveyAnswer]] = defaultdict(list)
    for r in rows:
        by_ward[r.ward_id].append(r)
    asked = loads(s.ward_ids_json, []) or list(wards)
    ward_rows = []
    for w in asked:
        mine, m = by_ward.get(w, []), wards.get(w, {})
        if mine or loads(s.ward_ids_json, []):
            ward_rows.append({"wardId": w, "wardNumber": m.get("wardNumber"), "wardName": m.get("wardName"), "answers": len(mine),
                              "score": round(sum(r.score for r in mine) / len(mine)) if len(mine) >= least else None})
    ward_rows.sort(key=lambda x: (x["score"] is None, x["score"] or 0, x["wardNumber"] or 0))
    shown = by_ward.get(ward_id, []) if ward_id else rows
    questions = []
    if len(shown) >= least:
        given = [loads(r.answers_json, {}) for r in shown]
        for q in loads(s.questions_json, []):
            if q["type"] == "TEXT":
                continue
            n = Counter(g[q["id"]] for g in given if q["id"] in g)
            questions.append({**q, "counts": [{"key": k, "count": n[k]} for k in FACES] if q["type"] == "FACES" else [{"key": i, "count": n[i]} for i in range(len(q["options"]))]})
    return {**_dict(s, len(rows), today()), "leastAnswers": least, "score": round(sum(r.score for r in shown) / len(shown)) if len(shown) >= least else None, "shown": len(shown),
            "wards": ward_rows, "results": questions, "channels": dict(Counter(r.channel for r in rows))}


@router.get("/{survey_no}/comments")
async def comments(survey_no: str, search: Optional[str] = Query(None), ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                   ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What people wrote, with their ward and nothing else about them."""
    ctx.require("survey.view")
    s = await _load(db, ctx, survey_no)
    A = GrvSurveyAnswer
    conds = [A.survey_id == s.id, A.comment.is_not(None)]
    if ward_id:
        conds.append(A.ward_id == ward_id)
    if (search or "").strip():
        conds.append(A.comment.ilike(f"%{search.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(A).where(*conds)) or 0
    wards = await ward_maps(db, ctx.tenant_id)
    rows = (await db.execute(select(A.comment, A.ward_id).where(*conds).order_by(A.at.desc()).offset(skip).limit(limit))).all()
    return page([{"text": c, "wardNumber": wards.get(w, {}).get("wardNumber"), "wardName": wards.get(w, {}).get("wardName")} for c, w in rows], total, skip, limit)
