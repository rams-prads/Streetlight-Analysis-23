"""
Public use of roads (SRS UCH-FR-019): processions, pandals, rallies, weddings, feasts and shoots. One application carries the route or site, is checked for
clashes, goes to the police, traffic and fire departments, and once agreed and paid becomes a permit that asks other departments for the work it needs.
A committee that does the same every year gets a permit for some years after its site is checked.
"""
import datetime
import json
import math
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.uch_calc import ZERO, document_code, event_fee, rupee, inr
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlVendZone, TrlZoneShape
from app.db.uch_place_models import UchCommittee, UchOrder, UchParkPlace, UchRoadEvent
from app.db.water_service_models import WaterRoadCut
from app.schemas.uch import CommitteeDecideIn, CommitteeIn, DoneIn, EventAsk, EventDecideIn, EventIn, InspectIn, NocIn, ReasonIn
from .common import (
    Ref, UchContext, audit, balances, charge_once, day_text, get_setting, history, local_now, named, new_doc_no, note, owed, owed_by, tax_for, tell, uch_context, ward_number, ward_or_refuse, wards_of, span_text, when_text,
)
from .money import hold_deposit, load
from .parking import line_or_area, months_on
from .spaces import bookings_near, call_off, drop_work, refund_percent, settle_deposit, settled_text
from .uploads import keep_papers, papers_of

router = APIRouter()
EVENT_TEXT = {"ASKED": "Waiting for a decision", "AGREED": "To be paid", "PERMITTED": "Permitted", "REFUSED": "Refused", "CANCELLED": "Cancelled", "CLOSED": "Finished"}
COMMITTEE_TEXT = {"ASKED": "Site to be checked", "GIVEN": "In force", "REFUSED": "Refused", "ENDED": "Ended"}
NOC_TEXT = {"WAITING": "Waiting", "GIVEN": "Given", "REFUSED": "Refused"}
NEAR_M = 60  # closer than this, two uses of the road get in each other's way


# ------------------------------------------------------------------------------------------------
# Shapes
# ------------------------------------------------------------------------------------------------

def route_or_site(shape: Dict, route: bool) -> Dict:
    if not route and shape.get("type") == "Point":
        c = shape.get("coordinates") or []
        if len(c) >= 2 and all(isinstance(v, (int, float)) for v in c[:2]) and -180 <= c[0] <= 180 and -90 <= c[1] <= 90:
            return {"type": "Point", "coordinates": [c[0], c[1]]}
    shape = line_or_area(shape)
    if route != (shape["type"] == "LineString"):
        raise bad_request("Draw the route on the map, from start to end." if route else "Mark the site on the map.")
    return shape


def length_of(shape: Dict) -> int:
    pts = shape["coordinates"] if shape["type"] == "LineString" else []
    return round(sum(geo.distance_m((a[0], a[1]), (b[0], b[1])) for a, b in zip(pts, pts[1:])))


def spots(shape: Dict, every_m: float = 25) -> List[Tuple[float, float]]:
    """Points along a line or an outline, close enough together to measure from."""
    if shape["type"] == "Point":
        return [(shape["coordinates"][0], shape["coordinates"][1])]
    lines = [shape["coordinates"]] if shape["type"] == "LineString" else shape["coordinates"] if shape["type"] == "MultiLineString" else [ring for poly in geo.polygons(shape) for ring in poly[:1]]
    out = []
    for line in lines:
        for a, b in zip(line, line[1:]):
            steps = max(1, math.ceil(geo.distance_m((a[0], a[1]), (b[0], b[1])) / every_m))
            out += [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps) for i in range(steps)]
        out.append((line[-1][0], line[-1][1]))
    return out


def gap_m(a: Dict, b: Dict) -> float:
    """Metres between two shapes, to within a few metres."""
    def to(shape: Dict, x: float, y: float) -> float:
        if shape["type"] == "Point":
            return geo.distance_m((x, y), (shape["coordinates"][0], shape["coordinates"][1]))
        return geo.line_distance_m(shape, x, y) if "Line" in shape["type"] else geo.distance_to_m(shape, x, y)
    return min([to(b, x, y) for x, y in spots(a)] + [to(a, x, y) for x, y in spots(b)])


def pin(shape: Dict) -> Tuple[float, float]:
    """(lat, lng) for a marker."""
    at = shape["coordinates"] if shape["type"] == "Point" else geo.along(shape["coordinates"], 0.5) if shape["type"] == "LineString" else geo.centroid(shape)
    return at[1], at[0]


# ------------------------------------------------------------------------------------------------
# Clashes, and what it costs
# ------------------------------------------------------------------------------------------------

