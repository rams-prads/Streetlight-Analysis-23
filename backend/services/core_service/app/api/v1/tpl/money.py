"""
Money: what is owed on an application or case, payments at the counter and online, receipts, the day's closing, returned cheques, write-offs and refunds
(SRS TPL-FR-016, 017). The ledger has the shape of User Charges', so Finance posts both the same way (I-10).
"""
import datetime
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, counted, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.tpl_calc import HALF_PAISA, ZERO, document_code, inr, money, split_in_order, split_payment
from app.db.fin_models import money_realised
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplCase
from app.db.tpl_money_models import TplAdjustment, TplDayClose, TplLedger, TplPayOrder, TplReceipt
from app.schemas.tpl import AdjustIn, DayCloseIn, DayVerifyIn, DecideIn, OnlinePayIn, OnlineStartIn, PayIn, ReturnChequeIn

from .cases import COMPONENTS, FLOWS, details, keep, move, ref_of
from .common import Ref, TplContext, audit, balances, get_setting, new_doc_no, note, owed, post, take_off, tell, tpl_context, ward_number, wards_of
from .handoff import after_save

router = APIRouter()
COUNTER, PORTAL, ONLINE = "COUNTER", "PORTAL", "ONLINE"


async def load(db: AsyncSession, tenant_id: str, no: str, lock: bool = False) -> Tuple[Ref, TplCase]:
    """The application or case behind a number, and who is to pay for it."""
    stmt = select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.case_no == (no or "").strip().upper())
    case = await db.scalar(stmt.with_for_update() if lock else stmt)
    if case is None:
        raise not_found(f"{no} was not found.")
    return ref_of(case), case


async def fee_parts(db: AsyncSession, ref: Ref, tenant_id: str) -> List[Tuple[str, Decimal]]:
    """What is still owed in one-time charges, by component, the deposit last."""
    rows = (await db.execute(select(TplLedger.component, func.sum(TplLedger.amount)).where(
        TplLedger.tenant_id == tenant_id, TplLedger.ref_type == ref.type, TplLedger.ref_no == ref.no, TplLedger.bucket == "FEE", TplLedger.component != "REFUND").group_by(TplLedger.component))).all()
    return sorted(((c, money(v)) for c, v in rows if money(v) > 0), key=lambda p: (p[0] == "DEPOSIT", p[0]))


def receipt_dict(r: TplReceipt) -> Dict:
    return {
        "receiptNo": r.receipt_no, "refType": r.ref_type, "refNo": r.ref_no, "amount": r.amount, "paymentMode": r.payment_mode, "channel": r.channel,
        "instrumentNo": r.instrument_no, "instrumentBank": r.instrument_bank, "instrumentDate": r.instrument_date, "gatewayTxnId": r.gateway_txn_id, "payerName": r.payer_name,
        "allocation": loads(r.allocation_json, {}), "status": r.status, "statusReason": r.status_reason, "verificationCode": r.verification_code, "collectedBy": r.collected_by,
        "receiptDate": r.receipt_date, "createdAt": r.created_at,
    }


async def after_paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """What a full payment sets going, by kind."""
    flow, resume = FLOWS[case.kind], details(case).get("resume")
    if resume and case.closed_on is None:  # it had moved on before the cheque came back: it goes on from there
        keep(case, resume=None)
        await move(db, ctx, case, resume["state"])
        case.due_on = datetime.date.fromisoformat(resume["dueOn"]) if resume.get("dueOn") else case.due_on
    elif flow.paid:
        await flow.paid(db, ctx, case)


async def after_unpaid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """A payment that did not stand: what it had set going stops."""
    flow = FLOWS[case.kind]
    if flow.unpaid:
        await flow.unpaid(db, ctx, case)
        return
    known, at = [state for state, *_ in flow.steps], details(case).get("payState") or "PAY"
    if case.closed_on is None and at in known:  # it waits for its fee again
        if case.state != at:
            keep(case, resume={"state": case.state, "dueOn": case.due_on})
        await move(db, ctx, case, at)
    elif flow.reopens and case.closed_on is not None and case.issued_on is not None:
        case.closed_on = case.document_no = case.document_code = case.issued_on = case.valid_until = None
        await move(db, ctx, case, "CHARGES")
        note(db, ctx, "CASE", case.case_no, "The payment did not stand, so the document no longer does", te="చెల్లింపు చెల్లలేదు, కాబట్టి పత్రం ఇక చెల్లదు")


