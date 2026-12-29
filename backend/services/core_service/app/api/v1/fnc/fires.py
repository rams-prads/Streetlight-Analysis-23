"""
Fires (SRS FNC-FR-016). Each one is tied to its building, with what its NOC was on that day. A building that burnt is looked at within the week, and one that burns
again within two years is flagged and sent for an audit at once.
"""
import datetime
import json
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, day_text, not_found, page, paginate, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncFire, FncStation, FncVisit
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import PLACES, need_files
from .register import get_building, note, rate
from .rules import Ctx, applicability, fnc_ctx, iso, loads, need_staff, next_number, settings_of

router = APIRouter()
NOC_THEN = {"VALID": "Fire NOC in force", "ENDED": "Fire NOC had ended", "WITHDRAWN": "Fire NOC withdrawn", "NONE": "No Fire NOC", "NOT_NEEDED": "No NOC needed"}


def minutes(a: Optional[datetime.datetime], b: Optional[datetime.datetime]) -> Optional[int]:
    return round((b - a).total_seconds() / 60) if a and b else None


def _utc(t: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    """Times are kept in UTC without a zone; one sent with its zone is brought to it."""
    return t.astimezone(datetime.timezone.utc).replace(tzinfo=None) if t is not None and t.tzinfo is not None else t


def fire_json(s: Dict[str, Any], x: FncFire, b: Optional[FncBuilding] = None, visit: Optional[FncVisit] = None) -> Dict[str, Any]:
    return {"fireNo": x.fire_no, "buildingNo": x.building_no, "name": b.name if b else None, "grade": b.grade if b else None, "upin": x.upin, "place": x.place, "wardNo": x.ward_no, "latitude": x.lat, "longitude": x.lng, "nocThen": x.noc_then,
            "nocThenEn": NOC_THEN.get(x.noc_then, x.noc_then), "at": iso(x.at), "reachedAt": iso(x.reached_at), "outAt": iso(x.out_at), "minutesToReach": minutes(x.at, x.reached_at), "station": x.station, "engines": x.engines, "cause": x.cause,
            "causeEn": next((c["en"] for c in s["fires"]["causes"] if c["code"] == x.cause), x.cause), "text": x.text, "hurt": x.hurt, "died": x.died, "loss": x.loss, "photos": loads(x.photos_json, []), "state": x.state, "reviewDue": x.review_due,
            "reviewLate": x.state == "REVIEW" and x.review_due is not None and x.review_due < today(), "reviewText": x.review_text, "reviewedBy": x.reviewed_by, "reviewedAt": iso(x.reviewed_at), "visitNo": visit.visit_no if visit else None,
            "visitState": visit.state if visit else None}


async def nearest(db: AsyncSession, tenant_id: str, lat: float, lng: float, within_m: float) -> List[Tuple[float, FncBuilding]]:
    B, dx, dy = FncBuilding, within_m / geo.m_per_deg_lng(lat), within_m / geo.M_PER_DEG_LAT
    rows = (await db.execute(select(B).where(B.tenant_id == tenant_id, B.state != "GONE", B.lng.between(lng - dx, lng + dx), B.lat.between(lat - dy, lat + dy)))).scalars().all()
    return sorted(((d, b) for b in rows if (d := geo.distance_m((lng, lat), (b.lng, b.lat))) <= within_m), key=lambda x: x[0])


@router.get("/buildings-near")
async def buildings_near(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """Buildings on the register within 150 m of a place, nearest first."""
    need_staff(ctx)
    return {"items": [{"buildingNo": b.building_no, "name": b.name, "address": b.address, "grade": b.grade, "metres": round(d)} for d, b in (await nearest(db, ctx.tenant_id, lat, lng, 150))[:8]]}


async def noc_on(db: AsyncSession, s: Dict[str, Any], b: FncBuilding, at: datetime.datetime) -> str:
    """What the building's NOC was at that moment, whatever has been given since."""
    A = FncApplication
    rows = (await db.execute(select(A).where(A.tenant_id == b.tenant_id, A.issued_at.isnot(None), A.issued_at <= at, or_(A.app_no == b.app_no, and_(A.property_upin == b.upin, A.building_name == b.name) if b.upin else A.building_name == b.name),
                                             A.kind.notin_(("PROVISIONAL", "EVENT"))).order_by(A.issued_at.desc()))).scalars().all()
    if not rows:
        return "NONE" if applicability(s, b.occupancy, b.height_m)[0] else "NOT_NEEDED"
    return "WITHDRAWN" if rows[0].status == "WITHDRAWN" else "VALID" if rows[0].valid_until and rows[0].valid_until >= at else "ENDED"


async def tie(db: AsyncSession, s: Dict[str, Any], x: FncFire, b: FncBuilding, by: str) -> None:
    """Puts a fire on its building: the visit after it, and the rating. Does not commit."""
    from .visits import plan_visit
    x.building_no, x.upin, x.noc_then, x.state = b.building_no, b.upin, await noc_on(db, s, b, x.at), "REVIEW"
    x.review_due = max(today(), x.at.date() + datetime.timedelta(days=int(s["visits"]["afterFireDays"])))
    await db.flush()
    await plan_visit(db, b, "AFTER_FIRE", x.review_due, f"After the fire of {day_text(x.at)}", fire_no=x.fire_no)
    note(db, x.tenant_id, b.building_no, "FIRE", f"Fire {x.fire_no}. {NOC_THEN[x.noc_then]} on that day", by)
    await rate(db, s, b, by)


async def _more(db: AsyncSession, tenant_id: str, fires: List[FncFire]) -> Tuple[Dict[str, FncBuilding], Dict[str, FncVisit]]:
    B, V = FncBuilding, FncVisit
    b = {x.building_no: x for x in (await db.execute(select(B).where(B.tenant_id == tenant_id, B.building_no.in_([f.building_no for f in fires if f.building_no])))).scalars().all()} if fires else {}
    v = {x.fire_no: x for x in (await db.execute(select(V).where(V.tenant_id == tenant_id, V.fire_no.in_([f.fire_no for f in fires])))).scalars().all()} if fires else {}
    return b, v


@router.get("/fires")
async def list_fires(search: Optional[str] = Query(None), view: Optional[str] = Query(None), cause: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """`view`: REVIEW (still to be looked at), DONE, or NO_BUILDING (not tied to one)."""
    need_staff(ctx)
    s, X, B = await settings_of(db, ctx.tenant_id), FncFire, FncBuilding
    base = select(X).outerjoin(B, and_(B.tenant_id == X.tenant_id, B.building_no == X.building_no)).where(X.tenant_id == ctx.tenant_id)
    if search and search.strip():
        base = base.where(or_(*[c.ilike(f"%{search.strip()}%") for c in (X.fire_no, X.place, X.building_no, X.upin, X.text, B.name)]))
    if cause:
        base = base.where(X.cause == cause)
    views = {"REVIEW": [X.state == "REVIEW"], "DONE": [X.state == "DONE", X.building_no.isnot(None)], "NO_BUILDING": [X.building_no.is_(None)]}
    counts = {"ALL": (await paginate(db, base, 0, 1))[1], **{k: (await paginate(db, base.where(*v), 0, 1))[1] for k, v in views.items()}}
    rows, total = await paginate(db, base.where(*views.get(view or "", [])).order_by(X.at.desc()), skip, limit)
    fires = [x for x, in rows]
    b, v = await _more(db, ctx.tenant_id, fires)
    return {**page([fire_json(s, x, b.get(x.building_no), v.get(x.fire_no)) for x in fires], total, skip, limit), "counts": counts}


class FireIn(CamelModel):
    building_no: Optional[str] = Field(None, max_length=40)
    place: Optional[str] = Field(None, max_length=300)
    ward_no: Optional[int] = Field(None, ge=1, le=999)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    at: datetime.datetime
    reached_at: Optional[datetime.datetime] = None
    out_at: Optional[datetime.datetime] = None
    station: Optional[str] = Field(None, max_length=120)
    engines: int = Field(1, ge=0, le=60)
    cause: str
    text: str = Field(min_length=10, max_length=2000)
    hurt: int = Field(0, ge=0, le=10_000)
    died: int = Field(0, ge=0, le=10_000)
    loss: Optional[Decimal] = Field(None, ge=0, le=Decimal("99999999999"), decimal_places=2)
    photos: List[str] = Field(default_factory=list, max_length=12)


@router.post("/fires", status_code=201)
async def add_fire(p: FireIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    s = await settings_of(db, ctx.tenant_id)
    if p.cause not in {c["code"] for c in s["fires"]["causes"]}:
        raise bad_request("Choose the cause, or say it is not known yet.")
    at, reached, out = _utc(p.at), _utc(p.reached_at), _utc(p.out_at)
    times = [t for t in (at, reached, out) if t is not None]
    if times != sorted(times) or times[-1] > utcnow() + datetime.timedelta(minutes=5):
        raise bad_request("Check the times: the call, the arrival and the end come in that order, and none in the future.")
    b = await get_building(db, ctx, p.building_no, lock=True) if p.building_no else None
    place = (p.place or "").strip()
    if b is None and (len(place) < 5 or p.lat is None or p.lng is None):
        raise bad_request("Choose the building, or give the place and mark it on the map.")
    if p.station and await db.scalar(select(FncStation.id).where(FncStation.tenant_id == ctx.tenant_id, FncStation.name == p.station)) is None:
        raise bad_request("Choose the fire station from the list.")
    x = FncFire(tenant_id=ctx.tenant_id, fire_no=f"{ctx.tenant_id}-FF-{await next_number(db, ctx.tenant_id, 'fire'):05d}", place=place or b.address, ward_no=p.ward_no or (b.ward_no if b else None), lat=p.lat if p.lat is not None else b.lat if b else None,
                lng=p.lng if p.lng is not None else b.lng if b else None, noc_then="NOT_NEEDED", at=at, reached_at=reached, out_at=out,
                station=p.station, engines=p.engines, cause=p.cause, text=p.text.strip(), hurt=p.hurt, died=p.died, loss=p.loss, photos_json=json.dumps(await need_files(db, ctx.tenant_id, [PLACES], p.photos)), state="DONE", added_by=ctx.name, added_at=utcnow())
    db.add(x)
    if b is not None:
        await tie(db, s, x, b, ctx.name)
    await db.commit()
    return await _told(db, s, ctx, x)


async def _told(db: AsyncSession, s: Dict[str, Any], ctx: Ctx, x: FncFire) -> Dict[str, Any]:
    b, v = await _more(db, ctx.tenant_id, [x])
    return fire_json(s, x, b.get(x.building_no), v.get(x.fire_no))


async def _get(db: AsyncSession, ctx: Ctx, no: str) -> FncFire:
    need_staff(ctx)
    x = await db.scalar(select(FncFire).where(FncFire.tenant_id == ctx.tenant_id, FncFire.fire_no == no).with_for_update())
    if x is None:
        raise not_found("No such fire on record.")
    return x


class TieIn(CamelModel):
    building_no: str = Field(max_length=40)


@router.post("/fires/{no}/building")
async def tie_fire(no: str, p: TieIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Names the building of a fire recorded without one."""
    x, s = await _get(db, ctx, no), await settings_of(db, ctx.tenant_id)
    if x.building_no:
        raise conflict("This fire is tied to a building already.")
    await tie(db, s, x, await get_building(db, ctx, p.building_no, lock=True), ctx.name)
    await db.commit()
    return await _told(db, s, ctx, x)


class CauseIn(CamelModel):
    cause: str
    loss: Optional[Decimal] = Field(None, ge=0, le=Decimal("99999999999"), decimal_places=2)


@router.post("/fires/{no}/cause")
async def set_cause(no: str, p: CauseIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The cause and the loss are often known only days later."""
    x, s = await _get(db, ctx, no), await settings_of(db, ctx.tenant_id)
    if p.cause not in {c["code"] for c in s["fires"]["causes"]}:
        raise bad_request("Choose the cause from the list.")
    x.cause, x.loss = p.cause, p.loss if p.loss is not None else x.loss
    note(db, ctx.tenant_id, x.building_no, "FIRE", f"Fire {x.fire_no}: cause recorded as {next(c['en'] for c in s['fires']['causes'] if c['code'] == p.cause).lower()}", ctx.name)
    await db.commit()
    return await _told(db, s, ctx, x)
