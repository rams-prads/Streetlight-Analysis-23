"""
Call for service (SRS WTR-FR-028 and 029): the consumer is found, the kind of call sets its urgency and time limit, repeats are
joined, and the job goes to the crew on duty for the ward with the right skill. The crew closes it at the place with a photo, and
the person who called says whether it is fixed. Complaints that came through Grievance are answered there; the ones made to Water
directly are answered here.

The service-level table, crews and skills are data. Material given by Stores (I-14) joins the complaint's list by itself; what a crew
brought along is added by hand. HR's roster (I-15) and Engineering's road repairs (I-31) have no module yet, so they are kept here.
"""
import datetime
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.models import User, Ward
from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterCall, WaterCallMaterial, WaterCallType, WaterCrew, WaterIncident
from app.db.water_models import WaterComplaint, WaterConnection, utcnow
from app.schemas.water import CallAnswer, CallTypeIn, CrewIn, MaterialIn, RoadIn, TriageIn
from .common import (
    BUSINESS_UTC_OFFSET, CITIZEN, FIELD, OFFICER, WaterAPIRoute, WaterContext, audit, bad_request, conflict, dumps, emit_event, get_setting, loads,
    new_doc_no, not_found, notify, page, timeline, ward_maps, water_context,
)

router = APIRouter(route_class=WaterAPIRoute)

EMERGENCY = "EMERGENCY"
RANK = {"EMERGENCY": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "SERVICE": 4}


def when_text(utc_naive: datetime.datetime) -> str:
    """Messages state times in Indian Standard Time; the database keeps UTC."""
    return (utc_naive + BUSINESS_UTC_OFFSET).strftime("%d-%m-%Y %H:%M") + " IST"


# ------------------------------------------------------------------------------------------------
# The lists
# ------------------------------------------------------------------------------------------------

async def call_types(db: AsyncSession, tenant_id: str) -> Dict[str, WaterCallType]:
    rows = (await db.execute(select(WaterCallType).where(WaterCallType.tenant_id == tenant_id)
                             .order_by(WaterCallType.sort_order, WaterCallType.code))).scalars().all()
    return {t.code: t for t in rows}


def usual_type(types: Dict[str, WaterCallType], complaint_type: str) -> Optional[WaterCallType]:
    """The line used when only the broad type is known: the one with the same name, else the least urgent, so nothing is
    called an emergency by guesswork."""
    if complaint_type in types and types[complaint_type].is_active:
        return types[complaint_type]
    fits = [t for t in types.values() if t.is_active and t.complaint_type == complaint_type]
    return max(fits, key=lambda t: RANK.get(t.priority, 0)) if fits else None


async def calls_of(db: AsyncSession, complaint_ids: Iterable[str]) -> Dict[str, WaterCall]:
    wanted = list(complaint_ids)
    if not wanted:
        return {}
    rows = (await db.execute(select(WaterCall).where(WaterCall.complaint_id.in_(wanted)))).scalars().all()
    return {c.complaint_id: c for c in rows}


async def call_of(db: AsyncSession, c: WaterComplaint) -> WaterCall:
    """The triage record of a complaint; made now for one logged before there was any."""
    call = (await calls_of(db, [c.id])).get(c.id)
    if call is None:
        kind = usual_type(await call_types(db, c.tenant_id), c.complaint_type)
        call = _new_call(c, kind, None)
        db.add(call)
        await db.flush()
    return call


def _new_call(c: WaterComplaint, kind: Optional[WaterCallType], ticket_no: Optional[str]) -> WaterCall:
    start = c.created_at or utcnow()
    return WaterCall(
        tenant_id=c.tenant_id, complaint_id=c.id, call_code=kind.code if kind else c.complaint_type, priority=kind.priority if kind else "MEDIUM",
        emergency=bool(kind and kind.priority == EMERGENCY), skill=kind.skill if kind else "", on_site=kind.on_site if kind else True, ticket_no=ticket_no,
        respond_due_at=start + datetime.timedelta(hours=kind.respond_hours) if kind and kind.respond_hours else None,
        road_cut=False, returned=False, reopen_count=0)


def on_duty(crew: WaterCrew, now: Optional[datetime.datetime] = None) -> bool:
    """Is the crew working at this moment? A night shift belongs to the day it starts."""
    if not crew.is_active:
        return False
    local = (now or utcnow()) + BUSINESS_UTC_OFFSET
    clock, days = local.strftime("%H:%M"), set(loads(crew.weekdays_json, []))
    if crew.starts_at == crew.ends_at:
        return local.weekday() in days
    if crew.starts_at < crew.ends_at:
        return local.weekday() in days and crew.starts_at <= clock < crew.ends_at
    return (clock >= crew.starts_at and local.weekday() in days) or (clock < crew.ends_at and (local.weekday() - 1) % 7 in days)


async def crew_for(db: AsyncSession, tenant_id: str, ward_id: Optional[str], skill: str) -> Optional[WaterCrew]:
    """The crew on duty with the skill in the ward; of several, the one with the fewest open jobs."""
    crews = (await db.execute(select(WaterCrew).where(WaterCrew.tenant_id == tenant_id, WaterCrew.is_active.is_(True))
                              .order_by(WaterCrew.name))).scalars().all()
    fits = [k for k in crews if skill in loads(k.skills_json, []) and on_duty(k)
            and (not loads(k.ward_ids_json, []) or ward_id in loads(k.ward_ids_json, []))]
    if len(fits) < 2:
        return fits[0] if fits else None
    busy = dict((await db.execute(select(WaterCall.crew_id, func.count()).join(WaterComplaint, WaterComplaint.id == WaterCall.complaint_id).where(
        WaterCall.tenant_id == tenant_id, WaterCall.crew_id.in_([k.id for k in fits]), WaterComplaint.status != "CLOSED")
        .group_by(WaterCall.crew_id))).all())
    return min(fits, key=lambda k: (busy.get(k.id, 0), k.name))


async def ward_person(db: AsyncSession, tenant_id: str, ward_number: Optional[int]) -> str:
    rule = await get_setting(db, tenant_id, "complaint.assignment")
    return (rule.get("byWardNumber") or {}).get(str(ward_number)) or rule.get("default") or ""


