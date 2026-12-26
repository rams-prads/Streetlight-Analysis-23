"""Visits to a site: planned by the office, done by the building inspector with photos and the place, nearest first (SRS TPL-FR-007, 008, 013, 014)."""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, dumps, loads, not_found, page, today, utcnow
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplCase, TplVisit
from app.schemas.tpl import ActIn, ReasonIn

from .cases import FLOWS, Act, ask
from .common import TplContext, audit, day_te, day_text, get_setting, new_doc_no, note, tpl_context, ward_number, wards_of
from .forms import option, read
from .handoff import after_save

router = APIRouter()
V = TplVisit
PURPOSES = {"SITE": "Look at the site", "WORKS": "Check the works", "STOPPED": "See whether work stopped", "REMOVAL": "Seal, remove or take down"}
PURPOSES_TE = {"SITE": "స్థల పరిశీలన", "WORKS": "పనుల పరిశీలన", "STOPPED": "పని ఆగిందో లేదో పరిశీలన", "REMOVAL": "సీలు లేదా తొలగింపు"}


async def inspectors(db: AsyncSession, tenant_id: str) -> List[Dict[str, Any]]:
    rows = (await db.execute(select(User).where(User.tenant_id == tenant_id, User.role == "building_inspector", User.is_active.is_(True)).order_by(User.full_name))).scalars().all()
    return [option(u.username, u.full_name or u.username, help=f"Ward {u.assigned_ward}" if u.assigned_ward else None) for u in rows]


async def plan_visit(db: AsyncSession, ctx: TplContext, case: TplCase, purpose: str, on: datetime.date, who: Optional[str], title: Optional[str] = None) -> TplVisit:
    v = TplVisit(tenant_id=ctx.tenant_id, visit_no=await new_doc_no(db, ctx.tenant_id, "TVS", "visit"), ref_no=case.case_no, purpose=purpose, title=(title or f"{PURPOSES[purpose]}: {case.title}")[:200], ward_id=case.ward_id, latitude=case.latitude,
                 longitude=case.longitude, planned_on=on, assigned_to=who, created_by=ctx.username)
    db.add(v)
    note(db, ctx, "CASE", case.case_no, f"Visit planned for {day_text(on)}", te=f"{day_te(on)}న సందర్శన నిర్ణయించారు")
    await db.flush()
    return v


async def visit_asks(db: AsyncSession, ctx: TplContext, *_: Any) -> List[Dict[str, Any]]:
    who = await inspectors(db, ctx.tenant_id)
    return [ask("on", "Day of the visit", "date", min=today().isoformat(), max=(today() + datetime.timedelta(days=60)).isoformat(), value=(today() + datetime.timedelta(days=1)).isoformat()),
            ask("who", "Who goes", "select", options=who, optional=True, none="Any inspector of the ward")]


def visit_act(*states: str, purpose: str = "SITE", label: str = "Plan a visit", tone: str = "plain") -> Act:
    async def run(db, ctx, case, v):
        await plan_visit(db, ctx, case, purpose, v["on"], v.get("who"))
        return f"Visit planned for {day_text(v['on'])}."

    async def free(db, ctx, case):
        no = await waiting_visit(db, ctx.tenant_id, case.case_no)
        return f"Visit {no} is planned and not reported yet." if no else None
    return Act("VISIT", label, states, "visits.plan", run, visit_asks, tone, locked=free)


async def waiting_visit(db: AsyncSession, tenant_id: str, case_no: str) -> Optional[str]:
    return await db.scalar(select(V.visit_no).where(V.tenant_id == tenant_id, V.ref_no == case_no, V.state == "PLANNED").limit(1))


def visit_dict(v: TplVisit, wards: Optional[Dict[str, Any]] = None, public: bool = False) -> Dict[str, Any]:
    return {"visitNo": v.visit_no, "refNo": v.ref_no, "purpose": v.purpose, "purposeText": PURPOSES[v.purpose], "purposeTextTe": PURPOSES_TE[v.purpose], "title": v.title, "wardNumber": ward_number(wards or {}, v.ward_id), "latitude": v.latitude, "longitude": v.longitude, "plannedOn": v.planned_on,
            "assignedTo": None if public else v.assigned_to, "state": v.state, "doneBy": None if public else v.done_by, "doneAt": v.done_at, "awayM": v.away_m, "photos": loads(v.photos_json, []), "found": loads(v.found_json, {}), "note": v.note,
            "late": v.state == "PLANNED" and v.planned_on < today()}


async def visits_of(db: AsyncSession, tenant_id: str, case_no: str, public: bool = False) -> List[Dict[str, Any]]:
    return [visit_dict(v, public=public) for v in (await db.execute(select(V).where(V.tenant_id == tenant_id, V.ref_no == case_no).order_by(V.planned_on.desc(), V.created_at.desc()))).scalars().all()]


async def last_visit(db: AsyncSession, tenant_id: str, case_no: str, purpose: Optional[str] = None) -> Optional[TplVisit]:
    stmt = select(V).where(V.tenant_id == tenant_id, V.ref_no == case_no, V.state == "DONE")
    if purpose:
        stmt = stmt.where(V.purpose == purpose)
    return await db.scalar(stmt.order_by(V.done_at.desc()).limit(1))


