"""
Stores and Finance (interface I-13): each item is the same item in Finance's stock register, every movement that changes what stock is worth is sent there
with its value, and the opening stock and the nightly use of stock become vouchers for the accounts officer to approve. With the link off, or before the
city has named its accounts, Stores works by itself and nothing is sent.
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, money, qty
from app.core.module_kit import bad_request, today
from app.db.fin_models import FinAccountHead, FinFunction, FinFund, FinStockItem, FinStockMove
from app.db.inv_models import InvItem, InvMove

from .common import InvContext, audit, get_setting, linked


def books(ctx: InvContext):
    """The same person, seen by Finance: Stores' own steps need no Finance permission of theirs."""
    from app.api.v1.fin.common import FinContext
    return FinContext(tenant_id=ctx.tenant_id, user=ctx.user, username=ctx.username, roles={"accountant", "accounts_officer"}, ip=ctx.ip)


async def is_on(db: AsyncSession, ctx: InvContext) -> bool:
    # `alone`: work entered for the time before the stores joined Finance
    return not ctx.extra.get("alone") and await linked(db, ctx.tenant_id, "I-13")


async def head_by_code(db: AsyncSession, tenant_id: str, code: Optional[str]) -> Optional[FinAccountHead]:
    if not code:
        return None
    return await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == tenant_id, FinAccountHead.code == code, FinAccountHead.is_posting.is_(True), FinAccountHead.is_active.is_(True)))


async def accounts_for(db: AsyncSession, ctx: InvContext, category: str) -> Tuple[Optional[FinAccountHead], Optional[FinAccountHead]]:
    """(the account stock of this kind is kept in, the account its use is charged to)"""
    names = await get_setting(db, ctx.tenant_id, "accounts")
    own = next((r for r in names.get("byCategory") or [] if r.get("category") == category), {})
    return await head_by_code(db, ctx.tenant_id, own.get("stock") or names["stock"]), await head_by_code(db, ctx.tenant_id, own.get("use") or names["use"])


async def fund_and_function(db: AsyncSession, ctx: InvContext, function: Optional[str] = None) -> Tuple[Optional[FinFund], Optional[FinFunction]]:
    names = await get_setting(db, ctx.tenant_id, "accounts")
    fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.code == (names["fund"] or ""), FinFund.is_active.is_(True)))
    return fund, await function_by_code(db, ctx.tenant_id, function or names["function"])


async def function_by_code(db: AsyncSession, tenant_id: str, code: Optional[str]) -> Optional[FinFunction]:
    return await db.scalar(select(FinFunction).where(FinFunction.tenant_id == tenant_id, FinFunction.code == code, FinFunction.is_active.is_(True))) if code else None


async def link_item(db: AsyncSession, ctx: InvContext, item: InvItem) -> Optional[FinStockItem]:
    """The item in Finance's register: the one with the same code, or a new one. None when Finance is not connected or its accounts are not named yet."""
    if not await is_on(db, ctx):
        return None
    row = await db.scalar(select(FinStockItem).where(FinStockItem.tenant_id == ctx.tenant_id, FinStockItem.code == item.code))
    if row is None:
        stock, use = await accounts_for(db, ctx, item.category)
        if stock is None or use is None:
            return None
        from app.api.v1.fin.stock import add_item
        from app.schemas.fin import StockItemIn
        row = await add_item(db, books(ctx), StockItemIn(code=item.code, name=item.name, unit=item.unit, stock_head_id=stock.id, expense_head_id=use.id))
    item.fin_item_id = row.id
    return row


async def join_all(db: AsyncSession, ctx: InvContext) -> int:
    """Items held before Finance was connected, or before its accounts were named: Finance is given what is held now. One Finance already holds another quantity of
    is left alone and shows as not joined, since a person has to say which is right."""
    if not await is_on(db, ctx):
        return 0
    from app.api.v1.fin.stock import record_move
    from .ledger import lock_items
    ids = (await db.execute(select(InvItem.id).where(InvItem.tenant_id == ctx.tenant_id, InvItem.fin_item_id.is_(None), InvItem.held_qty > 0))).scalars().all()
    joined: List[Tuple[InvItem, Decimal]] = []
    for item in (await lock_items(db, ctx, ids)).values() if ids else []:
        fin = await link_item(db, ctx, item)
        if fin is None:
            continue
        there, worth = await held_there(db, fin.id)
        if there and (there, worth) != (item.held_qty, item.held_value):
            item.fin_item_id = None
        elif not there:
            await record_move(db, ctx.tenant_id, ctx.username, item_id=fin.id, kind="RECEIPT", quantity=item.held_qty, value=item.held_value, reference=f"STORES/{item.code}")
            joined.append((item, item.held_value))
    if joined:
        await opening_voucher(db, ctx, joined, "Stores joined to Finance")
        audit(db, ctx, "FINANCE_JOINED", "module", None, None, {"items": len(joined)})
    await db.flush()
    return len(joined)


async def held_there(db: AsyncSession, fin_item_id: str) -> Tuple[Decimal, Decimal]:
    n, value = (await db.execute(select(func.sum(FinStockMove.quantity), func.sum(FinStockMove.value)).where(FinStockMove.item_id == fin_item_id))).one()
    return qty(n), money(value)


