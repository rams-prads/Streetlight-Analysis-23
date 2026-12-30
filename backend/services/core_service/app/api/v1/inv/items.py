"""The item list (SRS INV-FR-001), what there is of each and how long it lasts (INV-FR-003), and the opening stock."""
import csv as csvlib
import datetime
import io
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, amount, daily_use, lasts_days, money, qty, share
from app.core.module_kit import bad_request, conflict, counted, page, paginate, today
from app.db.inv_models import InvHold, InvItem, InvMove, InvStock
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import FileIn, ItemIn, OpeningIn, OpeningLine

from .common import InvContext, audit, bins_of, get_setting, history, inv_context, load_bin, load_item, load_store, named, new_doc_no, note, people, stores_of
from .finance import held_there, link_item, opening_voucher
from .ledger import Why, bring_in, free_by_store, free_total, lock_items, numbered, usable

router = APIRouter()
USED = ("ISSUE", "RETURN")
KIND_TEXT = {"OPENING": "Opening stock", "RECEIPT": "Goods received", "ISSUE": "Given out", "RETURN": "Brought back", "SENT": "Sent to another store", "ARRIVED": "Came from another store",
             "CORRECTION": "Corrected", "DISPOSAL": "Disposed of", "SHELF": "Moved to another shelf", "LOCK": "Set apart or put back"}
#: each later part adds what it knows about an item: name -> what(db, ctx, item)
MORE: Dict[str, Any] = {}
#: items already asked for from a supplier: set by orders.py, (db, tenant, item ids) -> {item id: quantity}
ON_ORDER: List[Any] = []


def free_sql():
    """What is free of an item in the whole city, inside a query on inv_items."""
    good = select(func.coalesce(func.sum(InvStock.quantity), 0)).where(InvStock.item_id == InvItem.id, usable()).correlate(InvItem).scalar_subquery()
    held = select(func.coalesce(func.sum(InvHold.quantity), 0)).where(InvHold.item_id == InvItem.id).correlate(InvItem).scalar_subquery()
    return good - held


def owned_sql():
    """What is free, with the tools that have a number of their own: what a level is judged by."""
    return free_sql() + select(func.coalesce(func.sum(InvStock.quantity), 0)).where(InvStock.item_id == InvItem.id, InvStock.state == "TOOL").correlate(InvItem).scalar_subquery()


def idle_sql(slow: datetime.date):
    """In stock since before that day, and none given out from it on."""
    had = select(InvMove.id).where(InvMove.item_id == InvItem.id)
    return (free_sql() > 0) & had.where(InvMove.moved_on < slow).exists() & ~had.where(InvMove.kind == "ISSUE", InvMove.moved_on >= slow).exists()


async def on_order(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, Decimal]:
    return await ON_ORDER[0](db, tenant_id, ids) if ON_ORDER else {}


def standing(item: InvItem, free: Decimal, coming: Decimal = NIL) -> str:
    """OUT, LOW (under the least), REORDER (order now), OVER, or OK. What is on its way counts towards the order, not towards what is there."""
    if free <= 0 and (item.reorder_qty or item.min_qty):
        return "OUT"
    if item.min_qty and free <= item.min_qty:
        return "LOW"
    if item.reorder_qty and free + coming <= item.reorder_qty:
        return "REORDER"
    return "OVER" if item.max_qty and free > item.max_qty else "OK"


def unit_cost(item: InvItem) -> Decimal:
    """What one is worth today, for an estimate."""
    return money(item.held_value / item.held_qty) if item.held_qty else money(item.rate)


async def used_since(db: AsyncSession, tenant_id: str, ids: Sequence[str], since: datetime.date) -> Dict[str, Decimal]:
    rows = (await db.execute(select(InvMove.item_id, func.sum(InvMove.quantity)).where(InvMove.tenant_id == tenant_id, InvMove.item_id.in_(list(ids) or [""]), InvMove.kind.in_(USED),
                                                                                       InvMove.moved_on >= since).group_by(InvMove.item_id))).all()
    return {i: max(qty(-n), NIL) for i, n in rows}


