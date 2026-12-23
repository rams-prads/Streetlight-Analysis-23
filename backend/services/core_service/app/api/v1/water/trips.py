"""
Tankers, septic tank emptying and sewer jetting (SRS WTR-FR-026 and 027). A booking takes a slot, is paid for (or free: during an
incident for tankers, or where the sewer charge covers it), is sent with a vehicle, followed on the map, and finished at the address
with a photo. What is taken from a septic tank is finished only when a treatment plant has received it: the disposal manifest.

Positions come from the driver's phone or from the vehicle's own tracker (E-15): POST /trips/positions takes a tracker feed.
"""
import datetime
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.water_calc import money
from app.db.models import User, Ward
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterApproval, WaterCategory, WaterComplaint, WaterConnection, WaterPaymentIntent, WaterReceipt, utcnow
from app.db.water_network_models import (
    WaterAsset, WaterBooking, WaterManifest, WaterOperator, WaterSepticTank, WaterVehicle, WaterVehiclePoint,
)
from app.schemas.water_network import (
    BookingCancel, BookingDone, BookingIn, BookingMove, BookingPay, BookingSend, ManifestIn, OperatorIn, PositionIn, TankIn, TrackerFeed, VehicleIn,
)
from .calls import call_of, close_one, load_complaint, when_text
from .common import (
    BUSINESS_UTC_OFFSET, WaterAPIRoute, WaterContext, audit, bad_request, conflict, dumps, get_setting, new_doc_no, not_found, notify, page, paginate,
    post_ledger, timeline, to_utc_naive, today, ward_maps, water_context,
)
from .incidents import covering
from .network import load_asset
from .property_link import citizen_may_open

router = APIRouter(route_class=WaterAPIRoute, prefix="/trips")

SERVICES = {"TANKER": ("Water tanker", "నీటి ట్యాంకర్"), "DESLUDGING": ("Septic tank emptying", "సెప్టిక్ ట్యాంక్ శుభ్రత"), "JETTING": ("Sewer jetting", "మురుగు కాలువ జెట్టింగ్")}
COMPONENT = {"TANKER": "TANKER_CHARGE", "DESLUDGING": "DESLUDGING_CHARGE", "JETTING": "DESLUDGING_CHARGE"}
CALL_SERVICE = {"TANKER": "TANKER", "DESLUDGING": "DESLUDGING"}
WAITING = ("TO_PAY", "BOOKED", "SENT")
LIVE = (*WAITING, "ON_WAY", "COLLECTED")
MAX_POINTS = 500


# ------------------------------------------------------------------------------------------------
# Slots and charges
# ------------------------------------------------------------------------------------------------

async def _rules(db: AsyncSession, tenant_id: str, service: str) -> Dict[str, Any]:
    return await get_setting(db, tenant_id, f"trips.{service}")


def _slot_times(day: datetime.date, slot: Dict[str, Any]) -> Tuple[datetime.datetime, datetime.datetime]:
    at = lambda text: datetime.datetime.combine(day, datetime.time.fromisoformat(text)) - BUSINESS_UTC_OFFSET  # noqa: E731
    return at(slot["from"]), at(slot["to"])


async def _holds(db: AsyncSession, tenant_id: str):
    """Bookings that take up a slot: an unpaid one only for a while."""
    minutes = float((await get_setting(db, tenant_id, "trips.rules")).get("payWithinMinutes", 60))
    return and_(WaterBooking.tenant_id == tenant_id, WaterBooking.status != "CANCELLED",
                or_(WaterBooking.status != "TO_PAY", WaterBooking.created_at >= utcnow() - datetime.timedelta(minutes=minutes)))


async def _taken(db: AsyncSession, tenant_id: str, service: str, first: datetime.date, last: datetime.date, leave: Optional[str] = None) -> Dict[Tuple[datetime.date, str], int]:
    stmt = select(WaterBooking.slot_date, WaterBooking.slot_code, func.count()).where(await _holds(db, tenant_id), WaterBooking.service == service, WaterBooking.slot_date >= first,
                                                                                      WaterBooking.slot_date <= last)
    if leave:
        stmt = stmt.where(WaterBooking.id != leave)
    return {(d, c): n for d, c, n in (await db.execute(stmt.group_by(WaterBooking.slot_date, WaterBooking.slot_code))).all()}


async def _capacity(db: AsyncSession, tenant_id: str, service: str, rules: Dict[str, Any]) -> int:
    vehicles = await db.scalar(select(func.count()).select_from(WaterVehicle).where(WaterVehicle.tenant_id == tenant_id, WaterVehicle.service == service, WaterVehicle.is_active.is_(True))) or 0
    return vehicles * int(rules.get("tripsPerVehicle", 1))


async def open_slot(db: AsyncSession, tenant_id: str, service: str, rules: Dict[str, Any], day: datetime.date, code: str, leave: Optional[str] = None) -> Dict[str, Any]:
    slot = next((s for s in rules["slots"] if s["code"] == code.upper()), None)
    if slot is None:
        raise bad_request("Choose the time from the list.")
    if not today() <= day <= today() + datetime.timedelta(days=int(rules.get("daysAhead", 7))):
        raise bad_request(f"Choose a day within the next {rules.get('daysAhead', 7)} days.")
    if _slot_times(day, slot)[0] <= utcnow():
        raise bad_request("That time has begun. Choose a later one.")
    if (await _taken(db, tenant_id, service, day, day, leave)).get((day, slot["code"]), 0) >= await _capacity(db, tenant_id, service, rules):
        raise conflict("That time is full. Choose another.")
    return slot


def size_of(rules: Dict[str, Any], code: str) -> Dict[str, Any]:
    size = next((s for s in rules["sizes"] if s["code"] == code.upper()), None)
    if size is None:
        raise bad_request("Choose the size from the list.")
    return size


async def free_because(db: AsyncSession, tenant_id: str, service: str, rules: Dict[str, Any], *, ward_id: str, conn: Optional[WaterConnection], lng: Optional[float],
                       lat: Optional[float]) -> Tuple[Optional[str], Optional[str]]:
    """(why the trip is free, the incident behind it)."""
    if rules.get("inSewerCharge") and conn is not None:
        return "The sewer charge covers it", None
    codes = set(rules.get("freeIn") or [])
    for i in await covering(db, tenant_id, ward_id, conn_id=conn.id if conn else None, lng=lng, lat=lat) if codes else []:
        if i.call_code in codes:
            return f"Free during {i.incident_no}: {i.title}"[:200], i.incident_no
    return None, None


