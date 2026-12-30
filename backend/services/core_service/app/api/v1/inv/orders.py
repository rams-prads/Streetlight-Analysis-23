"""Purchase orders (SRS INV-FR-006): placed on an approved purchase with the days each delivery is due, the budget set aside in Finance, late deliveries followed up
and the penalty worked out."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.inv_calc import NIL, amount, qty, qty_text, with_gst
from app.core.module_kit import bad_request, commas, conflict, counted, day_text, not_found, page, paginate, today, utcnow
from app.db.inv_buy_models import InvOrder, InvOrderDue, InvOrderLine, InvPurchase, InvQuote, InvQuoteLine, InvReceipt, InvReceiptLine
from app.db.inv_models import InvItem, InvRequest, InvRequestLine
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import ExtendIn, OrderIn, ReasonIn

from .common import InvContext, audit, get_setting, history, inv_context, items_of, new_doc_no, note, people, stores_of, tell
from .finance import books
from .items import MORE, ON_ORDER
from .matching import bills_for
from .purchase import free_requests, lines_of as purchase_lines, load_purchase, money_there, rule_of
from .suppliers import contract_dict, contracts_for, need_vendor, vendors_of

router = APIRouter()
STATES = {"OPEN": "Waiting for the goods", "PART": "Part has come", "DONE": "All received", "CLOSED": "Closed short", "CANCELLED": "Cancelled"}
LIVE = ("OPEN", "PART")


async def outstanding(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, Decimal]:
    O, X = InvOrder, InvOrderLine
    rows = (await db.execute(select(X.item_id, func.sum(X.quantity - X.received)).join(O, O.id == X.order_id).where(O.tenant_id == tenant_id, O.state.in_(LIVE), X.item_id.in_(list(ids) or [""]), X.quantity > X.received)
                             .group_by(X.item_id))).all()
    return {i: qty(n) for i, n in rows}


ON_ORDER.append(outstanding)


def in_reach(ctx: InvContext):
    """A storekeeper sees what is coming to their own stores."""
    return true() if ctx.store_ids is None else InvOrder.store_id.in_(ctx.store_ids or {""})


async def load_order(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvOrder:
    stmt = select(InvOrder).where(InvOrder.tenant_id == ctx.tenant_id, InvOrder.order_no == no.strip().upper(), in_reach(ctx))
    o = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if o is None:
        raise not_found(f"Order {no} was not found.")
    return o


async def order_lines(db: AsyncSession, o: InvOrder) -> List[InvOrderLine]:
    return list((await db.execute(select(InvOrderLine).where(InvOrderLine.order_id == o.id).order_by(InvOrderLine.line_no).execution_options(populate_existing=True))).scalars().all())


async def dues_of(db: AsyncSession, order_ids: Sequence[str]) -> Dict[str, List[InvOrderDue]]:
    """order line -> its delivery dates in order."""
    out: Dict[str, List[InvOrderDue]] = {}
    for x in (await db.execute(select(InvOrderDue).where(InvOrderDue.order_id.in_(list(order_ids) or [""])).order_by(InvOrderDue.due_on))).scalars().all():
        out.setdefault(x.line_id, []).append(x)
    return out


async def uninspected(db: AsyncSession, order_ids: Sequence[str]) -> Dict[str, Decimal]:
    """order line -> what has come and nobody has inspected yet. The supplier has delivered it, so it is not late."""
    X, R = InvReceiptLine, InvReceipt
    rows = (await db.execute(select(X.order_line_id, func.sum(X.counted - X.extra)).join(R, R.id == X.receipt_id).where(R.order_id.in_(list(order_ids) or [""]), R.state == "COUNTED").group_by(X.order_line_id))).all()
    return {i: qty(n) for i, n in rows}


def next_due(lines: Sequence[InvOrderLine], dues: Dict[str, List[InvOrderDue]], waiting: Dict[str, Decimal]) -> Optional[datetime.date]:
    """The earliest day by which something that has not come was to come."""
    days = []
    for x in lines:
        have = x.received + waiting.get(x.id, NIL)
        for due in dues.get(x.id, []):
            have -= due.quantity
            if have < 0:
                days.append(due.due_on)
                break
    return min(days, default=None)


# ---- placing one --------------------------------------------------------------------------------------------------------

async def place_order(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: OrderIn) -> InvOrder:
    if pr.state != "APPROVED":
        raise conflict(f"{pr.purchase_no} has to be approved first." if pr.state in ("DRAFT", "ASKED") else f"{pr.purchase_no} cannot be ordered any more.")
    t, buying = ctx.tenant_id, await get_setting(db, ctx.tenant_id, "buying")
    q = await db.scalar(select(InvQuote).where(InvQuote.id == pr.quote_id))
    if q.vendor_id and p.vendor_id and p.vendor_id != q.vendor_id:
        raise bad_request(f"The offer approved is that of {q.vendor_name}.")
    v = await need_vendor(db, ctx, q.vendor_id or p.vendor_id, ordering=True)
    if q.valid_until and q.valid_until < today():
        raise conflict(f"The offer of {q.vendor_name} ran out on {day_text(q.valid_until)}. Call the purchase off and ask for new offers.")
    gem = bool(rule_of(buying["rules"], pr.route).get("gem"))
    if gem and not p.gem_no:
        raise bad_request("Place the order on GeM, then give its order number here.")
    lines = await purchase_lines(db, pr)
    rates = {r.purchase_line_id: r for r in (await db.execute(select(InvQuoteLine).where(InvQuoteLine.quote_id == q.id))).scalars().all()}
    due_by: Dict[int, List[Tuple[datetime.date, Decimal]]] = {}
    for x in p.due:
        due_by.setdefault(x.line_no, []).append((x.due_on, qty(x.quantity)))
    if set(due_by) - {x.line_no for x in lines}:
        raise bad_request("A delivery is given for an item that is not on the list.")
    items = await items_of(db, t, [x.item_id for x in lines])
    for x in lines:
        plan = due_by.setdefault(x.line_no, [(today() + datetime.timedelta(days=q.delivery_days), x.quantity)])
        if any(d < today() for d, _ in plan):
            raise bad_request("A delivery cannot be due before today.")
        if sum((n for _, n in plan), NIL) != x.quantity:
            raise bad_request(f"The deliveries of {items[x.item_id].name} do not add up to {amount(x.quantity, items[x.item_id].unit)}.")
    no = await new_doc_no(db, t, "PO")
    budget = await money_there(db, ctx, list(items.values()), pr.value)
    if budget and budget.get("problem"):
        raise bad_request(budget["problem"])
    o = InvOrder(tenant_id=t, order_no=no, purchase_no=pr.purchase_no, vendor_id=v.id, vendor_name=v.name, store_id=pr.store_id, route=pr.route, gem_no=p.gem_no if gem else None, ordered_on=today(), amount=pr.value, terms=p.terms,
                 percent_a_week=p.percent_a_week if p.percent_a_week is not None else buying["penaltyPercentAWeek"], most_percent=p.most_percent if p.most_percent is not None else buying["penaltyMostPercent"],
                 head_id=budget["headId"] if budget else None, created_by=ctx.username)
    if budget:
        from app.api.v1.fin.budget import make_commitment
        from app.schemas.fin import CommitmentIn
        theirs = books(ctx)
        if pr.over_budget_reason:  # the Commissioner allowed it when approving
            theirs.roles.add("commissioner")
        c = await make_commitment(db, theirs, CommitmentIn(kind="PURCHASE_ORDER", reference=no, vendor_id=v.id, fund_id=budget["fundId"], account_head_id=budget["headId"], function_id=budget["functionId"], amount=pr.value,
                                                           order_date=today(), description=f"{pr.title} ({pr.purchase_no})", over_budget_reason=pr.over_budget_reason))
        o.commitment_id, o.commitment_no = c.id, c.number
    db.add(o)
    await db.flush()
    for x in lines:
        r = rates[x.id]
        row = InvOrderLine(tenant_id=t, order_id=o.id, line_no=x.line_no, item_id=x.item_id, spec=x.spec, quantity=x.quantity, rate=r.rate, gst_percent=r.gst_percent, amount=with_gst(r.rate, r.gst_percent, x.quantity), received=NIL)
        db.add(row)
        await db.flush()
        for day, n in due_by[x.line_no]:
            db.add(InvOrderDue(tenant_id=t, order_id=o.id, line_id=row.id, due_on=day, first_due_on=day, quantity=n))
    pr.state = "ORDERED"
    first, last = min(d for rows in due_by.values() for d, _ in rows), max(d for rows in due_by.values() for d, _ in rows)
    audit(db, ctx, "ORDER_PLACED", "order", no, None, {"vendor": v.name, "amount": o.amount, "purchase": pr.purchase_no})
    note(db, ctx, "ORDER", no, f"Placed with {v.name}, due by {day_text(last)}" + (f". Its amount is set aside in Finance, {o.commitment_no}" if o.commitment_no else ""))  # no amounts: storekeepers read this
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Ordered from {v.name}, {no}")
    await tell(db, t, v.mobile, f"Order {no} for ₹{commas(o.amount)} is placed with you. Deliver by {day_text(first)}" + (f", the last of it by {day_text(last)}" if last != first else "") + ".", ref=("ORDER", no), once=f"placed:{no}")
    for r, job in (await db.execute(select(InvRequest.request_no, InvRequest.job_title).join(InvRequestLine, InvRequestLine.request_id == InvRequest.id)
                                    .where(InvRequestLine.tenant_id == t, InvRequestLine.purchase_no == pr.purchase_no, InvRequestLine.to_buy > 0).distinct())).all():
        note(db, ctx, "REQUEST", r, f"Ordered from {v.name}, expected by {day_text(last)}")
    await db.flush()
    return o


# ---- following it up ----------------------------------------------------------------------------------------------------

async def settle(db: AsyncSession, ctx: InvContext, o: InvOrder) -> bool:
    """Once nothing more can be billed, Finance lets go of what was set aside and not used."""
    if o.released or not o.commitment_id or o.state in LIVE:
        return False
    rows = (await db.execute(select(InvReceipt.receipt_no, InvReceipt.state, InvReceipt.value).where(InvReceipt.order_id == o.id, InvReceipt.state != "CANCELLED"))).all()
    if any(s == "COUNTED" for _, s, _ in rows):
        return False
    due = [n for n, _, v in rows if v]
    bills = await bills_for(db, ctx.tenant_id, due)
    if any(bills.get(n, {}).get("status") != "PASSED" for n in due):
        return False
    from app.api.v1.fin.budget import release_commitment
    o.released = await release_commitment(db, books(ctx), o.commitment_id, f"{o.order_no}: {STATES[o.state].lower()}")
    await db.flush()
    return o.released


async def cancel_order(db: AsyncSession, ctx: InvContext, o: InvOrder, reason: str) -> None:
    """Only while nothing has come. The purchase opens again, so that another offer can be taken."""
    if o.state != "OPEN" or await db.scalar(select(InvReceipt.id).where(InvReceipt.order_id == o.id, InvReceipt.state != "CANCELLED").limit(1)):
        raise conflict("Goods have come on this order. Close it instead, so that what came is still paid for." if o.state in LIVE else f"{o.order_no} is {STATES[o.state].lower()}.")
    o.state, o.close_reason, o.closed_at = "CANCELLED", reason, utcnow()
    pr = await load_purchase(db, ctx, o.purchase_no, lock=True)
    pr.state, pr.quote_id, pr.choice_reason, pr.decided_by, pr.decided_at, pr.over_budget_reason = "DRAFT", None, None, None, None, None
    await settle(db, ctx, o)
    from .purchase import refresh
    await refresh(db, ctx, pr)
    audit(db, ctx, "ORDER_CANCELLED", "order", o.order_no, None, {"reason": reason, "vendor": o.vendor_name})
    note(db, ctx, "ORDER", o.order_no, f"Cancelled: {reason}")
    note(db, ctx, "PURCHASE", pr.purchase_no, f"{o.order_no} was cancelled: {reason}. Choose another offer")
    v = (await vendors_of(db, ctx.tenant_id, [o.vendor_id])).get(o.vendor_id)
    await tell(db, ctx.tenant_id, v.mobile if v else None, f"Order {o.order_no} is cancelled: {reason}", ref=("ORDER", o.order_no), once=f"cancelled:{o.order_no}")


async def close_order(db: AsyncSession, ctx: InvContext, o: InvOrder, reason: str) -> None:
    """The rest will not come: what came stays and is paid for."""
    if o.state != "PART":
        raise conflict("Nothing has been accepted on this order. Cancel it instead." if o.state == "OPEN" else f"{o.order_no} is {STATES[o.state].lower()}.")
    if await db.scalar(select(InvReceipt.id).where(InvReceipt.order_id == o.id, InvReceipt.state == "COUNTED").limit(1)):
        raise conflict("Goods on this order are still to be inspected.")
    o.state, o.close_reason, o.closed_at = "CLOSED", reason, utcnow()
    await free_requests(db, ctx, o.purchase_no)
    audit(db, ctx, "ORDER_CLOSED", "order", o.order_no, None, {"reason": reason, "vendor": o.vendor_name})
    note(db, ctx, "ORDER", o.order_no, f"Closed before all of it came: {reason}")
    await settle(db, ctx, o)


async def extend_order(db: AsyncSession, ctx: InvContext, o: InvOrder, p: ExtendIn) -> int:
    """More time for what has not come, so that no penalty runs until then."""
    if o.state not in LIVE:
        raise conflict(f"{o.order_no} is {STATES[o.state].lower()}.")
    if p.due_on < today():
        raise bad_request("The new day cannot be in the past.")
    dues, waiting, moved = await dues_of(db, [o.id]), await uninspected(db, [o.id]), 0
    for x in await order_lines(db, o):
        have = x.received + waiting.get(x.id, NIL)
        for due in dues.get(x.id, []):
            have -= due.quantity
            if have < 0 and due.due_on < p.due_on:
                due.due_on, moved = p.due_on, moved + 1
    if not moved:
        raise bad_request("Everything still to come is due after that day already.")
    audit(db, ctx, "ORDER_EXTENDED", "order", o.order_no, None, {"until": p.due_on, "reason": p.reason})
    note(db, ctx, "ORDER", o.order_no, f"More time given, to {day_text(p.due_on)}: {p.reason}")
    v = (await vendors_of(db, ctx.tenant_id, [o.vendor_id])).get(o.vendor_id)
    await tell(db, ctx.tenant_id, v.mobile if v else None, f"Order {o.order_no}: you have until {day_text(p.due_on)} to deliver.", ref=("ORDER", o.order_no))
    await db.flush()
    return moved


async def remind(db: AsyncSession, ctx: InvContext, o: InvOrder, *, nightly: bool = False) -> bool:
    lines, dues = await order_lines(db, o), await dues_of(db, [o.id])
    due = next_due(lines, dues, await uninspected(db, [o.id]))
    if o.state not in LIVE or due is None:
        raise conflict("Nothing is still to come on this order.")
    late = (today() - due).days
    text = (f"Order {o.order_no} was due on {day_text(due)} and is {counted(late, 'day')} late. Deliver at once. A penalty of {qty_text(o.percent_a_week)}% a week applies." if late > 0 else f"Order {o.order_no} is due on {day_text(due)}.")
    v = (await vendors_of(db, ctx.tenant_id, [o.vendor_id])).get(o.vendor_id)
    sent = await tell(db, ctx.tenant_id, v.mobile if v else None, text, ref=("ORDER", o.order_no), once=f"late:{o.order_no}:{due}" if nightly else f"asked:{o.order_no}:{today()}")
    if sent:
        note(db, ctx, "ORDER", o.order_no, f"Reminded {o.vendor_name}" + (f", {counted(late, 'day')} late" if late > 0 else ""))
    return sent


async def follow_up(db: AsyncSession, ctx: InvContext) -> Dict[str, int]:
    """Every night: suppliers who are late are told once for each date missed, and Finance lets go of orders that are over."""
    O, told, released = InvOrder, 0, 0
    rows = (await db.execute(select(O).where(O.tenant_id == ctx.tenant_id, O.state.in_(LIVE)))).scalars().all()
    dues, waiting = await dues_of(db, [o.id for o in rows]), await uninspected(db, [o.id for o in rows])
    for o in rows:
        due = next_due(await order_lines(db, o), dues, waiting)
        if due is not None and due < today() and await remind(db, ctx, o, nightly=True):
            told += 1
            await tell(db, ctx.tenant_id, o.created_by, f"{o.order_no} from {o.vendor_name} was due on {day_text(due)} and has not come.", ref=("ORDER", o.order_no), once=f"late-us:{o.order_no}:{due}")
    for o in (await db.execute(select(O).where(O.tenant_id == ctx.tenant_id, O.state.notin_(LIVE), O.released.is_(False), O.commitment_id.isnot(None)))).scalars().all():
        released += await settle(db, ctx, o)
    return {"late": told, "released": released}


# ---- what the pages read ------------------------------------------------------------------------------------------------

def late_sql():
    """Orders with a delivery date that has passed and is not covered by what has come."""
    X, D, Y, R = InvOrderLine, InvOrderDue, InvReceiptLine, aliased(InvReceipt)
    here = select(func.coalesce(func.sum(Y.counted - Y.extra), 0)).join(R, R.id == Y.receipt_id).where(Y.order_line_id == X.id, R.state == "COUNTED").correlate(X).scalar_subquery()
    asked = select(func.coalesce(func.sum(D.quantity), 0)).where(D.line_id == X.id, D.due_on < today()).correlate(X).scalar_subquery()
    return InvOrder.state.in_(LIVE) & InvOrder.id.in_(select(X.order_id).where(X.received + here < asked))


def _said(o: InvOrder, due: Optional[datetime.date]) -> str:
    return "Here, to be inspected" if o.state in LIVE and due is None else STATES[o.state]


def _view(view: str) -> List[Any]:
    O = InvOrder
    return {"open": [O.state.in_(LIVE)], "late": [late_sql()], "done": [O.state.in_(("DONE", "CLOSED"))], "all": []}.get(view, [])


@router.get("/orders")
async def list_orders(search: Optional[str] = Query(None), view: str = Query("open"), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view", "goods.receive")
    O, X = InvOrder, InvOrderLine
    base = [O.tenant_id == ctx.tenant_id, in_reach(ctx)]
    stmt = select(O).where(*base, *_view(view))
    if search and search.strip():
        like = f"%{search.strip()}%"
        with_item = select(X.order_id).join(InvItem, InvItem.id == X.item_id).where(X.tenant_id == ctx.tenant_id, or_(InvItem.code.ilike(like), InvItem.name.ilike(like)))
        stmt = stmt.where(or_(O.order_no.ilike(like), O.purchase_no.ilike(like), O.vendor_name.ilike(like), O.gem_no.ilike(like), O.id.in_(with_item)))
    found, total = await paginate(db, stmt.order_by(O.ordered_on.desc(), O.order_no.desc()), skip, limit)
    rows = [o for (o,) in found]
    stores, dues, sees = await stores_of(db, ctx.tenant_id), await dues_of(db, [o.id for o in rows]), ctx.can("value.view")
    waiting = await uninspected(db, [o.id for o in rows])
    by: Dict[str, List[InvOrderLine]] = {}
    for x in (await db.execute(select(X).where(X.order_id.in_([o.id for o in rows] or [""])).order_by(X.line_no))).scalars().all():
        by.setdefault(x.order_id, []).append(x)
    items = await items_of(db, ctx.tenant_id, [x.item_id for xs in by.values() for x in xs])
    out = []
    for o in rows:
        lines = by.get(o.id, [])
        due = next_due(lines, dues, waiting) if o.state in LIVE else None
        out.append({"orderNo": o.order_no, "vendorName": o.vendor_name, "purchaseNo": o.purchase_no, "orderedOn": o.ordered_on, "amount": o.amount if sees else None, "store": stores[o.store_id].name if o.store_id in stores else None,
                    "items": len(lines), "first": items[lines[0].item_id].name if lines else "", "share": float(sum((x.received / x.quantity for x in lines), Decimal(0)) / len(lines)) if lines else 0, "dueOn": due,
                    "lateDays": max((today() - due).days, 0) if due else 0, "state": o.state, "stateText": _said(o, due)})
    return {**page(out, total, skip, limit), "counts": {v: await db.scalar(select(func.count(O.id)).where(*base, *_view(v))) or 0 for v in ("open", "late", "done", "all")}}


@router.get("/orders/{no}")
async def get_order(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view", "goods.receive")
    o, t, sees = await load_order(db, ctx, no), ctx.tenant_id, ctx.can("value.view")
    lines, dues, stores = await order_lines(db, o), await dues_of(db, [o.id]), await stores_of(db, t)
    items = await items_of(db, t, [x.item_id for x in lines])
    receipts = (await db.execute(select(InvReceipt).where(InvReceipt.order_id == o.id).order_by(InvReceipt.receipt_no))).scalars().all()
    waiting = await uninspected(db, [o.id])
    bills = await bills_for(db, t, [r.receipt_no for r in receipts]) if receipts else {}
    v, names, store = (await vendors_of(db, t, [o.vendor_id])).get(o.vendor_id), await people(db, [o.created_by]), stores.get(o.store_id)
    due = next_due(lines, dues, waiting) if o.state in LIVE else None
    pr = await db.scalar(select(InvPurchase).where(InvPurchase.tenant_id == t, InvPurchase.purchase_no == o.purchase_no))
    rule = rule_of((await get_setting(db, t, "buying"))["rules"], o.route)
    manage = ctx.can("buy.manage")
    return {
        "orderNo": o.order_no, "purchaseNo": o.purchase_no, "title": pr.title if pr else "", "orderedOn": o.ordered_on, "orderedBy": names.get(o.created_by), "route": rule["name"], "gemNo": o.gem_no, "reference": pr.reference if pr else None,
        "vendor": {"name": o.vendor_name, "number": v.vendor_no if v else None, "address": v.address if v else None, "gstin": v.gstin if v else None, "mobile": v.mobile if v else None},
        "store": store.code if store else None, "storeName": store.name if store else None, "storeAddress": store.address if store else None, "storePhone": store.phone if store else None,
        "amount": o.amount if sees else None, "commitmentNo": o.commitment_no if sees else None, "released": o.released, "terms": o.terms, "percentAWeek": o.percent_a_week, "mostPercent": o.most_percent,
        "state": o.state, "stateText": _said(o, due), "closeReason": o.close_reason, "dueOn": due, "lateDays": max((today() - due).days, 0) if due else 0,
        "lines": [{"lineNo": x.line_no, "code": items[x.item_id].code, "name": items[x.item_id].name, "unit": items[x.item_id].unit, "spec": x.spec, "shelfDays": items[x.item_id].shelf_days, "careNote": items[x.item_id].care_note,
                   "quantity": x.quantity, "received": x.received, "waiting": qty(waiting.get(x.id, 0)), "left": max(qty(x.quantity - x.received - (waiting.get(x.id) or 0)), NIL), "gstPercent": x.gst_percent,
                   **({"rate": x.rate, "amount": x.amount} if sees else {}), "due": [{"on": q.due_on, "firstOn": q.first_due_on, "quantity": q.quantity} for q in dues.get(x.id, [])]} for x in lines],
        "receipts": [{"receiptNo": r.receipt_no, "cameOn": r.came_on, "challanNo": r.challan_no, "state": r.state, "value": r.value if sees else None, "penalty": r.penalty if sees else None, "lateDays": r.late_days,
                      "bill": bills.get(r.receipt_no), "toBill": bool(o.commitment_id and r.value and r.receipt_no not in bills)} for r in receipts],
        "history": await history(db, t, "ORDER", o.order_no),
        "can": {"receive": o.state in LIVE and ctx.can("goods.receive") and any(x.quantity > x.received + (waiting.get(x.id) or 0) for x in lines), "remind": due is not None and manage, "extend": due is not None and manage,
                "cancel": o.state == "OPEN" and manage and not any(r.state != "CANCELLED" for r in receipts), "close": o.state == "PART" and manage and not any(r.state == "COUNTED" for r in receipts)},
    }


async def _of_item(db: AsyncSession, ctx: InvContext, item: InvItem) -> Dict[str, Any]:
    """What an item's page shows about buying it: what is on its way, the last prices, and the contracts."""
    if not ctx.can("buy.view"):
        return {"coming": [], "prices": [], "contracts": []}
    O, X, R, Y, t = InvOrder, InvOrderLine, InvReceipt, InvReceiptLine, ctx.tenant_id
    rows = (await db.execute(select(O, X).join(X, X.order_id == O.id).where(O.tenant_id == t, X.item_id == item.id, O.state.in_(LIVE), X.quantity > X.received).order_by(O.ordered_on))).all()
    dues, waiting = await dues_of(db, [o.id for o, _ in rows]), await uninspected(db, [o.id for o, _ in rows])
    paid = (await db.execute(select(R.came_on, O.vendor_name, O.order_no, X.rate, X.gst_percent, Y.accepted).join(Y, Y.receipt_id == R.id).join(X, X.id == Y.order_line_id).join(O, O.id == R.order_id)
                             .where(R.tenant_id == t, Y.item_id == item.id, R.state == "INSPECTED", Y.accepted > 0).order_by(R.came_on.desc(), R.receipt_no.desc()).limit(8))).all()
    agreed = await contracts_for(db, t, [item.id])
    return {"coming": [{"orderNo": o.order_no, "vendorName": o.vendor_name, "quantity": qty(x.quantity - x.received), "dueOn": next_due([x], dues, waiting), "late": (next_due([x], dues, waiting) or today()) < today()} for o, x in rows],
            "prices": [{"on": on, "vendorName": v, "orderNo": no, "price": with_gst(rate, gst, 1), "quantity": n} for on, v, no, rate, gst, n in paid],
            "contracts": [contract_dict(c, item, v) for c, v in agreed.get(item.id, [])]}


