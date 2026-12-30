"""What every page needs, the home page (SRS INV-FR-017), and the city's settings."""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import ZERO, money
from app.core.module_kit import bad_request, day_text, dumps, loads, not_found, page, today
from app.db.inv_models import InvCorrection, InvItem, InvRequest, InvSetting, InvStock, InvTransfer
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import SettingIn

from .common import KEEPER, PERMISSIONS, InvContext, audit, departments, get_setting, inv_context, my_departments, people, stores_of, wards_of
from .finance import join_all
from .items import free_sql, list_items
from .ledger import apart, usable
from .requests import JOBS, list_requests
from .settings import DEFAULT_SETTINGS, OPEN_MAPS, SETTING_TEXT
from .stores import KINDS

router = APIRouter()
#: each later part adds what waits for a person: what(db, ctx) -> rows made by waiting()
QUEUES: List[Callable[[AsyncSession, InvContext], Awaitable[List[Dict[str, Any]]]]] = []


@router.get("/options")
async def options(ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What this person may do, and the lists the forms choose from."""
    ctx.require("items.view")
    t = ctx.tenant_id
    everyone = ctx.can("request.view")
    mine = await my_departments(db, ctx)
    units = (await db.execute(select(InvItem.unit).where(InvItem.tenant_id == t).distinct().order_by(InvItem.unit))).scalars().all()
    keepers = (await db.execute(select(User.username, User.full_name).where(User.tenant_id == t, User.role.in_(KEEPER), User.is_active.is_(True)).order_by(User.full_name))).all() if ctx.can("stores.manage") else []
    return {
        "can": sorted(p for p in PERMISSIONS if ctx.can(p)), "username": ctx.username, "keepers": [{"value": u, "text": n or u} for u, n in keepers],
        "wards": [{"id": w.id, "number": w.ward_number, "name": w.ward_name} for w in (await wards_of(db, t)).values()],
        "stores": [{"code": s.code, "name": s.name, "kind": s.kind, "mine": ctx.store_ids is None or s.id in ctx.store_ids, "latitude": s.latitude, "longitude": s.longitude} for s in (await stores_of(db, t)).values() if s.is_active],
        "storeKinds": [{"value": k, "text": v} for k, v in KINDS.items()], "jobTypes": [{"value": k, "text": v} for k, v in JOBS.items()],
        "categories": await get_setting(db, t, "categories"), "units": units,
        "departments": [{"code": d["code"], "name": d["name"], "mine": d["code"] in mine} for d in await departments(db, ctx) if everyone or d["code"] in mine],
    }


def waiting(page_name: str, view: str, text: str, count: int, late: int = 0) -> List[Dict[str, Any]]:
    return [{"page": page_name, "view": view, "text": text, "count": count, "late": late}] if count else []


async def count(db: AsyncSession, column: Any, *where: Any) -> int:
    return await db.scalar(select(func.count(column)).where(*where)) or 0


async def _queues(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    """What waits for this person, each with the page that shows it."""
    t, day, R, out = ctx.tenant_id, today(), InvRequest, []
    counts = (await list_requests(None, "open", None, None, None, 0, 1, ctx, db))["counts"]
    if ctx.can("request.approve"):
        out += waiting("requests", "decide", "Requests to decide", counts["decide"])
    if ctx.can("stock.give"):
        out += waiting("requests", "give", "Requests ready to give", counts["give"], await count(db, R.id, R.tenant_id == t, R.state.in_(("READY", "PART")), R.needed_by < day, ctx.in_stores(R.store_id)))
    if ctx.can("stock.move"):
        T = InvTransfer
        out += waiting("moves", "open", "Transfers to receive", await count(db, T.id, T.tenant_id == t, T.state.in_(("SENT", "SHORT")), ctx.in_stores(T.to_store_id), T.sent_by != ctx.username),
                       await count(db, T.id, T.tenant_id == t, T.state == "SENT", ctx.in_stores(T.to_store_id), T.sent_by != ctx.username, T.due_on < day))
    if ctx.can("correct.approve"):
        C = InvCorrection
        level = [] if ctx.can("settings.manage") else [C.needs == "OFFICER"]
        out += waiting("corrections", "asked", "Corrections to decide", await count(db, C.id, C.tenant_id == t, C.state == "ASKED", C.asked_by != ctx.username, *level))
    for more in QUEUES:
        out += await more(db, ctx)
    return sorted(out, key=lambda q: (-q["late"], -q["count"]))


@router.get("/home")
async def home(ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What is running out first, what waits for this person, and what is late."""
    ctx.require("home.view")
    t, I, S = ctx.tenant_id, InvItem, InvStock
    short = await list_items(None, None, "SHORT", None, None, False, 0, 8, ctx, db)
    warn = today() + datetime.timedelta(days=(await get_setting(db, t, "days"))["expiryWarn"])
    out: Dict[str, Any] = {
        "queues": await _queues(db, ctx), "short": short["items"], "counts": short["counts"],
        "expiring": await count(db, S.id, S.tenant_id == t, S.quantity > 0, usable(), S.expires_on <= warn, ctx.in_stores(S.store_id)),
        "setApart": await count(db, S.id, S.tenant_id == t, S.quantity > 0, apart(), ctx.in_stores(S.store_id)),
        "inStock": await count(db, I.id, I.tenant_id == t, I.is_active.is_(True), free_sql() > 0),
    }
    if ctx.can("value.view"):
        out["value"] = money(await db.scalar(select(func.sum(I.held_value)).where(I.tenant_id == t)) or ZERO)
    return out


# ------------------------------------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------------------------------------

def _check(key: str, value: Any) -> None:
    """What the shape of a setting does not tell."""
    if key == "valuation" and value["method"] not in ("AVERAGE", "FIFO"):
        raise bad_request("Choose AVERAGE or FIFO.")
    if key in ("categories", "departments") and len({r["code"] for r in value}) < len(value):
        raise bad_request("Each code can be there once.")
    numbers = [x for k in ("approvals", "days", "tools", "counts", "fuel", "disposal", "abc") if key == k for x in value.values()]
    if any(isinstance(x, (int, float)) and x < 0 for x in numbers):
        raise bad_request("A limit or a number of days cannot be below nothing.")
    if key == "days" and not all(value[k] >= 1 for k in ("useLooksBack", "slowAfter")):
        raise bad_request("Looking back takes at least one day.")
    if key == "counts" and not all(value[k] >= 1 for k in ("monthsA", "monthsB", "monthsC", "atOnce", "days")):
        raise bad_request("Months, days and items at once start at one.")
    if key == "abc" and not 0 < Decimal(str(value["a"])) < Decimal(str(value["b"])) <= 100:
        raise bad_request("A comes first and B after it, both up to 100.")


@router.get("/settings")
async def list_settings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("settings.view")
    word = (search or "").strip().lower()
    keys = [k for k in DEFAULT_SETTINGS if word in f"{k} {' '.join(SETTING_TEXT[k])}".lower()]
    rows = (await db.execute(select(InvSetting).where(InvSetting.tenant_id == ctx.tenant_id).order_by(InvSetting.effective_from.desc(), InvSetting.created_at.desc()))).scalars().all()
    past: Dict[str, List[InvSetting]] = defaultdict(list)
    for r in rows:
        past[r.key].append(r)
    names = await people(db, [r.created_by for r in rows])
    items = [{"key": k, "name": SETTING_TEXT[k][0], "about": SETTING_TEXT[k][1], "value": await get_setting(db, ctx.tenant_id, k), "isDefault": not past[k],
              "versions": [{"value": loads(r.value_json, None), "effectiveFrom": r.effective_from, "reason": r.reason, "createdBy": names.get(r.created_by, r.created_by), "createdAt": r.created_at} for r in past[k][:10]]} for k in keys[skip:skip + limit]]
    return page(items, len(keys), skip, limit)


@router.put("/settings/{key}")
async def change_setting(key: str, p: SettingIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """A new version from a day; older ones are kept, so a past decision can still be explained."""
    from app.api.v1.uch.oversight import _same_shape  # that module reads others that read this one
    ctx.require("settings.manage")
    if key not in DEFAULT_SETTINGS:
        raise not_found("This setting was not found.")
    start = p.effective_from or today()
    if start < today():
        raise bad_request("A setting changes from today or later.")
    _same_shape(DEFAULT_SETTINGS[key], p.value, SETTING_TEXT[key][0], key in OPEN_MAPS)
    _check(key, p.value)
    old = await get_setting(db, ctx.tenant_id, key, start)
    if old == p.value:
        raise bad_request("Nothing was changed.")
    db.add(InvSetting(tenant_id=ctx.tenant_id, key=key, value_json=dumps(p.value), effective_from=start, reason=p.reason, created_by=ctx.username))
    audit(db, ctx, "SETTING_CHANGED", "setting", key, old, {"value": p.value, "effectiveFrom": start, "reason": p.reason})
    await db.flush()
    if key in ("integrationLinks", "accounts") and start == today():
        await join_all(db, ctx)
    await db.commit()
    return {"message": f"{SETTING_TEXT[key][0]} saved, from {day_text(start)}."}