# ------------------------------------------------------------------------------------------------
# Triage
# ------------------------------------------------------------------------------------------------

async def find_consumer(db: AsyncSession, tenant_id: str, *, number: Optional[str] = None, text: str = "", mobile: Optional[str] = None,
                        ward_id: Optional[str] = None, lat: Optional[float] = None, lng: Optional[float] = None
                        ) -> Tuple[Optional[WaterConnection], Optional[str]]:
    """Whose supply it is: by consumer number (given, or written in what they said), then by a mobile on just one connection,
    then by the one connection at that very place. Two possible answers count as none: staff then choose."""
    base = select(WaterConnection).where(WaterConnection.tenant_id == tenant_id)
    given = [number.strip().upper()] if (number or "").strip() else []
    for no in given + [m.upper() for m in re.findall(rf"{re.escape(tenant_id)}-W-\d+", text or "", re.IGNORECASE)]:
        conn = await db.scalar(base.where(WaterConnection.consumer_no == no))
        if conn:
            return conn, "NUMBER"
    live = base.where(WaterConnection.status != "CLOSED")
    if mobile:
        rows = (await db.execute(live.where(WaterConnection.mobile_number == mobile).limit(2))).scalars().all()
        if len(rows) == 1 and (not ward_id or rows[0].ward_id == ward_id):
            return rows[0], "MOBILE"
    if lat is not None and lng is not None:
        reach = float(await get_setting(db, tenant_id, "connection.duplicateRadiusM"))
        near = (await db.execute(live.where(WaterConnection.latitude.between(lat - 0.001, lat + 0.001),
                                            WaterConnection.longitude.between(lng - 0.001, lng + 0.001)).limit(200))).scalars().all()
        close = [k for k in near if geo.distance_m((lng, lat), (k.longitude, k.latitude)) <= reach]
        if len(close) == 1:
            return close[0], "PLACE"
    return None, None


async def possible_repeat(db: AsyncSession, c: WaterComplaint, call: WaterCall) -> Optional[WaterComplaint]:
    """An open complaint of the same kind close by, or on the same connection, in the last few days."""
    rule = await get_setting(db, c.tenant_id, "complaint.duplicate")
    since = utcnow() - datetime.timedelta(hours=float(rule.get("hours", 72)))
    rows = (await db.execute(select(WaterComplaint).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(
        WaterComplaint.tenant_id == c.tenant_id, WaterComplaint.id != c.id, WaterComplaint.status != "CLOSED", WaterComplaint.created_at >= since,
        WaterCall.call_code == call.call_code, WaterCall.duplicate_of_id.is_(None)).order_by(WaterComplaint.created_at).limit(300))).scalars().all()
    for o in rows:
        if c.connection_id and o.connection_id == c.connection_id:
            return o
        if None not in (c.latitude, c.longitude, o.latitude, o.longitude) and \
                geo.distance_m((c.longitude, c.latitude), (o.longitude, o.latitude)) <= float(rule.get("radiusM", 100)):
            return o
    return None


async def log_complaint(db: AsyncSession, ctx: WaterContext, *, kind: Optional[WaterCallType], complaint_type: str, source: str, ward: Ward,
                        conn: Optional[WaterConnection] = None, how: Optional[str] = None, name: Optional[str] = None, mobile: Optional[str] = None,
                        description: str, address: Optional[str] = None, lat: Optional[float] = None, lng: Optional[float] = None,
                        photo_ref: Optional[str] = None, ticket_no: Optional[str] = None, due_at: Optional[datetime.datetime] = None
                        ) -> Tuple[WaterComplaint, WaterCall]:
    """Logs one complaint and triages it: urgency, crew, possible repeat, known incident. Does not commit."""
    now = utcnow()
    hours = float(kind.resolve_hours) if kind else float((await get_setting(db, ctx.tenant_id, "complaint.slaHours")).get(complaint_type, 72))
    due = now + datetime.timedelta(hours=hours)
    if due_at is not None:
        due = min(due, due_at)
    at_home = conn if lat is None or lng is None else None  # the connection's own place, when no other was given
    c = WaterComplaint(
        tenant_id=ctx.tenant_id, complaint_no=await new_doc_no(db, ctx.tenant_id, "WCP", "complaint"), complaint_type=kind.complaint_type if kind else complaint_type,
        source=source, connection_id=conn.id if conn else None, ward_id=ward.id, complainant_name=name or (conn.consumer_name if conn else None),
        complainant_mobile=mobile or (conn.mobile_number if conn else None), description=description, address=address or (conn.address if conn else None),
        latitude=at_home.latitude if at_home else lat, longitude=at_home.longitude if at_home else lng, photo_ref=photo_ref, status="OPEN", sla_due_at=due,
        escalation_level=0, created_by=ctx.username, created_at=now)
    db.add(c)
    await db.flush()
    call = _new_call(c, kind, ticket_no)
    call.identified_by = how
    db.add(call)
    crew = await crew_for(db, ctx.tenant_id, ward.id, call.skill)
    call.crew_id = crew.id if crew else None
    c.assigned_to = crew.lead_username if crew else await ward_person(db, ctx.tenant_id, ward.ward_number)
    await db.flush()
    label = kind.name_en if kind else c.complaint_type
    timeline(db, ctx, "complaint", c.id, "RAISED", f"{label} via {'Grievance, ' + ticket_no if ticket_no else source}")
    timeline(db, ctx, "complaint", c.id, "ASSIGNED", f"Auto-assigned to {crew.name + ', ' if crew else ''}{c.assigned_to}", actor="system")
    repeat = await possible_repeat(db, c, call)
    if repeat:
        call.possible_duplicate_id = repeat.id
        timeline(db, ctx, "complaint", c.id, "POSSIBLE_REPEAT", f"Looks like {repeat.complaint_no}, which is still open", actor="system")
    if call.emergency:
        await _alarm(db, c, label)
    from .incidents import join_known
    from .losses import mark_leak
    await join_known(db, ctx, c, call)
    await mark_leak(db, c, call, ctx.username)
    emit_event(db, ctx.tenant_id, "complaint.raised", c.id, {
        "complaintNo": c.complaint_no, "type": c.complaint_type, "callCode": call.call_code, "priority": call.priority, "wardId": c.ward_id,
        "consumerNo": conn.consumer_no if conn else None, "ticketNo": ticket_no, "slaDueAt": c.sla_due_at.isoformat()})
    audit(db, ctx, "COMPLAINT_RAISED", "complaint", c.id, None, {"complaintNo": c.complaint_no, "type": c.complaint_type, "callCode": call.call_code})
    return c, call


