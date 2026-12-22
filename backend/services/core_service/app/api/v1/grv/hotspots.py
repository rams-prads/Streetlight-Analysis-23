"""
Hotspots and preventive work (SRS GRV-FR-028). Once a day the complaints of the last weeks are looked over: the same kind of
complaint again and again within a short walk, or about the same street light or bin, makes a hotspot. Its department orders work
to stop it for good, and afterwards the complaints that still come are counted, so everyone sees whether the work helped.

Work orders are kept here until the module that owns the work (Solid Waste, Engineering, Street Lights) has its own.
"""
import datetime
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.geo import M_PER_DEG_LAT, distance_m, m_per_deg_lng
from app.db.grv_insight_models import GrvHotspot, GrvPreventiveOrder
from app.db.grv_models import GrvAsset, GrvCategory, GrvCounter, GrvTicket, GrvTicketAsset, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import HotspotDismiss, PreventiveDone, PreventiveOrderIn

from .common import (
    IST, GrvContext, bad_request, categories, departments, describe, dumps, get_setting, grv_context, loads, next_number, not_found, notify, page, people,
    short_name, ward_maps,
)
from .taxonomy import kind_rules, module_names, request_type_is

router = APIRouter(prefix="/hotspots")
ACTIVE = ("NEW", "ORDERED")


@dataclass
class Spot:
    """One complaint, as far as finding hotspots goes."""
    id: str
    category: str
    at: datetime.datetime
    lng: Optional[float]
    lat: Optional[float]
    ward: Optional[str]
    address: Optional[str]


