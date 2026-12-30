"""Stock from one store to another (SRS INV-FR-009): sent, on the way, received by somebody else, and any shortage explained and approved."""
import datetime
from typing import Any, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, amount, qty
from app.core.module_kit import bad_request, conflict, counted, not_found, page, paginate, today, utcnow
from app.db.inv_models import InvCorrection, InvItem, InvTransfer, InvTransferLine
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import ArrivedIn, ReasonIn, TransferIn, TransitLossIn

from .common import InvContext, audit, bins_of, get_setting, history, inv_context, items_of, load_bin, load_item, load_store, new_doc_no, note, people, stores_of
from .corrections import AFTER, ask_correction
from .ledger import Why, lock_items, lost_on_the_way, send_away, take_in
from .requests import fill_waiting

router = APIRouter()
STATES = {"SENT": "On the way", "SHORT": "Received short", "RECEIVED": "Received", "CANCELLED": "Called back"}


def _reach(ctx: InvContext):
    T = InvTransfer
    return true() if ctx.store_ids is None else or_(T.from_store_id.in_(ctx.store_ids or {""}), T.to_store_id.in_(ctx.store_ids or {""}))


async def load_transfer(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvTransfer:
    stmt = select(InvTransfer).where(InvTransfer.tenant_id == ctx.tenant_id, InvTransfer.transfer_no == no.strip().upper(), _reach(ctx))
    t = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if t is None:
        raise not_found(f"Transfer {no} was not found.")
    return t


async def _lines(db: AsyncSession, t: InvTransfer) -> List[InvTransferLine]:
    return list((await db.execute(select(InvTransferLine).where(InvTransferLine.transfer_id == t.id).order_by(InvTransferLine.id).execution_options(populate_existing=True))).scalars().all())


def _away(x: InvTransferLine):
    return qty(x.sent - x.received - x.lost)


async def send(db: AsyncSession, ctx: InvContext, p: TransferIn) -> InvTransfer:
    a, b = await load_store(db, ctx, p.from_store), await load_store(db, ctx, p.to_store)
    ctx.ensure_store(a.id)
    if a.id == b.id:
        raise bad_request("Choose two different stores.")
    items = [await load_item(db, ctx, x.item) for x in p.lines]
    if len({i.id for i in items}) < len(items):
        raise bad_request("The same item is there twice. Put it in one line.")
    held = await lock_items(db, ctx, [i.id for i in items])
    t = InvTransfer(tenant_id=ctx.tenant_id, transfer_no=await new_doc_no(db, ctx.tenant_id, "TRF"), from_store_id=a.id, to_store_id=b.id, reason=p.reason, carried_by=p.carried_by, vehicle_no=(p.vehicle_no or "").upper() or None,
                    sent_by=ctx.username, sent_at=utcnow(), due_on=today() + datetime.timedelta(days=(await get_setting(db, ctx.tenant_id, "days"))["transfer"]))
    db.add(t)
    await db.flush()
    for item, x in zip(items, p.lines):
        for part in await send_away(db, ctx, held[item.id], a, x.quantity, Why("TRANSFER", t.transfer_no, note=f"To {b.name}")):
            db.add(InvTransferLine(tenant_id=ctx.tenant_id, transfer_id=t.id, item_id=item.id, from_bin_id=part.bin_id, lot_no=part.lot_no, expires_on=part.expires_on, sent=part.quantity))
    audit(db, ctx, "TRANSFER_SENT", "transfer", t.transfer_no, None, {"from": a.code, "to": b.code, "items": len(items)})
    note(db, ctx, "TRANSFER", t.transfer_no, f"{counted(len(items), 'item')} sent from {a.name} to {b.name}: {p.reason}")
    await db.flush()
    return t


def _restate(t: InvTransfer, lines: Sequence[InvTransferLine]) -> None:
    t.state = "RECEIVED" if all(_away(x) <= 0 for x in lines) else "SHORT"


async def receive(db: AsyncSession, ctx: InvContext, t: InvTransfer, p: ArrivedIn) -> None:
    ctx.ensure_store(t.to_store_id)
    ctx.not_own(t.sent_by, "sent this")
    if t.state not in ("SENT", "SHORT"):
        raise conflict(f"{t.transfer_no} is finished.")
    store = (await stores_of(db, ctx.tenant_id))[t.to_store_id]
    rows = {x.id: x for x in await _lines(db, t)}
    if len({x.line_id for x in p.lines}) < len(p.lines) or not {x.line_id for x in p.lines} <= set(rows):
        raise bad_request("Choose each line of the transfer once.")
    items = await lock_items(db, ctx, [x.item_id for x in rows.values()])
    waiting = await _asked_lost(db, ctx, t)
    short = []
    for x in p.lines:
        row = rows[x.line_id]
        item, left = items[row.item_id], qty(_away(row) - waiting.get(row.id, NIL))
        if x.quantity > left:
            raise bad_request(f"Only {amount(left, item.unit)} of {item.name} is on the way.")
        if x.quantity:
            await take_in(db, ctx, item, store, x.quantity, Why("TRANSFER", t.transfer_no), bin_id=await load_bin(db, ctx, store, x.bin), lot_no=row.lot_no, expires_on=row.expires_on)
        row.received, row.note = qty(row.received + x.quantity), x.note or row.note
        if x.quantity < left:
            short.append(f"{amount(left - x.quantity, item.unit)} of {item.name}" + (f" ({x.note})" if x.note else ""))
    t.received_by, t.received_at = ctx.username, utcnow()
    _restate(t, list(rows.values()))
    audit(db, ctx, "TRANSFER_RECEIVED", "transfer", t.transfer_no, None, {"short": len(short)})
    note(db, ctx, "TRANSFER", t.transfer_no, f"Received at {store.name}" + (f", short of {'; '.join(short)}" if short else ", complete"))
    await db.flush()
    await fill_waiting(db, ctx, list(items))


async def _asked_lost(db: AsyncSession, ctx: InvContext, t: InvTransfer) -> Dict[str, Any]:
    """What already waits for a decision as lost, line by line."""
    C = InvCorrection
    rows = (await db.execute(select(C.line_id, func.sum(C.quantity)).where(C.tenant_id == ctx.tenant_id, C.ref_type == "TRANSFER", C.ref_no == t.transfer_no, C.state == "ASKED").group_by(C.line_id))).all()
    return {i: qty(-n) for i, n in rows}


async def _lost(db: AsyncSession, ctx: InvContext, c: InvCorrection, approved: bool) -> None:
    """A loss on the way was decided."""
    t = await load_transfer(db, ctx, c.ref_no, lock=True)
    if approved:
        lines = await _lines(db, t)
        row = next(x for x in lines if x.id == c.line_id)
        item = (await items_of(db, ctx.tenant_id, [c.item_id]))[c.item_id]
        c.value = -await lost_on_the_way(db, ctx, item, -c.quantity, Why("CORRECTION", c.correction_no, note=f"Lost on the way, {t.transfer_no}"))
        row.lost = qty(row.lost - c.quantity)
        _restate(t, lines)
    note(db, ctx, "TRANSFER", t.transfer_no, f"The shortage was {'approved and written off' if approved else 'not accepted: the goods are still to be found'}")


AFTER["TRANSFER"] = _lost


@router.post("/transfers", status_code=201)
async def send_transfer(p: TransferIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.move")
    t = await send(db, ctx, p)
    await db.commit()
    return {"transferNo": t.transfer_no, "message": f"{t.transfer_no} is on the way."}


@router.post("/transfers/{no}/arrived")
async def arrived(no: str, p: ArrivedIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.move")
    t = await load_transfer(db, ctx, no, lock=True)
    await receive(db, ctx, t, p)
    await db.commit()
    return {"transferNo": t.transfer_no, "state": t.state, "message": f"{t.transfer_no}: {STATES[t.state].lower()}." + (" Say what happened to the rest." if t.state == "SHORT" else "")}


@router.post("/transfers/{no}/lost", status_code=201)
async def report_lost(no: str, p: TransitLossIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("correct.ask")
    t = await load_transfer(db, ctx, no, lock=True)
    if t.state != "SHORT":
        raise conflict("Record what arrived first.")
    row = next((x for x in await _lines(db, t) if x.id == p.line_id), None)
    if row is None:
        raise bad_request("Choose a line of this transfer.")
    item = (await items_of(db, ctx.tenant_id, [row.item_id]))[row.item_id]
    left = qty(_away(row) - (await _asked_lost(db, ctx, t)).get(row.id, NIL))
    if p.quantity > left:
        raise bad_request(f"Only {amount(left, item.unit)} of {item.name} is missing.")
    c = await ask_correction(db, ctx, kind="TRANSIT", item=item, quantity=-p.quantity, reason=p.reason, lot_no=row.lot_no, expires_on=row.expires_on, ref=("TRANSFER", t.transfer_no), line_id=row.id)
    note(db, ctx, "TRANSFER", t.transfer_no, f"{amount(p.quantity, item.unit)} of {item.name} reported lost: {p.reason}")
    await db.commit()
    return {"correctionNo": c.correction_no, "message": f"{c.correction_no} is with {'the Commissioner' if c.needs == 'COMMISSIONER' else 'the stores officer'}."}


@router.post("/transfers/{no}/cancel")
async def call_back(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Before anything has arrived, the goods can go back to the shelves they came from."""
    ctx.require("stock.move")
    t = await load_transfer(db, ctx, no, lock=True)
    ctx.ensure_store(t.from_store_id)
    if t.state != "SENT":
        raise conflict(f"{t.transfer_no} cannot be called back: {STATES[t.state].lower()}.")
    store, lines = (await stores_of(db, ctx.tenant_id))[t.from_store_id], await _lines(db, t)
    items = await lock_items(db, ctx, [x.item_id for x in lines])
    for x in lines:
        await take_in(db, ctx, items[x.item_id], store, x.sent, Why("TRANSFER", t.transfer_no, note="Called back"), bin_id=x.from_bin_id, lot_no=x.lot_no, expires_on=x.expires_on)
    t.state, t.received_by, t.received_at = "CANCELLED", ctx.username, utcnow()
    audit(db, ctx, "TRANSFER_CANCELLED", "transfer", t.transfer_no, None, {"reason": p.reason})
    note(db, ctx, "TRANSFER", t.transfer_no, f"Called back: {p.reason}")
    await db.flush()
    await fill_waiting(db, ctx, list(items))
    await db.commit()
    return {"transferNo": t.transfer_no, "message": f"{t.transfer_no} is back in {store.name}."}


def _dict(t: InvTransfer, stores: Dict, names: Dict[str, str]) -> Dict[str, Any]:
    a, b = stores[t.from_store_id], stores[t.to_store_id]
    return {"transferNo": t.transfer_no, "from": a.code, "fromName": a.name, "to": b.code, "toName": b.name, "state": t.state, "stateText": STATES[t.state], "reason": t.reason, "carriedBy": t.carried_by, "vehicleNo": t.vehicle_no,
            "sentBy": names.get(t.sent_by, t.sent_by), "sentAt": t.sent_at, "dueOn": t.due_on, "late": t.state == "SENT" and t.due_on < today(), "receivedBy": names.get(t.received_by or ""), "receivedAt": t.received_at}


@router.get("/transfers")
async def list_transfers(search: Optional[str] = Query(None), view: str = Query("open"), store: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                         ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: open (on the way or short), late or all."""
    ctx.require("stock.view")
    T = InvTransfer
    base = [T.tenant_id == ctx.tenant_id, _reach(ctx)]
    views = {"open": [T.state.in_(("SENT", "SHORT"))], "late": [T.state == "SENT", T.due_on < today()], "short": [T.state == "SHORT"], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(T).where(*base, *views[view])
    if store:
        sid = (await load_store(db, ctx, store, open_only=False)).id
        stmt = stmt.where(or_(T.from_store_id == sid, T.to_store_id == sid))
    if search and search.strip():
        like = f"%{search.strip()}%"
        has = select(InvTransferLine.transfer_id).join(InvItem, InvItem.id == InvTransferLine.item_id).where(InvTransferLine.tenant_id == ctx.tenant_id, or_(InvItem.name.ilike(like), InvItem.code.ilike(like)))
        stmt = stmt.where(or_(T.transfer_no.ilike(like), T.reason.ilike(like), T.carried_by.ilike(like), T.vehicle_no.ilike(like), T.id.in_(has)))
    rows, total = await paginate(db, stmt.order_by(T.state.not_in(("SENT", "SHORT")), T.sent_at.desc(), T.transfer_no.desc()), skip, limit)
    moved = [t for (t,) in rows]
    lines: Dict[str, List[str]] = {}
    for tid, name, unit, n in (await db.execute(select(InvTransferLine.transfer_id, InvItem.name, InvItem.unit, func.sum(InvTransferLine.sent)).join(InvItem, InvItem.id == InvTransferLine.item_id)
                                                .where(InvTransferLine.transfer_id.in_([t.id for t in moved] or [""])).group_by(InvTransferLine.transfer_id, InvItem.name, InvItem.unit).order_by(InvItem.name))).all():
        lines.setdefault(tid, []).append(f"{name}, {amount(n, unit)}")
    stores, names = await stores_of(db, ctx.tenant_id), await people(db, [u for t in moved for u in (t.sent_by, t.received_by)])
    return {**page([{**_dict(t, stores, names), "items": lines.get(t.id, [])} for t in moved], total, skip, limit),
            "counts": {k: await db.scalar(select(func.count(T.id)).where(*base, *w)) or 0 for k, w in views.items()}}


@router.get("/transfers/{no}")
async def get_transfer(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    t = await load_transfer(db, ctx, no)
    lines = await _lines(db, t)
    items, bins, waiting = await items_of(db, ctx.tenant_id, [x.item_id for x in lines]), await bins_of(db, ctx.tenant_id), await _asked_lost(db, ctx, t)
    here = lambda sid: ctx.store_ids is None or sid in ctx.store_ids  # noqa: E731
    return {**_dict(t, await stores_of(db, ctx.tenant_id), await people(db, [t.sent_by, t.received_by])), "lines": sorted([{
        "id": x.id, "item": items[x.item_id].code, "name": items[x.item_id].name, "unit": items[x.item_id].unit, "fromBin": bins[x.from_bin_id].code if x.from_bin_id in bins else None, "lotNo": x.lot_no or None,
        "expiresOn": x.expires_on, "sent": x.sent, "received": x.received, "lost": x.lost, "missing": _away(x), "askedLost": waiting.get(x.id, NIL), "note": x.note} for x in lines], key=lambda x: x["name"]),
        "history": await history(db, ctx.tenant_id, "TRANSFER", t.transfer_no),
        "may": {"receive": ctx.can("stock.move") and t.state in ("SENT", "SHORT") and here(t.to_store_id) and t.sent_by != ctx.username, "callBack": ctx.can("stock.move") and t.state == "SENT" and here(t.from_store_id),
                "reportLost": ctx.can("correct.ask") and t.state == "SHORT"}}
