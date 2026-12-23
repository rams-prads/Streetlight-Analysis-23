"""
What belongs to a connection beside the register itself (SRS WTR-FR-005, 007, 008, 011 and 014): a building's bulk connection with its units,
part and additional connections, new holders that come from Property Tax, who owns the meter, and the concession for poor households.
`service_of` puts all of it together for the connection's page and for the citizen.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import cycle_for_date, mask_mobile, money, qty
from app.db.ptx_models import PtxFloor, PtxParty, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterBill, WaterConnection, WaterMeter, utcnow
from app.db.water_service_models import (
    WaterBulkAccount, WaterConcession, WaterHolderChange, WaterMeterInfo, WaterRelated, WaterSewerScheme, WaterSewerService, WaterTemporary, WaterUnitReading,
)
from app.schemas.water_service import BulkIn, ConcessionIn, HolderDecision, MeterInfoIn, ReasonIn, UnitIn, UnitReadingsIn, UnitsIn
from .charges import active_concession, units_of, waiting_changes
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, balances, conflict, dues_total, emit_event, get_setting, load_connection, new_consumer_no, not_found, notify, page,
    paginate, post_ledger, timeline, today, water_context,
)
from .connections import bulk_balances, record_change
from .network import place_connections

router = APIRouter(route_class=WaterAPIRoute)

RELATED_TEXT = {"UNIT": "Unit of a building", "PART": "Part of a property in other use", "ADDITIONAL": "Additional connection"}


# ------------------------------------------------------------------------------------------------
# Buildings with a bulk connection (WTR-FR-005)
# ------------------------------------------------------------------------------------------------

async def _account(db: AsyncSession, conn: WaterConnection) -> WaterBulkAccount:
    account = await db.get(WaterBulkAccount, conn.id)
    if account is None:
        raise not_found(f"{conn.consumer_no} is not set up as a building's connection.")
    return account


async def _cycle(db: AsyncSession, tenant_id: str) -> str:
    return cycle_for_date(today(), int(await get_setting(db, tenant_id, "billing.cycleMonths")))


@router.get("/bulk")
async def list_bulk(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                    ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    A, C = WaterBulkAccount, WaterConnection
    stmt = select(A, C).join(C, C.id == A.connection_id).where(A.tenant_id == ctx.tenant_id, ctx.ward_filter(C.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.association.ilike(like), C.consumer_no.ilike(like), C.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(A.association), skip, limit)
    ids = [c.id for _, c in rows]
    counts = dict((await db.execute(select(WaterRelated.parent_id, func.count()).where(WaterRelated.parent_id.in_(ids), WaterRelated.kind == "UNIT", WaterRelated.is_active.is_(True))
                                    .group_by(WaterRelated.parent_id))).all())
    bal = await bulk_balances(db, ctx.tenant_id, ids)
    return page([{"consumerNo": c.consumer_no, "association": a.association, "address": c.address, "status": c.status, "billTo": a.bill_to, "splitBy": a.split_by,
                  "units": counts.get(c.id, 0), "due": float(dues_total(bal[c.id]))} for a, c in rows], total, skip, limit)


@router.put("/bulk/{consumer_no}")
async def set_bulk(consumer_no: str, payload: BulkIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Sets a connection up as a building's, or changes who its bill goes to. A change is used from the next bill raised."""
    ctx.require("connection.edit")
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    if conn.status == "CLOSED":
        raise bad_request("This connection is permanently closed.")
    if await db.get(WaterRelated, conn.id) is not None:
        raise bad_request(f"{conn.consumer_no} hangs on another connection, so it cannot be a building's connection itself.")
    a = await db.get(WaterBulkAccount, conn.id)
    old = {"billTo": a.bill_to, "splitBy": a.split_by, "association": a.association} if a else None
    if a is None:
        a = WaterBulkAccount(connection_id=conn.id, tenant_id=conn.tenant_id)
        db.add(a)
    a.association, a.contact_name, a.contact_mobile = payload.association.strip(), (payload.contact_name or "").strip() or None, payload.contact_mobile
    a.bill_to, a.split_by, a.updated_by = payload.bill_to, payload.split_by, ctx.username
    audit(db, ctx, "BULK_ACCOUNT", "connection", conn.id, old, payload.model_dump(mode="json"))
    timeline(db, ctx, "connection", conn.id, "BULK_ACCOUNT", f"{a.association}: billed to {'each unit' if a.bill_to == 'UNITS' else 'the association'}")
    await db.commit()
    return {"message": "Building saved", "consumerNo": conn.consumer_no}