async def find_clashes(db: AsyncSession, tenant_id: str, shape: Dict, begin: datetime.datetime, end: datetime.datetime, but: Optional[str] = None, public: bool = False) -> List[Dict]:
    """
    What else is on or near the route or site then: other permits, bookings, road cuts for pipes, no-vending zones and parking bays. The `serious` ones need
    the officer to say why the permit is given all the same.
    """
    out: List[Dict] = []

    def add(kind: str, text: str, number: Optional[str], serious: bool, at: Tuple[float, float], hidden: Optional[str] = None) -> None:
        out.append({"kind": kind, "text": hidden if public and hidden else text, "number": None if public else number, "serious": serious, "latitude": at[0], "longitude": at[1]})

    for e in (await db.execute(select(UchRoadEvent).where(UchRoadEvent.tenant_id == tenant_id, UchRoadEvent.state.in_(["ASKED", "AGREED", "PERMITTED"]), UchRoadEvent.starts_at < end, UchRoadEvent.ends_at > begin))).scalars().all():
        if e.id != but and gap_m(shape, e.geometry) <= NEAR_M:
            sure = e.state != "ASKED"
            add("EVENT", f"{e.title}, {span_text(e.starts_at, e.ends_at)}{'' if sure else ', not decided yet'}", e.event_no, sure, pin(e.geometry), f"Another event has {'a permit' if sure else 'asked'} for this road, {span_text(e.starts_at, e.ends_at)}")
    for b, s, a in await bookings_near(db, tenant_id, begin, end):
        here = {"type": "Point", "coordinates": [s.longitude, s.latitude]}
        if gap_m(shape, here) <= NEAR_M * 2:
            add("BOOKING", f"{s.name} is booked for {b.title}, {when_text(a)}, {b.guests} people", b.booking_no, b.guests >= 200, (s.latitude, s.longitude), f"{s.name} is booked, {when_text(a)}")
    for c in (await db.execute(select(WaterRoadCut).where(WaterRoadCut.tenant_id == tenant_id, WaterRoadCut.latitude.isnot(None), or_(WaterRoadCut.state == "CUT", (WaterRoadCut.state == "GRANTED") & (WaterRoadCut.valid_until >= begin.date()))))).scalars().all():
        if gap_m(shape, {"type": "Point", "coordinates": [c.longitude, c.latitude]}) <= NEAR_M:
            add("ROAD_CUT", f"The road is {'dug up' if c.state == 'CUT' else 'to be dug up'} for a water pipe at {c.place}", c.cut_no, c.state == "CUT", (c.latitude, c.longitude))
    for z, s in (await db.execute(select(TrlVendZone, TrlZoneShape).join(TrlZoneShape, TrlZoneShape.zone_id == TrlVendZone.id).where(TrlVendZone.tenant_id == tenant_id, TrlVendZone.is_active.is_(True), TrlVendZone.kind == "NONE"))).all():
        area = json.loads(s.geometry_json)
        if gap_m(shape, area) <= 0:
            add("NO_VENDING", f"{z.name} is a no-vending zone{', by an approximate map' if s.approximate else ''}: no stalls", z.code, False, pin(area))
    for p in (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == tenant_id, UchParkPlace.is_active.is_(True)))).scalars().all():
        if gap_m(shape, p.geometry) <= 15:
            add("PARKING", f"The bays of {p.name} have to be kept empty", p.code, False, (p.latitude, p.longitude))
    return sorted(out, key=lambda x: not x["serious"])


async def clashes_at_place(db: AsyncSession, tenant_id: str, at: Tuple[float, float], times: List[Tuple[datetime.datetime, datetime.datetime]], public: bool = False) -> List[Dict]:
    """
    The other way round (SRS UCH-FR-017, 019): the road events, asked for or permitted, and the dug-up roads near a bookable place while it is booked. A
    warning only: the place is still free, but people may not reach it. `at` is (lat, lng); a weekly group has several times.
    """
    here, out = {"type": "Point", "coordinates": [at[1], at[0]]}, []
    begin, end = times[0][0], times[-1][1]
    for e in (await db.execute(select(UchRoadEvent).where(UchRoadEvent.tenant_id == tenant_id, UchRoadEvent.state.in_(["ASKED", "AGREED", "PERMITTED"]), UchRoadEvent.starts_at < end, UchRoadEvent.ends_at > begin).order_by(UchRoadEvent.starts_at))).scalars().all():
        if any(e.starts_at < z and e.ends_at > a for a, z in times) and gap_m(here, e.geometry) <= NEAR_M * 2:
            sure, when = e.state != "ASKED", span_text(e.starts_at, e.ends_at)
            spot = pin(e.geometry)
            out.append({"kind": "EVENT", "text": f"A road event near it {'has a permit' if sure else 'has been asked for'}, {when}" if public else f"{e.title} is on the road near it, {when}{'' if sure else ', not decided yet'}", "number": None if public else e.event_no,
                        "serious": sure, "latitude": spot[0], "longitude": spot[1]})
    for c in (await db.execute(select(WaterRoadCut).where(WaterRoadCut.tenant_id == tenant_id, WaterRoadCut.latitude.isnot(None), WaterRoadCut.state == "CUT"))).scalars().all():
        if gap_m(here, {"type": "Point", "coordinates": [c.longitude, c.latitude]}) <= NEAR_M:
            out.append({"kind": "ROAD_CUT", "text": f"The road near it is dug up for a water pipe at {c.place}", "number": None if public else c.cut_no, "serious": False, "latitude": c.latitude, "longitude": c.longitude})
    return sorted(out, key=lambda x: not x["serious"])


