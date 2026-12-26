"""
Money: what is owed on anything with a number, payments at the counter, at the door and online, receipts, the day's closing, returned
cheques, write-offs and refunds (SRS UCH-FR-006, 008, 014, 018).
"""
import datetime
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant
from app.core.module_kit import bad_request, conflict, counted, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.uch_calc import ZERO, document_code, money, split_in_order, split_payment, inr
from app.db.fin_models import money_realised
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchAdjustment, UchDayClose, UchFine, UchLedger, UchPayOrder, UchPickup, UchReceipt, UchUser
from app.db.uch_place_models import UchBooking, UchParkAction, UchParkLeaseMonth, UchParkPass, UchParkPlace, UchParkTicket, UchRoadEvent
from app.schemas.uch import AdjustIn, DayCloseIn, DayVerifyIn, DecideIn, OnlinePayIn, OnlineStartIn, PayIn, ReturnChequeIn
from .common import (
    Ref, UchContext, audit, balances, get_setting, new_doc_no, note, owed, owed_by, post, tell, uch_context, user_ref, ward_number, wards_of,
)

router = APIRouter()

# ref type -> (table, number column, what it is called, the state it waits for payment in)
KINDS: Dict[str, Tuple[Any, Any, str, Optional[str]]] = {
    "USER": (UchUser, UchUser.user_no, "Account", None),
    "FINE": (UchFine, UchFine.fine_no, "Fine", "DUE"),
    "PICKUP": (UchPickup, UchPickup.pickup_no, "Pickup", "ASKED"),
    "BOOKING": (UchBooking, UchBooking.booking_no, "Booking", "CONFIRMED"),
    "TICKET": (UchParkTicket, UchParkTicket.ticket_no, "Parking ticket", "IN"),
    "PASS": (UchParkPass, UchParkPass.pass_no, "Parking pass", "TO_PAY"),
    "ACTION": (UchParkAction, UchParkAction.action_no, "Parking fine", "DUE"),
    "LEASE": (UchParkLeaseMonth, UchParkLeaseMonth.lease_bill_no, "Parking lease", None),
    "EVENT": (UchRoadEvent, UchRoadEvent.event_no, "Road permit", "AGREED"),
}
# damage found after a booking or permit is over, more than its deposit, is paid on the same number
OVER = ("BOOKING", "EVENT")
ONLINE = "ONLINE"
FIELD_CHANNEL, COUNTER, PORTAL = "FIELD", "COUNTER", "PORTAL"


def waits_for_money(ref_type: str, obj: Any) -> bool:
    wait = KINDS[ref_type][3]
    return wait is None or obj.state == wait or (ref_type in OVER and obj.state == "CLOSED")


async def load(db: AsyncSession, tenant_id: str, ref_type: str, no: str, lock: bool = False) -> Tuple[Ref, Any]:
    """The record behind a number, and who is to pay for it."""
    kind = KINDS.get((ref_type or "").upper())
    if kind is None:
        raise bad_request("This kind of payment is not known.")
    table, column, label, _ = kind
    stmt = select(table).where(table.tenant_id == tenant_id, column == (no or "").strip().upper())
    obj = await db.scalar(stmt.with_for_update() if lock else stmt)
    if obj is None:
        raise not_found(f"{label} {no} was not found.")
    if ref_type == "USER":
        return user_ref(obj), obj
    number = getattr(obj, column.key)
    name, mobile = getattr(obj, "name", None), getattr(obj, "mobile", None)
    if ref_type in ("BOOKING", "EVENT"):
        name = obj.organiser
    elif ref_type == "PASS":
        name = obj.holder
    elif ref_type in ("TICKET", "ACTION"):
        name = obj.vehicle_no
    elif ref_type == "LEASE":
        place = await db.get(UchParkPlace, obj.place_id)
        name, mobile = place.contractor or place.name, place.contractor_mobile
    return Ref(ref_type, number, obj.ward_id, getattr(obj, "user_id", None), name or "", mobile, f"{label.lower()} {number}"), obj


async def fee_parts(db: AsyncSession, ref: Ref, tenant_id: str) -> List[Tuple[str, Decimal]]:
    """What is still owed in one-time charges, by component, the deposit last."""
    rows = (await db.execute(select(UchLedger.component, func.sum(UchLedger.amount)).where(
        UchLedger.tenant_id == tenant_id, UchLedger.ref_type == ref.type, UchLedger.ref_no == ref.no, UchLedger.bucket == "FEE", UchLedger.component != "REFUND").group_by(UchLedger.component))).all()
    return sorted(((c, money(v)) for c, v in rows if money(v) > 0), key=lambda p: (p[0] == "DEPOSIT", p[0]))


