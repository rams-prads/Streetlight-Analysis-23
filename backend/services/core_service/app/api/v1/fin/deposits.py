"""
Refundable deposits (FIN-F09). Water security deposits belong to Water and are read from its ledger; earnest money, contractor
security and retention deposits are kept here, each receipt, refund and forfeiture being a voucher someone else approves.
"""
from decimal import Decimal
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinDeposit, FinDepositEntry, FinHeadMap, FinVoucher
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchLedger
from app.db.uch_place_models import UchBooking, UchRoadEvent
from app.db.water_models import WaterConnection, WaterLedger
from app.schemas.fin import DepositEntryIn, DepositIn
from .common import FinContext, audit, fin_context, next_number
from .masters import module_balance_heads
from .vouchers import new_voucher, submit_voucher

router = APIRouter()
ZERO = Decimal("0.00")
KINDS = {"EARNEST": "Earnest money", "SECURITY": "Security deposit", "RETENTION": "Retention money", "OTHER": "Other deposit"}


@router.get("/deposits/water")
async def water_deposits(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Security deposits Water holds, by connection (a negative DEPOSIT balance is money held)."""
    ctx.require("deposits.view")
    held = (select(WaterLedger.connection_id.label("cid"), (-func.sum(WaterLedger.amount)).label("held"))
            .where(WaterLedger.tenant_id == ctx.tenant_id, WaterLedger.bucket == "DEPOSIT", WaterLedger.connection_id.isnot(None))
            .group_by(WaterLedger.connection_id).having(func.sum(WaterLedger.amount) < 0)).subquery()
    stmt = select(WaterConnection, held.c.held).join(held, held.c.cid == WaterConnection.id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterConnection.consumer_no.ilike(like), WaterConnection.consumer_name.ilike(like), WaterConnection.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(WaterConnection.consumer_no), skip, limit)
    everything = await db.scalar(select(func.coalesce(func.sum(held.c.held), 0)))
    return {**page([{"consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "held": float(money(h))}
                    for c, h in rows], total, skip, limit), "totalHeld": float(money(everything or 0))}


@router.get("/deposits/bookings")
async def booking_deposits(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                           ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Refundable deposits User Charges holds for bookings of public places and for road permits (UCH-FR-020)."""
    ctx.require("deposits.view")
    L, B, E = UchLedger, UchBooking, UchRoadEvent
    held = (select(L.ref_type, L.ref_no, (-func.sum(L.amount)).label("held")).where(L.tenant_id == ctx.tenant_id, L.bucket == "DEPOSIT")
            .group_by(L.ref_type, L.ref_no).having(func.sum(L.amount) < 0)).subquery()
    title, who, day = func.coalesce(B.title, E.title), func.coalesce(B.organiser, E.organiser), func.coalesce(B.ends_at, E.ends_at)
    stmt = (select(held.c.ref_type, held.c.ref_no, title, who, day, held.c.held)
            .outerjoin(B, and_(held.c.ref_type == "BOOKING", B.tenant_id == ctx.tenant_id, B.booking_no == held.c.ref_no))
            .outerjoin(E, and_(held.c.ref_type == "EVENT", E.tenant_id == ctx.tenant_id, E.event_no == held.c.ref_no)))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(held.c.ref_no.ilike(like), title.ilike(like), who.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(day, held.c.ref_no), skip, limit)
    everything = await db.scalar(select(func.coalesce(func.sum(held.c.held), 0)))
    return {**page([{"kind": kind, "number": no, "title": t, "organiser": o, "endsAt": at, "held": float(money(h))} for kind, no, t, o, at, h in rows], total, skip, limit),
            "totalHeld": float(money(everything or 0))}


def _used(statuses, column=FinDepositEntry.amount):
    """Refunds and forfeitures whose vouchers are in one of these states, and not reversed."""
    return (select(FinDepositEntry.deposit_id.label("did"), func.sum(column).label("total"))
            .join(FinVoucher, FinVoucher.id == FinDepositEntry.voucher_id)
            .where(FinVoucher.status.in_(statuses), FinVoucher.reversed_by_id.is_(None)).group_by(FinDepositEntry.deposit_id)).subquery()


def _query(ctx: FinContext):
    posted, waiting = _used(("POSTED",)), _used(("DRAFT", "SUBMITTED", "REJECTED"))
    paid_out = func.coalesce(posted.c.total, 0)
    return (select(FinDeposit, FinVoucher, paid_out.label("paid_out"), func.coalesce(waiting.c.total, 0).label("waiting"))
            .join(FinVoucher, FinVoucher.id == FinDeposit.receipt_voucher_id)
            .outerjoin(posted, posted.c.did == FinDeposit.id).outerjoin(waiting, waiting.c.did == FinDeposit.id)
            .where(FinDeposit.tenant_id == ctx.tenant_id)), paid_out


def _dict(d: FinDeposit, receipt: FinVoucher, paid_out, waiting) -> Dict:
    paid_out, waiting = money(paid_out or 0), money(waiting or 0)
    if receipt.status == "DISCARDED" or receipt.reversed_by_id:
        status, held = "CANCELLED", ZERO
    elif receipt.status != "POSTED":
        status, held = "AWAITING", ZERO
    else:
        held = money(d.amount - paid_out)
        status = "HELD" if held > 0 else "CLOSED"
    return {"id": d.id, "depositNo": d.deposit_no, "kind": d.kind, "kindName": KINDS[d.kind], "partyName": d.party_name, "purpose": d.purpose,
            "reference": d.reference, "amount": float(d.amount), "receivedOn": d.received_on, "held": float(held), "paidOut": float(paid_out),
            "waiting": float(waiting), "status": status, "receiptVoucherId": receipt.id, "receiptVoucherNo": receipt.voucher_no or receipt.draft_no}


@router.get("/deposits")
async def list_deposits(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("deposits.view")
    stmt, paid_out = _query(ctx)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinDeposit.deposit_no.ilike(like), FinDeposit.party_name.ilike(like), FinDeposit.purpose.ilike(like),
                              FinDeposit.reference.ilike(like)))
    if kind:
        stmt = stmt.where(FinDeposit.kind == kind)
    live = (FinVoucher.status == "POSTED") & FinVoucher.reversed_by_id.is_(None)
    if status == "HELD":
        stmt = stmt.where(live, FinDeposit.amount > paid_out)
    elif status == "CLOSED":
        stmt = stmt.where(live, FinDeposit.amount <= paid_out)
    elif status == "AWAITING":
        stmt = stmt.where(FinVoucher.status.in_(("DRAFT", "SUBMITTED", "REJECTED")))
    rows, total = await paginate(db, stmt.order_by(FinDeposit.received_on.desc(), FinDeposit.deposit_no.desc()), skip, limit)
    return page([_dict(*row) for row in rows], total, skip, limit)