@router.get("/bulk/{consumer_no}")
async def get_bulk(consumer_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """A building: who is billed, its units with their share and dues, and the sub-meters still to read this period."""
    ctx.require("connection.view")
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    a, units, cycle = await _account(db, conn), await units_of(db, conn.id), await _cycle(db, ctx.tenant_id)
    ids = [c.id for _, c in units]
    bal = await bulk_balances(db, ctx.tenant_id, [conn.id, *ids])
    read: Dict[str, Dict[str, WaterUnitReading]] = {}
    for r in (await db.execute(select(WaterUnitReading).where(WaterUnitReading.connection_id.in_(ids)).order_by(WaterUnitReading.cycle.desc()))).scalars().all():
        read.setdefault(r.connection_id, {})[r.cycle] = r
    area = sum((Decimal(str(r.area_sqft)) for r, _ in units if r.area_sqft), Decimal("0"))
    items = []
    for r, c in units:
        now, before = read.get(c.id, {}).get(cycle), next((x for k, x in read.get(c.id, {}).items() if k < cycle), None)
        items.append({"consumerNo": c.consumer_no, "label": r.label, "holderName": c.consumer_name, "mobileMasked": mask_mobile(c.mobile_number), "upin": c.upin,
                      "areaSqft": float(r.area_sqft) if r.area_sqft else None, "areaPercent": round(float(Decimal(str(r.area_sqft)) * 100 / area), 2) if r.area_sqft and area else None,
                      "subMeterNo": r.sub_meter_no, "lastReading": float(before.value) if before else float(r.opening_reading or 0), "reading": float(now.value) if now else None,
                      "consumptionKl": float(now.consumption_kl) if now else None, "due": float(dues_total(bal[c.id]))})
    billed = await db.scalar(select(WaterBill.bill_no).where(WaterBill.connection_id == conn.id, WaterBill.cycle == cycle))
    return {"consumerNo": conn.consumer_no, "consumerName": conn.consumer_name, "address": conn.address, "status": conn.status, "association": a.association,
            "contactName": a.contact_name, "contactMobile": a.contact_mobile, "billTo": a.bill_to, "splitBy": a.split_by, "due": float(dues_total(bal[conn.id])), "cycle": cycle,
            "cycleBillNo": billed, "units": items, "toRead": sum(1 for i in items if i["reading"] is None) if a.split_by == "METER" else 0,
            "withoutArea": sum(1 for i in items if not i["areaSqft"]) if a.split_by == "AREA" else 0}


@router.get("/bulk/{consumer_no}/property-units")
async def units_in_property_tax(consumer_no: str, building: Optional[str] = Query(None), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The building's flats as Property Tax has them, to fill the list of units without typing it."""
    ctx.require("connection.view")
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    name = (building or "").strip()
    if not name and conn.upin:
        name = await db.scalar(select(PtxProperty.complex_name).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.upin == conn.upin)) or ""
    if not name:
        return {"building": None, "units": []}
    props = (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.status == "ACTIVE", PtxProperty.complex_name == name)
                              .order_by(PtxProperty.unit_no).limit(500))).scalars().all()
    ids = [p.id for p in props]
    owner: Dict[str, PtxParty] = {}
    for o in (await db.execute(select(PtxParty).where(PtxParty.property_id.in_(ids), PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))).scalars().all():
        owner.setdefault(o.property_id, o)
    area = dict((await db.execute(select(PtxFloor.property_id, func.sum(PtxFloor.builtup_sqft)).where(PtxFloor.property_id.in_(ids), PtxFloor.is_current.is_(True))
                                  .group_by(PtxFloor.property_id))).all())
    known = {c.upin for _, c in await units_of(db, conn.id)}
    return {"building": name, "units": [{"label": p.unit_no or p.door_no or p.upin, "upin": p.upin, "holderName": owner[p.id].full_name if p.id in owner else "",
                                         "mobileNumber": owner[p.id].mobile_number if p.id in owner and ctx.can("connection.edit") else None,
                                         "areaSqft": float(area[p.id]) if area.get(p.id) else None, "added": p.upin in known} for p in props]}


