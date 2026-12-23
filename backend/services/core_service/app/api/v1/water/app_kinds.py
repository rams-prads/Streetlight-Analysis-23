"""
The kinds of application beyond a new connection and simple changes (SRS WTR-FR-003, 006, 008 and 009): sewer, temporary, part-property and
additional connections, moving a connection, and changing between metered and non-metered. applications.py runs the steps for every kind and
calls these for what differs: the details asked, the charges, and what happens when the last step is done.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import cycle_for_date, money
from app.db.models import Ward
from app.db.ptx_models import PtxProperty
from app.db.ptx_parcel_models import PtxSegment
from app.db.water_models import WaterApplication, WaterBill, WaterConnection, WaterMeter, WaterReading
from app.db.water_service_models import WaterRelated, WaterSewerService, WaterTemporary
from app.schemas.water import ApplicationCreate, ReadingIn
from . import roadcuts
from .charges import change_from_next_period
from .common import WaterContext, bad_request, emit_event, get_setting, timeline, today
from .connections import record_change
from .meters import active_meter, ingest_reading
from .network import place_connections
from .related import save_meter_info
from .sewer import join

NEW_PLACE = {"NEW_CONNECTION", "TEMP_CONNECTION"}  # applied for with a name and an address, not on a connection
ON_CONNECTION = {"SEWER_CONNECTION", "PART_CONNECTION", "ADDITIONAL_CONNECTION", "SHIFTING", "METER_CONVERSION"}
MAKES_CONNECTION = {"TEMP_CONNECTION", "PART_CONNECTION", "ADDITIONAL_CONNECTION"}


async def _pipe(db: AsyncSession, ctx: WaterContext, size) -> int:
    fees = await get_setting(db, ctx.tenant_id, "fees.connection")
    if not size or str(size) not in fees.get("byPipeSizeMm", {}):
        raise bad_request(f"Choose a pipe size from the fee table: {', '.join(sorted(fees['byPipeSizeMm'], key=int))} mm.")
    return int(size)


async def new_place_details(db: AsyncSession, ctx: WaterContext, p: ApplicationCreate) -> Dict[str, Any]:
    """TEMP_CONNECTION: what is asked beside the name and place."""
    from .temporary import check_dates, permit_check
    rule = await get_setting(db, ctx.tenant_id, "temporary")
    if p.purpose not in (rule.get("categoryByPurpose") or {}):
        raise bad_request("Choose what the temporary connection is for.")
    start, end = await check_dates(db, ctx.tenant_id, p.valid_from, p.valid_to)
    permit = (p.permit_no or "").strip().upper()
    if not permit:
        raise bad_request("Enter the building permission number." if p.purpose == "CONSTRUCTION" else "Enter the number of the permission for the event.")
    found = await permit_check(db, ctx.tenant_id, permit) if p.purpose == "CONSTRUCTION" else None
    if found and found["status"] in ("REJECTED", "REVOKED"):
        raise bad_request(f"Building permission {permit} is {found['status'].lower()}, so no connection can be given on it.")
    return {"purpose": p.purpose, "permitNo": permit, "permitFound": found, "validFrom": start.isoformat(), "validTo": end.isoformat(),
            "categoryCode": rule["categoryByPurpose"][p.purpose], "isMetered": True if p.is_metered is None else p.is_metered}


async def change_details(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, p: ApplicationCreate, category) -> Dict[str, Any]:
    """The kinds asked for on a connection. `category` is applications._validate_category."""
    kind, sewer = p.app_type, await db.get(WaterSewerService, conn.id)
    related = await db.get(WaterRelated, conn.id)
    if related is not None and related.kind == "UNIT" and related.is_active:
        raise bad_request("This is a flat billed with its building. Apply on the building's connection.")
    if kind == "SEWER_CONNECTION":
        if sewer is not None and sewer.state == "CONNECTED":
            raise bad_request("This connection is already joined to the sewer.")
        return {"plotAreaSqm": float(p.plot_area_sqm) if p.plot_area_sqm else None, "categoryCode": conn.category_code}
    if sewer is not None and sewer.kind == "SEWER_ONLY":
        raise bad_request("This number is for the sewer only; it has no water connection to change.")
    if kind in MAKES_CONNECTION:
        code = await category(db, ctx.tenant_id, p.category_code or (conn.category_code if kind == "ADDITIONAL_CONNECTION" else None))
        out = {"parentNo": conn.consumer_no, "categoryCode": code, "pipeSizeMm": await _pipe(db, ctx, p.pipe_size_mm), "isMetered": True if p.is_metered is None else p.is_metered,
               "holderName": (p.applicant_name or "").strip() or conn.consumer_name, "holderMobile": p.mobile_number or conn.mobile_number, "label": (p.label or "").strip() or None}
        if kind == "PART_CONNECTION":
            if code == conn.category_code:
                raise bad_request("A part connection is for a part used differently. Choose that part's category.")
            if not p.area_sqft:
                raise bad_request("Enter the area of the part in square feet.")
            segment = (p.segment_no or "").strip().upper() or None
            if segment:
                s = await db.scalar(select(PtxSegment).join(PtxProperty, PtxProperty.id == PtxSegment.property_id).where(
                    PtxSegment.tenant_id == ctx.tenant_id, PtxSegment.segment_no == segment, PtxProperty.upin == (conn.upin or "")))
                if s is None:
                    raise bad_request(f"Property Tax has no part {segment} on this connection's property.")
            out.update(areaSqft=float(p.area_sqft), segmentNo=segment)
        elif not (p.reason or "").strip():
            raise bad_request("Say why another connection is needed.")
        return out
    if kind == "SHIFTING":
        if not (p.address or "").strip():
            raise bad_request("Enter the address the connection moves to.")
        ward_id = p.ward_id or conn.ward_id
        if not await db.scalar(select(Ward.id).where(Ward.id == ward_id, Ward.tenant_id == ctx.tenant_id)):
            raise bad_request("Ward not found.")
        return {"fromAddress": conn.address, "toAddress": p.address.strip(), "toDoorNo": (p.door_no or "").strip() or None, "toWardId": ward_id, "toLatitude": p.latitude,
                "toLongitude": p.longitude}
    if p.is_metered is None or p.is_metered == conn.is_metered:
        raise bad_request(f"The connection is already {'metered' if conn.is_metered else 'non-metered'}.")
    return {"toMetered": p.is_metered, "isMetered": p.is_metered, "sizeMm": conn.pipe_size_mm}


async def estimate(db: AsyncSession, ctx: WaterContext, app: WaterApplication, d: Dict[str, Any]) -> List[Dict[str, Any]]:
    fees, changes = await get_setting(db, ctx.tenant_id, "fees.connection"), await get_setting(db, ctx.tenant_id, "fees.changes")
    kind, lines = app.app_type, []
    add = lambda component, label, amount: lines.append({"component": component, "label": label, "amount": money(amount or 0)})  # noqa: E731
    if kind == "SEWER_CONNECTION":
        rule = await get_setting(db, ctx.tenant_id, "sewer")
        add("SEWER_CONNECTION_FEE", "Sewer connection charge", (rule.get("connectionFee") or {}).get(d["categoryCode"]))
        have = await db.get(WaterSewerService, app.connection_id) if app.connection_id else None
        if d.get("plotAreaSqm") and not (have and have.development_charge):
            add("DEVELOPMENT_CHARGE", f"Development charge, once ({d['plotAreaSqm']:g} sq m)", Decimal(str(d["plotAreaSqm"])) * Decimal(str(rule.get("developmentChargePerSqm") or 0)))
    elif kind == "TEMP_CONNECTION":
        rule = await get_setting(db, ctx.tenant_id, "temporary")
        add("CONNECTION_FEE", "Temporary connection charge", rule.get("fee"))
        add("DEPOSIT", "Deposit, returned after the final bill", (rule.get("depositByPurpose") or {}).get(d["purpose"]))
    elif kind in MAKES_CONNECTION:
        add("CONNECTION_FEE", f"Connection charge ({d['pipeSizeMm']} mm)", fees["byPipeSizeMm"][str(d["pipeSizeMm"])])
        add("DEPOSIT", "Security deposit", (fees.get("depositByCategory") or {}).get(d["categoryCode"]))
    elif kind == "SHIFTING":
        add("CONNECTION_FEE", "Charge for moving the connection", changes.get("shifting"))
    elif kind == "METER_CONVERSION":
        add("CONNECTION_FEE", "Charge for changing to a meter" if d["toMetered"] else "Charge for taking the meter out", changes.get("conversion"))
    metres = Decimal(str(d.get("roadCuttingMetres") or 0))
    if metres > 0:
        add("ROAD_CUTTING", f"Road cutting ({metres:g} m)", metres * await roadcuts.rate_of(db, ctx.tenant_id, d.get("roadSurface")))
    return lines


def inspected(app: WaterApplication, d: Dict[str, Any], data: Dict[str, Any]) -> None:
    """What the inspector measures for a sewer connection: the line to join and the plot, which the development charge is on."""
    if app.app_type != "SEWER_CONNECTION":
        return
    if data.get("plotAreaSqm") not in (None, ""):
        try:
            d["plotAreaSqm"] = float(data["plotAreaSqm"])
        except (TypeError, ValueError):
            raise bad_request("The plot area must be a number of square metres.")
    if not d.get("plotAreaSqm") or d["plotAreaSqm"] <= 0:
        raise bad_request("Enter the plot area in square metres.")
    d["sewerLineNo"] = str(data.get("sewerLineNo") or "").strip() or None


def before_meter_goes(d: Dict[str, Any], data: Dict[str, Any]) -> None:
    """The work order that takes a meter out needs its last reading."""
    if d.get("toMetered") is False:
        try:
            d["finalReading"] = float(data["finalReading"])
        except (KeyError, TypeError, ValueError):
            raise bad_request("Enter the meter's final reading.")


async def connection_made(db: AsyncSession, ctx: WaterContext, app: WaterApplication, conn: WaterConnection, d: Dict[str, Any], parent_id) -> None:
    if app.app_type == "TEMP_CONNECTION":
        db.add(WaterTemporary(connection_id=conn.id, tenant_id=conn.tenant_id, purpose=d["purpose"], permit_no=d["permitNo"], valid_from=max(datetime.date.fromisoformat(d["validFrom"]), today()),
                              valid_to=datetime.date.fromisoformat(d["validTo"]), updated_by=ctx.username))
    elif app.app_type in ("PART_CONNECTION", "ADDITIONAL_CONNECTION"):
        db.add(WaterRelated(connection_id=conn.id, tenant_id=conn.tenant_id, parent_id=parent_id, kind=app.app_type.split("_")[0], label=d.get("label"), area_sqft=d.get("areaSqft"),
                            segment_no=d.get("segmentNo"), created_by=ctx.username))
    elif app.app_type == "SEWER_CONNECTION":  # a property with its own water
        await sewer_joined(db, ctx, app, conn, d, "SEWER_ONLY")
    await db.flush()


async def sewer_joined(db: AsyncSession, ctx: WaterContext, app: WaterApplication, conn: WaterConnection, d: Dict[str, Any], kind: str) -> None:
    import json
    paid = next((x["amount"] for x in json.loads(app.estimate_json or "[]") if x["component"] == "DEVELOPMENT_CHARGE"), None)
    v = await join(db, ctx, conn, kind=kind, line_no=d.get("sewerLineNo"), plot_area=d.get("plotAreaSqm"), development_charge=paid, application_no=app.application_no)
    timeline(db, ctx, "connection", conn.id, "SEWER_JOINED", f"{app.application_no}; charge from {v.charge_from:%d-%m-%Y}")


async def approved(db: AsyncSession, ctx: WaterContext, app: WaterApplication, conn: WaterConnection, d: Dict[str, Any], remark: str) -> None:
    reason = f"{app.application_no}: {remark}"
    if app.app_type == "SHIFTING":
        for field, value in (("address", d["toAddress"]), ("door_no", d["toDoorNo"]), ("ward_id", d["toWardId"]), ("latitude", d["toLatitude"]), ("longitude", d["toLongitude"]),
                             ("location_pending", d["toLatitude"] is None or d["toLongitude"] is None)):
            if field == "ward_id" and value != conn.ward_id:
                record_change(db, ctx, conn, "zone_id", await db.scalar(select(Ward.zone_id).where(Ward.id == value)), reason)
                record_change(db, ctx, conn, "route_id", None, reason)  # the reader's round there is chosen again
            record_change(db, ctx, conn, field, value, reason)
        await db.flush()
        await place_connections(db, ctx.tenant_id, ctx.username)
        emit_event(db, ctx.tenant_id, "connection.changed", conn.id, {"consumerNo": conn.consumer_no, "fields": ["address", "location"]})
    elif app.app_type == "METER_CONVERSION":
        if d["toMetered"]:
            m = d["meter"]
            meter = WaterMeter(tenant_id=ctx.tenant_id, connection_id=conn.id, serial_no=m["serialNo"], make=m["make"], size_mm=int(m["sizeMm"]), seal_no=m.get("sealNo"),
                               initial_reading=Decimal(str(m.get("initialReading", 0))), fixed_on=datetime.date.fromisoformat(str(m["fixedOn"])), status="ACTIVE", created_by=ctx.username)
            db.add(meter)
            await db.flush()
            await meter_details(db, ctx, meter, m)
            emit_event(db, ctx.tenant_id, "meter.fixed", conn.id, {"consumerNo": conn.consumer_no, "serialNo": meter.serial_no, "make": meter.make, "sizeMm": meter.size_mm})
        else:
            meter = await active_meter(db, conn.id)
            cycle = cycle_for_date(today(), int(await get_setting(db, ctx.tenant_id, "billing.cycleMonths")))
            billed = await db.scalar(select(WaterBill.id).where(WaterBill.connection_id == conn.id, WaterBill.cycle == cycle))
            if meter is not None:
                if not billed and conn.status == "ACTIVE":  # this period is still billed on the meter, to its final reading
                    got = await ingest_reading(db, ctx, ReadingIn(consumer_no=conn.consumer_no, reading_value=d["finalReading"]), "OFFICE", conn)
                    if got["flag"] == "LOWER_THAN_LAST":
                        raise bad_request("The final reading is less than the last one. Send the work order back.")
                    (await db.get(WaterReading, got["readingId"])).status = "ACCEPTED"
                meter.status, meter.removed_on, meter.final_reading = "REMOVED", today(), Decimal(str(d["finalReading"]))
        await change_from_next_period(db, ctx, conn, "is_metered", d["toMetered"], app.application_no, remark)


async def meter_details(db: AsyncSession, ctx: WaterContext, meter: WaterMeter, m: Dict[str, Any]) -> None:
    until = m.get("warrantyUntil")
    await save_meter_info(db, ctx, meter, m.get("owner"), m.get("accuracyClass"), datetime.date.fromisoformat(str(until)) if until else None)