async def _one(db: AsyncSession, ctx: FinContext, deposit_id: str) -> Dict:
    stmt, _ = _query(ctx)
    row = (await db.execute(stmt.where(FinDeposit.id == deposit_id))).first()
    if row is None:
        raise not_found("This deposit was not found.")
    entries = (await db.execute(select(FinDepositEntry, FinVoucher).join(FinVoucher, FinVoucher.id == FinDepositEntry.voucher_id)
                                .where(FinDepositEntry.deposit_id == deposit_id).order_by(FinDepositEntry.entry_date))).all()
    return {**_dict(*row), "entries": [{"kind": e.kind, "amount": float(e.amount), "date": e.entry_date, "reason": e.reason, "voucherId": v.id,
                                        "voucherNo": v.voucher_no or v.draft_no, "voucherStatus": v.status,
                                        "reversed": bool(v.reversed_by_id)} for e, v in entries]}


@router.get("/deposits/{deposit_id}")
async def get_deposit(deposit_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("deposits.view")
    return await _one(db, ctx, deposit_id)


async def _head(db: AsyncSession, ctx: FinContext, head_id: Optional[str], kinds, message: str) -> FinAccountHead:
    h = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == (head_id or "")))
    if h is None or not h.is_posting or not h.is_active or (kinds and h.kind not in kinds):
        raise bad_request(message)
    return h


def _lines(function_id: str, debit_head: str, credit_head: str, amount):
    line = lambda head, dr, cr: {"account_head_id": head, "function_id": function_id, "ward_id": None, "debit": dr, "credit": cr, "narration": None}  # noqa: E731
    return [line(debit_head, amount, 0), line(credit_head, 0, amount)]


