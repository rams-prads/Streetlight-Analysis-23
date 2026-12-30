"""
Every change of stock goes through here and nowhere else (SRS INV-FR-010). A movement locks its item, checks what is free, works out what it is worth,
writes itself down and tells Finance. The item carries what the whole city holds; inv_stock says where it lies; the two always add up.
"""
import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, amount, fifo, money, qty, share
from app.core.module_kit import bad_request, conflict, today, utcnow
from app.db.inv_models import InvHold, InvItem, InvLayer, InvMove, InvStock, InvStore

from .common import InvContext, get_setting, next_number


@dataclass
class Why:
    """What a movement is for."""
    ref_type: str
    ref_no: str
    department: Optional[str] = None
    function: Optional[str] = None
    job_type: Optional[str] = None
    job_ref: Optional[str] = None
    note: Optional[str] = None


@dataclass
class Taken:
    """Part of what left a store: from which shelf and lot, and what it was worth."""
    bin_id: str
    lot_no: str
    expires_on: Optional[datetime.date]
    since: datetime.date
    quantity: Decimal
    value: Decimal


async def lock_items(db: AsyncSession, ctx: InvContext, ids: Iterable[str]) -> Dict[str, InvItem]:
    """Holds the items until the end of this piece of work, always in the same order, and reads them afresh. The update first makes SQLite take its lock too."""
    ids = sorted(set(ids))
    await db.execute(update(InvItem).where(InvItem.tenant_id == ctx.tenant_id, InvItem.id.in_(ids or [""])).values(last_move_at=utcnow()).execution_options(synchronize_session=False))
    rows = (await db.execute(select(InvItem).where(InvItem.tenant_id == ctx.tenant_id, InvItem.id.in_(ids or [""])).order_by(InvItem.id).with_for_update()
                             .execution_options(populate_existing=True))).scalars().all()
    return {i.id: i for i in rows}


async def _method(db: AsyncSession, ctx: InvContext) -> str:
    if "valuation" not in ctx.extra:
        ctx.extra["valuation"] = (await get_setting(db, ctx.tenant_id, "valuation"))["method"]
    return ctx.extra["valuation"]


async def _layers(db: AsyncSession, item: InvItem) -> List[InvLayer]:
    """The receipts still on hand. A city that has just changed to first in, first out starts with one layer holding what there is."""
    rows = (await db.execute(select(InvLayer).where(InvLayer.item_id == item.id).order_by(InvLayer.number).with_for_update())).scalars().all()
    if sum((r.quantity for r in rows), NIL) != item.held_qty or sum((r.value for r in rows), ZERO) != item.held_value:
        await db.execute(delete(InvLayer).where(InvLayer.item_id == item.id))
        rows = []
        if item.held_qty > 0:
            rows = [InvLayer(tenant_id=item.tenant_id, item_id=item.id, number=0, reference="What was held", quantity=item.held_qty, value=item.held_value)]
            db.add_all(rows)
        await db.flush()
    return list(rows)


async def _worth(db: AsyncSession, ctx: InvContext, item: InvItem, quantity: Decimal) -> Decimal:
    """What a quantity leaving the city's stock is worth, taken out of the layers when it is first in, first out."""
    if await _method(db, ctx) != "FIFO":
        return share(item.held_value, item.held_qty, quantity)
    layers, total = await _layers(db, item), ZERO
    for layer, (gone, value) in zip(layers, fifo([(x.quantity, x.value) for x in layers], quantity)):
        layer.quantity, layer.value = qty(layer.quantity - gone), money(layer.value - value)
        total += value
        if layer.quantity <= 0:
            await db.delete(layer)
    await db.flush()
    return total


