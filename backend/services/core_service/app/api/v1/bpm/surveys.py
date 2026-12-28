"""
What a survey from above shows against the permits (SRS BPM-FR-013, I-21): building outlines traced from a drone flight, a satellite picture or the ground are
loaded, each is laid over the permit it belongs to, and what is larger, taller or without a permit goes to Town Planning when an officer says so.

A traced wall is never exact. The survey says how sure it is, and only what is over the permit beyond that doubt is counted.
"""
import datetime
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today, utcnow
from app.db.bpm_drawing_models import BpmSurvey, BpmSurveyFind
from app.db.bpm_models import BpmApplication
from app.db.gis_models import GisGeometry
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .more import loads
from .replies import refer
from .rules import Ctx, bpm_ctx, get_app, iso, measured_row, need_staff, next_number, settings_of

router = APIRouter()
S, F, A = BpmSurvey, BpmSurveyFind, BpmApplication
KINDS = {"DRONE": "Drone flight", "SATELLITE": "Satellite picture", "GROUND": "Ground survey"}
STATES = {"NO_PERMIT": "No permit found", "BEYOND": "Far more than the permit", "EARLY": "Built before the work was reported", "OVER": "More than the permit", "OK": "As permitted"}
ORDER = case({k: i for i, k in enumerate(STATES)}, value=F.state)
MAX_OUTLINES, REACH = 300, 0.0006  # degrees: about 60 m around an outline


class SurveyIn(CamelModel):
    kind: Literal["DRONE", "SATELLITE", "GROUND"]
    source: str = Field(min_length=3, max_length=200)
    taken_on: datetime.date
    accuracy_m: Optional[float] = Field(None, ge=0, le=10)
    height_accuracy_m: Optional[float] = Field(None, ge=0, le=20)
    features: Dict[str, Any]  # GeoJSON: outlines, with height_m where it is known


class AnswerIn(CamelModel):
    answer: Literal["SENT", "LEFT"]
    note: Optional[str] = Field(None, max_length=500)


def _number(v: Any) -> Optional[float]:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 1000 else None


def _around(shape: Dict[str, Any]) -> float:
    ring = shape["coordinates"][0]
    return sum(geo.distance_m(p, q) for p, q in zip(ring, ring[1:]))


async def _nearby(db: AsyncSession, tenant_id: str, box: Any, kinds: List[str]) -> List[GisGeometry]:
    G = GisGeometry
    return list((await db.execute(select(G).where(G.tenant_id == tenant_id, G.kind.in_(kinds), G.max_lng >= box[0], G.min_lng <= box[2], G.max_lat >= box[1], G.min_lat <= box[3]))).scalars().all())


def _against(s: Dict[str, Any], a: BpmApplication, area: float, height: Optional[float], edge: float, sure: float, tall: float) -> Dict[str, Any]:
    """The outline against its permit. The survey's own doubt is taken off first, so a wall drawn half a metre out accuses nobody."""
    rows = [measured_row(s, "FOOTPRINT", "Ground covered", a.ground_cover_sqm, round(max(0.0, area - edge * sure), 1))]
    rows[0]["seen"] = area
    if height is not None:
        rows.append({**measured_row(s, "HEIGHT", "Height", a.height_m, round(max(0.0, height - tall), 1)), "seen": height})
    for r in rows:
        r.pop("charge")  # a charge is worked out from a visit, never from a picture
    worst = {r["state"] for r in rows}
    state = "BEYOND" if "BEYOND" in worst else "OVER" if "CHARGE" in worst else "EARLY" if a.status == "APPROVED" else "OK"
    return {"rows": rows, "state": state}


async def _limits(db: AsyncSession, tenant_id: str, shape: Dict[str, Any], accuracy: float) -> List[Dict[str, Any]]:
    """Protected areas nothing may stand in, that this outline stands in."""
    from app.api.v1.tpl.link import plan_of_shape
    plan = await plan_of_shape(db, tenant_id, shape)
    return [{"name": a["name"], "group": a["group"], "approximate": a["approximate"], "sharePct": round(a["share"] * 100)} for a in (plan or {}).get("areas", []) if a["effect"] == "NO" and a["share"] > min(0.5, 0.05 + accuracy / 10)]


