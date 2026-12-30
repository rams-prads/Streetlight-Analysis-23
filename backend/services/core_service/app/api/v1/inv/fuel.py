"""
Fuel (SRS INV-FR-011): the vehicles, what each was given by card, coupon or from a store, and how far it went on it. Use is worked out from one full tank to
the next. A vehicle that burns more than it should, a meter that went back, a tank that took more than it holds, or a meter that shows far more than the
vehicle's recorded trips (E-15) is marked, and stays marked until an officer has looked into it.
"""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, fuel_more, fuel_use, money, qty, qty_text
from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, conflict, day_text, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.water_calc import haversine_m
from app.db.inv_care_models import InvFuelFill, InvVehicle
from app.db.inv_models import InvItem, InvMove
from app.db.session import get_read_db, get_write_db
from app.db.water_network_models import WaterVehicle, WaterVehiclePoint
from app.schemas.inv import FillIn, LookIn, ReasonIn, VehicleIn

from .common import InvContext, audit, departments, get_setting, history, inv_context, items_of, keep_papers, linked, load_item, load_store, named, new_doc_no, note, papers_of, people, stores_of
from .ledger import Why, bring_in, give_out, lock_items
from .oversight import QUEUES, count, waiting

router = APIRouter()
HOW = {"CARD": "Fuel card", "COUPON": "Coupon", "STORE": "From a store"}
OUTCOMES = {"EXPLAINED": "Explained", "REPAIR": "Sent for repair", "RECOVER": "To be recovered"}
UNIT = {"KM": "km", "HOURS": "hours"}


def rate_text(meter: str, value: Any) -> str:
    return f"{qty_text(value)} km a litre" if meter == "KM" else f"{qty_text(value)} litres an hour"


async def load_vehicle(db: AsyncSession, ctx: InvContext, reg_no: str, lock: bool = False) -> InvVehicle:
    stmt = select(InvVehicle).where(InvVehicle.tenant_id == ctx.tenant_id, InvVehicle.reg_no == _reg(reg_no))
    v = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if v is None:
        raise not_found(f"Vehicle {reg_no} was not found.")
    return v


def _reg(text: str) -> str:
    """TS 03 AB 1234 and ts03ab1234 are the same vehicle."""
    return "".join(ch for ch in text.upper() if ch.isalnum())


# ------------------------------------------------------------------------------------------------
# What a fill says about the vehicle
# ------------------------------------------------------------------------------------------------

async def trips_km(db: AsyncSession, ctx: InvContext, v: InvVehicle, since: datetime.date, until: datetime.date) -> Optional[Decimal]:
    """How far its followed trips went, from the day after `since` up to `until`. None: it is not followed, or was on no trip."""
    if not v.water_vehicle_id or v.meter != "KM" or not await linked(db, ctx.tenant_id, "E-15"):
        return None
    P = WaterVehiclePoint
    start, end = (datetime.datetime.combine(d + datetime.timedelta(days=1), datetime.time()) - BUSINESS_UTC_OFFSET for d in (since, until))
    points = (await db.execute(select(P.booking_id, P.latitude, P.longitude).where(P.tenant_id == ctx.tenant_id, P.vehicle_id == v.water_vehicle_id, P.at >= start, P.at < end).order_by(P.booking_id, P.at))).all()
    metres = sum(haversine_m(a[1], a[2], b[1], b[2]) for a, b in zip(points, points[1:]) if a[0] == b[0])
    return Decimal(str(round(metres / 1000, 1))) if len(points) > 1 else None