async def _alarm(db: AsyncSession, c: WaterComplaint, label: str) -> None:
    """An emergency reaches the crew and the officer at once."""
    chain = await get_setting(db, c.tenant_id, "complaint.escalation")
    for who in dict.fromkeys([c.assigned_to, *(chain[:1])]):
        await notify(db, c.tenant_id, recipient=who, channel="IN_APP", template="EMERGENCY_CALL", ref_no=c.complaint_no, dedupe_key=f"cmp-alarm:{c.id}:{who}",
                     message_en=f"Emergency: {label}, complaint {c.complaint_no}. Go at once. {c.address or ''}".strip(),
                     message_te=f"అత్యవసరం: ఫిర్యాదు {c.complaint_no}. వెంటనే వెళ్లండి.")


async def receive(db: AsyncSession, tenant_id: str, *, ticket_no: str, work_code: str, ward_id: str, number: Optional[str], text: str, name: Optional[str],
                  mobile: Optional[str], address: Optional[str], lat: Optional[float], lng: Optional[float], photo_ref: Optional[str],
                  due_at: datetime.datetime) -> Optional[WaterComplaint]:
    """A complaint handed over by Grievance (I-08). None when this module cannot take it."""
    kind = (await call_types(db, tenant_id)).get(work_code)
    ward = await db.scalar(select(Ward).where(Ward.id == ward_id, Ward.tenant_id == tenant_id))
    if kind is None or not kind.is_active or ward is None:
        return None
    conn, how = await find_consumer(db, tenant_id, number=number, text=text, mobile=mobile, ward_id=ward_id, lat=lat, lng=lng)
    ctx = desk_context(tenant_id)
    c, _ = await log_complaint(db, ctx, kind=kind, complaint_type=kind.complaint_type, source="GRIEVANCE", ward=ward, conn=conn, how=how, name=name, mobile=mobile,
                               description=text, address=address, lat=lat, lng=lng, photo_ref=photo_ref, ticket_no=ticket_no, due_at=due_at)
    return c


def desk_context(tenant_id: str, username: str = "grievance desk") -> WaterContext:
    """Who does what the Grievance desk asks for: no permissions of its own."""
    return WaterContext(tenant_id=tenant_id, sub_tenant_id=None, user={}, username=username, roles=set(), ip=None)


# ------------------------------------------------------------------------------------------------
# Telling people
# ------------------------------------------------------------------------------------------------

async def tell_caller(db: AsyncSession, c: WaterComplaint, call: WaterCall, template: str, en: str, te: str, key: Optional[str] = None) -> None:
    """The person who called hears once: from the Grievance desk when it came from there, else from Water."""
    if call.ticket_no:
        return
    await notify(db, c.tenant_id, recipient=c.complainant_mobile, template=template, ref_no=c.complaint_no, connection_id=c.connection_id, dedupe_key=key,
                 message_en=f"GWMC Water: complaint {c.complaint_no} {en}", message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: ఫిర్యాదు {c.complaint_no} {te}")


async def tell_desk(db: AsyncSession, c: WaterComplaint, call: WaterCall, step: str, actor: str, **more: Any) -> None:
    if call.ticket_no:
        from app.api.v1.grv.handoff import relay
        await relay(db, c.tenant_id, "WTR", c.complaint_no, step, actor, **more)


# ------------------------------------------------------------------------------------------------
# Work on a complaint
# ------------------------------------------------------------------------------------------------

async def load_complaint(db: AsyncSession, ctx: WaterContext, complaint_no: str, for_update: bool = False) -> WaterComplaint:
    stmt = select(WaterComplaint).where(WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.complaint_no == complaint_no.strip().upper())
    c = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if c is None:
        raise not_found(f"Complaint {complaint_no} not found.")
    return c


async def joined_to(db: AsyncSession, c: WaterComplaint, open_only: bool = True) -> List[Tuple[WaterComplaint, WaterCall]]:
    stmt = select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).where(
        WaterCall.tenant_id == c.tenant_id, WaterCall.duplicate_of_id == c.id)
    if open_only:
        stmt = stmt.where(WaterComplaint.status != "CLOSED")
    return [(a, b) for a, b in (await db.execute(stmt.order_by(WaterComplaint.created_at))).all()]


async def start_work(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall, remark: str, photo_ref: Optional[str], lat: Optional[float],
                     lng: Optional[float]) -> None:
    if call.ticket_no and call.on_site and c.status != "IN_PROGRESS":  # the desk's rule: a photo from before the work (SRS GRV-FR-016)
        if not photo_ref:
            raise bad_request("Take a photo before the work starts. This complaint came through Grievance, which shows it to the citizen.")
        if lat is None or lng is None:
            raise bad_request("Share this device's location, so the photo shows where it was taken.")
    distance = await _distance(db, c, call, lat, lng)
    if photo_ref:
        call.before_photo_ref = photo_ref
    for one, its in [(c, call), *await joined_to(db, c)]:
        if one.status == "OPEN":
            one.status = "IN_PROGRESS"
            its.responded_at = its.responded_at or utcnow()
            timeline(db, ctx, "complaint", one.id, "START", remark if one is c else f"With {c.complaint_no}: {remark}")
            await tell_caller(db, one, its, "COMPLAINT_START", f"work has started. {remark}", f"పని ప్రారంభమైంది. {remark}")
            await tell_desk(db, one, its, "STARTED", ctx.username, remark=remark, photo_ref=photo_ref, lat=lat, lng=lng, distance=distance)


