"""Goods received (SRS INV-FR-007): counted against the order by one person, inspected by another. Only what is accepted becomes stock and may be paid for;
short, extra and rejected goods are recorded."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.inv_calc import NIL, ZERO, amount, money, penalty_on, qty, with_gst
from app.core.module_kit import bad_request, commas, conflict, counted, day_text, not_found, page, paginate, today, utcnow
from app.db.fin_models import FinBill
from app.db.inv_buy_models import InvOrder, InvOrderLine, InvReceipt, InvReceiptLine
from app.db.inv_models import InvItem, InvStore
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import CameIn, InspectIn, ReasonIn, SentBackIn

from .common import InvContext, audit, bins_of, get_setting, history, inv_context, items_of, keep_papers, load_bin, new_doc_no, note, papers_of, people, stores_of, tell
from .ledger import Why, bring_in, lock_items
from .matching import bills_for
from .orders import LIVE, dues_of, load_order, order_lines
from .purchase import free_requests
from .requests import fill_waiting
from .suppliers import vendors_of

router = APIRouter()
STATES = {"COUNTED": "To be inspected", "INSPECTED": "Inspected", "CANCELLED": "Called off"}


async def load_receipt(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvReceipt:
    stmt = select(InvReceipt).where(InvReceipt.tenant_id == ctx.tenant_id, InvReceipt.receipt_no == no.strip().upper(), ctx.in_stores(InvReceipt.store_id))
    r = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if r is None:
        raise not_found(f"Goods received note {no} was not found.")
    return r


async def receipt_lines(db: AsyncSession, r: InvReceipt) -> List[InvReceiptLine]:
    X, L = InvReceiptLine, InvOrderLine
    return list((await db.execute(select(X).join(L, L.id == X.order_line_id).where(X.receipt_id == r.id).order_by(L.line_no, X.lot_no, X.id))).scalars().all())


async def counted_so_far(db: AsyncSession, order_id: str) -> Dict[str, Decimal]:
    """order line -> what has been counted within the order and is still to be inspected."""
    rows = (await db.execute(select(InvReceiptLine.order_line_id, func.sum(InvReceiptLine.counted - InvReceiptLine.extra)).join(InvReceipt, InvReceipt.id == InvReceiptLine.receipt_id)
                             .where(InvReceipt.order_id == order_id, InvReceipt.state == "COUNTED").group_by(InvReceiptLine.order_line_id))).all()
    return {i: qty(n) for i, n in rows}


# ---- counting -----------------------------------------------------------------------------------------------------------

async def take_in(db: AsyncSession, ctx: InvContext, o: InvOrder, p: CameIn) -> InvReceipt:
    """What came is counted against the order. It is not stock yet: someone else inspects it first."""
    if p.client_key:
        same = await db.scalar(select(InvReceipt).where(InvReceipt.tenant_id == ctx.tenant_id, InvReceipt.client_key == p.client_key))
        if same is not None:
            return same
    ctx.ensure_store(o.store_id)
    if o.state not in LIVE:
        raise conflict(f"Nothing more is expected on {o.order_no}.")
    if not o.ordered_on <= p.came_on <= today():
        raise bad_request("The goods came between the day of the order and today.")
    if p.challan_on > p.came_on:
        raise bad_request("The challan cannot be dated after the goods came.")
    if await db.scalar(select(InvReceipt.id).where(InvReceipt.order_id == o.id, func.lower(InvReceipt.challan_no) == p.challan_no.lower(), InvReceipt.state != "CANCELLED").limit(1)):
        raise conflict(f"Challan {p.challan_no} of this order has been counted already.")
    lines = {x.line_no: x for x in await order_lines(db, o)}
    store = await db.get(InvStore, o.store_id)
    if any(x.line_no not in lines for x in p.lines):
        raise bad_request("One of the lines is not on this order.")
    if len({(x.line_no, x.lot_no or "") for x in p.lines}) < len(p.lines):
        raise bad_request("The same item and lot is there twice. Add the quantities together.")
    if not any(x.counted > 0 for x in p.lines):
        raise bad_request("Give what was counted.")
    days = (await get_setting(db, ctx.tenant_id, "days"))["inspect"]
    r = InvReceipt(tenant_id=ctx.tenant_id, receipt_no=await new_doc_no(db, ctx.tenant_id, "GRN"), order_id=o.id, store_id=o.store_id, challan_no=p.challan_no, challan_on=p.challan_on, came_on=p.came_on, vehicle_no=p.vehicle_no,
                   state="COUNTED", inspect_by=p.came_on + datetime.timedelta(days=days), received_by=ctx.username, received_at=utcnow(), value=ZERO, gst=ZERO, penalty=ZERO, late_days=0, client_key=p.client_key)
    db.add(r)
    await db.flush()
    waiting, short, extra = await counted_so_far(db, o.id), 0, 0
    for x in p.lines:
        line, n = lines[x.line_no], qty(x.counted)
        if n == 0 and x.challan_qty == 0:
            continue
        room = max(line.quantity - line.received - waiting.get(line.id, NIL), NIL)
        over = max(n - room, NIL)
        waiting[line.id] = waiting.get(line.id, NIL) + n - over
        short, extra = short + (n < x.challan_qty), extra + (over > 0)
        db.add(InvReceiptLine(tenant_id=ctx.tenant_id, receipt_id=r.id, order_line_id=line.id, item_id=line.item_id, challan_qty=qty(x.challan_qty), counted=n, extra=over, lot_no=x.lot_no or "", expires_on=x.expires_on,
                              bin_id=await load_bin(db, ctx, store, x.bin), accepted=NIL, rejected=NIL, value=ZERO, penalty=ZERO))
    keep_papers(db, ctx, "RECEIPT", r.receipt_no, p.papers, f"Challan {p.challan_no}")
    more = (f", {counted(short, 'item')} short of the challan" if short else "") + (f", {counted(extra, 'item')} more than was ordered" if extra else "")
    audit(db, ctx, "GOODS_COUNTED", "receipt", r.receipt_no, None, {"order": o.order_no, "vendor": o.vendor_name, "items": len(p.lines), "short": short, "extra": extra})
    note(db, ctx, "RECEIPT", r.receipt_no, f"Counted against challan {p.challan_no}{more}")
    note(db, ctx, "ORDER", o.order_no, f"Goods came on {day_text(p.came_on)}, {r.receipt_no}{more}")
    await tell(db, ctx.tenant_id, o.created_by, f"Goods on {o.order_no} from {o.vendor_name} came to {store.name}. Inspect them by {day_text(r.inspect_by)}, {r.receipt_no}.", ref=("RECEIPT", r.receipt_no))
    await db.flush()
    return r


async def cancel_receipt(db: AsyncSession, ctx: InvContext, r: InvReceipt, reason: str) -> None:
    ctx.ensure_store(r.store_id)
    if r.state != "COUNTED":
        raise conflict(f"{r.receipt_no} is {STATES[r.state].lower()}, so it stays.")
    r.state, r.cancel_reason = "CANCELLED", reason
    o = await db.get(InvOrder, r.order_id)
    audit(db, ctx, "RECEIPT_CANCELLED", "receipt", r.receipt_no, None, {"reason": reason})
    note(db, ctx, "RECEIPT", r.receipt_no, f"Called off: {reason}")
    note(db, ctx, "ORDER", o.order_no, f"{r.receipt_no} was called off: {reason}")


# ---- inspecting ---------------------------------------------------------------------------------------------------------

async def inspect_goods(db: AsyncSession, ctx: InvContext, r: InvReceipt, p: InspectIn) -> None:
    """What passes becomes stock at the order's price, with the penalty worked out if it was late. The rest goes back."""
    ctx.not_own(r.received_by, "counted these goods")
    if r.state != "COUNTED":
        raise conflict(f"{r.receipt_no} is {STATES[r.state].lower()} already.")
    o = await db.scalar(select(InvOrder).where(InvOrder.id == r.order_id).with_for_update().execution_options(populate_existing=True))
    rows, given = await receipt_lines(db, r), {x.line_id: x for x in p.lines}
    if set(given) != {x.id for x in rows}:
        raise bad_request("Say for every line how much is accepted.")
    items, store = await lock_items(db, ctx, [x.item_id for x in rows]), await db.get(InvStore, r.store_id)
    lines, dues = {x.id: x for x in await order_lines(db, o)}, await dues_of(db, [o.id])
    refused, brought = 0, []
    for x in rows:
        g, item, line = given[x.id], items[x.item_id], lines[x.order_line_id]
        within, ok = qty(x.counted - x.extra), qty(g.accepted)
        if ok > within:
            raise bad_request(f"Only {amount(within, item.unit)} of {item.name} can be accepted." + (" The rest is more than was ordered." if x.extra else ""))
        x.accepted, x.rejected = ok, qty(within - ok)
        if x.rejected > 0 and len(g.reason or "") < 5:
            raise bad_request(f"Say why {amount(x.rejected, item.unit)} of {item.name} is not accepted.")
        x.reject_reason = g.reason if x.rejected > 0 else None
        x.lot_no, x.expires_on = g.lot_no or x.lot_no, g.expires_on or x.expires_on
        x.bin_id = await load_bin(db, ctx, store, g.bin) or x.bin_id
        refused += x.rejected > 0
        if ok <= 0:
            continue
        if item.shelf_days and x.expires_on is None:
            raise bad_request(f"Give the last day {item.name} can be used. It is on the pack.")
        if x.expires_on and x.expires_on < today():
            raise bad_request(f"{item.name} ran out on {day_text(x.expires_on)}, so it cannot be accepted.")
        before, after = line.received, qty(line.received + ok)
        # taken as the difference of two running totals, so that parts add up to the order to the paisa
        x.value = with_gst(line.rate, line.gst_percent, after) - with_gst(line.rate, line.gst_percent, before)
        r.gst += x.value - (money(line.rate * after) - money(line.rate * before))
        x.penalty, late = penalty_on([(d.due_on, d.quantity) for d in dues.get(line.id, [])], before, ok, r.came_on, x.value / ok, o.percent_a_week, o.most_percent)
        r.value, r.penalty, r.late_days = r.value + x.value, r.penalty + x.penalty, max(r.late_days, late)
        line.received, item.rate = after, with_gst(line.rate, line.gst_percent, 1)
        await bring_in(db, ctx, item, store, ok, x.value, Why("RECEIPT", r.receipt_no, note=f"{o.vendor_name}, {o.order_no}"), bin_id=x.bin_id, lot_no=x.lot_no, expires_on=x.expires_on)
        brought.append(item.id)
    r.state, r.inspected_by, r.inspected_at = "INSPECTED", ctx.username, utcnow()
    r.how, r.lab_name, r.lab_report, r.note = p.how, p.lab_name if p.how == "TESTED" else None, p.lab_report if p.how == "TESTED" else None, p.note
    keep_papers(db, ctx, "RECEIPT", r.receipt_no, p.papers, "Laboratory report" if p.how == "TESTED" else "Inspection")
    if brought:
        o.state = "DONE" if all(x.received >= x.quantity for x in lines.values()) else "PART"
        await fill_waiting(db, ctx, brought)
    if o.state == "DONE":
        o.closed_at = utcnow()
        await free_requests(db, ctx, o.purchase_no)  # it was all received, and somebody still waits
    taken = sum(1 for x in rows if x.accepted > 0)
    said = (f"Accepted {counted(taken, 'line')}" if taken else "Nothing was accepted") + (f". {counted(refused, 'line')} rejected in whole or part" if refused else "") + (
        f". {counted(r.late_days, 'day')} late, with a penalty" if r.penalty else "")
    audit(db, ctx, "GOODS_INSPECTED", "receipt", r.receipt_no, None, {"order": o.order_no, "vendor": o.vendor_name, "value": r.value, "rejected": refused, "penalty": r.penalty})
    note(db, ctx, "RECEIPT", r.receipt_no, said)
    note(db, ctx, "ORDER", o.order_no, f"{r.receipt_no}: {said}")
    v = (await vendors_of(db, ctx.tenant_id, [o.vendor_id])).get(o.vendor_id)
    back = refused or any(x.extra > 0 for x in rows)
    await tell(db, ctx.tenant_id, v.mobile if v else None, f"Goods on order {o.order_no}, challan {r.challan_no}: {said}." + (" Collect what was not accepted." if back else "") + (f" Give {r.receipt_no} on your invoice." if taken else ""),
               ref=("RECEIPT", r.receipt_no))
    await db.flush()


