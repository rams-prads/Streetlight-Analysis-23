"""
Workers and their safety gear (SRS INV-FR-012): what each kind of worker is due and how often, what they were given, and when the next is due. Gear is given
out of a store like any other stock, against the worker instead of a job.
"""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, add_months, amount, qty
from app.core.module_kit import bad_request, conflict, counted, day_text, not_found, page, paginate, today, utcnow
from app.db.inv_care_models import InvGearIssue, InvTool, InvToolLoan, InvWorker
from app.db.inv_models import InvItem
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import FileIn, GearIn, WorkerIn

from .common import InvContext, audit, departments, get_setting, history, inv_context, items_of, load_store, my_departments, named, new_doc_no, note, people, stores_of, wards_of
from .items import plain, read_rows
from .ledger import Why, free_total, give_out, lock_items
from .oversight import QUEUES, waiting

router = APIRouter()
# (item id, how many, after how many months again)
Due = Tuple[str, Decimal, int]


async def entitlements(db: AsyncSession, ctx: InvContext) -> Dict[str, List[Due]]:
    """kind of worker -> what they are due. A line whose item is not in the list any more is left out."""
    if "gear" not in ctx.extra:
        rules = await get_setting(db, ctx.tenant_id, "gear")
        codes = {x["item"].upper() for r in rules for x in r["items"] if x.get("item")}
        ids = dict((await db.execute(select(InvItem.code, InvItem.id).where(InvItem.tenant_id == ctx.tenant_id, InvItem.code.in_(codes or {""})))).all())
        ctx.extra["gear"] = {r["kind"]: [(ids[x["item"].upper()], qty(x["quantity"]), int(x["months"])) for x in r["items"] if (x.get("item") or "").upper() in ids] for r in rules}
    return ctx.extra["gear"]


async def standing(db: AsyncSession, ctx: InvContext, workers: Sequence[InvWorker], day: Optional[datetime.date] = None) -> Dict[str, List[Dict[str, Any]]]:
    """worker id -> each item they are due: how many now, and when the next is. What was given counts until it is due again."""
    day, G = day or today(), InvGearIssue
    rules = await entitlements(db, ctx)
    covers: Dict[Tuple[str, str], Tuple[Decimal, datetime.date]] = {}
    for worker_id, item_id, n, first in (await db.execute(select(G.worker_id, G.item_id, func.sum(G.quantity), func.min(G.due_again_on)).where(G.tenant_id == ctx.tenant_id, G.due_again_on > day).group_by(G.worker_id, G.item_id))).all():
        covers[(worker_id, item_id)] = (qty(n), first)
    last = {(w, i): d for w, i, d in (await db.execute(select(G.worker_id, G.item_id, func.max(G.given_on)).where(G.tenant_id == ctx.tenant_id).group_by(G.worker_id, G.item_id))).all()}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for w in workers:
        rows = []
        for item_id, n, months in (rules.get(w.kind or "") or []) if w.left_on is None or w.left_on >= day else []:
            have, first = covers.get((w.id, item_id), (NIL, None))
            now = max(qty(n - have), NIL)
            rows.append({"itemId": item_id, "quantity": n, "months": months, "due": now, "lastOn": last.get((w.id, item_id)), "nextOn": day if now else first})
        out[w.id] = rows
    return out


# ---- the list of workers ------------------------------------------------------------------------------------------------

async def reach(db: AsyncSession, ctx: InvContext):
    """A department's officer sees the department's own workers."""
    return true() if ctx.can("workers.manage") or ctx.can("gear.manage") or ctx.can("value.view") else InvWorker.department.in_(await my_departments(db, ctx) or [""])


async def load_worker(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvWorker:
    stmt = select(InvWorker).where(InvWorker.tenant_id == ctx.tenant_id, func.upper(InvWorker.worker_no) == no.strip().upper(), await reach(db, ctx))
    w = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if w is None:
        raise not_found(f"Worker {no} was not found.")
    return w


async def _check(db: AsyncSession, ctx: InvContext, p: WorkerIn) -> Dict[str, Any]:
    if not named(await departments(db, ctx), p.department):
        raise bad_request("Choose the department from the list.")
    if p.kind and p.kind not in [r["kind"] for r in await get_setting(db, ctx.tenant_id, "gear")]:
        raise bad_request("Choose the kind of work from the list.")
    if p.ward_id and not await db.scalar(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.id == p.ward_id)):
        raise bad_request("Choose the ward from the list.")
    if p.joined_on > today():
        raise bad_request("The first day has not come yet.")
    return p.model_dump(exclude={"worker_no"})