async def _distance(db: AsyncSession, c: WaterComplaint, call: WaterCall, lat: Optional[float], lng: Optional[float]) -> Optional[float]:
    """How far the crew is from the complaint's place; refuses a photo taken somewhere else."""
    if None in (lat, lng, c.latitude, c.longitude):
        return None
    d = round(geo.distance_m((lng, lat), (c.longitude, c.latitude)), 1)
    reach = float(await get_setting(db, c.tenant_id, "complaint.proofRadiusM"))
    if call.on_site and d > reach:
        away = f"{d:.0f} m" if d < 1000 else f"{d / 1000:.1f} km"
        raise bad_request(f"You are {away} from the complaint's place; the photo must be taken within {reach:.0f} m of it. "
                          "If the place on the complaint is wrong, ask the officer to correct it.")
    return d


async def finish(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall, remark: str, photo_ref: str, lat: Optional[float], lng: Optional[float]) -> None:
    """Closes a job, and every complaint joined to it, with the same proof."""
    if not photo_ref:
        raise bad_request("A closing photo is required to close the complaint.")
    if call.on_site and (lat is None or lng is None):
        raise bad_request("Share this device's location: a job is closed at the place.")
    if call.ticket_no and call.on_site and not call.before_photo_ref:
        raise bad_request("Start the work first, with a photo from before.")
    distance = await _distance(db, c, call, lat, lng)
    for one, its in [(c, call), *await joined_to(db, c)]:
        await close_one(db, ctx, one, its, remark, photo_ref, lat, lng, distance)


async def close_one(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall, remark: str, photo_ref: Optional[str], lat: Optional[float] = None,
                    lng: Optional[float] = None, distance: Optional[float] = None) -> None:
    now = utcnow()
    c.status, c.closing_photo_ref, c.closing_remark, c.closed_at, c.closed_by = "CLOSED", photo_ref, remark, now, ctx.username
    call.responded_at = call.responded_at or now
    call.closed_latitude, call.closed_longitude, call.closed_distance_m = lat, lng, distance
    call.answer, call.answered_at = "WAITING", None
    timeline(db, ctx, "complaint", c.id, "CLOSE", remark)
    emit_event(db, ctx.tenant_id, "complaint.closed", c.id, {"complaintNo": c.complaint_no, "withinSla": c.closed_at <= c.sla_due_at})
    days = await get_setting(db, c.tenant_id, "complaint.reopenDays")
    await tell_caller(db, c, call, "COMPLAINT_CLOSE", f"is resolved and closed. {remark} If it is not fixed, tell us within {days} days.",
                      f"పరిష్కరించబడి మూసివేయబడింది. {remark} సమస్య తీరకపోతే {days} రోజుల్లో చెప్పండి.")
    await tell_desk(db, c, call, "RESOLVED", ctx.username, remark=remark, photo_ref=photo_ref, lat=lat, lng=lng, distance=distance)


async def reopen_call(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, reason: str, due_at: Optional[datetime.datetime] = None) -> None:
    """Not fixed after all: back to the officer, who sends a crew again."""
    call = await call_of(db, c)
    kind = (await call_types(db, c.tenant_id)).get(call.call_code)
    chain = await get_setting(db, c.tenant_id, "complaint.escalation")
    now = utcnow()
    c.status, c.closing_photo_ref, c.closing_remark, c.closed_at, c.closed_by = "OPEN", None, None, None, None
    c.sla_due_at = due_at or now + datetime.timedelta(hours=kind.resolve_hours if kind else 72)
    c.escalation_level = 0
    c.assigned_to = chain[0] if chain else c.assigned_to
    call.reopen_count += 1
    call.crew_id, call.responded_at, call.before_photo_ref, call.duplicate_of_id, call.returned = None, None, None, None, False
    call.respond_due_at = now + datetime.timedelta(hours=kind.respond_hours) if kind and kind.respond_hours else None
    call.answer, call.answered_at = "NOT_FIXED", now
    timeline(db, ctx, "complaint", c.id, "REOPENED", reason)
    await notify(db, c.tenant_id, recipient=c.assigned_to, channel="IN_APP", template="COMPLAINT_REOPENED", ref_no=c.complaint_no,
                 message_en=f"Complaint {c.complaint_no} is not fixed and is back with you: {reason}", message_te=f"ఫిర్యాదు {c.complaint_no} మళ్లీ తెరవబడింది.")


async def close_unanswered(db: AsyncSession, tenant_id: str) -> int:
    """Closed complaints nobody has answered about within the days given count as having no answer."""
    days = float(await get_setting(db, tenant_id, "complaint.reopenDays"))
    rows = (await db.execute(select(WaterCall).join(WaterComplaint, WaterComplaint.id == WaterCall.complaint_id).where(
        WaterCall.tenant_id == tenant_id, WaterCall.answer == "WAITING", WaterCall.ticket_no.is_(None),
        WaterComplaint.closed_at < utcnow() - datetime.timedelta(days=days)))).scalars().all()
    for call in rows:
        call.answer, call.answered_at = "NO_ANSWER", utcnow()
    return len(rows)


# ------------------------------------------------------------------------------------------------
# What the screens show
# ------------------------------------------------------------------------------------------------