async def use_a_day(db: AsyncSession, tenant_id: str, items: Sequence[InvItem]) -> Dict[str, Decimal]:
    """The rate each item is used at, over the days the city looks back on, or since it was first kept."""
    back = (await get_setting(db, tenant_id, "days"))["useLooksBack"]
    since = today() - datetime.timedelta(days=back)
    used = await used_since(db, tenant_id, [i.id for i in items], since)
    first = dict((await db.execute(select(InvMove.item_id, func.min(InvMove.moved_on)).where(InvMove.item_id.in_([i.id for i in items] or [""])).group_by(InvMove.item_id))).all())
    return {i.id: daily_use(used.get(i.id, 0), max(min(back, (today() - first[i.id]).days + 1), 1) if i.id in first else 0) for i in items}


async def rows_of(db: AsyncSession, ctx: InvContext, items: Sequence[InvItem]) -> List[Dict[str, Any]]:
    ids = [i.id for i in items]
    free, coming, rate, kinds = await free_total(db, ctx.tenant_id, ids), await on_order(db, ctx.tenant_id, ids), await use_a_day(db, ctx.tenant_id, items), await get_setting(db, ctx.tenant_id, "categories")
    tools = await numbered(db, ctx.tenant_id, ids)
    kept = dict((await db.execute(select(InvHold.item_id, func.sum(InvHold.quantity)).where(InvHold.tenant_id == ctx.tenant_id, InvHold.item_id.in_(ids or [""])).group_by(InvHold.item_id))).all())
    sees = ctx.can("value.view")
    return [{
        "code": i.code, "name": i.name, "nameTe": i.name_te, "unit": i.unit, "category": i.category, "categoryName": (named(kinds, i.category) or {}).get("name") or i.category, "isAsset": i.is_asset,
        "shelfDays": i.shelf_days, "hazardous": i.hazardous, "careNote": i.care_note, "gemCategory": i.gem_category, "hsn": i.hsn, "need": i.need, "minQty": i.min_qty, "reorderQty": i.reorder_qty,
        "maxQty": i.max_qty, "leadDays": i.lead_days, "gstPercent": i.gst_percent, "isActive": i.is_active, "held": i.held_qty, "kept": qty(kept.get(i.id, 0)), "free": free[i.id], "onOrder": coming.get(i.id, NIL),
        "numbered": tools.get(i.id, NIL), "standing": standing(i, free[i.id] + tools.get(i.id, NIL), coming.get(i.id, NIL)), "lastsDays": lasts_days(free[i.id], rate[i.id]), "rate": i.rate, "lastMoveAt": i.last_move_at,
        **({"value": i.held_value, "unitCost": unit_cost(i)} if sees else {}),
    } for i in items]


@router.get("/items")
async def list_items(search: Optional[str] = Query(None), category: Optional[str] = Query(None), standing_: Optional[str] = Query(None, alias="standing"), need: Optional[str] = Query(None),
                     asset: Optional[bool] = Query(None), closed: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context),
                     db: AsyncSession = Depends(get_read_db)):
    """Those running out come first. `standing`: SHORT for anything out, low or due to be ordered; or one of OUT, LOW, REORDER, OVER, IDLE."""
    ctx.require("items.view")
    I, free = InvItem, owned_sql()
    limits = (I.min_qty > 0) | (I.reorder_qty > 0)
    out, low, again = limits & (free <= 0), (I.min_qty > 0) & (free <= I.min_qty) & (free > 0), (I.reorder_qty > 0) & (free <= I.reorder_qty) & (free > I.min_qty) & (free > 0)
    pick = {"OUT": out, "LOW": low, "REORDER": again, "SHORT": out | low | again, "OVER": (I.max_qty > 0) & (free > I.max_qty), "IDLE": free_sql() > 0}
    base = [I.tenant_id == ctx.tenant_id, I.is_active.is_(not closed)]
    stmt = select(I).where(*base)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(I.code.ilike(like), I.name.ilike(like), I.name_te.ilike(like), I.gem_category.ilike(like)))
    if category:
        stmt = stmt.where(I.category == category)
    if need:
        stmt = stmt.where(I.need == need.upper())
    if asset is not None:
        stmt = stmt.where(I.is_asset.is_(asset))
    if standing_:
        if standing_.upper() not in pick:
            raise bad_request("Choose how the stock stands from the list.")
        stmt = stmt.where(pick[standing_.upper()])
    if (standing_ or "").upper() == "IDLE":
        slow = today() - datetime.timedelta(days=(await get_setting(db, ctx.tenant_id, "days"))["slowAfter"])
        stmt = stmt.where(idle_sql(slow))
    rows, total = await paginate(db, stmt.order_by(case((out, 0), (low, 1), (again, 2), else_=3), I.name, I.code), skip, limit)
    counts = {k.lower(): await db.scalar(select(func.count(I.id)).where(*base, w)) or 0 for k, w in pick.items() if k in ("OUT", "LOW", "REORDER", "SHORT")}
    return {**page(await rows_of(db, ctx, [i for (i,) in rows]), total, skip, limit), "counts": {**counts, "all": await db.scalar(select(func.count(I.id)).where(*base)) or 0}}


