"""What nobody has to press a button for. Each part of the module adds its own work here."""
from typing import Any, Awaitable, Callable, Dict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import today
from app.db.inv_models import InvHold, InvStock, InvTransfer

from .common import InvContext, audit, stores_of, tell
from .finance import join_all, nightly_voucher
from .ledger import lock_items
from .requests import trim_holds

#: name -> job(db, ctx) returning how many it dealt with
JOBS: Dict[str, Callable[[AsyncSession, InvContext], Awaitable[Any]]] = {}


async def _promises(db: AsyncSession, ctx: InvContext) -> int:
    """Stock kept aside that has passed its last day since: the request is served from other stock, or waits again."""
    S, H = InvStock, InvHold
    rows = (await db.execute(select(H.item_id, H.store_id).join(S, (S.item_id == H.item_id) & (S.store_id == H.store_id)).where(H.tenant_id == ctx.tenant_id, S.quantity > 0, S.expires_on < today()).distinct())).all()
    if rows:
        items, stores = await lock_items(db, ctx, [i for i, _ in rows]), await stores_of(db, ctx.tenant_id)
        for item_id, store_id in rows:
            await trim_holds(db, ctx, items[item_id], stores[store_id])
    return len(rows)


async def _late_transfers(db: AsyncSession, ctx: InvContext) -> int:
    T, told = InvTransfer, 0
    stores = await stores_of(db, ctx.tenant_id)
    for t in (await db.execute(select(T).where(T.tenant_id == ctx.tenant_id, T.state == "SENT", T.due_on < today()))).scalars().all():
        told += await tell(db, ctx.tenant_id, t.sent_by, f"{t.transfer_no} to {stores[t.to_store_id].name} has not been received, though it was due on {t.due_on:%d %b}.", ref=("TRANSFER", t.transfer_no), once=f"late:{t.transfer_no}")
    return told


async def daily(db: AsyncSession, ctx: InvContext) -> Dict[str, Any]:
    out: Dict[str, Any] = {"promises": await _promises(db, ctx), "lateTransfers": await _late_transfers(db, ctx)}
    for name, job in JOBS.items():
        out[name] = await job(db, ctx)
    out["joined"] = await join_all(db, ctx)
    out["voucher"] = await nightly_voucher(db, ctx)
    audit(db, ctx, "DAILY_JOBS_RUN", "module", None, None, out)
    await db.commit()
    return out