def _free_festival(rules: Dict, kind: str, starts: datetime.date) -> Optional[str]:
    """The festival the council takes no fee for on this day, if there is one."""
    return next((f["name"] for f in rules.get("festivals") or [] if f["from"] <= starts.isoformat() <= f["to"] and kind in (f.get("kinds") or [kind])), None)


async def _cost(db: AsyncSession, ctx: UchContext, k: Dict, rules: Dict, shape: Dict, p: EventAsk) -> Dict[str, Any]:
    size = p.size_sqm or (round(geo.area_m2(shape)) if "Polygon" in shape["type"] else 0)
    days, length = (p.ends_at.date() - p.starts_at.date()).days + 1, length_of(shape)
    x = event_fee(k, days=days, length_m=length, size_sqm=size, crowd=p.crowd)
    free = _free_festival(rules, k["code"], p.starts_at.date())
    if free:
        x["concession"], x["working"] = x["fee"], f"No fee for {free}"
    net, gst = await tax_for(db, ctx, "ROAD", rupee(x["fee"] - x["concession"]))
    return {"fee": net + x["concession"], "concession": x["concession"], "net": net, "gst": gst, "deposit": x["deposit"], "total": net + gst + x["deposit"], "working": x["working"][:240], "lengthM": length, "sizeSqm": size, "days": days}


async def _about(db: AsyncSession, ctx: UchContext, p: EventAsk) -> Tuple[Dict, Dict, Dict]:
    """The rules, the kind and the shape, once checked."""
    rules = await get_setting(db, ctx.tenant_id, "roads")
    k = named(rules["kinds"], p.kind)
    if k is None:
        raise bad_request("Choose the kind of event from the list.")
    if p.starts_at.date() < local_now().date() + datetime.timedelta(days=int(rules["leadDays"])):
        raise bad_request(f"Ask at least {rules['leadDays']} days before. The police and other departments need the time.")
    await ward_or_refuse(db, ctx, p.ward_id)
    shape = route_or_site(p.geometry, bool(k.get("route")))
    if k.get("route") and not 50 <= length_of(shape) <= 30000:
        raise bad_request("The route has to be between 50 m and 30 km long.")
    return rules, k, shape


def _asks(rules: Dict, k: Dict, crowd: int) -> List[str]:
    return list(k["nocs"]) + (["FIRE"] if crowd > int(rules["largeCrowd"]) and "FIRE" not in k["nocs"] else [])