@router.post("/surveys", status_code=201)
async def load_survey(p: SurveyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    return await _survey(db, ctx, await take_in(db, ctx, p))


async def take_in(db: AsyncSession, ctx: Ctx, p: SurveyIn) -> str:
    """Lays every outline over the permits and keeps what differs. Gives the survey's number."""
    if p.taken_on > today():
        raise bad_request("The survey cannot be from a day that has not come.")
    feats = p.features.get("features") if p.features.get("type") == "FeatureCollection" else None
    if not isinstance(feats, list) or not feats:
        raise bad_request("Send a GeoJSON file with the outlines of the buildings.")
    if len(feats) > MAX_OUTLINES:
        raise bad_request(f"Send at most {MAX_OUTLINES:,} outlines at a time.")
    s = await settings_of(db, ctx.tenant_id)
    usual = s["survey"][p.kind]
    sure = p.accuracy_m if p.accuracy_m is not None else float(usual["accuracyM"])
    tall = p.height_accuracy_m if p.height_accuracy_m is not None else float(usual["heightAccuracyM"])
    outlines, problems = [], []
    for i, feat in enumerate(feats, start=1):
        props, shape = (feat or {}).get("properties") or {}, (feat or {}).get("geometry") or {}
        name = str(props.get("name") or props.get("id") or "").strip()[:150] or f"Outline {i}"
        if shape.get("type") != "Polygon" or not geo.valid_shape(shape):
            problems.append(f"{name}: the outline cannot be read")
            continue
        shape = {"type": "Polygon", "coordinates": shape["coordinates"]}
        area = round(geo.area_m2(shape), 1)
        if area < float(s["survey"]["leastSqm"]):
            problems.append(f"{name}: {area:g} sq m is too small to be a building")
            continue
        outlines.append((name, shape, area, _number(props.get("height_m"))))
    if not outlines:
        raise bad_request("No outline in the file could be used. " + "; ".join(problems[:3]))
    row = S(tenant_id=ctx.tenant_id, survey_no=f"{ctx.tenant_id}-BPS-{await next_number(db, ctx.tenant_id, 'survey'):05d}", kind=p.kind, source=p.source.strip(), taken_on=p.taken_on, accuracy_m=sure, height_accuracy_m=tall, outlines=len(outlines),
            problems_json=json.dumps(problems[:50]), loaded_by=ctx.name, loaded_at=utcnow(), known=0)
    db.add(row)
    taken: set = set()
    until = datetime.datetime.combine(p.taken_on, datetime.time.max)
    for name, shape, area, height in sorted(outlines, key=lambda o: -o[2]):  # the main building before a shed on the same plot
        box = geo.shape_bbox(shape)
        lng, lat = geo.middle(shape)
        near = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.lat.between(box[1] - REACH, box[3] + REACH), A.lng.between(box[0] - REACH, box[2] + REACH), A.permit_no.is_not(None), A.status != "REVOKED"))).scalars().all()
        plots = [g for g in await _nearby(db, ctx.tenant_id, box, ["PARCEL"]) if geo.contains(g.geometry, lng, lat)]
        fits = [(0 if geo.contains(shape, a.lng, a.lat) or any(geo.contains(g.geometry, a.lng, a.lat) for g in plots) else 1, geo.distance_from(shape, a.lng, a.lat), a) for a in near]
        fits = sorted((f for f in fits if (f[0] == 0 or f[1] <= float(s["survey"]["nearM"])) and f[2].app_no not in taken), key=lambda f: (f[0], round(f[1]), -f[2].approved_at.timestamp()))  # of two permits for one place, the later
        a = fits[0][2] if fits else None
        old = any(geo.overlap_m2(shape, g.geometry) >= area * 0.5 for g in await _nearby(db, ctx.tenant_id, box, ["FOOTPRINT"])) if a is None else False
        if old:  # it was on the city's records before anyone asked for a permit
            row.known += 1
            continue
        if a is not None:
            taken.add(a.app_no)
            got = _against(s, a, area, height, _around(shape), sure, tall)
            if a.approved_at and a.approved_at > until:  # built before the permit was given
                got["state"] = "EARLY" if got["state"] == "OK" else got["state"]
        else:
            got = {"rows": [], "state": "NO_PERMIT"}
        db.add(F(tenant_id=ctx.tenant_id, survey_no=row.survey_no, app_no=a.app_no if a else None, name=a.project_name if a else name, state=got["state"], lat=lat, lng=lng, shape_json=json.dumps(shape), area_sqm=area, height_m=height,
                 rows_json=json.dumps(got["rows"]), limits_json=json.dumps(await _limits(db, ctx.tenant_id, shape, sure))))
    await db.commit()
    return row.survey_no


def _dict(r: BpmSurvey, counts: Dict[str, int], waiting: int) -> Dict[str, Any]:
    return {"surveyNo": r.survey_no, "kind": r.kind, "kindText": KINDS[r.kind], "source": r.source, "takenOn": r.taken_on, "accuracyM": r.accuracy_m, "heightAccuracyM": r.height_accuracy_m, "outlines": r.outlines, "known": r.known,
            "problems": loads(r.problems_json, []), "loadedBy": r.loaded_by, "loadedAt": iso(r.loaded_at), "counts": counts, "waiting": waiting}


