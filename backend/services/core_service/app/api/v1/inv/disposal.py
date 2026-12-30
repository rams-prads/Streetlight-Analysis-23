"""
Things no longer of use (SRS INV-FR-015): the stores officer proposes, the condemnation board decides and sets the least each may go for, and it is sold by
auction, handed to an authorised recycler or destroyed. What is proposed is set apart at once. When it leaves, the stock is written out, the money goes to
Finance and assets come off Finance's register.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, amount, money, qty
from app.core.module_kit import bad_request, conflict, counted, day_text, dumps, loads, local_day, not_found, page, paginate, today, utcnow
from app.db.fin_models import FinAsset, FinVoucher
from app.db.inv_care_models import InvDisposal, InvDisposalLine, InvTool
from app.db.inv_models import InvItem, InvStock
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import BoardIn, DisposalIn, DisposalLineIn, LeftIn, ReasonIn, SoldIn

from .common import InvContext, audit, bins_of, get_setting, history, inv_context, items_of, keep_papers, load_store, new_doc_no, note, papers_of, people, stores_of
from .corrections import WAITING_ON, pending_on
from .finance import books, fund_and_function, head_by_code, is_on, need_accounts
from .items import unit_cost
from .ledger import Why, give_out, lock_items, lock_up
from .oversight import QUEUES, count, waiting
from .stores import _place
from .tools import STATES as TOOL_STATES, load_tool, place_of

router = APIRouter()
WAYS = {"AUCTION": "Auction", "RECYCLER": "Authorised recycler", "DESTROY": "Destroyed"}
WHY = {"SURPLUS": "More than needed", "WORN_OUT": "Worn out", "OBSOLETE": "Out of date", "SCRAP": "Scrap", "EXPIRED": "Past its last day"}
STATES = {"ASKED": "Before the board", "APPROVED": "To be sold", "SOLD": "Sold, still here", "DONE": "Gone", "REFUSED": "Refused", "STOPPED": "Stopped"}
OPEN = ("ASKED", "APPROVED", "SOLD")


async def _promised(db: AsyncSession, row: InvStock) -> Decimal:
    """Stock on this shelf that belongs to an open disposal."""
    X, D = InvDisposalLine, InvDisposal
    return qty(await db.scalar(select(func.sum(X.quantity)).join(D, D.id == X.disposal_id).where(X.tenant_id == row.tenant_id, D.state.in_(OPEN), X.tool_no.is_(None), X.item_id == row.item_id, X.store_id == row.store_id,
                                                                                             X.bin_id == row.bin_id, X.lot_no == row.lot_no)) or 0)


async def load_disposal(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvDisposal:
    stmt = select(InvDisposal).where(InvDisposal.tenant_id == ctx.tenant_id, InvDisposal.disposal_no == no.strip().upper())
    d = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if d is None:
        raise not_found(f"Disposal {no} was not found.")
    return d


async def lines_of(db: AsyncSession, d: InvDisposal) -> List[InvDisposalLine]:
    return list((await db.execute(select(InvDisposalLine).where(InvDisposalLine.disposal_id == d.id).order_by(InvDisposalLine.line_no).execution_options(populate_existing=True))).scalars().all())


async def _way_fits(db: AsyncSession, ctx: InvContext, way: str, items: List[InvItem]) -> None:
    """Hazardous waste and the kinds the city names go to somebody who is allowed to handle them."""
    if way != "AUCTION":
        return
    only = (await get_setting(db, ctx.tenant_id, "disposal"))["recyclerOnly"]
    bad = next((i for i in items if i.hazardous or i.category in only), None)
    if bad is not None:
        raise bad_request(f"{bad.name} cannot be auctioned. It goes to an authorised recycler, or is destroyed by one.")


# ---- the proposal -----------------------------------------------------------------------------------------------------------

async def _add_line(db: AsyncSession, ctx: InvContext, d: InvDisposal, n: int, x: DisposalLineIn) -> Optional[InvItem]:
    line = InvDisposalLine(tenant_id=ctx.tenant_id, disposal_id=d.id, line_no=n, reserve=money(x.reserve), quantity=Decimal(1))
    item: Optional[InvItem] = None
    if x.stock_id:
        from .requests import trim_holds
        row, item, store = await _place(db, ctx, x.stock_id)
        if row.state == "TOOL":
            raise bad_request(f"{item.name} here has a number of its own. Choose it among the tools.")
        free = row.quantity if row.state == "GOOD" else qty(row.quantity - await pending_on(db, row))
        if x.quantity > free:
            raise bad_request(f"Only {amount(max(free, NIL), item.unit)} of {item.name} lies there" + (" that does not already wait for a decision." if row.state == "LOCKED" else "."))
        line.was, line.item_id, line.store_id, line.bin_id, line.lot_no, line.expires_on = row.state, item.id, store.id, row.bin_id, row.lot_no, row.expires_on
        line.name, line.unit, line.quantity, line.book_value = item.name, item.unit, qty(x.quantity), money(unit_cost(item) * x.quantity)
        if row.state == "GOOD":
            await lock_up(db, ctx, item, row, x.quantity, f"To be disposed of, {d.disposal_no}", Why("DISPOSAL", d.disposal_no, note=d.title))
            await trim_holds(db, ctx, item, store)
    elif x.tool_no:
        t = await load_tool(db, ctx, x.tool_no, lock=True)
        if t.state not in ("IN", "REPAIR"):
            raise bad_request(f"{t.tool_no} cannot be disposed of now. {TOOL_STATES[t.state]}.")
        item = (await lock_items(db, ctx, [t.item_id]))[t.item_id]
        line.was, t.state = t.state, "SELL"
        line.item_id, line.store_id, line.bin_id, line.lot_no, line.tool_no, line.name, line.unit, line.book_value = item.id, t.store_id, t.bin_id, t.lot_no, t.tool_no, item.name, item.unit, unit_cost(item)
        note(db, ctx, "TOOL", t.tool_no, f"Put up for disposal, {d.disposal_no}")
    else:
        if not await is_on(db, ctx):
            raise bad_request("Assets are in Finance’s register, and Finance is not connected.")
        from app.api.v1.fin.assets import _ready
        asset, _, standing = await _ready(db, books(ctx), x.asset_id)
        other = await db.scalar(select(InvDisposal.disposal_no).join(InvDisposalLine, InvDisposalLine.disposal_id == InvDisposal.id).where(InvDisposalLine.asset_id == asset.id, InvDisposal.state.in_(OPEN)).limit(1))
        if other:
            raise conflict(f"{asset.asset_no} is on {other} already.")
        line.asset_id, line.asset_no, line.name, line.book_value = asset.id, asset.asset_no, asset.name, money(standing["value"])
    db.add(line)
    await db.flush()
    return item


async def propose_disposal(db: AsyncSession, ctx: InvContext, p: DisposalIn) -> InvDisposal:
    d = InvDisposal(tenant_id=ctx.tenant_id, disposal_no=await new_doc_no(db, ctx.tenant_id, "DSP"), title=p.title, why=p.why, reason=p.reason, way=p.way, asked_by=ctx.username, asked_at=utcnow())
    db.add(d)
    await db.flush()
    items = [await _add_line(db, ctx, d, n, x) for n, x in enumerate(p.lines, start=1)]
    await _way_fits(db, ctx, p.way, [i for i in items if i is not None])
    keep_papers(db, ctx, "DISPOSAL", d.disposal_no, p.papers, "Photo or report")
    note(db, ctx, "DISPOSAL", d.disposal_no, f"Proposed: {p.reason}")
    audit(db, ctx, "DISPOSAL_PROPOSED", "disposal", d.disposal_no, None, {"title": p.title, "lines": len(p.lines), "way": WAYS[p.way]})
    await db.flush()
    return d


@router.post("/disposals", status_code=201)
async def create_disposal(p: DisposalIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("disposal.propose")
    d = await propose_disposal(db, ctx, p)
    await db.commit()
    return {"disposalNo": d.disposal_no, "message": f"{d.disposal_no} is before the board. Nothing on it can be given out."}


async def _put_all_back(db: AsyncSession, ctx: InvContext, d: InvDisposal) -> None:
    """What was good stock is good stock again; what was set apart before stays set apart."""
    from .requests import fill_waiting
    lines = [x for x in await lines_of(db, d) if x.item_id]
    items = await lock_items(db, ctx, [x.item_id for x in lines]) if lines else {}
    S = InvStock
    for x in lines:
        if x.tool_no:
            t = await load_tool(db, ctx, x.tool_no, lock=True)
            t.state = x.was if x.was in ("IN", "REPAIR") else "IN"
            note(db, ctx, "TOOL", t.tool_no, f"Not disposed of, {d.disposal_no}")
        elif x.was == "GOOD":
            row = await db.scalar(select(S).where(S.store_id == x.store_id, S.item_id == x.item_id, S.bin_id == x.bin_id, S.lot_no == x.lot_no, S.state == "LOCKED").with_for_update().execution_options(populate_existing=True))
            if row is not None and row.quantity > 0:  # a count may have found less meanwhile
                await lock_up(db, ctx, items[x.item_id], row, min(x.quantity, row.quantity), "", Why("DISPOSAL", d.disposal_no, note="Not disposed of"), unlock=True)
    await db.flush()
    if items:
        await fill_waiting(db, ctx, list(items))


# ---- the board --------------------------------------------------------------------------------------------------------------

async def decide_disposal(db: AsyncSession, ctx: InvContext, d: InvDisposal, p: BoardIn) -> None:
    """Also used again after an auction that brought no fair offer: the board may set lower values, or choose another way."""
    if d.state not in ("ASKED", "APPROVED"):
        raise conflict(f"{d.disposal_no}: {STATES[d.state].lower()}.")
    ctx.not_own(d.asked_by, "proposed this")
    again = d.state == "APPROVED"
    if p.approve:
        need = int((await get_setting(db, ctx.tenant_id, "disposal"))["boardMembers"])
        names = {m.name.strip().lower() for m in p.members}
        if len(names) < need:
            raise bad_request(f"The board has {counted(need, 'member')}. Name each of them.")
        if not p.met_on or p.met_on > today() or p.met_on < local_day(d.asked_at):
            raise bad_request("Give the day the board met: not before the proposal, and not after today.")
        lines = {x.line_no: x for x in await lines_of(db, d)}
        for r in p.lines:
            if r.line_no not in lines:
                raise bad_request("A line of the board’s decision is not on the proposal.")
            lines[r.line_no].reserve = money(r.reserve)
        way = p.way or d.way
        await _way_fits(db, ctx, way, list((await items_of(db, ctx.tenant_id, [x.item_id for x in lines.values() if x.item_id])).values()))
        if way == "DESTROY":
            for x in lines.values():
                x.reserve = ZERO
        d.way, d.met_on, d.board_json = way, p.met_on, dumps([m.model_dump() for m in p.members])
        keep_papers(db, ctx, "DISPOSAL", d.disposal_no, p.papers, "Board minutes")
    d.state, d.decided_by, d.decided_at, d.decide_note = "APPROVED" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    if not p.approve:
        await _put_all_back(db, ctx, d)
    text = f"{'Decided again' if again else 'Approved'} by the board of {day_text(p.met_on)}: {WAYS[d.way].lower()}" if p.approve else f"Refused: {p.note}"
    note(db, ctx, "DISPOSAL", d.disposal_no, text + (f". {p.note}" if p.approve and p.note else ""))
    audit(db, ctx, "DISPOSAL_DECIDED", "disposal", d.disposal_no, None, {"approve": p.approve, "note": p.note, "way": WAYS[d.way]})
    await db.flush()


@router.post("/disposals/{no}/decide")
async def decide(no: str, p: BoardIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("disposal.decide")
    d = await load_disposal(db, ctx, no, lock=True)
    await decide_disposal(db, ctx, d, p)
    await db.commit()
    return {"state": d.state, "message": f"{d.disposal_no} is {'approved' if p.approve else 'refused, and everything is back where it was'}."}


# ---- the sale, and leaving --------------------------------------------------------------------------------------------------

async def record_sale(db: AsyncSession, ctx: InvContext, d: InvDisposal, p: SoldIn) -> None:
    if d.state != "APPROVED" or d.way == "DESTROY":
        raise conflict(f"{d.disposal_no}: {'it is to be destroyed, not sold' if d.state == 'APPROVED' else STATES[d.state].lower()}.")
    if p.sold_on > today() or p.sold_on < d.met_on:
        raise bad_request("The day of the sale is after the board met, and not after today.")
    if d.way == "RECYCLER":
        if not p.buyer_permit or not p.permit_until:
            raise bad_request("Give the number of the recycler’s authorisation and the day it runs until.")
        if p.permit_until < p.sold_on:
            raise bad_request(f"The recycler’s authorisation ended on {day_text(p.permit_until)}.")
    lines, got = await lines_of(db, d), {x.line_no: money(x.amount) for x in p.lines}
    if set(got) != {x.line_no for x in lines} or len(got) < len(p.lines):
        raise bad_request("Give the amount for every line once.")
    low = next((x for x in lines if got[x.line_no] < x.reserve), None)
    if low is not None:
        raise bad_request(f"{low.name} may not go below ₹{low.reserve:,.2f}. Only the board can set a lower value.")
    for x in lines:
        x.sold_for = got[x.line_no]
    d.state, d.sale_ref, d.sold_on, d.buyer, d.buyer_permit, d.permit_until, d.amount, d.sold_by = "SOLD", p.sale_ref, p.sold_on, p.buyer, p.buyer_permit, p.permit_until, sum(got.values(), ZERO), ctx.username
    keep_papers(db, ctx, "DISPOSAL", d.disposal_no, p.papers, "Sale papers")
    note(db, ctx, "DISPOSAL", d.disposal_no, f"Sold to {p.buyer} on {day_text(p.sold_on)}, {p.sale_ref}")
    audit(db, ctx, "DISPOSAL_SOLD", "disposal", d.disposal_no, None, {"buyer": p.buyer, "reference": p.sale_ref})
    await db.flush()


@router.post("/disposals/{no}/sold")
async def sold(no: str, p: SoldIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("disposal.propose")
    d = await load_disposal(db, ctx, no, lock=True)
    await record_sale(db, ctx, d, p)
    await db.commit()
    return {"message": f"The sale is recorded. {'It may leave once it is paid.' if d.amount else 'It may leave.'}"}


async def let_go(db: AsyncSession, ctx: InvContext, d: InvDisposal, p: LeftIn) -> None:
    ready = d.state == "SOLD" or (d.state == "APPROVED" and d.way == "DESTROY")
    if not ready:
        raise conflict(f"{d.disposal_no}: {STATES[d.state].lower()}.")
    start = d.sold_on or d.met_on
    if p.left_on > today() or p.left_on < start:
        raise bad_request(f"The day it left is from {day_text(start)} to today.")
    if d.way != "AUCTION" and not p.certificate_no:
        raise bad_request("Give the number of the certificate for its safe handling.")
    if d.amount and not (p.paid_ref and p.paid_on):
        raise bad_request("Nothing leaves before it is paid. Give the receipt’s number and day.")
    if p.paid_on and (p.paid_on > p.left_on or p.paid_on < start):
        raise bad_request("It is paid after the sale and before it leaves.")
    lines, stores = await lines_of(db, d), await stores_of(db, ctx.tenant_id)
    stock = [x for x in lines if x.item_id]
    items = await lock_items(db, ctx, [x.item_id for x in stock]) if stock else {}
    for x in stock:
        t = await load_tool(db, ctx, x.tool_no, lock=True) if x.tool_no else None
        if t is not None:
            await place_of(db, t)
        taken = await give_out(db, ctx, items[x.item_id], stores[x.store_id], x.quantity, Why("DISPOSAL", d.disposal_no, note=d.title), kind="DISPOSAL", state="TOOL" if t is not None else "LOCKED", bin_id=x.bin_id, lot_no=x.lot_no, any_date=True)
        x.cost = sum((k.value for k in taken), ZERO)
        if t is not None:
            t.state, t.condition = "GONE", f"Disposed of, {d.disposal_no}"
            note(db, ctx, "TOOL", t.tool_no, f"Disposed of, {d.disposal_no}")
    await _to_finance(db, ctx, d, p, lines)
    d.state, d.paid_ref, d.paid_on, d.left_on, d.vehicle_no, d.certificate_no, d.done_by, d.done_at = "DONE", p.paid_ref, p.paid_on, p.left_on, p.vehicle_no, p.certificate_no, ctx.username, utcnow()
    keep_papers(db, ctx, "DISPOSAL", d.disposal_no, p.papers, "Gate pass or certificate")
    note(db, ctx, "DISPOSAL", d.disposal_no, f"Left on {day_text(p.left_on)}" + (f" in {p.vehicle_no}" if p.vehicle_no else "") + (f", certificate {p.certificate_no}" if p.certificate_no else ""))
    audit(db, ctx, "DISPOSAL_DONE", "disposal", d.disposal_no, None, {"title": d.title, "leftOn": p.left_on})
    await db.flush()


async def _to_finance(db: AsyncSession, ctx: InvContext, d: InvDisposal, p: LeftIn, lines: List[InvDisposalLine]) -> None:
    """The money for stock as one receipt; each asset by its own voucher, with its gain or loss. All wait for the accounts officer."""
    assets, money_in = [x for x in lines if x.asset_id], sum((x.sold_for for x in lines if x.item_id), ZERO)
    if not await is_on(db, ctx):
        if assets:
            raise bad_request("Finance is not connected, so its assets cannot be taken off the register.")
        return
    if not assets and not money_in:
        return
    from app.api.v1.fin.assets import dispose_asset
    from app.api.v1.fin.links import entry, propose
    from app.schemas.fin import DisposeIn
    names = await get_setting(db, ctx.tenant_id, "accounts")
    bank = need_accounts(await head_by_code(db, ctx.tenant_id, names["bank"]), "the bank account") if d.amount else None
    if money_in:
        income = need_accounts(await head_by_code(db, ctx.tenant_id, names["scrapIncome"]), "the account for scrap sales")
        fund, function = await fund_and_function(db, ctx)
        need_accounts(fund and function, "the fund and function")
        made = await propose(db, books(ctx), source="STOCK", kind="RECEIPT", fund_id=fund.id, when=p.paid_on, narration=f"Sale of {d.title} to {d.buyer}, {d.sale_ref}, receipt {p.paid_ref}", reference=d.disposal_no,
                             lines=[entry(bank.id, function.id, debit=money_in), entry(income.id, function.id, credit=money_in)])
        d.voucher_id = made.id
    for x in assets:
        _, made = await dispose_asset(db, books(ctx), x.asset_id, DisposeIn(disposal_date=p.left_on, proceeds=x.sold_for, money_head_id=bank.id if bank and x.sold_for else None, reason=f"{d.disposal_no}, {WHY[d.why].lower()}"))
        x.voucher_id, x.cost = made.id, x.book_value


@router.post("/disposals/{no}/left")
async def left(no: str, p: LeftIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("disposal.propose")
    d = await load_disposal(db, ctx, no, lock=True)
    await let_go(db, ctx, d, p)
    await db.commit()
    return {"message": f"{d.disposal_no} is done."}


@router.post("/disposals/{no}/stop")
async def stop(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Before it is sold. After that the buyer has a right to it."""
    ctx.require("disposal.propose")
    d = await load_disposal(db, ctx, no, lock=True)
    if d.state not in ("ASKED", "APPROVED"):
        raise conflict(f"{d.disposal_no}: {STATES[d.state].lower()}.")
    d.state, d.stop_reason = "STOPPED", p.reason
    await _put_all_back(db, ctx, d)
    note(db, ctx, "DISPOSAL", d.disposal_no, f"Stopped: {p.reason}")
    audit(db, ctx, "DISPOSAL_STOPPED", "disposal", d.disposal_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": f"{d.disposal_no} is stopped, and everything is back where it was."}


# ---- reading ----------------------------------------------------------------------------------------------------------------

@router.get("/disposals/setup")
async def disposal_setup(ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("disposal.view")
    rule = await get_setting(db, ctx.tenant_id, "disposal")
    return {"why": [{"value": k, "text": v} for k, v in WHY.items()], "ways": [{"value": k, "text": v} for k, v in WAYS.items()], "boardMembers": rule["boardMembers"], "assets": await is_on(db, ctx)}


@router.get("/disposals/choices")
async def disposal_choices(kind: str = Query("STOCK"), search: Optional[str] = Query(None), store: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context),
                           db: AsyncSession = Depends(get_read_db)):
    """What can be put on a proposal. `kind`: STOCK, TOOL or ASSET. Stock set apart comes first."""
    ctx.require("disposal.propose")
    word, only = f"%{(search or '').strip()}%", (await get_setting(db, ctx.tenant_id, "disposal"))["recyclerOnly"]
    where = (await load_store(db, ctx, store, open_only=False)).id if store else None
    stores, bins, I = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), InvItem
    if kind == "STOCK":
        S = InvStock
        stmt = select(S, I).join(I, I.id == S.item_id).where(S.tenant_id == ctx.tenant_id, S.quantity > 0, S.state != "TOOL", or_(I.name.ilike(word), I.code.ilike(word), S.lot_no.ilike(word)), *([S.store_id == where] if where else []))
        rows, total = await paginate(db, stmt.order_by(S.state != "LOCKED", I.name, S.store_id, S.lot_no), skip, limit)
        free = {s.id: s.quantity if s.state == "GOOD" else max(qty(s.quantity - await pending_on(db, s)), NIL) for s, _ in rows}
        return page([{"stockId": s.id, "name": i.name, "code": i.code, "unit": i.unit, "place": stores[s.store_id].name + (f", shelf {bins[s.bin_id].code}" if s.bin_id in bins else ""), "lotNo": s.lot_no or None, "expiresOn": s.expires_on,
                      "apart": s.state == "LOCKED", "free": free[s.id], "each": unit_cost(i), "noAuction": bool(i.hazardous or i.category in only)} for s, i in rows], total, skip, limit)
    if kind == "TOOL":
        T = InvTool
        stmt = select(T, I).join(I, I.id == T.item_id).where(T.tenant_id == ctx.tenant_id, T.state.in_(("IN", "REPAIR")), or_(I.name.ilike(word), T.tool_no.ilike(word), T.serial_no.ilike(word)), *([T.store_id == where] if where else []))
        rows, total = await paginate(db, stmt.order_by(T.state != "REPAIR", I.name, T.tool_no), skip, limit)
        return page([{"toolNo": t.tool_no, "name": i.name, "code": i.code, "unit": i.unit, "place": stores[t.store_id].name, "apart": t.state == "REPAIR", "free": Decimal(1), "each": unit_cost(i), "noAuction": bool(i.hazardous or i.category in only)}
                     for t, i in rows], total, skip, limit)
    if kind != "ASSET":
        raise bad_request("Choose stock, tools or assets.")
    if not await is_on(db, ctx):
        return page([], 0, skip, limit)
    from app.api.v1.fin.assets import _events, _standing
    A, X, D = FinAsset, InvDisposalLine, InvDisposal
    busy = select(X.asset_id).join(D, D.id == X.disposal_id).where(X.tenant_id == ctx.tenant_id, X.asset_id.is_not(None), D.state.in_(OPEN))
    rows = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.id.not_in(busy), or_(A.name.ilike(word), A.asset_no.ilike(word), A.location.ilike(word))).order_by(A.asset_no))).scalars().all()
    events, vouchers = await _events(db, ctx.tenant_id, [a.id for a in rows])
    mine: Dict[str, List[Any]] = {}
    for e in events:
        mine.setdefault(e.asset_id, []).append(e)
    ready = [(a, s) for a in rows for s in [_standing(mine.get(a.id, []), vouchers)] if s["status"] == "IN_USE" and not s["waiting"]]
    return page([{"assetId": a.id, "name": a.name, "code": a.asset_no, "unit": None, "place": a.location, "apart": False, "free": Decimal(1), "each": money(s["value"]), "noAuction": False} for a, s in ready[skip:skip + limit]], len(ready), skip, limit)


