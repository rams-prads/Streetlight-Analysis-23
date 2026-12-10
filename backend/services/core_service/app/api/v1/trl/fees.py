"""
Fee set-up (TRL-T05): fee classes, the trades in each class, fee schedules with the date each takes effect, and the
calculator that works out any trade's fee. A schedule that has started is never changed, so a fee once charged always
matches the rules it was charged on; new rates come in as a new schedule from a date.
"""
import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.trl_calc import (
    FeeError, band_labels, concession_applies, licence_year_of, scale_labels, validate_rules, work_out, working_json, year_label,
)
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment, TrlFeeSchedule, TrlTradeCategory, TrlTradeClass
from app.schemas.trl import CategoryCreate, CategoryUpdate, ScheduleSave, TradeClassCreate, TradeClassUpdate

from .common import TrlContext, audit, trl_context

router = APIRouter()

BASIS_TEXT = {"AREA_ROAD": "Area and road width", "AREA_SCALE": "Area and size of the unit", "PER_UNIT": "Per bed or room"}


# ------------------------------------------------------------------------------------------------
# Fee classes
# ------------------------------------------------------------------------------------------------

def class_dict(c: TrlTradeClass, trades: int = 0) -> Dict:
    return {"id": c.id, "code": c.code, "name": c.name, "basis": c.basis, "basisText": BASIS_TEXT.get(c.basis, c.basis), "unit": c.unit,
            "examples": c.examples, "displayOrder": c.display_order, "isActive": c.is_active, "trades": trades}


async def class_map(db: AsyncSession, tenant_id: str, active_only: bool = False) -> Dict[str, TrlTradeClass]:
    stmt = select(TrlTradeClass).where(TrlTradeClass.tenant_id == tenant_id)
    if active_only:
        stmt = stmt.where(TrlTradeClass.is_active.is_(True))
    return {c.code: c for c in (await db.execute(stmt.order_by(TrlTradeClass.display_order, TrlTradeClass.code))).scalars().all()}


async def _trade_counts(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for code, active in (await db.execute(select(TrlTradeCategory.class_code, TrlTradeCategory.is_active)
                                          .where(TrlTradeCategory.tenant_id == tenant_id))).all():
        if active:
            counts[code] = counts.get(code, 0) + 1
    return counts


@router.get("/classes")
async def list_classes(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The city's fee classes, in the order the fee schedule lists them."""
    ctx.require("fees.view")
    stmt = select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlTradeClass.code.ilike(like), TrlTradeClass.name.ilike(like), TrlTradeClass.examples.ilike(like)))
    if active_only:
        stmt = stmt.where(TrlTradeClass.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(TrlTradeClass.display_order, TrlTradeClass.code), skip, limit)
    counts = await _trade_counts(db, ctx.tenant_id)
    return page([class_dict(c, counts.get(c.code, 0)) for (c,) in rows], total, skip, limit)


def _unit_for(basis: str, unit: Optional[str]) -> Optional[str]:
    if basis != "PER_UNIT":
        return None
    unit = (unit or "").strip().lower()
    if not unit:
        raise bad_request("Say what is counted for this class, such as bed or room.")
    return unit


@router.post("/classes", status_code=201)
async def create_class(body: TradeClassCreate, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fees.manage")
    code = body.code.upper()
    if await db.scalar(select(TrlTradeClass.id).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == code)):
        raise conflict(f"There is already a class {code}.")
    last = await db.scalar(select(TrlTradeClass.display_order).where(TrlTradeClass.tenant_id == ctx.tenant_id)
                           .order_by(TrlTradeClass.display_order.desc()).limit(1)) or 0
    row = TrlTradeClass(tenant_id=ctx.tenant_id, code=code, name=body.name, basis=body.basis, unit=_unit_for(body.basis, body.unit),
                        examples=body.examples or None, display_order=last + 1)
    db.add(row)
    await db.flush()
    audit(db, ctx, "CREATE", "TRADE_CLASS", row.id, new=class_dict(row))
    await db.commit()
    return class_dict(row)


