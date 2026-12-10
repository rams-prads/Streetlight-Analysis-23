"""
Unlicensed trades (TRL-T13) and the monthly verification drive (TRL-T12).

Each night (and whenever the licensing officer asks) the records that say a trade may run at a place are matched by place:
Property Tax's use of each property, read from Module 1, and the outside feeds (power connections, street survey photos,
complaints and online listings). A place where no licence is held becomes a case; the more records agree, the stronger it is.
The officer picks places for the month's drive, which also visits a random sample of low-risk licences; the inspectors report
from the place, and a trade found running is told to apply, with a one-time penalty added to its first fee.
"""
import datetime
import random
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.trl_calc import (SIGNAL_SOURCES, FeeError, licence_year_of, month_end, place_key, rupees, strength,
                               unlicensed_penalty_percent, work_out, year_start)
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (TrlAuditLog, TrlDrive, TrlDriveLapsed, TrlEstablishment, TrlInspection, TrlSignal, TrlSuspect, TrlTradeCategory,
                               TrlTradeClass)
from app.schemas.trl import DrivePlaceIn, SuspectCloseIn

from .common import TrlContext, audit, get_setting, next_number, person_name, trl_context
from .field import inspector_for, inspectors

router = APIRouter()

ACTIVE = ("IN_FORCE", "NOT_RENEWED", "SUSPENDED")
OPEN = ("NEW", "IN_DRIVE", "NOTICE")
STATUS_TEXT = {"NEW": "Not visited", "IN_DRIVE": "In the drive", "NOTICE": "Told to apply", "LICENSED": "Licensed", "CLOSED": "Closed"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


def _month_label(month: str) -> str:
    y, m = month.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def est_key(est: TrlEstablishment) -> str:
    return place_key(est.ward_id, est.door_no, est.road_name, est.property_upin)


# ------------------------------------------------------------------------------------------------
# The match
# ------------------------------------------------------------------------------------------------

async def _property_keys(db: AsyncSession, tenant_id: str) -> Dict[str, str]:
    """Ward and door number to the property's key, so a power connection at "2-5-40" meets the property tax record for it."""
    from app.db.ptx_models import PtxProperty
    rows = (await db.execute(select(PtxProperty.ward_id, PtxProperty.door_no, PtxProperty.upin).where(
        PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE"))).all()
    return {place_key(w, d): place_key(w, d, None, u) for w, d, u in rows if d}


async def _property_tax_signals(db: AsyncSession, tenant_id: str, uses: List[str]) -> int:
    """Reads Property Tax again: one signal for each property used as a shop, office or works (I-27)."""
    from app.db.ptx_models import PtxCode, PtxFloor, PtxProperty
    from .licensing import road_from_address
    old = (await db.execute(select(TrlSignal).where(TrlSignal.tenant_id == tenant_id, TrlSignal.source == "PROPERTY_TAX",
                                                    TrlSignal.sample.is_(False)))).scalars().all()
    for s in old:
        await db.delete(s)
    await db.flush()
    names = {c.code: c.name_en for c in (await db.execute(select(PtxCode).where(PtxCode.tenant_id == tenant_id, PtxCode.list_name == "USAGE"))).scalars().all()}
    rows = (await db.execute(select(PtxProperty, PtxFloor.usage_code, PtxFloor.builtup_sqft).join(PtxFloor, PtxFloor.property_id == PtxProperty.id)
                             .where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE", PtxFloor.is_current.is_(True),
                                    PtxFloor.usage_code.in_(uses or [""])))).all()
    by: Dict[str, List] = {}
    for prop, usage, sqft in rows:
        by.setdefault(prop.id, [prop, []])[1].append((usage, sqft))
    now = today()
    for prop, floors in by.values():
        area = int(sum(float(s or 0) for _, s in floors))
        use = " and ".join(sorted({names.get(u, u.capitalize()).lower() for u, _ in floors}))
        db.add(TrlSignal(tenant_id=tenant_id, source="PROPERTY_TAX", ref=prop.upin, place_key=place_key(prop.ward_id, prop.door_no, None, prop.upin),
                         ward_id=prop.ward_id, door_no=prop.door_no, road_name=road_from_address(prop), property_upin=prop.upin,
                         text=f"Assessment {prop.upin} records {area:,} sq ft in {use} use.", seen_on=now, sample=False))
    await db.flush()
    return len(by)


async def run_match(db: AsyncSession, tenant_id: str, actor: str) -> Dict:
    """
    Matches every record by place. A place where a licence is held is left alone, and its open case is marked licensed; any
    other place becomes a case, or its case is brought up to date with the records that now agree.
    """
    settings = await get_setting(db, tenant_id, "unlicensed")
    fresh = await _property_tax_signals(db, tenant_id, settings.get("tradeUses") or [])
    keys = await _property_keys(db, tenant_id)
    licensed: Dict[str, TrlEstablishment] = {}
    for est in (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, TrlEstablishment.status.in_(ACTIVE)))).scalars().all():
        k = est_key(est)
        licensed[keys.get(k, k)] = est
    groups: Dict[str, List[TrlSignal]] = {}
    for s in (await db.execute(select(TrlSignal).where(TrlSignal.tenant_id == tenant_id))).scalars().all():
        groups.setdefault(keys.get(s.place_key, s.place_key), []).append(s)
    existing = {s.place_key: s for s in (await db.execute(select(TrlSuspect).where(TrlSuspect.tenant_id == tenant_id))).scalars().all()}
    now = today()
    created = updated = closed = 0
    year = now.year
    for key, signals in groups.items():
        case = existing.get(key)
        est = licensed.get(key)
        if est is not None:
            if case is not None and case.status in OPEN:
                case.status, case.establishment_id, case.closed_on = "LICENSED", est.id, now
                case.outcome = f"A licence is held here: {est.licence_no}, {est.name}."
                closed += 1
            continue
        present = [c for c in SIGNAL_SOURCES if any(s.source == c for s in signals)]
        # the place as Property Tax writes it, or else the record that gives a road and a door number
        first = next((s for s in signals if s.source == "PROPERTY_TAX" and s.road_name), None) or             sorted(signals, key=lambda s: (not s.road_name, s.door_no is None, s.seen_on))[0]
        hint = next((s for c in ("PHOTO", "ONLINE", "COMPLAINT", "POWER", "PROPERTY_TAX") for s in signals if s.source == c and s.category_id), None)
        sign = next((s.sign_text for s in signals if s.sign_text), None)
        if case is None:
            ref = f"{settings.get('prefix') or 'UL'}-{year}-{await next_number(db, tenant_id, f'suspect-{year}'):04d}"
            case = TrlSuspect(tenant_id=tenant_id, ref_no=ref, place_key=key, ward_id=first.ward_id, found_on=min(s.seen_on for s in signals), status="NEW")
            db.add(case)
            created += 1
        else:
            newer = [s for s in signals if case.closed_on and s.seen_on > case.closed_on]
            if case.status == "CLOSED" and newer:
                case.status, case.closed_on = "NEW", None
                case.outcome = f"Opened again: {len(newer)} new {'record' if len(newer) == 1 else 'records'} since it was closed."
            updated += 1
        case.door_no, case.road_name = first.door_no, first.road_name
        case.property_upin = next((s.property_upin for s in signals if s.property_upin), None) or (key[2:] if key.startswith("P:") else None)
        if hint and case.status in ("NEW", "IN_DRIVE"):
            case.category_id = hint.category_id
        if sign and not case.sign_text:
            case.sign_text = sign
        case.sources, case.score = ",".join(present), len(present)
    db.add(TrlAuditLog(tenant_id=tenant_id, actor=actor, action="MATCH", entity_type="unlicensed", entity_id=None,
                       new_json=dumps({"propertyTax": fresh, "created": created, "licensed": closed})))
    await db.flush()
    return {"places": len(groups), "propertyTax": fresh, "created": created, "updated": updated, "licensed": closed}


# ------------------------------------------------------------------------------------------------
# Reading the cases
# ------------------------------------------------------------------------------------------------

async def _per_unit_categories(db: AsyncSession, tenant_id: str) -> List[str]:
    """Trades charged by the room or bed: hostels and homestays, the "rooms and beds" view."""
    return list((await db.execute(select(TrlTradeCategory.id).join(TrlTradeClass, (TrlTradeClass.code == TrlTradeCategory.class_code) &
                                                                   (TrlTradeClass.tenant_id == TrlTradeCategory.tenant_id))
                                  .where(TrlTradeCategory.tenant_id == tenant_id, TrlTradeClass.basis == "PER_UNIT"))).scalars().all())


async def current_drive(db: AsyncSession, tenant_id: str) -> Optional[TrlDrive]:
    return await db.scalar(select(TrlDrive).where(TrlDrive.tenant_id == tenant_id, TrlDrive.month == f"{today():%Y-%m}"))


@router.get("/unlicensed/summary")
async def unlicensed_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """How many places may be trading without a licence, how strong the cases are, and when the records were last matched."""
    ctx.require("unlicensed.view")
    settings = await get_setting(db, ctx.tenant_id, "unlicensed")
    strong_at = int(settings.get("strongAt") or 3)
    now = today()
    S = TrlSuspect
    rows = (await db.execute(select(S.status, S.score, S.found_on, S.sources, S.updated_at, S.closed_on).where(S.tenant_id == ctx.tenant_id))).all()
    open_ = [r for r in rows if r[0] in OPEN]
    counts = {c: sum(1 for r in open_ if c in r[3].split(",")) for c in SIGNAL_SOURCES}
    names = settings.get("sources") or {}
    kinds = (await db.execute(select(TrlSignal.source, TrlSignal.sample).where(TrlSignal.tenant_id == ctx.tenant_id).distinct())).all()
    sample = {c for c, s in kinds if s}
    live = {c for c, s in kinds if not s}
    matched = await db.scalar(select(func.max(TrlAuditLog.created_at)).where(TrlAuditLog.tenant_id == ctx.tenant_id, TrlAuditLog.action == "MATCH"))
    year_from = year_start(licence_year_of(now))
    return {"open": len(open_), "strong": sum(1 for r in open_ if r[1] >= strong_at), "strongAt": strong_at,
            "foundLast30": sum(1 for r in open_ if r[2] >= now - datetime.timedelta(days=30)),
            "notices": sum(1 for r in open_ if r[0] == "NOTICE"), "inDrive": sum(1 for r in open_ if r[0] == "IN_DRIVE"),
            "licensedThisYear": sum(1 for r in rows if r[0] == "LICENSED" and r[5] and r[5] >= year_from),
            "closedThisYear": sum(1 for r in rows if r[0] == "CLOSED" and r[5] and r[5] >= year_from),
            "sources": [{"code": c, "name": names.get(c, {}).get("name", c), "says": names.get(c, {}).get("says", ""), "open": counts[c],
                         "sample": c in sample, "live": c in live} for c in SIGNAL_SOURCES],
            "matchedAt": matched.replace(tzinfo=datetime.timezone.utc) if matched else None, "today": now,
            "penaltySteps": settings.get("penaltySteps") or [], "replyDays": int(settings.get("replyDays") or 15)}


async def _ward(db: AsyncSession, ward_id: str, cache: Dict):
    if ward_id not in cache:
        cache[ward_id] = await db.get(Ward, ward_id)
    return cache[ward_id]


async def _case_row(db: AsyncSession, s: TrlSuspect, strong_at: int, drive_id: Optional[str], cache: Dict) -> Dict:
    ward = await _ward(db, s.ward_id, cache)
    cat = await db.get(TrlTradeCategory, s.category_id) if s.category_id else None
    return {"ref": s.ref_no, "door": s.door_no, "road": s.road_name, "propertyUpin": s.property_upin,
            "ward": {"id": ward.id, "number": ward.ward_number, "name": ward.ward_name} if ward else None,
            "looksLike": cat.name if cat else None, "signText": s.sign_text, "sources": [c for c in s.sources.split(",") if c], "score": s.score,
            "strength": strength(s.score, strong_at), "status": s.status, "statusText": STATUS_TEXT.get(s.status, s.status), "foundOn": s.found_on,
            "inDrive": bool(drive_id) and s.drive_id == drive_id, "replyBy": s.reply_by, "closedOn": s.closed_on}


@router.get("/unlicensed")
async def list_unlicensed(show: str = Query("open"), ward_id: Optional[str] = Query(None, alias="wardId"), source: Optional[str] = Query(None),
                          search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                          ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """
    The cases, strongest first. `show`: open, strong (enough records agree), stay (rooms and beds), notice (told to apply),
    licensed, closed or all. Search a door number, road, signboard or case number.
    """
    ctx.require("unlicensed.view")
    settings = await get_setting(db, ctx.tenant_id, "unlicensed")
    strong_at = int(settings.get("strongAt") or 3)
    S = TrlSuspect
    stmt = select(S).where(S.tenant_id == ctx.tenant_id)
    if show == "strong":
        stmt = stmt.where(S.status.in_(OPEN), S.score >= strong_at)
    elif show == "stay":
        stmt = stmt.where(S.status.in_(OPEN), S.category_id.in_(await _per_unit_categories(db, ctx.tenant_id) or [""]))
    elif show in ("notice", "licensed", "closed"):
        stmt = stmt.where(S.status == show.upper())
    elif show != "all":
        stmt = stmt.where(S.status.in_(OPEN))
    if ward_id:
        stmt = stmt.where(S.ward_id == ward_id)
    if source in SIGNAL_SOURCES:
        stmt = stmt.where(S.sources.like(f"%{source}%"))
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.outerjoin(Ward, Ward.id == S.ward_id).where(or_(S.door_no.ilike(q), S.road_name.ilike(q), S.sign_text.ilike(q), S.ref_no.ilike(q),
                                                                    Ward.ward_name.ilike(q)))
    order = (S.closed_on.desc(),) if show in ("licensed", "closed") else (S.score.desc(), S.found_on.desc(), S.ref_no)
    rows, total = await paginate(db, stmt.order_by(*order), skip, limit)
    drive = await current_drive(db, ctx.tenant_id)
    cache: Dict = {}
    return page([await _case_row(db, s, strong_at, drive.id if drive else None, cache) for (s,) in rows], total, skip, limit)


async def _case(db: AsyncSession, tenant_id: str, ref: str, *, lock: bool = False) -> TrlSuspect:
    stmt = select(TrlSuspect).where(TrlSuspect.tenant_id == tenant_id, func.upper(TrlSuspect.ref_no) == ref.strip().upper())
    if lock:
        stmt = stmt.with_for_update()
    s = await db.scalar(stmt)
    if s is None:
        raise not_found(f"No case {ref}.")
    return s


async def fee_estimate(db: AsyncSession, s: TrlSuspect) -> Optional[Dict]:
    """About what a licence would cost here a year: the trade it looks like, on the area Property Tax records for the place."""
    if not s.category_id or not s.property_upin:
        return None
    from app.db.ptx_models import PtxFloor, PtxProperty
    from .fees import schedule_on
    cat = await db.get(TrlTradeCategory, s.category_id)
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == s.tenant_id, TrlTradeClass.code == cat.class_code))
    if cls is None or cls.basis == "PER_UNIT":
        return None
    area = await db.scalar(select(func.sum(PtxFloor.builtup_sqft)).join(PtxProperty, PtxProperty.id == PtxFloor.property_id).where(
        PtxProperty.tenant_id == s.tenant_id, PtxProperty.upin == s.property_upin, PtxFloor.is_current.is_(True), PtxFloor.usage_code != "RESIDENTIAL"))
    schedule = await schedule_on(db, s.tenant_id, today())
    if not area or schedule is None:
        return None
    # the road's width, as licences on the same road record it
    width = 0.0
    if cls.basis == "AREA_ROAD":
        width = await db.scalar(select(TrlEstablishment.road_width_ft).where(
            TrlEstablishment.tenant_id == s.tenant_id, TrlEstablishment.ward_id == s.ward_id, TrlEstablishment.road_name == (s.road_name or ""))
            .group_by(TrlEstablishment.road_width_ft).order_by(func.count().desc()).limit(1)) or 0.0
        if not width:
            return None
    try:
        w = work_out(loads(schedule.rules_json, {}), cls.basis, cls.code, area=float(area), width=float(width))
    except FeeError:
        return None
    return {"fee": float(w["total"]), "areaSqft": int(area), "roadWidthFt": width, "trade": cat.name}