@router.post("/events/check")
async def check(p: EventAsk, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("events.view", "portal.use")
    rules, k, shape = await _about(db, ctx, p)
    found = await find_clashes(db, ctx.tenant_id, shape, p.starts_at, p.ends_at, public=not ctx.can("events.view"))
    return {**await _cost(db, ctx, k, rules, shape, p), "clashes": found, "nocs": [rules["nocs"].get(c, c) for c in _asks(rules, k, p.crowd)], "conditions": rules["conditions"],
            "decideBy": p.starts_at.date() - datetime.timedelta(days=int(rules["decideDaysBefore"]))}


# ------------------------------------------------------------------------------------------------
# Applications and permits
# ------------------------------------------------------------------------------------------------

@router.post("/events", status_code=201)
async def apply(p: EventIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.decide", "portal.use")
    if not p.agrees:
        raise bad_request("Read the conditions and agree to them first.")
    rules, k, shape = await _about(db, ctx, p)
    committee = await _committee_for(db, ctx, p, shape) if p.permit_no else None
    cost, asks = await _cost(db, ctx, k, rules, shape, p), _asks(rules, k, p.crowd)
    e = UchRoadEvent(tenant_id=ctx.tenant_id, event_no=await new_doc_no(db, ctx.tenant_id, "URP", "event"), kind=k["code"], title=p.title, organiser=p.organiser, mobile=p.mobile, username=ctx.username if ctx.is_citizen else None,
                     committee_id=committee.id if committee else None, ward_id=p.ward_id, place=p.place, geometry=shape, length_m=cost["lengthM"], size_sqm=cost["sizeSqm"], crowd=p.crowd, starts_at=p.starts_at, ends_at=p.ends_at, fee=cost["fee"],
                     concession=cost["concession"], gst=cost["gst"], deposit=cost["deposit"], working=cost["working"], nocs=[{"code": c, "name": rules["nocs"].get(c, c), "state": "WAITING", "no": None, "note": None, "at": None} for c in asks],
                     clashes=await find_clashes(db, ctx.tenant_id, shape, p.starts_at, p.ends_at), conditions=rules["conditions"], decide_by=p.starts_at.date() - datetime.timedelta(days=int(rules["decideDaysBefore"])), created_by=ctx.username)
    db.add(e)
    keep_papers(db, ctx, "EVENT", e.event_no, p.files, "PAPER", "Paper sent with the application")
    note(db, ctx, "EVENT", e.event_no, f"Asked for. Sent to {', '.join(n['name'].lower() for n in e.nocs)}" if e.nocs else "Asked for")
    await tell(db, ctx.tenant_id, e.mobile, "EVENT_ASKED", f"Application {e.event_no} for {e.title} is received. You will hear by {day_text(e.decide_by)}.",
               f"{e.title} దరఖాస్తు {e.event_no} అందింది. {day_text(e.decide_by)} లోగా తెలియజేస్తాము.", ref=("EVENT", e.event_no), once=f"event:{e.event_no}")
    audit(db, ctx, "ROAD_EVENT_ASKED", "road event", e.event_no, None, p.model_dump())
    await db.commit()
    return {"eventNo": e.event_no, "message": f"Application {e.event_no} sent. You will hear by {day_text(e.decide_by)}."}


async def _committee_for(db: AsyncSession, ctx: UchContext, p: EventIn, shape: Dict) -> UchCommittee:
    c = await db.scalar(select(UchCommittee).where(UchCommittee.tenant_id == ctx.tenant_id, UchCommittee.permit_no == p.permit_no.strip().upper()))
    if c is None or (ctx.is_citizen and c.username != ctx.username and c.mobile != p.mobile):
        raise bad_request("This committee permit was not found.")
    if c.state != "GIVEN" or not c.valid_from <= p.starts_at.date() <= c.valid_to:
        raise bad_request("The committee's permit is not in force on this day.")
    if c.kind != p.kind or gap_m(shape, c.geometry) > 100:
        raise bad_request("The committee's permit is for another kind of event or another place.")
    return c


def event_dict(e: UchRoadEvent, rules: Dict, wards: Dict, due: Any = None, full: bool = False) -> Dict:
    k, at = named(rules["kinds"], e.kind), pin(e.geometry)
    waiting = [n["name"] for n in e.nocs if n["state"] == "WAITING"]
    out = {"eventNo": e.event_no, "kind": e.kind, "kindText": k["name"] if k else e.kind, "kindTextTe": k["nameTe"] if k else None, "title": e.title, "organiser": e.organiser, "mobile": e.mobile, "wardNumber": ward_number(wards, e.ward_id),
           "place": e.place, "latitude": at[0], "longitude": at[1], "lengthM": e.length_m, "sizeSqm": e.size_sqm, "crowd": e.crowd, "startsAt": e.starts_at, "endsAt": e.ends_at, "whenText": f"{span_text(e.starts_at, e.ends_at)}",
           "fee": e.fee, "concession": e.concession, "gst": e.gst, "deposit": e.deposit, "total": e.fee - e.concession + e.gst + e.deposit, "working": e.working, "due": due, "nocs": [{**n, "stateText": NOC_TEXT[n["state"]]} for n in e.nocs],
           "nocsWaiting": waiting, "clashCount": len(e.clashes), "seriousClashes": sum(1 for c in e.clashes if c["serious"]), "state": e.state, "stateText": EVENT_TEXT[e.state], "decideBy": e.decide_by,
           "late": e.state == "ASKED" and e.decide_by < today(), "toInspect": e.state == "PERMITTED" and e.ends_at <= local_now(), "decidedBy": e.decided_by, "decidedAt": e.decided_at, "note": e.note, "inspectedAt": e.inspected_at,
           "inspectionNote": e.inspection_note, "damage": e.damage, "createdAt": e.created_at}
    if full:
        out.update({"geometry": e.geometry, "conditions": e.conditions, "permitCode": document_code("PERMIT", e.event_no, e.fee) if e.state in ("PERMITTED", "CLOSED") else None})
    return out


@router.get("/events")
async def list_events(state: Optional[str] = Query(None), kind: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                      db: AsyncSession = Depends(get_read_db)):
    """`state`: ASKED, AGREED (to be paid), COMING, CHECK (over, to be inspected) or DONE."""
    ctx.require("events.view")
    now = local_now()
    base = select(UchRoadEvent).where(UchRoadEvent.tenant_id == ctx.tenant_id, ctx.in_scope(UchRoadEvent.ward_id))
    if kind:
        base = base.where(UchRoadEvent.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchRoadEvent.event_no, UchRoadEvent.title, UchRoadEvent.organiser, UchRoadEvent.mobile, UchRoadEvent.place)]))
    given = UchRoadEvent.state == "PERMITTED"
    tests = {"ASKED": UchRoadEvent.state == "ASKED", "AGREED": UchRoadEvent.state == "AGREED", "COMING": given & (UchRoadEvent.ends_at > now), "CHECK": given & (UchRoadEvent.ends_at <= now),
             "DONE": UchRoadEvent.state.in_(["CLOSED", "REFUSED", "CANCELLED"])}
    counts = {key: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for key, t in tests.items()}
    order = [UchRoadEvent.decide_by] if state == "ASKED" else [UchRoadEvent.starts_at.desc()] if state in (None, "DONE") else [UchRoadEvent.starts_at]
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(*order, UchRoadEvent.event_no), skip, limit)
    rules, wards, due = await get_setting(db, ctx.tenant_id, "roads"), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "EVENT", [e.event_no for e, in rows])
    return {**page([event_dict(e, rules, wards, due.get(e.event_no, ZERO)) for e, in rows], total, skip, limit), "counts": counts}


