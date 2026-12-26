"""
Street names and door numbers (SRS TPL-FR-020). A name is proposed with its reason and decided by a Council resolution; the City Map then shows it. Doors are
numbered along the street by the city's rule, tied to the property and its unit code, and written into Property Tax. The old number stays findable.
"""
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, counted, not_found, page, paginate, today, utcnow
from app.db.ptx_models import PtxProperty
from app.db.ptx_parcel_models import PtxUnitId
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplDoor, TplStreet
from app.db.tpl_models import TplPlan
from app.schemas.tpl import StreetDecideIn, StreetIn

from .common import TplContext, audit, day_text, get_setting, new_doc_no, note, tpl_context, ward_here, ward_number, wards_of
from .plans import _put, bring_into_force, forget_shapes
from .shapes import pieces_near

router = APIRouter()
S, D = TplStreet, TplDoor
REACH_M = 40  # a door this far from the middle of the street may still open on it
STATE_TEXT = {"PROPOSED": "Waiting for the Council", "NAMED": "Named", "REFUSED": "Not agreed"}


def _lines(geom: Dict[str, Any]) -> List[List[List[float]]]:
    return [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]


def place_on(geom: Dict[str, Any], lng: float, lat: float) -> Tuple[float, float, str]:
    """How far along the street a point lies, how far from it, and on which side when walking from its start."""
    kx, ky = geo.m_per_deg_lng(lat), 110574.0
    best, walked = (0.0, 1e12, "LEFT"), 0.0
    for line in _lines(geom):
        for a, b in zip(line, line[1:]):
            ax, ay, bx, by = (a[0] - lng) * kx, (a[1] - lat) * ky, (b[0] - lng) * kx, (b[1] - lat) * ky
            dx, dy = bx - ax, by - ay
            whole = (dx * dx + dy * dy) ** 0.5
            if whole == 0:
                continue
            t = max(0.0, min(1.0, -(ax * dx + ay * dy) / whole ** 2))
            away = ((ax + t * dx) ** 2 + (ay + t * dy) ** 2) ** 0.5
            if away < best[1]:
                best = (walked + t * whole, away, "LEFT" if dx * -ay - dy * -ax > 0 else "RIGHT")
            walked += whole
    return best


def next_numbers(rule: Dict[str, Any], taken: Sequence[Tuple[int, str, str]], new: Sequence[Tuple[float, str, Any]]) -> List[Tuple[Any, str]]:
    """
    Numbers for new doors in the order they stand: odd on one side, even on the other. A door between two that are numbered takes the one before it with /1, /2,
    so nobody's number changes. `taken`: (metres along, side, number without the street's own beginning).
    """
    first = int(rule["start"])
    odd_side = "LEFT" if rule["sides"] == "ODD_LEFT" else "RIGHT"
    out: List[Tuple[Any, str]] = []
    for side in ("LEFT", "RIGHT"):
        start = first if (first % 2 == 1) == (side == odd_side) else first + 1
        standing = sorted((m, int(n.split("/")[0]), n) for m, s, n in taken if s == side)
        used = {n for *_, n in standing}
        top = max((n for _, n, _ in standing), default=start - 2)
        last_m = max((m for m, *_ in standing), default=-1)
        for m, _, what in sorted((x for x in new if x[1] == side), key=lambda x: (x[0], str(x[2]))):
            if m > last_m:
                top += 2
                no = str(top)
            else:
                before = max((n for x, n, _ in standing if x <= m), default=None)
                base = before if before is not None else standing[0][1]
                k = 1
                while f"{base}/{k}" in used:
                    k += 1
                no = f"{base}/{k}"
            used.add(no)
            out.append((what, no))
    return out


def street_dict(s: TplStreet, wards: Dict[str, Any], doors: int = 0) -> Dict[str, Any]:
    return {"streetNo": s.street_no, "name": s.name, "nameTe": s.name_te, "oldName": s.old_name, "wardNumber": ward_number(wards, s.ward_id), "prefix": s.prefix, "reason": s.reason, "state": s.state, "stateText": STATE_TEXT[s.state], "resolutionNo": s.resolution_no, "resolutionOn": s.resolution_on,
            "lengthM": round(sum(geo.distance_m(a, b) for line in _lines(s.geometry) for a, b in zip(line, line[1:]))), "doors": doors, "approximate": s.is_approximate, "createdAt": s.created_at}