async def _write(db: AsyncSession, ctx: InvContext, item: InvItem, kind: str, store_id: Optional[str], quantity: Decimal, value: Decimal, why: Why, *, bin_id: str = "",
                 lot_no: str = "", expires_on: Optional[datetime.date] = None, finance: bool = True) -> InvMove:
    move = InvMove(tenant_id=ctx.tenant_id, number=await next_number(db, ctx.tenant_id, "move"), moved_on=today(), kind=kind, item_id=item.id, store_id=store_id, bin_id=bin_id, lot_no=lot_no,
                   expires_on=expires_on, quantity=quantity, value=value, ref_type=why.ref_type, ref_no=why.ref_no, department=why.department, function_code=why.function, job_type=why.job_type,
                   job_ref=why.job_ref, note=(why.note or "")[:300] or None, created_by=ctx.username, created_at=utcnow())
    db.add(move)
    item.last_move_at = utcnow()
    if finance and value:
        from .finance import send_move
        await db.flush()
        move.fin_move_id = await send_move(db, ctx, item, move)
    return move


async def _put(db: AsyncSession, ctx: InvContext, item: InvItem, store_id: str, quantity: Decimal, *, bin_id: str, lot_no: str, expires_on: Optional[datetime.date], state: str,
               since: Optional[datetime.date] = None, locked_for: Optional[str] = None) -> InvStock:
    row = await db.scalar(select(InvStock).where(InvStock.store_id == store_id, InvStock.item_id == item.id, InvStock.bin_id == bin_id, InvStock.lot_no == lot_no, InvStock.state == state)
                          .with_for_update())
    if row is None:
        row = InvStock(tenant_id=ctx.tenant_id, store_id=store_id, item_id=item.id, bin_id=bin_id, lot_no=lot_no, expires_on=expires_on, state=state, quantity=NIL, since=since or today())
        db.add(row)
    elif row.quantity > 0 and row.expires_on != expires_on:
        raise bad_request(f"Lot {lot_no or 'without a number'} of {item.name} is already kept here with another expiry date. Give this one its own lot number.")
    if row.quantity <= 0:
        row.since, row.expires_on = since or today(), expires_on
    elif since and since < row.since:
        row.since = since
    row.quantity = qty(row.quantity + quantity)
    if state == "LOCKED":
        row.locked_for = locked_for or row.locked_for
    await db.flush()
    return row


# ------------------------------------------------------------------------------------------------
# What is there
# ------------------------------------------------------------------------------------------------

def usable(day: Optional[datetime.date] = None):
    """Stock that may be given out: good, and not past its last day."""
    return (InvStock.state == "GOOD") & ((InvStock.expires_on.is_(None)) | (InvStock.expires_on >= (day or today())))


def apart(day: Optional[datetime.date] = None):
    """Set apart or past its last day. A tool with its own number is neither: the tool register looks after it."""
    return (InvStock.state == "LOCKED") | ((InvStock.state == "GOOD") & (InvStock.expires_on < (day or today())))


async def free_by_store(db: AsyncSession, tenant_id: str, item_ids: Sequence[str]) -> Dict[Tuple[str, str], Dict[str, Decimal]]:
    """(item, store) -> what is usable, what is kept aside and what is free. `onHand` is everything that lies there, locked and expired stock too."""
    ids = list(item_ids) or [""]
    good = select(InvStock.item_id, InvStock.store_id, func.sum(InvStock.quantity)).where(InvStock.tenant_id == tenant_id, InvStock.item_id.in_(ids), usable()).group_by(InvStock.item_id, InvStock.store_id)
    everything = select(InvStock.item_id, InvStock.store_id, func.sum(InvStock.quantity)).where(InvStock.tenant_id == tenant_id, InvStock.item_id.in_(ids), InvStock.quantity > 0).group_by(InvStock.item_id, InvStock.store_id)
    held = select(InvHold.item_id, InvHold.store_id, func.sum(InvHold.quantity)).where(InvHold.tenant_id == tenant_id, InvHold.item_id.in_(ids)).group_by(InvHold.item_id, InvHold.store_id)
    out: Dict[Tuple[str, str], Dict[str, Decimal]] = {}
    for key, stmt in (("usable", good), ("onHand", everything), ("held", held)):
        for item_id, store_id, n in (await db.execute(stmt)).all():
            out.setdefault((item_id, store_id), {"usable": NIL, "onHand": NIL, "held": NIL})[key] = qty(n)
    for row in out.values():
        row["free"] = max(row["usable"] - row["held"], NIL)
    return out