async def work_out(db: AsyncSession, ctx: InvContext, v: InvVehicle, f: InvFuelFill, before: Sequence[InvFuelFill]) -> None:
    """`before`: its earlier fills, the latest first. A full tank closes the stretch since the last one."""
    rule, odd = await get_setting(db, ctx.tenant_id, "fuel"), []
    f.run = f.burnt = f.per_litre = f.off_percent = f.tracked_km = None
    if f.litres > v.tank_litres:
        odd.append(f"{qty_text(f.litres)} litres were filled, but the tank holds {qty_text(v.tank_litres)}")
    if f.reading is None:
        odd.append("There is no meter reading")
    since, burnt = None, f.litres
    for x in before:
        if x.full_tank:
            since = x
            break
        burnt += x.litres
    stretch = [f, *before[:before.index(since)]] if since is not None else []
    if since is not None and f.full_tank:
        if f.reading is not None and since.reading is not None and not any(x.new_meter for x in stretch):
            f.run, f.burnt = f.reading - since.reading, qty(burnt)
            f.per_litre, f.off_percent = fuel_use(v.meter, f.run, f.burnt), fuel_more(v.meter, f.run, f.burnt, v.normal)
            if f.run == 0:
                odd.append(f"The meter has not moved since {day_text(since.filled_on)}, but {qty_text(f.burnt)} litres were filled")
            elif f.off_percent is not None and f.off_percent > Decimal(str(rule["offByPercent"])):
                odd.append(f"{rate_text(v.meter, f.per_litre)} instead of {rate_text(v.meter, v.normal)}: {qty_text(f.off_percent)}% more fuel than normal")
        f.tracked_km = await trips_km(db, ctx, v, since.filled_on, f.filled_on)
        least = Decimal(str(rule["tripsAtLeastPercent"]))
        if f.tracked_km is not None and f.run and f.tracked_km * 100 < f.run * least:
            odd.append(f"The meter shows {qty_text(f.run)} km, but its recorded trips come to {qty_text(f.tracked_km)} km")
        elif f.tracked_km is not None and f.run is not None and f.tracked_km > f.run * Decimal("1.1") + 1:
            odd.append(f"Its recorded trips come to {qty_text(f.tracked_km)} km, more than the {qty_text(f.run)} km the meter shows")
    if v.month_limit:
        first = f.filled_on.replace(day=1)
        month = f.litres + sum((x.litres for x in before if x.filled_on >= first), NIL)
        if month > v.month_limit:
            odd.append(f"{qty_text(month)} litres this month, above its limit of {qty_text(v.month_limit)}")
    f.odd_json, f.state = dumps(odd), "ODD" if odd else "FINE"


async def _fills(db: AsyncSession, v: InvVehicle) -> List[InvFuelFill]:
    return list((await db.execute(select(InvFuelFill).where(InvFuelFill.vehicle_id == v.id).order_by(InvFuelFill.number.desc()).execution_options(populate_existing=True))).scalars().all())