def clusters(spots: List[Spot], radius_m: float, least: int) -> List[List[Spot]]:
    """Groups of at least `least` complaints of one kind, each within the radius of the busiest one among them. Busiest first, and a
    complaint counts in one group only. A grid keeps it quick when a city has thousands."""
    cells: Dict[Tuple[int, int], List[Spot]] = defaultdict(list)
    if not spots:
        return []
    step_lat, step_lng = radius_m / M_PER_DEG_LAT, radius_m / m_per_deg_lng(spots[0].lat)
    cell = lambda s: (int(s.lat // step_lat), int(s.lng // step_lng))  # noqa: E731
    for s in spots:
        cells[cell(s)].append(s)
    near: Dict[str, List[Spot]] = {}
    for s in spots:
        r, c = cell(s)
        near[s.id] = [o for dr in (-1, 0, 1) for dc in (-1, 0, 1) for o in cells.get((r + dr, c + dc), []) if distance_m((s.lng, s.lat), (o.lng, o.lat)) <= radius_m]
    used, found = set(), []
    for s in sorted(spots, key=lambda x: (-len(near[x.id]), x.at, x.id)):
        if s.id in used:
            continue
        group = [o for o in near[s.id] if o.id not in used]
        if len(group) >= least:
            used.update(o.id for o in group)
            found.append(group)
    return found


async def look(db: AsyncSession, tenant_id: str) -> int:
    """Looks over the complaints and brings the list of hotspots up to date. Returns how many are new. Safe to run again."""
    now = utcnow()
    rule = await get_setting(db, tenant_id, "hotspot")
    since = now - datetime.timedelta(days=float(rule["days"]))
    radius = float(rule["radiusM"])
    T = GrvTicket
    rows = (await db.execute(select(T.id, T.category_code, T.created_at, T.longitude, T.latitude, T.ward_id, T.address, GrvTicketAsset.asset_id)
                             .outerjoin(GrvTicketAsset, GrvTicketAsset.ticket_id == T.id)
                             .where(T.tenant_id == tenant_id, T.created_at >= since, T.status.not_in(("REJECTED", "MERGED")),  # a repeat of the same report is not a second time
                                    await request_type_is(db, tenant_id, "COMPLAINT")))).all()
    known = (await db.execute(select(GrvHotspot).where(GrvHotspot.tenant_id == tenant_id))).scalars().all()
    active = [h for h in known if h.status in ACTIVE]
    settled = [h for h in known if h.status in ("DONE", "DISMISSED") and h.settled_at and h.settled_at >= since]

    by_asset: Dict[Tuple[str, str], List[Spot]] = defaultdict(list)
    by_kind: Dict[str, List[Spot]] = defaultdict(list)
    for tid, category, at, lng, lat, ward, address, asset_id in rows:
        s = Spot(tid, category, at, lng, lat, ward, address)
        if any(h.category_code == category and at <= h.settled_at and _covers(h, s, asset_id, radius) for h in settled):
            continue
        if asset_id:
            by_asset[(category, asset_id)].append(s)
        elif lat is not None and lng is not None:
            by_kind[category].append(s)

    cats = await categories(db, tenant_id)
    new, seen = 0, set()

    def keep(kind: str, group: List[Spot], asset: Optional[GrvAsset]) -> None:
        nonlocal new
        category = group[0].category
        placed = [s for s in group if s.lat is not None]
        lat = asset.latitude if asset else sum(s.lat for s in placed) / len(placed)
        lng = asset.longitude if asset else sum(s.lng for s in placed) / len(placed)
        h = next((x for x in active if x.id not in seen and x.category_code == category and x.kind == kind
                  and (x.asset_id == asset.id if asset else x.longitude is not None and distance_m((x.longitude, x.latitude), (lng, lat)) <= radius)), None)
        if h is None:
            h = GrvHotspot(tenant_id=tenant_id, kind=kind, category_code=category, department_code=cats[category].department_code, asset_id=asset.id if asset else None, status="NEW", found_at=now)
            db.add(h)
            new += 1
        else:
            seen.add(h.id)
        if h.status == "NEW":  # once work is ordered the hotspot stays as it was when they ordered it
            wards = [s.ward for s in group if s.ward]
            latest = max(group, key=lambda s: s.at)
            h.latitude, h.longitude = round(lat, 6) if lat is not None else None, round(lng, 6) if lng is not None else None
            h.ward_id = asset.ward_id if asset else max(sorted(set(wards)), key=wards.count) if wards else None
            h.address = ((asset.address or asset.name) if asset else latest.address or "")[:500] or None
            h.complaints, h.first_at, h.last_at = len(group), min(s.at for s in group), latest.at
            h.tickets_json = dumps([s.id for s in sorted(group, key=lambda s: s.at, reverse=True)])

    assets = {a.id: a for a in (await db.execute(select(GrvAsset).where(GrvAsset.tenant_id == tenant_id, GrvAsset.id.in_({k[1] for k in by_asset} or {"-"})))).scalars()}
    for (category, asset_id), group in sorted(by_asset.items()):
        if category in cats and asset_id in assets and len(group) >= int(rule["assetTimes"]):
            keep("ASSET", group, assets[asset_id])
        else:  # not often enough for that one thing, but still part of its street
            by_kind[category].extend(s for s in group if s.lat is not None)
    for category, spots in sorted(by_kind.items()):
        if category in cats:
            for group in clusters(spots, radius, int(rule["placeTimes"])):
                keep("PLACE", group, None)
    for h in active:
        if h.status == "NEW" and h.id not in seen:  # it stopped by itself
            h.status, h.settled_at = "QUIET", now
    return new


def _covers(h: GrvHotspot, s: Spot, asset_id: Optional[str], radius: float) -> bool:
    if h.asset_id:
        return h.asset_id == asset_id
    return s.lat is not None and h.latitude is not None and distance_m((h.longitude, h.latitude), (s.lng, s.lat)) <= radius


async def look_once_a_day(db: AsyncSession, tenant_id: str) -> int:
    today = (utcnow() + IST).date().toordinal()
    done = await db.scalar(select(GrvCounter).where(GrvCounter.tenant_id == tenant_id, GrvCounter.name == "hotspot_day"))
    if done is None:
        done = GrvCounter(tenant_id=tenant_id, name="hotspot_day", value=0)
        db.add(done)
    if done.value == today:
        return 0
    new = await look(db, tenant_id)
    done.value = today
    return new


# ------------------------------------------------------------------------------------------------
# The list, and the work
# ------------------------------------------------------------------------------------------------

def _scope(ctx: GrvContext):
    conds = [GrvHotspot.tenant_id == ctx.tenant_id]
    if not ctx.city_wide:
        conds.append(GrvHotspot.department_code.in_(sorted(ctx.departments) or ["-"]))
    return conds


async def _after(db: AsyncSession, h: GrvHotspot, radius: float) -> int:
    """Complaints of the same kind that came to the same spot after the work was done."""
    T = GrvTicket
    conds = [T.tenant_id == h.tenant_id, T.category_code == h.category_code, T.created_at > h.settled_at, T.status.not_in(("REJECTED", "MERGED"))]
    if h.asset_id:
        return await db.scalar(select(func.count()).select_from(T).join(GrvTicketAsset, GrvTicketAsset.ticket_id == T.id).where(*conds, GrvTicketAsset.asset_id == h.asset_id)) or 0
    if h.latitude is None:
        return 0
    d_lat, d_lng = radius / M_PER_DEG_LAT, radius / m_per_deg_lng(h.latitude)
    rows = await db.execute(select(T.longitude, T.latitude).where(*conds, T.latitude.between(h.latitude - d_lat, h.latitude + d_lat), T.longitude.between(h.longitude - d_lng, h.longitude + d_lng)))
    return sum(distance_m((h.longitude, h.latitude), (lng, lat)) <= radius for lng, lat in rows.all())


async def _dicts(db: AsyncSession, ctx: GrvContext, rows: List[GrvHotspot]) -> List[Dict[str, Any]]:
    cats, depts, wards, rules = await categories(db, ctx.tenant_id), await departments(db, ctx.tenant_id), await ward_maps(db, ctx.tenant_id), await kind_rules(db, ctx.tenant_id)
    modules, rule = await module_names(db), await get_setting(db, ctx.tenant_id, "hotspot")
    orders = {o.hotspot_id: o for o in (await db.execute(select(GrvPreventiveOrder).where(GrvPreventiveOrder.hotspot_id.in_([h.id for h in rows] or ["-"])))).scalars()}
    assets = {a.id: a for a in (await db.execute(select(GrvAsset).where(GrvAsset.id.in_([h.asset_id for h in rows if h.asset_id] or ["-"])))).scalars()}
    names = await people(db, [x for o in orders.values() for x in (o.given_to, o.ordered_by, o.done_by)] + [h.settled_by for h in rows])
    who = lambda u: short_name(names.get(u)) or u if u else None  # noqa: E731
    now, today, out = utcnow(), (utcnow() + IST).date(), []
    for h in rows:
        cat, dept, ward, o, asset = cats.get(h.category_code), depts.get(h.department_code), wards.get(h.ward_id or "", {}), orders.get(h.id), assets.get(h.asset_id)
        module = o.module_code if o else rules[h.category_code].module_code if h.category_code in rules else None
        after = await _after(db, h, float(rule["radiusM"])) if h.status == "DONE" else None
        quiet_days = (now - h.settled_at).days if h.status == "DONE" else None
        out.append({
            "id": h.id, "kind": h.kind, "status": h.status, "categoryCode": h.category_code, "categoryEn": cat.name_en if cat else h.category_code, "departmentCode": h.department_code,
            "departmentEn": dept.name_en if dept else h.department_code, "moduleCode": module, "moduleName": modules.get(module or ""), "assetName": asset.name if asset else None, "assetCode": asset.code if asset else None,
            "wardId": h.ward_id, "wardNumber": ward.get("wardNumber"), "wardName": ward.get("wardName"), "address": h.address, "latitude": h.latitude, "longitude": h.longitude,
            "complaints": h.complaints, "firstAt": h.first_at, "lastAt": h.last_at, "foundAt": h.found_at, "settledAt": h.settled_at, "settledNote": h.settled_note, "settledByName": who(h.settled_by),
            "complaintsAfter": after, "quietDays": quiet_days,
            # the work is judged only after a fair time without complaints
            "worked": None if after is None else False if after else True if quiet_days >= int(rule["quietDays"]) else None,
            "mayAct": ctx.can("hotspot.act") and ctx.manages(h.department_code),
            "order": {"orderNo": o.order_no, "work": o.work, "dueOn": o.due_on, "late": o.done_at is None and o.due_on < today, "givenToName": who(o.given_to), "orderedByName": who(o.ordered_by),
                      "orderedAt": o.ordered_at, "doneNote": o.done_note, "photoRef": o.photo_ref, "doneByName": who(o.done_by), "doneAt": o.done_at} if o else None,
        })
    return out


@router.get("")
async def list_hotspots(search: Optional[str] = Query(None), status: Optional[str] = Query(None, pattern="^(NEW|ORDERED|DONE|DISMISSED|QUIET|)$"), category_code: Optional[str] = Query(None, alias="categoryCode"),
                        ward_id: Optional[str] = Query(None, alias="wardId"), late: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Hotspots, the busiest first. Without a status: the ones that need something."""
    ctx.require("hotspot.view")
    H, conds = GrvHotspot, _scope(ctx)
    conds.append(H.status == status if status else H.status.in_(ACTIVE))
    if category_code:
        conds.append(H.category_code == category_code.upper())
    if ward_id:
        conds.append(H.ward_id == ward_id)
    if late:
        conds.append(H.id.in_(select(GrvPreventiveOrder.hotspot_id).where(GrvPreventiveOrder.done_at.is_(None), GrvPreventiveOrder.due_on < (utcnow() + IST).date())))
    if (search or "").strip():
        like = f"%{search.strip()}%"
        conds.append(or_(H.address.ilike(like), H.category_code.in_(select(GrvCategory.code).where(GrvCategory.tenant_id == ctx.tenant_id, GrvCategory.name_en.ilike(like))),
                         H.id.in_(select(GrvPreventiveOrder.hotspot_id).where(or_(GrvPreventiveOrder.order_no.ilike(like), GrvPreventiveOrder.work.ilike(like))))))
    total = await db.scalar(select(func.count()).select_from(H).where(*conds)) or 0
    rows = list((await db.execute(select(H).where(*conds).order_by(H.complaints.desc(), H.last_at.desc(), H.id).offset(skip).limit(limit))).scalars().all())
    return page(await _dicts(db, ctx, rows), total, skip, limit)


async def _load(db: AsyncSession, ctx: GrvContext, hotspot_id: str, act: bool = False) -> GrvHotspot:
    stmt = select(GrvHotspot).where(GrvHotspot.id == hotspot_id, *_scope(ctx))
    h = await db.scalar(stmt.with_for_update() if act else stmt)
    if h is None:
        raise not_found("That hotspot was not found.")
    if act and not ctx.manages(h.department_code):
        raise bad_request("Only the department it is with, or the grievance cell, can do this.")
    return h


@router.get("/{hotspot_id}")
async def one_hotspot(hotspot_id: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("hotspot.view")
    h = await _load(db, ctx, hotspot_id)
    ids = loads(h.tickets_json, [])[:100]
    tickets = list((await db.execute(select(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id, GrvTicket.id.in_(ids or ["-"])).order_by(GrvTicket.created_at.desc()))).scalars().all())
    return {**(await _dicts(db, ctx, [h]))[0], "tickets": await describe(db, ctx.tenant_id, tickets)}


@router.post("/look")
async def look_now(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("jobs.run")
    new = await look(db, ctx.tenant_id)
    await db.commit()
    return {"found": new}


@router.post("/{hotspot_id}/order", status_code=201)
async def order_work(hotspot_id: str, payload: PreventiveOrderIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("hotspot.act")
    h = await _load(db, ctx, hotspot_id, act=True)
    if h.status != "NEW":
        raise bad_request("Work has already been ordered here, or the hotspot is settled.")
    if payload.due_on < (utcnow() + IST).date():
        raise bad_request("The date to finish by has already passed.")
    dept = (await departments(db, ctx.tenant_id)).get(h.department_code)
    team = ([dept.officer_username] + loads(dept.field_usernames_json, [])) if dept else []
    to = (payload.given_to or "").strip() or (dept.officer_username if dept else None)
    if payload.given_to and to not in team:
        raise bad_request("Choose someone from the department.")
    rules = await kind_rules(db, ctx.tenant_id)
    o = GrvPreventiveOrder(tenant_id=ctx.tenant_id, order_no=f"{ctx.tenant_id}-PW-{await next_number(db, ctx.tenant_id, 'preventive'):05d}", hotspot_id=h.id, department_code=h.department_code,
                           module_code=rules[h.category_code].module_code if h.category_code in rules else None, work=payload.work, due_on=payload.due_on, given_to=to, ordered_by=ctx.username, ordered_at=utcnow())
    db.add(o)
    h.status = "ORDERED"
    if to and to != ctx.username:
        await notify(db, ctx.tenant_id, recipient=to, template="PREVENTIVE_ORDER", channel="EMAIL", dedupe_key=f"grv-pw:{o.order_no}",
                     message_en=f"Preventive work {o.order_no} is given to you, to finish by {o.due_on:%d %b %Y}: {o.work}")
    await db.commit()
    return (await _dicts(db, ctx, [h]))[0]


@router.post("/{hotspot_id}/done")
async def work_done(hotspot_id: str, payload: PreventiveDone, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("ticket.work")
    h = await _load(db, ctx, hotspot_id)
    o = await db.scalar(select(GrvPreventiveOrder).where(GrvPreventiveOrder.hotspot_id == h.id).with_for_update())
    if o is None or o.done_at:
        raise bad_request("No work is waiting to be done here.")
    if not (ctx.manages(h.department_code) or o.given_to == ctx.username):
        raise bad_request("Only the person the work is given to, or their officer, can say it is done.")
    now = utcnow()
    o.done_note, o.photo_ref, o.done_by, o.done_at = payload.note, payload.photo_ref, ctx.username, now
    h.status, h.settled_at, h.settled_by = "DONE", now, ctx.username
    await db.commit()
    return (await _dicts(db, ctx, [h]))[0]


@router.post("/{hotspot_id}/dismiss")
async def dismiss(hotspot_id: str, payload: HotspotDismiss, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """No work is needed. It comes back only if as many complaints come again from now on."""
    ctx.require("hotspot.act")
    h = await _load(db, ctx, hotspot_id, act=True)
    if h.status != "NEW":
        raise bad_request("Only a hotspot with no work ordered can be set aside.")
    h.status, h.settled_at, h.settled_by, h.settled_note = "DISMISSED", utcnow(), ctx.username, payload.reason
    await db.commit()
    return (await _dicts(db, ctx, [h]))[0]


async def hotspot_work(db: AsyncSession, ctx: GrvContext) -> Dict[str, Dict[str, int]]:
    today = (utcnow() + IST).date()
    new = await db.scalar(select(func.count()).select_from(GrvHotspot).where(*_scope(ctx), GrvHotspot.status == "NEW")) or 0
    late = await db.scalar(select(func.count()).select_from(GrvPreventiveOrder).join(GrvHotspot, GrvHotspot.id == GrvPreventiveOrder.hotspot_id).where(
        *_scope(ctx), and_(GrvPreventiveOrder.done_at.is_(None), GrvPreventiveOrder.due_on < today))) or 0
    return {"hotspots": {"count": new, "late": 0}, "preventive": {"count": late, "late": late}}
