"""
Parking (SRS UCH-FR-018): bays and lots as a layer of the map, prices by zone and kind of vehicle, tickets an attendant or the motorist buys, monthly and
yearly passes, residents' permits, contractors' daily returns against their lease, and fines, clamps and towing.
"""
import calendar
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today, utcnow
from app.core.uch_calc import ZERO, add_months, month_end, money, parking_charge, rupee, inr
from app.db.gis_models import GisFeature
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchLedger
from app.db.uch_place_models import UchParkAction, UchParkLeaseMonth, UchParkPass, UchParkPlace, UchParkRate, UchParkReturn, UchParkTicket
from app.schemas.uch import ActionIn, DecideIn, LeaseMonthIn, ParkPlaceIn, ParkRateIn, PassIn, ReasonIn, ReturnIn, TicketIn, TicketOutIn
from .common import (
    UchContext, audit, balances, charge_once, day_text, get_setting, history, local_now, named, new_doc_no, note, owed, owed_by, tax_for, tell, uch_context, ward_here, ward_number, ward_or_refuse, wards_of, when_text,
)
from .money import load, receipt_dict, take_payment
from .uploads import keep_papers, need_photo, papers_of

router = APIRouter()
PASS_TEXT = {"ASKED": "Waiting for a decision", "TO_PAY": "To be paid", "ACTIVE": "In force", "REFUSED": "Refused", "CANCELLED": "Cancelled"}
PASS_KIND = {"MONTH": "Monthly pass", "YEAR": "Yearly pass", "RESIDENT": "Resident's permit"}
PASS_KIND_TE = {"MONTH": "నెలవారీ పాస్", "YEAR": "వార్షిక పాస్", "RESIDENT": "నివాసి అనుమతి"}
ACTION_TEXT = {"DUE": "To be paid", "PAID": "Paid", "RELEASED": "Given back", "REMOVED": "Removed"}
ACTION_KIND = {"FINE": "Fined", "CLAMP": "Clamped", "TOW": "Towed"}


# ------------------------------------------------------------------------------------------------
# Places
# ------------------------------------------------------------------------------------------------

def _lines(shape: Dict) -> List[List[List[float]]]:
    if shape.get("type") == "LineString":
        return [shape["coordinates"]]
    if shape.get("type") == "MultiLineString":
        return shape["coordinates"]
    return [ring for poly in geo.polygons(shape) for ring in poly[:1]]


def _cross(a, b, c, d) -> Optional[Tuple[float, float]]:
    """Where two segments meet, or None."""
    rx, ry, sx, sy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-18:
        return None
    t, u = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den, ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den
    return (a[0] + t * rx, a[1] + t * ry) if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9 else None


def junctions(roads: List[GisFeature]) -> List[Tuple[float, float, str]]:
    """Points where two different roads meet."""
    out = []
    for i, r in enumerate(roads):
        for q in roads[i + 1:]:
            if (r.name and r.name == q.name) or not geo.bbox_overlaps((r.min_lng, r.min_lat, r.max_lng, r.max_lat), (q.min_lng, q.min_lat, q.max_lng, q.max_lat)):
                continue
            for x in _lines(r.geometry):
                for y in _lines(q.geometry):
                    for a, b in zip(x, x[1:]):
                        for c, d in zip(y, y[1:]):
                            at = _cross(a, b, c, d)
                            if at:
                                out.append((*at, f"{r.name or 'a road'} and {q.name or 'another road'}"))
    return out


def line_or_area(shape: Dict) -> Dict:
    """A road's bays are a line, a lot an outline; anything else is refused."""
    kind, points = shape.get("type"), shape.get("coordinates") or []
    if kind == "LineString" and len(points) >= 2 and all(isinstance(c, (list, tuple)) and len(c) >= 2 and -180 <= c[0] <= 180 and -90 <= c[1] <= 90 for c in points):
        return shape
    if kind in ("Polygon", "MultiPolygon") and geo.valid_polygon(shape):
        return shape
    raise bad_request("Draw it on the map: a line along the road, or an outline.")


def middle(shape: Dict) -> Tuple[float, float]:
    return geo.along(shape["coordinates"], 0.5) if shape["type"] == "LineString" else geo.centroid(shape)


async def _check_spot(db: AsyncSession, tenant_id: str, shape: Dict, metres: float) -> List[str]:
    """Refuses bays near a junction or in a park. Where the city's road map is only a sketch, it says what to check instead."""
    box = geo.line_bbox(shape) or geo.bbox(shape)
    pad = (metres + 20) / geo.M_PER_DEG_LAT * 1.2
    near = (await db.execute(select(GisFeature).where(GisFeature.tenant_id == tenant_id, GisFeature.layer.in_(["ROAD", "LANDUSE"]), GisFeature.min_lng <= box[2] + pad, GisFeature.max_lng >= box[0] - pad,
                                                     GisFeature.min_lat <= box[3] + pad, GisFeature.max_lat >= box[1] - pad))).scalars().all()
    mx, my = middle(shape)
    for f in near:
        if f.layer == "LANDUSE" and f.kind in ("PARK", "GREEN", "OPEN_SPACE") and geo.contains(f.geometry, mx, my):
            raise bad_request(f"This is in {f.name or 'a park'}. Parking cannot be given there.")
    roads = [f for f in near if f.layer == "ROAD"]
    for lng, lat, names in junctions(roads):
        d = geo.line_distance_m(shape, lng, lat) if shape["type"] == "LineString" else geo.distance_to_m(shape, lng, lat)
        if d < metres:
            text = f"It is {round(d)} m from the junction of {names}. Keep bays {round(metres)} m away."
            if any(r.source == "DEMO_APPROX" for r in roads):
                return [f"{text} The road map here is only a sketch, so check it at the place."]
            raise bad_request(text)
    return []


def class_name(rules: Dict, code: str) -> str:
    c = named(rules["classes"], code)
    return c["name"] if c else code


async def rates_now(db: AsyncSession, tenant_id: str, day: Optional[datetime.date] = None) -> Dict[Tuple[str, str], UchParkRate]:
    """(zone, class) -> the price in force."""
    out = {}
    for r in (await db.execute(select(UchParkRate).where(UchParkRate.tenant_id == tenant_id, UchParkRate.effective_from <= (day or today())).order_by(UchParkRate.effective_from, UchParkRate.created_at))).scalars().all():
        out[(r.zone_code, r.vehicle_class)] = r
    return out


async def inside_now(db: AsyncSession, tenant_id: str) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {}
    for place, cls, n in (await db.execute(select(UchParkTicket.place_id, UchParkTicket.vehicle_class, func.count()).where(UchParkTicket.tenant_id == tenant_id, UchParkTicket.state == "IN")
                                           .group_by(UchParkTicket.place_id, UchParkTicket.vehicle_class))).all():
        out.setdefault(place, {})[cls] = n
    return out


