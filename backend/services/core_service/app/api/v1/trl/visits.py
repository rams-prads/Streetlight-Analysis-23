"""
Planned and proven site visits (GIS phase G5, docs/TRL_GIS_PLAN.md).

- POST /inspections/{id}/where   what a phone position means for a visit, before the report is sent (nothing is saved)
- GET  /inspections/day-plan     an inspector's visits for today, ordered into a short route
- GET  /inspections/visits-map   the visits made on a day, where each was reported from and where the shop stands

The route takes overdue visits first, fills the day with those nearest to them, and orders the stops nearest-next in straight
lines. Road routing can replace the ordering later without changing what is asked or answered.
"""
import datetime
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import conflict, forbidden, page, today
from app.db.models import Ward
from app.db.session import get_read_db
from app.db.trl_models import TrlInspection, TrlVisitProof
from app.schemas.trl import VisitWhereIn

from .common import TrlContext, get_setting, person_name, trl_context
from .field import KIND_TEXT, _visit, _week_end, result_text, inspectors
from .proof import STATUS_TEXT, assess, directions_url, proof_dict, shops_of

router = APIRouter()


@router.post("/inspections/{visit_id}/where")
async def where_am_i(visit_id: str, payload: VisitWhereIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Whether this position counts as at the shop, whether a reason is needed, and whether the shop may be moved here."""
    ctx.require("inspections.report")
    visit = await _visit(db, ctx.tenant_id, visit_id)
    if visit.status != "DUE":
        raise conflict("This visit is already reported." if visit.status == "DONE" else "This visit was called off.")
    return (await assess(db, ctx, visit, payload.latitude, payload.longitude, payload.accuracy_m)).as_dict()


# ------------------------------------------------------------------------------------------------
# The day plan
# ------------------------------------------------------------------------------------------------

Point = Tuple[float, float]  # (lng, lat)


def _nearest_next(stops: List[Tuple[str, Point]], start: Optional[Point]) -> List[Tuple[str, float]]:
    """The stops in walking order, each with the metres from the one before. With no start, the first stop given leads."""
    left = list(stops)
    out: List[Tuple[str, float]] = []
    at = start
    if at is None and left:
        first = left.pop(0)
        out.append((first[0], 0.0))
        at = first[1]
    while left:
        i = min(range(len(left)), key=lambda k: (geo.distance_m(at, left[k][1]), left[k][0]))
        key, point = left.pop(i)
        out.append((key, geo.distance_m(at, point)))
        at = point
    return out


@router.get("/inspections/day-plan")
async def day_plan(lat: Optional[float] = Query(None, ge=-90, le=90), lng: Optional[float] = Query(None, ge=-180, le=180),
                   inspector: Optional[str] = Query(None), limit: Optional[int] = Query(None, ge=1, le=100),
                   ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """
    Today's stops: visits due by the end of the week and the drive's visits, at most `inspection.visitsPerDay` (or `limit`),
    ordered from where the inspector stands (`lat`, `lng`) or from the most overdue one. Someone who assigns visits may look
    at another inspector's day.
    """
    if not (ctx.can("inspections.report") or ctx.can("inspections.assign")):
        raise forbidden("A day plan is for inspectors and whoever assigns their visits.")
    who = inspector if inspector and ctx.can("inspections.assign") else ctx.username
    tid, now = ctx.tenant_id, today()
    settings = await get_setting(db, tid, "inspection")
    per_day = limit or int(settings.get("visitsPerDay") or 12)
    I = TrlInspection
    due = (await db.execute(select(I).where(I.tenant_id == tid, I.inspector == who, I.status == "DUE",
                                            (I.kind != "ROUTINE") | (I.due_on <= _week_end(now, settings)))
                            .order_by(I.due_on, I.id))).scalars().all()
    shops = await shops_of(db, tid, due)
    placed = [v for v in due if v.id in shops and shops[v.id].spot is not None]
    points = {v.id: (shops[v.id].spot.lng, shops[v.id].spot.lat) for v in placed}
    start: Optional[Point] = (lng, lat) if lat is not None and lng is not None else None

    # overdue visits keep their place in the day; the rest of it goes to the visits closest to them, or to the start
    chosen = [v for v in placed if v.due_on < now][:per_day]
    rest = [v for v in placed if v not in chosen]
    if len(chosen) < per_day and rest:
        anchors = [points[v.id] for v in chosen] + ([start] if start else [])
        if not anchors:
            anchors = [points[rest[0].id]]
        rest.sort(key=lambda v: (min(geo.distance_m(a, points[v.id]) for a in anchors), v.due_on, v.id))
        chosen += rest[:per_day - len(chosen)]
    chosen.sort(key=lambda v: (v.due_on, v.id))

    wards = {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tid))).scalars().all()}
    by_id = {v.id: v for v in chosen}
    stops = []
    for order, (vid, leg) in enumerate(_nearest_next([(v.id, points[v.id]) for v in chosen], start), start=1):
        v, shop = by_id[vid], shops[vid]
        w = wards.get(v.ward_id)
        stops.append({"order": order, "visitId": v.id, "name": shop.name, "ref": shop.number, "licence": shop.kind == "ESTABLISHMENT",
                      "kind": v.kind, "kindText": KIND_TEXT.get(v.kind, v.kind), "dueOn": v.due_on, "overdue": v.due_on < now,
                      "road": shop.road, "wardNumber": w.ward_number if w else None, "lat": shop.spot.lat, "lng": shop.spot.lng,
                      "approximate": shop.spot.approximate, "legM": int(round(leg)),
                      "directions": await directions_url(db, tid, shop.spot.lat, shop.spot.lng)})
    done = (await db.execute(select(I.id).where(I.tenant_id == tid, I.inspector == who, I.status == "DONE", I.done_on == now))).all()
    return {"inspector": who, "inspectorName": await person_name(db, who), "date": now, "stops": stops,
            "totalM": sum(s["legM"] for s in stops), "waiting": len(due) - len(stops), "doneToday": len(done), "perDay": per_day,
            "fromMe": start is not None}


# ------------------------------------------------------------------------------------------------
# The supervisor's map
# ------------------------------------------------------------------------------------------------

@router.get("/inspections/visits-map")
async def visits_map(date: Optional[datetime.date] = Query(None), inspector: Optional[str] = Query(None), search: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TrlContext = Depends(trl_context),
                     db: AsyncSession = Depends(get_read_db)):
    """The visits made on a day (today by default), those away from the shop first, with the day's counts."""
    ctx.require("visits.supervise")
    tid, day = ctx.tenant_id, date or today()
    I = TrlInspection
    stmt = select(I).where(I.tenant_id == tid, I.status == "DONE", I.done_on == day)
    if inspector:
        stmt = stmt.where(I.inspector == inspector)
    visits = (await db.execute(stmt.order_by(I.done_at.desc()))).scalars().all()
    proofs = {p.inspection_id: p for p in (await db.execute(select(TrlVisitProof).where(
        TrlVisitProof.tenant_id == tid, TrlVisitProof.recorded_on == day))).scalars().all()}
    shops = await shops_of(db, tid, visits)
    names: Dict[str, str] = {}
    items = []
    for v in visits:
        if v.inspector not in names:
            names[v.inspector] = await person_name(db, v.inspector)
        shop = shops.get(v.id)
        p = proof_dict(proofs.get(v.id))
        if p is None:  # a report from before proof was kept, or sent from the office
            spot = shop.spot if shop else None
            p = {"status": "NO_POSITION", "statusText": STATUS_TEXT["NO_POSITION"], "distanceM": None, "accuracyM": None, "reason": None,
                 "placed": False, "lat": None, "lng": None, "shopLat": spot.lat if spot else None, "shopLng": spot.lng if spot else None,
                 "shopApproximate": spot.approximate if spot else True}
        items.append({"visitId": v.id, "name": shop.name if shop else "", "ref": shop.number if shop else "",
                      "inspector": v.inspector, "inspectorName": names[v.inspector], "resultText": result_text(v),
                      "doneAt": v.done_at.replace(tzinfo=datetime.timezone.utc) if v.done_at else None, **p})
    counts = {k: sum(1 for x in items if x["status"] == k) for k in STATUS_TEXT}
    if search and search.strip():
        q = search.strip().lower()
        items = [x for x in items if q in f"{x['name']} {x['ref']} {x['inspectorName']}".lower()]
    order = {"AWAY": 0, "NO_POSITION": 1, "FIRST_FIX": 2, "ON_SITE": 3}
    items.sort(key=lambda x: order.get(x["status"], 9))
    return {**page(items[skip:skip + limit], len(items), skip, limit), "date": day, "made": len(visits), "onSite": counts["ON_SITE"],
            "away": counts["AWAY"], "firstFix": counts["FIRST_FIX"], "noPosition": counts["NO_POSITION"],
            "team": [{"username": u, "name": n} for u, n in await inspectors(db, tid)]}
