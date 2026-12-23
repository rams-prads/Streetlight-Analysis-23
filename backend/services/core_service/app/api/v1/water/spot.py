"""
At the consumer's door (SRS WTR-FR-012): the reader takes the reading, the bill is raised at once and may be paid there. Also readings somebody
asks for outside the round, for a fee, and one bill for a property's water and tax (WTR-FR-017).
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import cycle_for_date, money
from app.db.ptx_models import PtxCitizenLink, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterBill, WaterConnection, WaterReading, utcnow
from app.db.water_service_models import WaterSpecialReading
from app.schemas.water import ReadingIn
from app.schemas.water_service import ReasonIn, SpecialReadingDone, SpecialReadingIn, SpotBillIn, SpotPayment
from .billing import bill_now, printable_bill
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, balances, conflict, dues_summary, get_setting, load_connection, new_doc_no, not_found, page, paginate, post_ledger, timeline, today,
    ward_maps, water_context,
)
from .meters import active_meter, ingest_reading, last_accepted_value
from .payments import receipt_dict, take_payment
from .property_link import _on_property, citizen_may_open
from .settlement import offer_dict

router = APIRouter(route_class=WaterAPIRoute)


@router.post("/spot/bill", status_code=201)
async def spot_bill(payload: SpotBillIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Reading and bill in one visit. A reading that looks wrong is kept for the officer and no bill is given."""
    ctx.require("reading.capture")
    ctx.require("spot.bill")
    conn = await load_connection(db, ctx, consumer_no=payload.consumer_no, for_update=True)
    got = await ingest_reading(db, ctx, ReadingIn(**payload.model_dump()), "FIELD", conn)
    if got["result"] == "DUPLICATE_IGNORED":
        r = await db.get(WaterReading, got["readingId"])
        bill = await db.scalar(select(WaterBill).where(WaterBill.connection_id == conn.id, WaterBill.cycle == r.cycle))
        return {"billed": bill is not None, "reason": None if bill else "The reading is with the officer", "bill": await printable_bill(db, ctx.tenant_id, bill, conn) if bill else None}
    result = await bill_now(db, ctx, conn, got["cycle"])
    bill = await db.scalar(select(WaterBill).where(WaterBill.connection_id == conn.id, WaterBill.cycle == got["cycle"]))
    if bill is not None:
        audit(db, ctx, "SPOT_BILL", "bill", bill.id, None, {"consumerNo": conn.consumer_no, "billNo": bill.bill_no, "amount": float(bill.current_demand)})
    await db.commit()
    if bill is None:
        return {"billed": False, "flag": got.get("flag"), "reason": result.get("reason"), "bill": None}
    return {"billed": True, "reason": None, "bill": await printable_bill(db, ctx.tenant_id, bill, conn), "dues": dues_summary(await balances(db, ctx.tenant_id, connection_id=conn.id)),
            "offer": await offer_dict(db, conn), "modes": (await get_setting(db, ctx.tenant_id, "spotBill")).get("collect") or []}


