"""
One-time settlement of old dues (SRS WTR-FR-021): a scheme with dates, a share of the penalty to let off and the order behind it, approved by the
Commissioner. While it runs, anybody who pays everything else they owe in one payment gets the waiver with the same receipt: no request, no form.
If that receipt is later cancelled or the cheque returns, the waiver goes back with it.
"""
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import money
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterApproval, WaterCategory, WaterConnection, WaterReceipt
from app.db.water_service_models import WaterSettlement, WaterSettlementScheme
from app.schemas.water_service import ReasonIn, SettlementIn
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, balances, conflict, dues_total, dumps, load_connection, loads, new_doc_no, not_found, page, paginate, post_ledger, timeline, today,
    water_context,
)

router = APIRouter(route_class=WaterAPIRoute)


async def scheme_today(db: AsyncSession, conn: WaterConnection) -> Optional[WaterSettlementScheme]:
    S = WaterSettlementScheme
    for s in (await db.execute(select(S).where(S.tenant_id == conn.tenant_id, S.state == "APPROVED", S.from_date <= today(), S.to_date >= today())
                               .order_by(S.waive_percent.desc()))).scalars().all():
        wanted = loads(s.categories_json, [])
        if not wanted or conn.category_code in wanted:
            return s
    return None


async def offer(db: AsyncSession, conn: WaterConnection, bal: Optional[Dict[str, Decimal]] = None) -> Optional[Dict[str, Any]]:
    """What this connection saves by paying in full now; None when no scheme is running or there is no penalty to let off."""
    bal = bal or await balances(db, conn.tenant_id, connection_id=conn.id)
    if bal["PENALTY"] <= 0:
        return None
    s = await scheme_today(db, conn)
    if s is None:
        return None
    waive = money(bal["PENALTY"] * Decimal(str(s.waive_percent)) / 100)
    if waive <= 0:
        return None
    return {"schemeId": s.id, "schemeNo": s.scheme_no, "name": s.name, "until": s.to_date, "orderRef": s.order_ref, "due": dues_total(bal), "waive": waive, "pay": money(dues_total(bal) - waive)}


async def settle_with(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, receipt: WaterReceipt, bal: Dict[str, Decimal]) -> Dict[str, Decimal]:
    """Called while a payment is posted: lets the penalty off when this payment covers the rest. Returns the balances left to pay."""
    o = await offer(db, conn, bal)
    if o is None or money(receipt.amount) < o["pay"]:
        return bal
    await post_ledger(db, ctx, tenant_id=ctx.tenant_id, connection_id=conn.id, txn_type="WAIVER", component="SETTLEMENT", bucket="PENALTY", amount=-o["waive"], ward_id=conn.ward_id,
                      reference_no=o["schemeNo"], receipt_id=receipt.id, narration=f"{o['name']} ({o['orderRef']}): penalty let off with receipt {receipt.receipt_no}")
    db.add(WaterSettlement(tenant_id=ctx.tenant_id, scheme_id=o["schemeId"], connection_id=conn.id, receipt_id=receipt.id, waived=o["waive"], paid=receipt.amount))
    timeline(db, ctx, "connection", conn.id, "SETTLED", f"{o['name']}: Rs {o['waive']} let off")
    await db.flush()
    return await balances(db, ctx.tenant_id, connection_id=conn.id)


