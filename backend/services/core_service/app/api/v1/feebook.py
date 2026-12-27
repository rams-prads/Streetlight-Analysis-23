"""
One fee book for the modules that charge one-time fees on applications: Building Permissions (SRS BPM-FR-009) and Fire NOC (FNC-FR-013). It keeps the
ledger Finance posts from (I-10), gives receipts at the counter and online, closes the cashier's day, and works out refunds. A module hands over its
tables and says what an application owes and what a payment sets going.

Money is always Decimal. A cheque is not taken: work starts the moment a fee is paid, so the money has to be there. An application fee is put in the
books together with its payment, because nobody owes it until they decide to go ahead; a penalty is put in when it is imposed.
"""
import datetime
import secrets
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, counted, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import document_code, inr
from app.db.fin_models import money_realised
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

ZERO = Decimal("0.00")
COUNTER_MODES = ("CASH", "UPI", "CARD")
Line = Tuple[str, Decimal]  # component, amount


@dataclass
class Part:
    """One kind of money: what it is called, the module's own account code, and whether it is a penalty."""
    en: str
    head: str
    penalty: bool = False


@dataclass
class Bill:
    """An application as the counter sees it."""
    no: str
    title: str
    name: str
    mobile: Optional[str]
    owner: Optional[str]
    ward_no: Optional[int]
    lines: List[Line] = field(default_factory=list)  # what is to be paid now

    @property
    def due(self) -> Decimal:
        return money(sum((a for _, a in self.lines), ZERO))