@router.get("/streets")
async def list_streets(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    base = select(S).where(S.tenant_id == ctx.tenant_id, ctx.in_scope(S.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(S.street_no.ilike(like), S.name.ilike(like), S.name_te.ilike(like), S.old_name.ilike(like), S.resolution_no.ilike(like)))
    counts = {"all": 0, **{k: 0 for k in STATE_TEXT}}
    for k, n in (await db.execute(base.with_only_columns(S.state, func.count()).group_by(S.state))).all():
        counts[k] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(S.state == state.upper()) if state else base).order_by(S.state != "PROPOSED", S.name, S.street_no), skip, limit)
    streets, wards = [s for s, in rows], await wards_of(db, ctx.tenant_id)
    doors = dict((await db.execute(select(D.street_no, func.count()).where(D.tenant_id == ctx.tenant_id, D.street_no.in_([s.street_no for s in streets])).group_by(D.street_no))).all()) if streets else {}
    return {**page([street_dict(s, wards, doors.get(s.street_no, 0)) for s in streets], total, skip, limit), "counts": counts}


async def _street(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplStreet:
    stmt = select(S).where(S.tenant_id == ctx.tenant_id, S.street_no == no.strip().upper())
    s = await db.scalar(stmt.with_for_update() if lock else stmt)
    if s is None:
        raise not_found("This street was not found.")
    ctx.ensure_scope(s.ward_id)
    return s


@router.post("/streets", status_code=201)
async def propose(p: StreetIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("streets.manage")
    shape, rough, key = p.geometry, True, None
    lng, lat = geo.along(_lines(shape)[0], 0.5)
    ward = await ward_here(db, ctx.tenant_id, lat, lng)
    if ward is None:
        raise bad_request("This street is outside the city's wards.")
    ctx.ensure_scope(ward)
    if await db.scalar(select(S.id).where(S.tenant_id == ctx.tenant_id, func.lower(S.name) == p.name.lower(), S.state != "REFUSED")):
        raise conflict(f"There is already a street called {p.name}. Two streets of one name confuse people and ambulances.")
    if p.road_key:  # a road of the plan: its own line is used, not the one drawn
        road = next((f for f in await pieces_near(db, ctx.tenant_id, geo.grow_bbox(geo.shape_bbox(shape), 200), layers=("ROAD",)) if f.feature_key == p.road_key), None)
        if road is None:
            raise bad_request("This road is not in the plan any more. Draw the street instead.")
        shape, rough, key = road.geometry, road.is_approximate, road.feature_key
    prefix = p.prefix or (str(ward_number(await wards_of(db, ctx.tenant_id), ward)) if (await get_setting(db, ctx.tenant_id, "streets"))["useWard"] else None)
    s = TplStreet(tenant_id=ctx.tenant_id, street_no=await new_doc_no(db, ctx.tenant_id, "TST", "street"), name=p.name, name_te=p.name_te, old_name=p.old_name, road_key=key, ward_id=ward, geometry=shape, is_approximate=rough, prefix=prefix, reason=p.reason, created_by=ctx.username)
    db.add(s)
    note(db, ctx, "STREET", s.street_no, f"Name proposed: {p.name}")
    audit(db, ctx, "STREET_PROPOSED", "street", s.street_no, None, {"name": p.name, "oldName": p.old_name, "reason": p.reason})
    await db.commit()
    return {"streetNo": s.street_no, "message": f"{p.name} goes to the Council."}


@router.post("/streets/{street_no}/decide")
async def decide(street_no: str, p: StreetDecideIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("streets.approve")
    s = await _street(db, ctx, street_no, lock=True)
    if s.state != "PROPOSED":
        raise bad_request("The Council has already decided on this name.")
    if p.resolution_on > today():
        raise bad_request("The resolution cannot be dated after today.")
    s.state, s.resolution_no, s.resolution_on = "NAMED" if p.approve else "REFUSED", p.resolution_no, p.resolution_on
    if p.approve and s.road_key:
        await _name_road(db, ctx, s)
    said = f"{'Named' if p.approve else 'Not agreed'} by resolution {p.resolution_no} of {day_text(p.resolution_on)}" + (f": {p.note}" if p.note else "")
    note(db, ctx, "STREET", s.street_no, said)
    audit(db, ctx, "STREET_DECIDED", "street", s.street_no, None, {"approve": p.approve, "resolutionNo": p.resolution_no})
    await db.commit()
    await forget_shapes(ctx.tenant_id)
    return {"message": f"The street is now {s.name}. Its doors can be numbered." if p.approve else "Recorded."}


async def _name_road(db: AsyncSession, ctx: TplContext, s: TplStreet) -> None:
    """The road's new name, as a small change to the plan in force, so every module and the map show it."""
    road = next((f for f in await pieces_near(db, ctx.tenant_id, geo.shape_bbox(s.geometry), layers=("ROAD",)) if f.feature_key == s.road_key), None)
    if road is None or road.name == s.name:
        return
    s.old_name = s.old_name or road.name
    plan = TplPlan(tenant_id=ctx.tenant_id, plan_no=await new_doc_no(db, ctx.tenant_id, "TPN", "plan"), name=f"Street name: {s.name}", kind="CHANGE", state="APPROVED", case_no=s.street_no, resolution_no=s.resolution_no, resolution_on=s.resolution_on, approved_by=ctx.username, approved_at=utcnow(),
                   effective_from=today(), created_by=ctx.username)
    db.add(plan)
    await db.flush()
    await _put(db, ctx, plan, "ROAD", road.feature_key, road.geometry, name=s.name, kind=road.kind, width=road.width_m, planned=road.planned_width_m, note_=road.note, approximate=road.is_approximate, notified=road.notified)
    await bring_into_force(db, ctx, plan)


# ------------------------------------------------------------------------------------------------
# Door numbers
# ------------------------------------------------------------------------------------------------

def full_number(s: TplStreet, no: str) -> str:
    return f"{s.prefix}-{no}" if s.prefix else no


def _short(s: TplStreet, door_no: str) -> str:
    return door_no[len(s.prefix) + 1:] if s.prefix and door_no.startswith(f"{s.prefix}-") else door_no


async def _doors(db: AsyncSession, ctx: TplContext, s: TplStreet) -> List[TplDoor]:
    return list((await db.execute(select(D).where(D.tenant_id == ctx.tenant_id, D.street_no == s.street_no).order_by(D.side, D.along_m, D.door_no))).scalars().all())


async def _to_number(db: AsyncSession, ctx: TplContext, s: TplStreet) -> List[Dict[str, Any]]:
    """Properties that open on this street and have no number of it yet, with the number the rule gives. A property nearer another named street is left to that one."""
    box = geo.grow_bbox(geo.shape_bbox(s.geometry), REACH_M + 5)
    P = PtxProperty
    props = (await db.execute(select(P).where(P.tenant_id == ctx.tenant_id, P.status == "ACTIVE", P.location_pending.is_(False), P.longitude.between(box[0], box[2]), P.latitude.between(box[1], box[3]), P.id.not_in(select(D.property_id).where(D.tenant_id == ctx.tenant_id, D.property_id.is_not(None))))
                              .order_by(P.upin).limit(2000))).scalars().all()
    others = [x for x in (await db.execute(select(S).where(S.tenant_id == ctx.tenant_id, S.state == "NAMED", S.street_no != s.street_no))).scalars().all() if geo.bbox_overlaps(geo.shape_bbox(x.geometry), box)]
    new = []
    for p in props:
        along, away, side = place_on(s.geometry, p.longitude, p.latitude)
        if away <= REACH_M and not any(place_on(o.geometry, p.longitude, p.latitude)[1] < away for o in others):
            new.append((along, side, p))
    codes = dict((await db.execute(select(PtxUnitId.property_id, PtxUnitId.code).where(PtxUnitId.tenant_id == ctx.tenant_id, PtxUnitId.property_id.in_([p.id for *_, p in new])))).all()) if new else {}
    by_id = {p.id: (a, side, p) for a, side, p in new}
    taken = [(d.along_m, d.side, _short(s, d.door_no)) for d in await _doors(db, ctx, s)]
    out = []
    for pid, no in next_numbers(await get_setting(db, ctx.tenant_id, "streets"), taken, [(a, side, p.id) for a, side, p in new]):
        a, side, p = by_id[pid]
        out.append({"propertyId": pid, "upin": p.upin, "unitCode": codes.get(pid), "doorNo": full_number(s, no), "oldDoorNo": p.door_no, "address": p.address, "side": side, "alongM": round(a), "latitude": p.latitude, "longitude": p.longitude})
    return sorted(out, key=lambda x: (x["alongM"], x["side"]))


@router.get("/streets/{street_no}")
async def one_street(street_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    from .common import history
    ctx.require("cases.view")
    s = await _street(db, ctx, street_no)
    doors, wards = await _doors(db, ctx, s), await wards_of(db, ctx.tenant_id)
    where = {i: (lat, lng) for i, lat, lng in (await db.execute(select(PtxProperty.id, PtxProperty.latitude, PtxProperty.longitude).where(PtxProperty.id.in_([d.property_id for d in doors])))).all()} if doors else {}
    return {**street_dict(s, wards, len(doors)), "geometry": s.geometry, "toNumber": await _to_number(db, ctx, s) if s.state == "NAMED" else [],
            "numbered": [{"doorNo": d.door_no, "oldDoorNo": d.old_door_no, "upin": d.upin, "unitCode": d.unit_code, "side": d.side, "alongM": d.along_m, "givenAt": d.given_at, "latitude": where.get(d.property_id, (None, None))[0], "longitude": where.get(d.property_id, (None, None))[1]} for d in doors],
            "history": await history(db, ctx.tenant_id, "STREET", s.street_no)}


@router.post("/streets/{street_no}/number")
async def number_doors(street_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Gives every door its number and writes it into Property Tax, keeping the old one."""
    from app.api.v1.ptx.assess import record_change
    ctx.require("streets.manage")
    s = await _street(db, ctx, street_no, lock=True)
    if s.state != "NAMED":
        raise bad_request("Doors are numbered once the Council has named the street.")
    rows = await _to_number(db, ctx, s)
    if not rows:
        raise bad_request("Every property on this street has its number.")
    clash = (await db.execute(select(D.door_no).where(D.tenant_id == ctx.tenant_id, D.door_no.in_([r["doorNo"] for r in rows])).limit(1))).scalar()
    if clash:
        raise conflict(f"Door number {clash} is already used on another street. Give this street its own beginning.")
    props = {p.id: p for p in (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.id.in_([r["propertyId"] for r in rows])).with_for_update())).scalars().all()}
    for r in rows:
        p = props[r["propertyId"]]
        db.add(TplDoor(tenant_id=ctx.tenant_id, door_no=r["doorNo"], street_no=s.street_no, property_id=p.id, upin=p.upin, unit_code=r["unitCode"], old_door_no=p.door_no, along_m=r["alongM"], side=r["side"], given_by=ctx.username))
        record_change(db, ctx.username, p, "door_no", r["doorNo"], f"Door number on {s.name} ({s.street_no})")
    note(db, ctx, "STREET", s.street_no, f"{counted(len(rows), 'door')} numbered, {rows[0]['doorNo']} to {rows[-1]['doorNo']}")
    audit(db, ctx, "DOORS_NUMBERED", "street", s.street_no, None, {"doors": len(rows)})
    await db.commit()
    return {"message": f"{len(rows)} {'door has its' if len(rows) == 1 else 'doors have their'} number. Property Tax shows them now."}


@router.get("/doors")
async def find_doors(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """A door by its new or its old number."""
    ctx.require("cases.view")
    base = select(D, S.name, S.ward_id).join(S, (S.tenant_id == D.tenant_id) & (S.street_no == D.street_no)).where(D.tenant_id == ctx.tenant_id, ctx.in_scope(S.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(D.door_no.ilike(like), D.old_door_no.ilike(like), D.upin.ilike(like), D.unit_code.ilike(like), S.name.ilike(like)))
    rows, total = await paginate(db, base.order_by(S.name, func.length(D.door_no), D.door_no), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return page([{"doorNo": d.door_no, "oldDoorNo": d.old_door_no, "street": name, "streetNo": d.street_no, "upin": d.upin, "unitCode": d.unit_code, "wardNumber": ward_number(wards, w), "givenAt": d.given_at} for d, name, w in rows], total, skip, limit)
