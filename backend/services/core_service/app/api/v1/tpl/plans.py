"""
The master plan and every change to it, as versions with dates (SRS TPL-FR-001). A plan is drawn or loaded from the authority's file, published for
objections, approved with the council's resolution, and comes into force on its day. Then it closes the pieces it replaces and writes the City Map's own
roads, land use and ward outlines, so every module that reads the map follows the plan in force.

A piece is never edited once in force: the next plan ends it and puts another in its place. "What was the zone in March?" always has an answer.
"""
import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, counted, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.redis import redis_client
from app.core.tpl_calc import FT, metres, number_text
from app.core.tpl_rules import LAND_OWNERS
from app.db.gis_models import GisFeature, GisGeometry
from app.db.models import Ward
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplPlan, TplPlanFeature, TplObjection
from app.schemas.tpl import SHAPES, ObjectionIn, PlanApproveIn, PlanFileIn, PlanIn, PlanPieceIn, PublishIn, ReasonIn

from .common import TplContext, audit, day_text, get_setting, history, new_doc_no, note, tpl_context, wards_of
from .objections import add_objection, objection_counts, open_objections
from .rules import rules_on
from .shapes import on_day, piece_shape, pieces_near

router = APIRouter()

LAYERS = {"LANDUSE": "Land use", "ROAD": "Roads", "WARD": "Wards", "SURVEY": "Survey numbers"}
STATES = {"DRAFT": "Being prepared", "OBJECTIONS": "Open for objections", "APPROVED": "Approved, waiting for its day", "IN_FORCE": "In force", "REPLACED": "Replaced", "WITHDRAWN": "Withdrawn"}
MAX_PIECES = 5000
F = TplPlanFeature


async def get_plan(db: AsyncSession, ctx: TplContext, plan_no: str, lock: bool = False) -> TplPlan:
    stmt = select(TplPlan).where(TplPlan.tenant_id == ctx.tenant_id, TplPlan.plan_no == plan_no)
    plan = await db.scalar(stmt.with_for_update() if lock else stmt)
    if plan is None:
        raise not_found("This plan was not found.")
    return plan


def plan_dict(p: TplPlan, objections: Optional[Dict[str, int]] = None, pieces: Optional[int] = None) -> Dict[str, Any]:
    return {"planNo": p.plan_no, "name": p.name, "nameTe": p.name_te, "kind": p.kind, "state": p.state, "stateText": STATES[p.state], "preparedBy": p.prepared_by, "source": p.source, "about": p.about, "aboutTe": p.about_te,
            "replaces": loads(p.replaces_json, []), "caseNo": p.case_no, "publishedOn": p.published_on, "objectionsUntil": p.objections_until, "openNow": p.state == "OBJECTIONS" and today() <= p.objections_until,
            "resolutionNo": p.resolution_no, "resolutionOn": p.resolution_on, "notificationNo": p.notification_no, "approvedBy": p.approved_by, "approvedAt": p.approved_at, "effectiveFrom": p.effective_from, "endNote": p.end_note,
            "createdBy": p.created_by, "createdAt": p.created_at, "objections": objections or {"all": 0, "open": 0}, "pieces": pieces}


async def _counts(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, int]:
    return dict((await db.execute(select(F.plan_id, func.count()).where(F.tenant_id == tenant_id, F.plan_id.in_(ids)).group_by(F.plan_id))).all()) if ids else {}