async def free_total(db: AsyncSession, tenant_id: str, item_ids: Sequence[str]) -> Dict[str, Decimal]:
    out: Dict[str, Decimal] = {i: NIL for i in item_ids}
    for (item_id, _), row in (await free_by_store(db, tenant_id, item_ids)).items():
        out[item_id] += row["free"]
    return out


async def numbered(db: AsyncSession, tenant_id: str, item_ids: Sequence[str]) -> Dict[str, Decimal]:
    """Tools with a number of their own. They are not free to give away, but the city has them, so they count when a level is judged."""
    rows = (await db.execute(select(InvStock.item_id, func.sum(InvStock.quantity)).where(InvStock.tenant_id == tenant_id, InvStock.item_id.in_(list(item_ids) or [""]), InvStock.state == "TOOL").group_by(InvStock.item_id))).all()
    return {i: qty(n) for i, n in rows}


# ------------------------------------------------------------------------------------------------
# Movements. Each takes an item already locked by lock_items; the caller commits.
# ------------------------------------------------------------------------------------------------

async def bring_in(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, value: Decimal, why: Why, *, kind: str = "RECEIPT", bin_id: str = "", lot_no: str = "",
                   expires_on: Optional[datetime.date] = None, state: str = "GOOD", since: Optional[datetime.date] = None, locked_for: Optional[str] = None, finance: bool = True) -> InvMove:
    """Stock that was not the city's before, or comes back from a job."""
    quantity, value = qty(quantity), money(value)
    if quantity <= 0:
        raise bad_request("Give a quantity above nothing.")
    if await _method(db, ctx) == "FIFO":
        layers = await _layers(db, item)
        db.add(InvLayer(tenant_id=ctx.tenant_id, item_id=item.id, number=max([x.number for x in layers], default=0) + 1, reference=why.ref_no[:60], quantity=quantity, value=value))
    await _put(db, ctx, item, store.id, quantity, bin_id=bin_id, lot_no=lot_no, expires_on=expires_on, state=state, since=since, locked_for=locked_for)
    item.held_qty, item.held_value = qty(item.held_qty + quantity), money(item.held_value + value)
    return await _write(db, ctx, item, kind, store.id, quantity, value, why, bin_id=bin_id, lot_no=lot_no, expires_on=expires_on, finance=finance)


async def _pick(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, *, line_id: Optional[str] = None, state: str = "GOOD", bin_id: Optional[str] = None,
                lot_no: Optional[str] = None, any_date: bool = False) -> List[Tuple[InvStock, Decimal]]:
    """Which shelves a quantity comes from: the earliest to expire first, then the oldest. What is kept aside for others is left alone."""
    S = InvStock
    where = [S.store_id == store.id, S.item_id == item.id, S.quantity > 0, S.state == state]
    if state == "GOOD" and not any_date:
        where.append(usable())
    if bin_id is not None:
        where.append(S.bin_id == bin_id)
    if lot_no is not None:
        where.append(S.lot_no == lot_no)
    rows = (await db.execute(select(S).where(*where).order_by(S.expires_on.is_(None), S.expires_on, S.since, S.lot_no, S.bin_id).with_for_update())).scalars().all()
    there = sum((r.quantity for r in rows), NIL)
    if quantity > there:
        raise conflict(f"{store.name} has only {amount(there, item.unit)} of {item.name}{'' if state == 'LOCKED' or any_date else ' that can be given out'}.")
    if state == "GOOD" and not any_date:
        others = qty(await db.scalar(select(func.sum(InvHold.quantity)).where(InvHold.item_id == item.id, InvHold.store_id == store.id, InvHold.line_id != (line_id or ""))) or 0)
        everything = qty(await db.scalar(select(func.sum(S.quantity)).where(S.store_id == store.id, S.item_id == item.id, usable())) or 0)
        if quantity > everything - others:
            raise conflict(f"{amount(others, item.unit)} of {item.name} in {store.name} is kept aside for others. {amount(max(everything - others, NIL), item.unit)} is free.")
    out, left = [], quantity
    for r in rows:
        take = min(left, r.quantity)
        if take > 0:
            out.append((r, take))
            left -= take
    return out