async def record_sent_back(db: AsyncSession, ctx: InvContext, r: InvReceipt, p: SentBackIn) -> None:
    ctx.ensure_store(r.store_id)
    if r.state != "INSPECTED" or not any(x.rejected + x.extra > 0 for x in await receipt_lines(db, r)):
        raise conflict("Nothing on this note has to go back.")
    if r.sent_back_on:
        raise conflict(f"It went back on {day_text(r.sent_back_on)}.")
    if not r.came_on <= p.on <= today():
        raise bad_request("The goods went back between the day they came and today.")
    r.sent_back_on, r.sent_back_note = p.on, p.note
    audit(db, ctx, "GOODS_SENT_BACK", "receipt", r.receipt_no, None, {"on": p.on})
    note(db, ctx, "RECEIPT", r.receipt_no, f"What was not accepted went back on {day_text(p.on)}" + (f": {p.note}" if p.note else ""))


# ---- what the pages read ------------------------------------------------------------------------------------------------

def to_go_back():
    return (InvReceipt.state == "INSPECTED") & InvReceipt.sent_back_on.is_(None) & InvReceipt.id.in_(select(InvReceiptLine.receipt_id).where(InvReceiptLine.rejected + InvReceiptLine.extra > 0))


def without_bill():
    paid = select(FinBill.id).where(FinBill.tenant_id == InvReceipt.tenant_id, FinBill.status != "CANCELLED", FinBill.grn_ref.contains(InvReceipt.receipt_no)).correlate(InvReceipt).exists()
    O = aliased(InvOrder)  # the caller may read orders too
    from_finance = select(O.id).where(O.tenant_id == InvReceipt.tenant_id, O.commitment_id.isnot(None))  # an order Finance knows of
    return (InvReceipt.state == "INSPECTED") & (InvReceipt.value > 0) & InvReceipt.order_id.in_(from_finance) & ~paid