async def month_use(db: AsyncSession, tenant_id: str, item_id: str, months: int = 12) -> List[Dict[str, Any]]:
    """Given out less brought back, month by month up to this one."""
    first = today().replace(day=1)
    for _ in range(months - 1):
        first = (first - datetime.timedelta(days=1)).replace(day=1)
    used: Dict[str, Decimal] = defaultdict(lambda: NIL)
    for day, n in (await db.execute(select(InvMove.moved_on, InvMove.quantity).where(InvMove.tenant_id == tenant_id, InvMove.item_id == item_id, InvMove.kind.in_(USED), InvMove.moved_on >= first))).all():
        used[f"{day:%Y-%m}"] -= n
    out, at = [], first
    while at <= today():
        out.append({"month": f"{at:%Y-%m}", "quantity": max(used[f"{at:%Y-%m}"], NIL)})
        at = (at + datetime.timedelta(days=32)).replace(day=1)
    return out


@router.get("/items/{code}")
async def get_item(code: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("items.view")
    item = await load_item(db, ctx, code)
    out = (await rows_of(db, ctx, [item]))[0]
    if not ctx.can("stock.view"):
        return out
    stores, bins, by_store = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), await free_by_store(db, ctx.tenant_id, [item.id])
    lots = (await db.execute(select(InvStock).where(InvStock.tenant_id == ctx.tenant_id, InvStock.item_id == item.id, InvStock.quantity > 0)
                             .order_by(InvStock.state, InvStock.expires_on.is_(None), InvStock.expires_on, InvStock.since))).scalars().all()
    moves = (await db.execute(select(InvMove).where(InvMove.tenant_id == ctx.tenant_id, InvMove.item_id == item.id).order_by(InvMove.number.desc()).limit(30))).scalars().all()
    names, sees = await people(db, [m.created_by for m in moves]), ctx.can("value.view")
    out["stores"] = [{"code": s.code, "name": s.name, "kind": s.kind, "latitude": s.latitude, "longitude": s.longitude, **by_store[(item.id, s.id)],
                      "lots": [lot_dict(x, bins) for x in lots if x.store_id == s.id]} for s in stores.values() if (item.id, s.id) in by_store and by_store[(item.id, s.id)]["onHand"] > 0]
    out["onTheWay"] = qty(item.held_qty - sum((x["onHand"] for x in out["stores"]), NIL))
    out["use"] = await month_use(db, ctx.tenant_id, item.id)
    out["moves"] = [{**move_dict(m, stores, bins, names), **({} if sees else {"value": None})} for m in moves]
    out["history"] = await history(db, ctx.tenant_id, "ITEM", item.code)
    for key, find in MORE.items():
        out[key] = await find(db, ctx, item)
    return out