@router.get("/slots")
async def list_slots(service: str = Query(..., pattern="^(TANKER|DESLUDGING|JETTING)$"), consumer_no: Optional[str] = Query(None, alias="consumerNo"),
                     ward_id: Optional[str] = Query(None, alias="wardId"), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The free places of the coming days, with sizes and charges, and whether it would be free now."""
    ctx.require("trip.book")
    rules = await _rules(db, ctx.tenant_id, service)
    room, first, ahead = await _capacity(db, ctx.tenant_id, service, rules), today(), int(rules.get("daysAhead", 7))
    taken, now = await _taken(db, ctx.tenant_id, service, first, first + datetime.timedelta(days=ahead)), utcnow()
    days = []
    for n in range(ahead + 1):
        d = first + datetime.timedelta(days=n)
        slots = [{"code": s["code"], "from": s["from"], "to": s["to"], "left": max(room - taken.get((d, s["code"]), 0), 0) if _slot_times(d, s)[0] > now else 0} for s in rules["slots"]]
        days.append({"date": d, "slots": slots})
    conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.consumer_no == consumer_no.strip().upper())) if consumer_no else None
    ward = conn.ward_id if conn else ward_id
    why = (await free_because(db, ctx.tenant_id, service, rules, ward_id=ward, conn=conn, lng=None, lat=None))[0] if ward else None
    names = {c.code: c for c in (await db.execute(select(WaterCategory).where(WaterCategory.tenant_id == ctx.tenant_id))).scalars().all()}
    codes = [c for c in rules["sizes"][0]["charges"] if c in names] if rules["sizes"] else []
    return {"service": service, "vehicles": room > 0, "days": days, "rebookDays": rules.get("rebookDays", 0), "freeBecause": why,
            "payWithinMinutes": (await get_setting(db, ctx.tenant_id, "trips.rules")).get("payWithinMinutes", 60),
            "categories": [{"code": c, "nameEn": names[c].name_en, "nameTe": names[c].name_te} for c in codes],
            "sizes": [{"code": s["code"], "en": s["en"], "te": s["te"], "kl": s.get("kl"), "charges": {k: str(money(v)) for k, v in s["charges"].items()}} for s in rules["sizes"]]}


# ------------------------------------------------------------------------------------------------
# What the screens show
# ------------------------------------------------------------------------------------------------

async def trip_dicts(db: AsyncSession, tenant_id: str, rows: List[WaterBooking], public: bool = False) -> List[Dict[str, Any]]:
    wards, _ = await ward_maps(db, tenant_id)
    pick = lambda values: [v for v in values if v] or ["__none__"]  # noqa: E731
    vehicles = {v.id: v for v in (await db.execute(select(WaterVehicle).where(WaterVehicle.id.in_(pick(b.vehicle_id for b in rows))))).scalars().all()}
    consumers = dict((await db.execute(select(WaterConnection.id, WaterConnection.consumer_no).where(WaterConnection.id.in_(pick(b.connection_id for b in rows))))).all())
    told = dict((await db.execute(select(WaterComplaint.id, WaterComplaint.complaint_no).where(WaterComplaint.id.in_(pick(b.complaint_id for b in rows))))).all())
    papers = {m.booking_id: m for m in (await db.execute(select(WaterManifest).where(WaterManifest.booking_id.in_(pick(b.id for b in rows))))).scalars().all()}
    plants = dict((await db.execute(select(WaterAsset.id, WaterAsset.name).where(WaterAsset.id.in_(pick(m.plant_id for m in papers.values()))))).all())
    refunds = set((await db.execute(select(WaterApproval.ref_no).where(WaterApproval.tenant_id == tenant_id, WaterApproval.approval_type == "RECEIPT_CANCEL", WaterApproval.status == "PENDING",
                                                                       WaterApproval.ref_no.in_(pick(b.receipt_no for b in rows))))).scalars().all())
    now, out = utcnow(), []
    for b in rows:
        ward, v, m = wards.get(b.ward_id, {}), vehicles.get(b.vehicle_id or ""), papers.get(b.id)
        item = {"bookingNo": b.booking_no, "service": b.service, "serviceEn": SERVICES[b.service][0], "serviceTe": SERVICES[b.service][1], "channel": b.channel,
                "consumerNo": consumers.get(b.connection_id or ""), "complaintNo": told.get(b.complaint_id or ""), "name": b.name, "mobile": b.mobile, "address": b.address, "wardId": b.ward_id,
                "wardNumber": ward.get("wardNumber"), "wardName": ward.get("wardName"), "latitude": b.latitude, "longitude": b.longitude, "categoryCode": b.category_code,
                "sizeCode": b.size_code, "sizeKl": float(b.size_kl) if b.size_kl is not None else None, "slotDate": b.slot_date, "slotCode": b.slot_code, "slotStartsAt": b.slot_starts_at,
                "slotEndsAt": b.slot_ends_at, "late": b.status in LIVE and now > b.slot_ends_at, "charge": str(money(b.charge)), "freeBecause": b.free_because, "incidentNo": b.incident_no,
                "status": b.status, "orderId": b.order_id if b.status == "TO_PAY" else None, "receiptNo": b.receipt_no,
                "refundWaiting": b.receipt_no in refunds, "vehicle": {"id": v.id, "regNo": v.reg_no, "latitude": v.latitude, "longitude": v.longitude, "seenAt": v.seen_at} if v else None,
                "startedAt": b.started_at, "doneAt": b.done_at, "doneKl": float(b.done_kl) if b.done_kl is not None else None, "photoRef": b.photo_ref, "cancelReason": b.cancel_reason,
                "createdAt": b.created_at,
                "manifest": {"manifestNo": m.manifest_no, "vehicleRegNo": m.vehicle_reg_no, "operatorName": m.operator_name, "collectedKl": float(m.collected_kl), "collectedAt": m.collected_at,
                             "plantName": plants.get(m.plant_id or ""), "receivedKl": float(m.received_kl) if m.received_kl is not None else None, "receivedAt": m.received_at,
                             "receivedBy": m.received_by, "slipNo": m.slip_no, "note": m.note} if m else None}
        if public and b.status not in ("SENT", "ON_WAY"):  # where a vehicle is concerns the person only while it is coming
            item["vehicle"] = {"regNo": v.reg_no} if v else None
        if not public:
            item.update({"driverUsername": b.driver_username, "doneBy": b.done_by, "doneDistanceM": b.done_distance_m, "createdBy": b.created_by})
        out.append(item)
    return out


async def _load(db: AsyncSession, ctx: WaterContext, booking_no: str, for_update: bool = True) -> WaterBooking:
    """A booking the user may see: staff in their area, a driver's own, a citizen's own."""
    stmt = select(WaterBooking).where(WaterBooking.tenant_id == ctx.tenant_id, WaterBooking.booking_no == booking_no.strip().upper())
    b = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if b is None or (not ctx.can("trip.view") and b.created_by != ctx.username):
        raise not_found(f"Booking {booking_no} not found.")
    if ctx.can("trip.view") and ctx.username not in (b.driver_username, b.created_by):
        ctx.ensure_scope(b.ward_id)
    return b


# ------------------------------------------------------------------------------------------------
# Vehicles, operators and septic tanks (before the booking routes: their paths are fixed)
# ------------------------------------------------------------------------------------------------

@router.get("/operators")
async def list_operators(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context),
                         db: AsyncSession = Depends(get_read_db)):
    ctx.require("trip.view")
    stmt = select(WaterOperator).where(WaterOperator.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterOperator.name.ilike(like), WaterOperator.licence_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(WaterOperator.is_active.desc(), WaterOperator.name), skip, limit)
    fleet = dict((await db.execute(select(WaterVehicle.operator_id, func.count()).where(WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.is_active.is_(True), WaterVehicle.operator_id.is_not(None))
                                   .group_by(WaterVehicle.operator_id))).all())
    return page([{"id": o.id, "name": o.name, "licenceNo": o.licence_no, "licenceUntil": o.licence_until, "expired": o.licence_until < today(), "mobile": o.mobile, "isActive": o.is_active,
                  "vehicles": fleet.get(o.id, 0)} for (o,) in rows], total, skip, limit)


async def _save_operator(db: AsyncSession, ctx: WaterContext, o: WaterOperator, payload: OperatorIn) -> Dict[str, Any]:
    ctx.require("trip.dispatch")
    no = payload.licence_no.strip().upper()
    if await db.scalar(select(WaterOperator.id).where(WaterOperator.tenant_id == ctx.tenant_id, WaterOperator.licence_no == no, WaterOperator.id != o.id)):
        raise conflict(f"Licence {no} is already on the list.")
    o.name, o.licence_no, o.licence_until, o.mobile, o.is_active, o.updated_by = " ".join(payload.name.split()), no, payload.licence_until, payload.mobile, payload.is_active, ctx.username
    db.add(o)
    await db.flush()
    audit(db, ctx, "OPERATOR_SAVED", "operator", o.id, None, payload.model_dump())
    await db.commit()
    return {"message": "Operator saved", "id": o.id}


@router.post("/operators", status_code=201)
async def add_operator(payload: OperatorIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    return await _save_operator(db, ctx, WaterOperator(tenant_id=ctx.tenant_id), payload)


@router.put("/operators/{operator_id}")
async def change_operator(operator_id: str, payload: OperatorIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    o = await db.scalar(select(WaterOperator).where(WaterOperator.id == operator_id, WaterOperator.tenant_id == ctx.tenant_id))
    if o is None:
        raise not_found("Operator not found.")
    return await _save_operator(db, ctx, o, payload)


@router.get("/drivers")
async def list_drivers(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The field staff who can be given a vehicle."""
    ctx.require("trip.dispatch")
    rows = (await db.execute(select(User).where(User.tenant_id == ctx.tenant_id, User.is_active.is_(True)).order_by(User.full_name))).scalars().all()
    return [{"username": u.username, "fullName": u.full_name} for u in rows if u.role == "water_field_staff"]


@router.get("/vehicles")
async def list_vehicles(service: Optional[str] = Query(None), active: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("trip.view")
    V, O = WaterVehicle, WaterOperator
    stmt = select(V, O).outerjoin(O, O.id == V.operator_id).where(V.tenant_id == ctx.tenant_id)
    stmt = stmt.where(V.service == service.upper()) if service else stmt
    stmt = stmt.where(V.is_active.is_(True)) if active else stmt
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(V.reg_no.ilike(like), O.name.ilike(like), V.driver_username.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(V.is_active.desc(), V.service, V.reg_no), skip, limit)
    doing = dict((await db.execute(select(WaterBooking.vehicle_id, WaterBooking.booking_no).where(WaterBooking.tenant_id == ctx.tenant_id, WaterBooking.status.in_(["ON_WAY", "COLLECTED"])))).all())
    people = dict((await db.execute(select(User.username, User.full_name).where(User.username.in_([v.driver_username for v, _ in rows if v.driver_username] or ["__none__"])))).all())
    return page([{"id": v.id, "regNo": v.reg_no, "service": v.service, "serviceEn": SERVICES[v.service][0], "capacityKl": float(v.capacity_kl) if v.capacity_kl is not None else None,
                  "operatorId": v.operator_id, "operatorName": o.name if o else None, "licenceExpired": bool(o and (o.licence_until < today() or not o.is_active)),
                  "driverUsername": v.driver_username, "driverName": people.get(v.driver_username or ""), "trackerId": v.tracker_id, "isActive": v.is_active, "latitude": v.latitude,
                  "longitude": v.longitude, "seenAt": v.seen_at, "onTrip": doing.get(v.id)} for v, o in rows], total, skip, limit)


async def _save_vehicle(db: AsyncSession, ctx: WaterContext, v: WaterVehicle, payload: VehicleIn) -> Dict[str, Any]:
    ctx.require("trip.dispatch")
    reg = re.sub(r"[^A-Z0-9]", "", payload.reg_no.upper())
    if await db.scalar(select(WaterVehicle.id).where(WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.reg_no == reg, WaterVehicle.id != v.id)):
        raise conflict(f"{reg} is already on the list.")
    if payload.operator_id and not await db.scalar(select(WaterOperator.id).where(WaterOperator.id == payload.operator_id, WaterOperator.tenant_id == ctx.tenant_id)):
        raise bad_request("Choose the operator from the list.")
    if payload.driver_username and not await db.scalar(select(User.id).where(User.tenant_id == ctx.tenant_id, User.username == payload.driver_username, User.is_active.is_(True))):
        raise bad_request("Choose the driver from the list.")
    if payload.service != "JETTING" and payload.capacity_kl is None:
        raise bad_request("Give how much it holds.")
    if v.id and (v.service != payload.service or not payload.is_active) and await db.scalar(
            select(WaterBooking.id).where(WaterBooking.vehicle_id == v.id, WaterBooking.status.in_(["SENT", "ON_WAY", "COLLECTED"])).limit(1)):
        raise bad_request("It has trips to finish. Give them to another vehicle first.")
    tracker = (payload.tracker_id or "").strip() or None
    if tracker and await db.scalar(select(WaterVehicle.id).where(WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.tracker_id == tracker, WaterVehicle.id != v.id)):
        raise conflict(f"Tracker {tracker} is on another vehicle.")
    v.reg_no, v.service, v.capacity_kl, v.operator_id = reg, payload.service, payload.capacity_kl, payload.operator_id or None
    v.driver_username, v.tracker_id, v.is_active, v.updated_by = payload.driver_username or None, tracker, payload.is_active, ctx.username
    db.add(v)
    await db.flush()
    audit(db, ctx, "VEHICLE_SAVED", "vehicle", v.id, None, payload.model_dump())
    await db.commit()
    return {"message": "Vehicle saved", "id": v.id}


@router.post("/vehicles", status_code=201)
async def add_vehicle(payload: VehicleIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    return await _save_vehicle(db, ctx, WaterVehicle(tenant_id=ctx.tenant_id), payload)


@router.put("/vehicles/{vehicle_id}")
async def change_vehicle(vehicle_id: str, payload: VehicleIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    v = await db.scalar(select(WaterVehicle).where(WaterVehicle.id == vehicle_id, WaterVehicle.tenant_id == ctx.tenant_id))
    if v is None:
        raise not_found("Vehicle not found.")
    return await _save_vehicle(db, ctx, v, payload)


async def _seen(db: AsyncSession, v: WaterVehicle, lat: float, lng: float, at: datetime.datetime, source: str) -> None:
    trip_id = await db.scalar(select(WaterBooking.id).where(WaterBooking.vehicle_id == v.id, WaterBooking.status.in_(["ON_WAY", "COLLECTED"])).order_by(WaterBooking.started_at.desc()).limit(1))
    if v.seen_at is None or at >= v.seen_at:
        v.latitude, v.longitude, v.seen_at = lat, lng, at
    if trip_id:  # a vehicle is followed only during a trip
        db.add(WaterVehiclePoint(tenant_id=v.tenant_id, vehicle_id=v.id, booking_id=trip_id, latitude=lat, longitude=lng, source=source, at=at))


@router.post("/positions")
async def tracker_feed(payload: TrackerFeed, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Positions from the vehicles' own trackers (E-15). A tracker that is on no vehicle is reported back."""
    ctx.require("trip.dispatch")
    fleet = {v.tracker_id: v for v in (await db.execute(select(WaterVehicle).where(WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.tracker_id.is_not(None)))).scalars().all()}
    now, unknown, saved = utcnow(), set(), 0
    for p in payload.points:
        v, at = fleet.get(p.tracker_id), to_utc_naive(p.at) if p.at else now
        if v is None:
            unknown.add(p.tracker_id)
        elif at <= now + datetime.timedelta(minutes=5):
            await _seen(db, v, p.latitude, p.longitude, at, "TRACKER")
            saved += 1
    await db.commit()
    return {"saved": saved, "unknown": sorted(unknown)}


@router.get("/tanks")
async def list_tanks(due: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context),
                     db: AsyncSession = Depends(get_read_db)):
    """The septic tanks on the emptying cycle, the most overdue first."""
    ctx.require("trip.view")
    T = WaterSepticTank
    soon = today() + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "desludging.cycle")).get("noticeDays", 30)))
    base = select(T).where(T.tenant_id == ctx.tenant_id, ctx.ward_filter(T.ward_id))
    stmt = base.where(T.is_active.is_(True), T.next_due_on <= soon) if due else base
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(T.name.ilike(like), T.address.ilike(like), T.mobile.ilike(like), T.upin.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(T.is_active.desc(), T.next_due_on), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    consumers = dict((await db.execute(select(WaterConnection.id, WaterConnection.consumer_no).where(WaterConnection.id.in_([t.connection_id for (t,) in rows if t.connection_id] or ["__none__"])))).all())
    booked = dict((await db.execute(select(WaterBooking.tank_id, WaterBooking.booking_no).where(WaterBooking.tenant_id == ctx.tenant_id, WaterBooking.status.in_(LIVE), WaterBooking.tank_id.is_not(None)))).all())
    return {**page([{"id": t.id, "consumerNo": consumers.get(t.connection_id or ""), "upin": t.upin, "name": t.name, "mobile": t.mobile, "address": t.address, "wardId": t.ward_id,
                     "wardNumber": wards.get(t.ward_id, {}).get("wardNumber"), "wardName": wards.get(t.ward_id, {}).get("wardName"), "latitude": t.latitude, "longitude": t.longitude,
                     "categoryCode": t.category_code, "sizeKl": float(t.size_kl) if t.size_kl is not None else None, "everyMonths": t.every_months, "lastEmptiedOn": t.last_emptied_on,
                     "nextDueOn": t.next_due_on, "due": t.is_active and t.next_due_on <= soon, "overdue": t.is_active and t.next_due_on < today(), "bookingNo": booked.get(t.id),
                     "isActive": t.is_active} for (t,) in rows], total, skip, limit),
            "dueCount": await db.scalar(select(func.count()).select_from(base.where(T.is_active.is_(True), T.next_due_on <= soon).subquery())) or 0}


def add_months(day: datetime.date, months: int) -> datetime.date:
    y, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = (datetime.date(y + (m == 11), (m + 1) % 12 + 1, 1) - datetime.timedelta(days=1)).day
    return datetime.date(y, m + 1, min(day.day, last))


async def _save_tank(db: AsyncSession, ctx: WaterContext, t: WaterSepticTank, payload: TankIn) -> Dict[str, Any]:
    ctx.require("trip.dispatch")
    who = await _who(db, ctx, payload)
    if payload.upin and not await db.scalar(select(PtxProperty.id).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.upin == payload.upin.strip())):
        raise bad_request("No property has that number.")
    if payload.last_emptied_on and payload.last_emptied_on > today():
        raise bad_request("The day it was last emptied cannot be in the future.")
    every = payload.every_months or int((await get_setting(db, ctx.tenant_id, "desludging.cycle")).get("everyMonths", 36))
    conn: Optional[WaterConnection] = who.pop("conn")
    if conn and await db.scalar(select(WaterSepticTank.id).where(WaterSepticTank.connection_id == conn.id, WaterSepticTank.id != t.id)):
        raise conflict(f"The tank of {conn.consumer_no} is already on the list.")
    for k, v in who.items():
        setattr(t, k, v)
    t.connection_id, t.upin = conn.id if conn else None, (payload.upin or "").strip() or (conn.upin if conn else None)
    t.size_kl, t.every_months, t.last_emptied_on, t.is_active, t.updated_by = payload.size_kl, every, payload.last_emptied_on, payload.is_active, ctx.username
    t.next_due_on = add_months(t.last_emptied_on, every) if t.last_emptied_on else today()
    db.add(t)
    await db.flush()
    audit(db, ctx, "TANK_SAVED", "tank", t.id, None, payload.model_dump())
    await db.commit()
    return {"message": f"Saved; due on {t.next_due_on:%d-%m-%Y}", "id": t.id, "nextDueOn": t.next_due_on}


