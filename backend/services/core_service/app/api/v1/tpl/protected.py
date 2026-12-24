"""
Lakes, drains, monuments, power lines and the other protected areas on the map (SRS TPL-FR-019, 023, 024). How far each kind's limit reaches is in the
building rules; an area may have a distance of its own when an order fixes one. Every change keeps the old outline with its dates and asks waiting
applications again.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, not_found, page, paginate, today
from app.core.tpl_calc import limit_of, limit_text
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplArea
from app.schemas.tpl import AreaChangeIn, AreaFileIn, AreaIn, ReasonIn

from .common import TplContext, audit, history, new_doc_no, note, tpl_context
from .recheck import recheck_all
from .rules import rules_on
from .shapes import area_facts, area_shape, areas_near, on_day

router = APIRouter()
A = TplArea
GRADES = ("LOW", "MEDIUM", "HIGH")
FACTS = ("kind", "name", "name_te", "size_ha", "width_m", "voltage_kv", "grade", "max_height_m", "own_limit_m", "order_no", "note")


def _kind(rules: Dict[str, Any], code: str) -> Dict[str, Any]:
    k = next((k for k in rules["protected"] if k["code"] == code), None)
    if k is None:
        raise bad_request("Choose the kind of area from the list.")
    return k


def area_dict(a: TplArea, k: Optional[Dict[str, Any]], shape: bool = False) -> Dict[str, Any]:
    limit = limit_of(k, area_facts(a))[0] if k else 0
    out = {"areaNo": a.area_no, "kind": a.kind, "kindName": k["name"] if k else a.kind, "group": k["group"] if k else None, "name": a.name, "nameTe": a.name_te, "sizeHa": a.size_ha, "widthM": a.width_m, "voltageKv": a.voltage_kv, "grade": a.grade,
           "maxHeightM": a.max_height_m, "ownLimitM": a.own_limit_m, "limitM": limit, "beyondM": (k.get("beyond") or {}).get("m") if k else None, "effect": limit_of(k, area_facts(a))[1] if k else None, "orderNo": a.order_no, "note": a.note,
           "authority": k["authority"] if k else None, "nocName": k["nocName"] if k else None, "source": a.order_no or (k["source"] if k else None), "approximate": a.is_approximate, "validFrom": a.valid_from, "validTo": a.valid_to, "reason": a.reason,
           "createdBy": a.created_by}
    return {**out, **{x: y for x, y in area_shape(a, limit, out["kindName"]).items() if x in ("geometry", "limit")}} if shape else out


@router.get("/areas")
async def list_areas(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), group: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view")
    kinds = {k["code"]: k for k in (await rules_on(db, ctx.tenant_id))["protected"]}
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, *on_day(A, today()))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.name.ilike(like), A.area_no.ilike(like), A.order_no.ilike(like), A.kind.in_([c for c, k in kinds.items() if search.strip().lower() in k["name"].lower()])))
    if kind:
        stmt = stmt.where(A.kind == kind)
    if group:
        stmt = stmt.where(A.kind.in_([c for c, k in kinds.items() if k["group"] == group.upper()]))
    rows, total = await paginate(db, stmt.order_by(A.kind, A.name), skip, limit)
    return page([area_dict(a, kinds.get(a.kind)) for a, in rows], total, skip, limit)


@router.get("/area-kinds")
async def area_kinds(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The kinds with their distances, and how many areas of each are on the map."""
    ctx.require("plans.view", "check.use")
    counts = dict((await db.execute(select(A.kind, func.count()).where(A.tenant_id == ctx.tenant_id, *on_day(A, today())).group_by(A.kind))).all())
    return [{**k, "limitText": limit_text(k), "count": counts.get(k["code"], 0)} for k in (await rules_on(db, ctx.tenant_id))["protected"]]