def place_dict(p: UchParkPlace, rules: Dict, wards: Dict, inside: Dict[str, int], prices: Dict, public: bool = False) -> Dict:
    zone, kind, times = named(rules["zones"], p.zone_code), named(rules["kinds"], p.kind), Decimal(str(rules.get("roadTimes") or 1)) if p.kind == "ROAD" else Decimal("1")
    bays = [{"code": c["code"], "name": c["name"], "nameTe": c["nameTe"], "bays": p.bays[c["code"]], "inside": inside.get(c["code"], 0), "free": max(p.bays[c["code"]] - inside.get(c["code"], 0), 0),
             "firstHour": rupee(r.first_hour * times) if r else None, "nextHour": rupee(r.next_hour * times) if r else None, "day": rupee(r.day * times) if r else None, "month": r.month if r else None, "year": r.year if r else None,
             "residentMonth": r.resident_month if r else None, "commercial": bool(c.get("commercial"))}
            for c in rules["classes"] if p.bays.get(c["code"]) for r in [prices.get((p.zone_code, c["code"]))]]
    out = {"code": p.code, "name": p.name, "kind": p.kind, "kindText": kind["name"] if kind else p.kind, "kindTextTe": kind.get("nameTe") if kind else None, "zoneCode": p.zone_code, "zoneName": zone["name"] if zone else p.zone_code, "wardId": p.ward_id, "wardNumber": ward_number(wards, p.ward_id),
           "geometry": p.geometry, "latitude": p.latitude, "longitude": p.longitude, "bays": bays, "allBays": sum(p.bays.values()), "insideAll": sum(inside.values()), "opens": p.opens, "closes": p.closes, "residents": p.residents,
           "runBy": p.run_by, "isActive": p.is_active}
    if not public:
        out.update({"roadNo": p.road_no, "contractor": p.contractor, "contractorMobile": p.contractor_mobile, "contractorUsername": p.contractor_username, "leaseNo": p.lease_no, "leaseTo": p.lease_to, "leaseMonth": p.lease_month,
                    "sharePercent": p.share_percent})
    return out


async def _place(db: AsyncSession, tenant_id: str, code: str) -> UchParkPlace:
    p = await db.scalar(select(UchParkPlace).where(UchParkPlace.tenant_id == tenant_id, UchParkPlace.code == (code or "").strip().upper()))
    if p is None:
        raise not_found("This parking place was not found.")
    return p