async def fill(db: AsyncSession, ctx: InvContext, reg_no: str, p: FillIn) -> InvFuelFill:
    v = await load_vehicle(db, ctx, reg_no, lock=True)
    before = await _fills(db, v)
    if p.client_key:
        same = next((x for x in before if x.client_key == p.client_key), None)
        if same is not None:
            return same
    if not v.is_active:
        raise bad_request(f"{v.reg_no} is no longer in use.")
    if p.filled_on > today():
        raise bad_request("This day has not come yet.")
    last = before[0] if before else None
    if last and p.filled_on < last.filled_on:
        raise bad_request(f"Its last fill was on {day_text(last.filled_on)}. Enter fills in the order they were made.")
    known = next((x for x in before if x.reading is not None), None)
    changed = before[:before.index(known)] if known else []
    if p.reading is not None and known and not p.new_meter and not any(x.new_meter for x in changed) and p.reading < known.reading:
        raise bad_request(f"The meter showed {qty_text(known.reading)} on {day_text(known.filled_on)}, so it cannot show {qty_text(p.reading)} now. If the meter was changed, say so.")
    coupon = (p.coupon_no or "").upper() or None if p.how == "COUPON" else None
    if coupon and (used := await db.scalar(select(InvFuelFill).where(InvFuelFill.tenant_id == ctx.tenant_id, InvFuelFill.coupon_no == coupon))):
        raise conflict(f"Coupon {coupon} was used on {day_text(used.filled_on)} already, {used.fill_no}.")
    item = (await lock_items(db, ctx, [v.item_id]))[v.item_id]
    store = None
    if p.how == "STORE":
        store = await load_store(db, ctx, p.store)
        ctx.ensure_store(store.id)
        if p.filled_on != today():
            raise bad_request("Fuel from a store is recorded on the day it is given.")
    f = InvFuelFill(tenant_id=ctx.tenant_id, fill_no=await new_doc_no(db, ctx.tenant_id, "FUL"), vehicle_id=v.id, number=(last.number if last else 0) + 1, filled_on=p.filled_on, how=p.how, coupon_no=coupon,
                    slip_no=p.slip_no if p.how != "STORE" else None, pump=p.pump if p.how != "STORE" else None, store_id=store.id if store else None, item_id=item.id, litres=qty(p.litres), amount=money(p.amount or 0),
                    full_tank=p.full_tank, reading=p.reading, new_meter=p.new_meter, driver=p.driver or v.driver, client_key=p.client_key, given_by=ctx.username, given_at=utcnow())
    if store:
        function = (named(await departments(db, ctx), v.department) or {}).get("function") or None
        why = Why("FUEL", f.fill_no, department=v.department, function=function, job_type="VEHICLE", job_ref=v.reg_no)
        f.amount = sum((t.value for t in await give_out(db, ctx, item, store, p.litres, why)), ZERO)
    db.add(f)
    await work_out(db, ctx, v, f, before)
    keep_papers(db, ctx, "FUEL", f.fill_no, p.papers, "Bill or photo")
    odd = loads(f.odd_json, [])
    text = f"{qty_text(f.litres)} litres of {item.name.lower()}, {HOW[f.how].lower()}" + (f" {coupon}" if coupon else "") + (f", meter at {qty_text(f.reading)}" if f.reading is not None else f", no meter reading: {p.no_reading_because}")
    note(db, ctx, "VEHICLE", v.reg_no, text + (f". To look into: {'; '.join(odd)}" if odd else ""))
    audit(db, ctx, "FUEL_GIVEN", "vehicle", v.reg_no, None, {"fill": f.fill_no, "litres": qty_text(f.litres), "odd": bool(odd)})
    await db.flush()
    return f