@router.get("/area-map")
async def area_map(bbox: str = Query(...), on: Optional[datetime.date] = Query(None), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view", "check.use")
    box = geo.parse_bbox(bbox)
    if box is None:
        raise bad_request("This part of the map cannot be read.")
    kinds = {k["code"]: k for k in (await rules_on(db, ctx.tenant_id, on))["protected"]}
    rows = await areas_near(db, ctx.tenant_id, box, on)
    return {"features": [area_dict(a, kinds.get(a.kind), shape=True) for a in rows], "full": len(rows) < 2000}


async def _area(db: AsyncSession, ctx: TplContext, area_no: str, lock: bool = False) -> TplArea:
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, A.area_no == area_no, *on_day(A, today()))
    a = await db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None:
        raise not_found("This area is not on the map.")
    return a


@router.get("/areas/{area_no}")
async def one_area(area_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """An area with its earlier outlines."""
    ctx.require("plans.view")
    kinds = {k["code"]: k for k in (await rules_on(db, ctx.tenant_id))["protected"]}
    rows = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.area_no == area_no).order_by(A.valid_from.desc(), A.created_at.desc()))).scalars().all()
    if not rows:
        raise not_found("This area was not found.")
    return {**area_dict(rows[0], kinds.get(rows[0].kind), shape=True), "earlier": [area_dict(a, kinds.get(a.kind)) for a in rows[1:] if a.valid_from != a.valid_to], "history": await history(db, ctx.tenant_id, "AREA", area_no)}


def _checked(rules: Dict[str, Any], p: AreaIn) -> Dict[str, Any]:
    k = _kind(rules, p.kind)
    if k.get("by") == "GRADE" and p.grade not in GRADES:
        raise bad_request("Say how badly it floods: low, medium or high.")
    if k["effect"] == "HEIGHT" and not p.max_height_m:
        raise bad_request("Give the greatest height allowed here.")
    if p.geometry["type"] == "Point" and k["code"] in ("LAKE", "WETLAND", "FOREST", "ECO", "FLOOD", "AIRPORT", "NO_ADS"):
        raise bad_request(f"Draw the outline of the {k['name'].lower()}.")
    if k["code"] == "LAKE" and p.size_ha is None and p.geometry["type"] in ("Polygon", "MultiPolygon"):
        p.size_ha = round(geo.area_m2(p.geometry) / 10_000, 2)
    return k


def _new(ctx: TplContext, area_no: str, p: AreaIn, reason: Optional[str]) -> TplArea:
    box = geo.shape_bbox(p.geometry)
    return TplArea(tenant_id=ctx.tenant_id, area_no=area_no, **{f: getattr(p, f) for f in FACTS}, geometry=p.geometry, min_lng=box[0], min_lat=box[1], max_lng=box[2], max_lat=box[3], is_approximate=not p.surveyed, valid_from=today(), reason=reason,
                   created_by=ctx.username)


def _done(changed: int, said: str) -> Dict[str, Any]:
    return {"rechecked": changed, "message": said + (f" {changed} waiting {'application has' if changed == 1 else 'applications have'} a new answer." if changed else " No waiting application is affected.")}


def _box(a: TplArea):
    return (a.min_lng, a.min_lat, a.max_lng, a.max_lat)