def lot_dict(x: InvStock, bins: Dict) -> Dict[str, Any]:
    left = (x.expires_on - today()).days if x.expires_on else None
    return {"id": x.id, "bin": bins[x.bin_id].code if x.bin_id in bins else None, "lotNo": x.lot_no or None, "expiresOn": x.expires_on, "daysLeft": left, "quantity": x.quantity, "since": x.since,
            "state": "EXPIRED" if x.state == "GOOD" and left is not None and left < 0 else x.state, "lockedFor": x.locked_for if x.state == "LOCKED" else None}


def move_dict(m: InvMove, stores: Dict, bins: Dict, names: Dict[str, str]) -> Dict[str, Any]:
    return {"number": m.number, "on": m.moved_on, "at": m.created_at, "kind": m.kind, "kindText": KIND_TEXT.get(m.kind, m.kind), "store": stores[m.store_id].name if m.store_id in stores else None,
            "storeCode": stores[m.store_id].code if m.store_id in stores else None, "bin": bins[m.bin_id].code if m.bin_id in bins else None, "lotNo": m.lot_no or None, "quantity": m.quantity,
            "value": m.value, "refType": m.ref_type, "refNo": m.ref_no if m.ref_type not in ("SHELF", "LOCK") else None, "jobRef": m.job_ref, "department": m.department, "note": m.note, "by": names.get(m.created_by, m.created_by)}


async def _check(db: AsyncSession, ctx: InvContext, p: ItemIn) -> None:
    if not named(await get_setting(db, ctx.tenant_id, "categories"), p.category):
        raise bad_request("Choose the kind of item from the list.")


def _values(p: ItemIn) -> Dict[str, Any]:
    return {**p.model_dump(), "code": p.code.upper()}


async def add_item(db: AsyncSession, ctx: InvContext, p: ItemIn) -> InvItem:
    await _check(db, ctx, p)
    if await db.scalar(select(InvItem.id).where(InvItem.tenant_id == ctx.tenant_id, InvItem.code == p.code.upper())):
        raise conflict(f"Item {p.code.upper()} is already in the list.")
    row = InvItem(tenant_id=ctx.tenant_id, **_values(p), created_by=ctx.username, held_qty=NIL, held_value=ZERO)
    db.add(row)
    await db.flush()
    audit(db, ctx, "ITEM_ADDED", "item", row.code, None, {"name": row.name})
    note(db, ctx, "ITEM", row.code, "Added to the list")
    return row


