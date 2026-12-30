"""
Inventory valuation (FIN-F18, interface I-13). Stores (Module 17) sends each movement with its value as it happens (record_move). A city
that does not use Stores loads goods receipts, issues and counts as a file, valued at the weighted average when recorded. Receipts reach
the books through the supplier's bill, charged to the stock account; issues and count differences are taken from stock to expense by a
voucher for approval; and the valuation is checked against the ledger.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import average_issue, bank_date
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinFunction, FinStockItem, FinStockMove, FinVoucher, FinVoucherLine
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import DateIn, StockItemIn, StockLoadIn, StockSetupIn
from .common import FinContext, audit, fin_context, get_setting, next_number, read_csv, set_setting
from .links import ZERO, entry, fund_of, function_of, head_of, named, propose, state_of, vouchers_by_id, voucher_ref

router = APIRouter()
NIL = Decimal("0.000")


async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    return dict(await get_setting(db, ctx.tenant_id, "stock.setup") or {})


@router.get("/stock/setup")
async def stock_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    return await _setup(db, ctx)


@router.put("/stock/setup")
async def save_stock_setup(payload: StockSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.manage")
    await fund_of(db, ctx, payload.fund_id)
    await function_of(db, ctx, payload.function_id)
    set_setting(db, ctx.tenant_id, "stock.setup", payload.model_dump(by_alias=True), ctx.username, "Stock posting changed")
    await db.commit()
    return await _setup(db, ctx)


async def _moves(db: AsyncSession, tenant_id: str, item_ids: Optional[List[str]] = None):
    stmt = select(FinStockMove).where(FinStockMove.tenant_id == tenant_id)
    if item_ids is not None:
        stmt = stmt.where(FinStockMove.item_id.in_(item_ids or [""]))
    moves = (await db.execute(stmt.order_by(FinStockMove.number))).scalars().all()
    return moves, await vouchers_by_id(db, [m.voucher_id for m in moves])


def _unposted(move: FinStockMove, vouchers) -> bool:
    """An issue or count difference that no voucher has taken to the books yet."""
    return move.kind != "RECEIPT" and move.value != 0 and (move.voucher_id is None or state_of(vouchers.get(move.voucher_id)) == "gone")


def _held(moves) -> Dict:
    return {"quantity": sum((m.quantity for m in moves), NIL), "value": sum((m.value for m in moves), ZERO),
            "last": max((m.move_date for m in moves), default=None)}


def _item_row(item: FinStockItem, head: FinAccountHead, moves, vouchers) -> Dict:
    held = _held(moves)
    quantity = held["quantity"]
    return {"id": item.id, "code": item.code, "name": item.name, "unit": item.unit, "stockAccount": f"{head.code} {head.name}",
            "quantity": float(quantity), "value": float(held["value"]),
            "average": float(money(held["value"] / quantity)) if quantity else 0.0, "lastMove": held["last"],
            "unposted": float(-sum((m.value for m in moves if _unposted(m, vouchers)), ZERO))}


@router.get("/stock/items")
async def list_items(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    stmt = (select(FinStockItem, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinStockItem.stock_head_id)
            .where(FinStockItem.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinStockItem.code.ilike(like), FinStockItem.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinStockItem.code), skip, limit)
    moves, vouchers = await _moves(db, ctx.tenant_id, [i.id for i, _ in rows])
    return page([_item_row(i, h, [m for m in moves if m.item_id == i.id], vouchers) for i, h in rows], total, skip, limit)


async def add_item(db: AsyncSession, ctx: FinContext, p: StockItemIn) -> FinStockItem:
    await head_of(db, ctx, p.stock_head_id, "the stock account", "ASSET")
    await head_of(db, ctx, p.expense_head_id, "the account issues are charged to", "EXPENSE", "ASSET")
    code = p.code.upper()
    if await db.scalar(select(FinStockItem.id).where(FinStockItem.tenant_id == ctx.tenant_id, FinStockItem.code == code)):
        raise conflict(f"Item {code} already exists.")
    row = FinStockItem(tenant_id=ctx.tenant_id, **{**p.model_dump(), "code": code})
    db.add(row)
    await db.flush()
    audit(db, ctx, "STOCK_ITEM", "stock_item", row.id, None, {"code": code})
    return row


@router.post("/stock/items", status_code=201)
async def create_item(payload: StockItemIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.manage")
    row = await add_item(db, ctx, payload)
    await db.commit()
    return {"id": row.id, "code": row.code}


@router.get("/stock/items/{item_id}")
async def get_item(item_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    item = await db.scalar(select(FinStockItem).where(FinStockItem.tenant_id == ctx.tenant_id, FinStockItem.id == item_id))
    if item is None:
        raise not_found("This item was not found.")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.id == item.stock_head_id))
    moves, vouchers = await _moves(db, ctx.tenant_id, [item.id])
    recent = list(reversed(moves))[:50]
    return {**_item_row(item, head, moves, vouchers), "movements": len(moves),
            "moves": [{"date": m.move_date, "kind": m.kind, "reference": m.reference, "quantity": float(m.quantity), "value": float(m.value),
                       "voucher": voucher_ref(vouchers.get(m.voucher_id)), "unposted": _unposted(m, vouchers)} for m in recent]}


async def kept_by_stores(db: AsyncSession, tenant_id: str) -> Set[str]:
    """Items the Stores module has taken over: it sends their movements itself."""
    from app.db.inv_models import InvItem
    return set((await db.execute(select(InvItem.fin_item_id).where(InvItem.tenant_id == tenant_id, InvItem.fin_item_id.is_not(None)))).scalars().all())


async def record_move(db: AsyncSession, tenant_id: str, actor: str, *, item_id: str, kind: str, quantity: Decimal, value: Decimal, reference: str,
                      function_code: Optional[str] = None) -> FinStockMove:
    """One movement from Stores, at the value Stores worked out. Signed: what comes in is positive. The caller commits."""
    function = await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == tenant_id, FinFunction.code == function_code)) if function_code else None
    number = await db.scalar(select(func.max(FinStockMove.number)).where(FinStockMove.tenant_id == tenant_id)) or 0
    row = FinStockMove(tenant_id=tenant_id, item_id=item_id, number=number + 1, move_date=today(), kind=kind, quantity=quantity, value=money(value), reference=reference[:80],
                       function_id=function, created_by=actor)
    db.add(row)
    await db.flush()
    return row


async def load_moves(db: AsyncSession, ctx: FinContext, csv: str) -> int:
    """Records movements from Stores in the order given. Every row is checked first; nothing is recorded unless all are right."""
    try:
        rows = read_csv(csv, ["date", "item", "type", "quantity", "reference"])
    except ValueError as exc:
        raise bad_request(str(exc))
    items = {i.code: i for i in (await db.execute(select(FinStockItem).where(FinStockItem.tenant_id == ctx.tenant_id))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id,
                                                                                   FinFunction.is_active.is_(True)))).scalars().all()}
    moves, _ = await _moves(db, ctx.tenant_id)
    held = {i.id: _held([m for m in moves if m.item_id == i.id]) for i in items.values()}
    seen = {(m.item_id, m.kind, m.reference.lower()) for m in moves}
    number = max((m.number for m in moves), default=0)
    kept = await kept_by_stores(db, ctx.tenant_id)
    new, errors = [], []
    for line, r in enumerate(rows, start=2):
        item, kind = items.get(r["item"].upper()), r["type"].upper()
        try:
            day = bank_date(r["date"])
            quantity = Decimal(r["quantity"].replace(",", "")).quantize(NIL)
            value = money((r.get("value") or "0").replace(",", ""))
        except (ValueError, ArithmeticError):
            errors.append(f"Row {line}: needs a date like 30-11-2026 and numbers.")
            continue
        if item is None:
            errors.append(f"Row {line}: item {r['item'] or '(blank)'} is not set up.")
        elif item.id in kept:
            errors.append(f"Row {line}: {item.code} is kept in Stores, which sends its movements here by itself.")
        elif kind not in ("RECEIPT", "ISSUE", "COUNT"):
            errors.append(f"Row {line}: type is RECEIPT, ISSUE or COUNT.")
        elif not r["reference"]:
            errors.append(f"Row {line}: give the goods received, issue or count note number.")
        elif (item.id, kind, r["reference"].lower()) in seen:
            errors.append(f"Row {line}: {kind.lower()} {r['reference']} of {item.code} is already recorded.")
        elif day > today() or (held[item.id]["last"] and day < held[item.id]["last"]):
            errors.append(f"Row {line}: movements of {item.code} are recorded in date order, up to today.")
        elif quantity < 0 or (kind != "COUNT" and quantity == 0):
            errors.append(f"Row {line}: the quantity must be more than nothing.")
        elif kind == "RECEIPT" and value <= 0:
            errors.append(f"Row {line}: a receipt needs what the goods cost.")
        elif kind != "RECEIPT" and r.get("function", "").upper() not in functions:
            errors.append(f"Row {line}: name the function the goods are used for.")
        elif kind == "ISSUE" and quantity > held[item.id]["quantity"]:
            errors.append(f"Row {line}: only {held[item.id]['quantity']} {item.unit} of {item.code} is in stock.")
        else:
            now = held[item.id]
            if kind == "RECEIPT":
                change, worth = quantity, value
            elif kind == "ISSUE":
                change, worth = -quantity, -average_issue(now["quantity"], now["value"], quantity)
            else:  # the counted quantity replaces what the register shows
                change = quantity - now["quantity"]
                if change < 0:
                    worth = -average_issue(now["quantity"], now["value"], -change)
                else:
                    worth = money(now["value"] / now["quantity"] * change) if now["quantity"] else value
            number += 1
            seen.add((item.id, kind, r["reference"].lower()))
            held[item.id] = {"quantity": now["quantity"] + change, "value": now["value"] + worth, "last": day}
            new.append(FinStockMove(tenant_id=ctx.tenant_id, item_id=item.id, number=number, move_date=day, kind=kind, quantity=change,
                                    value=worth, reference=r["reference"][:80], function_id=functions.get(r.get("function", "").upper()),
                                    created_by=ctx.username))
    if errors:
        more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
        raise bad_request("Nothing was recorded. " + " ".join(errors[:10]) + more)
    db.add_all(new)
    audit(db, ctx, "STOCK_LOADED", "stock", None, None, {"movements": len(new)})
    await db.flush()
    return len(new)


@router.post("/stock/moves", status_code=201)
async def add_moves(payload: StockLoadIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.manage")
    count = await load_moves(db, ctx, payload.csv)
    await db.commit()
    return {"recorded": count}


async def post_issues(db: AsyncSession, ctx: FinContext, up_to: datetime.date) -> FinVoucher:
    """One journal for the issues and count differences up to a date that are not in the books."""
    setup = await _setup(db, ctx)
    if not setup.get("fundId"):
        raise bad_request("Choose the fund and function stock is charged in first.")
    if up_to > today():
        raise bad_request("Choose a date up to today.")
    moves, vouchers = await _moves(db, ctx.tenant_id)
    waiting = [m for m in moves if m.move_date <= up_to and _unposted(m, vouchers)]
    if not waiting:
        raise bad_request("No issues are waiting to be taken to the books.")
    items = await named(db, FinStockItem, [m.item_id for m in waiting])
    grouped: Dict = {}
    for m in waiting:
        item = items[m.item_id]
        function = m.function_id or setup["functionId"]
        for head, value in ((item.expense_head_id, -m.value), (item.stock_head_id, m.value)):
            grouped[(head, function)] = grouped.get((head, function), ZERO) + value
    voucher = await propose(db, ctx, source="STOCK", kind="JOURNAL", fund_id=setup["fundId"], when=up_to,
                            narration=f"Stores issued and count differences up to {up_to.strftime('%d %b %Y')} ({len(waiting)} movements)",
                            lines=[entry(h, f, debit=max(v, ZERO), credit=max(-v, ZERO)) for (h, f), v in grouped.items() if v])
    for m in waiting:
        m.voucher_id = voucher.id
    audit(db, ctx, "STOCK_POSTED", "stock", None, None, {"movements": len(waiting)})
    await db.flush()
    return voucher


@router.post("/stock/post", status_code=201)
async def post_stock(payload: DateIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.manage")
    voucher = await post_issues(db, ctx, payload.on)
    await db.commit()
    return {"voucherId": voucher.id, "number": voucher.draft_no}


@router.get("/stock/control")
async def control(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The stock reconciliation, stock account by stock account (a short fixed list)."""
    ctx.require("stock.view")
    items = (await db.execute(select(FinStockItem).where(FinStockItem.tenant_id == ctx.tenant_id))).scalars().all()
    moves, vouchers = await _moves(db, ctx.tenant_id)
    by_head: Dict[str, Dict[str, Decimal]] = {}
    for item in items:
        row = by_head.setdefault(item.stock_head_id, {"valuation": ZERO, "unposted": ZERO})
        mine = [m for m in moves if m.item_id == item.id]
        row["valuation"] += _held(mine)["value"]
        row["unposted"] += -sum((m.value for m in mine
                                 if m.kind != "RECEIPT" and (m.voucher_id is None or state_of(vouchers.get(m.voucher_id)) != "posted")), ZERO)
    nets = dict((await db.execute(
        select(FinVoucherLine.account_head_id, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
        .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucherLine.account_head_id.in_(list(by_head) or [""]))
        .group_by(FinVoucherLine.account_head_id))).all())
    heads = await named(db, FinAccountHead, list(by_head))
    from app.api.v1.inv.matching import not_billed
    unbilled = await not_billed(db, ctx.tenant_id)  # in the stores already, in the books once the supplier's bill is passed
    out = []
    for head_id, row in by_head.items():
        books = money(nets.get(head_id) or 0)
        out.append({"code": heads[head_id].code, "name": heads[head_id].name, "books": float(books), "valuation": float(row["valuation"]),
                    "unposted": float(row["unposted"]), "notBilled": float(unbilled.get(head_id, ZERO)),
                    "difference": float(books - row["unposted"] + unbilled.get(head_id, ZERO) - row["valuation"])})
    return {"rows": sorted(out, key=lambda x: x["code"]), "agrees": all(x["difference"] == 0 for x in out)}
