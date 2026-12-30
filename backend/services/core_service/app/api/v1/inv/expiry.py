"""
What is about to expire (SRS INV-FR-014): each lot with the days it has left and how much of it will not be used by then at the present rate. The earliest
to expire is always given out first (ledger.py); what is past its last day is locked away every night and waits to be written off.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, amount, left_over, money, qty
from app.core.module_kit import bad_request, day_text, loads, page, today
from app.db.inv_models import InvItem, InvStock
from app.db.session import get_read_db

from .common import InvContext, audit, bins_of, get_setting, inv_context, load_store, note, stores_of, tell
from .corrections import pending_on
from .items import lot_dict, unit_cost, use_a_day
from .jobs import JOBS
from .ledger import Why, lock_items, lock_up
from .oversight import QUEUES, waiting

router = APIRouter()
VIEWS = {"past": "Past their last day", "soon": "Within {days} days", "wasted": "Will not be used in time", "all": "Everything that expires"}


async def _lots(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    """Every lot with a last day, the first to expire first. What will be left over is worked out for the whole city: the first lots are used first."""
    S, I = InvStock, InvItem
    rows = (await db.execute(select(S, I).join(I, I.id == S.item_id).where(S.tenant_id == ctx.tenant_id, S.quantity > 0, S.expires_on.is_not(None), S.state != "TOOL").order_by(S.expires_on, I.name, S.id))).all()
    items = {i.id: i for _, i in rows}
    rate = await use_a_day(db, ctx.tenant_id, list(items.values()))
    day, over = today(), {}
    for item_id in items:
        lots = [s for s, _ in rows if s.item_id == item_id and s.state == "GOOD" and s.expires_on >= day]
        over.update(zip([s.id for s in lots], left_over([((s.expires_on - day).days, s.quantity) for s in lots], rate[item_id])))
    return [{"row": s, "item": i, "aDay": rate[i.id], "over": over.get(s.id, qty(s.quantity))} for s, i in rows]


@router.get("/expiry")
async def list_expiry(search: Optional[str] = Query(None), view: str = Query("soon"), store: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("stock.view")
    if view not in VIEWS:
        raise bad_request("Choose a list from the page.")
    warn, day = (await get_setting(db, ctx.tenant_id, "days"))["expiryWarn"], today()
    lots = [x for x in await _lots(db, ctx) if ctx.store_ids is None or x["row"].store_id in ctx.store_ids]
    if store:
        where = (await load_store(db, ctx, store, open_only=False)).id
        lots = [x for x in lots if x["row"].store_id == where]
    word = (search or "").strip().lower()
    if word:
        lots = [x for x in lots if word in f"{x['item'].code} {x['item'].name} {x['item'].name_te or ''} {x['row'].lot_no}".lower()]
    left = lambda x: (x["row"].expires_on - day).days  # noqa: E731
    parts = {"past": [x for x in lots if left(x) < 0], "soon": [x for x in lots if 0 <= left(x) <= warn], "wasted": [x for x in lots if left(x) >= 0 and x["over"] > 0], "all": lots}
    stores, bins, sees = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), ctx.can("value.view")
    out = []
    for x in parts[view][skip:skip + limit]:
        s, i = x["row"], x["item"]
        waits = await pending_on(db, s) if s.state == "LOCKED" else NIL
        out.append({**lot_dict(s, bins), "item": i.code, "name": i.name, "nameTe": i.name_te, "unit": i.unit, "hazardous": i.hazardous, "store": stores[s.store_id].code, "storeName": stores[s.store_id].name, "aMonth": qty(x["aDay"] * 30),
                    "over": x["over"] if left(x) >= 0 else None, "overValue": money(unit_cost(i) * (x["over"] if left(x) >= 0 else s.quantity)) if sees else None, "waits": waits,
                    "canWork": (ctx.store_ids is None or s.store_id in ctx.store_ids) and ctx.can("correct.ask")})
    return {**page(out, len(parts[view]), skip, limit), "counts": {k: len(v) for k, v in parts.items()}, "warnDays": warn, "views": [{"value": k, "text": v.format(days=warn)} for k, v in VIEWS.items()]}


async def nightly(db: AsyncSession, ctx: InvContext) -> Dict[str, int]:
    """Locks away what passed its last day, and warns the storekeepers once about each lot that is about to."""
    from .requests import trim_holds
    S, day = InvStock, today()
    warn = day + datetime.timedelta(days=(await get_setting(db, ctx.tenant_id, "days"))["expiryWarn"])
    stores, locked, warned = await stores_of(db, ctx.tenant_id), 0, 0
    past = (await db.execute(select(S.id, S.item_id).where(S.tenant_id == ctx.tenant_id, S.state == "GOOD", S.quantity > 0, S.expires_on < day))).all()
    items = await lock_items(db, ctx, sorted({i for _, i in past})) if past else {}
    for stock_id, item_id in past:
        row = await db.scalar(select(S).where(S.id == stock_id).with_for_update().execution_options(populate_existing=True))
        if row is None or row.quantity <= 0:
            continue
        item, store, much = items[item_id], stores[row.store_id], row.quantity
        await lock_up(db, ctx, item, row, much, "Past its last day", Why("LOCK", store.code, note="Past its last day"))
        await trim_holds(db, ctx, item, store)
        note(db, ctx, "ITEM", item.code, f"{amount(much, item.unit)} in {store.name} passed its last day and was locked away")
        audit(db, ctx, "EXPIRED_LOCKED", "item", item.code, None, {"store": store.name, "quantity": amount(much, item.unit)})
        for keeper in loads(store.keepers_json, []) or [None]:
            await tell(db, ctx.tenant_id, keeper, f"{amount(much, item.unit)} of {item.name} in {store.name} passed its last day and is locked away. Ask for it to be written off.", ref=("ITEM", item.code),
                       once=f"past:{row.id}:{row.expires_on}:{keeper}")
        locked += 1
    for row, item in (await db.execute(select(S, InvItem).join(InvItem, InvItem.id == S.item_id).where(S.tenant_id == ctx.tenant_id, S.state == "GOOD", S.quantity > 0, S.expires_on >= day, S.expires_on <= warn))).all():
        store = stores[row.store_id]
        for keeper in loads(store.keepers_json, []) or [None]:
            warned += await tell(db, ctx.tenant_id, keeper, f"{amount(row.quantity, item.unit)} of {item.name} in {store.name} expires on {day_text(row.expires_on)}. Give it out first.", ref=("ITEM", item.code),
                                 once=f"soon:{row.store_id}:{item.id}:{row.lot_no}:{row.expires_on}:{keeper}"[:150])
    return {"locked": locked, "warned": warned}


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    if not ctx.can("correct.ask"):
        return []
    S, n = InvStock, 0
    for row in (await db.execute(select(S).where(S.tenant_id == ctx.tenant_id, S.quantity > 0, S.expires_on < today(), S.state != "TOOL", ctx.in_stores(S.store_id)))).scalars().all():
        n += row.state == "GOOD" or row.quantity > await pending_on(db, row)
    return waiting("expiry", "past", "Expired stock to write off", n)


JOBS["expiry"] = nightly
QUEUES.append(_waiting)