@router.post("/tanks", status_code=201)
async def add_tank(payload: TankIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    return await _save_tank(db, ctx, WaterSepticTank(tenant_id=ctx.tenant_id), payload)


@router.put("/tanks/{tank_id}")
async def change_tank(tank_id: str, payload: TankIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    t = await db.scalar(select(WaterSepticTank).where(WaterSepticTank.id == tank_id, WaterSepticTank.tenant_id == ctx.tenant_id))
    if t is None:
        raise not_found("Septic tank not found.")
    return await _save_tank(db, ctx, t, payload)


# ------------------------------------------------------------------------------------------------
# Booking
# ------------------------------------------------------------------------------------------------

async def _who(db: AsyncSession, ctx: WaterContext, p: Any, call: Optional[WaterComplaint] = None) -> Dict[str, Any]:
    """Who and where: the connection's details unless others were given; without a connection all of them are asked for."""
    conn = None
    if p.consumer_no:
        conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.consumer_no == p.consumer_no.strip().upper()))
        if conn is None or (not ctx.can("trip.view") and not await citizen_may_open(db, ctx, conn, p.mobile)):
            raise bad_request("Consumer number and registered mobile number do not match our records.")
        if conn.status == "CLOSED":
            raise bad_request("This connection is permanently closed.")
    elif call is not None and call.connection_id:
        conn = await db.get(WaterConnection, call.connection_id)
    get = lambda name, *others: next((v for v in (getattr(p, name, None), *others) if v not in (None, "")), None)  # noqa: E731
    out = {"conn": conn, "name": get("name", call and call.complainant_name, conn and conn.consumer_name), "mobile": get("mobile", call and call.complainant_mobile, conn and conn.mobile_number),
           "address": get("address", call and call.address, conn and conn.address), "ward_id": get("ward_id", call and call.ward_id, conn and conn.ward_id),
           "category_code": conn.category_code if conn else (p.category_code or "DOMESTIC").upper()}
    if p.latitude is not None and p.longitude is not None:
        out["latitude"], out["longitude"] = p.latitude, p.longitude
    else:
        at = next((x for x in (call, conn) if x is not None and x.latitude is not None), None)
        out["latitude"], out["longitude"] = (at.latitude, at.longitude) if at else (None, None)
    asked = [label for key, label in (("name", "name"), ("mobile", "mobile number"), ("address", "address"), ("ward_id", "ward")) if not out[key]]
    if asked:
        raise bad_request("Please fill in: " + ", ".join(asked) + ".")
    if not await db.scalar(select(Ward.id).where(Ward.id == out["ward_id"], Ward.tenant_id == ctx.tenant_id)):
        raise bad_request("Choose the ward from the list.")
    return out