async def hold_deposit(db: AsyncSession, ctx: TplContext, ref: Ref, amount: Any) -> None:
    """The deposit paid with the charge is kept, as money the city owes back."""
    await post(db, ctx, ref, "DEPOSIT_HELD", "DEPOSIT", "DEPOSIT", -money(amount), narration="Refundable deposit held")


async def give_back(db: AsyncSession, ctx: TplContext, ref: Ref, bucket: str, amount: Any, text: str) -> Decimal:
    """Money to be paid back, handed to Finance as a refund payable."""
    amount = money(amount)
    held = -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get(bucket, ZERO)
    if amount > held:
        raise bad_request(f"Only {inr(max(held, ZERO))} is held.")
    await post(db, ctx, ref, "REFUND", "DEPOSIT" if bucket == "DEPOSIT" else "REFUND", bucket, amount, narration=text)
    return amount


async def take_payment(db: AsyncSession, ctx: TplContext, ref: Ref, obj: Any, *, amount: Any, mode: str, channel: str, key: str, instrument: Optional[Dict] = None,
                       txn_id: Optional[str] = None, payer: Optional[str] = None, on: Optional[datetime.date] = None) -> TplReceipt:
    """Records a payment and issues its receipt. The key makes sure the same payment is never recorded twice. Does not commit."""
    existing = await db.scalar(select(TplReceipt).where(TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.idempotency_key == key))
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
    if due <= HALF_PAISA:
        raise bad_request("Nothing is waiting to be paid on this.")
    if amount != due:
        raise bad_request(f"This is paid in full: {inr(due)}.")
    receipt = TplReceipt(tenant_id=ctx.tenant_id, receipt_no=await new_doc_no(db, ctx.tenant_id, "TRC", "receipt"), ref_type=ref.type, ref_no=ref.no, ward_id=ref.ward_id,
                         amount=amount, payment_mode=mode, channel=channel, instrument_no=instrument.get("no"), instrument_bank=instrument.get("bank"), instrument_date=instrument.get("date"),
                         gateway_txn_id=txn_id, idempotency_key=key, payer_name=payer or ref.name, payer_mobile=ref.mobile, collected_by=ctx.username, receipt_date=on or today(),
                         verification_code="PENDING")
    db.add(receipt)
    await db.flush()
    receipt.verification_code = document_code("RECEIPT", receipt.receipt_no, amount)
    shares: Dict[str, Decimal] = {}
    parts = split_payment(amount, bal)
    for bucket, part in parts.items():
        pieces = split_in_order(part, await fee_parts(db, ref, ctx.tenant_id)) if bucket == "FEE" else [({"PENALTY": "PENALTY"}.get(bucket, "ADVANCE"), part)]
        for component, piece in pieces:
            await post(db, ctx, ref, "PAYMENT", component, bucket, -piece, on=on, narration=f"Receipt {receipt.receipt_no}", reference=receipt.receipt_no, mode=mode, receipt_id=receipt.id)
            shares[f"{bucket}:{component}"] = shares.get(f"{bucket}:{component}", ZERO) + piece
    receipt.allocation_json = dumps(shares)
    await db.flush()
    await after_paid(db, ctx, obj)
    note(db, ctx, ref.type, ref.no, f"{inr(amount)} paid, receipt {receipt.receipt_no}", te=f"{inr(amount)} చెల్లించారు, రసీదు {receipt.receipt_no}")
    audit(db, ctx, "PAYMENT_TAKEN", ref.type, ref.no, None, {"receiptNo": receipt.receipt_no, "amount": amount, "mode": mode, "channel": channel})
    await tell(db, ctx.tenant_id, ref.mobile, "RECEIPT", f"Received Rs {amount} for {ref.label}. Receipt {receipt.receipt_no}, code {receipt.verification_code}.",
               f"{ref.no} కోసం రూ. {amount} అందింది. రసీదు {receipt.receipt_no}, కోడ్ {receipt.verification_code}.", ref=(ref.type, ref.no), once=f"receipt:{receipt.receipt_no}")
    return receipt