@router.get("/parking/places")
async def list_places(search: Optional[str] = Query(None), zone: Optional[str] = Query(None), run_by: Optional[str] = Query(None, alias="runBy"), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.view", "portal.use", "parking.contract")
    public = not ctx.can("parking.view")
    stmt = select(UchParkPlace).where(UchParkPlace.tenant_id == ctx.tenant_id)
    if ctx.is_citizen:
        stmt = stmt.where(UchParkPlace.is_active.is_(True))
    elif public:
        stmt = stmt.where(UchParkPlace.contractor_username == ctx.username)
    elif ctx.ward_ids is not None:
        stmt = stmt.where(ctx.in_scope(UchParkPlace.ward_id))
    for column, value in ((UchParkPlace.zone_code, zone), (UchParkPlace.run_by, run_by), (UchParkPlace.kind, kind)):
        if value:
            stmt = stmt.where(column == value.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(*[c.ilike(like) for c in (UchParkPlace.code, UchParkPlace.name, UchParkPlace.road_no, UchParkPlace.contractor)]))
    counts = {k: await db.scalar(select(func.count()).select_from(stmt.where(UchParkPlace.run_by == k).subquery())) for k in ("CITY", "CONTRACTOR")}
    rows, total = await paginate(db, stmt.order_by(UchParkPlace.name), skip, limit)
    rules, wards, inside, prices = await get_setting(db, ctx.tenant_id, "parking"), await wards_of(db, ctx.tenant_id), await inside_now(db, ctx.tenant_id), await rates_now(db, ctx.tenant_id)
    return {**page([place_dict(p, rules, wards, inside.get(p.id, {}), prices, ctx.is_citizen) for p, in rows], total, skip, limit), "counts": counts}


@router.get("/parking/places/{code}")
async def one_place(code: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.view", "portal.use")
    p = await _place(db, ctx.tenant_id, code)
    return place_dict(p, await get_setting(db, ctx.tenant_id, "parking"), await wards_of(db, ctx.tenant_id), (await inside_now(db, ctx.tenant_id)).get(p.id, {}), await rates_now(db, ctx.tenant_id), ctx.is_citizen)


@router.put("/parking/places/{code}")
async def save_place(code: str, p: ParkPlaceIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.manage")
    rules = await get_setting(db, ctx.tenant_id, "parking")
    if named(rules["kinds"], p.kind) is None or named(rules["zones"], p.zone_code) is None or any(named(rules["classes"], c) is None for c in p.bays):
        raise bad_request("Choose the kind of place, the zone and the vehicles from the lists.")
    if not p.clear_of_footpath:
        raise bad_request("Check at the place that no bay is on a footpath, crossing, bus stop or gate, and confirm it.")
    shape = line_or_area(p.geometry)
    if (p.kind == "ROAD") != (shape["type"] == "LineString"):
        raise bad_request("Bays along a road are drawn as a line; a lot, building or ground as an outline.")
    await ward_or_refuse(db, ctx, p.ward_id)
    warnings = await _check_spot(db, ctx.tenant_id, shape, float(rules["junctionM"]))
    row = await db.scalar(select(UchParkPlace).where(UchParkPlace.tenant_id == ctx.tenant_id, UchParkPlace.code == code.upper()).with_for_update())
    new = row is None
    if new:
        row = UchParkPlace(tenant_id=ctx.tenant_id, code=p.code, created_by=ctx.username)
        db.add(row)
    elif p.code != row.code:
        raise bad_request("The code of a place stays the same.")
    for key, value in p.model_dump(exclude={"code", "clear_of_footpath"}).items():
        setattr(row, key, value)
    row.longitude, row.latitude = middle(shape)
    row.bays = {k: n for k, n in p.bays.items() if n}
    audit(db, ctx, "PARKING_PLACE_ADDED" if new else "PARKING_PLACE_CHANGED", "parking place", row.code, None, {**p.model_dump(), "warnings": warnings})
    await db.commit()
    return {"code": row.code, "warnings": warnings, "message": " ".join([f"{row.name} {'added' if new else 'saved'}."] + warnings)}


@router.get("/parking/rates")
async def list_rates(zone: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.view")
    stmt = select(UchParkRate).where(UchParkRate.tenant_id == ctx.tenant_id)
    if zone:
        stmt = stmt.where(UchParkRate.zone_code == zone.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(UchParkRate.vehicle_class.ilike(like), UchParkRate.zone_code.ilike(like), UchParkRate.resolution_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(UchParkRate.zone_code, UchParkRate.vehicle_class, UchParkRate.effective_from.desc()), skip, limit)
    rules, now = await get_setting(db, ctx.tenant_id, "parking"), await rates_now(db, ctx.tenant_id)
    return page([{"id": r.id, "zoneCode": r.zone_code, "zoneName": (named(rules["zones"], r.zone_code) or {"name": r.zone_code})["name"], "vehicleClass": r.vehicle_class, "className": class_name(rules, r.vehicle_class), "firstHour": r.first_hour,
                  "nextHour": r.next_hour, "day": r.day, "month": r.month, "year": r.year, "residentMonth": r.resident_month, "effectiveFrom": r.effective_from, "resolutionNo": r.resolution_no,
                  "state": "NOW" if now.get((r.zone_code, r.vehicle_class)) is r else "COMING" if r.effective_from > today() else "PAST"} for r, in rows], total, skip, limit)


@router.post("/parking/rates", status_code=201)
async def add_rate(p: ParkRateIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.manage")
    rules = await get_setting(db, ctx.tenant_id, "parking")
    if named(rules["zones"], p.zone_code) is None or named(rules["classes"], p.vehicle_class) is None:
        raise bad_request("Choose the zone and the kind of vehicle from the lists.")
    if p.effective_from < today():
        raise bad_request("New prices start today or later.")
    if p.day < p.first_hour or p.month < p.day or p.year < p.month:
        raise bad_request("A day costs at least the first hour, a month at least a day, and a year at least a month.")
    db.add(UchParkRate(tenant_id=ctx.tenant_id, created_by=ctx.username, **p.model_dump()))
    audit(db, ctx, "PARKING_RATE", "parking rate", f"{p.zone_code}/{p.vehicle_class}", None, p.model_dump())
    await db.commit()
    return {"message": f"New prices for {class_name(rules, p.vehicle_class).lower()} start on {day_text(p.effective_from)}."}


# ------------------------------------------------------------------------------------------------
# Tickets
# ------------------------------------------------------------------------------------------------

def _cost(rate: UchParkRate, place: UchParkPlace, rules: Dict, came: datetime.datetime, left: datetime.datetime, full: Decimal) -> Tuple[Decimal, str]:
    amount, words = parking_charge({"first_hour": rate.first_hour, "next_hour": rate.next_hour, "day": rate.day}, came, left, on_road=place.kind == "ROAD", rules=rules)
    return (rupee(amount * full), f"{words}, {full.normalize():f} times as it is nearly full") if full > 1 else (amount, words)


def _full_times(place: UchParkPlace, cls: str, inside: Dict[str, int], rules: Dict) -> Decimal:
    rule, bays = rules.get("fullTimes") or {}, place.bays.get(cls) or 0
    over = int(rule.get("overPercent") or 0)
    return Decimal(str(rule.get("times") or 1)) if over and bays and inside.get(cls, 0) * 100 >= over * bays else Decimal("1")


async def _pass_for(db: AsyncSession, tenant_id: str, place_id: str, vehicle: str, day: datetime.date) -> Optional[UchParkPass]:
    return await db.scalar(select(UchParkPass).where(UchParkPass.tenant_id == tenant_id, UchParkPass.place_id == place_id, UchParkPass.vehicle_no == vehicle, UchParkPass.state == "ACTIVE", UchParkPass.valid_from <= day, UchParkPass.valid_to >= day).limit(1))


def ticket_dict(t: UchParkTicket, p: UchParkPlace, rules: Dict, due: Any = None, now: Optional[datetime.datetime] = None) -> Dict:
    now = now or local_now()
    over = t.state == "IN" and t.paid_until is not None and now > t.paid_until + datetime.timedelta(minutes=int(rules.get("overstayAfterMinutes") or 0))
    return {"ticketNo": t.ticket_no, "placeCode": p.code, "placeName": p.name, "latitude": p.latitude, "longitude": p.longitude, "vehicleNo": t.vehicle_no, "vehicleClass": t.vehicle_class, "className": class_name(rules, t.vehicle_class), "mobile": t.mobile,
            "passNo": t.pass_no, "enteredAt": t.entered_at, "paidUntil": t.paid_until, "leftAt": t.left_at, "working": t.working, "charge": t.charge, "due": due, "state": t.state, "overstayed": over, "takenBy": t.taken_by}


async def _pay(db: AsyncSession, ctx: UchContext, t: UchParkTicket, mode: Optional[str], reference: Optional[str], key: str, amount: Decimal):
    if not mode:
        raise bad_request("Choose how it is paid.")
    if mode in ("UPI", "FASTAG") and not (reference or "").strip():
        raise bad_request("Enter the payment's reference number from the customer's phone or the machine.")
    ref, obj = await load(db, ctx.tenant_id, "TICKET", t.ticket_no)
    return await take_payment(db, ctx, ref, obj, amount=amount, mode=mode, channel="FIELD", key=key, instrument={"no": (reference or "").strip() or None})


@router.post("/parking/price")
async def price(p: TicketIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.attend", "portal.use", "parking.manage")
    place, rules, now = await _place(db, ctx.tenant_id, p.place_code), await get_setting(db, ctx.tenant_id, "parking"), local_now()
    if await _pass_for(db, ctx.tenant_id, place.id, p.vehicle_no, now.date()):
        return {"amount": ZERO, "working": "Has a pass", "until": None}
    rate = (await rates_now(db, ctx.tenant_id)).get((place.zone_code, p.vehicle_class))
    if rate is None or not place.bays.get(p.vehicle_class):
        raise bad_request("This kind of vehicle cannot park here.")
    until = now + datetime.timedelta(hours=p.hours)
    amount, words = _cost(rate, place, rules, now, until, _full_times(place, p.vehicle_class, (await inside_now(db, ctx.tenant_id)).get(place.id, {}), rules))
    return {"amount": amount, "working": words, "until": until}


@router.post("/parking/tickets", status_code=201)
async def ticket(p: TicketIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """An attendant takes the money at once. A motorist who scans the place's code pays online next."""
    ctx.require("parking.attend", "portal.use")
    known = await db.scalar(select(UchParkTicket).where(UchParkTicket.tenant_id == ctx.tenant_id, UchParkTicket.vehicle_no == p.vehicle_no, UchParkTicket.state == "IN").with_for_update())
    place, rules, now = await _place(db, ctx.tenant_id, p.place_code), await get_setting(db, ctx.tenant_id, "parking"), local_now()
    ctx.ensure_scope(place.ward_id)
    if known:
        if known.place_id == place.id and known.taken_by == ctx.username and now - known.entered_at < datetime.timedelta(minutes=2):  # the same tap, sent twice
            return {**ticket_dict(known, place, rules, owed(await balances(db, ctx.tenant_id, "TICKET", known.ticket_no))), "message": f"Ticket {known.ticket_no} is already made."}
        raise conflict(f"{p.vehicle_no} already has ticket {known.ticket_no}. Close it when the vehicle leaves.")
    if place.run_by != "CITY" or not place.is_active:
        raise bad_request("The city does not give tickets here.")
    if not place.opens <= f"{now:%H:%M}" < place.closes:
        raise bad_request(f"It is open from {place.opens} to {place.closes}.")
    if not place.bays.get(p.vehicle_class):
        raise bad_request("This kind of vehicle cannot park here.")
    inside = (await inside_now(db, ctx.tenant_id)).get(place.id, {})
    if inside.get(p.vehicle_class, 0) >= place.bays[p.vehicle_class]:
        raise conflict("Every bay for this kind of vehicle is taken.")
    t = UchParkTicket(tenant_id=ctx.tenant_id, ticket_no=await new_doc_no(db, ctx.tenant_id, "UPT", "ticket"), place_id=place.id, ward_id=place.ward_id, vehicle_no=p.vehicle_no, vehicle_class=p.vehicle_class, mobile=p.mobile,
                      username=ctx.username if ctx.is_citizen else None, entered_at=now, taken_by=ctx.username)
    has = await _pass_for(db, ctx.tenant_id, place.id, p.vehicle_no, now.date())
    receipt = None
    if has:
        t.pass_no, t.working = has.pass_no, PASS_KIND[has.kind]
        db.add(t)
    else:
        rate = (await rates_now(db, ctx.tenant_id)).get((place.zone_code, p.vehicle_class))
        if rate is None:
            raise bad_request("No price is set for this kind of vehicle here. Ask the revenue officer.")
        t.paid_until = now + datetime.timedelta(hours=p.hours)
        t.charge, t.working = _cost(rate, place, rules, now, t.paid_until, _full_times(place, p.vehicle_class, inside, rules))
        db.add(t)
        await db.flush()
        await _charge(db, ctx, t, t.charge, f"Parking at {place.name}, {t.working}")
        if not ctx.is_citizen and t.charge > 0:
            receipt = await _pay(db, ctx, t, p.mode, p.reference, f"PARK:{p.idempotency_key}", t.charge)
    await db.commit()
    due = ZERO if receipt or has else t.charge
    return {**ticket_dict(t, place, rules, due), "receipt": receipt_dict(receipt) if receipt else None, "message": f"Ticket {t.ticket_no}. " + (f"{PASS_KIND[has.kind]} in force." if has else f"{inr(t.charge)} until {when_text(t.paid_until)}.")}


async def _charge(db: AsyncSession, ctx: UchContext, t: UchParkTicket, amount: Decimal, text: str) -> None:
    ref, _ = await load(db, ctx.tenant_id, "TICKET", t.ticket_no)
    net, gst = await tax_for(db, ctx, "PARKING", amount)
    await charge_once(db, ctx, ref, "PARKING", net, gst=gst, text=text[:200])


async def _more_to_pay(db: AsyncSession, ctx: UchContext, t: UchParkTicket, place: UchParkPlace, rules: Dict, now: datetime.datetime) -> Tuple[Decimal, str]:
    """What a late stay costs on top of what was charged on arrival."""
    if t.pass_no or t.paid_until is None or now <= t.paid_until:
        return ZERO, t.working or ""
    rate = (await rates_now(db, ctx.tenant_id, t.entered_at.date())).get((place.zone_code, t.vehicle_class))
    if rate is None:
        return ZERO, t.working or ""
    plain, _ = _cost(rate, place, rules, t.entered_at, t.paid_until, Decimal("1"))
    full = Decimal(str((rules.get("fullTimes") or {}).get("times") or 1)) if t.charge > plain else Decimal("1")  # it came when the place was nearly full
    whole, words = _cost(rate, place, rules, t.entered_at, now, full)
    return max(whole - t.charge, ZERO), words


async def _ticket(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> Tuple[UchParkTicket, UchParkPlace]:
    _, t = await load(db, ctx.tenant_id, "TICKET", no, lock)
    if ctx.is_citizen and t.username != ctx.username:
        raise not_found(f"Parking ticket {no} was not found.")
    ctx.ensure_scope(t.ward_id)
    return t, await db.get(UchParkPlace, t.place_id)


@router.get("/parking/tickets/{no}")
async def one_ticket(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.view", "portal.use")
    t, place = await _ticket(db, ctx, no)
    rules, due = await get_setting(db, ctx.tenant_id, "parking"), max(owed(await balances(db, ctx.tenant_id, "TICKET", t.ticket_no)), ZERO)
    more, words = await _more_to_pay(db, ctx, t, place, rules, local_now()) if t.state == "IN" else (ZERO, "")
    return {**ticket_dict(t, place, rules, due), "moreToPay": more, "toLeave": due + more, "leaveWorking": words}


@router.post("/parking/tickets/{no}/leave")
async def leave(no: str, p: TicketOutIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """The vehicle goes. A stay longer than paid for is paid now."""
    ctx.require("parking.attend", "portal.use")
    t, place = await _ticket(db, ctx, no, lock=True)
    rules, now = await get_setting(db, ctx.tenant_id, "parking"), local_now()
    if t.state != "IN":
        return {**ticket_dict(t, place, rules, ZERO), "message": f"Ticket {t.ticket_no} is already closed."}
    more, words = await _more_to_pay(db, ctx, t, place, rules, now)
    if more > 0:
        await _charge(db, ctx, t, more, f"Stayed longer at {place.name}, {words}")
        t.charge, t.working, t.paid_until = t.charge + more, words, now
    due, receipt = max(owed(await balances(db, ctx.tenant_id, "TICKET", t.ticket_no)), ZERO), None
    if due > 0 and ctx.is_citizen:
        await db.commit()
        return {**ticket_dict(t, place, rules, due), "message": f"Pay {inr(due)} first, then leave."}
    if due > 0:
        receipt = await _pay(db, ctx, t, p.mode, p.reference, f"PARK:{p.idempotency_key}", due)
    t.state, t.left_at = "OUT", now
    await db.commit()
    return {**ticket_dict(t, place, rules, ZERO), "receipt": receipt_dict(receipt) if receipt else None, "message": f"{t.vehicle_no} has left." + (f" {inr(due)} received." if due else "")}


@router.get("/parking/tickets")
async def list_tickets(state: Optional[str] = Query(None), search: Optional[str] = Query(None), place: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                       db: AsyncSession = Depends(get_read_db)):
    """`state`: IN, OVER (long past the time paid for) or OUT."""
    ctx.require("parking.view")
    rules, now = await get_setting(db, ctx.tenant_id, "parking"), local_now()
    base = select(UchParkTicket, UchParkPlace).join(UchParkPlace, UchParkPlace.id == UchParkTicket.place_id).where(UchParkTicket.tenant_id == ctx.tenant_id, ctx.in_scope(UchParkTicket.ward_id))
    if place:
        base = base.where(UchParkPlace.code == place.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchParkTicket.ticket_no, UchParkTicket.vehicle_no, UchParkTicket.mobile, UchParkPlace.name)]))
    late = now - datetime.timedelta(minutes=int(rules.get("overstayAfterMinutes") or 0))
    tests = {"IN": UchParkTicket.state == "IN", "OVER": (UchParkTicket.state == "IN") & (UchParkTicket.paid_until < late), "OUT": UchParkTicket.state == "OUT"}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(UchParkTicket.id).subquery())) for k, t in tests.items()}
    # inside: whose time ends first comes first, those on a pass last. Otherwise the newest first
    order = [UchParkTicket.paid_until.is_(None), UchParkTicket.paid_until] if (state or "").upper() in ("IN", "OVER") else [UchParkTicket.entered_at.desc()]
    order.append(UchParkTicket.ticket_no.desc())
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(*order), skip, limit)
    due = await owed_by(db, ctx.tenant_id, "TICKET", [t.ticket_no for t, _ in rows])
    return {**page([ticket_dict(t, p, rules, due.get(t.ticket_no, ZERO), now) for t, p in rows], total, skip, limit), "counts": counts}


# ------------------------------------------------------------------------------------------------
# Passes and residents' permits
# ------------------------------------------------------------------------------------------------

def months_on(first: datetime.date, months: int) -> datetime.date:
    """The last day of a pass that starts on `first`: the day before the same date, `months` later."""
    then = add_months(first.replace(day=1), months)
    return then.replace(day=min(first.day, calendar.monthrange(then.year, then.month)[1])) - datetime.timedelta(days=1)


def pass_dict(x: UchParkPass, p: UchParkPlace, rules: Dict, wards: Dict, due: Any = None) -> Dict:
    ended = x.state == "ACTIVE" and x.valid_to < today()
    return {"passNo": x.pass_no, "kind": x.kind, "kindText": PASS_KIND[x.kind], "kindTextTe": PASS_KIND_TE[x.kind], "placeCode": p.code, "placeName": p.name, "latitude": p.latitude, "longitude": p.longitude, "wardNumber": ward_number(wards, x.ward_id), "vehicleNo": x.vehicle_no,
            "className": class_name(rules, x.vehicle_class), "holder": x.holder, "mobile": x.mobile, "upin": x.upin, "validFrom": x.valid_from, "validTo": x.valid_to, "amount": x.amount, "gst": x.gst, "total": x.amount + x.gst, "due": due,
            "state": x.state, "stateText": "Ended" if ended else PASS_TEXT[x.state], "note": x.note, "decidedBy": x.decided_by, "createdAt": x.created_at}


@router.post("/parking/passes", status_code=201)
async def ask_pass(p: PassIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.manage", "payment.collect", "portal.use")
    place, rules = await _place(db, ctx.tenant_id, p.place_code), await get_setting(db, ctx.tenant_id, "parking")
    cls, rate = named(rules["classes"], p.vehicle_class), (await rates_now(db, ctx.tenant_id, p.valid_from)).get((place.zone_code, p.vehicle_class))
    if place.run_by != "CITY" or not place.is_active or cls is None or not place.bays.get(p.vehicle_class) or rate is None:
        raise bad_request("The city gives no pass here for this kind of vehicle.")
    if not today() <= p.valid_from <= today() + datetime.timedelta(days=60):
        raise bad_request("Choose a first day within the next 60 days.")
    months = 12 if p.kind == "YEAR" else p.months
    valid_to = months_on(p.valid_from, months)
    if await db.scalar(select(UchParkPass.id).where(UchParkPass.tenant_id == ctx.tenant_id, UchParkPass.vehicle_no == p.vehicle_no, UchParkPass.place_id == place.id, UchParkPass.state.in_(["ASKED", "TO_PAY", "ACTIVE"]),
                                                    UchParkPass.valid_from <= valid_to, UchParkPass.valid_to >= p.valid_from).limit(1)):
        raise conflict(f"{p.vehicle_no} already has a pass here for these dates.")
    if p.kind == "RESIDENT":
        if not place.residents:
            raise bad_request("Residents' permits are not given here.")
        if cls.get("commercial"):
            raise bad_request("A resident's permit is for a private vehicle.")
        home = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.upin == p.upin.strip().upper()))
        if home is None or home.ward_id != place.ward_id:
            raise bad_request("This property number is not in the ward of this parking place.")
        have = await db.scalar(select(func.count()).select_from(UchParkPass).where(UchParkPass.tenant_id == ctx.tenant_id, UchParkPass.kind == "RESIDENT", UchParkPass.upin == home.upin, UchParkPass.state.in_(["ASKED", "TO_PAY", "ACTIVE"]),
                                                                                    UchParkPass.valid_to >= p.valid_from)) or 0
        if have >= int(rules["residentLimit"]):
            raise bad_request(f"This home already has {have} permits, the most the city gives.")
        if not p.files:
            raise bad_request("Attach the vehicle's registration certificate.")
    amount = {"MONTH": rate.month * months, "YEAR": rate.year, "RESIDENT": rate.resident_month * months}[p.kind]
    net, gst = await tax_for(db, ctx, "PARKING", amount)
    x = UchParkPass(tenant_id=ctx.tenant_id, pass_no=await new_doc_no(db, ctx.tenant_id, "UPP", "pass"), kind=p.kind, place_id=place.id, ward_id=place.ward_id, vehicle_no=p.vehicle_no, vehicle_class=p.vehicle_class, holder=p.holder,
                    mobile=p.mobile, username=ctx.username if ctx.is_citizen else None, upin=p.upin.strip().upper() if p.kind == "RESIDENT" else None, valid_from=p.valid_from, valid_to=valid_to, amount=net, gst=gst,
                    state="ASKED" if p.kind == "RESIDENT" else "TO_PAY", created_by=ctx.username)
    db.add(x)
    keep_papers(db, ctx, "PASS", x.pass_no, p.files, "PAPER", "Paper sent with the request")
    note(db, ctx, "PASS", x.pass_no, f"{PASS_KIND[p.kind]} asked for {p.vehicle_no} at {place.name}")
    await db.flush()
    if x.state == "TO_PAY":
        await _pass_due(db, ctx, x, place)
    audit(db, ctx, "PARKING_PASS_ASKED", "parking pass", x.pass_no, None, p.model_dump())
    await db.commit()
    return {"passNo": x.pass_no, "total": net + gst, "message": f"Permit {x.pass_no} asked for. You will hear soon." if p.kind == "RESIDENT" else f"Pass {x.pass_no} made. Pay {inr(net + gst)} to start it."}


async def _pass_due(db: AsyncSession, ctx: UchContext, x: UchParkPass, place: UchParkPlace) -> None:
    ref, _ = await load(db, ctx.tenant_id, "PASS", x.pass_no)
    await charge_once(db, ctx, ref, "PARKING", x.amount, gst=x.gst, text=f"{PASS_KIND[x.kind]}, {place.name}")
    x.state = "TO_PAY" if x.amount + x.gst > 0 else "ACTIVE"


@router.get("/parking/passes")
async def list_passes(state: Optional[str] = Query(None), search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                      db: AsyncSession = Depends(get_read_db)):
    """`state`: ASKED, TO_PAY, ACTIVE or ENDED (over, refused or cancelled)."""
    ctx.require("parking.view")
    base = select(UchParkPass, UchParkPlace).join(UchParkPlace, UchParkPlace.id == UchParkPass.place_id).where(UchParkPass.tenant_id == ctx.tenant_id, ctx.in_scope(UchParkPass.ward_id))
    if kind:
        base = base.where(UchParkPass.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchParkPass.pass_no, UchParkPass.vehicle_no, UchParkPass.holder, UchParkPass.mobile, UchParkPass.upin, UchParkPlace.name)]))
    live = (UchParkPass.state == "ACTIVE") & (UchParkPass.valid_to >= today())
    tests = {"ASKED": UchParkPass.state == "ASKED", "TO_PAY": UchParkPass.state == "TO_PAY", "ACTIVE": live, "ENDED": UchParkPass.state.in_(["REFUSED", "CANCELLED"]) | ((UchParkPass.state == "ACTIVE") & (UchParkPass.valid_to < today()))}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(UchParkPass.id).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchParkPass.created_at.desc(), UchParkPass.pass_no.desc()), skip, limit)
    rules, wards, due = await get_setting(db, ctx.tenant_id, "parking"), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "PASS", [x.pass_no for x, _ in rows])
    return {**page([pass_dict(x, p, rules, wards, due.get(x.pass_no, ZERO)) for x, p in rows], total, skip, limit), "counts": counts}