def _unit_fields(r: WaterRelated, c: WaterConnection, u: UnitIn) -> None:
    r.label, r.area_sqft, r.sub_meter_no, r.opening_reading = u.label.strip(), u.area_sqft, (u.sub_meter_no or "").strip() or None, u.opening_reading


@router.post("/bulk/{consumer_no}/units", status_code=201)
async def add_units(consumer_no: str, payload: UnitsIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Each unit gets its own consumer number, so it can be billed, pay and complain by itself."""
    ctx.require("connection.edit")
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    await _account(db, conn)
    if conn.status == "CLOSED":
        raise bad_request("This connection is permanently closed.")
    have = await units_of(db, conn.id)
    labels, upins = {(r.label or "").lower() for r, _ in have}, {c.upin for _, c in have if c.upin}
    made: List[str] = []
    for u in payload.units:
        label, upin = u.label.strip(), (u.upin or "").strip().upper() or None
        if label.lower() in labels:
            raise conflict(f"Unit {label} is already on the list.")
        if upin and upin in upins:
            raise conflict(f"Property {upin} is already on the list.")
        labels.add(label.lower())
        upins.add(upin or "")
        child = WaterConnection(
            tenant_id=conn.tenant_id, sub_tenant_id=conn.sub_tenant_id, consumer_no=await new_consumer_no(db, conn.tenant_id), consumer_name=u.holder_name.strip(),
            mobile_number=u.mobile_number, door_no=label[:40], address=f"{label}, {conn.address}", locality=conn.locality, pincode=conn.pincode, upin=upin, upin_source="STAFF" if upin else None,
            ward_id=conn.ward_id, zone_id=conn.zone_id, supply_area=conn.supply_area, latitude=conn.latitude, longitude=conn.longitude, location_pending=conn.location_pending,
            category_code=conn.category_code, pipe_size_mm=conn.pipe_size_mm, is_metered=False, connection_date=today(), status="ACTIVE", source="BUILDING", created_by=ctx.username)
        db.add(child)
        await db.flush()
        r = WaterRelated(connection_id=child.id, tenant_id=conn.tenant_id, parent_id=conn.id, kind="UNIT", created_by=ctx.username)
        _unit_fields(r, child, u)
        db.add(r)
        made.append(child.consumer_no)
    await place_connections(db, ctx.tenant_id, ctx.username)
    audit(db, ctx, "BUILDING_UNITS_ADDED", "connection", conn.id, None, {"units": made})
    timeline(db, ctx, "connection", conn.id, "UNITS_ADDED", f"{len(made)} units")
    await db.commit()
    return {"message": f"{len(made)} units added", "consumerNos": made}


async def _unit(db: AsyncSession, ctx: WaterContext, consumer_no: str, unit_no: str):
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    child = await load_connection(db, ctx, consumer_no=unit_no, for_update=True)
    r = await db.get(WaterRelated, child.id)
    if r is None or r.parent_id != conn.id or r.kind != "UNIT" or not r.is_active:
        raise not_found(f"{child.consumer_no} is not a unit of this building.")
    return conn, child, r


@router.put("/bulk/{consumer_no}/units/{unit_no}")
async def change_unit(consumer_no: str, unit_no: str, payload: UnitIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.edit")
    conn, child, r = await _unit(db, ctx, consumer_no, unit_no)
    if any((o.label or "").lower() == payload.label.strip().lower() and o.connection_id != child.id for o, _ in await units_of(db, conn.id)):
        raise conflict(f"Unit {payload.label.strip()} is already on the list.")
    _unit_fields(r, child, payload)
    record_change(db, ctx, child, "consumer_name", payload.holder_name.strip(), "Unit details changed")
    if payload.mobile_number:
        record_change(db, ctx, child, "mobile_number", payload.mobile_number, "Unit details changed")
    if payload.upin:
        record_change(db, ctx, child, "upin", payload.upin.strip().upper(), "Unit details changed")
    audit(db, ctx, "BUILDING_UNIT_CHANGED", "connection", child.id, None, payload.model_dump(mode="json", exclude={"mobile_number"}))
    await db.commit()
    return {"message": f"Unit {r.label} saved"}


@router.post("/bulk/{consumer_no}/units/{unit_no}/remove")
async def remove_unit(consumer_no: str, unit_no: str, payload: ReasonIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A unit leaves the building's list (two flats joined, an entry by mistake). It must owe nothing."""
    ctx.require("connection.edit")
    conn, child, r = await _unit(db, ctx, consumer_no, unit_no)
    due = dues_total(await balances(db, ctx.tenant_id, connection_id=child.id))
    if due > 0:
        raise bad_request(f"Unit {r.label} still owes ₹{due}. Clear it first.")
    r.is_active = False
    record_change(db, ctx, child, "status", "CLOSED", payload.reason)
    audit(db, ctx, "BUILDING_UNIT_REMOVED", "connection", child.id, None, {"reason": payload.reason, "building": conn.consumer_no})
    await db.commit()
    return {"message": f"Unit {r.label} removed"}


@router.post("/bulk/{consumer_no}/readings")
async def read_units(consumer_no: str, payload: UnitReadingsIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The sub-meters for this billing period; they decide each unit's share of the building's bill."""
    ctx.require("bulk.read")
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    a, cycle = await _account(db, conn), await _cycle(db, ctx.tenant_id)
    if a.split_by != "METER":
        raise bad_request("This building's bill is not shared by sub-meter.")
    if await db.scalar(select(WaterBill.id).where(WaterBill.connection_id == conn.id, WaterBill.cycle == cycle)):
        raise conflict(f"The building's bill for {cycle} is already raised.")
    by_no = {c.consumer_no: (r, c) for r, c in await units_of(db, conn.id)}
    for item in payload.readings:
        found = by_no.get(item.consumer_no.strip().upper())
        if found is None:
            raise bad_request(f"{item.consumer_no} is not a unit of this building.")
        r, c = found
        last = await db.scalar(select(WaterUnitReading.value).where(WaterUnitReading.connection_id == c.id, WaterUnitReading.cycle < cycle).order_by(WaterUnitReading.cycle.desc()).limit(1))
        last = Decimal(str(last if last is not None else r.opening_reading or 0))
        if item.value < last:
            raise bad_request(f"Unit {r.label}: {item.value} is less than its last reading {last}. If the sub-meter was changed, correct the unit first.")
        row = await db.scalar(select(WaterUnitReading).where(WaterUnitReading.connection_id == c.id, WaterUnitReading.cycle == cycle))
        if row is None:
            row = WaterUnitReading(tenant_id=ctx.tenant_id, connection_id=c.id, cycle=cycle)
            db.add(row)
        row.value, row.consumption_kl, row.read_by, row.read_at = qty(item.value), qty(item.value - last), ctx.username, utcnow()
    audit(db, ctx, "UNIT_READINGS", "connection", conn.id, None, {"cycle": cycle, "units": len(payload.readings)})
    await db.commit()
    return {"message": f"{len(payload.readings)} sub-meters read", "cycle": cycle}


# ------------------------------------------------------------------------------------------------
# New holders from Property Tax (WTR-FR-007); property_link.py finds them
# ------------------------------------------------------------------------------------------------

async def charge_new_holder(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, reference_no: str) -> Decimal:
    fee = money((await get_setting(db, ctx.tenant_id, "fees.changes")).get("holder") or 0)
    if fee > 0:
        await post_ledger(db, ctx, tenant_id=conn.tenant_id, connection_id=conn.id, txn_type="FEE", component="HOLDER_CHANGE_FEE", bucket="FEE", amount=fee, ward_id=conn.ward_id,
                          reference_no=reference_no, narration=f"New holder {reference_no}")
    return fee


async def make_holder(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, h: WaterHolderChange) -> None:
    reason = f"New owner in Property Tax ({h.source_no})"
    record_change(db, ctx, conn, "consumer_name", h.new_name, reason)
    if h.new_mobile:
        record_change(db, ctx, conn, "mobile_number", h.new_mobile, reason)
    h.fee, h.state, h.decided_by, h.decided_at = await charge_new_holder(db, ctx, conn, h.source_no), "DONE", ctx.username, utcnow()
    emit_event(db, conn.tenant_id, "connection.owner_changed", conn.id, {"consumerNo": conn.consumer_no, "applicationNo": h.source_no})
    audit(db, ctx, "OWNER_CHANGED", "connection", conn.id, {"name": h.old_name}, {"name": h.new_name, "from": "PROPERTY_TAX", "sourceNo": h.source_no})
    extra_en, extra_te = (f" Charge Rs {h.fee}.", f" ఛార్జీ రూ. {h.fee}.") if h.fee else ("", "")
    await notify(db, conn.tenant_id, recipient=conn.mobile_number, template="HOLDER_CHANGED", connection_id=conn.id, ref_no=conn.consumer_no, dedupe_key=f"holder:{h.id}",
                 message_en=f"GWMC Water: connection {conn.consumer_no} is now in the name of {h.new_name}, as in Property Tax.{extra_en}",
                 message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: ఆస్తి పన్ను రికార్డు ప్రకారం కనెక్షన్ {conn.consumer_no} ఇప్పుడు {h.new_name} పేరు మీద ఉంది.{extra_te}")


@router.get("/holder-changes")
async def list_holder_changes(state: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                              ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    H, C = WaterHolderChange, WaterConnection
    stmt = select(H, C).join(C, C.id == H.connection_id).where(H.tenant_id == ctx.tenant_id, ctx.ward_filter(C.ward_id))
    if state:
        stmt = stmt.where(H.state == state.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.consumer_no.ilike(like), H.new_name.ilike(like), H.old_name.ilike(like), H.source_no.ilike(like), H.upin.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(H.created_at.desc()), skip, limit)
    waiting = await db.scalar(select(func.count()).select_from(H).join(C, C.id == H.connection_id).where(H.tenant_id == ctx.tenant_id, H.state == "WAITING", ctx.ward_filter(C.ward_id)))
    fee = float((await get_setting(db, ctx.tenant_id, "fees.changes")).get("holder") or 0)
    return {**page([{"id": h.id, "consumerNo": c.consumer_no, "address": c.address, "sourceNo": h.source_no, "upin": h.upin, "oldName": h.old_name, "newName": h.new_name,
                     "newMobileMasked": mask_mobile(h.new_mobile), "state": h.state, "fee": float(h.fee) if h.state == "DONE" else fee, "note": h.note, "decidedBy": h.decided_by,
                     "decidedAt": h.decided_at, "createdAt": h.created_at} for h, c in rows], total, skip, limit), "waiting": waiting or 0}


@router.post("/holder-changes/{change_id}/decide")
async def decide_holder(change_id: str, payload: HolderDecision, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.edit")
    h = await db.scalar(select(WaterHolderChange).where(WaterHolderChange.id == change_id, WaterHolderChange.tenant_id == ctx.tenant_id).with_for_update())
    if h is None:
        raise not_found("This change was not found.")
    conn = await load_connection(db, ctx, connection_id=h.connection_id, for_update=True)
    if h.state != "WAITING":
        raise bad_request("This change is already decided.")
    note = (payload.note or "").strip()
    if payload.accept:
        h.note = note or h.note
        await make_holder(db, ctx, conn, h)
    else:
        if len(note) < 5:
            raise bad_request("Say why the holder stays the same (5 letters or more).")
        h.state, h.note, h.decided_by, h.decided_at = "REFUSED", note, ctx.username, utcnow()
        audit(db, ctx, "HOLDER_CHANGE_REFUSED", "connection", conn.id, None, {"sourceNo": h.source_no, "note": note})
    await db.commit()
    return {"message": f"{conn.consumer_no} is now in the name of {h.new_name}" if payload.accept else "The holder stays the same"}


# ------------------------------------------------------------------------------------------------
# Whose meter it is (WTR-FR-011), concession (WTR-FR-014)
# ------------------------------------------------------------------------------------------------

async def check_meter(db: AsyncSession, tenant_id: str, make: str, owner: Optional[str]) -> None:
    rule = await get_setting(db, tenant_id, "meters")
    makes = rule.get("approvedMakes") or []
    if makes and make.strip().lower() not in {m.lower() for m in makes}:
        raise bad_request(f"{make.strip()} is not an approved meter make. Approved: {', '.join(makes)}.")
    if owner == "PRIVATE" and not rule.get("privateAllowed", True):
        raise bad_request("The city does not accept a consumer's own meter.")


async def save_meter_info(db: AsyncSession, ctx: WaterContext, meter: WaterMeter, owner: Optional[str], accuracy_class: Optional[str], warranty_until: Optional[datetime.date]) -> None:
    info = await db.get(WaterMeterInfo, meter.id)
    if info is None:
        info = WaterMeterInfo(meter_id=meter.id, tenant_id=meter.tenant_id)
        db.add(info)
    info.owner, info.accuracy_class, info.warranty_until, info.updated_by = owner or "CITY", (accuracy_class or "").strip() or None, warranty_until, ctx.username


async def meter_facts(db: AsyncSession, meter: Optional[WaterMeter]) -> Dict[str, Any]:
    info = await db.get(WaterMeterInfo, meter.id) if meter else None
    return {"owner": info.owner if info else "CITY", "accuracyClass": info.accuracy_class if info else None, "warrantyUntil": info.warranty_until if info else None,
            "inWarranty": bool(info and info.warranty_until and info.warranty_until >= today())}


@router.put("/connections/{consumer_no}/meter/details")
async def set_meter_details(consumer_no: str, payload: MeterInfoIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("meter.manage")
    conn = await load_connection(db, ctx, consumer_no=consumer_no)
    meter = await db.scalar(select(WaterMeter).where(WaterMeter.connection_id == conn.id, WaterMeter.status.in_(["ACTIVE", "FAULTY"])))
    if meter is None:
        raise not_found("No meter is fixed on this connection.")
    await check_meter(db, ctx.tenant_id, meter.make, payload.owner)
    await save_meter_info(db, ctx, meter, payload.owner, payload.accuracy_class, payload.warranty_until)
    audit(db, ctx, "METER_DETAILS", "meter", meter.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return {"message": "Meter details saved"}


@router.post("/connections/{consumer_no}/concession", status_code=201)
async def give_concession(consumer_no: str, payload: ConcessionIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """A household below the poverty line, by its ration card. Used on every bill whose period starts inside the dates."""
    ctx.require("connection.edit")
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    rule = await get_setting(db, ctx.tenant_id, "concession.BPL")
    if conn.category_code not in (rule.get("categories") or []):
        raise bad_request("The concession is not for this category of connection.")
    if payload.to_date and payload.to_date < payload.from_date:
        raise bad_request("The last day cannot be before the first.")
    if await active_concession(db, conn.id, payload.from_date) is not None:
        raise conflict("This connection already has the concession on that date.")
    card = payload.card_no.strip().upper()
    other = await db.scalar(select(WaterConnection.consumer_no).join(WaterConcession, WaterConcession.connection_id == WaterConnection.id).where(
        WaterConcession.tenant_id == ctx.tenant_id, WaterConcession.card_no == card, WaterConnection.id != conn.id, WaterConnection.status != "CLOSED",
        or_(WaterConcession.to_date.is_(None), WaterConcession.to_date >= payload.from_date)).limit(1))
    if other:
        raise conflict(f"This card already gives the concession to {other}.")
    db.add(WaterConcession(tenant_id=ctx.tenant_id, connection_id=conn.id, card_no=card, from_date=payload.from_date, to_date=payload.to_date, document_ref=payload.document_ref,
                           created_by=ctx.username))
    timeline(db, ctx, "connection", conn.id, "CONCESSION_GIVEN", f"Card {card}")
    audit(db, ctx, "CONCESSION_GIVEN", "connection", conn.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return {"message": f"Concession on from {payload.from_date:%d-%m-%Y}"}


@router.post("/connections/{consumer_no}/concession/end")
async def end_concession(consumer_no: str, payload: ReasonIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.edit")
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    c = await active_concession(db, conn.id, today())
    if c is None:
        raise not_found("This connection has no concession today.")
    c.to_date, c.ended_reason = today(), payload.reason
    timeline(db, ctx, "connection", conn.id, "CONCESSION_ENDED", payload.reason)
    audit(db, ctx, "CONCESSION_ENDED", "connection", conn.id, None, {"reason": payload.reason})
    await db.commit()
    return {"message": "The concession ends today"}


# ------------------------------------------------------------------------------------------------
# All of it, for one connection
# ------------------------------------------------------------------------------------------------

async def service_of(db: AsyncSession, conn: WaterConnection) -> Dict[str, Any]:
    from .sewer import scheme_for, service_dict
    from .temporary import temporary_dict
    sewer = await db.get(WaterSewerService, conn.id)
    scheme = await db.get(WaterSewerScheme, sewer.scheme_id) if sewer and sewer.scheme_id else None
    rel, account, temp = await db.get(WaterRelated, conn.id), await db.get(WaterBulkAccount, conn.id), await db.get(WaterTemporary, conn.id)
    parent = await db.get(WaterConnection, rel.parent_id) if rel else None
    others = (await db.execute(select(WaterRelated, WaterConnection).join(WaterConnection, WaterConnection.id == WaterRelated.connection_id).where(
        WaterRelated.parent_id == conn.id, WaterRelated.kind != "UNIT", WaterConnection.status != "CLOSED").order_by(WaterConnection.consumer_no))).all()
    units = await db.scalar(select(func.count()).select_from(WaterRelated).where(WaterRelated.parent_id == conn.id, WaterRelated.kind == "UNIT", WaterRelated.is_active.is_(True)))
    c = await active_concession(db, conn.id, today())
    # a house in a sewer area has a record from the first day, as not joined: that house can join just like one with no record yet
    available = sewer.state == "NOT_CONNECTED" if sewer else rel is None and temp is None and await scheme_for(db, conn) is not None
    return {
        "sewer": service_dict(sewer, scheme) if sewer else None, "sewerAvailable": available,
        "building": {"association": account.association, "billTo": account.bill_to, "splitBy": account.split_by, "units": units or 0} if account else None,
        "relatedTo": {"kind": rel.kind, "kindText": RELATED_TEXT[rel.kind], "consumerNo": parent.consumer_no, "consumerName": parent.consumer_name, "label": rel.label,
                      "areaSqft": float(rel.area_sqft) if rel.area_sqft else None, "segmentNo": rel.segment_no} if rel and rel.is_active else None,
        "related": [{"kind": r.kind, "kindText": RELATED_TEXT[r.kind], "consumerNo": x.consumer_no, "categoryCode": x.category_code, "label": r.label} for r, x in others],
        "temporary": temporary_dict(temp) if temp else None,
        "concession": {"cardNo": f"…{c.card_no[-4:]}", "fromDate": c.from_date, "toDate": c.to_date} if c else None,
        "changes": await waiting_changes(db, conn),
    }