async def add_calls(db: AsyncSession, tenant_id: str, rows: List[WaterComplaint], items: List[Dict], public: bool = False) -> List[Dict]:
    """Adds the triage of each complaint to what a screen is given."""
    calls, types = await calls_of(db, [c.id for c in rows]), await call_types(db, tenant_id)
    others = {i for k in calls.values() for i in (k.possible_duplicate_id, k.duplicate_of_id) if i}
    numbers = dict((await db.execute(select(WaterComplaint.id, WaterComplaint.complaint_no).where(WaterComplaint.id.in_(others)))).all()) if others else {}
    crew_ids = {k.crew_id for k in calls.values() if k.crew_id}
    crews = dict((await db.execute(select(WaterCrew.id, WaterCrew.name).where(WaterCrew.id.in_(crew_ids)))).all()) if crew_ids else {}
    ids = {k.incident_id for k in calls.values() if k.incident_id}
    incidents = {i.id: i for i in (await db.execute(select(WaterIncident).where(WaterIncident.id.in_(ids)))).scalars().all()} if ids else {}
    now = utcnow()
    for c, item in zip(rows, items):
        k = calls.get(c.id)
        kind = types.get(k.call_code) if k else usual_type(types, c.complaint_type)
        incident = incidents.get(k.incident_id or "") if k else None
        item.update({"callCode": kind.code if kind else None, "callNameEn": kind.name_en if kind else None, "callNameTe": kind.name_te if kind else None,
                     "ticketNo": k.ticket_no if k else None, "answer": k.answer if k else None, "reopenCount": k.reopen_count if k else 0,
                     "incident": {"incidentNo": incident.incident_no, "title": incident.title, "status": incident.status, "etaAt": incident.eta_at} if incident else None})
        if public:
            continue
        item.update({"priority": k.priority if k else (kind.priority if kind else "MEDIUM"), "emergency": bool(k and k.emergency), "onSite": k.on_site if k else True,
                     "respondDueAt": k.respond_due_at if k else None, "respondedAt": k.responded_at if k else None,
                     "respondLate": bool(k and k.respond_due_at and c.status == "OPEN" and now > k.respond_due_at),
                     "identifiedBy": k.identified_by if k else None, "crewName": crews.get(k.crew_id or "") if k else None,
                     "possibleRepeatOf": numbers.get(k.possible_duplicate_id or "") if k and not k.duplicate_of_id else None,
                     "joinedTo": numbers.get(k.duplicate_of_id or "") if k else None, "beforePhotoRef": k.before_photo_ref if k else None,
                     "roadCut": bool(k and k.road_cut), "roadNote": k.road_note if k else None, "roadRestoredAt": k.road_restored_at if k else None,
                     "returned": bool(k and k.returned)})
    return items


async def add_work(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, item: Dict) -> Dict:
    """The rest of one complaint, for staff: first steps, materials and the complaints joined to it."""
    kind = (await call_types(db, ctx.tenant_id)).get(item.get("callCode") or "")
    used = (await db.execute(select(WaterCallMaterial).where(WaterCallMaterial.complaint_id == c.id).order_by(WaterCallMaterial.added_at))).scalars().all()
    item["firstSteps"] = kind.first_steps if kind else None
    from app.db.inv_models import InvSlip, InvSlipLine
    slips = dict((await db.execute(select(InvSlipLine.job_row_id, InvSlip.slip_no).join(InvSlip, InvSlip.id == InvSlipLine.slip_id)
                                   .where(InvSlip.tenant_id == ctx.tenant_id, InvSlipLine.job_row_id.in_([m.id for m in used] or [""])))).all())
    item["materials"] = [{"id": m.id, "item": m.item, "quantity": f"{m.quantity.normalize():f}", "unit": m.unit, "addedBy": m.added_by, "addedAt": m.added_at, "slipNo": slips.get(m.id)} for m in used]
    item["joined"] = [{"complaintNo": o.complaint_no, "complainantName": o.complainant_name, "ticketNo": k.ticket_no, "createdAt": o.created_at}
                      for o, k in await joined_to(db, c, open_only=False)]
    return item


def type_dict(t: WaterCallType) -> Dict:
    return {"code": t.code, "complaintType": t.complaint_type, "nameEn": t.name_en, "nameTe": t.name_te, "priority": t.priority, "respondHours": t.respond_hours,
            "resolveHours": t.resolve_hours, "skill": t.skill, "onSite": t.on_site, "firstSteps": t.first_steps, "areaWide": t.area_wide,
            "brings": loads(t.brings_json, []), "isActive": t.is_active}


# ------------------------------------------------------------------------------------------------
# Endpoints: the call-for-service list and the crews
# ------------------------------------------------------------------------------------------------