async def give_out(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, why: Why, *, kind: str = "ISSUE", line_id: Optional[str] = None, **where) -> List[Taken]:
    """Stock that leaves the city's hands. `line_id`: the request whose kept-aside stock this is."""
    quantity = qty(quantity)
    if quantity <= 0:
        raise bad_request("Give a quantity above nothing.")
    picked = await _pick(db, ctx, item, store, quantity, line_id=line_id, **where)
    worth, left, out = await _worth(db, ctx, item, quantity), quantity, []
    whole = worth
    for row, take in picked:
        value = share(whole, left, take)
        whole, left = whole - value, left - take
        row.quantity = qty(row.quantity - take)
        out.append(Taken(row.bin_id, row.lot_no, row.expires_on, row.since, take, value))
        await _write(db, ctx, item, kind, store.id, -take, -value, why, bin_id=row.bin_id, lot_no=row.lot_no, expires_on=row.expires_on)
    item.held_qty, item.held_value = qty(item.held_qty - quantity), money(item.held_value - worth)
    if line_id:
        hold = await db.scalar(select(InvHold).where(InvHold.line_id == line_id, InvHold.store_id == store.id).with_for_update())
        if hold is not None:
            hold.quantity = qty(hold.quantity - quantity)
            if hold.quantity <= 0:
                await db.delete(hold)
    await db.flush()
    return out


async def send_away(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, why: Why, **where) -> List[Taken]:
    """Out of a store and on the way to another. Still the city's, at the same worth."""
    picked = await _pick(db, ctx, item, store, qty(quantity), **where)
    out = []
    for row, take in picked:
        row.quantity = qty(row.quantity - take)
        out.append(Taken(row.bin_id, row.lot_no, row.expires_on, row.since, take, ZERO))
        await _write(db, ctx, item, "SENT", store.id, -take, ZERO, why, bin_id=row.bin_id, lot_no=row.lot_no, expires_on=row.expires_on)
    await db.flush()
    return out


async def take_in(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, why: Why, *, bin_id: str = "", lot_no: str = "", expires_on: Optional[datetime.date] = None,
                  since: Optional[datetime.date] = None) -> None:
    """Arrived from another store."""
    await _put(db, ctx, item, store.id, qty(quantity), bin_id=bin_id, lot_no=lot_no, expires_on=expires_on, state="GOOD", since=since)
    await _write(db, ctx, item, "ARRIVED", store.id, qty(quantity), ZERO, why, bin_id=bin_id, lot_no=lot_no, expires_on=expires_on)


async def lost_on_the_way(db: AsyncSession, ctx: InvContext, item: InvItem, quantity: Decimal, why: Why) -> Decimal:
    """Written off without lying in any store."""
    quantity = qty(quantity)
    worth = await _worth(db, ctx, item, quantity)
    item.held_qty, item.held_value = qty(item.held_qty - quantity), money(item.held_value - worth)
    await _write(db, ctx, item, "CORRECTION", None, -quantity, -worth, why)
    return worth