@router.get("/plans")
async def list_plans(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view")
    P = TplPlan
    stmt = select(P).where(P.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(P.plan_no.ilike(like), P.name.ilike(like), P.resolution_no.ilike(like), P.notification_no.ilike(like), P.case_no.ilike(like)))
    if state:
        stmt = stmt.where(P.state == state)
    rows, total = await paginate(db, stmt.order_by(P.created_at.desc(), P.plan_no.desc()), skip, limit)
    plans = [p for p, in rows]
    said, sizes = await objection_counts(db, ctx.tenant_id, "PLAN", [p.plan_no for p in plans]), await _counts(db, ctx.tenant_id, [p.id for p in plans])
    return page([plan_dict(p, said[p.plan_no], sizes.get(p.id, 0)) for p in plans], total, skip, limit)


@router.get("/plans/choices")
async def choices(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What a piece can be, for the drawing form."""
    ctx.require("plans.view", "check.use")
    rules = await rules_on(db, ctx.tenant_id)
    uses = {u: z for z in rules["zones"] for u in z["landUses"]}
    return {"landUses": [{"code": u, "name": z["name"], "nameTe": z.get("nameTe"), "zone": z["code"]} for u, z in uses.items()], "owners": [{"code": k, "name": v[0], "nameTe": v[1]} for k, v in LAND_OWNERS.items()],
            "wards": [{"number": w.ward_number, "name": w.ward_name} for w in (await wards_of(db, ctx.tenant_id)).values()], "layers": [{"code": k, "name": v} for k, v in LAYERS.items()]}


@router.post("/plans", status_code=201)
async def new_plan(p: PlanIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("plans.manage")
    plan = TplPlan(tenant_id=ctx.tenant_id, plan_no=await new_doc_no(db, ctx.tenant_id, "TPN", "plan"), name=p.name, name_te=p.name_te, kind=p.kind, prepared_by=p.prepared_by, source=p.source, about=p.about, about_te=p.about_te,
                   created_by=ctx.username)
    db.add(plan)
    from .uploads import keep_papers
    keep_papers(db, ctx, "PLAN", plan.plan_no, p.papers, "PLAN", "Plan document", public=True)
    note(db, ctx, "PLAN", plan.plan_no, "Draft started")
    audit(db, ctx, "PLAN_STARTED", "plan", plan.plan_no, None, p.model_dump())
    await db.commit()
    return {"planNo": plan.plan_no, "message": "Draft saved. Now draw or load what it changes."}


async def standing(db: AsyncSession, tenant_id: str, pairs: Iterable[Tuple[str, str]], on: Optional[datetime.date] = None) -> Dict[Tuple[str, str], TplPlanFeature]:
    """(layer, key) -> the piece in force."""
    want = list(pairs)
    out: Dict[Tuple[str, str], TplPlanFeature] = {}
    for layer in {layer for layer, _ in want}:
        keys = [k for x, k in want if x == layer]
        for i in range(0, len(keys), 500):
            for f in (await db.execute(select(F).where(F.tenant_id == tenant_id, F.layer == layer, F.feature_key.in_(keys[i:i + 500]), *on_day(F, on or today())))).scalars().all():
                out[(layer, f.feature_key)] = f
    return out


def _kind_name(rules: Dict[str, Any], f: Any) -> str:
    if f.layer == "LANDUSE":
        return next((z["name"] for z in rules["zones"] if f.kind in z["landUses"]), f.kind or "")
    if f.layer == "SURVEY":
        return LAND_OWNERS.get(f.kind or "PRIVATE", ("Private land",))[0]
    if f.layer == "ROAD":
        return f"{metres(f.width_m) if f.width_m else 'width not known'}" + (f", planned {metres(f.planned_width_m)}" if f.planned_width_m and f.planned_width_m > (f.width_m or 0) else "")
    return "Ward outline"


def _kind_te(rules: Dict[str, Any], f: Any) -> str:
    if f.layer == "LANDUSE":
        return next((z["nameTe"] for z in rules["zones"] if f.kind in z["landUses"]), f.kind or "")
    if f.layer == "SURVEY":
        return LAND_OWNERS.get(f.kind or "PRIVATE", ("", "ప్రైవేటు భూమి"))[1]
    if f.layer == "ROAD":
        return (f"{number_text(f.width_m)} మీ" if f.width_m else "వెడల్పు తెలియదు") + (f", ప్రణాళికలో {number_text(f.planned_width_m)} మీ" if f.planned_width_m and f.planned_width_m > (f.width_m or 0) else "")
    return "వార్డు సరిహద్దు"


def _change_te(rules: Dict[str, Any], f: TplPlanFeature, was: Optional[TplPlanFeature]) -> str:
    """What `_change_text` says, for people who read the draft in Telugu."""
    if f.takes_away:
        return f"తొలగింపు (ఇంతకు ముందు: {_kind_te(rules, was)})" if was else "తొలగింపు"
    now = _kind_te(rules, f)
    if was is None:
        return f"కొత్తది: {now}"
    before = _kind_te(rules, was)
    if before != now:
        return f"ఇప్పుడు: {before}. మార్పు తర్వాత: {now}"
    return "కొత్త హద్దులు" if was.geometry != f.geometry else "మార్పు లేదు"


def _change_text(rules: Dict[str, Any], f: TplPlanFeature, was: Optional[TplPlanFeature]) -> str:
    if f.takes_away:
        return f"Taken away (was {_kind_name(rules, was).lower()})" if was else "Taken away"
    now = _kind_name(rules, f)
    if was is None:
        return f"New: {now.lower()}"
    before = _kind_name(rules, was)
    if before != now:
        return f"{before} becomes {now.lower()}"
    return "New outline" if was.geometry != f.geometry else "As before"


@router.get("/open-plans")
async def open_plans(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Draft plans anyone may object to now, with what each changes; a citizen also sees what they have sent."""
    ctx.require("check.use")
    from .objections import objection_dict
    rows = (await db.execute(select(TplPlan).where(TplPlan.tenant_id == ctx.tenant_id, TplPlan.state == "OBJECTIONS", TplPlan.objections_until >= today()).order_by(TplPlan.objections_until))).scalars().all()
    out = []
    for p in rows:
        O = TplObjection
        mine = (await db.execute(select(O).where(O.tenant_id == ctx.tenant_id, O.ref_type == "PLAN", O.ref_no == p.plan_no, O.username == ctx.username).order_by(O.created_at.desc()))).scalars().all() if ctx.is_citizen else []
        out.append({**await plan_page(db, ctx, p), "refType": "PLAN", "createdBy": None, "approvedBy": None, "mine": [objection_dict(o) for o in mine]})
    from .landuse import open_notices
    from .roads import open_roads
    return out + await open_notices(db, ctx) + await open_roads(db, ctx)


@router.get("/plans/{plan_no}")
async def one_plan(plan_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """A plan with everything it changes, drawn beside what stands today."""
    ctx.require("plans.view")
    p = await get_plan(db, ctx, plan_no)
    return {**await plan_page(db, ctx, p), "history": await history(db, ctx.tenant_id, "PLAN", p.plan_no),
            "can": {"edit": ctx.can("plans.manage") and p.state == "DRAFT", "publish": ctx.can("plans.manage") and p.state == "DRAFT", "approve": ctx.can("plans.approve") and p.state == "OBJECTIONS",
                    "withdraw": ctx.can("plans.manage") and p.state in ("DRAFT", "OBJECTIONS", "APPROVED")}}


async def plan_page(db: AsyncSession, ctx: TplContext, p: TplPlan) -> Dict[str, Any]:
    from .uploads import papers_of
    rows = list((await db.execute(select(F).where(F.plan_id == p.id).order_by(F.layer, F.name, F.feature_key).limit(MAX_PIECES))).scalars().all())
    rules = await rules_on(db, ctx.tenant_id)
    # a draft is compared with today, a plan in force with the day before it came
    before = await standing(db, ctx.tenant_id, [(f.layer, f.feature_key) for f in rows], None if p.applied_at is None else p.effective_from - datetime.timedelta(days=1))
    pieces = []
    for f in rows:
        was = before.get((f.layer, f.feature_key))
        shape = piece_shape(f, takesAway=f.takes_away, note=f.note, kindName=_kind_name(rules, f), change=_change_text(rules, f, was), changeTe=_change_te(rules, f, was))
        if f.takes_away and was is not None:
            shape.update(geometry=was.geometry, name=f.name or was.name)
        pieces.append(shape)
    said = await objection_counts(db, ctx.tenant_id, "PLAN", [p.plan_no])
    return {**plan_dict(p, said[p.plan_no], len(rows)), "features": pieces, "papers": await papers_of(db, ctx.tenant_id, "PLAN", p.plan_no)}


async def _editable(db: AsyncSession, ctx: TplContext, plan_no: str) -> TplPlan:
    ctx.require("plans.manage")
    p = await get_plan(db, ctx, plan_no, lock=True)
    if p.state != "DRAFT":
        raise bad_request("Only a draft can be changed. Withdraw this plan and start another.")
    return p


async def _checked(db: AsyncSession, ctx: TplContext, layer: str, key: Optional[str], kind: Optional[str], width: Optional[float], takes_away: bool, wards: Dict[str, Ward]) -> None:
    if takes_away:
        if layer == "WARD":
            raise bad_request("A ward cannot be taken away here.")
        return
    if layer == "LANDUSE":
        uses = {u for z in (await rules_on(db, ctx.tenant_id))["zones"] for u in z["landUses"]}
        if kind not in uses:
            raise bad_request("Choose a land use.")
    elif layer == "SURVEY" and kind not in LAND_OWNERS:
        raise bad_request("Say whose land this survey number is.")
    elif layer == "ROAD" and not width:
        raise bad_request("Give the road's width in metres.")
    elif layer == "WARD" and str(key) not in {str(w.ward_number) for w in wards.values()}:
        raise bad_request("Choose a ward of this city.")


def _fill(f: TplPlanFeature, geometry: Optional[Dict[str, Any]]) -> None:
    f.geometry = geometry
    if geometry:
        f.min_lng, f.min_lat, f.max_lng, f.max_lat = geo.shape_bbox(geometry)


@router.post("/plans/{plan_no}/pieces", status_code=201)
async def add_piece(plan_no: str, p: PlanPieceIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Draws one piece, or says that one in force ends. A second piece with the same name in the plan replaces the first."""
    plan = await _editable(db, ctx, plan_no)
    was = (await standing(db, ctx.tenant_id, [(p.layer, p.key)])).get((p.layer, p.key)) if p.key else None
    if p.takes_away and was is None:
        raise bad_request("This piece is not in force, so there is nothing to take away.")
    await _checked(db, ctx, p.layer, p.key, p.kind, p.width_m, p.takes_away, await wards_of(db, ctx.tenant_id))
    if p.geometry is None and was is not None and not p.takes_away:
        p.geometry = was.geometry
    if p.geometry is None and not p.takes_away:
        raise bad_request("Draw it on the map.")
    if p.layer == "ROAD" and p.planned_width_m and p.width_m and p.planned_width_m < p.width_m:
        raise bad_request("The planned width cannot be less than the road's width today.")
    f = await _put(db, ctx, plan, p.layer, p.key or f"{plan.plan_no}/{await _next_piece(db, plan)}", p.geometry, name=p.name or (was.name if was else None), kind=p.kind, width=p.width_m, planned=p.planned_width_m,
                   note_=p.note, takes_away=p.takes_away, approximate=not p.surveyed if p.geometry is not None and (was is None or p.geometry != was.geometry) else (was.is_approximate if was else True), notified=bool(was and was.notified))
    await db.commit()
    return {"id": f.id, "message": "Added to the draft."}


async def _next_piece(db: AsyncSession, plan: TplPlan) -> int:
    return (await db.scalar(select(func.count()).select_from(TplPlanFeature).where(F.plan_id == plan.id)) or 0) + 1


async def _put(db: AsyncSession, ctx: TplContext, plan: TplPlan, layer: str, key: str, geometry: Any, *, name: Optional[str] = None, kind: Optional[str] = None, width: Optional[float] = None, planned: Optional[float] = None,
               note_: Optional[str] = None, takes_away: bool = False, approximate: bool = False, notified: bool = False, found: Optional[Dict[Tuple[str, str], TplPlanFeature]] = None) -> TplPlanFeature:
    f = found.get((layer, key)) if found is not None else await db.scalar(select(F).where(F.plan_id == plan.id, F.layer == layer, F.feature_key == key))
    if f is None:
        f = TplPlanFeature(tenant_id=ctx.tenant_id, plan_id=plan.id, layer=layer, feature_key=key)
        db.add(f)
        if found is not None:
            found[(layer, key)] = f
    f.name, f.kind, f.width_m, f.planned_width_m, f.note, f.takes_away, f.is_approximate, f.notified = name, kind, width, planned, note_, takes_away, approximate, notified
    _fill(f, None if takes_away else geometry)
    await db.flush() if found is None else None
    return f


@router.post("/plans/{plan_no}/pieces/{piece_id}/remove")
async def drop_piece(plan_no: str, piece_id: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    plan = await _editable(db, ctx, plan_no)
    f = await db.scalar(select(F).where(F.plan_id == plan.id, F.id == piece_id))
    if f is None:
        raise not_found("This piece is not in the draft.")
    await db.delete(f)
    await db.commit()
    return {"message": "Left out of the draft."}


@router.post("/plans/{plan_no}/file")
async def load_file(plan_no: str, p: PlanFileIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Loads the authority's GeoJSON file into a draft. Each feature names itself (id, name, ward_number or survey_no) and says what it is (land_use, width_m and
    planned_width_m, or owner). What cannot be read is listed back; nothing is guessed.
    """
    from app.api.v1.gis.router import USE_WORDS, _number
    plan = await _editable(db, ctx, plan_no)
    feats = p.features.get("features") if p.features.get("type") == "FeatureCollection" else None
    if not isinstance(feats, list) or not feats:
        raise bad_request("Send a GeoJSON file with a list of features.")
    if len(feats) > MAX_PIECES:
        raise bad_request(f"Send at most {MAX_PIECES:,} shapes at a time.")
    wards = await wards_of(db, ctx.tenant_id)
    uses = {u for z in (await rules_on(db, ctx.tenant_id))["zones"] for u in z["landUses"]}
    found = {(f.layer, f.feature_key): f for f in (await db.execute(select(F).where(F.plan_id == plan.id))).scalars().all()}
    problems, loaded = [], 0
    for i, feat in enumerate(feats, start=1):
        props, geometry = (feat or {}).get("properties") or {}, (feat or {}).get("geometry") or {}
        name = str(props.get("name") or props.get("road_name") or props.get("survey_no") or "").strip()[:150] or None
        label = name or f"shape {i}"
        if geometry.get("type") not in SHAPES[p.layer] or not geo.valid_shape(geometry):
            problems.append(f"{label}: the shape cannot be read")
            continue
        kind, width, planned = None, None, None
        key = str(props.get("id") or props.get("@id") or "").strip()
        if p.layer == "LANDUSE":
            word = str(props.get("land_use") or props.get("landuse") or props.get("use") or "").strip().upper().replace(" ", "_")
            kind = USE_WORDS.get(word, word)
            if kind not in uses:
                problems.append(f"{label}: " + (f"{word.lower().replace('_', ' ')} is not a land use in the building rules" if word else "no land use is given"))
                continue
        elif p.layer == "ROAD":
            width = _number(props.get("width_m")) or (round(_number(props["width_ft"]) * FT, 2) if _number(props.get("width_ft")) else None)
            planned = _number(props.get("planned_width_m")) or _number(props.get("proposed_width_m")) or None
            if not width:
                problems.append(f"{label}: no width")
                continue
            planned = max(planned, width) if planned else None
        elif p.layer == "WARD":
            key = str(props.get("ward_number") or props.get("wardNumber") or key).strip()
            if key not in {str(w.ward_number) for w in wards.values()}:
                problems.append(f"{label}: no ward {key or 'number'}")
                continue
        else:
            key = str(props.get("survey_no") or key).strip()
            kind = str(props.get("owner") or props.get("land_type") or "PRIVATE").strip().upper()
            if not key or kind not in LAND_OWNERS:
                problems.append(f"{label}: {'no survey number' if not key else 'unknown owner ' + kind.lower()}")
                continue
        lng, lat = geo.corners(geometry)[0]
        await _put(db, ctx, plan, p.layer, (key or f"{name or kind}@{lng:.5f},{lat:.5f}")[:120], {"type": geometry["type"], "coordinates": geometry["coordinates"]}, name=name, kind=kind, width=width, planned=planned,
                   approximate=not p.surveyed, notified=str(props.get("notified") or "").lower() in ("true", "yes", "1"), found=found)
        loaded += 1
    if not loaded:
        raise bad_request("Nothing in the file could be used. " + "; ".join(problems[:3]))
    whole = set(loads(plan.replaces_json, []))
    whole = whole | {p.layer} if p.whole else whole - {p.layer}
    plan.replaces_json = dumps(sorted(whole))
    note(db, ctx, "PLAN", plan.plan_no, f"{loaded} {'shape' if loaded == 1 else 'shapes'} loaded from a file: {LAYERS[p.layer].lower()}" + (", the complete layer" if p.whole else ""), public=False)
    audit(db, ctx, "PLAN_FILE", "plan", plan.plan_no, None, {"layer": p.layer, "loaded": loaded, "problems": len(problems), "whole": p.whole})
    await db.commit()
    return {"loaded": loaded, "problems": problems[:50], "problemCount": len(problems), "message": f"{loaded} {'shape' if loaded == 1 else 'shapes'} loaded" + (f", {len(problems)} left out" if problems else "") + "."}


@router.post("/plans/{plan_no}/publish")
async def publish(plan_no: str, p: PublishIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Opens a draft for objections: it is on the public page from now until the last day."""
    plan = await _editable(db, ctx, plan_no)
    if not await db.scalar(select(func.count()).select_from(TplPlanFeature).where(F.plan_id == plan.id)):
        raise bad_request("Draw or load what the plan changes first.")
    least = (await get_setting(db, ctx.tenant_id, "objections"))["days"]
    days = p.days or least
    if days < min(15, least):
        raise bad_request(f"People need at least {min(15, least)} days to object.")
    plan.state, plan.published_on, plan.objections_until = "OBJECTIONS", today(), today() + datetime.timedelta(days=days)
    note(db, ctx, "PLAN", plan.plan_no, f"Published for objections until {day_text(plan.objections_until)}")
    audit(db, ctx, "PLAN_PUBLISHED", "plan", plan.plan_no, None, {"until": plan.objections_until})
    await db.commit()
    return {"message": f"Published. People can object until {day_text(plan.objections_until)}."}


@router.post("/plans/{plan_no}/objections", status_code=201)
async def object_to_plan(plan_no: str, p: ObjectionIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """A citizen's own objection, or one brought to the office on paper."""
    ctx.require("portal.use", "plans.manage")
    plan = await get_plan(db, ctx, plan_no)
    row = await add_objection(db, ctx, "PLAN", plan.plan_no, plan.objections_until if plan.state == "OBJECTIONS" else None, p, plan.name)
    await db.commit()
    return {"objectionNo": row.objection_no, "message": f"Your objection is recorded as {row.objection_no}."}


@router.post("/plans/{plan_no}/approve")
async def approve(plan_no: str, p: PlanApproveIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("plans.approve")
    plan = await get_plan(db, ctx, plan_no, lock=True)
    if plan.state != "OBJECTIONS":
        raise bad_request("Only a plan that was published for objections can be approved.")
    if today() <= plan.objections_until:
        raise bad_request(f"People can object until {day_text(plan.objections_until)}. It can be approved after that.")
    waiting = await open_objections(db, ctx.tenant_id, "PLAN", plan.plan_no)
    if waiting:
        raise bad_request(f"{waiting} {'objection is' if waiting == 1 else 'objections are'} not answered yet.")
    if p.resolution_on > today():
        raise bad_request("The resolution cannot be dated in the future.")
    if p.effective_from < today():
        raise bad_request("A plan comes into force today or later.")
    plan.state, plan.resolution_no, plan.resolution_on, plan.notification_no, plan.effective_from = "APPROVED", p.resolution_no, p.resolution_on, p.notification_no, p.effective_from
    plan.approved_by, plan.approved_at = ctx.username, utcnow()
    note(db, ctx, "PLAN", plan.plan_no, f"Approved by resolution {p.resolution_no}, in force from {day_text(p.effective_from)}")
    audit(db, ctx, "PLAN_APPROVED", "plan", plan.plan_no, None, p.model_dump())
    said = f"Approved. It comes into force on {day_text(p.effective_from)}."
    if p.effective_from <= today():
        said = await bring_into_force(db, ctx, plan)
    await db.commit()
    await forget_shapes(ctx.tenant_id)
    return {"message": said}


@router.post("/plans/{plan_no}/withdraw")
async def withdraw(plan_no: str, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("plans.manage")
    plan = await get_plan(db, ctx, plan_no, lock=True)
    if plan.state not in ("DRAFT", "OBJECTIONS", "APPROVED"):
        raise bad_request("A plan in force ends when another replaces it.")
    if plan.state == "APPROVED" and not ctx.can("plans.approve"):
        raise bad_request("Only the Commissioner can withdraw an approved plan.")
    plan.state, plan.end_note = "WITHDRAWN", p.reason
    note(db, ctx, "PLAN", plan.plan_no, f"Withdrawn: {p.reason}")
    audit(db, ctx, "PLAN_WITHDRAWN", "plan", plan.plan_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": "Withdrawn."}


# ------------------------------------------------------------------------------------------------
# Coming into force
# ------------------------------------------------------------------------------------------------

async def forget_shapes(tenant_id: str) -> None:
    """The City Map keeps ward outlines for ten minutes; a new one shows at once."""
    for kind in ("WARD", "ZONE"):
        await redis_client.delete(f"stats:tenant:{tenant_id}:sub:{tenant_id}:gis:{kind}")


async def bring_into_force(db: AsyncSession, ctx: TplContext, plan: TplPlan) -> str:
    """Ends what the plan replaces, starts what it brings and writes the City Map. The caller commits."""
    from .recheck import recheck_all
    day = today()
    pieces = list((await db.execute(select(F).where(F.plan_id == plan.id))).scalars().all())
    old = await standing(db, ctx.tenant_id, [(f.layer, f.feature_key) for f in pieces], day)
    for layer in loads(plan.replaces_json, []):  # the file was the complete layer: whatever it leaves out ends
        for f in (await db.execute(select(F).where(F.tenant_id == ctx.tenant_id, F.layer == layer, *on_day(F, day)))).scalars().all():
            old.setdefault((layer, f.feature_key), f)
    coming = {(f.layer, f.feature_key): f for f in pieces if not f.takes_away}
    for f in old.values():
        f.valid_to = day
    for f in pieces:
        f.valid_from, f.valid_to = day, (day if f.takes_away else None)
    plan.state, plan.effective_from, plan.applied_at = "IN_FORCE", day, utcnow()
    await db.flush()
    moved = await _write_map(db, ctx, coming, [k for k in old if k not in coming])
    boxes = [(f.min_lng, f.min_lat, f.max_lng, f.max_lat) for f in [*old.values(), *coming.values()] if f.min_lng is not None]
    for no in (await db.execute(select(TplPlan).where(TplPlan.tenant_id == ctx.tenant_id, TplPlan.state == "IN_FORCE", TplPlan.id != plan.id,
                                                      TplPlan.id.not_in(select(F.plan_id).where(F.tenant_id == ctx.tenant_id, F.valid_from.is_not(None), F.valid_to.is_(None)))))).scalars().all():
        no.state = "REPLACED"
    said = f"In force. {len(coming)} {'piece' if len(coming) == 1 else 'pieces'} on the map"
    if moved:
        said += f"; {moved} {'property lies' if moved == 1 else 'properties lie'} outside the new outline of its ward and should be looked at"
    changed = await recheck_all(db, ctx, f"{plan.name} came into force", boxes)
    note(db, ctx, "PLAN", plan.plan_no, "Came into force")
    audit(db, ctx, "PLAN_IN_FORCE", "plan", plan.plan_no, None, {"pieces": len(pieces), "ended": len(old), "propertiesOutsideWard": moved, "rechecked": changed})
    return said + (f"; {changed} waiting {'application has' if changed == 1 else 'applications have'} a new answer." if changed else ".")


async def _write_map(db: AsyncSession, ctx: TplContext, coming: Dict[Tuple[str, str], TplPlanFeature], gone: List[Tuple[str, str]]) -> int:
    """The City Map's own rows for the plan now in force. Returns how many properties lie outside a ward outline that changed."""
    for layer in ("LANDUSE", "ROAD"):
        keys = [k for x, k in [*coming, *gone] if x == layer]
        have = {}
        for i in range(0, len(keys), 500):
            have.update({g.feature_key: g for g in (await db.execute(select(GisFeature).where(GisFeature.tenant_id == ctx.tenant_id, GisFeature.layer == layer, GisFeature.feature_key.in_(keys[i:i + 500])))).scalars().all()})
        for key in (k for x, k in gone if x == layer):
            if key in have:
                await db.delete(have[key])
        for (x, key), f in coming.items():
            if x != layer:
                continue
            g = have.get(key)
            if g is None:
                g = GisFeature(tenant_id=ctx.tenant_id, layer=layer, feature_key=key)
                db.add(g)
            g.name, g.kind, g.notified, g.geometry, g.is_approximate, g.source, g.updated_by = f.name, f.kind, f.notified, f.geometry, f.is_approximate, "DEMO_APPROX" if f.is_approximate else "IMPORT", ctx.username
            g.width_ft = round(f.width_m / FT, 1) if f.width_m else None
            g.min_lng, g.min_lat, g.max_lng, g.max_lat = f.min_lng, f.min_lat, f.max_lng, f.max_lat
    moved = 0
    wards = {str(w.ward_number): w for w in (await wards_of(db, ctx.tenant_id)).values()}
    for (x, key), f in coming.items():
        if x != "WARD" or key not in wards:
            continue
        ward = wards[key]
        g = await db.scalar(select(GisGeometry).where(GisGeometry.tenant_id == ctx.tenant_id, GisGeometry.kind == "WARD", GisGeometry.ref_id == ward.id))
        if g is None:
            g = GisGeometry(tenant_id=ctx.tenant_id, kind="WARD", ref_id=ward.id)
            db.add(g)
        g.geometry, g.min_lng, g.min_lat, g.max_lng, g.max_lat = f.geometry, f.min_lng, f.min_lat, f.max_lng, f.max_lat
        g.is_approximate, g.source, g.updated_by = f.is_approximate, "DEMO_APPROX" if f.is_approximate else "IMPORT", ctx.username
        spots = (await db.execute(select(PtxProperty.longitude, PtxProperty.latitude).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.ward_id == ward.id, PtxProperty.status == "ACTIVE", PtxProperty.longitude.is_not(None),
                                                                                             PtxProperty.location_pending.is_(False)))).all()
        moved += sum(1 for lng, lat in spots if not geo.contains(f.geometry, lng, lat))
    await db.flush()
    return moved


async def plans_due(db: AsyncSession, ctx: TplContext) -> List[str]:
    """Approved plans whose day has come."""
    rows = (await db.execute(select(TplPlan).where(TplPlan.tenant_id == ctx.tenant_id, TplPlan.state == "APPROVED", TplPlan.effective_from <= today()).order_by(TplPlan.effective_from, TplPlan.approved_at))).scalars().all()
    for plan in rows:
        await bring_into_force(db, ctx, plan)
    return [p.plan_no for p in rows]


async def follow_map(db: AsyncSession, ctx: TplContext, name: str, layers: Sequence[str] = ("ROAD", "LANDUSE", "WARD"), keys: Optional[Sequence[str]] = None) -> Optional[TplPlan]:
    """
    Takes what the City Map holds into the plan: once when Town Planning starts, and again whenever an administrator loads a file there. Only what differs
    from the plan in force is taken, as a plan of its own, so the two never disagree.
    """
    rows: List[Tuple[str, str, Any, Dict[str, Any]]] = []
    G = GisFeature
    for g in (await db.execute(select(G).where(G.tenant_id == ctx.tenant_id, G.layer.in_([x for x in layers if x != "WARD"])))).scalars().all():
        rows.append((g.layer, g.feature_key, g.geometry, {"name": g.name, "kind": g.kind, "width": round(g.width_ft * FT, 2) if g.width_ft else None, "approximate": g.is_approximate, "notified": bool(g.notified)}))
    if "WARD" in layers:
        numbers = {w.id: w for w in (await wards_of(db, ctx.tenant_id)).values()}
        for g in (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == ctx.tenant_id, GisGeometry.kind == "WARD"))).scalars().all():
            if g.ref_id in numbers:
                w = numbers[g.ref_id]
                rows.append(("WARD", str(w.ward_number), g.geometry, {"name": w.ward_name, "approximate": g.is_approximate}))
    if keys is not None:
        rows = [r for r in rows if r[1] in set(keys)]
    now = {}
    for f in (await db.execute(select(F).where(F.tenant_id == ctx.tenant_id, F.layer.in_(layers), *on_day(F, today())))).scalars().all():
        now[(f.layer, f.feature_key)] = f
    fresh = []
    for layer, key, geometry, facts in rows:
        f = now.get((layer, key))
        same_width = f is not None and abs((f.width_m or 0) - (facts.get("width") or 0)) < 0.05
        if f is None or f.geometry != geometry or f.kind != facts.get("kind") or not same_width or f.is_approximate != facts["approximate"] or bool(f.notified) != facts.get("notified", False):
            fresh.append((layer, key, geometry, facts, f))
    if not fresh:
        return None
    plan = TplPlan(tenant_id=ctx.tenant_id, plan_no=await new_doc_no(db, ctx.tenant_id, "TPN", "plan"), name=name, kind="MAP", state="IN_FORCE", source="The City Map", effective_from=today(), applied_at=utcnow(), created_by=ctx.username)
    db.add(plan)
    await db.flush()
    found: Dict[Tuple[str, str], TplPlanFeature] = {}
    boxes = []
    for layer, key, geometry, facts, was in fresh:
        if was is not None:
            was.valid_to = today()
            if was.min_lng is not None:
                boxes.append((was.min_lng, was.min_lat, was.max_lng, was.max_lat))
        planned = was.planned_width_m if was is not None and (was.planned_width_m or 0) > (facts.get("width") or 0) else None  # a new width today does not undo what is planned
        f = await _put(db, ctx, plan, layer, key, geometry, found=found, planned=planned, **facts)
        f.valid_from = today()
        boxes.append((f.min_lng, f.min_lat, f.max_lng, f.max_lat))
    note(db, ctx, "PLAN", plan.plan_no, f"{counted(len(fresh), 'piece')} taken from the City Map")
    await db.flush()
    from .recheck import recheck_all
    await recheck_all(db, ctx, name, boxes)
    return plan


# ------------------------------------------------------------------------------------------------
# The plan on the map
# ------------------------------------------------------------------------------------------------

@router.get("/plan-map")
async def plan_map(bbox: str = Query(...), layers: str = Query("LANDUSE,ROAD"), on: Optional[datetime.date] = Query(None), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The plan in force inside a map view, on any day."""
    ctx.require("plans.view", "check.use")
    box = geo.parse_bbox(bbox)
    if box is None:
        raise bad_request("This part of the map cannot be read.")
    rules = await rules_on(db, ctx.tenant_id, on)
    want = [x for x in layers.split(",") if x in LAYERS]
    rows = await pieces_near(db, ctx.tenant_id, box, on, want)
    return {"features": [piece_shape(f, kindName=_kind_name(rules, f)) for f in rows], "full": len(rows) < 2000}


@router.get("/plan-pieces")
async def plan_pieces(layer: str = Query(...), search: Optional[str] = Query(None), planned: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What is in force, as a list: every road with its widths, every survey number with its owner. `planned`: only roads that are to be widened."""
    ctx.require("plans.view")
    if layer not in LAYERS:
        raise bad_request("Choose roads, land use, wards or survey numbers.")
    stmt = select(F, TplPlan.plan_no, TplPlan.name).join(TplPlan, TplPlan.id == F.plan_id).where(F.tenant_id == ctx.tenant_id, F.layer == layer, *on_day(F, today()))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(F.name.ilike(like), F.feature_key.ilike(like), F.kind.ilike(like)))
    if planned:
        stmt = stmt.where(F.planned_width_m > func.coalesce(F.width_m, 0))
    rows, total = await paginate(db, stmt.order_by(F.name, F.feature_key), skip, limit)
    rules = await rules_on(db, ctx.tenant_id)
    return page([{**piece_shape(f, kindName=_kind_name(rules, f)), "planNo": no, "planName": name, "since": f.valid_from} for f, no, name in rows], total, skip, limit)


async def guard_same_day(db: AsyncSession, tenant_id: str, case_no: str) -> None:
    if await db.scalar(select(TplPlan.id).where(TplPlan.tenant_id == tenant_id, TplPlan.case_no == case_no, TplPlan.state != "WITHDRAWN")):
        raise conflict("The map was already changed for this application.")


async def change_use(db: AsyncSession, ctx: TplContext, *, case_no: str, title: str, geometry: Dict[str, Any], land_use: str, resolution_no: str, resolution_on: datetime.date, notification_no: Optional[str], approximate: bool) -> str:
    """An owner's approved change of land use, straight into the plan in force (TPL-FR-004)."""
    await guard_same_day(db, ctx.tenant_id, case_no)
    plan = TplPlan(tenant_id=ctx.tenant_id, plan_no=await new_doc_no(db, ctx.tenant_id, "TPN", "plan"), name=title, kind="LAND_USE", state="APPROVED", case_no=case_no, resolution_no=resolution_no, resolution_on=resolution_on,
                   notification_no=notification_no, approved_by=ctx.username, approved_at=utcnow(), effective_from=today(), created_by=ctx.username)
    db.add(plan)
    await db.flush()
    await _put(db, ctx, plan, "LANDUSE", f"case {case_no}", geometry, name=title[:150], kind=land_use, approximate=approximate)
    await bring_into_force(db, ctx, plan)
    return plan.plan_no


async def change_road(db: AsyncSession, ctx: TplContext, work: Any, *, title: str, resolution_no: Optional[str], resolution_on: Optional[datetime.date], width: Optional[float] = None, planned: Optional[float] = None) -> None:
    """
    A road's planned width, or its new width once it is widened, straight into the plan in force (TPL-FR-005). `planned` 0 takes the plan to widen it away.
    A widening of only a stretch, or of a road not on the plan, is a road of its own there.
    """
    key = work.road_key or f"work {work.work_no}"
    now = await db.scalar(select(F).where(F.tenant_id == ctx.tenant_id, F.layer == "ROAD", F.feature_key == key, *on_day(F, today())).limit(1))
    if now is not None and work.road_key and now.geometry != work.geometry:  # only a stretch: the road itself stays as it is
        key = f"work {work.work_no}"
        now = await db.scalar(select(F).where(F.tenant_id == ctx.tenant_id, F.layer == "ROAD", F.feature_key == key, *on_day(F, today())).limit(1))
    if now is None and planned == 0:
        return
    wide = width if width is not None else now.width_m if now is not None else work.width_m
    ahead = planned or None if planned is not None else None
    plan = TplPlan(tenant_id=ctx.tenant_id, plan_no=await new_doc_no(db, ctx.tenant_id, "TPN", "plan"), name=title[:200], kind="CHANGE", state="APPROVED", case_no=work.work_no, resolution_no=resolution_no, resolution_on=resolution_on, approved_by=ctx.username, approved_at=utcnow(),
                   effective_from=today(), created_by=ctx.username)
    db.add(plan)
    await db.flush()
    await _put(db, ctx, plan, "ROAD", key, work.geometry, name=(now.name if now is not None else work.name)[:150], kind=now.kind if now is not None else None, width=wide, planned=ahead, approximate=work.is_approximate, notified=now.notified if now is not None else False)
    await bring_into_force(db, ctx, plan)