@router.put("/classes/{class_id}")
async def update_class(class_id: str, body: TradeClassUpdate, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Renames a class or takes it out of use. How its fee is worked out cannot change: add a new class for that."""
    ctx.require("fees.manage")
    row = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.id == class_id, TrlTradeClass.tenant_id == ctx.tenant_id))
    if row is None:
        raise not_found("No such fee class.")
    if not body.is_active and row.is_active:
        in_use = await db.scalar(select(TrlTradeCategory.id).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.class_code == row.code,
                                                                   TrlTradeCategory.is_active.is_(True)).limit(1))
        if in_use:
            raise conflict("Trades in use belong to this class. Move them to another class, or take them out of use, first.")
    old = class_dict(row)
    row.name, row.unit, row.examples, row.is_active = body.name, _unit_for(row.basis, body.unit), body.examples or None, body.is_active
    audit(db, ctx, "UPDATE", "TRADE_CLASS", row.id, old=old, new=class_dict(row))
    await db.commit()
    return class_dict(row)


# ------------------------------------------------------------------------------------------------
# Trades (categories)
# ------------------------------------------------------------------------------------------------

def category_dict(t: TrlTradeCategory, cls: Optional[TrlTradeClass] = None, licences: int = 0) -> Dict:
    return {"id": t.id, "code": t.code, "name": t.name, "classCode": t.class_code, "className": cls.name if cls else None,
            "basis": cls.basis if cls else None, "unit": cls.unit if cls else None, "risk": t.risk, "isGeneral": t.is_general,
            "decideDays": t.decide_days, "isActive": t.is_active, "licences": licences}


@router.get("/categories")
async def list_categories(search: Optional[str] = Query(None), class_code: Optional[str] = Query(None, alias="classCode"),
                          risk: Optional[str] = Query(None, pattern="^(LOW|MEDIUM|HIGH)$"),
                          active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The trades the city licenses, with their class, risk and how a licence is decided."""
    ctx.require("fees.view")
    stmt = select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlTradeCategory.name.ilike(like), TrlTradeCategory.code.ilike(like)))
    if class_code:
        stmt = stmt.where(TrlTradeCategory.class_code == class_code.upper())
    if risk:
        stmt = stmt.where(TrlTradeCategory.risk == risk)
    if active_only:
        stmt = stmt.where(TrlTradeCategory.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(TrlTradeCategory.class_code, TrlTradeCategory.display_order, TrlTradeCategory.name), skip, limit)
    classes = await class_map(db, ctx.tenant_id)
    ids = [t.id for (t,) in rows]
    counts: Dict[str, int] = {}
    if ids:
        for cid, status in (await db.execute(select(TrlEstablishment.category_id, TrlEstablishment.status)
                                             .where(TrlEstablishment.tenant_id == ctx.tenant_id, TrlEstablishment.category_id.in_(ids)))).all():
            if status == "IN_FORCE":
                counts[cid] = counts.get(cid, 0) + 1
    return page([category_dict(t, classes.get(t.class_code), counts.get(t.id, 0)) for (t,) in rows], total, skip, limit)


async def _check_category(db: AsyncSession, ctx: TrlContext, class_code: str, is_general: bool, decide_days: int) -> TrlTradeClass:
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == class_code.upper()))
    if cls is None or not cls.is_active:
        raise bad_request("Choose a fee class that is in use.")
    if not is_general and decide_days < 1:
        raise bad_request("A trade that needs an inspection first needs the number of days within which it is decided.")
    return cls


@router.post("/categories", status_code=201)
async def create_category(body: CategoryCreate, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fees.manage")
    code = body.code.lower()
    if await db.scalar(select(TrlTradeCategory.id).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.code == code)):
        raise conflict(f"There is already a trade with the code {code}.")
    cls = await _check_category(db, ctx, body.class_code, body.is_general, body.decide_days)
    row = TrlTradeCategory(tenant_id=ctx.tenant_id, code=code, name=body.name, class_code=cls.code, risk=body.risk, is_general=body.is_general,
                           decide_days=0 if body.is_general else body.decide_days)
    db.add(row)
    await db.flush()
    audit(db, ctx, "CREATE", "TRADE", row.id, new=category_dict(row, cls))
    await db.commit()
    return category_dict(row, cls)


@router.put("/categories/{category_id}")
async def update_category(category_id: str, body: CategoryUpdate, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Changes a trade's class, risk or decision rule. Licences already charged keep the fee they were charged."""
    ctx.require("fees.manage")
    row = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.id == category_id, TrlTradeCategory.tenant_id == ctx.tenant_id))
    if row is None:
        raise not_found("No such trade.")
    cls = await _check_category(db, ctx, body.class_code, body.is_general, body.decide_days)
    old = category_dict(row)
    row.name, row.class_code, row.risk, row.is_general = body.name, cls.code, body.risk, body.is_general
    row.decide_days, row.is_active = 0 if body.is_general else body.decide_days, body.is_active
    audit(db, ctx, "UPDATE", "TRADE", row.id, old=old, new=category_dict(row, cls))
    await db.commit()
    return category_dict(row, cls)


# ------------------------------------------------------------------------------------------------
# Fee schedules
# ------------------------------------------------------------------------------------------------