async def change_shelf(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore, quantity: Decimal, to_bin: str, why: Why, *, from_bin: str, lot_no: str) -> None:
    """From one shelf to another of the same store. What is kept aside stays kept aside: it is a quantity in the store, not on a shelf."""
    for row, take in await _pick(db, ctx, item, store, qty(quantity), bin_id=from_bin, lot_no=lot_no, any_date=True):
        row.quantity = qty(row.quantity - take)
        await _put(db, ctx, item, store.id, take, bin_id=to_bin, lot_no=row.lot_no, expires_on=row.expires_on, state="GOOD", since=row.since)
        await _write(db, ctx, item, "SHELF", store.id, -take, ZERO, why, bin_id=from_bin, lot_no=row.lot_no, expires_on=row.expires_on)
        await _write(db, ctx, item, "SHELF", store.id, take, ZERO, why, bin_id=to_bin, lot_no=row.lot_no, expires_on=row.expires_on)


async def lock_up(db: AsyncSession, ctx: InvContext, item: InvItem, row: InvStock, quantity: Decimal, reason: str, why: Why, *, unlock: bool = False, tool: bool = False) -> None:
    """Sets stock apart so that it is not given out, or puts it back. `tool`: into the tool register, or out of it."""
    quantity = qty(quantity)
    if quantity <= 0 or quantity > row.quantity:
        raise bad_request(f"Only {amount(row.quantity, item.unit)} lies there.")
    row.quantity = qty(row.quantity - quantity)
    await _put(db, ctx, item, row.store_id, quantity, bin_id=row.bin_id, lot_no=row.lot_no, expires_on=row.expires_on, state="GOOD" if unlock else "TOOL" if tool else "LOCKED", since=row.since, locked_for=reason[:200])
    await _write(db, ctx, item, "LOCK", row.store_id, quantity if unlock else -quantity, ZERO, why, bin_id=row.bin_id, lot_no=row.lot_no, expires_on=row.expires_on)


async def check(db: AsyncSession, tenant_id: str) -> List[str]:
    """What does not add up: for the tests and the Report. Empty when shelves, items on the way, layers and movements all agree."""
    from app.db.inv_models import InvTransfer, InvTransferLine
    sums = lambda stmt: stmt  # noqa: E731
    lying = {i: qty(n) for i, n in (await db.execute(sums(select(InvStock.item_id, func.sum(InvStock.quantity)).where(InvStock.tenant_id == tenant_id).group_by(InvStock.item_id)))).all()}
    away = {i: qty(n) for i, n in (await db.execute(select(InvTransferLine.item_id, func.sum(InvTransferLine.sent - InvTransferLine.received - InvTransferLine.lost)).join(
        InvTransfer, InvTransfer.id == InvTransferLine.transfer_id).where(InvTransferLine.tenant_id == tenant_id, InvTransfer.state != "CANCELLED").group_by(InvTransferLine.item_id))).all()}
    outside = ("SENT", "ARRIVED", "SHELF", "LOCK")
    moved = {i: (qty(n), money(v)) for i, n, v in (await db.execute(select(InvMove.item_id, func.sum(InvMove.quantity), func.sum(InvMove.value)).where(
        InvMove.tenant_id == tenant_id, InvMove.kind.not_in(outside)).group_by(InvMove.item_id))).all()}
    out = []
    for item in (await db.execute(select(InvItem).where(InvItem.tenant_id == tenant_id))).scalars().all():
        here = lying.get(item.id, NIL) + away.get(item.id, NIL)
        if here != item.held_qty:
            out.append(f"{item.code}: {here} lies in the stores and on the way, {item.held_qty} is recorded")
        if moved.get(item.id, (NIL, ZERO)) != (item.held_qty, item.held_value):
            out.append(f"{item.code}: movements add up to {moved.get(item.id)}, {item.held_qty} worth {item.held_value} is recorded")
        if (item.held_qty == 0) != (item.held_value == 0) and item.held_qty <= 0:
            out.append(f"{item.code}: nothing is held but it is worth {item.held_value}")
    return out