@router.post("/areas", status_code=201)
async def add_area(p: AreaIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("areas.manage")
    k = _checked(await rules_on(db, ctx.tenant_id), p)
    a = _new(ctx, await new_doc_no(db, ctx.tenant_id, "TPA", "area"), p, None)
    db.add(a)
    note(db, ctx, "AREA", a.area_no, f"{k['name']} put on the map")
    audit(db, ctx, "AREA_ADDED", "area", a.area_no, None, p.model_dump(exclude={"geometry"}))
    changed = await recheck_all(db, ctx, f"{a.name} was put on the map", [_box(a)])
    await db.commit()
    return {"areaNo": a.area_no, **_done(changed, f"{a.name} is on the map.")}


@router.post("/areas/{area_no}/change")
async def change_area(area_no: str, p: AreaChangeIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("areas.manage")
    old = await _area(db, ctx, area_no, lock=True)
    _checked(await rules_on(db, ctx.tenant_id), p)
    new = _new(ctx, area_no, p, p.reason)
    if p.geometry == old.geometry and not p.surveyed:
        new.is_approximate = old.is_approximate
    old.valid_to = today()
    db.add(new)
    note(db, ctx, "AREA", area_no, f"Changed: {p.reason}")
    audit(db, ctx, "AREA_CHANGED", "area", area_no, {f: getattr(old, f) for f in FACTS}, {**{f: getattr(new, f) for f in FACTS}, "reason": p.reason, "newOutline": p.geometry != old.geometry})
    changed = await recheck_all(db, ctx, f"{new.name} was changed", [_box(old), _box(new)])
    await db.commit()
    return _done(changed, f"{new.name} is changed from today.")


@router.post("/areas/{area_no}/end")
async def end_area(area_no: str, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Takes an area off the map. It is still found for the days it stood."""
    ctx.require("areas.manage")
    a = await _area(db, ctx, area_no, lock=True)
    a.valid_to = today()
    note(db, ctx, "AREA", area_no, f"Taken off the map: {p.reason}")
    audit(db, ctx, "AREA_ENDED", "area", area_no, None, {"reason": p.reason})
    changed = await recheck_all(db, ctx, f"{a.name} was taken off the map", [_box(a)])
    await db.commit()
    return _done(changed, f"{a.name} is off the map.")


@router.post("/areas/file")
async def load_areas(p: AreaFileIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """A department's own GeoJSON file: lakes from Irrigation, lines from the power company. An area with the same name and kind takes the new outline."""
    ctx.require("areas.manage")
    from pydantic import ValidationError
    rules = await rules_on(db, ctx.tenant_id)
    k = _kind(rules, p.kind)
    feats = p.features.get("features") if p.features.get("type") == "FeatureCollection" else None
    if not isinstance(feats, list) or not feats:
        raise bad_request("Send a GeoJSON file with a list of features.")
    if len(feats) > 2000:
        raise bad_request("Send at most 2,000 areas at a time.")
    have = {a.name.lower(): a for a in (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.kind == p.kind, *on_day(A, today())))).scalars().all()}
    problems: List[str] = []
    boxes, added, changed = [], 0, 0

    def num(v: Any) -> Optional[float]:
        try:
            return float(v) if v not in (None, "") and float(v) > 0 else None
        except (TypeError, ValueError):
            return None
    for i, feat in enumerate(feats, start=1):
        props = (feat or {}).get("properties") or {}
        name = str(props.get("name") or "").strip()[:200]
        try:
            row = AreaIn(kind=p.kind, name=name, name_te=props.get("name_te"), size_ha=num(props.get("area_ha")), width_m=num(props.get("width_m")), voltage_kv=num(props.get("voltage_kv")), grade=str(props.get("risk") or props.get("grade") or "").upper() or None,
                         max_height_m=num(props.get("max_height_m")), order_no=props.get("order_no"), surveyed=p.surveyed, geometry=(feat or {}).get("geometry") or {})
            _checked(rules, row)
        except (ValidationError, ValueError):
            problems.append(f"{name or f'shape {i}'}: {'the shape cannot be read' if len(name) >= 3 else 'no name'}")
            continue
        except Exception as e:  # a rule of its kind, in words
            problems.append(f"{name}: {getattr(e, 'detail', 'cannot be read')}")
            continue
        old = have.get(name.lower())
        a = _new(ctx, old.area_no if old else await new_doc_no(db, ctx.tenant_id, "TPA", "area"), row, p.reason if old else None)
        if old:
            old.valid_to = today()
            boxes.append(_box(old))
            changed += 1
        else:
            added += 1
        have[name.lower()] = a
        db.add(a)
        boxes.append(_box(a))
        note(db, ctx, "AREA", a.area_no, f"Loaded from a file: {p.reason}")
    if not boxes:
        raise bad_request("Nothing in the file could be used. " + "; ".join(problems[:3]))
    audit(db, ctx, "AREA_FILE", "area", p.kind, None, {"added": added, "changed": changed, "problems": len(problems), "reason": p.reason})
    asked = await recheck_all(db, ctx, f"New outlines were loaded: {k['name'].lower()}", boxes)
    await db.commit()
    return {"added": added, "changed": changed, "problems": problems[:50], "problemCount": len(problems), **_done(asked, f"{added} added, {changed} changed" + (f", {len(problems)} left out" if problems else "") + ".")}