@router.get("")
async def list_trips(service: Optional[str] = Query(None), status: Optional[str] = Query(None), mine: bool = Query(False), day: Optional[datetime.date] = Query(None),
                     late: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Staff see the bookings of their area, `mine` a driver's own trips; a citizen always sees only their own."""
    ctx.require("trip.book")
    B, public = WaterBooking, not ctx.can("trip.view")
    stmt = select(B).where(B.tenant_id == ctx.tenant_id)
    if public:
        stmt = stmt.where(B.created_by == ctx.username)
    elif mine:
        stmt = stmt.where(B.driver_username == ctx.username)
    else:
        stmt = stmt.where(or_(ctx.ward_filter(B.ward_id), B.driver_username == ctx.username))
    counts = {} if public else {s: n for s, n in (await db.execute(stmt.with_only_columns(B.status, func.count()).group_by(B.status))).all()}
    if service:
        stmt = stmt.where(B.service == service.upper())
    if status:
        stmt = stmt.where(B.status.in_([s.strip().upper() for s in status.split(",")]))
    if day:
        stmt = stmt.where(B.slot_date == day)
    if late:
        stmt = stmt.where(B.status.in_(LIVE), B.slot_ends_at < utcnow())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(B.booking_no.ilike(like), B.name.ilike(like), B.mobile.ilike(like), B.address.ilike(like), B.receipt_no.ilike(like), B.incident_no.ilike(like)))
    # what still has to happen first, the earliest slot at the top; then what is finished, the newest first
    live = B.status.in_(LIVE)
    rows, total = await paginate(db, stmt.order_by(live.desc(), B.created_at.desc()) if public else stmt.order_by(live.desc(), B.slot_starts_at, B.created_at), skip, limit)
    return {**page(await trip_dicts(db, ctx.tenant_id, [b for (b,) in rows], public), total, skip, limit), "counts": counts}