@router.get("/parking/passes/{no}")
async def one_pass(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.view", "portal.use")
    ref, x = await load(db, ctx.tenant_id, "PASS", no)
    if ctx.is_citizen and x.username != ctx.username:
        raise not_found("This pass was not found.")
    return {**pass_dict(x, await db.get(UchParkPlace, x.place_id), await get_setting(db, ctx.tenant_id, "parking"), await wards_of(db, ctx.tenant_id), max(owed(await balances(db, ctx.tenant_id, "PASS", x.pass_no)), ZERO)),
            "papers": await papers_of(db, ctx.tenant_id, "PASS", x.pass_no), "history": await history(db, ctx.tenant_id, "PASS", x.pass_no, ctx.is_citizen)}


@router.post("/parking/passes/{no}/decide")
async def decide_pass(no: str, p: DecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.manage")
    ref, x = await load(db, ctx.tenant_id, "PASS", no, lock=True)
    if x.state != "ASKED":
        raise bad_request("This is already decided.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    place = await db.get(UchParkPlace, x.place_id)
    x.decided_by, x.note, total = ctx.username, p.note, x.amount + x.gst
    if p.approve:
        await _pass_due(db, ctx, x, place)
        en, te = f"Your resident's permit {no} for {x.vehicle_no} is agreed." + (f" Pay Rs {total} to start it." if total else ""), f"{x.vehicle_no} నివాసి పార్కింగ్ అనుమతి {no} మంజూరైంది." + (f" రూ. {total} చెల్లించండి." if total else "")
    else:
        x.state = "REFUSED"
        en, te = f"The resident's permit {no} is not given: {p.note}", f"నివాసి పార్కింగ్ అనుమతి {no} మంజూరు కాలేదు: {p.note}"
    note(db, ctx, "PASS", no, "Agreed" if p.approve else f"Refused: {p.note}")
    await tell(db, ctx.tenant_id, x.mobile, "PASS_DECIDED", en, te, ref=("PASS", no), once=f"pass:{no}")
    audit(db, ctx, f"PARKING_PASS_{'AGREED' if p.approve else 'REFUSED'}", "parking pass", no, None, {"note": p.note})
    await db.commit()
    return {"message": "Permit agreed." if p.approve else "Permit refused."}


@router.post("/parking/passes/{no}/cancel")
async def cancel_pass(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """Before it starts it is paid back in full; after that it only stops."""
    from .spaces import call_off
    ctx.require("parking.manage", "portal.use")
    ref, x = await load(db, ctx.tenant_id, "PASS", no, lock=True)
    if ctx.is_citizen and x.username != ctx.username:
        raise not_found("This pass was not found.")
    if x.state not in ("ASKED", "TO_PAY", "ACTIVE"):
        raise bad_request("This pass is already over.")
    back = await call_off(db, ctx, ref, 100, "Pass cancelled") if x.state == "TO_PAY" or x.valid_from > today() else ZERO
    x.state, x.note = "CANCELLED", p.reason
    note(db, ctx, "PASS", no, f"Cancelled: {p.reason}")
    audit(db, ctx, "PARKING_PASS_CANCELLED", "parking pass", no, None, {"reason": p.reason, "refund": back})
    await db.commit()
    return {"message": "Pass cancelled." + (f" {inr(back)} will be paid back." if back else "")}


# ------------------------------------------------------------------------------------------------
# Fines, clamps and towing
# ------------------------------------------------------------------------------------------------

def action_dict(a: UchParkAction, rules: Dict, wards: Dict, due: Any = None) -> Dict:
    return {"actionNo": a.action_no, "kind": a.kind, "kindText": ACTION_KIND[a.kind], "reasonCode": a.reason_code, "reason": a.reason, "vehicleNo": a.vehicle_no, "className": class_name(rules, a.vehicle_class), "mobile": a.mobile, "ticketNo": a.ticket_no,
            "wardNumber": ward_number(wards, a.ward_id), "place": a.place, "latitude": a.latitude, "longitude": a.longitude, "photoRef": a.photo_ref, "amount": a.amount, "due": due, "policeRef": a.police_ref, "keptAt": a.kept_at, "state": a.state,
            "stateText": ACTION_TEXT[a.state], "canRelease": a.kind != "FINE" and a.state in ("PAID", "REMOVED"), "doneBy": a.done_by, "doneAt": a.done_at, "releasedBy": a.released_by, "releasedAt": a.released_at}


@router.post("/parking/actions", status_code=201)
async def act(p: ActionIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.enforce")
    rules = await get_setting(db, ctx.tenant_id, "parking")
    why = named(rules["fines"], p.reason_code)
    if why is None or named(rules["classes"], p.vehicle_class) is None:
        raise bad_request("Choose the reason and the kind of vehicle from the lists.")
    need_photo(ctx.tenant_id, p.photo_ref, "Take a photo that shows the vehicle and its number plate.")
    place = await _place(db, ctx.tenant_id, p.place_code) if p.place_code else None
    if p.reason_code == "OVERSTAY":
        t = await db.scalar(select(UchParkTicket).where(UchParkTicket.tenant_id == ctx.tenant_id, UchParkTicket.ticket_no == (p.ticket_no or ""))) or await db.scalar(
            select(UchParkTicket).where(UchParkTicket.tenant_id == ctx.tenant_id, UchParkTicket.vehicle_no == p.vehicle_no, UchParkTicket.state == "IN"))
        late = datetime.timedelta(minutes=int(rules["overstayAfterMinutes"]))
        if t is None or t.vehicle_no != p.vehicle_no or t.state != "IN" or t.paid_until is None or local_now() <= t.paid_until + late:
            raise bad_request("This vehicle has not stayed past its time on a ticket.")
        p.ticket_no, place = t.ticket_no, place or await db.get(UchParkPlace, t.place_id)
    if await db.scalar(select(UchParkAction.id).where(UchParkAction.tenant_id == ctx.tenant_id, UchParkAction.vehicle_no == p.vehicle_no, UchParkAction.kind == p.kind, UchParkAction.state == "DUE", UchParkAction.done_at >= utcnow() - datetime.timedelta(hours=12))):
        raise conflict(f"{p.vehicle_no} was already {ACTION_KIND[p.kind].lower()} today and has not paid.")
    ward_id = place.ward_id if place else await ward_here(db, ctx.tenant_id, p.latitude, p.longitude)
    ctx.ensure_scope(ward_id)
    extra = {"CLAMP": rules["clampCharge"], "TOW": rules["towCharge"]}.get(p.kind, {})
    amount = money(why["amount"]) + money(extra.get(p.vehicle_class, extra.get("default", 0)))
    a = UchParkAction(tenant_id=ctx.tenant_id, action_no=await new_doc_no(db, ctx.tenant_id, "UPA", "action"), kind=p.kind, reason_code=p.reason_code, reason=why["name"], vehicle_no=p.vehicle_no, vehicle_class=p.vehicle_class, mobile=p.mobile,
                      place_id=place.id if place else None, ticket_no=p.ticket_no, ward_id=ward_id, place=p.place, latitude=p.latitude, longitude=p.longitude, photo_ref=p.photo_ref, amount=amount, police_ref=p.police_ref, kept_at=p.kept_at,
                      done_by=ctx.username)
    db.add(a)
    await db.flush()
    ref, _ = await load(db, ctx.tenant_id, "ACTION", a.action_no)
    await charge_once(db, ctx, ref, "PARKING_FINE", amount, text=f"{ACTION_KIND[p.kind]}: {why['name']}", txn="PENALTY")
    note(db, ctx, "ACTION", a.action_no, f"{ACTION_KIND[p.kind]} at {p.place}: {why['name'].lower()}. {inr(amount)} to pay")
    kept = f" It is kept at {p.kept_at}." if p.kind == "TOW" else ""
    mobile = p.mobile or await _mobile_of(db, ctx.tenant_id, p.vehicle_no)
    await tell(db, ctx.tenant_id, mobile, "PARKING_ACTION", f"{p.vehicle_no} was {ACTION_KIND[p.kind].lower()} at {p.place}: {why['name'].lower()}. Pay Rs {amount}, number {a.action_no}.{kept}",
               f"{p.vehicle_no} పై {p.place} వద్ద పార్కింగ్ చర్య తీసుకోబడింది. రూ. {amount} చెల్లించండి. సంఖ్య {a.action_no}.", ref=("ACTION", a.action_no), once=f"action:{a.action_no}")
    audit(db, ctx, f"PARKING_{p.kind}", "parking action", a.action_no, None, p.model_dump())
    await db.commit()
    return {"actionNo": a.action_no, "amount": amount, "message": f"{p.vehicle_no} {ACTION_KIND[p.kind].lower()}. {inr(amount)} to pay, number {a.action_no}."}


async def _mobile_of(db: AsyncSession, tenant_id: str, vehicle: str) -> Optional[str]:
    """The mobile given with this vehicle's last ticket or pass."""
    return await db.scalar(select(UchParkPass.mobile).where(UchParkPass.tenant_id == tenant_id, UchParkPass.vehicle_no == vehicle).order_by(UchParkPass.created_at.desc()).limit(1)) or await db.scalar(
        select(UchParkTicket.mobile).where(UchParkTicket.tenant_id == tenant_id, UchParkTicket.vehicle_no == vehicle, UchParkTicket.mobile.isnot(None)).order_by(UchParkTicket.entered_at.desc()).limit(1))


@router.get("/parking/actions")
async def list_actions(state: Optional[str] = Query(None), search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                       db: AsyncSession = Depends(get_read_db)):
    """`state`: DUE, RELEASE (paid, still clamped or kept) or DONE."""
    ctx.require("parking.view", "parking.enforce")
    base = select(UchParkAction).where(UchParkAction.tenant_id == ctx.tenant_id, ctx.in_scope(UchParkAction.ward_id))
    if kind:
        base = base.where(UchParkAction.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchParkAction.action_no, UchParkAction.vehicle_no, UchParkAction.place, UchParkAction.mobile, UchParkAction.police_ref)]))
    held = (UchParkAction.kind != "FINE") & UchParkAction.state.in_(["PAID", "REMOVED"])
    tests = {"DUE": UchParkAction.state == "DUE", "RELEASE": held, "DONE": (UchParkAction.state != "DUE") & ~held}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchParkAction.done_at.desc(), UchParkAction.action_no.desc()), skip, limit)
    rules, wards, due = await get_setting(db, ctx.tenant_id, "parking"), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "ACTION", [a.action_no for a, in rows])
    return {**page([action_dict(a, rules, wards, due.get(a.action_no, ZERO)) for a, in rows], total, skip, limit), "counts": counts}