# ------------------------------------------------------------------------------------------------
# What is owed, and paying it
# ------------------------------------------------------------------------------------------------

def _mask(name: str) -> str:
    return " ".join(w[0] + "•" * min(len(w) - 1, 5) if len(w) > 1 else w for w in name.split())


@router.get("/due/{no}")
async def what_is_due(no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What is to be paid on one number. Anyone may pay for anyone; a citizen sees only enough to know it is the right one."""
    ctx.require("payment.collect", "money.view", "portal.use")
    ref, case = await load(db, ctx.tenant_id, no)
    due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
    public = ctx.is_citizen and case.username != ctx.username
    return {"refNo": ref.no, "kindText": FLOWS[case.kind].label, "kindTextTe": FLOWS[case.kind].label_te, "title": case.title, "titleTe": case.title_te or case.title, "name": _mask(ref.name) if public else ref.name, "due": max(due, ZERO), "parts": [{"component": c, "text": COMPONENTS.get(c, (c, c))[0], "textTe": COMPONENTS.get(c, (c, c))[1], "amount": v} for c, v in await fee_parts(db, ref, ctx.tenant_id)],
            "payable": due > HALF_PAISA}


@router.get("/counter")
async def counter(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Everything waiting to be paid, by number, name, mobile, property or survey number; the one due soonest first."""
    ctx.require("payment.collect")
    C, L = TplCase, TplLedger
    due = select(L.ref_no.label("no"), func.sum(L.amount).label("due")).where(L.tenant_id == ctx.tenant_id, L.bucket != "DEPOSIT").group_by(L.ref_no).having(func.sum(L.amount) > HALF_PAISA).subquery()
    stmt = select(C, due.c.due).join(due, due.c.no == C.case_no).where(C.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(*[x.ilike(like) for x in (C.case_no, C.title, C.person, C.firm, C.mobile, C.upin, C.survey_no, C.document_no)]))
    rows, total = await paginate(db, stmt.order_by(C.due_on.is_(None), C.due_on, C.case_no), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return page([{"refNo": c.case_no, "kindText": FLOWS[c.kind].label, "title": c.title, "name": c.person or c.firm or "", "where": c.address, "due": money(v), "wardNumber": ward_number(wards, c.ward_id), "payBy": c.due_on if c.state == "PAY" else None} for c, v in rows], total, skip, limit)


@router.post("/payments", status_code=201)
async def collect(p: PayIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payment.collect")
    allowed = (await get_setting(db, ctx.tenant_id, "collect"))["counter"]
    if p.mode not in allowed:
        raise bad_request(f"This is not a way to pay here. Take {', '.join(m.capitalize() if m not in ('UPI', 'DD') else m for m in allowed)}.")
    ref, obj = await load(db, ctx.tenant_id, p.ref_no, lock=True)
    if p.mode in ("UPI", "CARD") and not (p.reference or "").strip():
        raise bad_request("Enter the payment's reference number from the customer's phone or the machine.")
    if p.mode in ("UPI", "CARD") and await db.scalar(select(TplReceipt.receipt_no).where(
            TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.instrument_no == p.reference.strip(), TplReceipt.payment_mode == p.mode, TplReceipt.status == "VALID",
            TplReceipt.idempotency_key != f"HAND:{p.idempotency_key}")):
        raise conflict("A receipt was already given for this payment reference.")
    receipt = await take_payment(db, ctx, ref, obj, amount=p.amount, mode=p.mode, channel=COUNTER, key=f"HAND:{p.idempotency_key}", payer=p.payer_name,
                                 instrument={"no": (p.reference or "").strip() or None, "bank": p.bank, "date": p.instrument_date})
    await db.commit()
    await after_save(db, ctx)
    return {**receipt_dict(receipt), "message": f"Receipt {receipt.receipt_no} given for {inr(receipt.amount)}."}


@router.post("/payments/online", status_code=201)
async def start_online(p: OnlineStartIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("portal.use")
    ref, _ = await load(db, ctx.tenant_id, p.ref_no)
    due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
    if due <= HALF_PAISA:
        raise bad_request("Nothing is waiting to be paid on this.")
    amount = money(p.amount)
    if amount != due:
        raise bad_request(f"Pay {inr(due)}.")
    order = TplPayOrder(order_id=await new_doc_no(db, ctx.tenant_id, "TPO", "order"), tenant_id=ctx.tenant_id, ref_type=ref.type, ref_no=ref.no, amount=amount, created_by=ctx.username)
    db.add(order)
    await db.commit()
    return {"orderId": order.order_id, "amount": order.amount, "refNo": ref.no, "gateway": "STAND_IN"}


@router.post("/payments/online/{order_id}/pay")
async def finish_online(order_id: str, p: OnlinePayIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Stands in for the bank's payment page and its answer. Safe to send twice: one order gives one receipt."""
    ctx.require("portal.use")
    order = await db.scalar(select(TplPayOrder).where(TplPayOrder.tenant_id == ctx.tenant_id, TplPayOrder.order_id == order_id, TplPayOrder.created_by == ctx.username).with_for_update())
    if order is None:
        raise not_found("This payment was not found.")
    if order.status == "PAID":
        return {**receipt_dict(await db.get(TplReceipt, order.receipt_id)), "message": "Already paid."}
    if order.status == "FAILED":
        raise bad_request("This payment did not go through. Start again.")
    order.done_at = utcnow()
    if not p.success:
        order.status = "FAILED"
        await db.commit()
        return {"status": "FAILED", "message": "The payment did not go through. Nothing was taken."}
    ref, obj = await load(db, ctx.tenant_id, order.ref_no, lock=True)
    order.gateway_txn_id = f"STUB{uuid.uuid4().hex[:14].upper()}"
    receipt = await take_payment(db, ctx, ref, obj, amount=order.amount, mode=ONLINE, channel=PORTAL, key=f"ORDER:{order.order_id}", txn_id=order.gateway_txn_id)
    order.status, order.receipt_id = "PAID", receipt.id
    await db.commit()
    await after_save(db, ctx)
    return {**receipt_dict(receipt), "message": f"Paid. Receipt {receipt.receipt_no}."}


# ------------------------------------------------------------------------------------------------
# Receipts
# ------------------------------------------------------------------------------------------------

@router.get("/desk")
async def desk(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What a cashier sees before looking anybody up: today's takings by how they were paid and the last receipts given."""
    ctx.require("payment.collect")
    mine = [TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.collected_by == ctx.username]
    modes = (await db.execute(select(TplReceipt.payment_mode, func.count(), func.sum(TplReceipt.amount)).where(*mine, TplReceipt.status == "VALID", TplReceipt.receipt_date == today()).group_by(TplReceipt.payment_mode))).all()
    last = (await db.execute(select(TplReceipt).where(*mine).order_by(TplReceipt.created_at.desc(), TplReceipt.receipt_no.desc()).limit(5))).scalars().all()
    return {"received": money(sum((v for *_, v in modes), ZERO)), "receipts": sum(n for _, n, _ in modes), "modes": sorted(({"mode": m, "count": n, "amount": money(v)} for m, n, v in modes), key=lambda x: -x["amount"]), "last": [receipt_dict(r) for r in last]}


@router.get("/receipts")
async def receipts(search: Optional[str] = Query(None), status: Optional[str] = Query(None), mode: Optional[str] = Query(None),
                   skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("money.view")
    stmt = select(TplReceipt).where(TplReceipt.tenant_id == ctx.tenant_id)
    for column, value in ((TplReceipt.status, status), (TplReceipt.payment_mode, mode)):
        if value:
            stmt = stmt.where(column == value.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(TplReceipt.receipt_no.ilike(like), TplReceipt.ref_no.ilike(like), TplReceipt.payer_name.ilike(like), TplReceipt.instrument_no.ilike(like), TplReceipt.gateway_txn_id.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(TplReceipt.created_at.desc(), TplReceipt.receipt_no.desc()), skip, limit)
    banked = await money_realised(db, ctx.tenant_id, "TPL", [r.id for r, in rows])
    return page([{**receipt_dict(r), "moneyRealisedOn": banked.get(r.id)} for r, in rows], total, skip, limit)


async def _receipt(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplReceipt:
    stmt = select(TplReceipt).where(TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.receipt_no == no)
    r = await db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None:
        raise not_found(f"Receipt {no} was not found.")
    return r


@router.get("/receipts/{no}")
async def one_receipt(no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """A receipt to print. A citizen opens one they paid, or one of something that is theirs."""
    r = await _receipt(db, ctx, no)
    ref, case = await load(db, ctx.tenant_id, r.ref_no)
    if not ctx.can("money.view") and case.username != ctx.username and r.collected_by != ctx.username:
        raise not_found(f"Receipt {no} was not found.")
    shares = [(k.split(":")[-1], v) for k, v in loads(r.allocation_json, {}).items()]
    return {**receipt_dict(r), "parts": [{"text": COMPONENTS.get(c, (c, c))[0], "textTe": COMPONENTS.get(c, (c, c))[1], "amount": v} for c, v in shares], "name": ref.name, "title": case.title, "kindText": FLOWS[case.kind].label, "leftToPay": max(owed(await balances(db, ctx.tenant_id, ref.type, ref.no)), ZERO)}


async def verify_receipt(db: AsyncSession, tenant_id: str, no: str, code: str) -> Optional[Dict[str, Any]]:
    r = await db.scalar(select(TplReceipt).where(TplReceipt.tenant_id == tenant_id, TplReceipt.receipt_no == no))
    if r is None:
        return None
    ok = r.verification_code == code
    return {"genuine": ok, "what": "Receipt", "status": r.status if ok else None, "amount": r.amount if ok else None, "date": r.receipt_date if ok else None}


async def undo_receipt(db: AsyncSession, ctx: TplContext, receipt: TplReceipt, status: str, reason: str) -> Tuple[Ref, Any]:
    """Posts the exact opposite of a receipt's entries and marks it. What the payment had opened is closed again."""
    ref, obj = await load(db, ctx.tenant_id, receipt.ref_no, lock=True)
    if obj.closed_on is not None and status == "CANCELLED":
        raise bad_request("What this paid for is finished, so its receipt cannot be cancelled.")
    for row in (await db.execute(select(TplLedger).where(TplLedger.receipt_id == receipt.id, TplLedger.is_reversal.is_(False)))).scalars().all():
        await post(db, ctx, ref, row.txn_type, row.component, row.bucket, -row.amount, narration=f"{reason} ({receipt.receipt_no})", reference=receipt.receipt_no, mode=row.payment_mode, receipt_id=receipt.id, reversal_of=row)
    held = -(await balances(db, ctx.tenant_id, ref.type, ref.no)).get("DEPOSIT", ZERO)
    if held > 0:  # the deposit was never really received
        await post(db, ctx, ref, "DEPOSIT_HELD", "DEPOSIT", "DEPOSIT", held, narration=f"Deposit not received: {reason}")
    receipt.status, receipt.status_reason = status, reason
    await after_unpaid(db, ctx, obj)
    note(db, ctx, ref.type, ref.no, f"Receipt {receipt.receipt_no} for {inr(receipt.amount)} no longer stands: {reason}", te=f"{inr(receipt.amount)} రసీదు {receipt.receipt_no} ఇక చెల్లదు: {reason}")
    return ref, obj


@router.post("/receipts/{no}/returned")
async def cheque_returned(no: str, p: ReturnChequeIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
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

def _close_dict(d: TplDayClose) -> Dict:
    return {"id": d.id, "collector": d.collector, "closeDate": d.close_date, "receiptCount": d.receipt_count, "systemCash": d.system_cash, "systemNonCash": d.system_non_cash, "declaredCash": d.declared_cash,
            "receivedCash": d.received_cash, "variance": d.variance, "status": d.status, "verifiedBy": d.verified_by, "verifiedAt": d.verified_at, "remark": d.remark, "banked": d.remittance_id is not None}


async def _open_receipts(db: AsyncSession, ctx: TplContext, day: datetime.date) -> List[TplReceipt]:
    return list((await db.execute(select(TplReceipt).where(TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.collected_by == ctx.username, TplReceipt.receipt_date == day,
                                                           TplReceipt.day_close_id.is_(None), TplReceipt.channel != PORTAL))).scalars().all())


def _sums(rows: List[TplReceipt]) -> Tuple[List[TplReceipt], Decimal, Decimal]:
    valid = [r for r in rows if r.status != "CANCELLED"]
    cash = money(sum((r.amount for r in valid if r.payment_mode == "CASH"), ZERO))
    return valid, cash, money(sum((r.amount for r in valid), ZERO)) - cash


@router.get("/day-closes/mine")
async def my_day(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What I have collected and not closed yet, day by day."""
    ctx.require("dayclose.submit")
    days = (await db.execute(select(TplReceipt.receipt_date).where(TplReceipt.tenant_id == ctx.tenant_id, TplReceipt.collected_by == ctx.username, TplReceipt.day_close_id.is_(None),
                                                                   TplReceipt.channel != PORTAL).distinct().order_by(TplReceipt.receipt_date))).scalars().all()
    out = []
    for day in days:
        valid, cash, other = _sums(await _open_receipts(db, ctx, day))
        out.append({"day": day, "receipts": len(valid), "cash": cash, "other": other})
    return out


@router.post("/day-closes", status_code=201)
async def close_day(p: DayCloseIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dayclose.submit")
    if p.close_date > today():
        raise bad_request("A day that has not come cannot be closed.")
    if await db.scalar(select(TplDayClose.id).where(TplDayClose.tenant_id == ctx.tenant_id, TplDayClose.collector == ctx.username, TplDayClose.close_date == p.close_date)):
        raise conflict("You have already closed this day.")
    rows = await _open_receipts(db, ctx, p.close_date)
    if not rows:
        raise bad_request("You gave no receipts on this day.")
    valid, cash, other = _sums(rows)
    d = TplDayClose(tenant_id=ctx.tenant_id, collector=ctx.username, close_date=p.close_date, receipt_count=len(valid), system_cash=cash, system_non_cash=other, declared_cash=money(p.declared_cash), remark=p.remark)
    db.add(d)
    await db.flush()
    for r in rows:
        r.day_close_id = d.id
    audit(db, ctx, "DAY_CLOSED", "day_close", d.id, None, _close_dict(d))
    await db.commit()
    return {**_close_dict(d), "message": f"Day closed: {counted(len(valid), 'receipt')}, {inr(cash)} in cash to hand over."}


@router.get("/day-closes")
async def day_closes(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("dayclose.verify", "dayclose.submit")
    base = select(TplDayClose).where(TplDayClose.tenant_id == ctx.tenant_id)
    if not ctx.can("dayclose.verify"):
        base = base.where(TplDayClose.collector == ctx.username)
    if search and search.strip():
        base = base.where(TplDayClose.collector.ilike(f"%{search.strip()}%"))
    waiting = await db.scalar(select(func.count()).select_from(base.where(TplDayClose.status == "SUBMITTED").subquery()))
    rows, total = await paginate(db, (base.where(TplDayClose.status == status.upper()) if status else base).order_by(TplDayClose.close_date.desc(), TplDayClose.collector), skip, limit)
    return {**page([_close_dict(d) for d, in rows], total, skip, limit), "counts": {"SUBMITTED": waiting}}


@router.post("/day-closes/{close_id}/check")
async def check_day(close_id: str, p: DayVerifyIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("dayclose.verify")
    d = await db.scalar(select(TplDayClose).where(TplDayClose.tenant_id == ctx.tenant_id, TplDayClose.id == close_id).with_for_update())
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


def _adjust_dict(a: TplAdjustment, wards: Dict[str, Ward]) -> Dict:
    return {"adjustmentNo": a.adjustment_no, "kind": a.kind, "kindText": ADJUST_TEXT[a.kind], "refType": a.ref_type, "refNo": a.ref_no, "receiptNo": a.receipt_no, "amount": a.amount,
            "reason": a.reason, "state": a.state, "wardNumber": ward_number(wards, a.ward_id), "askedBy": a.asked_by, "askedAt": a.asked_at, "decidedBy": a.decided_by, "decidedAt": a.decided_at, "decisionNote": a.decision_note}


async def _refundable(db: AsyncSession, tenant_id: str, ref: Ref) -> Decimal:
    bal = await balances(db, tenant_id, ref.type, ref.no)
    return max(-bal.get("ADVANCE", ZERO), ZERO)


@router.post("/adjustments", status_code=201)
async def ask_adjustment(p: AdjustIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("adjust.ask")
    ref_no, amount = p.ref_no, money(p.amount or 0)
    if p.kind == "CANCEL":
        r = await _receipt(db, ctx, p.receipt_no or "")
        if r.status != "VALID":
            raise bad_request("This receipt no longer stands.")
        ref_no, amount = r.ref_no, r.amount
    ref, _ = await load(db, ctx.tenant_id, ref_no or "")
    if p.kind == "WRITE_OFF":
        due = owed(await balances(db, ctx.tenant_id, ref.type, ref.no))
        if not 0 < amount <= due:
            raise bad_request(f"{inr(max(due, ZERO))} is owed. Write off that much or less.")
    elif p.kind == "REFUND":
        held = await _refundable(db, ctx.tenant_id, ref)
        if not 0 < amount <= held:
            raise bad_request(f"{inr(held)} has been paid too much. Give back that much or less.")
    if await db.scalar(select(TplAdjustment.id).where(TplAdjustment.tenant_id == ctx.tenant_id, TplAdjustment.kind == p.kind, TplAdjustment.ref_type == ref.type, TplAdjustment.ref_no == ref.no, TplAdjustment.state == "ASKED")):
        raise conflict("The same is already waiting for approval.")
    a = TplAdjustment(tenant_id=ctx.tenant_id, adjustment_no=await new_doc_no(db, ctx.tenant_id, "TAD", "adjustment"), kind=p.kind, ref_type=ref.type, ref_no=ref.no, ward_id=ref.ward_id,
                      receipt_no=p.receipt_no if p.kind == "CANCEL" else None, amount=amount, reason=p.reason, asked_by=ctx.username)
    db.add(a)
    note(db, ctx, ref.type, ref.no, f"{ADJUST_TEXT[p.kind]} of {inr(amount)} asked: {p.reason}", public=False)
    audit(db, ctx, "ADJUSTMENT_ASKED", "adjustment", a.adjustment_no, None, {"kind": p.kind, "ref": ref.no, "amount": amount, "reason": p.reason})
    await db.commit()
    return {"adjustmentNo": a.adjustment_no, "message": f"{ADJUST_TEXT[p.kind]} sent to the Commissioner."}


@router.get("/adjustments")
async def adjustments(state: Optional[str] = Query(None), kind: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("adjust.ask", "adjust.approve")
    base = select(TplAdjustment).where(TplAdjustment.tenant_id == ctx.tenant_id)
    if kind:
        base = base.where(TplAdjustment.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(TplAdjustment.adjustment_no.ilike(like), TplAdjustment.ref_no.ilike(like), TplAdjustment.receipt_no.ilike(like), TplAdjustment.reason.ilike(like)))
    counts = dict((await db.execute(select(TplAdjustment.state, func.count()).where(TplAdjustment.id.in_(base.with_only_columns(TplAdjustment.id))).group_by(TplAdjustment.state))).all())
    rows, total = await paginate(db, (base.where(TplAdjustment.state == state.upper()) if state else base).order_by(TplAdjustment.asked_at.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([_adjust_dict(a, wards) for a, in rows], total, skip, limit), "counts": counts}


@router.post("/adjustments/{no}/decide")
async def decide_adjustment(no: str, p: DecideIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("adjust.approve")
    a = await db.scalar(select(TplAdjustment).where(TplAdjustment.tenant_id == ctx.tenant_id, TplAdjustment.adjustment_no == no).with_for_update())
    if a is None:
        raise not_found("This request was not found.")
    if a.state != "ASKED":
        raise bad_request("This is already decided.")
    if a.asked_by == ctx.username:
        raise bad_request("Somebody else has to approve what you asked for.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    ref, case = await load(db, ctx.tenant_id, a.ref_no, lock=True)
    if p.approve:
        if a.kind == "WRITE_OFF":
            if a.amount > owed(await balances(db, ctx.tenant_id, ref.type, ref.no)):
                raise bad_request("Less than this is owed now. Refuse it and ask again.")
            await take_off(db, ctx, ref, a.amount, "WRITE_OFF", "WRITE_OFF", f"Written off, {a.adjustment_no}")
            if owed(await balances(db, ctx.tenant_id, ref.type, ref.no)) <= HALF_PAISA:
                await after_paid(db, ctx, case)  # nothing is left to pay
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