@router.post("/items", status_code=201)
async def create_item(p: ItemIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("items.manage")
    row = await add_item(db, ctx, p)
    await db.commit()
    return {"code": row.code, "message": f"{row.name} is in the list as {row.code}."}


@router.put("/items/{code}")
async def change_item(code: str, p: ItemIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """The code stays, since labels carry it. The unit stays once there have been movements, or old quantities would change their meaning."""
    ctx.require("items.manage")
    await _check(db, ctx, p)
    item = await load_item(db, ctx, code)
    item = (await lock_items(db, ctx, [item.id]))[item.id]
    if p.code.upper() != item.code:
        raise bad_request("An item keeps its code: the labels on the shelves carry it.")
    if p.unit != item.unit and await db.scalar(select(InvMove.id).where(InvMove.item_id == item.id).limit(1)):
        raise bad_request(f"The unit stays {item.unit}: stock was already recorded in it.")
    if not p.is_active and item.held_qty:
        raise bad_request(f"{amount(item.held_qty, item.unit)} is still held. Use it or dispose of it first.")
    old = {k: getattr(item, k) for k in _values(p)}
    changed = {k: v for k, v in _values(p).items() if old[k] != v}
    if not changed:
        raise bad_request("Nothing was changed.")
    for k, v in changed.items():
        setattr(item, k, v)
    audit(db, ctx, "ITEM_CHANGED", "item", item.code, {k: old[k] for k in changed}, changed)
    note(db, ctx, "ITEM", item.code, "Changed" if "is_active" not in changed else "Put back in the list" if p.is_active else "Taken off the list")
    await db.commit()
    return {"code": item.code, "message": f"{item.name} is saved."}


# ---- from a file --------------------------------------------------------------------------------------------------------

COLUMNS = {"code": "code", "name": "name", "name in telugu": "name_te", "unit": "unit", "kind": "category", "asset": "is_asset", "shelf life days": "shelf_days", "hazardous": "hazardous",
           "care": "care_note", "gem category": "gem_category", "hsn": "hsn", "need": "need", "least": "min_qty", "reorder": "reorder_qty", "most": "max_qty", "delivery days": "lead_days",
           "price": "rate", "gst": "gst_percent"}
YES = {"yes", "y", "true", "1"}


def read_rows(text: str, needed: Sequence[str]) -> List[Dict[str, str]]:
    rows = list(csvlib.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    heads = {(h or "").strip().lower() for h in (rows[0] if rows else {})}
    missing = [n for n in needed if n not in heads]
    if missing or not rows:
        raise bad_request(f"The first row has to name the columns. Missing: {', '.join(missing) or 'every row'}.")
    if len(rows) > 5000:
        raise bad_request("Load up to 5,000 rows at a time.")
    return [{(k or "").strip().lower(): (v or "").strip() if isinstance(v, str) else "" for k, v in r.items()} for r in rows]


def plain(e: ValidationError) -> str:
    first = e.errors()[0]
    field = str(first["loc"][0]) if first["loc"] else ""
    return f"{field}: {first['msg'].removeprefix('Value error, ')}" if field else first["msg"].removeprefix("Value error, ")


@router.post("/items/file", status_code=201)
async def load_items(p: FileIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Adds the items of a file. Every row is checked first; nothing is added unless all are right."""
    ctx.require("items.manage")
    kinds = await get_setting(db, ctx.tenant_id, "categories")
    by_name = {**{k["name"].lower(): k["code"] for k in kinds}, **{k["code"].lower(): k["code"] for k in kinds}}
    have = set((await db.execute(select(InvItem.code).where(InvItem.tenant_id == ctx.tenant_id))).scalars().all())
    good, errors = [], []
    for line, r in enumerate(read_rows(p.csv, ["code", "name", "unit", "kind"]), start=2):
        raw: Dict[str, Any] = {COLUMNS[k]: v for k, v in r.items() if k in COLUMNS and v != ""}
        for flag in ("is_asset", "hazardous"):
            raw[flag] = str(raw.get(flag, "")).lower() in YES
        raw["category"] = by_name.get(str(raw.get("category", "")).lower(), "")
        raw["need"] = (str(raw.get("need") or "E")[:1]).upper()
        if not raw["category"]:
            errors.append(f"Row {line}: the kind has to be one of {', '.join(k['name'] for k in kinds)}.")
            continue
        try:
            item = ItemIn(**raw)
        except ValidationError as e:
            errors.append(f"Row {line}: {plain(e)}")
            continue
        if item.code.upper() in have:
            errors.append(f"Row {line}: {item.code.upper()} is already in the list.")
            continue
        have.add(item.code.upper())
        good.append(item)
    if errors:
        raise bad_request("Nothing was added. " + " ".join(errors[:8]) + (f" And {len(errors) - 8} more." if len(errors) > 8 else ""))
    for item in good:
        await add_item(db, ctx, item)
    await db.commit()
    return {"added": len(good), "message": f"{counted(len(good), 'item')} added to the list."}


# ---- opening stock ------------------------------------------------------------------------------------------------------

async def open_stock(db: AsyncSession, ctx: InvContext, store_code: str, lines: Sequence[OpeningLine]) -> Dict[str, Any]:
    """What a store already holds on the day the city starts here. An item Finance already values starts from exactly what Finance shows."""
    store = await load_store(db, ctx, store_code)
    ctx.ensure_store(store.id)
    items = [await load_item(db, ctx, x.item) for x in lines]
    held = await lock_items(db, ctx, [i.id for i in items])
    no, values, told, taken = await new_doc_no(db, ctx.tenant_id, "OPN"), [], [], []
    for n, (x, item) in enumerate(zip(lines, items), start=1):
        item = held[item.id]
        if item.shelf_days and not x.expires_on:
            raise bad_request(f"Row {n}: give the last day to use {item.name}.")
        if x.expires_on and x.expires_on < today():
            raise bad_request(f"Row {n}: {item.name} is already past its last day. Dispose of it instead of taking it in.")
        fin = await link_item(db, ctx, item) if not item.held_qty else None
        quantity, value, send = x.quantity, x.value, True
        if fin is not None:
            there, worth = await held_there(db, fin.id)
            if there > 0:
                if there != qty(quantity):
                    raise bad_request(f"Row {n}: Finance already shows {amount(there, item.unit)} of {item.name}. Take in that quantity; a count can correct it afterwards.")
                value, send = worth, False
                taken.append(item.name)
        await bring_in(db, ctx, item, store, quantity, value, Why("OPENING", no), kind="OPENING", bin_id=await load_bin(db, ctx, store, x.bin), lot_no=x.lot_no or "", expires_on=x.expires_on,
                       since=today(), finance=send)
        if not item.rate:
            item.rate = money(value / quantity)
        if send:
            values.append((item, money(value)))
        told.append(f"{item.name}, {amount(quantity, item.unit)}")
    voucher = await opening_voucher(db, ctx, values, no)
    audit(db, ctx, "OPENING_LOADED", "store", store.code, None, {"openingNo": no, "items": len(lines), "voucher": voucher})
    note(db, ctx, "STORE", store.code, f"Opening stock of {counted(len(lines), 'item')} taken in")
    from .requests import fill_waiting
    await fill_waiting(db, ctx, list(held))
    return {"openingNo": no, "items": len(lines), "voucher": voucher, "fromFinance": taken}


@router.post("/opening", status_code=201)
async def load_opening(p: OpeningIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("opening.load")
    out = await open_stock(db, ctx, p.store, p.lines)
    await db.commit()
    return {**out, "message": f"{counted(out['items'], 'item')} taken in. " + (f"Voucher {out['voucher']} waits for the accounts officer." if out["voucher"] else "").strip()}


@router.post("/opening/file", status_code=201)
async def load_opening_file(p: FileIn, store: str = Query(...), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("opening.load")
    lines, errors = [], []
    for line, r in enumerate(read_rows(p.csv, ["code", "quantity", "value"]), start=2):
        try:
            last = datetime.datetime.strptime(r["last day"], "%d-%m-%Y").date() if r.get("last day") else None
            lines.append(OpeningLine(item=r["code"], quantity=r["quantity"].replace(",", ""), value=r["value"].replace(",", ""), bin=r.get("shelf") or None, lot_no=r.get("lot") or None, expires_on=last))
        except ValidationError as e:
            errors.append(f"Row {line}: {plain(e)}")
        except ValueError:
            errors.append(f"Row {line}: write the last day like 30-11-2027.")
    if errors:
        raise bad_request("Nothing was taken in. " + " ".join(errors[:8]))
    out = await open_stock(db, ctx, store, lines)
    await db.commit()
    return {**out, "message": f"{counted(out['items'], 'item')} taken in."}


async def store_value(db: AsyncSession, tenant_id: str) -> Dict[str, Decimal]:
    """What lies in each store is worth, each item at the city's cost for it. '' is what is on the way."""
    I, S = InvItem, InvStock
    rows = (await db.execute(select(S.store_id, I.id, func.sum(S.quantity), I.held_qty, I.held_value).join(I, I.id == S.item_id).where(S.tenant_id == tenant_id, S.quantity > 0)
                             .group_by(S.store_id, I.id, I.held_qty, I.held_value).order_by(I.id, S.store_id))).all()
    left: Dict[str, List[Decimal]] = {}
    out: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    for store_id, item_id, n, held, value in rows:
        now = left.setdefault(item_id, [qty(held), money(value)])
        part = share(now[1], now[0], n)
        now[0], now[1] = now[0] - qty(n), now[1] - part
        out[store_id] += part
    total = money(await db.scalar(select(func.sum(I.held_value)).where(I.tenant_id == tenant_id)) or 0)
    way = total - sum(out.values(), ZERO)
    return {**out, "": way}