def receipt_dict(r: UchReceipt) -> Dict:
    return {
        "receiptNo": r.receipt_no, "refType": r.ref_type, "refNo": r.ref_no, "kindText": KINDS[r.ref_type][2], "amount": r.amount, "paymentMode": r.payment_mode, "channel": r.channel,
        "instrumentNo": r.instrument_no, "instrumentBank": r.instrument_bank, "instrumentDate": r.instrument_date, "gatewayTxnId": r.gateway_txn_id, "payerName": r.payer_name,
        "allocation": loads(r.allocation_json, {}), "status": r.status, "statusReason": r.status_reason, "verificationCode": r.verification_code, "collectedBy": r.collected_by,
        "receiptDate": r.receipt_date, "createdAt": r.created_at,
    }


async def after_paid(db: AsyncSession, ctx: UchContext, ref: Ref, obj: Any, receipt: UchReceipt) -> None:
    """What a full payment sets going, by kind."""
    if ref.type == "FINE":
        obj.state = "PAID"
    elif ref.type == "PICKUP":
        obj.state = "READY"
    elif ref.type == "ACTION":
        obj.state = "PAID"
    elif ref.type == "PASS":
        obj.state = "ACTIVE"
    elif ref.type in OVER and obj.state == "CLOSED":
        return
    elif ref.type == "BOOKING":
        from .spaces import booking_paid
        await booking_paid(db, ctx, ref, obj)
    elif ref.type == "EVENT":
        from .roads import event_paid
        await event_paid(db, ctx, ref, obj)


async def after_unpaid(db: AsyncSession, ctx: UchContext, ref: Ref, obj: Any) -> None:
    """A payment that did not stand: what it had set going stops."""
    back = {"FINE": ("PAID", "DUE"), "PICKUP": ("READY", "ASKED"), "ACTION": ("PAID", "DUE"), "PASS": ("ACTIVE", "TO_PAY"), "BOOKING": ("BOOKED", "CONFIRMED"), "EVENT": ("PERMITTED", "AGREED")}.get(ref.type)
    if back and obj.state == back[0]:
        obj.state = back[1]


async def hold_deposit(db: AsyncSession, ctx: UchContext, ref: Ref, amount: Any) -> None:
    """The deposit paid with the charge is kept, as money the city owes back."""
    await post(db, ctx, ref, "DEPOSIT_HELD", "DEPOSIT", "DEPOSIT", -money(amount), narration="Refundable deposit held")


async def give_back(db: AsyncSession, ctx: UchContext, ref: Ref, bucket: str, amount: Any, text: str) -> Decimal:
    """Money to be paid back, handed to Finance as a refund payable."""
    amount = money(amount)
    held = -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get(bucket, ZERO)
    if amount > held:
        raise bad_request(f"Only {inr(max(held, ZERO))} is held.")
    await post(db, ctx, ref, "REFUND", "DEPOSIT" if bucket == "DEPOSIT" else "REFUND", bucket, amount, narration=text)
    return amount


async def take_payment(db: AsyncSession, ctx: UchContext, ref: Ref, obj: Any, *, amount: Any, mode: str, channel: str, key: str, instrument: Optional[Dict] = None,
                       txn_id: Optional[str] = None, payer: Optional[str] = None, on: Optional[datetime.date] = None) -> UchReceipt:
    """Records a payment and issues its receipt. The key makes sure the same payment is never recorded twice. Does not commit."""
    existing = await db.scalar(select(UchReceipt).where(UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.idempotency_key == key))
    if existing:
        if (existing.ref_type, existing.ref_no, existing.amount) != (ref.type, ref.no, money(amount)):
            raise conflict("This payment request was already used for something else. Start again.")
        return existing
    amount, instrument = money(amount), instrument or {}
    if amount <= 0:
        raise bad_request("The amount must be more than zero.")
    if mode in ("CHEQUE", "DD") and not all(instrument.get(k) for k in ("no", "bank", "date")):
        raise bad_request("Give the cheque or draft's number, bank and date.")
    bal = await balances(db, ctx.tenant_id, ref.type, ref.no)
    due = owed(bal)
    if ref.type != "USER" and ref.type != "LEASE":
        if due <= 0 or not waits_for_money(ref.type, obj):
            raise bad_request("Nothing is waiting to be paid on this.")
        if amount != due:
            raise bad_request(f"This is paid in full: {inr(due)}.")
    elif ref.type == "LEASE" and amount > due:
        raise bad_request(f"Only {inr(max(due, ZERO))} is due.")
    receipt = UchReceipt(tenant_id=ctx.tenant_id, receipt_no=await new_doc_no(db, ctx.tenant_id, "URC", "receipt"), ref_type=ref.type, ref_no=ref.no, user_id=ref.user_id, ward_id=ref.ward_id,
                         amount=amount, payment_mode=mode, channel=channel, instrument_no=instrument.get("no"), instrument_bank=instrument.get("bank"), instrument_date=instrument.get("date"),
                         gateway_txn_id=txn_id, idempotency_key=key, payer_name=payer or ref.name, payer_mobile=ref.mobile, collected_by=ctx.username, receipt_date=on or today(),
                         verification_code="PENDING")
    db.add(receipt)
    await db.flush()
    receipt.verification_code = document_code("RECEIPT", receipt.receipt_no, amount)
    main = "WASTE_CHARGE"
    if ref.type == "USER" and obj.source == "VENDOR":
        main = "VENDING_FEE"
    shares: Dict[str, Decimal] = {}
    parts = split_payment(amount, bal)
    for bucket, part in parts.items():
        pieces = split_in_order(part, await fee_parts(db, ref, ctx.tenant_id)) if bucket == "FEE" else [({"PENALTY": "LATE_FEE", "ADVANCE": "ADVANCE"}.get(bucket, main), part)]
        for component, piece in pieces:
            await post(db, ctx, ref, "PAYMENT", component, bucket, -piece, on=on, narration=f"Receipt {receipt.receipt_no}", reference=receipt.receipt_no, mode=mode, receipt_id=receipt.id)
            shares[f"{bucket}:{component}"] = shares.get(f"{bucket}:{component}", ZERO) + piece
    receipt.allocation_json = dumps(shares)
    await db.flush()
    if ref.type != "USER":
        await after_paid(db, ctx, ref, obj, receipt)
    note(db, ctx, ref.type, ref.no, f"{inr(amount)} paid, receipt {receipt.receipt_no}")
    audit(db, ctx, "PAYMENT_TAKEN", ref.type, ref.no, None, {"receiptNo": receipt.receipt_no, "amount": amount, "mode": mode, "channel": channel})
    await tell(db, ctx.tenant_id, ref.mobile, "RECEIPT", f"Received Rs {amount} for {ref.label}. Receipt {receipt.receipt_no}, code {receipt.verification_code}.",
               f"{ref.no} కోసం రూ. {amount} అందింది. రసీదు {receipt.receipt_no}, కోడ్ {receipt.verification_code}.", ref=(ref.type, ref.no), once=f"receipt:{receipt.receipt_no}")
    return receipt


