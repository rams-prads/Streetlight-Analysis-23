"""
Supply times and planned shutdowns (SRS WTR-FR-025): each DMA or pressure zone has a published timetable, and the people of an area
are told before their water is stopped, when that changes, and when it is back.
"""
import datetime
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterConnection, utcnow
from app.db.water_network_models import WaterArea, WaterConnectionPlace, WaterShutdown, WaterSupplyTime
from app.schemas.water_network import ShutdownChange, ShutdownIn, SupplyIn
from .calls import when_text
from .common import (
    BUSINESS_UTC_OFFSET, WaterAPIRoute, WaterContext, audit, bad_request, dumps, get_setting, loads, new_doc_no, not_found, notify, page, paginate, to_utc_naive, today,
    ward_maps, water_context,
)
from .network import area_brief, areas_of, chosen_areas, names, people_in, wards_of

router = APIRouter(route_class=WaterAPIRoute, prefix="/supply")

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAYS_TE = ("సోమ", "మంగళ", "బుధ", "గురు", "శుక్ర", "శని", "ఆది")


async def tell(db: AsyncSession, tenant_id: str, areas: List[WaterArea], template: str, ref: str, en: str, te: str, key: Optional[str] = None,
               except_dmas: Iterable[str] = ()) -> int:
    """One message to everybody served in the areas."""
    to = await people_in(db, tenant_id, areas, wards_of(areas), except_dmas)
    for mobile, conn_id in to.items():
        await notify(db, tenant_id, recipient=mobile, template=template, ref_no=ref, connection_id=conn_id, message_en=en, message_te=te,
                     dedupe_key=f"{key}:{mobile}" if key else None)
    return len(to)


# ------------------------------------------------------------------------------------------------
# Supply times
# ------------------------------------------------------------------------------------------------

def _days_text(days: List[int], labels) -> str:
    return ("Every day" if labels is DAYS else "ప్రతిరోజు") if len(days) == 7 else ", ".join(labels[d] for d in days)


def times_text(rows: List[Dict[str, Any]], labels=DAYS) -> str:
    return "; ".join(f"{_days_text(r['weekdays'], labels)} {r['from']} to {r['to']}" for r in rows)


async def timetables(db: AsyncSession, tenant_id: str, area_ids: List[str], on: Optional[datetime.date] = None) -> Dict[str, WaterSupplyTime]:
    """area -> the timetable in force on the day."""
    on = on or today()
    rows = (await db.execute(select(WaterSupplyTime).where(WaterSupplyTime.tenant_id == tenant_id, WaterSupplyTime.area_id.in_(area_ids or ["__none__"]), WaterSupplyTime.from_date <= on,
                                                           or_(WaterSupplyTime.to_date.is_(None), WaterSupplyTime.to_date >= on)).order_by(WaterSupplyTime.published_at))).scalars().all()
    return {r.area_id: r for r in rows}


def next_supply(rows: List[Dict[str, Any]], stops: List[WaterShutdown], now: Optional[datetime.datetime] = None) -> Optional[Dict[str, Any]]:
    """The supply running now or the next one, leaving out what a planned shutdown takes away. Times are UTC."""
    now = now or utcnow()
    day = (now + BUSINESS_UTC_OFFSET).date()
    found = []
    for ahead in range(-1, 15):
        d = day + datetime.timedelta(days=ahead)
        for r in rows:
            if d.weekday() not in r["weekdays"]:
                continue
            start = datetime.datetime.combine(d, datetime.time.fromisoformat(r["from"])) - BUSINESS_UTC_OFFSET
            end = datetime.datetime.combine(d, datetime.time.fromisoformat(r["to"])) - BUSINESS_UTC_OFFSET
            end += datetime.timedelta(days=1) if end <= start else datetime.timedelta(0)  # runs past midnight
            for s in stops:  # what is left of it before or after a shutdown
                if s.starts_at <= start < s.ends_at:
                    start = s.ends_at
                elif start < s.starts_at < end:
                    end = s.starts_at
            if start < end and end > now:
                found.append((start, end))
    if not found:
        return None
    start, end = min(found)
    return {"startsAt": start, "endsAt": end, "now": start <= now}


