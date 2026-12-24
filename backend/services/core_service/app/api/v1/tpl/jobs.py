"""What nobody has to press a button for: plans and rules that come into force today, and whatever has run out of time."""
from typing import Any, Awaitable, Callable, Dict, List

from sqlalchemy.ext.asyncio import AsyncSession

from .common import TplContext, audit
from .handoff import note_new_numbers, try_again
from .plans import forget_shapes, plans_due
from .rules import rules_due

#: each part of the module adds its own: name -> job(db, ctx) returning how many it dealt with
JOBS: Dict[str, Callable[[AsyncSession, TplContext], Awaitable[Any]]] = {}


async def daily(db: AsyncSession, ctx: TplContext) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    plans: List[str] = await plans_due(db, ctx)
    out["plans"], out["rules"] = plans, await rules_due(db, ctx)
    for name, job in JOBS.items():
        out[name] = await job(db, ctx)
    audit(db, ctx, "DAILY_JOBS_RUN", "module", None, None, out)
    await db.commit()
    if plans:
        await forget_shapes(ctx.tenant_id)
    out["plotNumbers"] = await note_new_numbers(db, ctx)
    await db.commit()
    out["handedOver"] = await try_again(db, ctx)  # each is saved on its own
    return out