# ------------------------------------------------------------------------------------------------
# What is owed, and paying it
# ------------------------------------------------------------------------------------------------

def _mask(name: str) -> str:
    return " ".join(w[0] + "•" * min(len(w) - 1, 5) if len(w) > 1 else w for w in name.split())


@router.get("/due/{ref_type}/{no}")
async def what_is_due(ref_type: str, no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What is to be paid on one number. Anyone may pay for anyone; a citizen sees only enough to know it is the right one."""
    ctx.require("payment.collect", "payment.field", "bills.view", "portal.use", "parking.contract")
    ref, obj = await load(db, ctx.tenant_id, ref_type.upper(), no)
    bal = await balances(db, ctx.tenant_id, ref.type, ref.no)
    due = owed(bal)
    public = ctx.is_citizen or ctx.can("parking.contract")
    if public:
        from .citizen import is_mine
        public = not await is_mine(db, ctx, ref.type, ref.no)
    return {"refType": ref.type, "refNo": ref.no, "kindText": KINDS[ref.type][2], "name": _mask(ref.name) if public else ref.name, "due": max(due, ZERO), "advance": max(-due, ZERO),
            "buckets": {b: v for b, v in bal.items() if v and not public}, "parts": [{"component": c, "amount": v} for c, v in await fee_parts(db, ref, ctx.tenant_id)],
            "partAllowed": ref.type in ("USER", "LEASE"), "payable": due > 0 and waits_for_money(ref.type, obj)}


@router.get("/counter")
async def counter(search: str = Query(..., min_length=3), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=50), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Everything that can be paid for a number, name, mobile, property, licence or vehicle."""
    ctx.require("payment.collect", "payment.field")
    like, wards, out = f"%{search.strip()}%", await wards_of(db, ctx.tenant_id), []
    for ref_type, (table, column, label, waits) in KINDS.items():
        if ref_type == "TICKET":
            continue
        texts = [column] + [getattr(table, c) for c in ("name", "organiser", "holder", "mobile", "vehicle_no", "upin", "licence_no", "title") if hasattr(table, c)]
        stmt = select(table).where(table.tenant_id == ctx.tenant_id, or_(*[t.ilike(like) for t in texts]), ctx.in_scope(table.ward_id))
        if waits:
            stmt = stmt.where(table.state.in_([waits, "CLOSED"] if ref_type in OVER else [waits]))
        rows = (await db.execute(stmt.order_by(column).limit(100))).scalars().all()
        due = await owed_by(db, ctx.tenant_id, ref_type, [getattr(r, column.key) for r in rows])
        for r in rows:
            no = getattr(r, column.key)
            if ref_type != "USER" and due.get(no, ZERO) <= 0:
                continue
            name = next((getattr(r, c) for c in ("name", "organiser", "holder", "vehicle_no") if getattr(r, c, None)), "")
            out.append({"refType": ref_type, "refNo": no, "kindText": label, "name": name, "where": getattr(r, "address", None) or getattr(r, "place", None), "due": due.get(no, ZERO), "wardNumber": ward_number(wards, r.ward_id),
                        "partAllowed": ref_type in ("USER", "LEASE")})
    out.sort(key=lambda x: (x["due"] <= 0, x["name"]))
    return page(out[skip:skip + limit], len(out), skip, limit)


@router.post("/payments", status_code=201)
async def collect(p: PayIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """At a counter, or at the door and in the street by field staff."""
    ctx.require("payment.collect", "payment.field")
    field = not ctx.can("payment.collect")
    modes = await get_setting(db, ctx.tenant_id, "collect")
    allowed = modes["door"] + (["FASTAG"] if p.ref_type in ("TICKET", "PASS", "ACTION") else []) if field else modes["counter"]
    if p.mode not in allowed:
        raise bad_request(f"This is not a way to pay here. Take {', '.join(m.capitalize() if m not in ('UPI', 'DD') else m for m in allowed)}.")
    ref, obj = await load(db, ctx.tenant_id, p.ref_type, p.ref_no, lock=True)
    ctx.ensure_scope(ref.ward_id)
    if p.mode in ("UPI", "CARD", "FASTAG") and not (p.reference or "").strip():
        raise bad_request("Enter the payment's reference number from the customer's phone or the machine.")
    if p.mode in ("UPI", "CARD", "FASTAG") and await db.scalar(select(UchReceipt.receipt_no).where(
            UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.instrument_no == p.reference.strip(), UchReceipt.payment_mode == p.mode, UchReceipt.status == "VALID",
            UchReceipt.idempotency_key != f"HAND:{p.idempotency_key}")):
        raise conflict("A receipt was already given for this payment reference.")
    receipt = await take_payment(db, ctx, ref, obj, amount=p.amount, mode=p.mode, channel=FIELD_CHANNEL if field else COUNTER, key=f"HAND:{p.idempotency_key}", payer=p.payer_name,
                                 instrument={"no": (p.reference or "").strip() or None, "bank": p.bank, "date": p.instrument_date})
    await db.commit()
    return {**receipt_dict(receipt), "message": f"Receipt {receipt.receipt_no} given for {inr(receipt.amount)}."}


@router.post("/payments/online", status_code=201)
async def start_online(p: OnlineStartIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("portal.use", "parking.contract")
    ref, obj = await load(db, ctx.tenant_id, p.ref_type, p.ref_no)
    due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
    if due <= 0 or not waits_for_money(ref.type, obj):
        raise bad_request("Nothing is waiting to be paid on this.")
    amount = money(p.amount)
    if amount <= 0 or amount > due or (amount != due and ref.type not in ("USER", "LEASE")):
        raise bad_request(f"Pay {inr(due)}." if ref.type not in ("USER", "LEASE") else f"Pay any amount up to {inr(due)}.")
    order = UchPayOrder(order_id=await new_doc_no(db, ctx.tenant_id, "UPO", "order"), tenant_id=ctx.tenant_id, ref_type=ref.type, ref_no=ref.no, amount=amount, created_by=ctx.username)
    db.add(order)
    await db.commit()
    return {"orderId": order.order_id, "amount": order.amount, "refNo": ref.no, "gateway": "STAND_IN"}


@router.post("/payments/online/{order_id}/pay")
async def finish_online(order_id: str, p: OnlinePayIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """Stands in for the bank's payment page and its answer. Safe to send twice: one order gives one receipt."""
    ctx.require("portal.use", "parking.contract")
    order = await db.scalar(select(UchPayOrder).where(UchPayOrder.tenant_id == ctx.tenant_id, UchPayOrder.order_id == order_id, UchPayOrder.created_by == ctx.username).with_for_update())
    if order is None:
        raise not_found("This payment was not found.")
    if order.status == "PAID":
        return {**receipt_dict(await db.get(UchReceipt, order.receipt_id)), "message": "Already paid."}
    if order.status == "FAILED":
        raise bad_request("This payment did not go through. Start again.")
    order.done_at = utcnow()
    if not p.success:
        order.status = "FAILED"
        await db.commit()
        return {"status": "FAILED", "message": "The payment did not go through. Nothing was taken."}
    ref, obj = await load(db, ctx.tenant_id, order.ref_type, order.ref_no, lock=True)
    order.gateway_txn_id = f"STUB{uuid.uuid4().hex[:14].upper()}"
    receipt = await take_payment(db, ctx, ref, obj, amount=order.amount, mode=ONLINE, channel=PORTAL, key=f"ORDER:{order.order_id}", txn_id=order.gateway_txn_id)
    order.status, order.receipt_id = "PAID", receipt.id
    await db.commit()
    return {**receipt_dict(receipt), "message": f"Paid. Receipt {receipt.receipt_no}."}


# ------------------------------------------------------------------------------------------------
# Receipts
# ------------------------------------------------------------------------------------------------

@router.get("/desk")
async def desk(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What a collector sees before looking anybody up: today's takings by how they were paid, the last receipts given, and who in their wards has owed longest."""
    ctx.require("payment.collect", "payment.field")
    from .recovery import _overdue
    from .rates import categories
    from .users import user_dict
    t, mine = ctx.tenant_id, [UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.collected_by == ctx.username]
    modes = (await db.execute(select(UchReceipt.payment_mode, func.count(), func.sum(UchReceipt.amount)).where(*mine, UchReceipt.status == "VALID", UchReceipt.receipt_date == today()).group_by(UchReceipt.payment_mode))).all()
    last = (await db.execute(select(UchReceipt).where(*mine).order_by(UchReceipt.created_at.desc(), UchReceipt.receipt_no.desc()).limit(5))).scalars().all()
    late = await _overdue(db, ctx) if ctx.can("bills.view") else []
    names, wards = await categories(db, t), await wards_of(db, t)
    return {"received": money(sum((v for *_, v in modes), ZERO)), "receipts": sum(n for _, n, _ in modes), "modes": sorted(({"mode": m, "count": n, "amount": money(v)} for m, n, v in modes), key=lambda x: -x["amount"]),
            "last": [receipt_dict(r) for r in last], "lateCount": len(late), "late": [{**user_dict(x["user"], names, wards, x["owed"]), "since": x["since"], "daysLate": x["days"]} for x in late[:6]]}


@router.get("/receipts")
async def receipts(search: Optional[str] = Query(None), status: Optional[str] = Query(None), mode: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                   skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("money.view", "payment.field")
    stmt = select(UchReceipt).where(UchReceipt.tenant_id == ctx.tenant_id)
    if not ctx.can("money.view"):
        stmt = stmt.where(UchReceipt.collected_by == ctx.username)
    for column, value in ((UchReceipt.status, status), (UchReceipt.payment_mode, mode), (UchReceipt.ref_type, kind)):
        if value:
            stmt = stmt.where(column == value.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(UchReceipt.receipt_no.ilike(like), UchReceipt.ref_no.ilike(like), UchReceipt.payer_name.ilike(like), UchReceipt.instrument_no.ilike(like), UchReceipt.gateway_txn_id.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(UchReceipt.created_at.desc(), UchReceipt.receipt_no.desc()), skip, limit)
    banked = await money_realised(db, ctx.tenant_id, "UCH", [r.id for r, in rows])
    return page([{**receipt_dict(r), "moneyRealisedOn": banked.get(r.id)} for r, in rows], total, skip, limit)


async def _receipt(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> UchReceipt:
    stmt = select(UchReceipt).where(UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.receipt_no == no)
    r = await db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None:
        raise not_found(f"Receipt {no} was not found.")
    return r


@router.get("/receipts/{no}")
async def one_receipt(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """A receipt to print. A citizen opens one they paid, or one of something that is theirs."""
    r = await _receipt(db, ctx, no)
    if not ctx.can("money.view") and r.collected_by != ctx.username:
        ctx.require("portal.use")
        from .citizen import is_mine
        if not await is_mine(db, ctx, r.ref_type, r.ref_no):
            raise not_found(f"Receipt {no} was not found.")
    ref, _ = await load(db, ctx.tenant_id, r.ref_type, r.ref_no)
    return {**receipt_dict(r), "name": ref.name, "leftToPay": max(owed(await balances(db, ctx.tenant_id, ref.type, ref.no)), ZERO)}


@router.get("/public/verify")
async def verify(no: str = Query(...), code: str = Query(...), tenant_id: str = Depends(get_current_tenant), db: AsyncSession = Depends(get_read_db)):
    """Anyone holding a receipt or permit can check that it is genuine."""
    code = code.strip().upper()
    r = await db.scalar(select(UchReceipt).where(UchReceipt.tenant_id == tenant_id, UchReceipt.receipt_no == no.strip().upper()))
    if r is not None:
        ok = r.verification_code == code
        return {"genuine": ok, "what": "Receipt", "status": r.status if ok else None, "amount": r.amount if ok else None, "date": r.receipt_date if ok else None}
    e = await db.scalar(select(UchRoadEvent).where(UchRoadEvent.tenant_id == tenant_id, UchRoadEvent.event_no == no.strip().upper()))
    if e is not None and e.state in ("PERMITTED", "CLOSED", "CANCELLED"):
        ok = document_code("PERMIT", e.event_no, e.fee) == code
        return {"genuine": ok, "what": "Permit", "status": e.state if ok else None, "amount": None, "date": e.starts_at.date() if ok else None}
    return {"genuine": False, "what": None, "status": None, "amount": None, "date": None}


async def undo_receipt(db: AsyncSession, ctx: UchContext, receipt: UchReceipt, status: str, reason: str) -> Tuple[Ref, Any]:
    """Posts the exact opposite of a receipt's entries and marks it. What the payment had opened is closed again."""
    ref, obj = await load(db, ctx.tenant_id, receipt.ref_type, receipt.ref_no, lock=True)
    if getattr(obj, "state", None) in ("CLOSED", "DONE", "RELEASED", "OUT"):
        raise bad_request("The work this paid for is finished. Raise the amount as a recovery case.")
    for row in (await db.execute(select(UchLedger).where(UchLedger.receipt_id == receipt.id, UchLedger.is_reversal.is_(False)))).scalars().all():
        await post(db, ctx, ref, row.txn_type, row.component, row.bucket, -row.amount, narration=f"{reason} ({receipt.receipt_no})", reference=receipt.receipt_no, mode=row.payment_mode, receipt_id=receipt.id, reversal_of=row)
    held = -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get("DEPOSIT", ZERO)
    if held > 0:  # the deposit was never really received
        await post(db, ctx, ref, "DEPOSIT_HELD", "DEPOSIT", "DEPOSIT", held, narration=f"Deposit not received: {reason}")
    receipt.status, receipt.status_reason = status, reason
    await after_unpaid(db, ctx, ref, obj)
    note(db, ctx, ref.type, ref.no, f"Receipt {receipt.receipt_no} for {inr(receipt.amount)} no longer stands: {reason}")
    return ref, obj


@router.post("/receipts/{no}/returned")
async def cheque_returned(no: str, p: ReturnChequeIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """The bank sent a cheque back: the money is owed again, with the charge for it."""
    ctx.require("payment.return")
    r = await _receipt(db, ctx, no, lock=True)
    if r.payment_mode not in ("CHEQUE", "DD") or r.status != "VALID":
        raise bad_request("Only a cheque or draft that still stands can be sent back.")
    ref, _ = await undo_receipt(db, ctx, r, "BOUNCED", f"Cheque returned: {p.reason}")
    charge = money(await get_setting(db, ctx.tenant_id, "chequeReturnCharge"))
    await post(db, ctx, ref, "FEE", "CHEQUE_RETURN", "FEE", charge, narration=f"Charge for the returned cheque of {no}")
    await tell(db, ctx.tenant_id, ref.mobile, "CHEQUE_RETURNED", f"The cheque for receipt {no} was returned by the bank. Rs {r.amount + charge} is to be paid, with a charge of Rs {charge}.",
               f"రసీదు {no} చెక్కును బ్యాంకు తిరిగి పంపింది. రూ. {charge} ఛార్జీతో కలిపి రూ. {r.amount + charge} చెల్లించాలి.", ref=(ref.type, ref.no), once=f"returned:{no}")
    audit(db, ctx, "CHEQUE_RETURNED", "receipt", no, None, {"reason": p.reason, "charge": charge})
    await db.commit()
    return {"message": f"Receipt {no} is undone. {inr(r.amount + charge)} is owed again."}


# ------------------------------------------------------------------------------------------------
# The day's closing
# ------------------------------------------------------------------------------------------------

def _close_dict(d: UchDayClose) -> Dict:
    return {"id": d.id, "collector": d.collector, "closeDate": d.close_date, "receiptCount": d.receipt_count, "systemCash": d.system_cash, "systemNonCash": d.system_non_cash, "declaredCash": d.declared_cash,
            "receivedCash": d.received_cash, "variance": d.variance, "status": d.status, "verifiedBy": d.verified_by, "verifiedAt": d.verified_at, "remark": d.remark, "banked": d.remittance_id is not None}


async def _open_receipts(db: AsyncSession, ctx: UchContext, day: datetime.date) -> List[UchReceipt]:
    return list((await db.execute(select(UchReceipt).where(UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.collected_by == ctx.username, UchReceipt.receipt_date == day,
                                                           UchReceipt.day_close_id.is_(None), UchReceipt.channel != PORTAL))).scalars().all())


def _sums(rows: List[UchReceipt]) -> Tuple[List[UchReceipt], Decimal, Decimal]:
    valid = [r for r in rows if r.status != "CANCELLED"]
    cash = money(sum((r.amount for r in valid if r.payment_mode == "CASH"), ZERO))
    return valid, cash, money(sum((r.amount for r in valid), ZERO)) - cash


@router.get("/day-closes/mine")
async def my_day(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What I have collected and not closed yet, day by day."""
    ctx.require("dayclose.submit")
    days = (await db.execute(select(UchReceipt.receipt_date).where(UchReceipt.tenant_id == ctx.tenant_id, UchReceipt.collected_by == ctx.username, UchReceipt.day_close_id.is_(None),
                                                                   UchReceipt.channel != PORTAL).distinct().order_by(UchReceipt.receipt_date))).scalars().all()
    out = []
    for day in days:
        valid, cash, other = _sums(await _open_receipts(db, ctx, day))
        out.append({"day": day, "receipts": len(valid), "cash": cash, "other": other})
    return out


@router.post("/day-closes", status_code=201)
async def close_day(p: DayCloseIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dayclose.submit")
    if p.close_date > today():
        raise bad_request("A day that has not come cannot be closed.")
    if await db.scalar(select(UchDayClose.id).where(UchDayClose.tenant_id == ctx.tenant_id, UchDayClose.collector == ctx.username, UchDayClose.close_date == p.close_date)):
        raise conflict("You have already closed this day.")
    rows = await _open_receipts(db, ctx, p.close_date)
    if not rows:
        raise bad_request("You gave no receipts on this day.")
    valid, cash, other = _sums(rows)
    d = UchDayClose(tenant_id=ctx.tenant_id, collector=ctx.username, close_date=p.close_date, receipt_count=len(valid), system_cash=cash, system_non_cash=other, declared_cash=money(p.declared_cash), remark=p.remark)
    db.add(d)
    await db.flush()
    for r in rows:
        r.day_close_id = d.id
    audit(db, ctx, "DAY_CLOSED", "day_close", d.id, None, _close_dict(d))
    await db.commit()
    return {**_close_dict(d), "message": f"Day closed: {counted(len(valid), 'receipt')}, {inr(cash)} in cash to hand over."}


@router.get("/day-closes")
async def day_closes(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("dayclose.verify", "dayclose.submit")
    base = select(UchDayClose).where(UchDayClose.tenant_id == ctx.tenant_id)
    if not ctx.can("dayclose.verify"):
        base = base.where(UchDayClose.collector == ctx.username)
    if search and search.strip():
        base = base.where(UchDayClose.collector.ilike(f"%{search.strip()}%"))
    waiting = await db.scalar(select(func.count()).select_from(base.where(UchDayClose.status == "SUBMITTED").subquery()))
    rows, total = await paginate(db, (base.where(UchDayClose.status == status.upper()) if status else base).order_by(UchDayClose.close_date.desc(), UchDayClose.collector), skip, limit)
    return {**page([_close_dict(d) for d, in rows], total, skip, limit), "counts": {"SUBMITTED": waiting}}


@router.post("/day-closes/{close_id}/check")
async def check_day(close_id: str, p: DayVerifyIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dayclose.verify")
    d = await db.scalar(select(UchDayClose).where(UchDayClose.tenant_id == ctx.tenant_id, UchDayClose.id == close_id).with_for_update())
    if d is None:
        raise not_found("This closing was not found.")
    if d.status == "VERIFIED":
        raise bad_request("This closing is already checked.")
    if d.collector == ctx.username:
        raise bad_request("Somebody else has to check your own closing.")
    d.received_cash = money(p.received_cash)
    d.variance = d.received_cash - money(d.system_cash)
    if d.variance and not (p.remark or "").strip():
        raise bad_request(f"The cash is {inr(abs(d.variance))} {'more' if d.variance > 0 else 'less'} than the receipts. Write why.")
    d.status, d.verified_by, d.verified_at, d.remark = "VERIFIED", ctx.username, utcnow(), p.remark or d.remark
    audit(db, ctx, "DAY_CLOSE_CHECKED", "day_close", d.id, None, _close_dict(d))
    await db.commit()
    return {**_close_dict(d), "message": "Closing checked."}


# ------------------------------------------------------------------------------------------------
# Write-offs, refunds and cancelled receipts: one person asks, another approves
# ------------------------------------------------------------------------------------------------

ADJUST_TEXT = {"WRITE_OFF": "Write-off", "REFUND": "Refund", "CANCEL": "Cancel a receipt"}


def _adjust_dict(a: UchAdjustment, wards: Dict[str, Ward]) -> Dict:
    return {"adjustmentNo": a.adjustment_no, "kind": a.kind, "kindText": ADJUST_TEXT[a.kind], "refType": a.ref_type, "refNo": a.ref_no, "refText": KINDS[a.ref_type][2], "receiptNo": a.receipt_no, "amount": a.amount,
            "reason": a.reason, "state": a.state, "wardNumber": ward_number(wards, a.ward_id), "askedBy": a.asked_by, "askedAt": a.asked_at, "decidedBy": a.decided_by, "decidedAt": a.decided_at, "decisionNote": a.decision_note}


async def _refundable(db: AsyncSession, tenant_id: str, ref: Ref) -> Decimal:
    bal = await balances(db, tenant_id, ref.type, ref.no)
    return max(-bal.get("ADVANCE", ZERO), ZERO)


@router.post("/adjustments", status_code=201)
async def ask_adjustment(p: AdjustIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("adjust.ask")
    ref_type, ref_no, amount = p.ref_type, p.ref_no, money(p.amount or 0)
    if p.kind == "CANCEL":
        r = await _receipt(db, ctx, p.receipt_no or "")
        if r.status != "VALID":
            raise bad_request("This receipt no longer stands.")
        ref_type, ref_no, amount = r.ref_type, r.ref_no, r.amount
    ref, _ = await load(db, ctx.tenant_id, ref_type or "", ref_no or "")
    if p.kind == "WRITE_OFF":
        due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
        if not 0 < amount <= due:
            raise bad_request(f"{inr(max(due, ZERO))} is owed. Write off that much or less.")
    elif p.kind == "REFUND":
        held = await _refundable(db, ctx.tenant_id, ref)
        if not 0 < amount <= held:
            raise bad_request(f"{inr(held)} has been paid too much. Give back that much or less.")
    if await db.scalar(select(UchAdjustment.id).where(UchAdjustment.tenant_id == ctx.tenant_id, UchAdjustment.kind == p.kind, UchAdjustment.ref_type == ref.type, UchAdjustment.ref_no == ref.no, UchAdjustment.state == "ASKED")):
        raise conflict("The same is already waiting for approval.")
    a = UchAdjustment(tenant_id=ctx.tenant_id, adjustment_no=await new_doc_no(db, ctx.tenant_id, "UAD", "adjustment"), kind=p.kind, ref_type=ref.type, ref_no=ref.no, user_id=ref.user_id, ward_id=ref.ward_id,
                      receipt_no=p.receipt_no if p.kind == "CANCEL" else None, amount=amount, reason=p.reason, asked_by=ctx.username)
    db.add(a)
    note(db, ctx, ref.type, ref.no, f"{ADJUST_TEXT[p.kind]} of {inr(amount)} asked: {p.reason}", public=False)
    audit(db, ctx, "ADJUSTMENT_ASKED", "adjustment", a.adjustment_no, None, {"kind": p.kind, "ref": ref.no, "amount": amount, "reason": p.reason})
    await db.commit()
    return {"adjustmentNo": a.adjustment_no, "message": f"{ADJUST_TEXT[p.kind]} sent to the Commissioner."}


@router.get("/adjustments")
async def adjustments(state: Optional[str] = Query(None), kind: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("adjust.ask", "adjust.approve")
    base = select(UchAdjustment).where(UchAdjustment.tenant_id == ctx.tenant_id)
    if kind:
        base = base.where(UchAdjustment.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(UchAdjustment.adjustment_no.ilike(like), UchAdjustment.ref_no.ilike(like), UchAdjustment.receipt_no.ilike(like), UchAdjustment.reason.ilike(like)))
    counts = dict((await db.execute(select(UchAdjustment.state, func.count()).where(UchAdjustment.id.in_(base.with_only_columns(UchAdjustment.id))).group_by(UchAdjustment.state))).all())
    rows, total = await paginate(db, (base.where(UchAdjustment.state == state.upper()) if state else base).order_by(UchAdjustment.asked_at.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([_adjust_dict(a, wards) for a, in rows], total, skip, limit), "counts": counts}


@router.post("/adjustments/{no}/decide")
async def decide_adjustment(no: str, p: DecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("adjust.approve")
    a = await db.scalar(select(UchAdjustment).where(UchAdjustment.tenant_id == ctx.tenant_id, UchAdjustment.adjustment_no == no).with_for_update())
    if a is None:
        raise not_found("This request was not found.")
    if a.state != "ASKED":
        raise bad_request("This is already decided.")
    if a.asked_by == ctx.username:
        raise bad_request("Somebody else has to approve what you asked for.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    ref, _ = await load(db, ctx.tenant_id, a.ref_type, a.ref_no, lock=True)
    if p.approve:
        if a.kind == "WRITE_OFF":
            from .common import take_off
            if a.amount > owed(await balances(db, ctx.tenant_id, ref.type, ref.no)):
                raise bad_request("Less than this is owed now. Refuse it and ask again.")
            await take_off(db, ctx, ref, a.amount, "WRITE_OFF", "WRITE_OFF", f"Written off, {a.adjustment_no}")
            await settled_without_payment(db, ctx, ref)
        elif a.kind == "REFUND":
            await give_back(db, ctx, ref, "ADVANCE", a.amount, f"Refund {a.adjustment_no}")
        else:
            r = await _receipt(db, ctx, a.receipt_no, lock=True)
            if r.status != "VALID":
                raise bad_request("This receipt no longer stands.")
            await undo_receipt(db, ctx, r, "CANCELLED", a.reason)
        note(db, ctx, ref.type, ref.no, f"{ADJUST_TEXT[a.kind]} of {inr(a.amount)} approved")
        if a.kind == "REFUND":
            await tell(db, ctx.tenant_id, ref.mobile, "REFUND", f"Rs {a.amount} for {ref.label} will be paid back to you.", f"{ref.no} కోసం రూ. {a.amount} మీకు తిరిగి చెల్లించబడుతుంది.", ref=(ref.type, ref.no), once=f"refund:{no}")
    a.state, a.decided_by, a.decided_at, a.decision_note = "APPROVED" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    audit(db, ctx, f"ADJUSTMENT_{a.state}", "adjustment", no, None, {"amount": a.amount, "note": p.note})
    await db.commit()
    return {"message": f"{ADJUST_TEXT[a.kind]} {'approved' if p.approve else 'refused'}."}


async def settled_without_payment(db: AsyncSession, ctx: UchContext, ref: Ref) -> None:
    """A fine or parking fine whose whole amount was taken off is over."""
    if ref.type in ("FINE", "ACTION") and owed(await balances(db, ctx.tenant_id, ref.type, ref.no)) <= 0:
        _, obj = await load(db, ctx.tenant_id, ref.type, ref.no)
        if obj.state == "DUE":
            obj.state = "REMOVED"