@router.post("/parking/actions/{no}/release")
async def release(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.enforce")
    _, a = await load(db, ctx.tenant_id, "ACTION", no, lock=True)
    ctx.ensure_scope(a.ward_id)
    if a.kind == "FINE" or a.state not in ("PAID", "REMOVED"):
        raise bad_request("It has to be paid for first." if a.state == "DUE" else "There is nothing to give back.")
    a.state, a.released_by, a.released_at = "RELEASED", ctx.username, utcnow()
    note(db, ctx, "ACTION", no, "Clamp taken off" if a.kind == "CLAMP" else "Vehicle given back")
    audit(db, ctx, "PARKING_RELEASED", "parking action", no, None, None)
    await db.commit()
    return {"message": f"{a.vehicle_no} given back."}


# ------------------------------------------------------------------------------------------------
# Contractors: returns every day, the lease every month
# ------------------------------------------------------------------------------------------------

async def _lot(db: AsyncSession, ctx: UchContext, code: str) -> UchParkPlace:
    p = await _place(db, ctx.tenant_id, code)
    if not ctx.can("parking.manage") and p.contractor_username != ctx.username:
        raise not_found("This parking place was not found.")
    if p.run_by != "CONTRACTOR":
        raise bad_request("The city runs this place itself.")
    return p


@router.post("/parking/returns", status_code=201)
async def send_return(p: ReturnIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.contract", "parking.manage")
    lot = await _lot(db, ctx, p.place_code)
    if p.return_date > local_now().date():
        raise bad_request("This day has not come yet.")
    if p.vehicles == 0 and p.amount > 0:
        raise bad_request("Give how many vehicles paid this.")
    if await db.scalar(select(UchParkLeaseMonth.id).where(UchParkLeaseMonth.place_id == lot.id, UchParkLeaseMonth.month == f"{p.return_date:%Y-%m}")):
        raise conflict("This month is already closed.")
    r = await db.scalar(select(UchParkReturn).where(UchParkReturn.place_id == lot.id, UchParkReturn.return_date == p.return_date).with_for_update())
    old = {"vehicles": r.vehicles, "amount": r.amount} if r else None
    if r is None:
        r = UchParkReturn(tenant_id=ctx.tenant_id, place_id=lot.id, return_date=p.return_date)
        db.add(r)
    r.vehicles, r.amount, r.sent_by, r.sent_at = p.vehicles, p.amount, ctx.username, utcnow()
    audit(db, ctx, "PARKING_RETURN", "parking place", lot.code, old, p.model_dump())
    await db.commit()
    return {"message": f"Return for {day_text(p.return_date)} {'corrected' if old else 'sent'}: {p.vehicles} vehicles, {inr(p.amount)}."}


@router.get("/parking/returns")
async def list_returns(place: Optional[str] = Query(None), month: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                       db: AsyncSession = Depends(get_read_db)):
    ctx.require("parking.contract", "parking.view")
    stmt = select(UchParkReturn, UchParkPlace).join(UchParkPlace, UchParkPlace.id == UchParkReturn.place_id).where(UchParkReturn.tenant_id == ctx.tenant_id)
    if not ctx.can("parking.view"):
        stmt = stmt.where(UchParkPlace.contractor_username == ctx.username)
    if place:
        stmt = stmt.where(UchParkPlace.code == place.upper())
    if month:
        first = _month(month)
        stmt = stmt.where(UchParkReturn.return_date >= first, UchParkReturn.return_date <= month_end(first))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(UchParkPlace.name.ilike(like), UchParkPlace.code.ilike(like), UchParkPlace.contractor.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(UchParkReturn.return_date.desc(), UchParkPlace.name), skip, limit)
    return page([{"id": r.id, "placeCode": p.code, "placeName": p.name, "contractor": p.contractor, "returnDate": r.return_date, "vehicles": r.vehicles, "amount": r.amount, "sentBy": r.sent_by, "sentAt": r.sent_at} for r, p in rows], total, skip, limit)


def _month(text: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(f"{text}-01")
    except ValueError:
        raise bad_request("Give the month as 2026-12.")


async def _month_sum(db: AsyncSession, ctx: UchContext, lot: UchParkPlace, first: datetime.date) -> Dict[str, Any]:
    """A month's returns against the lease: the rent, or the city's share of the takings, whichever is more when the lease has both."""
    last = min(month_end(first), lot.lease_to or month_end(first))
    begin = max(first, (lot.created_at + datetime.timedelta(hours=5, minutes=30)).date())
    days, vehicles, collected = (await db.execute(select(func.count(), func.sum(UchParkReturn.vehicles), func.sum(UchParkReturn.amount)).where(UchParkReturn.place_id == lot.id, UchParkReturn.return_date >= first, UchParkReturn.return_date <= last))).one()
    open_days = max((last - min(begin, last)).days + 1, days or 0)
    collected, share = money(collected or 0), money((collected or 0) * lot.share_percent / 100)
    due = max(money(lot.lease_month), share)
    net, gst = await tax_for(db, ctx, "LEASE", due)
    return {"placeCode": lot.code, "placeName": lot.name, "contractor": lot.contractor, "month": f"{first:%Y-%m}", "monthText": f"{first:%B %Y}", "daysOpen": open_days, "daysReported": days or 0, "missingDays": open_days - (days or 0), "vehicles": int(vehicles or 0),
            "collected": collected, "rent": lot.lease_month, "sharePercent": lot.share_percent, "share": share, "owed": net, "gst": gst, "total": net + gst}


@router.get("/parking/lease-months")
async def lease_months(month: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """The months closed so far, and with `month` each lot of that month still to be closed."""
    ctx.require("parking.view", "parking.contract")
    lots = select(UchParkPlace).where(UchParkPlace.tenant_id == ctx.tenant_id, UchParkPlace.run_by == "CONTRACTOR")
    if not ctx.can("parking.view"):
        lots = lots.where(UchParkPlace.contractor_username == ctx.username)
    if search and search.strip():
        like = f"%{search.strip()}%"
        lots = lots.where(or_(UchParkPlace.name.ilike(like), UchParkPlace.code.ilike(like), UchParkPlace.contractor.ilike(like)))
    places = {p.id: p for p in (await db.execute(lots.order_by(UchParkPlace.name))).scalars().all()}
    rows, total = await paginate(db, select(UchParkLeaseMonth).where(UchParkLeaseMonth.place_id.in_(list(places) or [""])).order_by(UchParkLeaseMonth.month.desc(), UchParkLeaseMonth.lease_bill_no), skip, limit)
    due = await owed_by(db, ctx.tenant_id, "LEASE", [m.lease_bill_no for m, in rows])
    items = [{"leaseBillNo": m.lease_bill_no, "placeCode": places[m.place_id].code, "placeName": places[m.place_id].name, "contractor": places[m.place_id].contractor, "month": m.month, "daysReported": m.days_reported, "daysOpen": m.days_open,
              "vehicles": m.vehicles, "collected": m.collected, "owed": m.owed, "gst": m.gst, "total": m.owed + m.gst, "due": max(due.get(m.lease_bill_no, ZERO), ZERO), "dueDate": m.due_date, "late": due.get(m.lease_bill_no, ZERO) > 0 and m.due_date < today(),
              "closedBy": m.closed_by, "closedAt": m.closed_at} for m, in rows]
    to_close = []
    if month:
        done = {m for m in (await db.execute(select(UchParkLeaseMonth.place_id).where(UchParkLeaseMonth.month == month))).scalars().all()}
        to_close = [await _month_sum(db, ctx, p, _month(month)) for p in places.values() if p.id not in done and p.is_active]
    return {**page(items, total, skip, limit), "toClose": to_close}


@router.post("/parking/lease-months", status_code=201)
async def close_month(p: LeaseMonthIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("parking.manage")
    lot, first = await _lot(db, ctx, p.place_code), _month(p.month)
    if month_end(first) >= local_now().date():
        raise bad_request("A month is closed once it is over.")
    if await db.scalar(select(UchParkLeaseMonth.id).where(UchParkLeaseMonth.place_id == lot.id, UchParkLeaseMonth.month == p.month)):
        raise conflict("This month is already closed.")
    x = await _month_sum(db, ctx, lot, first)
    if x["missingDays"] and lot.share_percent:
        raise bad_request(f"{x['missingDays']} {'day has' if x['missingDays'] == 1 else 'days have'} no return. The city's share cannot be worked out until the contractor sends them.")
    due_date = today() + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "parking"))["leaseDueDays"]))
    m = UchParkLeaseMonth(tenant_id=ctx.tenant_id, lease_bill_no=await new_doc_no(db, ctx.tenant_id, "UPL", "lease"), place_id=lot.id, ward_id=lot.ward_id, month=p.month, days_reported=x["daysReported"], days_open=x["daysOpen"], vehicles=x["vehicles"],
                          collected=x["collected"], owed=x["owed"], gst=x["gst"], due_date=due_date, closed_by=ctx.username)
    db.add(m)
    await db.flush()
    ref, _ = await load(db, ctx.tenant_id, "LEASE", m.lease_bill_no)
    await charge_once(db, ctx, ref, "PARKING_LEASE", m.owed, gst=m.gst, text=f"{lot.name}, {x['monthText']}, lease {lot.lease_no}")
    note(db, ctx, "LEASE", m.lease_bill_no, f"{x['monthText']} closed: {inr(x['collected'])} reported, {inr(x['total'])} owed to the city")
    await tell(db, ctx.tenant_id, lot.contractor_mobile, "LEASE_BILL", f"{lot.name}, {x['monthText']}: Rs {x['total']} is to be paid to the city by {day_text(due_date)}. Bill {m.lease_bill_no}.",
               f"{lot.name}: రూ. {x['total']} ను {day_text(due_date)} లోగా చెల్లించాలి. బిల్లు {m.lease_bill_no}.", ref=("LEASE", m.lease_bill_no), once=f"lease:{m.lease_bill_no}")
    audit(db, ctx, "LEASE_MONTH_CLOSED", "parking place", lot.code, None, x)
    await db.commit()
    return {"leaseBillNo": m.lease_bill_no, "message": f"{x['monthText']} closed for {lot.name}. {inr(x['total'])} is owed to the city by {day_text(due_date)}."}


async def parking_sums(db: AsyncSession, tenant_id: str, first: datetime.date) -> Dict[str, Any]:
    """Occupancy now and money this month, for the home page and the report."""
    places = (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == tenant_id, UchParkPlace.is_active.is_(True)))).scalars().all()
    inside = await inside_now(db, tenant_id)
    bays, taken = sum(sum(p.bays.values()) for p in places if p.run_by == "CITY"), sum(sum(inside.get(p.id, {}).values()) for p in places if p.run_by == "CITY")
    taken_in = await db.scalar(select(func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.txn_type == "PAYMENT", UchLedger.entry_date >= first, UchLedger.ref_type.in_(["TICKET", "PASS", "ACTION", "LEASE"])))
    return {"places": len(places), "bays": bays, "taken": taken, "percent": round(taken * 100 / bays) if bays else 0, "received": -money(taken_in or 0)}