async def add_worker(db: AsyncSession, ctx: InvContext, p: WorkerIn) -> InvWorker:
    no = p.worker_no.upper()
    if await db.scalar(select(InvWorker.id).where(InvWorker.tenant_id == ctx.tenant_id, InvWorker.worker_no == no)):
        raise conflict(f"{no} is in the list already.")
    w = InvWorker(tenant_id=ctx.tenant_id, worker_no=no, added_by=ctx.username, **await _check(db, ctx, p))
    db.add(w)
    audit(db, ctx, "WORKER_ADDED", "worker", no, None, {"name": w.name})
    await db.flush()
    return w


@router.post("/workers", status_code=201)
async def create_worker(p: WorkerIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("workers.manage")
    w = await add_worker(db, ctx, p)
    await db.commit()
    return {"workerNo": w.worker_no, "message": f"{w.name} is in the list."}


@router.put("/workers/{no}")
async def change_worker(no: str, p: WorkerIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("workers.manage")
    w = await load_worker(db, ctx, no, lock=True)
    if p.worker_no.upper() != w.worker_no:
        raise bad_request("A worker keeps the same number.")
    held = await db.scalar(select(func.count(InvToolLoan.id)).where(InvToolLoan.worker_id == w.id, InvToolLoan.state == "OUT"))
    if p.left_on and held:
        raise bad_request(f"{w.name} still has {counted(held, 'tool')}. Take {'it' if held == 1 else 'them'} back, or record {'it' if held == 1 else 'them'} as lost, before the last day is entered.")
    new = await _check(db, ctx, p)
    old = {k: getattr(w, k) for k in new}
    changed = [k for k in new if new[k] != old[k]]
    for k in changed:
        setattr(w, k, new[k])
    if changed:
        audit(db, ctx, "WORKER_CHANGED", "worker", w.worker_no, {k: old[k] for k in changed}, {"name": w.name, **{k: new[k] for k in changed}})
        if "left_on" in changed and w.left_on:
            note(db, ctx, "WORKER", w.worker_no, f"Left the service on {day_text(w.left_on)}")
    await db.commit()
    return {"workerNo": w.worker_no, "message": f"{w.name} is saved."}


@router.post("/workers/file", status_code=201)
async def load_workers(p: FileIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Adds the workers of a file. Nothing is added unless every row is right."""
    ctx.require("workers.manage")
    deps = {k: d["code"] for d in await departments(db, ctx) for k in (d["name"].lower(), d["code"].lower())}
    kinds = {k: r["kind"] for r in await get_setting(db, ctx.tenant_id, "gear") for k in (r["name"].lower(), r["kind"].lower())}
    wards = {str(w.ward_number): w.id for w in (await wards_of(db, ctx.tenant_id)).values()}
    have = set((await db.execute(select(InvWorker.worker_no).where(InvWorker.tenant_id == ctx.tenant_id))).scalars().all())
    good, errors = [], []
    for line, r in enumerate(read_rows(p.csv, ["number", "name", "department", "joined"]), start=2):
        problem = next((text for wrong, text in (
            (r["department"].lower() not in deps, "the department is not in the list"),
            (r.get("work") and r["work"].lower() not in kinds, f"the work has to be one of {', '.join(x['name'] for x in await get_setting(db, ctx.tenant_id, 'gear'))}"),
            (r.get("ward") and r["ward"] not in wards, f"there is no ward {r.get('ward')}"), (r["number"].upper() in have, f"{r['number']} is there already")) if wrong), None)
        if problem:
            errors.append(f"Row {line}: {problem}.")
            continue
        try:
            good.append(WorkerIn(worker_no=r["number"], name=r["name"], department=deps[r["department"].lower()], kind=kinds.get(r.get("work", "").lower()), ward_id=wards.get(r.get("ward", "")), mobile=r.get("mobile") or None,
                                 sizes=r.get("sizes") or None, joined_on=r["joined"]))
            have.add(r["number"].upper())
        except ValidationError as e:
            errors.append(f"Row {line}: {plain(e)}")
    if errors:
        raise bad_request("Nothing was added. " + " ".join(errors[:8]) + (f" And {len(errors) - 8} more." if len(errors) > 8 else ""))
    for w in good:
        await add_worker(db, ctx, w)
    await db.commit()
    return {"added": len(good), "message": f"{counted(len(good), 'worker')} added to the list."}


async def rows_of(db: AsyncSession, ctx: InvContext, workers: Sequence[InvWorker]) -> List[Dict[str, Any]]:
    deps, kinds, wards = await departments(db, ctx), await get_setting(db, ctx.tenant_id, "gear"), await wards_of(db, ctx.tenant_id)
    dues = await standing(db, ctx, workers)
    items = await items_of(db, ctx.tenant_id, [x["itemId"] for rows in dues.values() for x in rows])
    L = InvToolLoan
    tools = dict((await db.execute(select(L.worker_id, func.count(L.id)).where(L.tenant_id == ctx.tenant_id, L.state == "OUT").group_by(L.worker_id))).all())
    return [{"workerNo": w.worker_no, "name": w.name, "kind": w.kind, "kindText": next((k["name"] for k in kinds if k["kind"] == w.kind), None), "department": w.department,
             "departmentName": (named(deps, w.department) or {}).get("name") or w.department, "ward": wards[w.ward_id].ward_number if w.ward_id in wards else None, "wardId": w.ward_id, "mobile": w.mobile, "sizes": w.sizes, "joinedOn": w.joined_on,
             "leftOn": w.left_on, "due": [{"item": items[x["itemId"]].code, "name": items[x["itemId"]].name, "unit": items[x["itemId"]].unit, "quantity": x["due"]} for x in dues[w.id] if x["due"] > 0],
             "nextOn": min((x["nextOn"] for x in dues[w.id] if x["nextOn"]), default=None), "tools": tools.get(w.id, 0)} for w in workers]


@router.get("/workers")
async def list_workers(search: Optional[str] = Query(None), view: str = Query("all"), department: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: due (some gear is due now), all, left."""
    ctx.require("workers.view")
    W, day = InvWorker, today()
    base = [W.tenant_id == ctx.tenant_id, await reach(db, ctx)]
    here = or_(W.left_on.is_(None), W.left_on >= day)
    everyone = (await db.execute(select(W).where(*base, here))).scalars().all()
    dues = await standing(db, ctx, everyone)
    due = [w.id for w in everyone if any(x["due"] > 0 for x in dues[w.id])]
    views = {"due": [here, W.id.in_(due or [""])], "all": [here], "left": [~here, W.left_on.is_not(None)]}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(W).where(*base, *views[view])
    if department:
        stmt = stmt.where(W.department == department.upper())
    if kind:
        stmt = stmt.where(W.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(W.name.ilike(like), W.worker_no.ilike(like), W.mobile.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(W.name, W.worker_no), skip, limit)
    left = await db.scalar(select(func.count(W.id)).where(*base, *views["left"])) or 0
    return {**page(await rows_of(db, ctx, [w for (w,) in rows]), total, skip, limit), "counts": {"due": len(due), "all": len(everyone), "left": left},
            "kinds": [{"value": k["kind"], "text": k["name"]} for k in await get_setting(db, ctx.tenant_id, "gear")], "departments": [{"value": d["code"], "text": d["name"]} for d in await departments(db, ctx)]}


@router.get("/workers/{no}")
async def get_worker(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("workers.view")
    w = await load_worker(db, ctx, no)
    G, L, T = InvGearIssue, InvToolLoan, InvTool
    rows = (await standing(db, ctx, [w]))[w.id]
    given = (await db.execute(select(G).where(G.worker_id == w.id).order_by(G.given_at.desc(), G.id).limit(100))).scalars().all()
    loans = (await db.execute(select(L, T).join(T, T.id == L.tool_id).where(L.worker_id == w.id).order_by(L.state != "OUT", L.lent_on.desc(), L.loan_no.desc()).limit(50))).all()
    items = await items_of(db, ctx.tenant_id, [x["itemId"] for x in rows] + [g.item_id for g in given] + [t.item_id for _, t in loans])
    free = await free_total(db, ctx.tenant_id, [x["itemId"] for x in rows])
    stores, names, sees = await stores_of(db, ctx.tenant_id), await people(db, [g.given_by for g in given]), ctx.can("value.view")
    label = lambda i: {"item": items[i].code, "name": items[i].name, "unit": items[i].unit}  # noqa: E731
    return {**(await rows_of(db, ctx, [w]))[0], "gear": [{**label(x["itemId"]), **{k: x[k] for k in ("quantity", "months", "due", "lastOn", "nextOn")}, "free": free.get(x["itemId"], NIL)} for x in rows],
            "given": [{**label(g.item_id), "gearNo": g.gear_no, "quantity": g.quantity, "value": g.value if sees else None, "givenOn": g.given_on, "dueAgainOn": g.due_again_on, "earlyBecause": g.early_because, "store": stores[g.store_id].name,
                       "givenBy": names.get(g.given_by, g.given_by)} for g in given],
            "loans": [{**label(t.item_id), "loanNo": x.loan_no, "toolNo": t.tool_no, "lentOn": x.lent_on, "dueOn": x.due_on, "returnedOn": x.returned_on, "state": x.state, "damaged": x.damaged, "recover": x.recover if sees or x.recover else None,
                       "recoveredOn": x.recovered_on, "late": x.state == "OUT" and x.due_on < today()} for x, t in loans],
            "history": await history(db, ctx.tenant_id, "WORKER", w.worker_no),
            "may": {"gear": w.left_on is None and ctx.can("gear.manage"), "tools": w.left_on is None and ctx.can("tools.manage"), "change": ctx.can("workers.manage")}}


# ---- giving gear --------------------------------------------------------------------------------------------------------

async def give_gear(db: AsyncSession, ctx: InvContext, no: str, p: GearIn) -> str:
    w = await load_worker(db, ctx, no, lock=True)
    if p.client_key and (same := await db.scalar(select(InvGearIssue.gear_no).where(InvGearIssue.tenant_id == ctx.tenant_id, InvGearIssue.client_key == p.client_key))):
        return same
    if w.left_on:
        raise bad_request(f"{w.name} has left the service.")
    store = await load_store(db, ctx, p.store)
    ctx.ensure_store(store.id)
    codes = [x.item.upper() for x in p.lines]
    if len(set(codes)) < len(codes):
        raise bad_request("The same item is there twice. Put it in one line.")
    found = {i.code: i for i in (await db.execute(select(InvItem).where(InvItem.tenant_id == ctx.tenant_id, InvItem.code.in_(codes)))).scalars().all()}
    due = {x["itemId"]: x for x in (await standing(db, ctx, [w]))[w.id]}
    early = []
    for x in p.lines:
        item = found.get(x.item.upper())
        if item is None or item.id not in due:
            raise bad_request(f"{item.name if item else x.item} is not something {w.name}’s kind of work is due. Give it on a request instead.")
        if x.quantity > due[item.id]["due"]:
            line = due[item.id]
            early.append(f"{item.name} is due again on {day_text(line['nextOn'])}" if line["due"] <= 0 else f"only {amount(line['due'], item.unit)} of {item.name} is due")
    if early and not p.early_because:
        text = "; ".join(early)
        raise bad_request(f"{text[0].upper()}{text[1:]}. Say why more is given now, for example that the last was torn at work.")
    items = await lock_items(db, ctx, [i.id for i in found.values()])
    gear_no, told = await new_doc_no(db, ctx.tenant_id, "GER"), []
    function = (named(await departments(db, ctx), w.department) or {}).get("function") or None
    for x in p.lines:
        item = items[found[x.item.upper()].id]
        taken = await give_out(db, ctx, item, store, x.quantity, Why("GEAR", gear_no, department=w.department, function=function, job_type="OTHER", job_ref=w.worker_no, note=w.name))
        rule = due[item.id]
        db.add(InvGearIssue(tenant_id=ctx.tenant_id, gear_no=gear_no, worker_id=w.id, item_id=item.id, store_id=store.id, quantity=qty(x.quantity), value=sum((t.value for t in taken), ZERO), given_on=today(),
                            due_again_on=add_months(today(), rule["months"]), early_because=p.early_because if x.quantity > rule["due"] else None, client_key=p.client_key, given_by=ctx.username, given_at=utcnow()))
        told.append(f"{amount(x.quantity, item.unit)} of {item.name}")
    note(db, ctx, "WORKER", w.worker_no, f"Given: {'; '.join(told)}, {gear_no}" + (f". Early, because: {p.early_because}" if early else ""))
    audit(db, ctx, "GEAR_GIVEN", "worker", w.worker_no, None, {"name": w.name, "items": len(p.lines), "gear": gear_no, "early": p.early_because if early else None})
    await db.flush()
    return gear_no


@router.post("/workers/{no}/gear", status_code=201)
async def give_worker(no: str, p: GearIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gear.manage")
    gear_no = await give_gear(db, ctx, no, p)
    await db.commit()
    return {"gearNo": gear_no, "message": f"Recorded, {gear_no}. The next is worked out from today."}


@router.get("/gear/needed")
async def gear_needed(days: int = Query(30, ge=0, le=365), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """How much gear falls due in the coming days, against what is free: what to buy before the workers have to wait."""
    ctx.require("workers.view")
    W, day = InvWorker, today() + datetime.timedelta(days=days)
    workers = (await db.execute(select(W).where(W.tenant_id == ctx.tenant_id, or_(W.left_on.is_(None), W.left_on >= today()), await reach(db, ctx)))).scalars().all()
    need: Dict[str, List[Any]] = defaultdict(lambda: [NIL, 0])
    for rows in (await standing(db, ctx, workers, day)).values():
        for x in rows:
            if x["due"] > 0:
                need[x["itemId"]][0] += x["due"]
                need[x["itemId"]][1] += 1
    items, free = await items_of(db, ctx.tenant_id, need), await free_total(db, ctx.tenant_id, list(need))
    word = (search or "").strip().lower()
    out = [{"item": i.code, "name": i.name, "unit": i.unit, "needed": need[i.id][0], "workers": need[i.id][1], "free": free[i.id], "short": max(qty(need[i.id][0] - free[i.id]), NIL)} for i in items.values() if word in f"{i.code} {i.name}".lower()]
    out.sort(key=lambda x: (-(x["short"] > 0), x["name"]))
    return page(out[skip:skip + limit], len(out), skip, limit)


@router.get("/gear")
async def list_gear(search: Optional[str] = Query(None), view: str = Query("all"), item: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                    limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What was given to whom, the latest first. `view`: early (before it was due) or all."""
    ctx.require("workers.view")
    G, W, I = InvGearIssue, InvWorker, InvItem
    if view not in ("early", "all"):
        raise bad_request("Choose a list from the page.")
    base = [G.tenant_id == ctx.tenant_id, await reach(db, ctx)]
    stmt = select(G, W, I).join(W, W.id == G.worker_id).join(I, I.id == G.item_id).where(*base, *([G.early_because.is_not(None)] if view == "early" else []), *([G.given_on >= since] if since else []), *([G.given_on <= until] if until else []))
    if item:
        stmt = stmt.where(I.code == item.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(W.name.ilike(like), W.worker_no.ilike(like), I.name.ilike(like), G.gear_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(G.given_at.desc(), G.gear_no.desc(), I.name), skip, limit)
    stores, names, sees = await stores_of(db, ctx.tenant_id), await people(db, [g.given_by for g, _, _ in rows]), ctx.can("value.view")
    count = lambda *w: db.scalar(select(func.count(G.id)).join(W, W.id == G.worker_id).where(*base, *w))  # noqa: E731
    return {**page([{"gearNo": g.gear_no, "workerNo": w.worker_no, "worker": w.name, "item": i.code, "name": i.name, "unit": i.unit, "quantity": g.quantity, "value": g.value if sees else None, "givenOn": g.given_on, "dueAgainOn": g.due_again_on,
                     "earlyBecause": g.early_because, "store": stores[g.store_id].name, "givenBy": names.get(g.given_by, g.given_by)} for g, w, i in rows], total, skip, limit),
            "counts": {"early": await count(G.early_because.is_not(None)) or 0, "all": await count() or 0}}


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    if not ctx.can("gear.manage"):
        return []
    return waiting("workers", "due", "Workers due safety gear", (await list_workers(None, "due", None, None, 0, 1, ctx, db))["total"])


QUEUES.append(_waiting)