def _public(o: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return {**{k: (float(v) if isinstance(v, Decimal) else v) for k, v in o.items() if k != "schemeId"}} if o else None


async def offer_dict(db: AsyncSession, conn: WaterConnection) -> Optional[Dict[str, Any]]:
    return _public(await offer(db, conn))


@router.get("/connections/{consumer_no}/settlement")
async def offer_for(consumer_no: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The counter sees at once that a settlement is open for this consumer."""
    ctx.require("connection.view")
    return {"offer": await offer_dict(db, await load_connection(db, ctx, consumer_no=consumer_no))}


@router.get("/settlement-schemes")
async def list_schemes(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("connection.view")
    S, D = WaterSettlementScheme, WaterSettlement
    stmt = select(S).where(S.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.name.ilike(like), S.scheme_no.ilike(like), S.order_ref.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(S.from_date.desc(), S.scheme_no.desc()), skip, limit)
    done = {i: (n, waived, paid) for i, n, waived, paid in (await db.execute(select(D.scheme_id, func.count(), func.sum(D.waived), func.sum(D.paid)).join(
        WaterReceipt, WaterReceipt.id == D.receipt_id).where(D.tenant_id == ctx.tenant_id, WaterReceipt.status == "VALID").group_by(D.scheme_id))).all()}
    items = []
    for (s,) in rows:
        n, waived, paid = done.get(s.id, (0, 0, 0))
        running = s.state == "APPROVED" and s.from_date <= today() <= s.to_date
        text = ("Waiting for the Commissioner" if s.state == "PENDING" else "Not approved" if s.state == "REJECTED" else "Stopped" if s.state == "STOPPED" else
                "Running" if running else "Starts later" if s.from_date > today() else "Ended")
        items.append({"schemeNo": s.scheme_no, "name": s.name, "fromDate": s.from_date, "toDate": s.to_date, "waivePercent": float(s.waive_percent), "categories": loads(s.categories_json, []),
                      "orderRef": s.order_ref, "state": s.state, "stateText": text, "running": running, "settled": n, "waived": float(waived or 0), "paid": float(paid or 0),
                      "createdBy": s.created_by})
    return page(items, total, skip, limit)


@router.post("/settlement-schemes", status_code=201)
async def propose(payload: SettlementIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("settlement.propose")
    if payload.to_date < payload.from_date or payload.to_date < today():
        raise bad_request("The last day must be today or later, and not before the first.")
    if payload.from_date < today():
        raise bad_request("A scheme starts today or later.")
    known = set((await db.execute(select(WaterCategory.code).where(WaterCategory.tenant_id == ctx.tenant_id, WaterCategory.is_active.is_(True)))).scalars().all())
    if set(payload.categories) - known:
        raise bad_request("Choose the categories from the list.")
    S = WaterSettlementScheme
    clash = await db.scalar(select(S.scheme_no).where(S.tenant_id == ctx.tenant_id, S.state.in_(["PENDING", "APPROVED"]), S.from_date <= payload.to_date, S.to_date >= payload.from_date).limit(1))
    if clash:
        raise conflict(f"Scheme {clash} covers some of these days. Two schemes cannot run together.")
    s = S(tenant_id=ctx.tenant_id, scheme_no=await new_doc_no(db, ctx.tenant_id, "WOT", "settlement"), name=payload.name.strip(), from_date=payload.from_date, to_date=payload.to_date,
          waive_percent=payload.waive_percent, categories_json=dumps(payload.categories), order_ref=payload.order_ref.strip(), created_by=ctx.username)
    db.add(s)
    await db.flush()
    db.add(WaterApproval(tenant_id=ctx.tenant_id, approval_type="SETTLEMENT_SCHEME", ref_id=s.id, ref_no=s.scheme_no, reason=payload.reason, requested_by=ctx.username, payload_json=dumps({
        "name": s.name, "fromDate": s.from_date, "toDate": s.to_date, "waivePercent": float(s.waive_percent), "categories": payload.categories, "orderRef": s.order_ref})))
    audit(db, ctx, "SETTLEMENT_PROPOSED", "settlement_scheme", s.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return {"message": "Sent to the Commissioner for approval", "schemeNo": s.scheme_no}


async def decide_scheme(db: AsyncSession, scheme_id: str, approve: bool) -> None:
    s = await db.get(WaterSettlementScheme, scheme_id)
    if approve and s.to_date < today():
        raise bad_request("The scheme's last day has passed. Reject it and propose it again with new dates.")
    s.state = "APPROVED" if approve else "REJECTED"


@router.post("/settlement-schemes/{scheme_no}/stop")
async def stop(scheme_no: str, payload: ReasonIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Ends a scheme early. What was already settled stays settled."""
    ctx.require("tariff.approve")
    s = await db.scalar(select(WaterSettlementScheme).where(WaterSettlementScheme.tenant_id == ctx.tenant_id, WaterSettlementScheme.scheme_no == scheme_no).with_for_update())
    if s is None:
        raise not_found(f"Scheme {scheme_no} not found.")
    if s.state != "APPROVED":
        raise bad_request("Only an approved scheme can be stopped.")
    s.state = "STOPPED"
    audit(db, ctx, "SETTLEMENT_STOPPED", "settlement_scheme", s.id, None, {"reason": payload.reason})
    await db.commit()
    return {"message": "The scheme has stopped"}