def _dict(d: InvDisposal, sums: Any, names: Dict[str, str]) -> Dict[str, Any]:
    n, book, reserve, cost = sums
    return {"disposalNo": d.disposal_no, "title": d.title, "why": d.why, "whyText": WHY[d.why], "way": d.way, "wayText": WAYS[d.way], "state": d.state, "stateText": "To be destroyed" if d.state == "APPROVED" and d.way == "DESTROY" else STATES[d.state],
            "lines": n, "bookValue": money(book), "reserve": money(reserve), "amount": d.amount if d.sold_on else None, "cost": money(cost) if d.state == "DONE" else None, "askedBy": names.get(d.asked_by, d.asked_by), "askedAt": d.asked_at, "buyer": d.buyer,
            "soldOn": d.sold_on, "leftOn": d.left_on}


@router.get("/disposals")
async def list_disposals(search: Optional[str] = Query(None), view: str = Query("all"), way: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context),
                         db: AsyncSession = Depends(get_read_db)):
    """`view`: decide (before the board), finish (decided or sold, still here), done, closed (refused or stopped) or all."""
    ctx.require("disposal.view")
    D, X = InvDisposal, InvDisposalLine
    views = {"decide": [D.state == "ASKED"], "finish": [D.state.in_(("APPROVED", "SOLD"))], "done": [D.state == "DONE"], "closed": [D.state.in_(("REFUSED", "STOPPED"))], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    base = [D.tenant_id == ctx.tenant_id]
    stmt = select(D).where(*base, *views[view])
    if way:
        stmt = stmt.where(D.way == way.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(D.disposal_no.ilike(like), D.title.ilike(like), D.buyer.ilike(like), D.id.in_(select(X.disposal_id).where(X.tenant_id == ctx.tenant_id, or_(X.name.ilike(like), X.tool_no.ilike(like), X.asset_no.ilike(like))))))
    rows, total = await paginate(db, stmt.order_by(D.asked_at.desc(), D.disposal_no.desc()), skip, limit)
    sums = {i: rest for i, *rest in (await db.execute(select(X.disposal_id, func.count(X.id), func.sum(X.book_value), func.sum(X.reserve), func.sum(func.coalesce(X.cost, 0))).where(X.disposal_id.in_([d.id for (d,) in rows] or [""]))
                                                      .group_by(X.disposal_id))).all()}
    names = await people(db, [d.asked_by for (d,) in rows])
    return {**page([_dict(d, sums.get(d.id, (0, 0, 0, 0)), names) for (d,) in rows], total, skip, limit), "counts": {k: await count(db, D.id, *base, *w) for k, w in views.items()}}


@router.get("/disposals/{no}")
async def get_disposal(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("disposal.view")
    d = await load_disposal(db, ctx, no)
    lines, stores, bins = await lines_of(db, d), await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id)
    items, only = await items_of(db, ctx.tenant_id, [x.item_id for x in lines if x.item_id]), (await get_setting(db, ctx.tenant_id, "disposal"))["recyclerOnly"]
    names = await people(db, [d.asked_by, d.decided_by, d.sold_by, d.done_by])
    slips = {v.id: v for v in (await db.execute(select(FinVoucher).where(FinVoucher.id.in_([v for v in [d.voucher_id] + [x.voucher_id for x in lines] if v] or [""])))).scalars().all()}
    said = lambda i: {"no": slips[i].voucher_no or slips[i].draft_no, "state": slips[i].status} if i in slips else None  # noqa: E731
    sums = (len(lines), sum((x.book_value for x in lines), ZERO), sum((x.reserve for x in lines), ZERO), sum((x.cost or ZERO for x in lines), ZERO))
    works, own = ctx.can("disposal.propose"), d.asked_by == ctx.username
    return {**_dict(d, sums, names), "reason": d.reason, "items": [
        {"lineNo": x.line_no, "kind": "ASSET" if x.asset_id else "TOOL" if x.tool_no else "STOCK", "no": x.asset_no or x.tool_no or items[x.item_id].code, "name": x.name, "unit": x.unit, "quantity": x.quantity,
         "place": (stores[x.store_id].name + (f", shelf {bins[x.bin_id].code}" if x.bin_id in bins else "")) if x.store_id in stores else None, "lotNo": x.lot_no or None, "expiresOn": x.expires_on, "bookValue": x.book_value, "reserve": x.reserve,
         "soldFor": x.sold_for if d.sold_on else None, "cost": x.cost, "voucher": said(x.voucher_id), "noAuction": bool(x.item_id and (items[x.item_id].hazardous or items[x.item_id].category in only))} for x in lines],
            "board": loads(d.board_json, []), "metOn": d.met_on, "decidedBy": names.get(d.decided_by or ""), "decidedAt": d.decided_at, "decideNote": d.decide_note, "saleRef": d.sale_ref, "buyerPermit": d.buyer_permit, "permitUntil": d.permit_until,
            "soldBy": names.get(d.sold_by or ""), "paidRef": d.paid_ref, "paidOn": d.paid_on, "vehicleNo": d.vehicle_no, "certificateNo": d.certificate_no, "doneBy": names.get(d.done_by or ""), "stopReason": d.stop_reason, "voucher": said(d.voucher_id),
            "papers": await papers_of(db, ctx.tenant_id, "DISPOSAL", d.disposal_no), "history": await history(db, ctx.tenant_id, "DISPOSAL", d.disposal_no),
            "may": {"decide": ctx.can("disposal.decide") and d.state in ("ASKED", "APPROVED") and not own, "sell": works and d.state == "APPROVED" and d.way != "DESTROY", "leave": works and (d.state == "SOLD" or (d.state == "APPROVED" and d.way == "DESTROY")),
                    "stop": works and d.state in ("ASKED", "APPROVED")}}


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    D, out = InvDisposal, []
    if ctx.can("disposal.decide"):
        out += waiting("disposals", "decide", "Disposals before the board", await count(db, D.id, D.tenant_id == ctx.tenant_id, D.state == "ASKED"))
    if ctx.can("disposal.propose"):
        late = datetime.timedelta(days=30)
        here = [D.tenant_id == ctx.tenant_id, D.state.in_(("APPROVED", "SOLD"))]
        out += waiting("disposals", "finish", "Disposals to finish", await count(db, D.id, *here), await count(db, D.id, *here, D.decided_at < utcnow() - late))
    return out


WAITING_ON.append(_promised)
QUEUES.append(_waiting)