async def supply_for(db: AsyncSession, conn: WaterConnection) -> Dict[str, Any]:
    """What a consumer sees about their supply: when it comes, planned shutdowns, and the last water test of their area."""
    from .quality import last_test
    place = await db.get(WaterConnectionPlace, conn.id)
    ids = [x for x in ((place.dma_id, place.zone_id) if place else ()) if x]
    areas = await areas_of(db, conn.tenant_id)
    tables = await timetables(db, conn.tenant_id, ids)
    table = next((tables[i] for i in ids if i in tables), None)
    stops = [s for s in (await db.execute(select(WaterShutdown).where(WaterShutdown.tenant_id == conn.tenant_id, WaterShutdown.status == "PLANNED",
                                                                      WaterShutdown.ends_at > utcnow()).order_by(WaterShutdown.starts_at))).scalars().all()
             if (set(ids) & set(loads(s.area_ids_json, [])) if ids else conn.ward_id in loads(s.ward_ids_json, []))]
    rows = loads(table.rows_json, []) if table else []
    return {"area": area_brief(areas.get(ids[0])) if ids else None, "rows": rows, "note": table.note if table else None, "next": next_supply(rows, stops) if rows else None,
            "shutdowns": [{"shutdownNo": s.shutdown_no, "startsAt": s.starts_at, "endsAt": s.ends_at, "reason": s.reason} for s in stops],
            "lastTest": await last_test(db, conn.tenant_id, ids)}


@router.get("/times")
async def list_times(search: Optional[str] = Query(None), missing: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Every area with its timetable and the next supply. A DMA without its own follows its pressure zone's."""
    ctx.require("network.view")
    A = WaterArea
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, A.is_active.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.code.ilike(like), A.name.ilike(like)))
    everything = (await db.execute(stmt.order_by(A.kind.desc(), A.code))).scalars().all()
    areas = await areas_of(db, ctx.tenant_id)
    tables = await timetables(db, ctx.tenant_id, list(areas))
    own = lambda a: tables.get(a.id) or tables.get(a.parent_id or "")  # noqa: E731
    rows = [a for a in everything if not missing or own(a) is None]
    coming = {t.area_id: t for t in (await db.execute(select(WaterSupplyTime).where(WaterSupplyTime.tenant_id == ctx.tenant_id, WaterSupplyTime.from_date > today(), WaterSupplyTime.to_date.is_(None)))).scalars().all()}
    stops = (await db.execute(select(WaterShutdown).where(WaterShutdown.tenant_id == ctx.tenant_id, WaterShutdown.status == "PLANNED", WaterShutdown.ends_at > utcnow()))).scalars().all()
    items = []
    for a in rows[skip:skip + limit]:
        t, soon = own(a), coming.get(a.id)
        lines = loads(t.rows_json, []) if t else []
        mine = [s for s in stops if {a.id, a.parent_id} & set(loads(s.area_ids_json, []))]
        items.append({"area": {**area_brief(a), "kind": a.kind}, "pressureZone": area_brief(areas.get(a.parent_id or "")), "rows": lines, "text": times_text(lines), "note": t.note if t else None,
                      "fromZone": bool(t and t.area_id != a.id), "fromDate": t.from_date if t else None, "publishedBy": t.published_by if t else None,
                      "publishedAt": t.published_at if t else None, "told": t.told if t else None, "next": next_supply(lines, mine) if lines else None,
                      "coming": {"rows": loads(soon.rows_json, []), "text": times_text(loads(soon.rows_json, [])), "fromDate": soon.from_date} if soon else None})
    return {**page(items, len(rows), skip, limit), "withoutTimes": sum(1 for a in areas.values() if a.kind == "DMA" and own(a) is None)}