def _view(view: str) -> List[Any]:
    return {"inspect": [InvReceipt.state == "COUNTED"], "back": [to_go_back()], "bill": [without_bill()], "all": []}.get(view, [])


@router.get("/receipts")
async def list_receipts(search: Optional[str] = Query(None), view: str = Query("all"), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view", "goods.receive", "goods.inspect")
    R, O, X = InvReceipt, InvOrder, InvReceiptLine
    base = [R.tenant_id == ctx.tenant_id, ctx.in_stores(R.store_id)]
    stmt = select(R, O).join(O, O.id == R.order_id).where(*base, *_view(view))
    if search and search.strip():
        like = f"%{search.strip()}%"
        with_item = select(X.receipt_id).join(InvItem, InvItem.id == X.item_id).where(X.tenant_id == ctx.tenant_id, or_(InvItem.code.ilike(like), InvItem.name.ilike(like)))
        stmt = stmt.where(or_(R.receipt_no.ilike(like), R.challan_no.ilike(like), O.order_no.ilike(like), O.vendor_name.ilike(like), R.id.in_(with_item)))
    rows, total = await paginate(db, stmt.order_by(R.came_on.desc(), R.receipt_no.desc()), skip, limit)
    stores, sees = await stores_of(db, ctx.tenant_id), ctx.can("value.view")
    sums = {i: (n, rej, ext) for i, n, rej, ext in (await db.execute(select(X.receipt_id, func.count(X.id), func.sum(X.rejected), func.sum(X.extra)).where(X.receipt_id.in_([r.id for r, _ in rows] or [""])).group_by(X.receipt_id))).all()}
    bills = await bills_for(db, ctx.tenant_id, [r.receipt_no for r, _ in rows]) if rows else {}
    out = []
    for r, o in rows:
        n, rej, ext = sums.get(r.id, (0, 0, 0))
        out.append({"receiptNo": r.receipt_no, "orderNo": o.order_no, "vendorName": o.vendor_name, "challanNo": r.challan_no, "cameOn": r.came_on, "store": stores[r.store_id].name if r.store_id in stores else None, "items": n,
                    "value": r.value if sees else None, "state": r.state, "stateText": STATES[r.state], "inspectBy": r.inspect_by, "late": r.state == "COUNTED" and r.inspect_by < today(), "rejected": bool(rej), "extra": bool(ext),
                    "toGoBack": bool((rej or 0) + (ext or 0)) and r.state == "INSPECTED" and r.sent_back_on is None, "bill": bills.get(r.receipt_no), "toBill": bool(o.commitment_id and r.value and r.receipt_no not in bills)})
    return {**page(out, total, skip, limit), "counts": {v: await db.scalar(select(func.count(R.id)).where(*base, *_view(v))) or 0 for v in ("inspect", "back", "bill", "all")}}


@router.get("/receipts/{no}")
async def get_receipt(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view", "goods.receive", "goods.inspect")
    r, t, sees = await load_receipt(db, ctx, no), ctx.tenant_id, ctx.can("value.view")
    o, rows = await db.get(InvOrder, r.order_id), await receipt_lines(db, r)
    lines, items, bins = {x.id: x for x in await order_lines(db, o)}, await items_of(db, t, [x.item_id for x in rows]), await bins_of(db, t)
    names, store = await people(db, [r.received_by, r.inspected_by]), (await stores_of(db, t)).get(r.store_id)
    back = r.state == "INSPECTED" and any(x.rejected + x.extra > 0 for x in rows)
    return {
        "receiptNo": r.receipt_no, "orderNo": o.order_no, "purchaseNo": o.purchase_no, "vendorName": o.vendor_name, "store": store.code if store else None, "storeName": store.name if store else None,
        "challanNo": r.challan_no, "challanOn": r.challan_on, "cameOn": r.came_on, "vehicleNo": r.vehicle_no, "state": r.state, "stateText": STATES[r.state], "inspectBy": r.inspect_by, "late": r.state == "COUNTED" and r.inspect_by < today(),
        "receivedBy": names.get(r.received_by), "receivedAt": r.received_at, "inspectedBy": names.get(r.inspected_by or ""), "inspectedAt": r.inspected_at, "how": r.how, "labName": r.lab_name, "labReport": r.lab_report,
        "note": r.note, "value": r.value if sees else None, "gst": r.gst if sees else None, "penalty": r.penalty if sees else None, "lateDays": r.late_days, "percentAWeek": o.percent_a_week, "mostPercent": o.most_percent,
        "sentBackOn": r.sent_back_on, "sentBackNote": r.sent_back_note, "cancelReason": r.cancel_reason, "bill": (bill := (await bills_for(db, t, [r.receipt_no])).get(r.receipt_no)), "toBill": bool(o.commitment_id and r.value and not bill),
        "lines": [{"id": x.id, "lineNo": lines[x.order_line_id].line_no, "code": items[x.item_id].code, "name": items[x.item_id].name, "unit": items[x.item_id].unit, "spec": lines[x.order_line_id].spec, "careNote": items[x.item_id].care_note,
                   "needsDate": bool(items[x.item_id].shelf_days), "ordered": lines[x.order_line_id].quantity, "challan": x.challan_qty, "counted": x.counted, "extra": x.extra, "short": max(qty(x.challan_qty - x.counted), NIL),
                   "accepted": x.accepted, "rejected": x.rejected, "reason": x.reject_reason, "lotNo": x.lot_no or None, "expiresOn": x.expires_on, "bin": bins[x.bin_id].code if x.bin_id in bins else None,
                   "value": x.value if sees else None} for x in rows],
        "papers": await papers_of(db, t, "RECEIPT", r.receipt_no), "history": await history(db, t, "RECEIPT", r.receipt_no),
        "can": {"inspect": r.state == "COUNTED" and ctx.can("goods.inspect") and r.received_by != ctx.username, "cancel": r.state == "COUNTED" and ctx.can("goods.receive"),
                "sendBack": back and r.sent_back_on is None and ctx.can("goods.receive")},
    }


# ---- what the pages send ------------------------------------------------------------------------------------------------

@router.post("/orders/{no}/receipts", status_code=201)
async def count_goods(no: str, p: CameIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("goods.receive")
    r = await take_in(db, ctx, await load_order(db, ctx, no, lock=True), p)
    await db.commit()
    return {"receiptNo": r.receipt_no, "message": f"{r.receipt_no} is kept. Someone else inspects the goods by {day_text(r.inspect_by)}."}


@router.post("/receipts/{no}/inspect")
async def inspect(no: str, p: InspectIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("goods.inspect")
    r = await load_receipt(db, ctx, no, lock=True)
    await inspect_goods(db, ctx, r, p)
    await db.commit()
    return {"message": f"{r.receipt_no} is inspected. " + ((f"Goods worth ₹{commas(r.value)} are in stock." if ctx.can("value.view") else "What was accepted is in stock.") if r.value else "Nothing was accepted.")}


@router.post("/receipts/{no}/cancel")
async def call_off(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("goods.receive")
    r = await load_receipt(db, ctx, no, lock=True)
    await cancel_receipt(db, ctx, r, p.reason)
    await db.commit()
    return {"message": f"{r.receipt_no} is called off."}


@router.post("/receipts/{no}/sent-back")
async def send_back(no: str, p: SentBackIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("goods.receive")
    r = await load_receipt(db, ctx, no, lock=True)
    await record_sent_back(db, ctx, r, p)
    await db.commit()
    return {"message": "Recorded."}


# ---- what other parts of the module show of buying ----------------------------------------------------------------------

async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    """Home: what in buying waits for this person."""
    from .orders import in_reach, late_sql
    from .oversight import count, waiting
    from .purchase import _view as purchases
    from app.db.inv_buy_models import InvPlan, InvPurchase
    t, day, P, O, R, out = ctx.tenant_id, today(), InvPurchase, InvOrder, InvReceipt, []
    if ctx.can("buy.approve"):
        out += waiting("purchases", "decide", "Purchases to decide", await count(db, P.id, P.tenant_id == t, *purchases(ctx, "decide")))
    if ctx.can("settings.manage"):
        out += waiting("plan", "year", "Buying plan to approve", await count(db, InvPlan.id, InvPlan.tenant_id == t, InvPlan.state == "SENT"))
    if ctx.can("buy.manage"):
        out += waiting("purchases", "order", "Purchases to order", await count(db, P.id, P.tenant_id == t, P.state == "APPROVED"), await count(db, P.id, P.tenant_id == t, P.state == "APPROVED", P.needed_by < day))
        late = await count(db, O.id, O.tenant_id == t, late_sql())
        out += waiting("orders", "late", "Orders that are late", late, late)
    if ctx.can("goods.inspect"):
        mine = [R.tenant_id == t, R.state == "COUNTED", R.received_by != ctx.username]
        out += waiting("receipts", "inspect", "Goods to inspect", await count(db, R.id, *mine), await count(db, R.id, *mine, R.inspect_by < day))
    if ctx.can("goods.receive"):
        out += waiting("receipts", "back", "Rejected goods to send back", await count(db, R.id, R.tenant_id == t, ctx.in_stores(R.store_id), to_go_back()))
        if not ctx.can("buy.manage"):
            soon = [O.tenant_id == t, in_reach(ctx), O.state.in_(LIVE)]
            out += waiting("orders", "open", "Deliveries to expect", await count(db, O.id, *soon), await count(db, O.id, *soon, late_sql()))
    return out


async def _scanned(db: AsyncSession, ctx: InvContext, code: str) -> Optional[Dict[str, Any]]:
    from app.db.inv_buy_models import InvPurchase
    for model, column, name in ((InvReceipt, InvReceipt.receipt_no, "RECEIPT"), (InvOrder, InvOrder.order_no, "ORDER"), (InvPurchase, InvPurchase.purchase_no, "PURCHASE")):
        if await db.scalar(select(model.id).where(model.tenant_id == ctx.tenant_id, column == code)):
            return {"kind": name, "code": code, "name": code}
    return None


def _join() -> None:
    from .jobs import JOBS
    from .orders import follow_up
    from .oversight import QUEUES
    from .stores import SCANS
    QUEUES.append(_waiting)
    SCANS.append(_scanned)
    JOBS["orders"] = follow_up


_join()
