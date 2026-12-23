"""
Connections for a building site or an event (SRS WTR-FR-006): given for a set time against a deposit. The holder is reminded before the end;
after it the connection is listed for closing, which takes the final reading, raises the final bill, uses the deposit for what is owed and
sends the rest for refund approval.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import compute_slab_charges, cycle_for_date, money, qty
from app.db.bpm_models import BpmApplication
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterApproval, WaterBill, WaterConnection, WaterReading, utcnow
from app.db.water_service_models import WaterTemporary
from app.schemas.water import ReadingIn
from app.schemas.water_service import CloseIn, ExtendIn
from .billing import bill_now, tariff_in_force
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, balances, bucket_component, dues_total, dumps, emit_event, get_setting, load_connection, loads, not_found, notify, page,
    paginate, post_ledger, timeline, today, ward_maps, water_context,
)
from .connections import bulk_balances, record_change
from .meters import active_meter, ingest_reading, last_accepted_value

router = APIRouter(route_class=WaterAPIRoute)

PURPOSE = {"CONSTRUCTION": ("Building work", "నిర్మాణ పని"), "EVENT": ("Event", "కార్యక్రమం")}


def temporary_dict(t: WaterTemporary) -> Dict[str, Any]:
    left = (t.valid_to - today()).days
    if t.state == "ENDED":
        text = "Closed"
    elif left < 0:
        text = f"Ended {-left} day{'' if left == -1 else 's'} ago, to be closed"
    else:
        text = "Ends today" if left == 0 else f"{left} day{'' if left == 1 else 's'} left"
    return {"purpose": t.purpose, "purposeEn": PURPOSE[t.purpose][0], "purposeTe": PURPOSE[t.purpose][1], "permitNo": t.permit_no, "validFrom": t.valid_from, "validTo": t.valid_to,
            "state": t.state if t.state == "ENDED" or left >= 0 else "EXPIRED", "stateText": text, "daysLeft": left, "extensions": t.extensions, "endedAt": t.ended_at,
            "finalBillNo": t.final_bill_no}


async def permit_check(db: AsyncSession, tenant_id: str, permit_no: Optional[str]) -> Optional[Dict[str, Any]]:
    """What Building Permissions says about a permit number; None when it has no such permit."""
    if not (permit_no or "").strip():
        return None
    p = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.permit_no == permit_no.strip().upper()))
    return {"permitNo": p.permit_no, "project": p.project_name, "status": p.status, "validUntil": p.valid_until.date() if p.valid_until else None} if p else None


async def check_dates(db: AsyncSession, tenant_id: str, start: Optional[datetime.date], end: Optional[datetime.date]) -> Tuple[datetime.date, datetime.date]:
    if not start or not end:
        raise bad_request("Enter the first and the last day the connection is needed.")
    longest = int((await get_setting(db, tenant_id, "temporary")).get("maxDays") or 180)
    if end < start or end < today():
        raise bad_request("The last day must be today or later, and not before the first.")
    if (end - start).days + 1 > longest:
        raise bad_request(f"A temporary connection is for {longest} days at most.")
    return start, end


@router.get("/temporary")
async def list_temporary(state: Optional[str] = Query(None, description="ACTIVE, EXPIRED or ENDED"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                         limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    T, C = WaterTemporary, WaterConnection
    mine = (T.tenant_id == ctx.tenant_id, ctx.ward_filter(C.ward_id))
    which = {"ACTIVE": (T.state == "ACTIVE", T.valid_to >= today()), "EXPIRED": (T.state == "ACTIVE", T.valid_to < today()), "ENDED": (T.state == "ENDED",)}
    stmt = select(T, C).join(C, C.id == T.connection_id).where(*mine)
    if state:
        if state.upper() not in which:
            raise bad_request("Choose running, ended or closed connections.")
        stmt = stmt.where(*which[state.upper()])
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.consumer_no.ilike(like), C.consumer_name.ilike(like), T.permit_no.ilike(like), C.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(T.state, T.valid_to), skip, limit)
    counts = {k: await db.scalar(select(func.count()).select_from(T).join(C, C.id == T.connection_id).where(*mine, *w)) or 0 for k, w in which.items()}
    bal, (wards, _) = await bulk_balances(db, ctx.tenant_id, [c.id for _, c in rows]), await ward_maps(db, ctx.tenant_id)
    return {**page([{**temporary_dict(t), "consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "isMetered": c.is_metered,
                     "wardNumber": (wards.get(c.ward_id) or {}).get("wardNumber"), "due": float(dues_total(bal[c.id])), "deposit": float(-bal[c.id]["DEPOSIT"])} for t, c in rows],
                   total, skip, limit), "counts": counts}


async def _load(db: AsyncSession, ctx: WaterContext, consumer_no: str) -> Tuple[WaterConnection, WaterTemporary]:
    conn = await load_connection(db, ctx, consumer_no=consumer_no, for_update=True)
    t = await db.get(WaterTemporary, conn.id)
    if t is None:
        raise not_found(f"{conn.consumer_no} is not a temporary connection.")
    if t.state == "ENDED":
        raise bad_request("This temporary connection is already closed.")
    return conn, t


@router.post("/temporary/{consumer_no}/extend")
async def extend(consumer_no: str, payload: ExtendIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("connection.edit")
    conn, t = await _load(db, ctx, consumer_no)
    if payload.valid_to <= t.valid_to:
        raise bad_request(f"The connection already runs to {t.valid_to:%d-%m-%Y}. Choose a later day.")
    await check_dates(db, ctx.tenant_id, t.valid_from, payload.valid_to)
    due = dues_total(await balances(db, ctx.tenant_id, connection_id=conn.id))
    if due > 0:
        raise bad_request(f"₹{due} is owed on this connection. It can be extended once that is paid.")
    old, t.valid_to = t.valid_to, payload.valid_to
    t.extensions, t.updated_by = t.extensions + 1, ctx.username
    timeline(db, ctx, "connection", conn.id, "TEMPORARY_EXTENDED", f"To {t.valid_to:%d-%m-%Y}: {payload.reason}")
    audit(db, ctx, "TEMPORARY_EXTENDED", "connection", conn.id, {"validTo": old}, {"validTo": t.valid_to, "reason": payload.reason})
    await db.commit()
    return {"message": f"The connection now runs to {t.valid_to:%d-%m-%Y}"}


async def _final_use(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, reading: Decimal, cycle: str) -> Decimal:
    """Water used after this period's bill was raised: charged at the tariff's rates, with no second fixed or minimum charge."""
    last = await db.scalar(select(WaterReading.reading_value).where(WaterReading.connection_id == conn.id, WaterReading.cycle == cycle, WaterReading.status == "ACCEPTED",
                                                                    WaterReading.reading_value.is_not(None)).order_by(WaterReading.reading_at.desc()).limit(1))
    if last is None:
        meter = await active_meter(db, conn.id)
        last = await last_accepted_value(db, meter.id, cycle) or meter.initial_reading
    if reading < Decimal(str(last)):
        raise bad_request(f"The final reading {reading} is less than the last one, {last}.")
    used = qty(reading - Decimal(str(last)))
    tariff = await tariff_in_force(db, ctx.tenant_id, conn.category_code, today())
    if used <= 0 or tariff is None:
        return Decimal("0")
    amount = money(compute_slab_charges(used, loads(tariff.slabs_json, []), Decimal("0"))[0])
    if amount > 0:
        await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="DEMAND", component="WATER_CHARGE", bucket="CURRENT", amount=amount, ward_id=conn.ward_id,
                          reference_no=conn.consumer_no, narration=f"{used} kL used after the last bill, to the final reading")
    return amount


async def use_deposit(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, why: str) -> Tuple[Decimal, Decimal]:
    """What is owed is taken from the deposit; what is left is sent for refund approval. Returns (used, to refund)."""
    await db.flush()
    bal = await balances(db, ctx.tenant_id, connection_id=conn.id)
    held = money(max(-bal["DEPOSIT"], Decimal("0")))
    used = Decimal("0.00")
    for bucket in await get_setting(db, ctx.tenant_id, "payment.allocationOrder"):
        take = min(max(bal.get(bucket, Decimal("0")), Decimal("0")), held - used)
        if take > 0:
            for component, b, amount in (("DEPOSIT", "DEPOSIT", take), (bucket_component(bucket), bucket, -take)):
                await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="TRANSFER", component=component, bucket=b, amount=amount, ward_id=conn.ward_id,
                                  narration=f"Deposit used for dues: {why}")
            used += take
    left = money(held - used)
    if left > 0:
        db.add(WaterApproval(tenant_id=ctx.tenant_id, approval_type="REFUND", connection_id=conn.id, ref_no=conn.consumer_no, amount=left, reason=why, requested_by=ctx.username,
                             payload_json=dumps({"refundType": "DEPOSIT", "mode": "PAY", "consumerNo": conn.consumer_no})))
    return money(used), left


@router.post("/temporary/{consumer_no}/close")
async def close(consumer_no: str, payload: CloseIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Final reading, final bill, deposit against dues, the rest for refund, and the supply is closed."""
    ctx.require("connection.edit")
    conn, t = await _load(db, ctx, consumer_no)
    cycle = cycle_for_date(today(), int(await get_setting(db, ctx.tenant_id, "billing.cycleMonths")))
    meter = await active_meter(db, conn.id) if conn.is_metered else None
    if meter is not None and payload.final_reading is None and meter.status == "ACTIVE":
        raise bad_request("Enter the meter's final reading.")
    already = await db.scalar(select(WaterBill.id).where(WaterBill.connection_id == conn.id, WaterBill.cycle == cycle))
    bill_no, final_use = None, Decimal("0")
    if already is None:
        if meter is not None and payload.final_reading is not None:
            got = await ingest_reading(db, ctx, ReadingIn(consumer_no=conn.consumer_no, reading_value=float(payload.final_reading), photo_ref=payload.photo_ref), "OFFICE", conn)
            if got.get("status") == "PENDING_REVIEW":  # the officer closing it has the meter in front of them
                if got.get("flag") == "LOWER_THAN_LAST":
                    raise bad_request("The final reading is less than the last one. Check it.")
                (await db.get(WaterReading, got["readingId"])).status = "ACCEPTED"
                await db.flush()
        result = await bill_now(db, ctx, conn, cycle)
        if result["result"] == "HELD":
            raise bad_request(f"The final bill cannot be raised: {result['reason']}.")
        bill_no = result.get("billNo")
    elif meter is not None and payload.final_reading is not None:
        final_use = await _final_use(db, ctx, conn, payload.final_reading, cycle)
    used, refund = await use_deposit(db, ctx, conn, f"Temporary connection closed: {payload.reason}")
    if meter is not None:
        meter.status, meter.removed_on, meter.final_reading = "REMOVED", today(), payload.final_reading
    record_change(db, ctx, conn, "status", "CLOSED", payload.reason)
    t.state, t.ended_at, t.end_reason, t.final_bill_no, t.updated_by = "ENDED", utcnow(), payload.reason, bill_no, ctx.username
    await db.flush()
    owed = dues_total(await balances(db, ctx.tenant_id, connection_id=conn.id))
    emit_event(db, ctx.tenant_id, "connection.disconnected", conn.id, {"consumerNo": conn.consumer_no, "kind": "TEMPORARY_ENDED"})
    timeline(db, ctx, "connection", conn.id, "TEMPORARY_CLOSED", payload.reason)
    audit(db, ctx, "TEMPORARY_CLOSED", "connection", conn.id, None, {"finalReading": payload.final_reading, "billNo": bill_no, "depositUsed": used, "refund": refund, "owed": owed})
    await notify(db, ctx.tenant_id, recipient=conn.mobile_number, template="TEMPORARY_CLOSED", connection_id=conn.id, ref_no=conn.consumer_no, dedupe_key=f"temp-closed:{conn.id}",
                 message_en=f"GWMC Water: temporary connection {conn.consumer_no} is closed. Rs {used} of the deposit was used for dues; Rs {refund} is sent for refund; Rs {owed} is still to pay.",
                 message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: తాత్కాలిక కనెక్షన్ {conn.consumer_no} మూసివేయబడింది. డిపాజిట్‌లో రూ. {used} బకాయిలకు వాడాం; రూ. {refund} వాపసుకు పంపాం; ఇంకా చెల్లించవలసింది రూ. {owed}.")
    await db.commit()
    return {"message": "Connection closed", "finalBillNo": bill_no, "finalUse": float(final_use), "depositUsed": float(used), "refund": float(refund), "stillOwed": float(owed)}


async def temporary_job(db: AsyncSession, ctx: WaterContext) -> Dict[str, int]:
    """Daily: reminds holders before the end, once for each end date, and tells them and the office when it has come."""
    remind = int((await get_setting(db, ctx.tenant_id, "temporary")).get("remindDays") or 7)
    reminded = ended = 0
    for t, conn in (await db.execute(select(WaterTemporary, WaterConnection).join(WaterConnection, WaterConnection.id == WaterTemporary.connection_id).where(
            WaterTemporary.tenant_id == ctx.tenant_id, WaterTemporary.state == "ACTIVE", WaterTemporary.valid_to <= today() + datetime.timedelta(days=remind)))).all():
        over = t.valid_to < today()
        if over:
            sent = await notify(db, ctx.tenant_id, recipient=conn.mobile_number, template="TEMPORARY_ENDED", connection_id=conn.id, ref_no=conn.consumer_no,
                                dedupe_key=f"temp-end:{conn.id}:{t.valid_to}",
                                message_en=f"GWMC Water: temporary connection {conn.consumer_no} ended on {t.valid_to:%d-%m-%Y}. We will take the final reading and close it.",
                                message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: తాత్కాలిక కనెక్షన్ {conn.consumer_no} గడువు {t.valid_to:%d-%m-%Y}న ముగిసింది. తుది రీడింగ్ తీసుకుని మూసివేస్తాం.")
            ended += bool(sent)
        elif t.reminded_for != t.valid_to:
            t.reminded_for = t.valid_to
            await notify(db, ctx.tenant_id, recipient=conn.mobile_number, template="TEMPORARY_ENDING", connection_id=conn.id, ref_no=conn.consumer_no,
                         dedupe_key=f"temp-remind:{conn.id}:{t.valid_to}",
                         message_en=f"GWMC Water: temporary connection {conn.consumer_no} ends on {t.valid_to:%d-%m-%Y}. Ask the water office before then if you need it longer.",
                         message_te=f"జీడబ్ల్యూఎంసీ నీటి సరఫరా: తాత్కాలిక కనెక్షన్ {conn.consumer_no} గడువు {t.valid_to:%d-%m-%Y}న ముగుస్తుంది. ఇంకా కావాలంటే ముందుగా నీటి కార్యాలయాన్ని సంప్రదించండి.")
            reminded += 1
    return {"reminded": reminded, "ended": ended}


@router.get("/permits/{permit_no:path}")
async def look_up_permit(permit_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Staff check a building permission number while they enter a temporary connection for a site."""
    ctx.require("application.view")
    return {"found": await permit_check(db, ctx.tenant_id, permit_no)}