@router.post("", status_code=201)
async def book(payload: BookingIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Books a slot. Free at once when nothing is to be paid; otherwise the slot is kept for a while until it is paid for."""
    ctx.require("trip.book")
    staff, service, now = ctx.can("trip.view"), payload.service, utcnow()
    if (payload.complaint_no or payload.tank_id) and not staff:
        raise bad_request("Book for yourself: leave the complaint and tank out.")
    call = await load_complaint(db, ctx, payload.complaint_no) if payload.complaint_no else None
    if call is not None and (call.status == "CLOSED" or (await call_of(db, call)).call_code not in (CALL_SERVICE.get(service), "SEWER_BLOCKED" if service == "JETTING" else None)):
        raise bad_request(f"{call.complaint_no} is not an open call for this service.")
    tank = await db.scalar(select(WaterSepticTank).where(WaterSepticTank.id == payload.tank_id, WaterSepticTank.tenant_id == ctx.tenant_id)) if payload.tank_id else None
    if payload.tank_id and (tank is None or service != "DESLUDGING"):
        raise bad_request("Choose the septic tank from the list.")
    if tank:
        for key in ("name", "mobile", "address", "ward_id", "latitude", "longitude", "category_code"):
            if getattr(payload, key) is None:
                setattr(payload, key, getattr(tank, key))
        if tank.connection_id and not payload.consumer_no:
            payload.consumer_no = (await db.get(WaterConnection, tank.connection_id)).consumer_no
    who = await _who(db, ctx, payload, call)
    conn: Optional[WaterConnection] = who.pop("conn")
    if staff:
        ctx.ensure_scope(who["ward_id"])
    rules = await _rules(db, ctx.tenant_id, service)
    size = size_of(rules, payload.size_code)
    if who["category_code"] not in size["charges"]:
        raise bad_request("There is no charge for this category. Ask the water office.")
    number = await new_doc_no(db, ctx.tenant_id, {"TANKER": "TNK", "DESLUDGING": "DSL", "JETTING": "JET"}[service], "trip")  # also makes two bookings at once wait for each other
    slot = await open_slot(db, ctx.tenant_id, service, rules, payload.slot_date, payload.slot_code)
    why, incident_no = await free_because(db, ctx.tenant_id, service, rules, ward_id=who["ward_id"], conn=conn, lng=who["longitude"], lat=who["latitude"])
    gap = 1 if incident_no else int(rules.get("rebookDays", 0))  # during an incident one a day
    if gap:
        same = or_(WaterBooking.mobile == who["mobile"], WaterBooking.connection_id == conn.id) if conn else WaterBooking.mobile == who["mobile"]
        other = await db.scalar(select(WaterBooking).where(await _holds(db, ctx.tenant_id), WaterBooking.service == service, same,
                                                           WaterBooking.slot_date > payload.slot_date - datetime.timedelta(days=gap),
                                                           WaterBooking.slot_date < payload.slot_date + datetime.timedelta(days=gap)).limit(1))
        if other:
            raise bad_request(f"{other.booking_no} is booked for {other.slot_date:%d-%m-%Y}. The next can be {gap} {'day' if gap == 1 else 'days'} after it.")
    charge = money(0) if why else money(size["charges"][who["category_code"]])
    starts, ends = _slot_times(payload.slot_date, slot)
    b = WaterBooking(tenant_id=ctx.tenant_id, booking_no=number, service=service, channel="CYCLE" if tank else payload.channel if staff else "PORTAL", connection_id=conn.id if conn else None,
                     complaint_id=call.id if call else None, tank_id=tank.id if tank else None, **who, size_code=size["code"], size_kl=Decimal(str(size["kl"])) if size.get("kl") else None,
                     slot_date=payload.slot_date, slot_code=slot["code"], slot_starts_at=starts, slot_ends_at=ends, charge=charge, free_because=why, incident_no=incident_no,
                     status="TO_PAY" if charge > 0 else "BOOKED", created_by=ctx.username, created_at=now)
    db.add(b)
    await db.flush()
    if b.status == "BOOKED":
        await _tell_booked(db, b)
    if call:
        timeline(db, ctx, "complaint", call.id, "BOOKED", f"{SERVICES[service][0]} {b.booking_no} for {b.slot_date:%d-%m-%Y}, {slot['from']} to {slot['to']}")
    audit(db, ctx, "TRIP_BOOKED", "trip", b.id, None, {"bookingNo": b.booking_no, "service": service, "charge": str(charge), "freeBecause": why})
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b], not staff))[0]


async def _tell(db: AsyncSession, b: WaterBooking, template: str, en: str, te: str) -> None:
    await notify(db, b.tenant_id, recipient=b.mobile, template=f"TRIP_{template}", ref_no=b.booking_no, connection_id=b.connection_id, message_en=f"GWMC Water: {en}",
                 message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {te}")


async def _tell_booked(db: AsyncSession, b: WaterBooking) -> None:
    en, te = SERVICES[b.service]
    end = (b.slot_ends_at + BUSINESS_UTC_OFFSET).strftime("%H:%M")
    await _tell(db, b, "BOOKED", f"{en.lower()} {b.booking_no} is booked for {when_text(b.slot_starts_at)[:-4]} to {end}.{' ' + b.free_because + '.' if b.free_because else ''}",
                f"{te} {b.booking_no} బుక్ అయింది: {when_text(b.slot_starts_at)[:-4]} నుండి {end} వరకు.")


@router.get("/{booking_no}")
async def get_trip(booking_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """One booking with the way its vehicle came."""
    ctx.require("trip.book")
    b, public = await _load(db, ctx, booking_no, for_update=False), not ctx.can("trip.view")
    out = (await trip_dicts(db, ctx.tenant_id, [b], public))[0]
    if not public or b.status == "ON_WAY":
        points = (await db.execute(select(WaterVehiclePoint).where(WaterVehiclePoint.booking_id == b.id).order_by(WaterVehiclePoint.at.desc()).limit(MAX_POINTS))).scalars().all()
        out["track"] = [{"latitude": p.latitude, "longitude": p.longitude, "at": p.at, "source": p.source} for p in reversed(points)]
    return out


# ------------------------------------------------------------------------------------------------
# Paying (payments.py issues the receipt)
# ------------------------------------------------------------------------------------------------

async def check_payable(db: AsyncSession, b: WaterBooking, amount: Decimal, online: bool) -> None:
    if b.status != "TO_PAY" and not (online and b.status == "CANCELLED" and not b.receipt_no):  # money already taken by the gateway is always receipted
        raise bad_request(f"{b.booking_no} is not waiting for a payment.")
    if amount != money(b.charge):
        raise bad_request(f"The charge of ₹{money(b.charge)} is paid in full.")


async def trip_paid(db: AsyncSession, ctx: WaterContext, b: WaterBooking, receipt: WaterReceipt, on_date: Optional[datetime.date]) -> Dict[str, float]:
    """The charge and its payment go to the ledger together, so a booking nobody pays never becomes a demand."""
    component = COMPONENT[b.service]
    for txn, sign in (("FEE", 1), ("PAYMENT", -1)):
        await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=None, txn_type=txn, component=component, bucket="FEE", amount=sign * money(b.charge), ward_id=b.ward_id,
                          payment_mode=receipt.payment_mode if txn == "PAYMENT" else None, reference_no=b.booking_no if txn == "FEE" else receipt.receipt_no, receipt_id=receipt.id,
                          entry_date=on_date, narration=f"{SERVICES[b.service][0]} {b.booking_no}")
    b.receipt_no = receipt.receipt_no
    if b.status == "TO_PAY":
        b.status = "BOOKED"
        await _tell_booked(db, b)
    else:  # it was cancelled while the payment was on its way: the money goes back
        await _ask_refund(db, ctx, b, receipt, "Paid after the booking was cancelled")
    return {component: float(money(b.charge))}


async def trip_unpaid(db: AsyncSession, ctx: WaterContext, receipt: WaterReceipt) -> None:
    """Its receipt was cancelled or its cheque came back: a trip not yet made waits for the payment again."""
    b = await db.scalar(select(WaterBooking).where(WaterBooking.tenant_id == ctx.tenant_id, WaterBooking.receipt_no == receipt.receipt_no).with_for_update())
    if b is not None and b.status in ("BOOKED", "SENT"):
        b.status, b.receipt_no, b.order_id, b.vehicle_id, b.driver_username, b.created_at = "TO_PAY", None, None, None, None, utcnow()


async def _ask_refund(db: AsyncSession, ctx: WaterContext, b: WaterBooking, receipt: WaterReceipt, reason: str) -> None:
    """Money goes back only through the approval a wrong receipt also needs (payments.py)."""
    if receipt.status != "VALID" or await db.scalar(select(WaterApproval.id).where(WaterApproval.ref_id == receipt.id, WaterApproval.status == "PENDING")):
        return
    db.add(WaterApproval(tenant_id=ctx.tenant_id, approval_type="RECEIPT_CANCEL", connection_id=None, ref_id=receipt.id, ref_no=receipt.receipt_no, amount=receipt.amount,
                         reason=f"{b.booking_no} cancelled: {reason}"[:500], requested_by=ctx.username, payload_json=dumps({"receiptNo": receipt.receipt_no, "bookingNo": b.booking_no})))


async def _still_open(db: AsyncSession, b: WaterBooking) -> None:
    """An unpaid booking whose time ran out is paid only while its slot still has room."""
    if b.status != "TO_PAY":
        raise bad_request(f"{b.booking_no} is not waiting for a payment.")
    await open_slot(db, b.tenant_id, b.service, await _rules(db, b.tenant_id, b.service), b.slot_date, b.slot_code, leave=b.id)


@router.post("/{booking_no}/pay", status_code=201)
async def pay_at_counter(booking_no: str, payload: BookingPay, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payment.collect")
    from .payments import receipt_dict, take_payment
    key = f"COUNTER:{payload.idempotency_key}"
    b = await _load(db, ctx, booking_no)
    if not await db.scalar(select(WaterReceipt.id).where(WaterReceipt.tenant_id == ctx.tenant_id, WaterReceipt.idempotency_key == key)):
        await _still_open(db, b)
    receipt = await take_payment(db, ctx, conn=None, app=None, trip=b, amount=money(b.charge), mode=payload.payment_mode, channel=payload.channel, idempotency_key=key,
                                 instrument_no=payload.instrument_no, instrument_bank=payload.instrument_bank, instrument_date=payload.instrument_date)
    await db.commit()
    return {**receipt_dict(receipt), "bookingNo": booking_no}


@router.post("/{booking_no}/pay-online", status_code=201)
async def pay_online(booking_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """An order at the gateway for the charge; the same payment page and checks as a water bill follow."""
    ctx.require("payment.online")
    b = await _load(db, ctx, booking_no)
    await _still_open(db, b)
    if b.order_id:
        old = await db.scalar(select(WaterPaymentIntent).where(WaterPaymentIntent.tenant_id == ctx.tenant_id, WaterPaymentIntent.order_id == b.order_id))
        if old and old.status == "INITIATED":
            return {"orderId": old.order_id, "amount": str(money(old.amount)), "status": old.status}
    intent = WaterPaymentIntent(tenant_id=ctx.tenant_id, order_id=await new_doc_no(db, ctx.tenant_id, "WPO", "order"), connection_id=None, application_id=None, amount=money(b.charge),
                                channel="PORTAL", status="INITIATED", created_by=ctx.username)
    db.add(intent)
    b.order_id, b.created_at = intent.order_id, utcnow()  # its slot is kept while the person pays
    audit(db, ctx, "ONLINE_PAYMENT_INITIATED", "payment_intent", intent.id, None, {"orderId": intent.order_id, "bookingNo": b.booking_no})
    await db.commit()
    return {"orderId": intent.order_id, "amount": str(money(intent.amount)), "status": intent.status}


# ------------------------------------------------------------------------------------------------
# Changing, sending and finishing
# ------------------------------------------------------------------------------------------------

@router.post("/{booking_no}/move")
async def move(booking_no: str, payload: BookingMove, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("trip.book")
    b = await _load(db, ctx, booking_no)
    if b.status not in WAITING:
        raise bad_request("The vehicle has left; the time cannot be changed.")
    rules = await _rules(db, ctx.tenant_id, b.service)
    slot = await open_slot(db, ctx.tenant_id, b.service, rules, payload.slot_date, payload.slot_code, leave=b.id)
    old = {"slotDate": b.slot_date, "slotCode": b.slot_code}
    b.slot_date, b.slot_code, (b.slot_starts_at, b.slot_ends_at) = payload.slot_date, slot["code"], _slot_times(payload.slot_date, slot)
    if b.status == "SENT":  # the vehicle was chosen for the old time
        b.status, b.vehicle_id, b.driver_username = "BOOKED", None, None
    if b.status == "BOOKED":
        await _tell_booked(db, b)
    audit(db, ctx, "TRIP_MOVED", "trip", b.id, old, payload.model_dump())
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b], not ctx.can("trip.view")))[0]


@router.post("/{booking_no}/cancel")
async def cancel(booking_no: str, payload: BookingCancel, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("trip.book")
    b = await _load(db, ctx, booking_no)
    if b.status not in WAITING:
        raise bad_request("The vehicle has left; it can no longer be cancelled." if b.status in LIVE else f"{b.booking_no} is already {b.status.lower()}.")
    if ctx.can("trip.view") and b.created_by != ctx.username and not ctx.can("trip.dispatch"):
        raise bad_request("Only the water office or the person who booked can cancel.")
    b.status, b.cancel_reason, b.vehicle_id, b.driver_username = "CANCELLED", payload.reason.strip(), None, None
    refund = ""
    if b.receipt_no:
        receipt = await db.scalar(select(WaterReceipt).where(WaterReceipt.tenant_id == ctx.tenant_id, WaterReceipt.receipt_no == b.receipt_no))
        await _ask_refund(db, ctx, b, receipt, b.cancel_reason)
        refund = f" The refund of Rs {money(b.charge)} is waiting for approval."
    await _tell(db, b, "CANCELLED", f"booking {b.booking_no} is cancelled.{refund}", f"బుకింగ్ {b.booking_no} రద్దు చేయబడింది.")
    if b.complaint_id:
        timeline(db, ctx, "complaint", b.complaint_id, "BOOKING_CANCELLED", f"{b.booking_no}: {b.cancel_reason}")
    audit(db, ctx, "TRIP_CANCELLED", "trip", b.id, None, payload.model_dump())
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b], not ctx.can("trip.view")))[0]


@router.post("/{booking_no}/send")
async def send(booking_no: str, payload: BookingSend, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The vehicle for a trip; choosing another before it leaves is the same step."""
    ctx.require("trip.dispatch")
    b = await _load(db, ctx, booking_no)
    if b.status not in ("BOOKED", "SENT"):
        raise bad_request("It has not been paid for yet." if b.status == "TO_PAY" else f"{b.booking_no} can no longer be given a vehicle.")
    v = await db.scalar(select(WaterVehicle).where(WaterVehicle.id == payload.vehicle_id, WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.is_active.is_(True)))
    if v is None or v.service != b.service:
        raise bad_request("Choose a vehicle for this service.")
    if b.size_kl is not None and (v.capacity_kl or 0) < b.size_kl:
        raise bad_request(f"{v.reg_no} holds {v.capacity_kl:g} kL; this trip needs {b.size_kl:g} kL.")
    if not v.driver_username:
        raise bad_request(f"{v.reg_no} has no driver. Give it one first.")
    if v.operator_id:
        o = await db.get(WaterOperator, v.operator_id)
        if not o.is_active or o.licence_until < b.slot_date:
            raise bad_request(f"The licence of {o.name} {'is not active' if not o.is_active else f'ends on {o.licence_until:%d-%m-%Y}, before this trip'}.")
    trips = await db.scalar(select(func.count()).select_from(WaterBooking).where(WaterBooking.vehicle_id == v.id, WaterBooking.slot_date == b.slot_date, WaterBooking.slot_code == b.slot_code,
                                                                                 WaterBooking.status != "CANCELLED", WaterBooking.id != b.id)) or 0
    if trips >= int((await _rules(db, ctx.tenant_id, b.service)).get("tripsPerVehicle", 1)):
        raise bad_request(f"{v.reg_no} is full at that time.")
    b.vehicle_id, b.driver_username, b.status = v.id, v.driver_username, "SENT"
    await notify(db, ctx.tenant_id, recipient=v.driver_username, channel="IN_APP", template="TRIP_GIVEN", ref_no=b.booking_no,
                 message_en=f"{SERVICES[b.service][0]} {b.booking_no}: {b.address}, {when_text(b.slot_starts_at)}, with {v.reg_no}. Call {b.name} on {b.mobile}.",
                 message_te=f"{SERVICES[b.service][1]} {b.booking_no}: {b.address}, {when_text(b.slot_starts_at)}.")
    audit(db, ctx, "TRIP_SENT", "trip", b.id, None, {"vehicle": v.reg_no, "driver": v.driver_username})
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b]))[0]