async def schedule_on(db: AsyncSession, tenant_id: str, on: datetime.date) -> Optional[TrlFeeSchedule]:
    """The schedule in force on a date: the latest one that has started by then."""
    return await db.scalar(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == tenant_id, TrlFeeSchedule.effective_from <= on)
                           .order_by(TrlFeeSchedule.effective_from.desc()).limit(1))


def schedule_dict(s: TrlFeeSchedule, state: str, ends: Optional[datetime.date] = None, classes: Optional[Dict[str, TrlTradeClass]] = None) -> Dict:
    rules = loads(s.rules_json, {})
    out = {"id": s.id, "effectiveFrom": s.effective_from, "endsOn": ends, "reference": s.reference, "source": s.source, "note": s.note,
           "state": state, "createdBy": s.created_by, "createdAt": s.created_at, "rules": rules}
    if rules.get("roadBands") and rules.get("scales"):
        out["bandLabels"], out["scaleLabels"] = band_labels(rules), scale_labels(rules)
    if classes is not None:
        out["classes"] = [class_dict(c) for c in classes.values() if c.is_active or c.code in (rules.get("rates") or {})]
    return out


async def _all_schedules(db: AsyncSession, tenant_id: str) -> List[TrlFeeSchedule]:
    return list((await db.execute(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == tenant_id)
                                  .order_by(TrlFeeSchedule.effective_from))).scalars().all())


def _states(schedules: List[TrlFeeSchedule], now: datetime.date) -> Dict[str, tuple]:
    """Each schedule's state (IN_FORCE, UPCOMING, ENDED) and the day before the next one starts."""
    out = {}
    current = None
    for s in schedules:
        if s.effective_from <= now:
            current = s.id
    for i, s in enumerate(schedules):
        ends = schedules[i + 1].effective_from - datetime.timedelta(days=1) if i + 1 < len(schedules) else None
        out[s.id] = ("IN_FORCE" if s.id == current else "UPCOMING" if s.effective_from > now else "ENDED", ends)
    return out


