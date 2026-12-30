"""Stores and their shelves (SRS INV-FR-002): where everything lies, lot by lot, moving it between shelves, setting it apart, and reading a scanned label."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import amount
from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.db.inv_models import InvBin, InvItem, InvMove, InvRequest, InvSlip, InvStock, InvStore, InvTransfer
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import BinIn, LockIn, ShelfIn, StoreIn

from .common import InvContext, audit, bins_of, history, inv_context, load_bin, load_store, note, people, stores_of, wards_of
from .items import KIND_TEXT, lot_dict, move_dict, store_value
from .ledger import Why, apart, change_shelf, lock_items, lock_up, usable

router = APIRouter()
KINDS = {"CENTRAL": "Central store", "ZONAL": "Zone store", "WARD": "Ward store", "SITE": "Store at a work"}


def store_dict(s: InvStore, wards: Dict, names: Dict[str, str]) -> Dict[str, Any]:
    w = wards.get(s.ward_id or "")
    return {"code": s.code, "name": s.name, "kind": s.kind, "kindText": KINDS.get(s.kind, s.kind), "wardId": s.ward_id, "wardNumber": w.ward_number if w else None, "address": s.address, "latitude": s.latitude,
            "longitude": s.longitude, "keepers": loads(s.keepers_json, []), "keeperNames": [names.get(k, k) for k in loads(s.keepers_json, [])], "phone": s.phone, "jobRef": s.job_ref, "isActive": s.is_active}


@router.get("/stores")
async def list_stores(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), closed: bool = Query(False), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view", "request.ask")
    S = InvStore
    stmt = select(S).where(S.tenant_id == ctx.tenant_id, S.is_active.is_(not closed))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.code.ilike(like), S.name.ilike(like), S.address.ilike(like)))
    if kind:
        stmt = stmt.where(S.kind == kind.upper())
    rows, total = await paginate(db, stmt.order_by(S.kind, S.name), skip, limit)
    stores = [s for (s,) in rows]
    ids = [s.id for s in stores]
    wards, names = await wards_of(db, ctx.tenant_id), await people(db, [k for s in stores for k in loads(s.keepers_json, [])])
    kept = dict((await db.execute(select(InvStock.store_id, func.count(func.distinct(InvStock.item_id))).where(InvStock.store_id.in_(ids or [""]), InvStock.quantity > 0).group_by(InvStock.store_id))).all())
    locked = dict((await db.execute(select(InvStock.store_id, func.count()).where(InvStock.store_id.in_(ids or [""]), InvStock.quantity > 0, apart()).group_by(InvStock.store_id))).all())
    shelves = dict((await db.execute(select(InvBin.store_id, func.count()).where(InvBin.store_id.in_(ids or [""]), InvBin.is_active.is_(True)).group_by(InvBin.store_id))).all())
    values = await store_value(db, ctx.tenant_id) if ctx.can("value.view") else {}
    return page([{**store_dict(s, wards, names), "items": kept.get(s.id, 0), "setApart": locked.get(s.id, 0), "shelves": shelves.get(s.id, 0), **({"value": values.get(s.id, 0)} if values else {})} for s in stores],
                total, skip, limit)


@router.get("/stores/{code}")
async def get_store(code: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    s = await load_store(db, ctx, code, open_only=False)
    bins = (await db.execute(select(InvBin).where(InvBin.store_id == s.id).order_by(InvBin.code))).scalars().all()
    held = dict((await db.execute(select(InvStock.bin_id, func.count(func.distinct(InvStock.item_id))).where(InvStock.store_id == s.id, InvStock.quantity > 0).group_by(InvStock.bin_id))).all())
    out = store_dict(s, await wards_of(db, ctx.tenant_id), await people(db, loads(s.keepers_json, [])))
    return {**out, "bins": [{"code": b.code, "name": b.name, "isActive": b.is_active, "items": held.get(b.id, 0)} for b in bins], "withoutShelf": held.get("", 0),
            **({"value": (await store_value(db, ctx.tenant_id)).get(s.id, 0)} if ctx.can("value.view") else {}), "history": await history(db, ctx.tenant_id, "STORE", s.code)}


async def _check(db: AsyncSession, ctx: InvContext, p: StoreIn) -> Dict[str, Any]:
    if p.ward_id and p.ward_id not in await wards_of(db, ctx.tenant_id):
        raise bad_request("Choose a ward of this city.")
    if p.kind == "SITE" and not p.job_ref:
        raise bad_request("Give the number of the work this store is for.")
    keepers = [k.strip().lower() for k in p.keepers if k.strip()]
    known = set((await db.execute(select(User.username).where(User.username.in_(keepers or [""]), User.tenant_id == ctx.tenant_id))).scalars().all())
    unknown = [k for k in keepers if k not in known]
    if unknown:
        raise bad_request(f"{unknown[0]} has no sign-in in this city.")
    data = p.model_dump(exclude={"keepers"})
    return {**data, "code": p.code.upper(), "keepers_json": dumps(keepers)}


async def add_store(db: AsyncSession, ctx: InvContext, p: StoreIn) -> InvStore:
    data = await _check(db, ctx, p)
    if await db.scalar(select(InvStore.id).where(InvStore.tenant_id == ctx.tenant_id, InvStore.code == data["code"])):
        raise conflict(f"Store {data['code']} already exists.")
    row = InvStore(tenant_id=ctx.tenant_id, **data, created_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "STORE_OPENED", "store", row.code, None, {"name": row.name})
    note(db, ctx, "STORE", row.code, "Opened")
    return row


@router.post("/stores", status_code=201)
async def create_store(p: StoreIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stores.manage")
    row = await add_store(db, ctx, p)
    await db.commit()
    return {"code": row.code, "message": f"{row.name} is open."}


@router.put("/stores/{code}")
async def change_store(code: str, p: StoreIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stores.manage")
    row = await load_store(db, ctx, code, open_only=False)
    data = await _check(db, ctx, p)
    if data["code"] != row.code:
        raise bad_request("A store keeps its code: the labels on its shelves carry it.")
    if row.is_active and not p.is_active and await db.scalar(select(InvStock.id).where(InvStock.store_id == row.id, InvStock.quantity > 0).limit(1)):
        raise bad_request(f"{row.name} still holds stock. Move it to another store first.")
    old = {k: getattr(row, k) for k in data}
    for k, v in data.items():
        setattr(row, k, v)
    audit(db, ctx, "STORE_CHANGED", "store", row.code, old, data)
    note(db, ctx, "STORE", row.code, "Changed" if old["is_active"] == p.is_active else "Opened again" if p.is_active else "Closed")
    await db.commit()
    return {"code": row.code, "message": f"{row.name} is saved."}


@router.post("/stores/{code}/bins", status_code=201)
async def add_bin(code: str, p: BinIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stores.manage", "stock.move")
    store = await load_store(db, ctx, code)
    ctx.ensure_store(store.id)
    row = await db.scalar(select(InvBin).where(InvBin.store_id == store.id, InvBin.code == p.code.upper()))
    if row is not None:
        raise conflict(f"{store.name} already has a shelf {row.code}{', ' + row.name if row.name else ''}." + ("" if row.is_active else " It is closed: change it to use it again."))
    row = InvBin(tenant_id=ctx.tenant_id, store_id=store.id, code=p.code.upper(), name=p.name)
    db.add(row)
    audit(db, ctx, "SHELF_ADDED", "store", store.code, None, {"shelf": row.code, "name": row.name})
    await db.commit()
    return {"code": row.code, "message": f"Shelf {row.code} is added."}


@router.put("/stores/{code}/bins/{shelf}")
async def change_bin(code: str, shelf: str, p: BinIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stores.manage", "stock.move")
    store = await load_store(db, ctx, code)
    ctx.ensure_store(store.id)
    row = await db.scalar(select(InvBin).where(InvBin.store_id == store.id, InvBin.code == shelf.upper()))
    if row is None:
        raise HTTPException(404, f"{store.name} has no shelf {shelf.upper()}.")
    if p.code.upper() != row.code:
        raise bad_request("A shelf keeps its code: its label carries it.")
    if row.is_active and not p.is_active and await db.scalar(select(InvStock.id).where(InvStock.bin_id == row.id, InvStock.quantity > 0).limit(1)):
        raise bad_request(f"Shelf {row.code} still holds stock. Move it to another shelf first.")
    old = {"shelf": row.code, "name": row.name, "isActive": row.is_active}
    row.name, row.is_active = p.name, p.is_active
    audit(db, ctx, "SHELF_CHANGED", "store", store.code, old, {"shelf": row.code, "name": row.name, "isActive": row.is_active})
    await db.commit()
    return {"code": row.code, "message": f"Shelf {row.code} is saved."}


# ---- what lies where ----------------------------------------------------------------------------------------------------

@router.get("/stock")
async def list_stock(search: Optional[str] = Query(None), store: Optional[str] = Query(None), bin_: Optional[str] = Query(None, alias="bin"), state: Optional[str] = Query(None), within: Optional[int] = Query(None, ge=0, le=3650),
                     item: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """Lot by lot, the first to be given out first. `state`: GOOD, APART (locked or expired). `within`: only what expires in so many days."""
    ctx.require("stock.view")
    S, I = InvStock, InvItem
    stmt = select(S, I).join(I, I.id == S.item_id).where(S.tenant_id == ctx.tenant_id, S.quantity > 0)
    if store:
        stmt = stmt.where(S.store_id == (await load_store(db, ctx, store, open_only=False)).id)
    if bin_:
        stmt = stmt.where(S.bin_id.in_(select(InvBin.id).where(InvBin.tenant_id == ctx.tenant_id, func.upper(InvBin.code) == bin_.upper())))
    if item:
        stmt = stmt.where(func.upper(I.code) == item.upper())
    if state:
        stmt = stmt.where({"GOOD": usable(), "TOOL": S.state == "TOOL"}.get(state.upper(), apart()))
    if within is not None:
        import datetime
        stmt = stmt.where(S.expires_on.is_not(None), S.expires_on <= today() + datetime.timedelta(days=within))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(I.code.ilike(like), I.name.ilike(like), I.name_te.ilike(like), S.lot_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(S.expires_on.is_(None), S.expires_on, I.name, S.since, S.id), skip, limit)
    stores, bins = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id)
    return page([{**lot_dict(s, bins), "item": i.code, "name": i.name, "nameTe": i.name_te, "unit": i.unit, "hazardous": i.hazardous, "store": stores[s.store_id].code, "storeName": stores[s.store_id].name,
                  "canWork": ctx.store_ids is None or s.store_id in ctx.store_ids} for s, i in rows], total, skip, limit)


async def _place(db: AsyncSession, ctx: InvContext, stock_id: str):
    row = await db.scalar(select(InvStock).where(InvStock.tenant_id == ctx.tenant_id, InvStock.id == stock_id))
    if row is None:
        raise not_found("This stock was not found.")
    ctx.ensure_store(row.store_id)
    item = (await lock_items(db, ctx, [row.item_id]))[row.item_id]
    row = await db.scalar(select(InvStock).where(InvStock.id == stock_id).with_for_update().execution_options(populate_existing=True))
    return row, item, (await stores_of(db, ctx.tenant_id))[row.store_id]


@router.post("/stock/{stock_id}/shelf")
async def to_shelf(stock_id: str, p: ShelfIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.move")
    row, item, store = await _place(db, ctx, stock_id)
    to = await load_bin(db, ctx, store, p.to_bin)
    if to == row.bin_id:
        raise bad_request("It is on that shelf already.")
    if row.state != "GOOD":
        raise bad_request("Stock set apart stays where it is until somebody decides on it.")
    await change_shelf(db, ctx, item, store, p.quantity, to, Why("SHELF", store.code), from_bin=row.bin_id, lot_no=row.lot_no)
    await db.commit()
    return {"message": f"{amount(p.quantity, item.unit)} of {item.name} moved to {p.to_bin.upper() if p.to_bin else 'no shelf'}."}


@router.post("/stock/{stock_id}/lock")
async def set_apart(stock_id: str, p: LockIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Damaged, doubtful or recalled: it is not given out until it is put back or written off."""
    ctx.require("stock.move")
    row, item, store = await _place(db, ctx, stock_id)
    if row.state != "GOOD":
        raise bad_request("It is set apart already.")
    await lock_up(db, ctx, item, row, p.quantity, p.reason, Why("LOCK", store.code, note=p.reason))
    from .requests import trim_holds
    await trim_holds(db, ctx, item, store)
    audit(db, ctx, "SET_APART", "item", item.code, None, {"store": store.code, "quantity": p.quantity, "reason": p.reason})
    await db.commit()
    return {"message": f"{amount(p.quantity, item.unit)} of {item.name} is set apart."}