@router.get("/call-types")
async def list_call_types(search: Optional[str] = Query(None), active: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The call-for-service table: what can be reported, how urgent it is and by when it is fixed."""
    ctx.require("complaint.create")
    rows = [t for t in (await call_types(db, ctx.tenant_id)).values() if t.is_active or not active]
    words = (search or "").strip().lower()
    if words:
        rows = [t for t in rows if words in f"{t.name_en} {t.name_te} {t.code}".lower()]
    return page([type_dict(t) for t in rows[skip:skip + limit]], len(rows), skip, limit)


async def _skill_codes(db: AsyncSession, tenant_id: str) -> List[str]:
    return [s["code"] for s in await get_setting(db, tenant_id, "complaint.skills")]


@router.put("/call-types/{code}")
async def save_call_type(code: str, payload: CallTypeIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dispatch.manage")
    t = (await call_types(db, ctx.tenant_id)).get(code.upper())
    if t is None:
        raise not_found("That kind of call was not found.")
    if payload.skill not in await _skill_codes(db, ctx.tenant_id):
        raise bad_request("Choose the skill from the list.")
    if payload.respond_hours and payload.respond_hours > payload.resolve_hours:
        raise bad_request("The time to reach the place cannot be longer than the time to fix it.")
    old = type_dict(t)
    t.priority, t.respond_hours, t.resolve_hours, t.skill = payload.priority, payload.respond_hours, payload.resolve_hours, payload.skill
    t.on_site, t.first_steps, t.is_active, t.updated_by = payload.on_site, (payload.first_steps or "").strip() or None, payload.is_active, ctx.username
    audit(db, ctx, "CALL_TYPE_CHANGED", "call_type", t.id, old, type_dict(t))
    await db.commit()
    return type_dict(t)


async def _crew_dicts(db: AsyncSession, tenant_id: str, crews: List[WaterCrew]) -> List[Dict]:
    wards, _ = await ward_maps(db, tenant_id)
    users = {u for k in crews for u in [k.lead_username, *loads(k.members_json, [])]}
    names = dict((await db.execute(select(User.username, User.full_name).where(User.username.in_(users)))).all()) if users else {}
    busy = dict((await db.execute(select(WaterCall.crew_id, func.count()).join(WaterComplaint, WaterComplaint.id == WaterCall.complaint_id).where(
        WaterCall.tenant_id == tenant_id, WaterCall.crew_id.is_not(None), WaterComplaint.status != "CLOSED").group_by(WaterCall.crew_id))).all())
    out = []
    for k in crews:
        ids = loads(k.ward_ids_json, [])
        out.append({"id": k.id, "name": k.name, "leadUsername": k.lead_username, "leadName": names.get(k.lead_username) or k.lead_username,
                    "members": loads(k.members_json, []), "skills": loads(k.skills_json, []), "wardIds": ids,
                    "wardNumbers": sorted(wards[w]["wardNumber"] for w in ids if w in wards), "weekdays": loads(k.weekdays_json, []), "startsAt": k.starts_at,
                    "endsAt": k.ends_at, "isActive": k.is_active, "onDuty": on_duty(k), "openJobs": busy.get(k.id, 0)})
    return out


@router.get("/crews")
async def list_crews(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("complaint.work")
    stmt = select(WaterCrew).where(WaterCrew.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterCrew.name.ilike(like), WaterCrew.lead_username.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.order_by(WaterCrew.is_active.desc(), WaterCrew.name).offset(skip).limit(limit))).scalars().all()
    return page(await _crew_dicts(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.get("/crew-options")
async def crew_options(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The skills, and the people who can lead or join a crew."""
    ctx.require("complaint.work")
    people = (await db.execute(select(User.username, User.full_name).where(User.tenant_id == ctx.tenant_id, User.role.in_(sorted(FIELD | OFFICER)),
                                                                           User.is_active.is_(True)).order_by(User.full_name))).all()
    return {"skills": await get_setting(db, ctx.tenant_id, "complaint.skills"), "people": [{"username": u, "name": n or u} for u, n in people]}


async def _save_crew(db: AsyncSession, ctx: WaterContext, k: WaterCrew, payload: CrewIn) -> None:
    if set(payload.skills) - set(await _skill_codes(db, ctx.tenant_id)):
        raise bad_request("Choose the skills from the list.")
    wanted = {payload.lead_username, *payload.members}
    found = set((await db.execute(select(User.username).where(User.tenant_id == ctx.tenant_id, User.username.in_(wanted), User.is_active.is_(True),
                                                              User.role.in_(sorted(FIELD | OFFICER))))).scalars().all())
    if wanted - found:
        raise bad_request("Choose the people from the water section's staff.")
    if payload.ward_ids:
        known = set((await db.execute(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.id.in_(payload.ward_ids)))).scalars().all())
        if set(payload.ward_ids) - known:
            raise bad_request("Choose the wards from the list.")
    name = " ".join(payload.name.split())
    if await db.scalar(select(WaterCrew.id).where(WaterCrew.tenant_id == ctx.tenant_id, func.lower(WaterCrew.name) == name.lower(), WaterCrew.id != k.id)):
        raise conflict("There is already a crew with this name.")
    k.name, k.lead_username, k.members_json = name, payload.lead_username, dumps(sorted(set(payload.members) - {payload.lead_username}))
    k.skills_json, k.ward_ids_json, k.weekdays_json = dumps(sorted(set(payload.skills))), dumps(sorted(set(payload.ward_ids))), dumps(payload.weekdays)
    k.starts_at, k.ends_at, k.is_active, k.updated_by = payload.starts_at, payload.ends_at, payload.is_active, ctx.username