async def _counts(db: AsyncSession, tenant_id: str, numbers: List[str]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {n: {"counts": {}, "waiting": 0} for n in numbers}
    for no, state, n, answered in (await db.execute(select(F.survey_no, F.state, func.count(), func.count(F.answer)).where(F.tenant_id == tenant_id, F.survey_no.in_(numbers)).group_by(F.survey_no, F.state))).all():
        out[no]["counts"][state] = n
        out[no]["waiting"] += 0 if state == "OK" else n - answered
    return out


async def _survey(db: AsyncSession, ctx: Ctx, no: str) -> Dict[str, Any]:
    r = await db.scalar(select(S).where(S.tenant_id == ctx.tenant_id, S.survey_no == no))
    if r is None:
        raise not_found("This survey was not found.")
    return _dict(r, **(await _counts(db, ctx.tenant_id, [no]))[no])


@router.get("/surveys")
async def surveys(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    stmt = select(S).where(S.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.survey_no.ilike(like), S.source.ilike(like), S.loaded_by.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(S.taken_on.desc(), S.survey_no.desc()), skip, limit)
    counts = await _counts(db, ctx.tenant_id, [r.survey_no for r, in rows])
    return page([_dict(r, **counts[r.survey_no]) for r, in rows], total, skip, limit)


def _find(f: BpmSurveyFind, a: Optional[BpmApplication]) -> Dict[str, Any]:
    return {"id": f.id, "surveyNo": f.survey_no, "appNo": f.app_no, "permitNo": a.permit_no if a else None, "name": f.name, "address": a.address if a else None, "state": f.state, "stateText": STATES[f.state], "lat": f.lat, "lng": f.lng,
            "shape": loads(f.shape_json, None), "areaSqm": f.area_sqm, "heightM": f.height_m, "rows": loads(f.rows_json, []), "limits": loads(f.limits_json, []), "answer": f.answer, "note": f.note, "caseNo": f.case_no, "answeredBy": f.answered_by,
            "answeredAt": iso(f.answered_at)}


@router.get("/survey-finds")
async def finds(search: Optional[str] = Query(None), survey: Optional[str] = Query(None), state: Optional[str] = Query(None), waiting: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx),
                db: AsyncSession = Depends(get_read_db)):
    """What the surveys found, the worst first. `waiting`: only what nobody has answered yet."""
    need_staff(ctx)
    stmt = select(F, A).outerjoin(A, (A.app_no == F.app_no) & (A.tenant_id == F.tenant_id)).where(F.tenant_id == ctx.tenant_id)
    if survey:
        stmt = stmt.where(F.survey_no == survey)
    if state:
        stmt = stmt.where(F.state == state)
    if waiting:
        stmt = stmt.where(F.answer.is_(None), F.state != "OK")
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(F.name.ilike(like), F.app_no.ilike(like), F.survey_no.ilike(like), F.case_no.ilike(like), A.permit_no.ilike(like), A.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(ORDER, F.area_sqm.desc(), F.id), skip, limit)
    return page([_find(f, a) for f, a in rows], total, skip, limit)


@router.post("/survey-finds/{find_id}")
async def answer_find(find_id: str, p: AnswerIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """An officer looked: it goes to Town Planning, or it is left, with the reason."""
    need_staff(ctx)
    f = await db.scalar(select(F).where(F.tenant_id == ctx.tenant_id, F.id == find_id).with_for_update())
    if f is None:
        raise not_found("This was not found.")
    if f.answer is not None:
        raise conflict("This is already answered.")
    note = (p.note or "").strip() or None
    r = await db.scalar(select(S).where(S.tenant_id == ctx.tenant_id, S.survey_no == f.survey_no))
    a = None
    if p.answer == "LEFT":
        if note is None:
            raise bad_request("Write why nothing has to be done.")
    else:
        limits = [x for x in loads(f.limits_json, []) if not x["approximate"]]
        if f.state == "OK" and not limits:
            raise conflict("Nothing here breaks the permit.")
        over = [f"{x['en'].lower()} {x['measured']:g} against {x['approved']:g} permitted" for x in loads(f.rows_json, []) if x["state"] != "OK"]
        text = f"{KINDS[r.kind]} of {r.taken_on:%d %b %Y} ({r.source}): " + ("; ".join(over) if over else f"a building of about {f.area_sqm:g} sq m with no permit" if f.app_no is None else "building work before its start was reported")
        text += "".join(f". It stands inside the limit of {x['name']}" for x in limits) + (f". {note}" if note else "")
        water = any(x["group"] == "WATER" for x in limits)
        if f.app_no:
            a = await get_app(db, ctx, f.app_no, lock=True)
        if a is not None:
            f.case_no = await refer(db, a, ctx.name, text, *(("ENCROACH", "DRAIN") if water else ()))
        else:
            from app.api.v1.tpl.enforce import from_permit
            f.case_no = await from_permit(db, ctx.tenant_id, app_no=f.survey_no, permit_no=None, text=text, lat=f.lat, lng=f.lng, address=None, person=None, mobile=None, kind="ENCROACH" if water else "ILLEGAL", what="DRAIN" if water else None)
    f.answer, f.note, f.answered_by, f.answered_at = p.answer, note, ctx.name, utcnow()
    await db.commit()
    return _find(f, a)