@router.post("/spot/payments", status_code=201)
async def spot_payment(payload: SpotPayment, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The meter reader takes the payment with the bill. It goes into their day-end closing like any collector's."""
    if not ctx.can("payment.collect"):
        ctx.require("spot.collect")
    modes = (await get_setting(db, ctx.tenant_id, "spotBill")).get("collect") or []
    if payload.mode not in modes:
        raise bad_request(f"At the door the city takes: {', '.join(modes) or 'no payments'}.")
    if payload.mode != "CASH" and not (payload.reference_no or "").strip():
        raise bad_request("Enter the payment's reference number.")
    conn = await load_connection(db, ctx, consumer_no=payload.consumer_no, for_update=True)
    if conn.status == "CLOSED":
        raise bad_request("This connection is permanently closed.")
    receipt = await take_payment(db, ctx, conn=conn, app=None, amount=payload.amount, mode=payload.mode, channel="FIELD", idempotency_key=f"DOOR:{payload.idempotency_key}",
                                 instrument_no=(payload.reference_no or "").strip() or None)
    await db.commit()
    return receipt_dict(receipt, conn.consumer_no)


# ------------------------------------------------------------------------------------------------
# Special readings
# ------------------------------------------------------------------------------------------------

def _special(s: WaterSpecialReading, c: WaterConnection, wards: Dict) -> Dict[str, Any]:
    text = {"ASKED": "Late" if s.wanted_on < today() else "To be read", "DONE": "Read", "CANCELLED": "Cancelled"}[s.state]
    return {"requestNo": s.request_no, "consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "wardNumber": (wards.get(s.ward_id) or {}).get("wardNumber"),
            "reason": s.reason, "wantedOn": s.wanted_on, "fee": float(s.fee), "state": s.state, "stateText": text, "doneBy": s.done_by, "doneAt": s.done_at, "createdAt": s.created_at}


@router.get("/special-readings")
async def list_special(state: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    S, C = WaterSpecialReading, WaterConnection
    mine = (S.tenant_id == ctx.tenant_id, ctx.ward_filter(S.ward_id))
    stmt = select(S, C).join(C, C.id == S.connection_id).where(*mine)
    if state:
        stmt = stmt.where(S.state == state.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.request_no.ilike(like), C.consumer_no.ilike(like), C.consumer_name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(S.state, S.wanted_on), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    waiting = await db.scalar(select(func.count()).select_from(S).where(*mine, S.state == "ASKED"))
    return {**page([_special(s, c, wards) for s, c in rows], total, skip, limit), "waiting": waiting or 0, "fee": float((await get_setting(db, ctx.tenant_id, "specialReading")).get("fee") or 0)}


async def ask_special(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, reason: str, wanted_on: datetime.date) -> WaterSpecialReading:
    if conn.status != "ACTIVE" or not conn.is_metered:
        raise bad_request("A reading can be asked for only on a running connection with a meter.")
    if wanted_on < today():
        raise bad_request("Choose today or a later day.")
    if await db.scalar(select(WaterSpecialReading.id).where(WaterSpecialReading.connection_id == conn.id, WaterSpecialReading.state == "ASKED")):
        raise conflict("A special reading is already waiting for this connection.")
    fee = money((await get_setting(db, ctx.tenant_id, "specialReading")).get("fee") or 0)
    s = WaterSpecialReading(tenant_id=ctx.tenant_id, request_no=await new_doc_no(db, ctx.tenant_id, "WSR", "special_reading"), connection_id=conn.id, ward_id=conn.ward_id,
                            reason=reason.strip(), wanted_on=wanted_on, fee=fee, created_by=ctx.username)
    db.add(s)
    await db.flush()
    if fee > 0:
        await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="FEE", component="SPECIAL_READING_FEE", bucket="FEE", amount=fee, ward_id=conn.ward_id,
                          reference_no=s.request_no, narration=f"Special reading {s.request_no}")
    timeline(db, ctx, "connection", conn.id, "SPECIAL_READING_ASKED", reason)
    audit(db, ctx, "SPECIAL_READING_ASKED", "connection", conn.id, None, {"requestNo": s.request_no, "fee": float(fee)})
    return s


@router.post("/special-readings", status_code=201)
async def new_special(payload: SpecialReadingIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.view")
    ctx.require("application.create")
    s = await ask_special(db, ctx, await load_connection(db, ctx, consumer_no=payload.consumer_no, for_update=True), payload.reason, payload.wanted_on)
    await db.commit()
    return {"message": f"Request {s.request_no} made. ₹{s.fee} is added to the account.", "requestNo": s.request_no}


async def _load_special(db: AsyncSession, ctx: WaterContext, request_no: str):
    s = await db.scalar(select(WaterSpecialReading).where(WaterSpecialReading.tenant_id == ctx.tenant_id, WaterSpecialReading.request_no == request_no).with_for_update())
    if s is None:
        raise not_found(f"Request {request_no} not found.")
    ctx.ensure_scope(s.ward_id)
    if s.state != "ASKED":
        raise bad_request("This request is already finished.")
    return s, await db.get(WaterConnection, s.connection_id)


@router.post("/special-readings/{request_no}/done")
async def special_done(request_no: str, payload: SpecialReadingDone, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """This period's reading if its bill is not raised yet; after the bill it is only kept, and the next bill still counts from the billed reading."""
    ctx.require("reading.capture")
    s, conn = await _load_special(db, ctx, request_no)
    cycle = cycle_for_date(today(), int(await get_setting(db, ctx.tenant_id, "billing.cycleMonths")))
    if await db.scalar(select(WaterBill.id).where(WaterBill.connection_id == conn.id, WaterBill.cycle == cycle)):
        meter = await active_meter(db, conn.id)
        if meter is None:
            raise bad_request("No meter is fixed on this connection.")
        last = await last_accepted_value(db, meter.id, "9999-99")
        if last is not None and payload.reading_value < last:
            raise bad_request(f"The reading {payload.reading_value} is less than the last one, {last}.")
        r = WaterReading(tenant_id=ctx.tenant_id, connection_id=conn.id, meter_id=meter.id, route_id=conn.route_id, cycle=cycle, reading_at=utcnow(), reading_value=payload.reading_value,
                         previous_value=last, photo_ref=payload.photo_ref, latitude=payload.latitude, longitude=payload.longitude, source="FIELD", captured_by=ctx.username,
                         status="ON_REQUEST", flag="NONE")
        db.add(r)
        await db.flush()
        got = {"readingId": r.id, "status": r.status}
    else:
        got = await ingest_reading(db, ctx, ReadingIn(consumer_no=conn.consumer_no, reading_value=float(payload.reading_value), photo_ref=payload.photo_ref, latitude=payload.latitude,
                                                      longitude=payload.longitude), "OFFICE" if payload.latitude is None else "FIELD", conn)
    s.state, s.reading_id, s.done_by, s.done_at = "DONE", got["readingId"], ctx.username, utcnow()
    timeline(db, ctx, "connection", conn.id, "SPECIAL_READING_DONE", f"{payload.reading_value}")
    await db.commit()
    return {"message": "Reading saved" + (" and sent to the officer to check" if got.get("status") == "PENDING_REVIEW" else ""), "status": got.get("status")}


@router.post("/special-readings/{request_no}/cancel")
async def special_cancel(request_no: str, payload: ReasonIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.edit")
    s, conn = await _load_special(db, ctx, request_no)
    s.state, s.done_by, s.done_at = "CANCELLED", ctx.username, utcnow()
    if s.fee > 0:
        await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="FEE", component="SPECIAL_READING_FEE", bucket="FEE", amount=-money(s.fee), ward_id=conn.ward_id,
                          reference_no=s.request_no, narration=f"Special reading cancelled: {payload.reason}")
    audit(db, ctx, "SPECIAL_READING_CANCELLED", "connection", conn.id, None, {"requestNo": s.request_no, "reason": payload.reason})
    await db.commit()
    return {"message": "Request cancelled and its charge taken off"}


# ------------------------------------------------------------------------------------------------
# One bill for a property (WTR-FR-017). Each part is still paid to its own account.
# ------------------------------------------------------------------------------------------------

async def combined(db: AsyncSession, tenant_id: str, prop: PtxProperty) -> Dict[str, Any]:
    from app.api.v1.ptx.common import balances as tax_balances, dues_total as tax_total
    from app.api.v1.uch.billing import on_property
    tax = tax_total(await tax_balances(db, tenant_id, prop.id))
    conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == tenant_id, WaterConnection.status != "CLOSED", _on_property(prop))
                              .order_by(WaterConnection.consumer_no))).scalars().all()
    water: List[Dict[str, Any]] = []
    total = Decimal(str(tax))
    for c in conns:
        dues = dues_summary(await balances(db, tenant_id, connection_id=c.id))
        last = await db.scalar(select(WaterBill).where(WaterBill.connection_id == c.id).order_by(WaterBill.period_from.desc()).limit(1))
        total += Decimal(str(dues["totalDue"]))
        water.append({"consumerNo": c.consumer_no, "consumerName": c.consumer_name, "billNo": last.bill_no if last else None, "dueDate": last.due_date if last else None, "due": dues["totalDue"]})
    charges = [{**x, "due": float(x["due"])} for x in await on_property(db, tenant_id, prop.id)]  # waste and other user charges (UCH-FR-007)
    total += sum((Decimal(str(x["due"])) for x in charges), Decimal("0"))
    return {"upin": prop.upin, "address": prop.address, "propertyTax": float(tax), "water": water, "userCharges": charges, "total": float(money(total))}


async def combined_on(db: AsyncSession, tenant_id: str) -> bool:
    return bool((await get_setting(db, tenant_id, "combinedBill")).get("enabled"))


@router.get("/combined-bill")
async def combined_bill(upin: Optional[str] = Query(None), consumer_no: Optional[str] = Query(None, alias="consumerNo"), mobile: Optional[str] = Query(None),
                        ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Staff ask by property or connection; a consumer only for a property under their own sign-in."""
    if not await combined_on(db, ctx.tenant_id):
        return {"enabled": False, "bill": None}
    staff = ctx.can("billing.view")
    conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.consumer_no == consumer_no.strip().upper())) if consumer_no else None
    key = (upin or (conn.upin if conn else "") or "").strip().upper()
    prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.upin == key)) if key else None
    if prop is None:
        raise not_found("No property was found for this. The connection may not be linked to its property yet.")
    if staff:
        ctx.ensure_scope(prop.ward_id)
    else:
        ctx.require("payment.online")
        # the water mobile alone does not open somebody's property tax
        if not await db.scalar(select(PtxCitizenLink.id).where(PtxCitizenLink.tenant_id == ctx.tenant_id, PtxCitizenLink.username == ctx.username, PtxCitizenLink.property_id == prop.id)):
            raise not_found("Add this property to your account in Property Tax first.")
    return {"enabled": True, "bill": await combined(db, ctx.tenant_id, prop)}


# ------------------------------------------------------------------------------------------------
# Everything about the connection, for its holder
# ------------------------------------------------------------------------------------------------

@router.get("/citizen/service")
async def citizen_service(consumer_no: str = Query(..., alias="consumerNo"), mobile: Optional[str] = Query(None),
                          ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    from .hearings import cases_of
    from .related import service_of
    ctx.require("payment.online")
    conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.consumer_no == consumer_no.strip().upper()))
    if not await citizen_may_open(db, ctx, conn, mobile):
        raise not_found("Consumer number and registered mobile number do not match our records.")
    waiting = await db.scalar(select(WaterSpecialReading).where(WaterSpecialReading.connection_id == conn.id, WaterSpecialReading.state == "ASKED"))
    return {**await service_of(db, conn), **await cases_of(db, conn), "offer": await offer_dict(db, conn), "combinedBill": await combined_on(db, ctx.tenant_id),
            "specialReading": {"fee": float((await get_setting(db, ctx.tenant_id, "specialReading")).get("fee") or 0), "canAsk": conn.status == "ACTIVE" and conn.is_metered and waiting is None,
                               "wantedOn": waiting.wanted_on if waiting else None}}


@router.post("/citizen/special-readings", status_code=201)
async def citizen_special(payload: SpecialReadingIn, mobile: Optional[str] = Query(None), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payment.online")
    conn = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.consumer_no == payload.consumer_no.strip().upper()).with_for_update())
    if not await citizen_may_open(db, ctx, conn, mobile):
        raise not_found("Consumer number and registered mobile number do not match our records.")
    s = await ask_special(db, ctx, conn, payload.reason, payload.wanted_on)
    await db.commit()
    return {"message": f"Request {s.request_no} made. ₹{s.fee} will be on your account.", "requestNo": s.request_no}