@router.post("/vehicles/{reg_no}/fuel", status_code=201)
async def give_fuel(reg_no: str, p: FillIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fuel.fill")
    f = await fill(db, ctx, reg_no, p)
    odd = loads(f.odd_json, [])
    await db.commit()
    return {"fillNo": f.fill_no, "state": f.state, "odd": odd, "message": f"{qty_text(f.litres)} litres recorded, {f.fill_no}." + (" It is marked for the officer to look into." if odd else "")}


async def _load_fill(db: AsyncSession, ctx: InvContext, no: str) -> Tuple[InvFuelFill, InvVehicle]:
    f = await db.scalar(select(InvFuelFill).where(InvFuelFill.tenant_id == ctx.tenant_id, InvFuelFill.fill_no == no.strip().upper()))
    if f is None:
        raise not_found(f"{no} was not found.")
    v = await db.scalar(select(InvVehicle).where(InvVehicle.id == f.vehicle_id).with_for_update())
    return await db.scalar(select(InvFuelFill).where(InvFuelFill.id == f.id).with_for_update().execution_options(populate_existing=True)), v


@router.post("/fuel/{no}/look")
async def looked_into(no: str, p: LookIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fuel.manage")
    f, v = await _load_fill(db, ctx, no)
    if f.state != "ODD":
        raise conflict("There is nothing to look into here.")
    ctx.not_own(f.given_by, "recorded this fuel")
    f.state, f.outcome, f.looked_note, f.looked_by, f.looked_at = "LOOKED", p.outcome, p.note, ctx.username, utcnow()
    note(db, ctx, "VEHICLE", v.reg_no, f"{f.fill_no} looked into. {OUTCOMES[p.outcome]}: {p.note}")
    audit(db, ctx, "FUEL_LOOKED_INTO", "vehicle", v.reg_no, None, {"fill": f.fill_no, "outcome": OUTCOMES[p.outcome], "note": p.note})
    await db.commit()
    return {"message": f"{f.fill_no} is settled: {OUTCOMES[p.outcome].lower()}."}


@router.post("/fuel/{no}/undo")
async def take_back(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """A mistake in the last entry of a vehicle. Fuel from a store goes back in at the cost it left at."""
    ctx.require("fuel.manage")
    f, v = await _load_fill(db, ctx, no)
    if f.number != await db.scalar(select(func.max(InvFuelFill.number)).where(InvFuelFill.vehicle_id == v.id)):
        raise bad_request("Only the last entry of a vehicle can be taken back.")
    if f.store_id:
        item, store = (await lock_items(db, ctx, [f.item_id]))[f.item_id], (await stores_of(db, ctx.tenant_id))[f.store_id]
        gone = (await db.execute(select(InvMove).where(InvMove.tenant_id == ctx.tenant_id, InvMove.ref_type == "FUEL", InvMove.ref_no == f.fill_no, InvMove.kind == "ISSUE"))).scalars().all()
        for m in gone:
            why = Why("FUEL", f.fill_no, department=m.department, function=m.function_code, job_type="VEHICLE", job_ref=v.reg_no, note=p.reason)
            await bring_in(db, ctx, item, store, -m.quantity, -m.value, why, kind="RETURN", bin_id=m.bin_id, lot_no=m.lot_no, expires_on=m.expires_on)
    note(db, ctx, "VEHICLE", v.reg_no, f"{f.fill_no} of {qty_text(f.litres)} litres was taken back: {p.reason}")
    audit(db, ctx, "FUEL_TAKEN_BACK", "vehicle", v.reg_no, {"litres": f.litres, "reading": f.reading, "coupon": f.coupon_no}, {"fill": f.fill_no, "reason": p.reason})
    await db.delete(f)
    await db.commit()
    return {"message": f"{f.fill_no} is taken back. Enter it again if it was only typed wrong."}


# ------------------------------------------------------------------------------------------------
# Vehicles
# ------------------------------------------------------------------------------------------------

async def _check(db: AsyncSession, ctx: InvContext, p: VehicleIn, own: Optional[InvVehicle] = None) -> Dict[str, Any]:
    kinds = (await get_setting(db, ctx.tenant_id, "fuel"))["kinds"]
    if not named(kinds, p.kind):
        raise bad_request("Choose the kind of vehicle from the list.")
    if not named(await departments(db, ctx), p.department):
        raise bad_request("Choose the department from the list.")
    item = await load_item(db, ctx, p.fuel)
    if item.category != "FUEL":
        raise bad_request(f"{item.name} is not a fuel.")
    water = None
    if p.water_vehicle:
        water = next((w for w in (await db.execute(select(WaterVehicle).where(WaterVehicle.tenant_id == ctx.tenant_id))).scalars() if _reg(w.reg_no) == _reg(p.water_vehicle)), None)
        if water is None:
            raise bad_request(f"The water section has no vehicle {p.water_vehicle}.")
        other = await db.scalar(select(InvVehicle.reg_no).where(InvVehicle.water_vehicle_id == water.id, InvVehicle.id != (own.id if own else "")))
        if other:
            raise bad_request(f"{water.reg_no} belongs to {other} already.")
    return {"name": p.name, "kind": p.kind, "department": p.department, "item_id": item.id, "meter": p.meter, "normal": p.normal, "tank_litres": p.tank_litres, "card_no": p.card_no, "month_limit": p.month_limit, "driver": p.driver,
            "water_vehicle_id": water.id if water else None, "is_active": p.is_active}


async def add_vehicle(db: AsyncSession, ctx: InvContext, p: VehicleIn) -> InvVehicle:
    if await db.scalar(select(InvVehicle.id).where(InvVehicle.tenant_id == ctx.tenant_id, InvVehicle.reg_no == _reg(p.reg_no))):
        raise conflict(f"{_reg(p.reg_no)} is in the list already.")
    v = InvVehicle(tenant_id=ctx.tenant_id, reg_no=_reg(p.reg_no), added_by=ctx.username, **await _check(db, ctx, p))
    db.add(v)
    audit(db, ctx, "VEHICLE_ADDED", "vehicle", v.reg_no, None, {"name": v.name})
    note(db, ctx, "VEHICLE", v.reg_no, f"Added. Normal use: {rate_text(v.meter, v.normal)}")
    await db.flush()
    return v


@router.post("/vehicles", status_code=201)
async def create_vehicle(p: VehicleIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fuel.manage")
    v = await add_vehicle(db, ctx, p)
    await db.commit()
    return {"regNo": v.reg_no, "message": f"{v.reg_no} is in the list."}


@router.put("/vehicles/{reg_no}")
async def change_vehicle(reg_no: str, p: VehicleIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fuel.manage")
    v = await load_vehicle(db, ctx, reg_no, lock=True)
    if _reg(p.reg_no) != v.reg_no:
        raise bad_request("A vehicle keeps its number. Add the new number as a new vehicle.")
    new = await _check(db, ctx, p, v)
    if new["meter"] != v.meter and await db.scalar(select(InvFuelFill.id).where(InvFuelFill.vehicle_id == v.id).limit(1)):
        raise bad_request("Its fuel is recorded against this kind of meter already.")
    old = {k: getattr(v, k) for k in new}
    changed = [k for k in new if new[k] != old[k]]
    for k in changed:
        setattr(v, k, new[k])
    if changed:
        audit(db, ctx, "VEHICLE_CHANGED", "vehicle", v.reg_no, {k: old[k] for k in changed}, {k: new[k] for k in changed})
        if "normal" in changed:
            note(db, ctx, "VEHICLE", v.reg_no, f"Normal use is now {rate_text(v.meter, v.normal)}, was {rate_text(v.meter, old['normal'])}")
    await db.commit()
    return {"regNo": v.reg_no, "message": f"{v.reg_no} is saved."}


def _dict(v: InvVehicle, items: Dict[str, InvItem], kinds: List[Dict], deps: List[Dict]) -> Dict[str, Any]:
    return {"regNo": v.reg_no, "name": v.name, "kind": v.kind, "kindText": (named(kinds, v.kind) or {}).get("name") or v.kind, "department": v.department, "departmentName": (named(deps, v.department) or {}).get("name") or v.department,
            "fuel": items[v.item_id].code, "fuelName": items[v.item_id].name, "meter": v.meter, "normal": v.normal, "tankLitres": v.tank_litres, "cardNo": v.card_no, "monthLimit": v.month_limit, "driver": v.driver,
            "followed": bool(v.water_vehicle_id), "isActive": v.is_active}


def _fill_dict(f: InvFuelFill, stores: Dict, names: Dict[str, str], sees: bool) -> Dict[str, Any]:
    return {"fillNo": f.fill_no, "filledOn": f.filled_on, "how": f.how, "howText": HOW[f.how], "couponNo": f.coupon_no, "slipNo": f.slip_no, "pump": f.pump, "store": stores[f.store_id].name if f.store_id in stores else None, "litres": f.litres,
            "amount": f.amount if sees else None, "fullTank": f.full_tank, "reading": f.reading, "newMeter": f.new_meter, "run": f.run, "burnt": f.burnt, "trackedKm": f.tracked_km, "perLitre": f.per_litre, "offPercent": f.off_percent,
            "odd": loads(f.odd_json, []), "state": f.state, "outcome": f.outcome, "outcomeText": OUTCOMES.get(f.outcome or ""), "lookedNote": f.looked_note, "lookedBy": names.get(f.looked_by or ""), "lookedAt": f.looked_at,
            "driver": f.driver, "givenBy": names.get(f.given_by, f.given_by)}


async def used_by(db: AsyncSession, tenant_id: str, since: datetime.date, until: datetime.date) -> Dict[str, Dict[str, Decimal]]:
    """vehicle id -> litres and money of these days, and what it did from full tank to full tank."""
    F = InvFuelFill
    rows = (await db.execute(select(F.vehicle_id, func.sum(F.litres), func.sum(F.amount), func.sum(F.run), func.sum(F.burnt), func.count(F.id)).where(F.tenant_id == tenant_id, F.filled_on >= since, F.filled_on <= until).group_by(F.vehicle_id))).all()
    return {i: {"litres": qty(a), "amount": money(b), "run": Decimal(str(c or 0)), "burnt": qty(d), "fills": Decimal(n)} for i, a, b, c, d, n in rows}


@router.get("/vehicles/setup")
async def vehicle_setup(ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What the form of a vehicle chooses from."""
    ctx.require("fuel.view", "fuel.manage")
    taken = set((await db.execute(select(InvVehicle.water_vehicle_id).where(InvVehicle.tenant_id == ctx.tenant_id, InvVehicle.water_vehicle_id.is_not(None)))).scalars().all())
    fuels = (await db.execute(select(InvItem).where(InvItem.tenant_id == ctx.tenant_id, InvItem.category == "FUEL", InvItem.is_active.is_(True)).order_by(InvItem.name))).scalars().all()
    own = (await db.execute(select(WaterVehicle).where(WaterVehicle.tenant_id == ctx.tenant_id, WaterVehicle.operator_id.is_(None), WaterVehicle.is_active.is_(True)).order_by(WaterVehicle.reg_no))).scalars().all()
    return {"kinds": [{"value": k["code"], "text": k["name"]} for k in (await get_setting(db, ctx.tenant_id, "fuel"))["kinds"]], "fuels": [{"value": i.code, "text": i.name} for i in fuels],
            "departments": [{"value": d["code"], "text": d["name"]} for d in await departments(db, ctx)],
            "waterVehicles": [{"value": w.reg_no, "text": f"{w.reg_no}{', taken' if w.id in taken else ''}", "taken": w.id in taken} for w in own]}


@router.get("/vehicles")
async def list_vehicles(search: Optional[str] = Query(None), view: str = Query("all"), department: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """With what each used over the last 90 days. `view`: odd (something to look into), all, stopped."""
    ctx.require("fuel.view", "fuel.fill")
    V, F = InvVehicle, InvFuelFill
    marked = V.id.in_(select(F.vehicle_id).where(F.tenant_id == ctx.tenant_id, F.state == "ODD"))
    views = {"odd": [marked], "all": [V.is_active.is_(True)], "stopped": [V.is_active.is_(False)]}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(V).where(V.tenant_id == ctx.tenant_id, *views[view])
    if department:
        stmt = stmt.where(V.department == department.upper())
    if kind:
        stmt = stmt.where(V.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(V.reg_no.ilike(f"%{_reg(search) or search.strip()}%"), V.name.ilike(like), V.driver.ilike(like), V.card_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(V.reg_no), skip, limit)
    vs = [v for (v,) in rows]
    kinds, deps, items = (await get_setting(db, ctx.tenant_id, "fuel"))["kinds"], await departments(db, ctx), await items_of(db, ctx.tenant_id, [v.item_id for v in vs])
    use, sees = await used_by(db, ctx.tenant_id, today() - datetime.timedelta(days=90), today()), ctx.can("value.view")
    odd = dict((await db.execute(select(F.vehicle_id, func.count(F.id)).where(F.tenant_id == ctx.tenant_id, F.state == "ODD").group_by(F.vehicle_id))).all())
    last = dict((await db.execute(select(F.vehicle_id, func.max(F.filled_on)).where(F.tenant_id == ctx.tenant_id).group_by(F.vehicle_id))).all())
    out = []
    for v in vs:
        u = use.get(v.id, {"litres": NIL, "amount": ZERO, "run": Decimal(0), "burnt": NIL})
        out.append({**_dict(v, items, kinds, deps), "litres": u["litres"], "amount": u["amount"] if sees else None, "run": u["run"], "perLitre": fuel_use(v.meter, u["run"], u["burnt"]),
                    "offPercent": fuel_more(v.meter, u["run"], u["burnt"], v.normal), "odd": odd.get(v.id, 0), "lastOn": last.get(v.id)})
    counts = {k: await count(db, V.id, V.tenant_id == ctx.tenant_id, *w) for k, w in views.items()}
    return {**page(out, total, skip, limit), "counts": counts, "offBy": (await get_setting(db, ctx.tenant_id, "fuel"))["offByPercent"]}


@router.get("/vehicles/{reg_no}")
async def get_vehicle(reg_no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """The vehicle, its last fills, and its use month by month."""
    ctx.require("fuel.view", "fuel.fill")
    v = await load_vehicle(db, ctx, reg_no)
    fills, sees = await _fills(db, v), ctx.can("value.view")
    stores, names = await stores_of(db, ctx.tenant_id), await people(db, [u for f in fills[:50] for u in (f.given_by, f.looked_by)])
    water = await db.scalar(select(WaterVehicle).where(WaterVehicle.id == (v.water_vehicle_id or "")))
    months: Dict[str, Dict[str, Decimal]] = defaultdict(lambda: {"litres": NIL, "run": Decimal(0), "burnt": NIL})
    for f in fills:
        m = months[f"{f.filled_on:%Y-%m}"]
        m["litres"] += f.litres
        m["run"] += f.run or 0
        m["burnt"] += f.burnt or 0
    rule = await get_setting(db, ctx.tenant_id, "fuel")
    known = next((x for x in fills if x.reading is not None), None)
    papers = {f.fill_no: await papers_of(db, ctx.tenant_id, "FUEL", f.fill_no) for f in fills[:50]}
    return {**_dict(v, await items_of(db, ctx.tenant_id, [v.item_id]), rule["kinds"], await departments(db, ctx)), "waterVehicle": water.reg_no if water else None,
            "fills": [{**_fill_dict(f, stores, names, sees), "papers": papers[f.fill_no], "mayLook": f.state == "ODD" and ctx.can("fuel.manage") and f.given_by != ctx.username, "mayUndo": i == 0 and ctx.can("fuel.manage")}
                      for i, f in enumerate(fills[:50])],
            "lastReading": known.reading if known else None, "lastOn": fills[0].filled_on if fills else None, "offBy": rule["offByPercent"],
            "months": [{"month": k, "litres": m["litres"], "run": m["run"], "perLitre": fuel_use(v.meter, m["run"], m["burnt"])} for k, m in sorted(months.items())[-12:]],
            "history": await history(db, ctx.tenant_id, "VEHICLE", v.reg_no), "may": {"fill": v.is_active and ctx.can("fuel.fill"), "change": ctx.can("fuel.manage")}}


@router.get("/fuel")
async def list_fuel(search: Optional[str] = Query(None), view: str = Query("all"), how: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                    limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """Every fill, the latest first. `view`: odd (to look into), looked, all."""
    ctx.require("fuel.view", "fuel.fill")
    F, V = InvFuelFill, InvVehicle
    views = {"odd": [F.state == "ODD"], "looked": [F.state == "LOOKED"], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    if since and until and until < since:
        raise bad_request("The last day is before the first.")
    stmt = select(F, V).join(V, V.id == F.vehicle_id).where(F.tenant_id == ctx.tenant_id, *views[view], *([F.filled_on >= since] if since else []), *([F.filled_on <= until] if until else []))
    if how:
        stmt = stmt.where(F.how == how.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(V.reg_no.ilike(f"%{_reg(search) or search.strip()}%"), V.name.ilike(like), F.fill_no.ilike(like), F.coupon_no.ilike(like), F.slip_no.ilike(like), F.driver.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(F.filled_on.desc(), F.given_at.desc(), F.fill_no.desc()), skip, limit)
    stores, names, sees = await stores_of(db, ctx.tenant_id), await people(db, [u for f, _ in rows for u in (f.given_by, f.looked_by)]), ctx.can("value.view")
    counts = {k: await count(db, F.id, F.tenant_id == ctx.tenant_id, *w) for k, w in views.items()}
    return {**page([{**_fill_dict(f, stores, names, sees), "regNo": v.reg_no, "vehicle": v.name, "meter": v.meter, "normal": v.normal} for f, v in rows], total, skip, limit), "counts": counts}


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    F = InvFuelFill
    return waiting("fuel", "odd", "Fuel use to look into", await count(db, F.id, F.tenant_id == ctx.tenant_id, F.state == "ODD", F.given_by != ctx.username)) if ctx.can("fuel.manage") else []


QUEUES.append(_waiting)