@router.post("/crews", status_code=201)
async def add_crew(payload: CrewIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dispatch.manage")
    k = WaterCrew(tenant_id=ctx.tenant_id, id=None)
    await _save_crew(db, ctx, k, payload)
    db.add(k)
    await db.flush()
    audit(db, ctx, "CREW_ADDED", "crew", k.id, None, payload.model_dump())
    await db.commit()
    return (await _crew_dicts(db, ctx.tenant_id, [k]))[0]


@router.put("/crews/{crew_id}")
async def change_crew(crew_id: str, payload: CrewIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dispatch.manage")
    k = await db.scalar(select(WaterCrew).where(WaterCrew.id == crew_id, WaterCrew.tenant_id == ctx.tenant_id).with_for_update())
    if k is None:
        raise not_found("That crew was not found.")
    old = (await _crew_dicts(db, ctx.tenant_id, [k]))[0]
    await _save_crew(db, ctx, k, payload)
    audit(db, ctx, "CREW_CHANGED", "crew", k.id, old, payload.model_dump())
    await db.commit()
    return (await _crew_dicts(db, ctx.tenant_id, [k]))[0]


# ------------------------------------------------------------------------------------------------
# Endpoints: triage, field work and the caller's answer
# ------------------------------------------------------------------------------------------------

@router.post("/complaints/{complaint_no}/triage")
async def triage(complaint_no: str, payload: TriageIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The officer corrects what the call is, whose it is and where; joins repeats; sends a crew; or sends back what is not Water's."""
    ctx.require("complaint.work" if payload.action == "RETURN" else "dispatch.manage")
    c = await load_complaint(db, ctx, complaint_no, for_update=True)
    ctx.ensure_scope(c.ward_id)
    if c.status == "CLOSED":
        raise bad_request("Complaint is already closed.")
    call = await call_of(db, c)
    a, remark = payload.action, (payload.remark or "").strip()

    if a == "SET_CALL":
        kind = (await call_types(db, ctx.tenant_id)).get((payload.call_code or "").upper())
        if kind is None or not kind.is_active:
            raise bad_request("Choose what it is from the list.")
        await set_kind(db, ctx, c, call, kind)
        message = f"Now \u201c{kind.name_en}\u201d"
    elif a == "IDENTIFY":
        conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id,
                                                             WaterConnection.consumer_no == (payload.consumer_no or "").strip().upper()))
        if conn is None:
            raise bad_request("No connection has that consumer number.")
        c.connection_id, call.identified_by = conn.id, "STAFF"
        if c.latitude is None:
            c.latitude, c.longitude = conn.latitude, conn.longitude
            await _mark(db, c, call, ctx.username)
        remark = f"Consumer {conn.consumer_no}, {conn.consumer_name}"
        message = f"It is about {conn.consumer_no}"
    elif a == "LINK":
        parent = await load_complaint(db, ctx, payload.complaint_no or "")
        if parent.id == c.id or parent.status == "CLOSED":
            raise bad_request("Choose another complaint that is still open.")
        if (await call_of(db, parent)).duplicate_of_id:
            raise bad_request(f"{parent.complaint_no} is itself joined to another complaint.")
        for _, k in await joined_to(db, c):
            k.duplicate_of_id = parent.id
        call.duplicate_of_id = parent.id
        c.assigned_to, call.crew_id = parent.assigned_to, (await call_of(db, parent)).crew_id
        remark = f"The same problem as {parent.complaint_no}"
        timeline(db, ctx, "complaint", parent.id, "JOINED", f"{c.complaint_no} reported the same problem")
        message = f"Joined to {parent.complaint_no}; it is closed together with it"
    elif a == "UNLINK":
        if not call.duplicate_of_id:
            raise bad_request("This complaint is not joined to another.")
        call.duplicate_of_id = call.possible_duplicate_id = None
        remark, message = "Not the same problem", "This complaint stands on its own again"
    elif a == "DISPATCH":
        crew = await db.scalar(select(WaterCrew).where(WaterCrew.id == (payload.crew_id or ""), WaterCrew.tenant_id == ctx.tenant_id, WaterCrew.is_active.is_(True)))
        if crew is None:
            raise bad_request("Choose the crew to send.")
        call.crew_id, c.assigned_to = crew.id, crew.lead_username
        remark = f"{crew.name}{'' if on_duty(crew) else ' (off duty now)'}{': ' + remark if remark else ''}"
        await notify(db, ctx.tenant_id, recipient=crew.lead_username, channel="IN_APP", template="JOB_SENT", ref_no=c.complaint_no,
                     message_en=f"Complaint {c.complaint_no} is with your crew, to be fixed by {when_text(c.sla_due_at)}.",
                     message_te=f"ఫిర్యాదు {c.complaint_no} మీ బృందానికి ఇవ్వబడింది.")
        await tell_desk(db, c, call, "ASSIGNED", ctx.username, person=crew.lead_username, remark=crew.name)
        message = f"Sent to {crew.name}"
    elif a == "SET_PLACE":
        if payload.latitude is None or payload.longitude is None:
            raise bad_request("Mark the right place on the map.")
        if len(remark) < 5:
            raise bad_request("Say why the place is changed (5 letters or more).")
        c.latitude, c.longitude = payload.latitude, payload.longitude
        await _mark(db, c, call, ctx.username)
        await tell_desk(db, c, call, "PLACE", ctx.username, lat=c.latitude, lng=c.longitude, remark=remark)
        message = "Place corrected"
    else:  # RETURN
        if not call.ticket_no:
            raise bad_request("This complaint was made to Water directly. Close it with a note, and tell the person where to go.")
        if len(remark) < 5:
            raise bad_request("Say why it is not Water's work (5 letters or more). The grievance desk reads it.")
        now = utcnow()
        c.status, c.closed_at, c.closed_by, c.closing_remark = "CLOSED", now, ctx.username, f"Sent back to the grievance desk: {remark}"
        call.returned, call.answer = True, None
        await tell_desk(db, c, call, "RETURNED", ctx.username, remark=remark)
        message = "Sent back to the grievance desk"
    timeline(db, ctx, "complaint", c.id, a, remark or None)
    audit(db, ctx, f"COMPLAINT_{a}", "complaint", c.id, None, payload.model_dump(exclude_none=True))
    await db.commit()
    return {"message": message, "complaintNo": c.complaint_no, "status": c.status}


async def set_kind(db: AsyncSession, ctx: WaterContext, c: WaterComplaint, call: WaterCall, kind: WaterCallType) -> None:
    """Another line of the table: urgency, time limit and skill follow it, and an emergency is raised at once."""
    was = call.emergency
    c.complaint_type = kind.complaint_type
    call.call_code, call.priority, call.emergency, call.skill, call.on_site = kind.code, kind.priority, kind.priority == EMERGENCY, kind.skill, kind.on_site
    start = utcnow() if call.reopen_count else c.created_at
    call.respond_due_at = start + datetime.timedelta(hours=kind.respond_hours) if kind.respond_hours else None
    due = start + datetime.timedelta(hours=kind.resolve_hours)
    c.sla_due_at = min(due, c.sla_due_at) if call.ticket_no else due  # the citizen has been told a date; it is not put off
    crew = await crew_for(db, c.tenant_id, c.ward_id, kind.skill)
    if crew and c.status == "OPEN":
        call.crew_id, c.assigned_to = crew.id, crew.lead_username
    if call.emergency and not was:
        await _alarm(db, c, kind.name_en)
    await _mark(db, c, call, ctx.username)
    await tell_desk(db, c, call, "DUE", ctx.username, due_at=c.sla_due_at)


async def _mark(db: AsyncSession, c: WaterComplaint, call: WaterCall, by: str) -> None:
    """A leak or burst is also marked on the pipe network (losses.py)."""
    from .losses import mark_leak
    await mark_leak(db, c, call, by)


@router.post("/complaints/{complaint_no}/materials", status_code=201)
async def add_material(complaint_no: str, payload: MaterialIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("complaint.work")
    c = await load_complaint(db, ctx, complaint_no)
    ctx.ensure_scope(c.ward_id)
    if c.status == "CLOSED":
        raise bad_request("Complaint is already closed.")
    m = WaterCallMaterial(tenant_id=ctx.tenant_id, complaint_id=c.id, item=" ".join(payload.item.split()), quantity=payload.quantity, unit=payload.unit.strip(), added_by=ctx.username)
    db.add(m)
    timeline(db, ctx, "complaint", c.id, "MATERIAL", f"{m.item}: {payload.quantity} {m.unit}")
    await db.commit()
    return {"message": "Material added", "id": m.id}


@router.delete("/complaints/{complaint_no}/materials/{material_id}")
async def remove_material(complaint_no: str, material_id: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("complaint.work")
    c = await load_complaint(db, ctx, complaint_no)
    ctx.ensure_scope(c.ward_id)
    from app.api.v1.inv.issues import from_stores
    slip = await from_stores(db, ctx.tenant_id, material_id)
    if slip:
        raise bad_request(f"This came from the stores on slip {slip}. Take back what was not used at the store, and it leaves the list.")
    m = await db.scalar(select(WaterCallMaterial).where(WaterCallMaterial.id == material_id, WaterCallMaterial.complaint_id == c.id))
    if m is None:
        raise not_found("That line was not found.")
    if c.status == "CLOSED":
        raise bad_request("Complaint is already closed.")
    timeline(db, ctx, "complaint", c.id, "MATERIAL_REMOVED", f"{m.item}: {m.quantity} {m.unit}")
    await db.delete(m)
    await db.commit()
    return {"message": "Line removed"}


@router.post("/complaints/{complaint_no}/road")
async def road_repair(complaint_no: str, payload: RoadIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The road was cut for the job, and later that it is repaired. It may be repaired after the complaint is closed."""
    ctx.require("complaint.work")
    c = await load_complaint(db, ctx, complaint_no, for_update=True)
    ctx.ensure_scope(c.ward_id)
    call = await call_of(db, c)
    note = (payload.note or "").strip()
    if payload.restored:
        if not call.road_cut:
            raise bad_request("No road was cut for this job.")
        call.road_restored_at, call.road_restored_by = utcnow(), ctx.username
        timeline(db, ctx, "complaint", c.id, "ROAD_REPAIRED", note or None)
        message = "Road repair recorded"
    else:
        if payload.cut and len(note) < 5:
            raise bad_request("Say where the road is cut and how much (5 letters or more).")
        call.road_cut, call.road_note = payload.cut, note or None
        call.road_restored_at = call.road_restored_by = None
        timeline(db, ctx, "complaint", c.id, "ROAD_CUT" if payload.cut else "ROAD_NOT_CUT", note or None)
        message = "The road is on the list to repair" if payload.cut else "No road to repair"
    audit(db, ctx, "COMPLAINT_ROAD", "complaint", c.id, None, payload.model_dump())
    await db.commit()
    return {"message": message}


@router.post("/complaints/{complaint_no}/answer")
async def answer(complaint_no: str, payload: CallAnswer, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The person who called says whether it is fixed; not fixed opens it again."""
    ctx.require("complaint.create")
    c = await load_complaint(db, ctx, complaint_no, for_update=True)
    if ctx.roles <= CITIZEN and c.created_by != ctx.username:
        raise not_found(f"Complaint {complaint_no} not found.")
    call = await call_of(db, c)
    if call.ticket_no:
        raise bad_request(f"This came through Grievance as {call.ticket_no}. Answer there.")
    days = float(await get_setting(db, ctx.tenant_id, "complaint.reopenDays"))
    if c.status != "CLOSED" or call.answer not in ("WAITING", None) or utcnow() > c.closed_at + datetime.timedelta(days=days):
        raise bad_request(f"Only a complaint closed in the last {days:g} days, and not yet answered about, can be answered.")
    remark = (payload.remark or "").strip()
    if payload.fixed:
        call.answer, call.answered_at = "FIXED", utcnow()
        timeline(db, ctx, "complaint", c.id, "CONFIRMED", remark or "The person says it is fixed")
        message = "Thank you. The complaint stays closed."
    else:
        if len(remark) < 5:
            raise bad_request("Say what is still wrong (5 letters or more).")
        await reopen_call(db, ctx, c, remark)
        message = "The complaint is open again and with the water officer."
    audit(db, ctx, "COMPLAINT_ANSWER", "complaint", c.id, None, payload.model_dump())
    await db.commit()
    return {"message": message, "complaintNo": c.complaint_no, "status": c.status}


# ------------------------------------------------------------------------------------------------
# What the Grievance desk asks for (I-08)
# ------------------------------------------------------------------------------------------------

async def _from_desk(db: AsyncSession, tenant_id: str, ref: str) -> Tuple[Optional[WaterComplaint], Optional[WaterCall]]:
    c = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == tenant_id, WaterComplaint.complaint_no == ref).with_for_update())
    return (c, await call_of(db, c)) if c else (None, None)


async def desk_reopened(db: AsyncSession, tenant_id: str, ref: str, reason: str, due_at: datetime.datetime) -> None:
    c, _ = await _from_desk(db, tenant_id, ref)
    if c and c.status == "CLOSED":
        await reopen_call(db, desk_context(tenant_id), c, reason, due_at)


async def desk_withdrew(db: AsyncSession, tenant_id: str, ref: str, reason: str) -> None:
    c, call = await _from_desk(db, tenant_id, ref)
    if c and c.status != "CLOSED":
        c.status, c.closed_at, c.closed_by, c.closing_remark = "CLOSED", utcnow(), "grievance desk", reason
        call.returned, call.answer = True, None
        for _, k in await joined_to(db, c):  # they were waiting on this one; each stands on its own again
            k.duplicate_of_id = None
        timeline(db, tenant_id, "complaint", c.id, "WITHDRAWN", reason, actor="grievance desk")
        await notify(db, tenant_id, recipient=c.assigned_to, channel="IN_APP", template="COMPLAINT_WITHDRAWN", ref_no=c.complaint_no,
                     message_en=f"Complaint {c.complaint_no} is no longer yours: {reason}", message_te=f"ఫిర్యాదు {c.complaint_no} ఉపసంహరించబడింది.")


async def desk_changed(db: AsyncSession, tenant_id: str, ref: str, *, due_at: Optional[datetime.datetime] = None, work_code: Optional[str] = None,
                       lat: Optional[float] = None, lng: Optional[float] = None, ward_id: Optional[str] = None, answer_: Optional[str] = None,
                       level: Optional[int] = None, note: Optional[str] = None) -> None:
    """A new date, kind or place set by the desk, or the citizen's answer given there."""
    c, call = await _from_desk(db, tenant_id, ref)
    if c is None:
        return
    if due_at is not None:
        c.sla_due_at = due_at
    if work_code and work_code != call.call_code:  # after the date: a more urgent kind brings it forward
        kind = (await call_types(db, tenant_id)).get(work_code)
        if kind:
            await set_kind(db, desk_context(tenant_id), c, call, kind)
    if lat is not None and lng is not None:
        c.latitude, c.longitude = lat, lng
    if ward_id:
        c.ward_id = ward_id
    if answer_:
        call.answer, call.answered_at = answer_, utcnow()
    if level is not None:
        c.escalation_level = max(c.escalation_level, level)
    if note:
        timeline(db, tenant_id, "complaint", c.id, "DESK", note, actor="grievance desk")