@router.post("/times", status_code=201)
async def publish_times(payload: SupplyIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("supply.manage")
    areas = await chosen_areas(db, ctx, payload.area_ids)
    start = payload.from_date or today()
    if start < today():
        raise bad_request("The times can start today or later.")
    rows = [{"weekdays": r.weekdays, "from": r.starts, "to": r.ends} for r in payload.rows]
    if any(r["from"] == r["to"] for r in rows):
        raise bad_request("The supply must start and end at different times.")
    note = (payload.note or "").strip()
    made = []
    for a in areas:
        for old in (await db.execute(select(WaterSupplyTime).where(WaterSupplyTime.area_id == a.id, or_(WaterSupplyTime.to_date.is_(None), WaterSupplyTime.to_date >= start)))).scalars().all():
            old.to_date = start - datetime.timedelta(days=1)
        t = WaterSupplyTime(tenant_id=ctx.tenant_id, area_id=a.id, rows_json=dumps(rows), note=note or None, from_date=start, published_by=ctx.username, published_at=utcnow())
        db.add(t)
        made.append(t)
    await db.flush()
    told = 0
    if payload.tell_people:
        # a zone's times do not touch its DMAs that have their own
        chosen = {a.id for a in areas}
        under = [a.id for a in (await areas_of(db, ctx.tenant_id)).values() if a.parent_id in chosen and a.id not in chosen]
        own = await timetables(db, ctx.tenant_id, under, start)
        told = await tell(db, ctx.tenant_id, areas, "SUPPLY_TIMES", areas[0].code, f"GWMC Water: from {start:%d-%m-%Y} water comes {times_text(rows)}. {note}".strip(),
                          f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {start:%d-%m-%Y} నుండి నీటి సమయాలు: {times_text(rows, DAYS_TE).replace(' to ', '-')}.", except_dmas=own)
        for t in made:
            t.told = told
    audit(db, ctx, "SUPPLY_PUBLISHED", "supply", None, None, {"areas": [a.code for a in areas], "rows": rows, "from": start, "told": told})
    await db.commit()
    return {"message": f"Published for {len(areas)} {'area' if len(areas) == 1 else 'areas'}; {told} people told", "areas": len(areas), "told": told}


# ------------------------------------------------------------------------------------------------
# Planned shutdowns
# ------------------------------------------------------------------------------------------------

async def _shutdown_dicts(db: AsyncSession, tenant_id: str, rows: List[WaterShutdown]) -> List[Dict[str, Any]]:
    areas, (wards, _), now = await areas_of(db, tenant_id, active=False), await ward_maps(db, tenant_id), utcnow()
    out = []
    for s in rows:
        state = s.status if s.status != "PLANNED" else "COMING" if now < s.starts_at else "NOW" if now <= s.ends_at else "NOT_CLOSED"
        out.append({"shutdownNo": s.shutdown_no, "areas": [{**area_brief(areas[i]), "kind": areas[i].kind} for i in loads(s.area_ids_json, []) if i in areas],
                    "wards": [{"wardNumber": wards[w]["wardNumber"], "wardName": wards[w]["wardName"]} for w in loads(s.ward_ids_json, []) if w in wards], "startsAt": s.starts_at,
                    "endsAt": s.ends_at, "reason": s.reason, "shortNotice": s.short_notice, "status": s.status, "state": state, "told": s.told, "changes": loads(s.changes_json, []),
                    "createdBy": s.created_by, "createdAt": s.created_at, "closedBy": s.closed_by, "closedAt": s.closed_at})
    return out


@router.get("/shutdowns")
async def list_shutdowns(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("network.view")
    stmt = select(WaterShutdown).where(WaterShutdown.tenant_id == ctx.tenant_id)
    if status:
        stmt = stmt.where(WaterShutdown.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterShutdown.shutdown_no.ilike(like), WaterShutdown.reason.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((WaterShutdown.status == "PLANNED").desc(), WaterShutdown.starts_at.desc()), skip, limit)
    return {**page(await _shutdown_dicts(db, ctx.tenant_id, [s for (s,) in rows]), total, skip, limit), "noticeHours": await get_setting(db, ctx.tenant_id, "supply.noticeHours")}


async def _check_notice(db: AsyncSession, ctx: WaterContext, start: datetime.datetime, end: datetime.datetime, why: Optional[str]) -> Optional[str]:
    """The reason to keep when people are told later than the rule says."""
    now, hours = utcnow(), float(await get_setting(db, ctx.tenant_id, "supply.noticeHours"))
    if start <= now:
        raise bad_request("A planned shutdown starts in the future. For water that is off now, raise an area incident.")
    if end <= start:
        raise bad_request("The water must come back after it is stopped.")
    if end - start > datetime.timedelta(days=7):
        raise bad_request("A planned shutdown lasts at most 7 days.")
    if start - now >= datetime.timedelta(hours=hours):
        return None
    if len((why or "").strip()) < 5:
        raise bad_request(f"People are to be told {hours:g} hours before. Say why it cannot wait.")
    return why.strip()


@router.post("/shutdowns", status_code=201)
async def plan_shutdown(payload: ShutdownIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("supply.manage")
    areas = await chosen_areas(db, ctx, payload.area_ids)
    start, end = to_utc_naive(payload.starts_at), to_utc_naive(payload.ends_at)
    why = await _check_notice(db, ctx, start, end, payload.short_notice)
    s = WaterShutdown(tenant_id=ctx.tenant_id, shutdown_no=await new_doc_no(db, ctx.tenant_id, "SD", "shutdown"), area_ids_json=dumps([a.id for a in areas]),
                      ward_ids_json=dumps(wards_of(areas)), starts_at=start, ends_at=end, reason=" ".join(payload.reason.split()), short_notice=why, status="PLANNED",
                      created_by=ctx.username, created_at=utcnow())
    db.add(s)
    await db.flush()
    s.told = await tell(db, ctx.tenant_id, areas, "SHUTDOWN_PLANNED", s.shutdown_no,
                        f"GWMC Water: no water in {names(areas)} from {when_text(start)} to {when_text(end)}. {s.reason}. Please store water. ({s.shutdown_no})",
                        f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: {names(areas)}లో {when_text(start)} నుండి {when_text(end)} వరకు నీరు రాదు. ముందుగా నీరు నిల్వ చేసుకోండి. ({s.shutdown_no})")
    audit(db, ctx, "SHUTDOWN_PLANNED", "shutdown", s.id, None, {"shutdownNo": s.shutdown_no, "areas": [a.code for a in areas], "told": s.told})
    await db.commit()
    return (await _shutdown_dicts(db, ctx.tenant_id, [s]))[0]


@router.post("/shutdowns/{shutdown_no}/change")
async def change_shutdown(shutdown_no: str, payload: ShutdownChange, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Moved, called off, or over: everybody told of it hears of the change."""
    ctx.require("supply.manage")
    s = await db.scalar(select(WaterShutdown).where(WaterShutdown.tenant_id == ctx.tenant_id, WaterShutdown.shutdown_no == shutdown_no.strip().upper()).with_for_update())
    if s is None:
        raise not_found(f"Shutdown {shutdown_no} not found.")
    if s.status != "PLANNED":
        raise bad_request(f"{s.shutdown_no} is already {'over' if s.status == 'OVER' else 'called off'}.")
    known = await areas_of(db, ctx.tenant_id, active=False)
    areas, now, note = [known[i] for i in loads(s.area_ids_json, []) if i in known], utcnow(), payload.note.strip()
    if payload.action == "MOVE":
        start, end = to_utc_naive(payload.starts_at) if payload.starts_at else s.starts_at, to_utc_naive(payload.ends_at) if payload.ends_at else s.ends_at
        if (start, end) == (s.starts_at, s.ends_at):
            raise bad_request("Give the new times.")
        if now >= s.starts_at:  # already begun: only its end can move
            if start != s.starts_at or end <= now:
                raise bad_request("It has started: only the time the water comes back can be changed, to one in the future.")
        else:
            s.short_notice = await _check_notice(db, ctx, start, end, note) or s.short_notice
        s.starts_at, s.ends_at = start, end
        en, te = f"now from {when_text(start)} to {when_text(end)}. {note}", f"కొత్త సమయం: {when_text(start)} నుండి {when_text(end)} వరకు."
    elif payload.action == "CANCEL":
        if now >= s.starts_at:
            raise bad_request("It has started. When the water is back, mark it over.")
        s.status, en, te = "CANCELLED", f"called off, water comes as usual. {note}", "రద్దు చేయబడింది, నీరు యథావిధిగా వస్తుంది."
    else:
        if now < s.starts_at:
            raise bad_request("It has not started yet.")
        s.status, en, te = "OVER", f"over, the water is back. {note}", "ముగిసింది, నీరు తిరిగి వచ్చింది."
    if s.status != "PLANNED":
        s.closed_by, s.closed_at = ctx.username, now
    told = await tell(db, ctx.tenant_id, areas, f"SHUTDOWN_{payload.action}", s.shutdown_no, f"GWMC Water, shutdown {s.shutdown_no} in {names(areas)}: {en}",
                      f"జీడబ్ల్యూఎంసీ నీటి సరఫరా, {s.shutdown_no} ({names(areas)}): {te}")
    s.changes_json = dumps([*loads(s.changes_json, []), {"action": payload.action, "note": note, "startsAt": s.starts_at.isoformat(), "endsAt": s.ends_at.isoformat(), "told": told,
                                                         "by": ctx.username, "at": now.isoformat()}])
    audit(db, ctx, f"SHUTDOWN_{payload.action}", "shutdown", s.id, None, payload.model_dump())
    await db.commit()
    return (await _shutdown_dicts(db, ctx.tenant_id, [s]))[0]


async def shutdown_reminders(db: AsyncSession, tenant_id: str) -> int:
    """The day before, once more to people who were told long ago."""
    now, sent, known = utcnow(), 0, await areas_of(db, tenant_id, active=False)
    for s in (await db.execute(select(WaterShutdown).where(WaterShutdown.tenant_id == tenant_id, WaterShutdown.status == "PLANNED", WaterShutdown.starts_at > now,
                                                           WaterShutdown.starts_at <= now + datetime.timedelta(hours=36), WaterShutdown.created_at < now - datetime.timedelta(days=2)))).scalars().all():
        areas = [known[i] for i in loads(s.area_ids_json, []) if i in known]
        await tell(db, tenant_id, areas, "SHUTDOWN_REMINDER", s.shutdown_no, f"GWMC Water, reminder: no water in {names(areas)} from {when_text(s.starts_at)} to {when_text(s.ends_at)}. Please store water.",
                   f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: గుర్తు చేస్తున్నాం, {when_text(s.starts_at)} నుండి {when_text(s.ends_at)} వరకు నీరు రాదు.", key=f"sd:{s.id}:{s.starts_at:%Y%m%d}")
        sent += 1
    return sent