@router.get("/visits")
async def list_visits(search: Optional[str] = Query(None), view: str = Query("open"), lat: Optional[float] = Query(None), lng: Optional[float] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: today (and late), open, done. With a position, the nearest first."""
    ctx.require("visits.do")
    base = select(V).where(V.tenant_id == ctx.tenant_id, ctx.in_scope(V.ward_id))
    if not ctx.can("visits.plan"):
        base = base.where(or_(V.assigned_to.is_(None), V.assigned_to == ctx.username, V.done_by == ctx.username))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(V.visit_no.ilike(like), V.ref_no.ilike(like), V.title.ilike(like)))
    views = {"today": [V.state == "PLANNED", V.planned_on <= today()], "open": [V.state == "PLANNED"], "done": [V.state == "DONE"], "all": []}
    if view not in views:
        raise bad_request("This list is not known.")
    counts = {name: await db.scalar(select(func.count()).select_from(base.where(*w).subquery())) or 0 for name, w in views.items()}
    rows = list((await db.execute(base.where(*views[view]).order_by(V.planned_on.desc() if view in ("done", "all") else V.planned_on, V.visit_no).limit(1000))).scalars().all())
    wards = await wards_of(db, ctx.tenant_id)
    out = [visit_dict(v, wards) for v in rows]
    if lat is not None and lng is not None:
        for x in out:
            x["distanceM"] = round(geo.distance_m((lng, lat), (x["longitude"], x["latitude"]))) if x["latitude"] is not None else None
        if view in ("today", "open"):
            out.sort(key=lambda x: (x["distanceM"] is None, x["distanceM"] or 0))
    return {**page(out[skip:skip + limit], len(out), skip, limit), "counts": counts}


async def _visit(db: AsyncSession, ctx: TplContext, visit_no: str, lock: bool = False) -> TplVisit:
    stmt = select(V).where(V.tenant_id == ctx.tenant_id, V.visit_no == visit_no)
    v = await db.scalar(stmt.with_for_update() if lock else stmt)
    if v is None:
        raise not_found("This visit was not found.")
    ctx.ensure_scope(v.ward_id)
    return v


async def _report_asks(db: AsyncSession, ctx: TplContext, v: TplVisit, case: TplCase) -> List[Dict[str, Any]]:
    flow = FLOWS[case.kind]
    own = await flow.visit_asks(db, ctx, case, v.purpose) if flow.visit_asks else []
    return [ask("proof", "Photo at the site", "proof"), *own, ask("photos", "More photos", "files", optional=True), ask("note", "What you saw", "long", min=5, max=2000)]


@router.get("/visits/{visit_no}/form")
async def visit_form(visit_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("visits.do")
    v = await _visit(db, ctx, visit_no)
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == v.ref_no))
    return {**visit_dict(v), "fields": await _report_asks(db, ctx, v, case) if v.state == "PLANNED" else []}


@router.post("/visits/{visit_no}/report")
async def report(visit_no: str, p: ActIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("visits.do")
    v = await _visit(db, ctx, visit_no, lock=True)
    if v.state != "PLANNED":
        raise bad_request("This visit is already reported.")
    if v.assigned_to and v.assigned_to != ctx.username and not ctx.can("visits.plan"):
        raise bad_request("This visit was given to somebody else.")
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == v.ref_no).with_for_update())
    answers = read(await _report_asks(db, ctx, v, case), p.values, ctx.tenant_id)
    v.state, v.done_by, v.done_at, v.note = "DONE", ctx.username, utcnow(), answers["note"]
    v.seen_latitude, v.seen_longitude = answers["latitude"], answers["longitude"]
    if v.latitude is not None:
        spot = case.geometry or {"type": "Point", "coordinates": [v.longitude, v.latitude]}
        v.away_m = round(geo.distance_from(spot, answers["longitude"], answers["latitude"]))
    v.photos_json = dumps([answers["photoRef"], *(answers.get("photos") or [])])
    found = {k: x for k, x in answers.items() if k not in ("photoRef", "latitude", "longitude", "photos", "note") and x is not None}
    v.found_json = dumps(found)
    limit = (await get_setting(db, ctx.tenant_id, "visits"))["awayM"]
    far = v.away_m is not None and v.away_m > limit
    note(db, ctx, "CASE", case.case_no, f"Site visited: {v.note}" + (f" (reported {v.away_m} m from the site)" if far else ""), te=f"స్థలాన్ని సందర్శించారు: {v.note}")
    audit(db, ctx, "VISIT_REPORTED", "visit", v.visit_no, None, {"found": found, "awayM": v.away_m})
    await db.flush()
    flow = FLOWS[case.kind]
    said = await flow.visited(db, ctx, case, v, found) if flow.visited else None
    out = {"visitNo": v.visit_no, "awayM": v.away_m, "message": said or ("Visit reported." + (f" You were {v.away_m} m from the site; the report says so." if far else ""))}
    await db.commit()
    await after_save(db, ctx)
    return out


@router.post("/visits/{visit_no}/call-off")
async def call_off(visit_no: str, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("visits.plan")
    v = await _visit(db, ctx, visit_no, lock=True)
    if v.state != "PLANNED":
        raise bad_request("Only a visit still to be made can be called off.")
    v.state, v.note = "CALLED_OFF", p.reason
    note(db, ctx, "CASE", v.ref_no, f"Visit called off: {p.reason}", te=f"సందర్శన రద్దు: {p.reason}")
    await db.commit()
    return {"message": "Visit called off."}