async def send_move(db: AsyncSession, ctx: InvContext, item: InvItem, move: InvMove) -> Optional[str]:
    """An item joins Finance with its first movement. One that moved before Finance was connected waits for join_all, which sends all that is held."""
    if not await is_on(db, ctx):
        return None
    if not item.fin_item_id:
        first = not await db.scalar(select(InvMove.id).where(InvMove.item_id == item.id, InvMove.id != move.id).limit(1))
        fin = await link_item(db, ctx, item) if first else None
        if fin is None or (await held_there(db, fin.id))[0]:
            item.fin_item_id = None
            return None
    from app.api.v1.fin.stock import record_move
    kind = "RECEIPT" if move.kind in ("RECEIPT", "OPENING") else "COUNT" if move.kind == "CORRECTION" else "ISSUE"
    row = await record_move(db, ctx.tenant_id, ctx.username, item_id=item.fin_item_id, kind=kind, quantity=move.quantity, value=move.value, reference=f"{move.ref_no}/{move.number}",
                            function_code=move.function_code)
    return row.id


async def opening_voucher(db: AsyncSession, ctx: InvContext, values: Sequence[Tuple[InvItem, Decimal]], reference: str) -> Optional[str]:
    """What the opening stock is worth, taken into the books against the account the city names for opening balances."""
    names = await get_setting(db, ctx.tenant_id, "accounts")
    against = await head_by_code(db, ctx.tenant_id, names["opening"])
    fund, function = await fund_and_function(db, ctx)
    if not await is_on(db, ctx) or against is None or fund is None or function is None:
        return None
    from app.api.v1.fin.links import entry, propose
    fin = {r.id: r for r in (await db.execute(select(FinStockItem).where(FinStockItem.id.in_([i.fin_item_id for i, _ in values if i.fin_item_id] or [""])))).scalars().all()}
    by_head: Dict[str, Decimal] = {}
    for item, value in values:
        if item.fin_item_id in fin and value:
            head = fin[item.fin_item_id].stock_head_id
            by_head[head] = by_head.get(head, ZERO) + value
    total = sum(by_head.values(), ZERO)
    if not total:
        return None
    voucher = await propose(db, books(ctx), source="STOCK", kind="JOURNAL", fund_id=fund.id, when=today(), narration=f"Opening stock of the stores ({len(values)} items)", reference=reference,
                            lines=[entry(h, function.id, debit=v) for h, v in by_head.items()] + [entry(against.id, function.id, credit=total)])
    return voucher.draft_no


async def nightly_voucher(db: AsyncSession, ctx: InvContext) -> Optional[str]:
    """The day's issues, returns and corrections as one voucher, waiting for the accounts officer. Nothing to post is not a problem."""
    if not await is_on(db, ctx) or not (await get_setting(db, ctx.tenant_id, "finance"))["autoVoucher"]:
        return None
    from fastapi import HTTPException
    from app.api.v1.fin.stock import post_issues
    try:
        async with db.begin_nested():
            return (await post_issues(db, books(ctx), today())).draft_no
    except HTTPException:
        return None


async def budget_on(db: AsyncSession, ctx: InvContext, fund: FinFund, head: FinAccountHead, function: FinFunction, year: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The budget on one line of this year: what was given, what is set aside or spent, and what is free. None for another year."""
    from fastapi import HTTPException
    from app.api.v1.fin.budget import position, year_of
    try:
        now = await year_of(db, ctx.tenant_id)
    except HTTPException:  # no year is open for today
        return None
    if year and year != now.code:
        return None
    row = (await position(db, ctx.tenant_id, now)).get((fund.id, head.id, function.id))
    given = row["budget"] + row["moved"] if row else ZERO
    free = row["available"] if row else ZERO
    return {"account": f"{head.code} {head.name}", "function": function.name, "year": now.code, "budget": given, "used": given - free, "free": free}


async def agreement(db: AsyncSession, ctx: InvContext) -> Dict[str, Any]:
    """Whether Stores and Finance hold the same quantity and value of every item."""
    if not await is_on(db, ctx):
        return {"on": False, "items": 0, "notLinked": 0, "differences": []}
    items = (await db.execute(select(InvItem).where(InvItem.tenant_id == ctx.tenant_id))).scalars().all()
    there = {i: (qty(n), money(v)) for i, n, v in (await db.execute(select(FinStockMove.item_id, func.sum(FinStockMove.quantity), func.sum(FinStockMove.value))
                                                                   .where(FinStockMove.tenant_id == ctx.tenant_id).group_by(FinStockMove.item_id))).all()}
    out: List[Dict[str, Any]] = []
    for item in items:
        n, value = there.get(item.fin_item_id or "", (NIL, ZERO))
        if item.fin_item_id and (n, value) != (item.held_qty, item.held_value):
            out.append({"code": item.code, "name": item.name, "unit": item.unit, "here": item.held_qty, "there": n, "valueHere": item.held_value, "valueThere": value})
    return {"on": True, "items": sum(1 for i in items if i.fin_item_id), "notLinked": sum(1 for i in items if not i.fin_item_id and i.held_qty), "differences": out}


def need_accounts(found: Any, what: str) -> Any:
    if found is None:
        raise bad_request(f"Name {what} in Stores, Settings, Finance accounts first.")
    return found