@router.post("/deposits", status_code=201)
async def receive_deposit(payload: DepositIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("deposits.manage")
    money_head = await _head(db, ctx, payload.money_head_id, CASH_KINDS, "Choose the cash or bank account that received the money.")
    liability = await _head(db, ctx, payload.liability_head_id, ("DEPOSIT",), "Choose a deposit account.")
    if await db.scalar(module_balance_heads(ctx.tenant_id).where(FinHeadMap.account_head_id == liability.id).limit(1)):
        raise bad_request(f"{liability.name} is filled by module postings. Choose a deposit account kept in Finance.")
    deposit_no = f"DEP-{await next_number(db, ctx.tenant_id, 'deposit'):06d}"
    voucher = await new_voucher(db, ctx, voucher_type="RECEIPT", fund_id=payload.fund_id, voucher_date=payload.received_on,
                                narration=f"{KINDS[payload.kind]} {deposit_no} from {payload.party_name}: {payload.purpose}",
                                reference=payload.reference, source_module="DEPOSIT", source_key=f"DEPOSIT:{deposit_no}",
                                lines=_lines(payload.function_id, money_head.id, liability.id, money(payload.amount)))
    d = FinDeposit(tenant_id=ctx.tenant_id, deposit_no=deposit_no, kind=payload.kind, party_name=payload.party_name, purpose=payload.purpose,
                   reference=payload.reference, amount=money(payload.amount), received_on=payload.received_on, liability_head_id=liability.id,
                   receipt_voucher_id=voucher.id, created_by=ctx.username)
    db.add(d)
    await submit_voucher(db, ctx, voucher)
    await db.flush()
    audit(db, ctx, "DEPOSIT_RECEIVED", "deposit_held", d.id, None, {"depositNo": deposit_no, "amount": float(d.amount)})
    await db.commit()
    return await _one(db, ctx, d.id)


@router.post("/deposits/{deposit_id}/entries", status_code=201)
async def release_deposit(deposit_id: str, payload: DepositEntryIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Refunds or forfeits part or all of a deposit; it counts once the voucher is approved."""
    ctx.require("deposits.manage")
    d = await db.scalar(select(FinDeposit).where(FinDeposit.tenant_id == ctx.tenant_id, FinDeposit.id == deposit_id).with_for_update())
    if d is None:
        raise not_found("This deposit was not found.")
    state = await _one(db, ctx, d.id)
    available = money(state["held"] - state["waiting"])
    amount = money(payload.amount)
    if state["status"] != "HELD" or amount > available:
        raise bad_request(f"Only ₹{max(available, ZERO)} of this deposit can still be released." if state["status"] == "HELD"
                          else "This deposit is not held at the moment.")
    if payload.entry_date > today() or payload.entry_date < d.received_on:
        raise bad_request("Date it between the day the deposit was received and today.")
    if payload.kind == "REFUND":
        other = await _head(db, ctx, payload.account_head_id, CASH_KINDS, "Choose the cash or bank account the refund is paid from.")
        voucher_type, lines, word = "PAYMENT", _lines(payload.function_id, d.liability_head_id, other.id, amount), "Refund of"
    else:
        other = await _head(db, ctx, payload.account_head_id, None, "Choose the income account the forfeited money goes to.")
        if other.head_type != "INCOME":
            raise bad_request("Forfeited money is income: choose an income account.")
        voucher_type, lines, word = "JOURNAL", _lines(payload.function_id, d.liability_head_id, other.id, amount), "Forfeiture of"
    receipt = await db.scalar(select(FinVoucher).where(FinVoucher.id == d.receipt_voucher_id))
    voucher = await new_voucher(db, ctx, voucher_type=voucher_type, fund_id=receipt.fund_id, voucher_date=payload.entry_date,
                                narration=f"{word} deposit {d.deposit_no} ({d.party_name}): {payload.reason}", reference=d.deposit_no,
                                source_module="DEPOSIT", source_key=f"DEPOSIT:{d.deposit_no}:{await next_number(db, ctx.tenant_id, 'deposit-entry')}",
                                lines=lines)
    db.add(FinDepositEntry(tenant_id=ctx.tenant_id, deposit_id=d.id, kind=payload.kind, amount=amount, entry_date=payload.entry_date,
                           reason=payload.reason, voucher_id=voucher.id, created_by=ctx.username))
    await submit_voucher(db, ctx, voucher)
    audit(db, ctx, f"DEPOSIT_{payload.kind}", "deposit_held", d.id, None, {"amount": float(amount)})
    await db.commit()
    return await _one(db, ctx, d.id)