async def _event(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> Tuple[Ref, UchRoadEvent]:
    ref, e = await load(db, ctx.tenant_id, "EVENT", no, lock)
    if not ctx.can("events.view") and e.username != ctx.username:
        raise not_found(f"Permit {no} was not found.")
    return ref, e


@router.get("/events/{no}")
async def one_event(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("events.view", "portal.use")
    ref, e = await _event(db, ctx, no)
    rules, public = await get_setting(db, ctx.tenant_id, "roads"), not ctx.can("events.view")
    out = event_dict(e, rules, await wards_of(db, ctx.tenant_id), max(owed(await balances(db, ctx.tenant_id, "EVENT", e.event_no)), ZERO), full=True)
    committee = await db.get(UchCommittee, e.committee_id) if e.committee_id else None
    out.update({"committee": {"name": committee.name, "permitNo": committee.permit_no, "validTo": committee.valid_to} if committee else None, "papers": await papers_of(db, ctx.tenant_id, "EVENT", e.event_no),
                "history": await history(db, ctx.tenant_id, "EVENT", e.event_no, public),
                "canCancel": e.state in ("ASKED", "AGREED") or (e.state == "PERMITTED" and e.starts_at > local_now())})
    if not public:
        out["clashes"] = await find_clashes(db, ctx.tenant_id, e.geometry, e.starts_at, e.ends_at, e.id) if e.state in ("ASKED", "AGREED") else e.clashes
        departments = await get_setting(db, ctx.tenant_id, "departments")
        out["orders"] = [order_dict(o, departments, {}) for o in (await db.execute(select(UchOrder).where(UchOrder.tenant_id == ctx.tenant_id, UchOrder.ref_type == "EVENT", UchOrder.ref_no == e.event_no).order_by(UchOrder.order_no))).scalars().all()]
    return out


@router.post("/events/{no}/noc")
async def record_noc(no: str, p: NocIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """What a department answered. Police and traffic answer on paper until they have a sign-in."""
    ctx.require("events.decide")
    _, e = await _event(db, ctx, no, lock=True)
    if e.state != "ASKED":
        raise bad_request("This application is already decided.")
    if named(e.nocs, p.code) is None:
        raise bad_request("This department was not asked.")
    if not ((p.no if p.given else p.note) or "").strip():
        raise bad_request("Enter the number on the no-objection letter." if p.given else "Write what the department objects to.")
    e.nocs = [{**n, "state": "GIVEN" if p.given else "REFUSED", "no": p.no, "note": p.note, "at": utcnow().isoformat()} if n["code"] == p.code else n for n in e.nocs]
    name = named(e.nocs, p.code)["name"]
    keep_papers(db, ctx, "EVENT", no, p.files, "NOC", f"Letter from {name.lower()}")
    note(db, ctx, "EVENT", no, f"{name} {'has no objection, ' + p.no if p.given else 'objects: ' + p.note}")
    audit(db, ctx, "ROAD_EVENT_NOC", "road event", no, None, p.model_dump())
    await db.commit()
    return {"message": f"{name}: {'no objection' if p.given else 'objection'} recorded."}


@router.post("/events/{no}/decide")
async def decide(no: str, p: EventDecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.decide")
    ref, e = await _event(db, ctx, no, lock=True)
    if e.state != "ASKED":
        raise bad_request(f"This is already {EVENT_TEXT[e.state].lower()}.")
    said = (p.note or "").strip()
    if not p.approve and not said:
        raise bad_request("Write why it is refused.")
    if p.approve:
        if e.starts_at <= local_now():
            raise bad_request("The time asked for has gone. Refuse it with a word of explanation.")
        waiting = [n["name"].lower() for n in e.nocs if n["state"] != "GIVEN"]
        if waiting:
            raise bad_request(f"No objection is still needed from {' and '.join(waiting)}.")
        e.clashes = await find_clashes(db, ctx.tenant_id, e.geometry, e.starts_at, e.ends_at, e.id)
        if any(c["serious"] for c in e.clashes) and not (p.over_clashes and said):
            raise conflict("It clashes with something else. Read the clashes, then say why the permit is given all the same.")
    e.decided_by, e.decided_at, e.note = ctx.username, utcnow(), said or None
    net = e.fee - e.concession
    total = net + e.gst + e.deposit
    if not p.approve:
        e.state = "REFUSED"
        en, te = f"The application {no} for {e.title} is refused: {said}", f"{e.title} దరఖాస్తు {no} తిరస్కరించబడింది: {said}"
    else:
        e.conditions = p.conditions or e.conditions
        e.state = "AGREED"
        await charge_once(db, ctx, ref, "ROAD_PERMIT", net, gst=e.gst, deposit=e.deposit, text=e.title[:150])
        en, te = f"{e.title} is agreed. Pay Rs {total} to get permit {no}.", f"{e.title} అంగీకరించబడింది. అనుమతి {no} కోసం రూ. {total} చెల్లించండి."
        if total == 0:
            await event_paid(db, ctx, ref, e)
            en, te = f"Permit {no} for {e.title} is given.", f"{e.title} అనుమతి {no} మంజూరైంది."
    note(db, ctx, "EVENT", no, f"Refused: {said}" if not p.approve else f"Agreed. {inr(total)} to be paid" if total else "Agreed. Nothing to pay")
    await tell(db, ctx.tenant_id, e.mobile, "EVENT_DECIDED", en, te, ref=("EVENT", no), once=f"event-decided:{no}")
    audit(db, ctx, f"ROAD_EVENT_{e.state}", "road event", no, None, p.model_dump())
    await db.commit()
    return {"message": "Refused." if not p.approve else f"Agreed. The organiser is asked to pay {inr(total)}." if total else "Permit given."}


async def event_paid(db: AsyncSession, ctx: UchContext, ref: Ref, e: UchRoadEvent) -> None:
    """Paid: the permit is given, the deposit held, and each department asked for its work (I-36)."""
    e.state = "PERMITTED"
    await hold_deposit(db, ctx, ref, e.deposit)
    note(db, ctx, "EVENT", e.event_no, "Permit given")
    route = e.length_m > 0
    for department, work in (await get_setting(db, ctx.tenant_id, "orders")).get(e.kind, []):
        after = department == "SANITATION" and route  # a route is cleaned once the last person has passed
        db.add(UchOrder(tenant_id=ctx.tenant_id, order_no=await new_doc_no(db, ctx.tenant_id, "UWO", "order"), ref_type="EVENT", ref_no=e.event_no, department=department, work=work, ward_id=e.ward_id,
                        due_on=e.ends_at.date() + datetime.timedelta(days=1) if after else e.starts_at.date(), created_by=ctx.username))
    await tell(db, ctx.tenant_id, e.mobile, "EVENT_PERMIT", f"Permit {e.event_no} for {e.title} is ready. Keep a print of it at the place.", f"{e.title} అనుమతి {e.event_no} సిద్ధంగా ఉంది.", ref=("EVENT", e.event_no), once=f"event-permit:{e.event_no}")


@router.post("/events/{no}/cancel")
async def cancel(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.decide", "portal.use")
    ref, e = await _event(db, ctx, no, lock=True)
    if e.state not in ("ASKED", "AGREED", "PERMITTED") or (e.state == "PERMITTED" and e.starts_at <= local_now()):
        raise bad_request("This permit can no longer be cancelled.")
    percent = 100 if ctx.can("events.decide") else refund_percent((await get_setting(db, ctx.tenant_id, "spaces"))["cancel"], e.starts_at)
    back = await call_off(db, ctx, ref, percent, "Permit cancelled")
    e.state, e.note = "CANCELLED", p.reason
    await drop_work(db, ctx, "EVENT", no)
    note(db, ctx, "EVENT", no, f"Cancelled: {p.reason}" + (f". {inr(back)} will be paid back" if back else ""))
    await tell(db, ctx.tenant_id, e.mobile, "EVENT_CANCELLED", f"{e.title}, {no}, is cancelled." + (f" Rs {back} will be paid back." if back else ""), f"{e.title}, {no}, రద్దు చేయబడింది.", ref=("EVENT", no), once=f"event-cancelled:{no}")
    audit(db, ctx, "ROAD_EVENT_CANCELLED", "road event", no, None, {"reason": p.reason, "refund": back})
    await db.commit()
    return {"message": "Cancelled." + (f" {inr(back)} will be paid back." if back else "")}


@router.post("/events/{no}/inspect")
async def inspect(no: str, p: InspectIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.inspect")
    ref, e = await _event(db, ctx, no, lock=True)
    if e.state != "PERMITTED" or e.ends_at > local_now():
        raise bad_request("It is checked once it is over.")
    keep_papers(db, ctx, "EVENT", no, p.photos, "INSPECTION", "After the event")
    back, left, case = await settle_deposit(db, ctx, ref, p.damage, e.title)
    e.state, e.damage, e.inspection_note, e.inspected_by, e.inspected_at = "CLOSED", p.damage, p.note, ctx.username, utcnow()
    said = settled_text(back, left, case)
    note(db, ctx, "EVENT", no, f"Checked: {p.note}. {said}")
    await tell(db, ctx.tenant_id, e.mobile, "EVENT_CLOSED", f"The place was checked after {e.title}, {no}. {said}", f"{e.title}, {no} తర్వాత తనిఖీ పూర్తయింది. రూ. {back} తిరిగి చెల్లించబడుతుంది.", ref=("EVENT", no), once=f"event-closed:{no}")
    audit(db, ctx, "ROAD_EVENT_INSPECTED", "road event", no, None, p.model_dump())
    await db.commit()
    return {"message": said}


async def lapse_events(db: AsyncSession, ctx: UchContext) -> int:
    """Agreed and never paid, or never decided, by the time it was to start."""
    count = 0
    for e in (await db.execute(select(UchRoadEvent).where(UchRoadEvent.tenant_id == ctx.tenant_id, UchRoadEvent.state.in_(["ASKED", "AGREED"]), UchRoadEvent.starts_at < local_now()))).scalars().all():
        ref, _ = await load(db, ctx.tenant_id, "EVENT", e.event_no)
        why = "Not paid before it was to start" if e.state == "AGREED" else "Not decided before it was to start"
        await call_off(db, ctx, ref, 100, why)
        e.state, e.note = "CANCELLED", why
        note(db, ctx, "EVENT", e.event_no, f"Cancelled: {why.lower()}")
        count += 1
    return count


# ------------------------------------------------------------------------------------------------
# Committees with a permit for some years
# ------------------------------------------------------------------------------------------------

def committee_dict(c: UchCommittee, rules: Dict, wards: Dict, full: bool = False) -> Dict:
    k, at = named(rules["kinds"], c.kind), pin(c.geometry)
    ended = c.state == "GIVEN" and c.valid_to < today()
    return {"permitNo": c.permit_no, "name": c.name, "contact": c.contact, "mobile": c.mobile, "kind": c.kind, "kindText": k["name"] if k else c.kind, "wardId": c.ward_id, "wardNumber": ward_number(wards, c.ward_id), "place": c.place,
            "latitude": at[0], "longitude": at[1], "years": c.years, "validFrom": c.valid_from, "validTo": c.valid_to, "siteCheckedOn": c.site_checked_on, "state": "ENDED" if ended else c.state, "stateText": COMMITTEE_TEXT["ENDED" if ended else c.state],
            "note": c.note, "decidedBy": c.decided_by, "createdAt": c.created_at, **({"geometry": c.geometry} if full else {})}


@router.post("/committees", status_code=201)
async def ask_committee(p: CommitteeIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.decide", "portal.use")
    rules = await get_setting(db, ctx.tenant_id, "roads")
    k = named(rules["kinds"], p.kind)
    if k is None or not k.get("yearly"):
        raise bad_request("A permit for some years is only for events held every year.")
    if p.years > int(rules["committeeYears"]):
        raise bad_request(f"A committee's permit is for {rules['committeeYears']} years at most.")
    await ward_or_refuse(db, ctx, p.ward_id)
    c = UchCommittee(tenant_id=ctx.tenant_id, permit_no=await new_doc_no(db, ctx.tenant_id, "UCP", "committee"), username=ctx.username if ctx.is_citizen else None, created_by=ctx.username, geometry=route_or_site(p.geometry, bool(k.get("route"))),
                     **p.model_dump(exclude={"geometry"}))
    db.add(c)
    note(db, ctx, "COMMITTEE", c.permit_no, f"Permit for {p.years} years asked for")
    audit(db, ctx, "COMMITTEE_ASKED", "committee", c.permit_no, None, p.model_dump())
    await db.commit()
    return {"permitNo": c.permit_no, "message": f"Request {c.permit_no} sent. The site is checked before a decision."}


@router.get("/committees")
async def list_committees(state: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`state`: ASKED, GIVEN (in force) or DONE."""
    ctx.require("events.view")
    base = select(UchCommittee).where(UchCommittee.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchCommittee.permit_no, UchCommittee.name, UchCommittee.contact, UchCommittee.mobile, UchCommittee.place)]))
    live = (UchCommittee.state == "GIVEN") & (UchCommittee.valid_to >= today())
    tests = {"ASKED": UchCommittee.state == "ASKED", "GIVEN": live, "DONE": UchCommittee.state.in_(["REFUSED", "ENDED"]) | ((UchCommittee.state == "GIVEN") & (UchCommittee.valid_to < today()))}
    counts = {key: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for key, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchCommittee.created_at.desc(), UchCommittee.permit_no.desc()), skip, limit)
    rules, wards = await get_setting(db, ctx.tenant_id, "roads"), await wards_of(db, ctx.tenant_id)
    return {**page([committee_dict(c, rules, wards) for c, in rows], total, skip, limit), "counts": counts}


@router.get("/committees/{no}")
async def one_committee(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("events.view", "portal.use")
    c = await db.scalar(select(UchCommittee).where(UchCommittee.tenant_id == ctx.tenant_id, UchCommittee.permit_no == no.upper()))
    if c is None or (not ctx.can("events.view") and c.username != ctx.username):
        raise not_found("This committee permit was not found.")
    events = (await db.execute(select(UchRoadEvent).where(UchRoadEvent.committee_id == c.id).order_by(UchRoadEvent.starts_at.desc()))).scalars().all()
    return {**committee_dict(c, await get_setting(db, ctx.tenant_id, "roads"), await wards_of(db, ctx.tenant_id), True), "history": await history(db, ctx.tenant_id, "COMMITTEE", c.permit_no, ctx.is_citizen),
            "events": [{"eventNo": e.event_no, "title": e.title, "startsAt": e.starts_at, "stateText": EVENT_TEXT[e.state]} for e in events]}


@router.post("/committees/{no}/decide")
async def decide_committee(no: str, p: CommitteeDecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("events.decide")
    c = await db.scalar(select(UchCommittee).where(UchCommittee.tenant_id == ctx.tenant_id, UchCommittee.permit_no == no.upper()).with_for_update())
    if c is None:
        raise not_found("This committee permit was not found.")
    if c.state != "ASKED":
        raise bad_request("This is already decided.")
    if p.approve and (p.site_checked_on is None or p.site_checked_on > today()):
        raise bad_request("Enter the day the site was checked.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    c.decided_by, c.note, c.site_checked_on, c.state = ctx.username, p.note, p.site_checked_on, "GIVEN" if p.approve else "REFUSED"
    if p.approve:
        c.valid_from, c.valid_to = today(), months_on(today(), 12 * c.years)
    note(db, ctx, "COMMITTEE", no, f"Site checked on {day_text(c.site_checked_on)}. In force to {day_text(c.valid_to)}" if p.approve else f"Refused: {p.note}")
    await tell(db, ctx.tenant_id, c.mobile, "COMMITTEE_DECIDED", f"{c.name}: permit {no} is in force to {day_text(c.valid_to)}. Apply each year before the event with this number." if p.approve else f"{c.name}: permit {no} is refused: {p.note}",
               f"{c.name}: అనుమతి {no} {'మంజూరైంది' if p.approve else 'తిరస్కరించబడింది'}.", ref=("COMMITTEE", no), once=f"committee:{no}")
    audit(db, ctx, f"COMMITTEE_{c.state}", "committee", no, None, p.model_dump())
    await db.commit()
    return {"message": f"Permit in force to {day_text(c.valid_to)}." if p.approve else "Refused."}


# ------------------------------------------------------------------------------------------------
# Work for other departments
# ------------------------------------------------------------------------------------------------

def order_dict(o: UchOrder, departments: Dict, wards: Dict) -> Dict:
    return {"orderNo": o.order_no, "refType": o.ref_type, "refNo": o.ref_no, "department": o.department, "departmentText": departments.get(o.department, o.department), "work": o.work, "wardNumber": ward_number(wards, o.ward_id), "dueOn": o.due_on,
            "late": o.state == "ASKED" and o.due_on < today(), "state": o.state, "stateText": {"ASKED": "To be done", "DONE": "Done", "CANCELLED": "Cancelled"}[o.state], "note": o.note, "doneBy": o.done_by, "doneAt": o.done_at}


@router.get("/orders")
async def list_orders(state: Optional[str] = Query(None), department: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context),
                      db: AsyncSession = Depends(get_read_db)):
    ctx.require("events.view", "orders.do")
    base = select(UchOrder, UchRoadEvent).outerjoin(UchRoadEvent, (UchRoadEvent.event_no == UchOrder.ref_no) & (UchRoadEvent.tenant_id == UchOrder.tenant_id)).where(UchOrder.tenant_id == ctx.tenant_id, ctx.in_scope(UchOrder.ward_id))
    if department:
        base = base.where(UchOrder.department == department.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchOrder.order_no, UchOrder.ref_no, UchOrder.work, UchRoadEvent.title, UchRoadEvent.place)]))
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(UchOrder.state == k).with_only_columns(UchOrder.id).subquery())) for k in ("ASKED", "DONE", "CANCELLED")}
    rows, total = await paginate(db, (base.where(UchOrder.state == state.upper()) if state else base).order_by(UchOrder.due_on, UchOrder.order_no), skip, limit)
    departments, wards = await get_setting(db, ctx.tenant_id, "departments"), await wards_of(db, ctx.tenant_id)
    items = []
    for o, e in rows:
        at = pin(e.geometry) if e else (None, None)
        items.append({**order_dict(o, departments, wards), "title": e.title if e else None, "place": e.place if e else None, "whenText": f"{span_text(e.starts_at, e.ends_at)}" if e else None, "latitude": at[0], "longitude": at[1]})
    return {**page(items, total, skip, limit), "counts": counts}


@router.post("/orders/{no}/done")
async def order_done(no: str, p: DoneIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("orders.do")
    o = await db.scalar(select(UchOrder).where(UchOrder.tenant_id == ctx.tenant_id, UchOrder.order_no == no.upper()).with_for_update())
    if o is None:
        raise not_found("This work order was not found.")
    ctx.ensure_scope(o.ward_id)
    if not ctx.can("events.view") and o.department != "SANITATION":
        raise forbidden("This work belongs to another department.")
    if o.state != "ASKED":
        raise bad_request("This work is not open.")
    o.state, o.note, o.done_by, o.done_at = "DONE", p.note, ctx.username, utcnow()
    note(db, ctx, o.ref_type, o.ref_no, f"Done: {o.work.lower()}. {p.note}", public=False)
    audit(db, ctx, "WORK_ORDER_DONE", "work order", no, None, {"note": p.note})
    await db.commit()
    return {"message": "Marked as done."}


async def event_sums(db: AsyncSession, tenant_id: str, since: datetime.date) -> Dict[str, Any]:
    rows = dict((await db.execute(select(UchRoadEvent.state, func.count()).where(UchRoadEvent.tenant_id == tenant_id, UchRoadEvent.created_at >= datetime.datetime.combine(since, datetime.time())).group_by(UchRoadEvent.state))).all())
    return {"asked": sum(rows.values()), "permitted": rows.get("PERMITTED", 0) + rows.get("CLOSED", 0), "refused": rows.get("REFUSED", 0)}