class PayIn(CamelModel):
    ref_no: str = Field(min_length=3, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    mode: Literal["CASH", "UPI", "CARD"]
    reference: Optional[str] = Field(None, max_length=60)
    payer_name: Optional[str] = Field(None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=60)


class CloseIn(CamelModel):
    close_date: datetime.date
    declared_cash: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class CheckIn(CamelModel):
    received_cash: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    remark: Optional[str] = Field(None, max_length=500)


class DecideIn(CamelModel):
    approve: bool
    note: str = Field(min_length=3, max_length=500)


class FeeBook:
    """`find(db, tenant, no, lock)` gives the application's row, `bill(db, row)` what it owes, `paid(db, ctx, row, receipt)` what a payment sets going,
    `waiting(tenant, search)` the select of rows with something to pay, and `owner(row)` who may see its receipts."""

    def __init__(self, code: str, name: str, *, ledger, receipt, day_close, remittance, refund, parts: Dict[str, Part], find: Callable[..., Awaitable[Any]],
                 bill: Callable[..., Awaitable[Bill]], paid: Callable[..., Awaitable[None]], waiting: Callable[[str, Optional[str]], Any],
                 number: Callable[[AsyncSession, str, str], Awaitable[int]], settings: Callable[[AsyncSession, str], Awaitable[Dict[str, Any]]], save: Callable[..., Awaitable[None]]):
        self.code, self.name = code, name
        self.ledger, self.receipt, self.day_close, self.remittance, self.refund = ledger, receipt, day_close, remittance, refund
        self.parts, self.find, self.bill, self.paid, self.waiting, self.number, self.settings, self.save = parts, find, bill, paid, waiting, number, settings, save
        #: what Finance reads (app/api/v1/fin/sources.py)
        self.DEFAULT_SETTINGS = {"integrationLinks": {"I-09": {"name": "Fees to Finance", "enabled": False}},
                                 "accountHeads": {**{k: p.head for k, p in parts.items()}, "REFUND": f"AH-{code}-3403"}}

    # ---- what Finance asks of a module --------------------------------------------------------------------------
    async def get_setting(self, db: AsyncSession, tenant_id: str, key: str) -> Any:
        return (await self.settings(db, tenant_id)).get(key) or self.DEFAULT_SETTINGS[key]

    async def save_setting(self, db: AsyncSession, tenant_id: str, key: str, value: Any) -> None:
        await self.save(db, tenant_id, key, value)

    async def new_doc_no(self, db: AsyncSession, tenant_id: str, prefix: str, counter: str) -> str:
        return f"{prefix}-{tenant_id}-{today():%Y%m}-{await self.number(db, tenant_id, counter):06d}"

    # ---- the ledger -----------------------------------------------------------------------------------------------
    async def _post(self, db: AsyncSession, tenant_id: str, by: str, b: Bill, txn_type: str, component: str, amount: Decimal, text: str, *, bucket: Optional[str] = None, mode: Optional[str] = None,
                    receipt: Any = None, reference: Optional[str] = None) -> Any:
        heads = await self.get_setting(db, tenant_id, "accountHeads")
        ward_id = await db.scalar(select(Ward.id).where(Ward.tenant_id == tenant_id, Ward.ward_number == b.ward_no).limit(1)) if b.ward_no is not None else None
        row = self.ledger(tenant_id=tenant_id, ref_no=b.no, ward_id=ward_id, entry_date=today(), txn_type=txn_type, component=component, bucket=bucket or self._bucket(component),
                          account_head=heads.get(component) or f"AH-{self.code}-UNKNOWN", amount=money(amount), payment_mode=mode, reference_no=reference, receipt_id=receipt.id if receipt is not None else None,
                          narration=text, created_by=by)
        db.add(row)
        await db.flush()
        return row

    def _bucket(self, component: str) -> str:
        return "PENALTY" if self.parts[component].penalty else "FEE"

    async def owed(self, db: AsyncSession, tenant_id: str, no: str) -> Dict[str, Decimal]:
        """What the ledger says is still owed, by component. Empty when nothing was ever charged."""
        L = self.ledger
        rows = (await db.execute(select(L.component, func.sum(L.amount)).where(L.tenant_id == tenant_id, L.ref_no == no).group_by(L.component))).all()
        return {c: money(v) for c, v in rows}

    async def charge(self, db: AsyncSession, tenant_id: str, by: str, b: Bill, component: str, amount: Any, text: str) -> None:
        """Puts something in the books the day it is imposed. A payment made later settles it."""
        if money(amount) > 0:
            await self._post(db, tenant_id, by, b, "PENALTY" if self.parts[component].penalty else "FEE", component, money(amount), text)

    async def paid_parts(self, db: AsyncSession, tenant_id: str, no: str) -> Dict[str, Decimal]:
        """What was really received, by component, less what was already given back."""
        L = self.ledger
        rows = (await db.execute(select(L.component, L.txn_type, func.sum(L.amount)).where(L.tenant_id == tenant_id, L.ref_no == no, L.txn_type.in_(("PAYMENT", "WAIVER"))).group_by(L.component, L.txn_type))).all()
        out: Dict[str, Decimal] = {}
        for component, kind, total in rows:
            out[component] = out.get(component, ZERO) + (-money(total) if kind == "PAYMENT" else money(total))
        return out

    # ---- taking money --------------------------------------------------------------------------------------------
    async def take(self, db: AsyncSession, ctx: Any, row: Any, *, amount: Optional[Decimal], mode: str, channel: str, key: str, reference: Optional[str] = None, txn_id: Optional[str] = None,
                   payer: Optional[str] = None) -> Any:
        """Records a payment in full and gives its receipt. Does not commit. The key makes sure the same payment is never recorded twice."""
        R = self.receipt
        b = await self.bill(db, row)
        before = await db.scalar(select(R).where(R.tenant_id == ctx.tenant_id, R.idempotency_key == key))
        if before is not None:
            if before.ref_no != b.no:
                raise conflict("This payment request was already used for something else. Start again.")
            return before
        if b.due <= 0:
            raise conflict("Nothing to pay on this application.")
        if amount is not None and money(amount) != b.due:
            raise bad_request(f"This is paid in full: {inr(b.due)}.")
        receipt = R(tenant_id=ctx.tenant_id, receipt_no=await self.new_doc_no(db, ctx.tenant_id, f"{self.code}R", "receipt"), ref_no=b.no, amount=b.due, payment_mode=mode, channel=channel,
                    instrument_no=reference, gateway_txn_id=txn_id, idempotency_key=key, payer_name=(payer or "").strip() or b.name, payer_mobile=b.mobile, collected_by=ctx.username, receipt_date=today(),
                    allocation_json=dumps({c: str(a) for c, a in b.lines}), verification_code="PENDING")
        db.add(receipt)
        await db.flush()
        receipt.verification_code = document_code(f"{self.code}_RECEIPT", receipt.receipt_no, b.due)
        owed = await self.owed(db, ctx.tenant_id, b.no)
        for component, part in b.lines:
            missing = part - max(owed.get(component, ZERO), ZERO)
            if missing > 0:  # charged and paid in one go
                await self.charge(db, ctx.tenant_id, ctx.username, b, component, missing, self.parts[component].en)
            await self._post(db, ctx.tenant_id, ctx.username, b, "PAYMENT", component, -part, f"Receipt {receipt.receipt_no}", mode=mode, receipt=receipt, reference=receipt.receipt_no)
        await self.paid(db, ctx, row, receipt)
        return receipt

    async def pay_online(self, db: AsyncSession, ctx: Any, row: Any) -> Any:
        """The stand-in for the bank's payment page: no money moves, everything after it is real."""
        txn = f"SIM-PG-{secrets.token_hex(6).upper()}"
        return await self.take(db, ctx, row, amount=None, mode="ONLINE", channel="PORTAL", key=f"ONLINE:{txn}", txn_id=txn)

    async def bring_in(self, db: AsyncSession, row: Any, lines: List[Line], at: datetime.datetime, reference: Optional[str]) -> Any:
        """A fee paid online on an earlier day, written into the book with its own date. For sample data."""
        b, amount = await self.bill(db, row), money(sum((a for _, a in lines), ZERO))
        txn = reference or f"SIM-PG-{secrets.token_hex(6).upper()}"
        r = self.receipt(tenant_id=row.tenant_id, receipt_no=await self.new_doc_no(db, row.tenant_id, f"{self.code}R", "receipt"), ref_no=b.no, amount=amount, payment_mode="ONLINE", channel="PORTAL", gateway_txn_id=txn,
                         idempotency_key=f"ONLINE:{txn}:{b.no}", payer_name=b.name, payer_mobile=b.mobile, collected_by=b.owner or "portal", receipt_date=at.date(), created_at=at,
                         allocation_json=dumps({c: str(a) for c, a in lines}), verification_code="PENDING")
        db.add(r)
        await db.flush()
        r.verification_code = document_code(f"{self.code}_RECEIPT", r.receipt_no, amount)
        for component, part in lines:
            for kind, signed in (("PENALTY" if self.parts[component].penalty else "FEE", part), ("PAYMENT", -part)):
                e = await self._post(db, row.tenant_id, r.collected_by, b, kind, component, signed, self.parts[component].en if signed > 0 else f"Receipt {r.receipt_no}", mode=None if signed > 0 else "ONLINE",
                                     receipt=None if signed > 0 else r, reference=None if signed > 0 else r.receipt_no)
                e.entry_date, e.created_at = at.date(), at
        return r

    # ---- giving it back -------------------------------------------------------------------------------------------
    async def ask_refund(self, db: AsyncSession, ctx: Any, row: Any, shares: Dict[str, Any], reason: str, leave: Sequence[str] = ()) -> Any:
        """Works out what is given back (component -> percent) and puts it before someone else to approve. None when there is nothing."""
        b = await self.bill(db, row)
        got = await self.paid_parts(db, ctx.tenant_id, b.no)
        parts = {c: money(v * Decimal(str(shares[c])) / 100) for c, v in got.items() if shares.get(c) and v > 0 and c not in leave}
        parts = {c: v for c, v in parts.items() if v > 0}
        if not parts:
            return None
        F = self.refund
        if await db.scalar(select(F.id).where(F.tenant_id == ctx.tenant_id, F.ref_no == b.no, F.state == "ASKED")):  # one at a time; what an approved one gave back is already taken off above
            return None
        out = F(tenant_id=ctx.tenant_id, refund_no=await self.new_doc_no(db, ctx.tenant_id, f"{self.code}B", "refund"), ref_no=b.no, amount=money(sum(parts.values(), ZERO)),
                parts_json=dumps({c: str(v) for c, v in parts.items()}), reason=reason, asked_by=ctx.username)
        db.add(out)
        await db.flush()
        return out

    async def _give_back(self, db: AsyncSession, ctx: Any, r: Any) -> None:
        b = await self.bill(db, await self.find(db, ctx.tenant_id, r.ref_no, True))
        total: Dict[str, Decimal] = {}
        for component, text in loads(r.parts_json, {}).items():
            part = money(Decimal(text))
            await self._post(db, ctx.tenant_id, ctx.username, b, "WAIVER", component, -part, f"{self.parts[component].en} given back, {r.refund_no}")
            total[self._bucket(component)] = total.get(self._bucket(component), ZERO) + part
        for bucket, amount in total.items():
            await self._post(db, ctx.tenant_id, ctx.username, b, "REFUND", "REFUND", amount, f"{r.refund_no}: {r.reason}", bucket=bucket, reference=r.refund_no)

    # ---- as JSON --------------------------------------------------------------------------------------------------
    def receipt_dict(self, r: Any) -> Dict[str, Any]:
        return {"receiptNo": r.receipt_no, "refNo": r.ref_no, "amount": r.amount, "mode": r.payment_mode, "channel": r.channel, "reference": r.instrument_no or r.gateway_txn_id, "payerName": r.payer_name,
                "status": r.status, "code": r.verification_code, "collectedBy": r.collected_by, "date": r.receipt_date, "at": r.created_at.isoformat() + "Z", "closed": r.day_close_id is not None,
                "parts": [{"en": self.parts[c].en if c in self.parts else c, "amount": money(Decimal(v))} for c, v in loads(r.allocation_json, {}).items()]}

    def refund_dict(self, r: Any) -> Dict[str, Any]:
        return {"refundNo": r.refund_no, "refNo": r.ref_no, "amount": r.amount, "reason": r.reason, "state": r.state, "askedBy": r.asked_by, "askedAt": r.asked_at.isoformat() + "Z", "decidedBy": r.decided_by,
                "decidedAt": r.decided_at.isoformat() + "Z" if r.decided_at else None, "note": r.decision_note,
                "parts": [{"en": self.parts[c].en, "amount": money(Decimal(v))} for c, v in loads(r.parts_json, {}).items()]}

    async def money_of(self, db: AsyncSession, tenant_id: str, no: str) -> Dict[str, Any]:
        """Receipts and refunds of one application, for its own page."""
        R, F = self.receipt, self.refund
        got = (await db.execute(select(R).where(R.tenant_id == tenant_id, R.ref_no == no).order_by(R.created_at))).scalars().all()
        back = (await db.execute(select(F).where(F.tenant_id == tenant_id, F.ref_no == no).order_by(F.asked_at))).scalars().all()
        return {"receipts": [self.receipt_dict(r) for r in got], "refunds": [self.refund_dict(r) for r in back]}

    # ---- the pages ------------------------------------------------------------------------------------------------
    def router(self, context: Callable[..., Any]) -> APIRouter:
        """`context` gives who is asking: `.cashier` takes money, `.staff` sees it, `.chief` approves giving it back."""
        router, R, D, F = APIRouter(prefix="/money"), self.receipt, self.day_close, self.refund

        def see(ctx: Any) -> None:
            if not (ctx.cashier or ctx.staff):
                raise forbidden("Only the cashier and the office can open this.")

        def close_dict(d: Any) -> Dict[str, Any]:
            return {"id": d.id, "collector": d.collector, "date": d.close_date, "receipts": d.receipt_count, "cash": d.system_cash, "other": d.system_non_cash, "declared": d.declared_cash, "received": d.received_cash,
                    "difference": d.variance, "status": d.status, "checkedBy": d.verified_by, "remark": d.remark, "banked": d.remittance_id is not None}

        async def open_days(db: AsyncSession, ctx: Any) -> Dict[datetime.date, List[Any]]:
            rows = (await db.execute(select(R).where(R.tenant_id == ctx.tenant_id, R.collected_by == ctx.username, R.day_close_id.is_(None), R.channel == "COUNTER").order_by(R.receipt_date))).scalars().all()
            out: Dict[datetime.date, List[Any]] = {}
            for r in rows:
                out.setdefault(r.receipt_date, []).append(r)
            return out

        def sums(rows: List[Any]) -> Tuple[Decimal, Decimal]:
            good = [r for r in rows if r.status == "VALID"]
            cash = money(sum((r.amount for r in good if r.payment_mode == "CASH"), ZERO))
            return cash, money(sum((r.amount for r in good), ZERO)) - cash

        @router.get("/due")
        async def due(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            """Everything waiting to be paid."""
            see(ctx)
            rows, total = await paginate(db, self.waiting(ctx.tenant_id, (search or "").strip() or None), skip, limit)
            items = []
            for row, in rows:
                b = await self.bill(db, row)
                items.append({"refNo": b.no, "title": b.title, "name": b.name, "mobile": b.mobile, "wardNo": b.ward_no, "due": b.due, "parts": [{"en": self.parts[c].en, "amount": a} for c, a in b.lines]})
            return page(items, total, skip, limit)

        @router.post("/payments", status_code=201)
        async def collect(p: PayIn, ctx: Any = Depends(context), db: AsyncSession = Depends(get_write_db)):
            if not ctx.cashier:
                raise forbidden("Only the cashier takes money at the counter.")
            ref = (p.reference or "").strip() or None
            if p.mode != "CASH":
                if ref is None:
                    raise bad_request("Enter the payment's reference number from the customer's phone or the machine.")
                if await db.scalar(select(R.id).where(R.tenant_id == ctx.tenant_id, R.instrument_no == ref, R.payment_mode == p.mode, R.status == "VALID", R.idempotency_key != f"HAND:{p.idempotency_key}")):
                    raise conflict("A receipt was already given for this payment reference.")
            if await db.scalar(select(D.id).where(D.tenant_id == ctx.tenant_id, D.collector == ctx.username, D.close_date == today())):
                raise conflict("You have closed today. Take this payment tomorrow, or ask another cashier.")
            row = await self.find(db, ctx.tenant_id, p.ref_no.strip().upper(), True)
            r = await self.take(db, ctx, row, amount=p.amount, mode=p.mode, channel="COUNTER", key=f"HAND:{p.idempotency_key}", reference=ref, payer=p.payer_name)
            await db.commit()
            return {**self.receipt_dict(r), "message": f"Receipt {r.receipt_no} given for {inr(r.amount)}."}

        @router.get("/desk")
        async def desk(ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            """The cashier's own day: what came in today, the last receipts, and days not closed yet."""
            see(ctx)
            mine = [R.tenant_id == ctx.tenant_id, R.collected_by == ctx.username, R.channel == "COUNTER"]
            modes = (await db.execute(select(R.payment_mode, func.count(), func.sum(R.amount)).where(*mine, R.status == "VALID", R.receipt_date == today()).group_by(R.payment_mode))).all()
            last = (await db.execute(select(R).where(*mine).order_by(R.created_at.desc()).limit(5))).scalars().all()
            days = [{"date": day, "receipts": len(rows), "cash": sums(rows)[0], "other": sums(rows)[1]} for day, rows in (await open_days(db, ctx)).items()]
            return {"received": money(sum((v for *_, v in modes), ZERO)), "receipts": sum(n for _, n, _ in modes), "modes": [{"mode": m, "count": n, "amount": money(v)} for m, n, v in modes],
                    "last": [self.receipt_dict(r) for r in last], "openDays": days, "cashier": ctx.cashier, "canCheck": ctx.staff, "canApprove": ctx.chief}

        @router.get("/receipts")
        async def receipts(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            see(ctx)
            stmt = select(R).where(R.tenant_id == ctx.tenant_id)
            if search and search.strip():
                like = f"%{search.strip()}%"
                stmt = stmt.where(or_(*[c.ilike(like) for c in (R.receipt_no, R.ref_no, R.payer_name, R.instrument_no, R.gateway_txn_id)]))
            rows, total = await paginate(db, stmt.order_by(R.created_at.desc(), R.receipt_no.desc()), skip, limit)
            banked = await money_realised(db, ctx.tenant_id, self.code, [r.id for r, in rows])
            return page([{**self.receipt_dict(r), "bankedOn": banked.get(r.id)} for r, in rows], total, skip, limit)

        @router.get("/receipts/{no}")
        async def one(no: str, ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            """A receipt to print: the office opens any, a citizen their own."""
            r = await db.scalar(select(R).where(R.tenant_id == ctx.tenant_id, R.receipt_no == no))
            b = await self.bill(db, await self.find(db, ctx.tenant_id, r.ref_no, False)) if r is not None else None
            if r is None or not (ctx.staff or ctx.cashier or b.owner == ctx.username or r.collected_by == ctx.username):
                raise not_found(f"Receipt {no} was not found.")
            return {**self.receipt_dict(r), "title": b.title, "name": b.name, "module": self.name}

        @router.post("/day-closes", status_code=201)
        async def close_day(p: CloseIn, ctx: Any = Depends(context), db: AsyncSession = Depends(get_write_db)):
            if not ctx.cashier:
                raise forbidden("Only the cashier closes a day.")
            rows = (await open_days(db, ctx)).get(p.close_date)
            if not rows:
                raise bad_request("You gave no receipts on this day, or it is already closed.")
            if await db.scalar(select(D.id).where(D.tenant_id == ctx.tenant_id, D.collector == ctx.username, D.close_date == p.close_date)):
                raise conflict("You have already closed this day.")
            cash, other = sums(rows)
            if money(p.declared_cash) != cash and not (p.remark or "").strip():
                raise bad_request(f"The receipts add up to {inr(cash)} in cash. Say why the count is different.")
            d = D(id=str(uuid.uuid4()), tenant_id=ctx.tenant_id, collector=ctx.username, close_date=p.close_date, receipt_count=len(rows), system_cash=cash, system_non_cash=other,
                  declared_cash=money(p.declared_cash), remark=p.remark)
            db.add(d)
            for r in rows:
                r.day_close_id = d.id
            await db.commit()
            return {**close_dict(d), "message": f"Day closed: {counted(len(rows), 'receipt')}, {inr(cash)} in cash to hand over."}

        @router.get("/day-closes")
        async def day_closes(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            see(ctx)
            stmt = select(D).where(D.tenant_id == ctx.tenant_id)
            if not ctx.staff:
                stmt = stmt.where(D.collector == ctx.username)
            if status:
                stmt = stmt.where(D.status == status.upper())
            if search and search.strip():
                stmt = stmt.where(D.collector.ilike(f"%{search.strip()}%"))
            rows, total = await paginate(db, stmt.order_by(D.close_date.desc(), D.collector), skip, limit)
            return page([close_dict(d) for d, in rows], total, skip, limit)

        @router.post("/day-closes/{close_id}/check")
        async def check_day(close_id: str, p: CheckIn, ctx: Any = Depends(context), db: AsyncSession = Depends(get_write_db)):
            if not ctx.staff:
                raise forbidden("The office checks a closed day.")
            d = await db.scalar(select(D).where(D.tenant_id == ctx.tenant_id, D.id == close_id).with_for_update())
            if d is None:
                raise not_found("This closing was not found.")
            if d.status != "SUBMITTED":
                raise conflict("This day has already been checked.")
            if d.collector == ctx.username:
                raise forbidden("You closed this day, so someone else must check it.")
            difference = money(p.received_cash) - d.system_cash
            if difference and not (p.remark or "").strip():
                raise bad_request(f"The receipts add up to {inr(d.system_cash)} in cash. Say why the money is different.")
            d.received_cash, d.variance, d.status, d.verified_by, d.verified_at = money(p.received_cash), difference, "VERIFIED", ctx.username, utcnow()
            d.remark = p.remark or d.remark
            await db.commit()
            return {**close_dict(d), "message": "Checked. The cash can go to the bank."}

        @router.get("/refunds")
        async def refunds(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Any = Depends(context), db: AsyncSession = Depends(get_read_db)):
            see(ctx)
            stmt = select(F).where(F.tenant_id == ctx.tenant_id)
            if state:
                stmt = stmt.where(F.state == state.upper())
            if search and search.strip():
                like = f"%{search.strip()}%"
                stmt = stmt.where(or_(F.refund_no.ilike(like), F.ref_no.ilike(like), F.reason.ilike(like)))
            rows, total = await paginate(db, stmt.order_by(F.asked_at.desc()), skip, limit)
            return page([{**self.refund_dict(r), "canDecide": ctx.chief and r.state == "ASKED" and r.asked_by != ctx.username} for r, in rows], total, skip, limit)

        @router.post("/refunds/{no}/decide")
        async def decide(no: str, p: DecideIn, ctx: Any = Depends(context), db: AsyncSession = Depends(get_write_db)):
            if not ctx.chief:
                raise forbidden("The Commissioner approves money to be given back.")
            r = await db.scalar(select(F).where(F.tenant_id == ctx.tenant_id, F.refund_no == no).with_for_update())
            if r is None:
                raise not_found(f"{no} was not found.")
            if r.state != "ASKED":
                raise conflict("This has already been decided.")
            if r.asked_by == ctx.username:
                raise forbidden("You asked for this, so someone else must decide it.")
            if p.approve:
                stop = await self.refund_stop(db, ctx, r) if self.refund_stop else None
                if stop:
                    raise conflict(stop)
                await self._give_back(db, ctx, r)
            r.state, r.decided_by, r.decided_at, r.decision_note = "APPROVED" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
            await db.commit()
            return {**self.refund_dict(r), "message": f"{inr(r.amount)} goes to Finance to be paid back." if p.approve else "Not given back."}

        return router

    #: async (db, ctx, refund) -> why it has to wait, or None
    refund_stop: Optional[Callable[..., Awaitable[Optional[str]]]] = None