def _may_drive(ctx: WaterContext, b: WaterBooking) -> None:
    ctx.require("trip.drive")
    if b.driver_username != ctx.username and not ctx.can("trip.dispatch"):
        raise bad_request("This trip is another driver's.")


@router.post("/{booking_no}/start")
async def start(booking_no: str, payload: Optional[PositionIn] = None, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    b = await _load(db, ctx, booking_no)
    _may_drive(ctx, b)
    if b.status != "SENT":
        raise bad_request("Only a trip with a vehicle that has not left can be started.")
    busy = await db.scalar(select(WaterBooking.booking_no).where(WaterBooking.vehicle_id == b.vehicle_id, WaterBooking.status.in_(["ON_WAY", "COLLECTED"])).limit(1))
    if busy:
        raise bad_request(f"Finish {busy} first.")
    v = await db.get(WaterVehicle, b.vehicle_id)
    b.status, b.started_at = "ON_WAY", utcnow()
    await db.flush()
    if payload:
        await _seen(db, v, payload.latitude, payload.longitude, utcnow(), "PHONE")
    await _tell(db, b, "ON_WAY", f"{v.reg_no} is on its way to you for {b.booking_no}.", f"{b.booking_no} కోసం {v.reg_no} బయలుదేరింది.")
    audit(db, ctx, "TRIP_STARTED", "trip", b.id, None, None)
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b]))[0]