@router.get("/schedules")
async def list_schedules(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Every fee schedule, newest first, with the one in force today marked."""
    ctx.require("fees.view")
    stmt = select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlFeeSchedule.reference.ilike(like), TrlFeeSchedule.note.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(TrlFeeSchedule.effective_from.desc()), skip, limit)
    states = _states(await _all_schedules(db, ctx.tenant_id), today())
    return page([schedule_dict(s, *states[s.id]) for (s,) in rows], total, skip, limit)


@router.get("/schedules/current")
async def current_schedule(on: Optional[datetime.date] = Query(None), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The schedule in force on a date (today if none is given), with the classes it charges."""
    ctx.require("fees.view")
    when = on or today()
    s = await schedule_on(db, ctx.tenant_id, when)
    if s is None:
        raise not_found("No fee schedule is in force on that date. Add the council's rates under Fee schedule.")
    states = _states(await _all_schedules(db, ctx.tenant_id), today())
    data = schedule_dict(s, *states[s.id], classes=await class_map(db, ctx.tenant_id))
    upcoming = [x for x in await _all_schedules(db, ctx.tenant_id) if x.effective_from > when]
    data["next"] = {"id": upcoming[0].id, "effectiveFrom": upcoming[0].effective_from, "reference": upcoming[0].reference} if upcoming else None
    return data


@router.get("/schedules/{schedule_id}")
async def get_schedule(schedule_id: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("fees.view")
    s = await db.scalar(select(TrlFeeSchedule).where(TrlFeeSchedule.id == schedule_id, TrlFeeSchedule.tenant_id == ctx.tenant_id))
    if s is None:
        raise not_found("No such fee schedule.")
    states = _states(await _all_schedules(db, ctx.tenant_id), today())
    return schedule_dict(s, *states[s.id], classes=await class_map(db, ctx.tenant_id))


async def _clean_rules(db: AsyncSession, ctx: TrlContext, rules: Dict) -> Dict:
    classes = await class_map(db, ctx.tenant_id, active_only=True)
    if not classes:
        raise bad_request("Add the fee classes before their rates.")
    try:
        return validate_rules(rules, {c.code: c.basis for c in classes.values()})
    except FeeError as e:
        raise bad_request(str(e))


def _not_before_today(effective_from: datetime.date) -> None:
    if effective_from < today():
        raise bad_request("Rates cannot start in the past: fees already charged stay as they were. Choose today or a later date.")


@router.post("/schedules", status_code=201)
async def create_schedule(body: ScheduleSave, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Records the council's new rates and the date they take effect. The schedule in force until then is not touched."""
    ctx.require("fees.manage")
    _not_before_today(body.effective_from)
    if await db.scalar(select(TrlFeeSchedule.id).where(TrlFeeSchedule.tenant_id == ctx.tenant_id, TrlFeeSchedule.effective_from == body.effective_from)):
        raise conflict("A fee schedule already starts on that date. Change that one instead.")
    rules = await _clean_rules(db, ctx, body.rules)
    row = TrlFeeSchedule(tenant_id=ctx.tenant_id, effective_from=body.effective_from, reference=body.reference, source="NOTIFIED",
                         rules_json=dumps(rules), note=body.note or None, created_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "CREATE", "FEE_SCHEDULE", row.id, new={"effectiveFrom": row.effective_from, "reference": row.reference, "rules": rules})
    await db.commit()
    states = _states(await _all_schedules(db, ctx.tenant_id), today())
    return schedule_dict(row, *states[row.id])


async def _upcoming(db: AsyncSession, ctx: TrlContext, schedule_id: str) -> TrlFeeSchedule:
    row = await db.scalar(select(TrlFeeSchedule).where(TrlFeeSchedule.id == schedule_id, TrlFeeSchedule.tenant_id == ctx.tenant_id))
    if row is None:
        raise not_found("No such fee schedule.")
    if row.effective_from <= today():
        raise conflict("This schedule has started and fees have been charged on it, so it cannot change. Add a new schedule from a later date.")
    return row


@router.put("/schedules/{schedule_id}")
async def update_schedule(schedule_id: str, body: ScheduleSave, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Corrects a schedule that has not started yet."""
    ctx.require("fees.manage")
    row = await _upcoming(db, ctx, schedule_id)
    _not_before_today(body.effective_from)
    clash = await db.scalar(select(TrlFeeSchedule.id).where(TrlFeeSchedule.tenant_id == ctx.tenant_id, TrlFeeSchedule.effective_from == body.effective_from,
                                                            TrlFeeSchedule.id != row.id))
    if clash:
        raise conflict("Another fee schedule already starts on that date.")
    rules = await _clean_rules(db, ctx, body.rules)
    old = {"effectiveFrom": row.effective_from, "reference": row.reference, "rules": loads(row.rules_json, {})}
    row.effective_from, row.reference, row.rules_json, row.note = body.effective_from, body.reference, dumps(rules), body.note or None
    audit(db, ctx, "UPDATE", "FEE_SCHEDULE", row.id, old=old, new={"effectiveFrom": row.effective_from, "reference": row.reference, "rules": rules})
    await db.commit()
    states = _states(await _all_schedules(db, ctx.tenant_id), today())
    return schedule_dict(row, *states[row.id])


@router.delete("/schedules/{schedule_id}")
async def withdraw_schedule(schedule_id: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Withdraws a schedule that has not started yet; the one in force carries on."""
    ctx.require("fees.manage")
    row = await _upcoming(db, ctx, schedule_id)
    audit(db, ctx, "DELETE", "FEE_SCHEDULE", row.id, old={"effectiveFrom": row.effective_from, "reference": row.reference, "rules": loads(row.rules_json, {})})
    await db.delete(row)
    await db.commit()
    return {"withdrawn": True}


# ------------------------------------------------------------------------------------------------
# The calculator
# ------------------------------------------------------------------------------------------------

@router.get("/fees/work-out")
async def fee_work_out(category_id: str = Query(..., alias="categoryId"), area: float = Query(0, ge=0, le=10000000),
                       width: float = Query(0, ge=0, le=1000), units: int = Query(0, ge=0, le=10000), msme: bool = Query(False),
                       on: Optional[datetime.date] = Query(None), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Any trade's fee for a year, on the schedule in force on a date (today if none is given), shown as the sum."""
    ctx.require("fees.view")
    when = on or today()
    trade = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.id == category_id, TrlTradeCategory.tenant_id == ctx.tenant_id))
    if trade is None:
        raise not_found("No such trade.")
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == trade.class_code))
    schedule = await schedule_on(db, ctx.tenant_id, when)
    if cls is None or schedule is None:
        raise bad_request("No fee schedule is in force on that date.")
    rules = loads(schedule.rules_json, {})
    year = licence_year_of(when)
    try:
        w = work_out(rules, cls.basis, cls.code, area=area, width=width, units=units,
                     concession=concession_applies(rules, msme, year, year))
    except FeeError as e:
        raise bad_request(str(e))
    return {"working": working_json(w), "trade": category_dict(trade, cls), "schedule": {"id": schedule.id, "reference": schedule.reference,
            "effectiveFrom": schedule.effective_from, "source": schedule.source}, "yearLabel": year_label(year),
            "msmeYears": rules.get("msmeYears", 0), "on": when}