@router.get("/unlicensed/{ref}")
async def get_unlicensed(ref: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """One case: which of the five records agree and what each says, what a licence would cost, and the visits so far."""
    ctx.require("unlicensed.view")
    s = await _case(db, ctx.tenant_id, ref)
    settings = await get_setting(db, ctx.tenant_id, "unlicensed")
    strong_at = int(settings.get("strongAt") or 3)
    drive = await current_drive(db, ctx.tenant_id)
    out = await _case_row(db, s, strong_at, drive.id if drive else None, {})
    keys = await _property_keys(db, ctx.tenant_id)
    signals = [x for x in (await db.execute(select(TrlSignal).where(TrlSignal.tenant_id == ctx.tenant_id))).scalars().all()
               if keys.get(x.place_key, x.place_key) == s.place_key]
    names = settings.get("sources") or {}
    out["records"] = [{"code": c, "name": names.get(c, {}).get("name", c), "says": names.get(c, {}).get("says", ""),
                       "items": [{"ref": x.ref, "text": x.text, "seenOn": x.seen_on, "sample": x.sample}
                                 for x in sorted(signals, key=lambda x: x.seen_on, reverse=True) if x.source == c]} for c in SIGNAL_SOURCES]
    steps = settings.get("penaltySteps") or []
    out["penalty"] = {"steps": steps, "replyDays": int(settings.get("replyDays") or 15),
                      "nowPercent": unlicensed_penalty_percent(steps, s.notice_on, today()) if s.notice_on else None}
    out["estimate"] = await fee_estimate(db, s)
    out["outcome"], out["noticeOn"] = s.outcome, s.notice_on
    if s.establishment_id:
        est = await db.get(TrlEstablishment, s.establishment_id)
        out["licence"] = {"licenceNo": est.licence_no, "name": est.name}
    visits = (await db.execute(select(TrlInspection).where(TrlInspection.suspect_id == s.id).order_by(TrlInspection.due_on.desc()))).scalars().all()
    out["visits"] = [{"id": v.id, "dueOn": v.due_on, "doneOn": v.done_on, "status": v.status, "result": v.result, "note": v.note,
                      "inspector": await person_name(db, v.inspector)} for v in visits]
    return out


@router.post("/unlicensed/match")
async def match_now(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Matches the records now, rather than waiting for the night."""
    ctx.require("unlicensed.manage")
    result = await run_match(db, ctx.tenant_id, ctx.username)
    await db.commit()
    parts = [f"{result['places']:,} places checked"]
    if result["created"]:
        parts.append(f"{result['created']} new {'case' if result['created'] == 1 else 'cases'}")
    if result["licensed"]:
        parts.append(f"{result['licensed']} now licensed")
    return {**result, "message": ", ".join(parts) + "."}


@router.post("/unlicensed/{ref}/close")
async def close_case(ref: str, payload: SuspectCloseIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Closes a case without a visit, such as a record that was plainly wrong. A new record at the place opens it again."""
    ctx.require("unlicensed.manage")
    s = await _case(db, ctx.tenant_id, ref, lock=True)
    if s.status not in ("NEW", "NOTICE"):
        raise conflict("This case is with the inspectors in the drive; close it from their report." if s.status == "IN_DRIVE" else "This case is already closed.")
    s.status, s.closed_on, s.drive_id = "CLOSED", today(), None
    s.outcome = f"Closed by {await person_name(db, ctx.username)}: {payload.reason}"
    audit(db, ctx, "CLOSE", "unlicensed", s.id, None, {"reason": payload.reason})
    await db.commit()
    return {"message": f"Case {s.ref_no} is closed."}


# ------------------------------------------------------------------------------------------------
# The monthly drive
# ------------------------------------------------------------------------------------------------

async def drive_lapsed(db: AsyncSession, drive: TrlDrive) -> List[TrlEstablishment]:
    """The licences not renewed picked into this drive from the City Map, still not renewed."""
    E, L = TrlEstablishment, TrlDriveLapsed
    return list((await db.execute(select(E).join(L, L.establishment_id == E.id).where(L.drive_id == drive.id, E.status == "NOT_RENEWED")
                                  .order_by(E.licence_no))).scalars().all())


async def _drive_view(db: AsyncSession, tenant_id: str, drive: Optional[TrlDrive], month: str) -> Dict:
    settings = await get_setting(db, tenant_id, "drive")
    team = await inspectors(db, tenant_id)
    names = dict(team)
    out = {"month": month, "monthLabel": _month_label(month), "status": drive.status if drive else "PLANNING", "driveNo": drive.drive_no if drive else None,
           "dueOn": drive.due_on if drive else month_end(datetime.date(int(month[:4]), int(month[5:]), 1)),
           "sampleSize": drive.sample_size if drive and drive.status == "SENT" else int(settings.get("sampleSize") or 0),
           "sentOn": drive.sent_on if drive else None, "places": 0, "lapsed": 0, "byInspector": [{"name": n, "visits": 0} for _, n in team]}
    if drive is None:
        return out
    if drive.status == "SENT":
        visits = (await db.execute(select(TrlInspection).where(TrlInspection.drive_id == drive.id))).scalars().all()
        by: Dict[str, Dict] = {}
        for v in visits:
            b = by.setdefault(v.inspector, {"name": names.get(v.inspector) or await person_name(db, v.inspector), "visits": 0, "done": 0})
            b["visits"] += 1
            b["done"] += v.status == "DONE"
        places = [v for v in visits if v.kind == "DRIVE_PLACE"]
        lapsed = [v for v in visits if v.kind == "DRIVE_LAPSED"]
        out.update({"lapsed": len(lapsed), "stillTrading": sum(1 for v in lapsed if v.result == "TRADING"), "places": len(places), "visits": len(visits), "done": sum(1 for v in visits if v.status == "DONE"),
                    "trading": sum(1 for v in places if v.result == "TRADING"), "closed": sum(1 for v in places if v.result in ("NOT_A_TRADE", "NOT_FOUND")),
                    "findings": sum(1 for v in visits if v.kind == "DRIVE_SAMPLE" and v.findings),
                    "byInspector": sorted(by.values(), key=lambda b: b["name"])})
        return out
    picked = (await db.execute(select(TrlSuspect).where(TrlSuspect.drive_id == drive.id, TrlSuspect.status == "NEW"))).scalars().all()
    beats = await get_setting(db, tenant_id, "inspection.beats") or {}
    lapsed = await drive_lapsed(db, drive)
    by_name: Dict[str, int] = {}
    for x in [*picked, *lapsed]:
        who = await inspector_for(db, tenant_id, x.ward_id, team=team, beats=beats)
        by_name[who] = by_name.get(who, 0) + 1
    out.update({"places": len(picked), "lapsed": len(lapsed), "byInspector": [{"name": names.get(u, u), "visits": by_name.get(u, 0)} for u, _ in team]})
    return out


@router.get("/drives/current")
async def get_current_drive(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """This month's drive: the places picked so far by inspector, or once sent, how the visits are going."""
    ctx.require("unlicensed.view")
    return await _drive_view(db, ctx.tenant_id, await current_drive(db, ctx.tenant_id), f"{today():%Y-%m}")


@router.post("/drives/current/places")
async def drive_place(payload: DrivePlaceIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Adds a place to this month's drive, or takes it out, until the drive is sent."""
    ctx.require("unlicensed.manage")
    now = today()
    month = f"{now:%Y-%m}"
    drive = await current_drive(db, ctx.tenant_id)
    if drive is not None and drive.status == "SENT":
        raise conflict(f"The {_month_label(month)} drive is already with the inspectors. Add the place to next month's drive.")
    s = await _case(db, ctx.tenant_id, payload.ref, lock=True)
    if s.status != "NEW":
        raise conflict("Only a place not yet visited can go into the drive.")
    if drive is None:
        if not payload.add:
            return await _drive_view(db, ctx.tenant_id, None, month)
        drive = TrlDrive(tenant_id=ctx.tenant_id, drive_no=f"DR-{month}", month=month, status="PLANNING", due_on=month_end(now), created_by=ctx.username)
        db.add(drive)
        await db.flush()
    s.drive_id = drive.id if payload.add else None
    await db.commit()
    return await _drive_view(db, ctx.tenant_id, drive, month)


@router.post("/drives/current/send")
async def send_drive(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Sends the drive to the inspectors' phones: a visit to each place picked, and a visit to a random sample of low-risk licences
    not inspected in the last year, each to the inspector whose beat it is in, due by the month's end.
    """
    ctx.require("unlicensed.manage")
    now = today()
    month = f"{now:%Y-%m}"
    drive = await db.scalar(select(TrlDrive).where(TrlDrive.tenant_id == ctx.tenant_id, TrlDrive.month == month).with_for_update())
    if drive is None or drive.status != "PLANNING":
        raise conflict("This month's drive is already sent." if drive else "Add places to the drive first.")
    picked = (await db.execute(select(TrlSuspect).where(TrlSuspect.drive_id == drive.id, TrlSuspect.status == "NEW"))).scalars().all()
    lapsed = await drive_lapsed(db, drive)
    if not picked and not lapsed:
        raise bad_request("Add places to the drive first.")
    team = await inspectors(db, ctx.tenant_id)
    if not team:
        raise conflict("The city has no licensing inspectors to send the drive to.")
    beats = await get_setting(db, ctx.tenant_id, "inspection.beats") or {}
    settings = await get_setting(db, ctx.tenant_id, "drive")
    due = drive.due_on
    for s in picked:
        who = await inspector_for(db, ctx.tenant_id, s.ward_id, team=team, beats=beats)
        db.add(TrlInspection(tenant_id=ctx.tenant_id, kind="DRIVE_PLACE", suspect_id=s.id, drive_id=drive.id, ward_id=s.ward_id, risk="LOW",
                             due_on=due, inspector=who, status="DUE", created_by=ctx.username))
        s.status = "IN_DRIVE"
    risks = dict((await db.execute(select(TrlTradeCategory.id, TrlTradeCategory.risk).where(TrlTradeCategory.tenant_id == ctx.tenant_id))).all())
    for e in lapsed:
        who = await inspector_for(db, ctx.tenant_id, e.ward_id, team=team, beats=beats)
        db.add(TrlInspection(tenant_id=ctx.tenant_id, kind="DRIVE_LAPSED", establishment_id=e.id, drive_id=drive.id, ward_id=e.ward_id,
                             risk=risks.get(e.category_id, "LOW"), due_on=due, inspector=who, status="DUE", created_by=ctx.username))
    # the sample: low-risk licences in force with no visit in the last year and none set
    E, C, I = TrlEstablishment, TrlTradeCategory, TrlInspection
    year_ago = now - datetime.timedelta(days=365)
    seen = select(I.establishment_id).where(I.tenant_id == ctx.tenant_id, I.establishment_id.is_not(None),
                                            or_(I.status == "DUE", (I.status == "DONE") & (I.done_on >= year_ago)))
    pool = (await db.execute(select(E.id, E.ward_id, C.risk).join(C, C.id == E.category_id).where(
        E.tenant_id == ctx.tenant_id, E.status == "IN_FORCE", C.risk.in_(settings.get("sampleRisks") or ["LOW"]), E.id.not_in(seen))
        .order_by(E.licence_no))).all()
    size = min(int(settings.get("sampleSize") or 0), len(pool))
    sample = random.Random(drive.id).sample(pool, size) if size else []
    for est_id, ward_id, risk in sample:
        who = await inspector_for(db, ctx.tenant_id, ward_id, team=team, beats=beats)
        db.add(TrlInspection(tenant_id=ctx.tenant_id, kind="DRIVE_SAMPLE", establishment_id=est_id, drive_id=drive.id, ward_id=ward_id, risk=risk,
                             due_on=due, inspector=who, status="DUE", created_by=ctx.username))
    drive.status, drive.sent_on, drive.sent_by, drive.sample_size = "SENT", now, ctx.username, size
    audit(db, ctx, "SEND", "drive", drive.id, None, {"places": len(picked), "lapsed": len(lapsed), "sample": size})
    await db.commit()
    view = await _drive_view(db, ctx.tenant_id, drive, month)
    parts = [f"{len(picked)} {'place' if len(picked) == 1 else 'places'}"]
    if lapsed:
        parts.append(f"{len(lapsed)} {'licence' if len(lapsed) == 1 else 'licences'} not renewed")
    parts.append(f"{size} licences picked at random")
    return {**view, "message": f"{len(picked) + len(lapsed) + size} visits are on the inspectors' phones: {', '.join(parts[:-1])} "
                               f"and {parts[-1]}, due by {_day(due)}."}


@router.get("/drives")
async def list_drives(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(12, ge=1, le=100),
                      ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Drives sent, newest first, with what each found."""
    ctx.require("unlicensed.view")
    stmt = select(TrlDrive).where(TrlDrive.tenant_id == ctx.tenant_id, TrlDrive.status == "SENT")
    if search and search.strip():
        stmt = stmt.where(TrlDrive.month.ilike(f"%{search.strip()}%") | TrlDrive.drive_no.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(TrlDrive.month.desc()), skip, limit)
    return page([await _drive_view(db, ctx.tenant_id, d, d.month) for (d,) in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# When the trade applies: the penalty on its first fee, and the case closed when the licence issues
# ------------------------------------------------------------------------------------------------

async def penalty_for(db: AsyncSession, tenant_id: str, ward_id: str, door_no: Optional[str], road: Optional[str], upin: Optional[str],
                      fee: Decimal) -> Optional[Dict]:
    """
    A place told to apply after being found trading without a licence pays a one-time penalty on the year's fee, by how long
    it took to apply. Nothing for a place never found trading.
    """
    keys = await _property_keys(db, tenant_id)
    key = place_key(ward_id, door_no, road, upin)
    key = keys.get(key, key)
    s = await db.scalar(select(TrlSuspect).where(TrlSuspect.tenant_id == tenant_id, TrlSuspect.place_key == key, TrlSuspect.status == "NOTICE"))
    if s is None:
        return None
    settings = await get_setting(db, tenant_id, "unlicensed")
    percent = unlicensed_penalty_percent(settings.get("penaltySteps") or [], s.notice_on, today())
    return {"suspect": s, "percent": percent, "amount": rupees(fee * percent / 100)}


async def licensed_at(db: AsyncSession, est: TrlEstablishment, application_id: Optional[str]) -> Optional[TrlSuspect]:
    """A licence issued at a place on the list closes its case."""
    s = None
    if application_id:
        s = await db.scalar(select(TrlSuspect).where(TrlSuspect.application_id == application_id))
    if s is None:
        keys = await _property_keys(db, est.tenant_id)
        k = est_key(est)
        s = await db.scalar(select(TrlSuspect).where(TrlSuspect.tenant_id == est.tenant_id, TrlSuspect.place_key == keys.get(k, k),
                                                     TrlSuspect.status.in_(OPEN)))
    if s is not None:
        s.status, s.establishment_id, s.closed_on = "LICENSED", est.id, today()
        s.outcome = (s.outcome + " " if s.outcome else "") + f"Licence {est.licence_no} issued {_day(today())}."
    return s