@router.post("/{booking_no}/position")
async def position(booking_no: str, payload: PositionIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The driver's phone says where the vehicle is, every so often while on a trip."""
    b = await _load(db, ctx, booking_no, for_update=False)
    _may_drive(ctx, b)
    if b.status not in ("ON_WAY", "COLLECTED"):
        raise bad_request("This trip is not under way.")
    await _seen(db, await db.get(WaterVehicle, b.vehicle_id), payload.latitude, payload.longitude, utcnow(), "PHONE")
    await db.commit()
    return {"saved": True}


async def _near(db: AsyncSession, tenant_id: str, lat: float, lng: float, at_lat: Optional[float], at_lng: Optional[float], what: str) -> Optional[float]:
    if at_lat is None or at_lng is None:
        return None
    d, reach = round(geo.distance_m((lng, lat), (at_lng, at_lat)), 1), float((await get_setting(db, tenant_id, "trips.rules")).get("doneWithinM", 200))
    if d > reach:
        raise bad_request(f"You are {f'{d:.0f} m' if d < 1000 else f'{d / 1000:.1f} km'} from {what}; be within {reach:.0f} m of it.")
    return d


@router.post("/{booking_no}/done")
async def done(booking_no: str, payload: BookingDone, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Delivered, jetted, or the tank emptied: a photo, at the address. Emptying goes on to the treatment plant."""
    b = await _load(db, ctx, booking_no)
    _may_drive(ctx, b)
    if b.status != "ON_WAY":
        raise bad_request("Start the trip first." if b.status == "SENT" else f"{b.booking_no} is not under way.")
    v = await db.get(WaterVehicle, b.vehicle_id)
    kl = payload.kl or b.size_kl
    if b.service == "DESLUDGING" and kl is None:
        raise bad_request("Give how much was taken out.")
    if kl is not None and v.capacity_kl is not None and kl > v.capacity_kl:
        raise bad_request(f"{v.reg_no} holds only {v.capacity_kl:g} kL.")
    b.done_distance_m = await _near(db, ctx.tenant_id, payload.latitude, payload.longitude, b.latitude, b.longitude, "the address")
    b.photo_ref, b.done_latitude, b.done_longitude, b.done_kl, b.done_by, b.done_at = payload.photo_ref, payload.latitude, payload.longitude, kl, ctx.username, utcnow()
    await _seen(db, v, payload.latitude, payload.longitude, b.done_at, "PHONE")
    if b.service == "DESLUDGING":
        b.status = "COLLECTED"
        operator = await db.get(WaterOperator, v.operator_id) if v.operator_id else None
        db.add(WaterManifest(tenant_id=ctx.tenant_id, manifest_no=await new_doc_no(db, ctx.tenant_id, "SDM", "manifest"), booking_id=b.id, vehicle_reg_no=v.reg_no,
                             operator_name=operator.name if operator else None, collected_kl=kl, collected_at=b.done_at))
        if b.tank_id or b.connection_id:
            tank = await db.scalar(select(WaterSepticTank).where(WaterSepticTank.tenant_id == ctx.tenant_id, WaterSepticTank.id == b.tank_id if b.tank_id else WaterSepticTank.connection_id == b.connection_id))
            if tank:
                tank.last_emptied_on = today()
                tank.next_due_on = add_months(today(), tank.every_months)
        en, te = "Your septic tank is emptied.", "మీ సెప్టిక్ ట్యాంక్ ఖాళీ చేయబడింది."
    else:
        b.status = "DONE"
        en, te = ("The tanker has delivered your water.", "ట్యాంకర్ నీరు అందించింది.") if b.service == "TANKER" else ("The sewer line is cleaned.", "మురుగు కాలువ శుభ్రం చేయబడింది.")
    await db.flush()
    await _tell(db, b, "DONE", f"{b.booking_no}: {en}", f"{b.booking_no}: {te}")
    if b.complaint_id:
        c = await db.get(WaterComplaint, b.complaint_id)
        if c.status != "CLOSED":
            await close_one(db, ctx, c, await call_of(db, c), en, payload.photo_ref, payload.latitude, payload.longitude, b.done_distance_m)
    audit(db, ctx, "TRIP_DONE", "trip", b.id, None, payload.model_dump())
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b]))[0]


@router.post("/{booking_no}/manifest")
async def received(booking_no: str, payload: ManifestIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The treatment plant received the load: the trip is over."""
    b = await _load(db, ctx, booking_no)
    _may_drive(ctx, b)
    if b.status != "COLLECTED":
        raise bad_request("There is no load waiting to be received.")
    plant, m = await load_asset(db, ctx, payload.plant_no, "PLANT"), await db.scalar(select(WaterManifest).where(WaterManifest.booking_id == b.id))
    if plant.status != "WORKING":
        raise bad_request(f"{plant.name} is not receiving now. Take it to another plant.")
    note = (payload.note or "").strip()
    if abs(payload.received_kl - m.collected_kl) > m.collected_kl / 10 and len(note) < 5:
        raise bad_request(f"{m.collected_kl:g} kL was collected and {payload.received_kl:g} kL received. Say why they differ.")
    m.distance_m = await _near(db, ctx.tenant_id, payload.latitude, payload.longitude, plant.latitude, plant.longitude, plant.name)
    m.plant_id, m.received_kl, m.received_by, m.received_at, m.slip_no, m.photo_ref, m.note = (plant.id, payload.received_kl, payload.received_by.strip(), utcnow(),
                                                                                               (payload.slip_no or "").strip() or None, payload.photo_ref, note or None)
    await _seen(db, await db.get(WaterVehicle, b.vehicle_id), payload.latitude, payload.longitude, m.received_at, "PHONE")
    b.status = "DONE"
    audit(db, ctx, "MANIFEST_CLOSED", "trip", b.id, None, payload.model_dump())
    await db.commit()
    return (await trip_dicts(db, ctx.tenant_id, [b]))[0]


# ------------------------------------------------------------------------------------------------
# Every day
# ------------------------------------------------------------------------------------------------

async def trips_job(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    """Unpaid bookings that lost their slot are dropped, and owners hear that their septic tank is due."""
    minutes = float((await get_setting(db, tenant_id, "trips.rules")).get("payWithinMinutes", 60))
    old = (await db.execute(select(WaterBooking).where(WaterBooking.tenant_id == tenant_id, WaterBooking.status == "TO_PAY",
                                                       WaterBooking.created_at < utcnow() - datetime.timedelta(minutes=max(minutes, 60))))).scalars().all()
    dropped = 0
    for b in old:
        order = await db.scalar(select(WaterPaymentIntent).where(WaterPaymentIntent.tenant_id == tenant_id, WaterPaymentIntent.order_id == b.order_id)) if b.order_id else None
        if order and order.status == "INITIATED" and b.slot_starts_at > utcnow():
            continue  # the gateway may still confirm it
        b.status, b.cancel_reason = "CANCELLED", "Not paid in time"
        dropped += 1
    cycle, told = await get_setting(db, tenant_id, "desludging.cycle"), 0
    soon = today() + datetime.timedelta(days=int(cycle.get("noticeDays", 30)))
    for t in (await db.execute(select(WaterSepticTank).where(WaterSepticTank.tenant_id == tenant_id, WaterSepticTank.is_active.is_(True), WaterSepticTank.next_due_on <= soon))).scalars().all():
        told += await notify(db, tenant_id, recipient=t.mobile, template="TANK_DUE", connection_id=t.connection_id, dedupe_key=f"tank:{t.id}:{t.next_due_on}",
                             message_en=f"GWMC Water: the septic tank at {t.address} is due to be emptied by {t.next_due_on:%d-%m-%Y}. Book a vehicle on the portal or call the water office.",
                             message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: మీ సెప్టిక్ ట్యాంక్‌ను {t.next_due_on:%d-%m-%Y} లోపు శుభ్రం చేయించాలి. పోర్టల్‌లో బుక్ చేయండి.")
    return {"dropped": dropped, "tanksTold": told}