@router.post("/stock/{stock_id}/unlock")
async def put_back(stock_id: str, p: LockIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("correct.approve")
    row, item, store = await _place(db, ctx, stock_id)
    if row.state != "LOCKED":
        raise bad_request("It is not set apart.")
    if row.expires_on and row.expires_on < today():
        raise bad_request("It is past its last day, so it cannot be given out again.")
    from .corrections import pending_on
    waiting = await pending_on(db, row)
    if p.quantity > row.quantity - waiting:
        raise bad_request(f"{amount(waiting, item.unit)} of it waits for a decision.")
    await lock_up(db, ctx, item, row, p.quantity, p.reason, Why("LOCK", store.code, note=p.reason), unlock=True)
    from .requests import fill_waiting
    await fill_waiting(db, ctx, [item.id])
    audit(db, ctx, "PUT_BACK", "item", item.code, None, {"store": store.code, "quantity": p.quantity, "reason": p.reason})
    await db.commit()
    return {"message": f"{amount(p.quantity, item.unit)} of {item.name} can be given out again."}


@router.get("/moves")
async def list_moves(search: Optional[str] = Query(None), store: Optional[str] = Query(None), kind: Optional[str] = Query(None), item: Optional[str] = Query(None), since: Optional[str] = Query(None), until: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """Everything that moved, the latest first."""
    import datetime
    ctx.require("stock.view")
    M, I = InvMove, InvItem
    stmt = select(M, I).join(I, I.id == M.item_id).where(M.tenant_id == ctx.tenant_id)
    if store:
        stmt = stmt.where(M.store_id == (await load_store(db, ctx, store, open_only=False)).id)
    if kind:
        stmt = stmt.where(M.kind == kind.upper())
    if item:
        stmt = stmt.where(func.upper(I.code) == item.upper())
    try:
        if since:
            stmt = stmt.where(M.moved_on >= datetime.date.fromisoformat(since))
        if until:
            stmt = stmt.where(M.moved_on <= datetime.date.fromisoformat(until))
    except ValueError:
        raise bad_request("Choose the days from the calendar.")
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(I.code.ilike(like), I.name.ilike(like), M.ref_no.ilike(like), M.job_ref.ilike(like), M.lot_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(M.number.desc()), skip, limit)
    stores, bins, names = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), await people(db, [m.created_by for m, _ in rows])
    sees = ctx.can("value.view")
    return {**page([{**move_dict(m, stores, bins, names), "item": i.code, "name": i.name, "unit": i.unit, **({} if sees else {"value": None})} for m, i in rows], total, skip, limit),
            "kinds": [{"value": k, "text": v} for k, v in KIND_TEXT.items()]}


@router.get("/scan")
async def scan(code: str = Query(..., min_length=1, max_length=200), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What a label, a slip or a typed code stands for. A label holds a web address whose last part is the kind and the code: i/PIPE110, b/CEN/R1."""
    ctx.require("items.view")
    parts = [x for x in code.strip().rstrip("/").split("/") if x]
    kind, rest = "", parts[-1:]
    for i, x in enumerate(parts):
        if x in ("i", "b", "t") and len(parts) > i + 1:
            kind, rest = x, parts[i + 1:]
    t, last = ctx.tenant_id, rest[-1].upper()
    if kind in ("", "b") and (kind == "b" or not kind) and len(rest) == 2:
        store = await db.scalar(select(InvStore).where(InvStore.tenant_id == t, InvStore.code == rest[0].upper()))
        shelf = await db.scalar(select(InvBin).where(InvBin.store_id == (store.id if store else ""), InvBin.code == last))
        if shelf is not None:
            return {"kind": "SHELF", "code": shelf.code, "store": store.code, "name": f"{shelf.name or 'Shelf ' + shelf.code}, {store.name}"}
    if kind in ("", "t"):
        for find in SCANS:
            found = await find(db, ctx, last)
            if found:
                return found
    if kind in ("", "i"):
        item = await db.scalar(select(InvItem).where(InvItem.tenant_id == t, InvItem.code == last))
        if item is not None:
            return {"kind": "ITEM", "code": item.code, "name": item.name, "unit": item.unit}
    for model, column, name in ((InvRequest, InvRequest.request_no, "REQUEST"), (InvSlip, InvSlip.slip_no, "SLIP"), (InvTransfer, InvTransfer.transfer_no, "TRANSFER")):
        if await db.scalar(select(model.id).where(model.tenant_id == t, column == last)):
            return {"kind": name, "code": last, "name": last}
    raise not_found("This code is not one of the stores' labels, slips or requests.")


#: later parts add what else can be scanned: find(db, ctx, code) -> the answer or None
SCANS: List[Any] = []