MORE["buying"] = _of_item


# ---- what the pages send ------------------------------------------------------------------------------------------------

@router.post("/purchases/{no}/order", status_code=201)
async def place(no: str, p: OrderIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    o = await place_order(db, ctx, await load_purchase(db, ctx, no, lock=True), p)
    await db.commit()
    return {"orderNo": o.order_no, "message": f"{o.order_no} is placed with {o.vendor_name}." + (f" ₹{commas(o.amount)} is set aside in Finance." if o.commitment_no else "")}


@router.post("/orders/{no}/remind")
async def send_reminder(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    o = await load_order(db, ctx, no, lock=True)
    if not await remind(db, ctx, o):
        raise conflict("They were reminded today already.")
    await db.commit()
    return {"message": f"A reminder to {o.vendor_name} is on its way."}


@router.post("/orders/{no}/extend")
async def extend(no: str, p: ExtendIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    o = await load_order(db, ctx, no, lock=True)
    await extend_order(db, ctx, o, p)
    await db.commit()
    return {"message": f"{o.vendor_name} has until {day_text(p.due_on)}."}


@router.post("/orders/{no}/close")
async def close(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    o = await load_order(db, ctx, no, lock=True)
    await close_order(db, ctx, o, p.reason)
    await db.commit()
    return {"message": f"{o.order_no} is closed. What came on it is still paid for."}


@router.post("/orders/{no}/cancel")
async def cancel(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    o = await load_order(db, ctx, no, lock=True)
    await cancel_order(db, ctx, o, p.reason)
    await db.commit()
    return {"message": f"{o.order_no} is cancelled. {o.purchase_no} is open again."}
