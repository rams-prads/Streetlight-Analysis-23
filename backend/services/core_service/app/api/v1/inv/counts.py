"""
Counting what really lies in the stores (SRS INV-FR-013): the yearly check of a whole store, and small counts of the items that matter most. Whoever counts
is not shown the recorded figure. That figure is read at the very moment a shelf is counted, so stock given out before or after makes no difference. What
differs is counted again or explained; each explanation goes to somebody else for a decision (corrections.py), and only then does the stock change.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import ZERO, add_months, amount, money, qty
from app.core.module_kit import bad_request, conflict, counted, day_text, forbidden, loads, local_day, not_found, page, paginate, today, utcnow
from app.db.inv_care_models import InvCount, InvCountLine
from app.db.inv_models import InvBin, InvCorrection, InvItem, InvStock, InvStore
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import AgainIn, CountedIn, CountIn, FoundIn, ReasonIn, SettleIn

from .common import ACCOUNTS, KEEPER, STORES, InvContext, audit, bins_of, get_setting, history, inv_context, items_of, load_bin, load_item, load_store, named, new_doc_no, note, people, stores_of
from .corrections import AFTER, BARRED, ask_correction
from .items import unit_cost
from .jobs import JOBS
from .ledger import lock_items
from .oversight import QUEUES, count, waiting
from .planning import worked_out

router = APIRouter()
KINDS = {"YEARLY": "Yearly check", "CYCLE": "Regular count", "SPOT": "Spot check"}
STATES = {"OPEN": "To be counted", "COUNTED": "Differences to settle", "SETTLING": "Waiting for a decision", "DONE": "Done", "STOPPED": "Stopped"}


async def load_count(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvCount:
    stmt = select(InvCount).where(InvCount.tenant_id == ctx.tenant_id, InvCount.count_no == no.strip().upper(), ctx.in_stores(InvCount.store_id))
    c = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if c is None:
        raise not_found(f"Count {no} was not found.")
    return c


async def lines_of(db: AsyncSession, c: InvCount) -> List[InvCountLine]:
    return list((await db.execute(select(InvCountLine).where(InvCountLine.count_id == c.id).order_by(InvCountLine.line_no).execution_options(populate_existing=True))).scalars().all())


# ---- starting a count -----------------------------------------------------------------------------------------------------

async def last_counted(db: AsyncSession, tenant_id: str) -> Dict[Tuple[str, str], datetime.date]:
    X, C = InvCountLine, InvCount
    rows = (await db.execute(select(X.store_id, X.item_id, func.max(X.counted_at)).join(C, C.id == X.count_id).where(X.tenant_id == tenant_id, X.counted_at.is_not(None), C.state != "STOPPED").group_by(X.store_id, X.item_id))).all()
    return {(s, i): local_day(at) for s, i, at in rows}


async def due_items(db: AsyncSession, ctx: InvContext) -> Dict[str, List[Tuple[datetime.date, str]]]:
    """store id -> (since when it is due, item id), the longest due first. A item is counted oftener the more money goes through it."""
    rule, S = await get_setting(db, ctx.tenant_id, "counts"), InvStock
    rows = (await db.execute(select(S.store_id, S.item_id, func.min(S.since)).where(S.tenant_id == ctx.tenant_id, S.quantity > 0, S.state != "TOOL").group_by(S.store_id, S.item_id))).all()
    items = await items_of(db, ctx.tenant_id, {i for _, i, _ in rows})
    ordered = list(items.values())
    rank = {items_id.id: x["rank"] for items_id, x in zip(ordered, await worked_out(db, ctx, ordered))} if ordered else {}
    seen, out = await last_counted(db, ctx.tenant_id), {}
    for store_id, item_id, since in rows:
        due = add_months(seen.get((store_id, item_id), since), int(rule[f"months{rank[item_id]}"]))
        if due <= today():
            out.setdefault(store_id, []).append((due, item_id))
    return {s: sorted(v) for s, v in out.items()}


async def start_count(db: AsyncSession, ctx: InvContext, p: CountIn) -> InvCount:
    store = await load_store(db, ctx, p.store)
    if p.due_on < today():
        raise bad_request("The day it has to be done by is in the past.")
    if p.counter:
        role = await db.scalar(select(User.role).where(User.tenant_id == ctx.tenant_id, User.username == p.counter, User.is_active.is_(True)))
        if role not in STORES | KEEPER | ACCOUNTS:
            raise bad_request("Choose who counts from the list.")
    keepers = loads(store.keepers_json, [])
    if p.kind == "YEARLY" and (not p.counter or p.counter in keepers):
        raise bad_request("The yearly check is made by somebody who does not keep this store. Choose who counts.")
    if p.counter and role in KEEPER and p.counter not in keepers:
        raise bad_request("A storekeeper counts in their own stores only.")
    if await db.scalar(select(InvCount.id).where(InvCount.store_id == store.id, InvCount.kind == p.kind, InvCount.state.in_(("OPEN", "COUNTED", "SETTLING"))).limit(1)) and p.kind != "SPOT":
        raise conflict(f"A {KINDS[p.kind].lower()} of {store.name} is not finished yet.")
    S, I = InvStock, InvItem
    stmt, what = select(S, I).join(I, I.id == S.item_id).where(S.store_id == store.id, S.quantity > 0, S.state != "TOOL"), "Everything in the store"
    if p.kind == "CYCLE":
        ids = [i for _, i in (await due_items(db, ctx)).get(store.id, [])][:int((await get_setting(db, ctx.tenant_id, "counts"))["atOnce"])]
        if not ids:
            raise bad_request(f"Nothing in {store.name} is due to be counted.")
        stmt, what = stmt.where(S.item_id.in_(ids)), f"{counted(len(ids), 'item')} due to be counted"
    if p.kind == "SPOT":
        if p.items:
            chosen = [await load_item(db, ctx, x) for x in p.items]
            stmt, what = stmt.where(S.item_id.in_([x.id for x in chosen])), chosen[0].name if len(chosen) == 1 else counted(len(chosen), "item")
        if p.category:
            kind = named(await get_setting(db, ctx.tenant_id, "categories"), p.category)
            if not kind:
                raise bad_request("Choose the kind of item from the list.")
            stmt, what = stmt.where(I.category == p.category), kind["name"]
        if p.bin:
            shelf = await load_bin(db, ctx, store, p.bin)
            stmt, what = stmt.where(S.bin_id == shelf), (what + ", " if p.items or p.category else "") + f"shelf {p.bin.upper()}"
    rows = (await db.execute(stmt.join(InvBin, InvBin.id == S.bin_id, isouter=True).order_by(InvBin.code.is_(None), InvBin.code, I.name, S.expires_on.is_(None), S.expires_on, S.lot_no, S.state))).all()
    if not rows:
        raise bad_request("There is nothing to count there.")
    c = InvCount(tenant_id=ctx.tenant_id, count_no=await new_doc_no(db, ctx.tenant_id, "CNT"), kind=p.kind, store_id=store.id, what=what[:200], due_on=p.due_on, counter=p.counter, planned_by=ctx.username, planned_at=utcnow())
    db.add(c)
    await db.flush()
    for n, (s, i) in enumerate(rows, start=1):
        db.add(InvCountLine(tenant_id=ctx.tenant_id, count_id=c.id, line_no=n, item_id=i.id, store_id=store.id, bin_id=s.bin_id, lot_no=s.lot_no, expires_on=s.expires_on, from_state=s.state))
    note(db, ctx, "COUNT", c.count_no, f"{KINDS[p.kind]} of {store.name} started: {what[0].lower()}{what[1:]}, by {day_text(p.due_on)}")
    audit(db, ctx, "COUNT_STARTED", "count", c.count_no, None, {"kind": KINDS[p.kind], "store": store.name, "lines": len(rows)})
    await db.flush()
    return c


@router.post("/counts", status_code=201)
async def create_count(p: CountIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("count.plan")
    c = await start_count(db, ctx, p)
    await db.commit()
    return {"countNo": c.count_no, "message": f"{c.count_no} is started."}


# ---- counting ---------------------------------------------------------------------------------------------------------------

def _may_count(ctx: InvContext, c: InvCount) -> bool:
    return c.state == "OPEN" and ctx.can("count.do") and (ctx.store_ids is None or c.store_id in ctx.store_ids) and (c.counter is None or c.counter == ctx.username)


def _ensure_counting(ctx: InvContext, c: InvCount) -> None:
    if c.state != "OPEN":
        raise conflict(f"{c.count_no}: {STATES[c.state].lower()}.")
    if not _may_count(ctx, c):
        raise forbidden("Somebody else was chosen to make this count.")


async def _write(db: AsyncSession, ctx: InvContext, x: InvCountLine, item: InvItem, much: Decimal, text: Optional[str]) -> None:
    """The item is locked, so what is read here is what lies there at this moment."""
    S = InvStock
    there = qty(await db.scalar(select(func.sum(S.quantity)).where(S.store_id == x.store_id, S.item_id == x.item_id, S.bin_id == x.bin_id, S.lot_no == x.lot_no, S.state == x.from_state)) or 0)
    x.counted, x.recorded, x.difference = qty(much), there, qty(much - there)
    x.est_value = money(unit_cost(item) * x.difference)
    x.counted_by, x.counted_at, x.times, x.note, x.reason = ctx.username, utcnow(), x.times + 1, text, None


@router.post("/counts/{no}/count")
async def count_line(no: str, p: CountedIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("count.do")
    c = await load_count(db, ctx, no, lock=True)
    _ensure_counting(ctx, c)
    x = next((x for x in await lines_of(db, c) if x.id == p.line_id), None)
    if x is None:
        raise not_found("This line is not on the count.")
    item = (await lock_items(db, ctx, [x.item_id]))[x.item_id]
    await _write(db, ctx, x, item, p.counted, p.note)
    await db.flush()
    left = await count(db, InvCountLine.id, InvCountLine.count_id == c.id, InvCountLine.counted.is_(None))
    await db.commit()
    return {"left": left, "message": f"{amount(p.counted, item.unit)} of {item.name} counted."}


@router.post("/counts/{no}/found", status_code=201)
async def found_extra(no: str, p: FoundIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Something that lies there and is not on the list."""
    ctx.require("count.do")
    c = await load_count(db, ctx, no, lock=True)
    _ensure_counting(ctx, c)
    store, item = (await stores_of(db, ctx.tenant_id))[c.store_id], await load_item(db, ctx, p.item)
    if item.shelf_days and not p.expires_on:
        raise bad_request(f"{item.name} expires. Give the last day printed on it.")
    shelf, lot, lines = await load_bin(db, ctx, store, p.bin), p.lot_no or "", await lines_of(db, c)
    if any(x.item_id == item.id and x.bin_id == shelf and x.lot_no == lot for x in lines):
        raise conflict(f"{item.name} on this shelf is on the list already. Enter it there.")
    item = (await lock_items(db, ctx, [item.id]))[item.id]
    x = InvCountLine(tenant_id=ctx.tenant_id, count_id=c.id, line_no=max(x.line_no for x in lines) + 1, item_id=item.id, store_id=store.id, bin_id=shelf, lot_no=lot, expires_on=p.expires_on, found_extra=True, times=0)
    db.add(x)
    await _write(db, ctx, x, item, p.counted, p.note)
    await db.commit()
    return {"lineId": x.id, "message": f"{amount(p.counted, item.unit)} of {item.name} added to the count."}


@router.post("/counts/{no}/hand-in")
async def hand_in(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """The count is finished: only now are the differences shown."""
    ctx.require("count.do")
    c = await load_count(db, ctx, no, lock=True)
    _ensure_counting(ctx, c)
    lines = await lines_of(db, c)
    left = sum(1 for x in lines if x.counted is None)
    if left:
        raise bad_request(f"{counted(left, 'line')} {'is' if left == 1 else 'are'} still to be counted. Enter 0 where nothing lies.")
    off = [x for x in lines if x.difference]
    c.state, c.handed_in_by, c.handed_in_at = "COUNTED" if off else "DONE", ctx.username, utcnow()
    c.done_at = None if off else utcnow()
    text = f"{counted(len(off), 'line')} of {len(lines)} differ{'s' if len(off) == 1 else ''}" if off else f"All {len(lines)} lines agree"
    note(db, ctx, "COUNT", c.count_no, f"Counted. {text}")
    audit(db, ctx, "COUNT_HANDED_IN", "count", c.count_no, None, {"lines": len(lines), "differences": len(off)})
    await db.commit()
    return {"state": c.state, "differences": len(off), "message": f"{text}."}


@router.post("/counts/{no}/again")
async def count_again(no: str, p: AgainIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("count.plan")
    c = await load_count(db, ctx, no, lock=True)
    if c.state != "COUNTED":
        raise conflict(f"{c.count_no}: {STATES[c.state].lower()}.")
    lines = {x.id: x for x in await lines_of(db, c)}
    if not set(p.line_ids) <= set(lines) or any(not lines[i].difference or lines[i].correction_no for i in p.line_ids):
        raise bad_request("Choose lines that differ.")
    for i in set(p.line_ids):
        x = lines[i]
        x.counted = x.recorded = x.difference = x.reason = None
        x.est_value = ZERO
    c.state = "OPEN"
    note(db, ctx, "COUNT", c.count_no, f"{counted(len(set(p.line_ids)), 'line')} to be counted again")
    audit(db, ctx, "COUNT_AGAIN", "count", c.count_no, None, {"lines": len(set(p.line_ids))})
    await db.commit()
    return {"message": f"{counted(len(set(p.line_ids)), 'line')} will be counted again."}


# ---- settling the differences -----------------------------------------------------------------------------------------------

@router.post("/counts/{no}/settle")
async def settle(no: str, p: SettleIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Why each line differs. Every reason becomes a correction for somebody else to decide on."""
    ctx.require("count.plan")
    c = await load_count(db, ctx, no, lock=True)
    if c.state != "COUNTED":
        raise conflict(f"{c.count_no}: {STATES[c.state].lower()}.")
    lines = {x.id: x for x in await lines_of(db, c)}
    open_ = {i for i, x in lines.items() if x.difference and not x.correction_no}
    said = {x.line_id: x.reason for x in p.lines}
    if set(said) != open_:
        raise bad_request("Give the reason for every line that differs.")
    items = await lock_items(db, ctx, [lines[i].item_id for i in said])
    for i, reason in said.items():
        x = lines[i]
        made = await ask_correction(db, ctx, kind="COUNT", item=items[x.item_id], quantity=x.difference, reason=reason, store_id=x.store_id, bin_id=x.bin_id, lot_no=x.lot_no, expires_on=x.expires_on, from_state=x.from_state,
                                    ref=("COUNT", c.count_no), line_id=x.id)
        x.reason, x.correction_no = reason, made.correction_no
    c.state = "SETTLING"
    note(db, ctx, "COUNT", c.count_no, f"{counted(len(said), 'difference')} explained and sent for a decision")
    audit(db, ctx, "COUNT_SETTLED", "count", c.count_no, None, {"differences": len(said)})
    await db.commit()
    return {"message": f"{counted(len(said), 'correction')} sent for a decision."}


async def _not_the_counter(db: AsyncSession, ctx: InvContext, c: InvCorrection) -> None:
    ctx.not_own(await db.scalar(select(InvCountLine.counted_by).where(InvCountLine.id == (c.line_id or ""))), "made this count")


async def _decided(db: AsyncSession, ctx: InvContext, c: InvCorrection, approved: bool) -> None:
    x = await db.scalar(select(InvCountLine).where(InvCountLine.id == (c.line_id or "")).with_for_update())
    one = await load_count(db, ctx, c.ref_no, lock=True)
    if not approved:
        x.correction_no = None
        one.state = "COUNTED"
        note(db, ctx, "COUNT", one.count_no, f"{c.correction_no} was refused: {c.decide_note}. Count it again or explain it better")
        return
    await db.flush()
    if one.state == "SETTLING" and not await count(db, InvCorrection.id, InvCorrection.tenant_id == ctx.tenant_id, InvCorrection.ref_type == "COUNT", InvCorrection.ref_no == one.count_no, InvCorrection.state == "ASKED"):
        one.state, one.done_at = "DONE", utcnow()
        note(db, ctx, "COUNT", one.count_no, "Every difference is settled and the stock is corrected")


@router.post("/counts/{no}/stop")
async def stop(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("count.plan")
    c = await load_count(db, ctx, no, lock=True)
    if c.state not in ("OPEN", "COUNTED"):
        raise conflict(f"{c.count_no}: {STATES[c.state].lower()}.")
    if any(x.correction_no for x in await lines_of(db, c)):
        raise bad_request("Some of its differences are decided already, so it has to be finished.")
    c.state, c.stop_reason, c.done_at = "STOPPED", p.reason, utcnow()
    note(db, ctx, "COUNT", c.count_no, f"Stopped: {p.reason}")
    audit(db, ctx, "COUNT_STOPPED", "count", c.count_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": f"{c.count_no} is stopped."}


# ---- reading ----------------------------------------------------------------------------------------------------------------

@router.get("/counts/setup")
async def count_setup(ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """For starting a count: who may count, and what is due where."""
    ctx.require("count.plan")
    stores, due = await stores_of(db, ctx.tenant_id), await due_items(db, ctx)
    yearly = dict((await db.execute(select(InvCount.store_id, func.max(InvCount.done_at)).where(InvCount.tenant_id == ctx.tenant_id, InvCount.kind == "YEARLY", InvCount.state == "DONE").group_by(InvCount.store_id))).all())
    people_ = (await db.execute(select(User.username, User.full_name, User.role).where(User.tenant_id == ctx.tenant_id, User.role.in_(STORES | KEEPER | ACCOUNTS), User.is_active.is_(True)).order_by(User.full_name))).all()
    return {"people": [{"value": u, "text": n or u, "keeps": [s.code for s in stores.values() if u in loads(s.keepers_json, [])], "keeper": r in KEEPER} for u, n, r in people_],
            "stores": [{"code": s.code, "name": s.name, "due": len(due.get(s.id, [])), "yearlyOn": local_day(yearly[s.id]) if s.id in yearly else None} for s in stores.values() if s.is_active]}


@router.get("/counts")
async def list_counts(search: Optional[str] = Query(None), view: str = Query("all"), store: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: open (to be counted), settle, deciding, done or all."""
    ctx.require("count.plan", "count.do", "report.view")
    C, X = InvCount, InvCountLine
    base = [C.tenant_id == ctx.tenant_id, ctx.in_stores(C.store_id)]
    views = {"open": [C.state == "OPEN"], "settle": [C.state == "COUNTED"], "deciding": [C.state == "SETTLING"], "done": [C.state == "DONE"], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(C, InvStore).join(InvStore, InvStore.id == C.store_id).where(*base, *views[view])
    if store:
        stmt = stmt.where(C.store_id == (await load_store(db, ctx, store, open_only=False)).id)
    if kind:
        stmt = stmt.where(C.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.count_no.ilike(like), C.what.ilike(like), InvStore.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(C.state != "OPEN", C.planned_at.desc(), C.count_no.desc()), skip, limit)
    sums = {i: (n, m, off, v) for i, n, m, off, v in (await db.execute(select(X.count_id, func.count(X.id), func.count(X.counted), func.count(func.nullif(X.difference, 0)), func.sum(X.est_value)).where(
        X.count_id.in_([c.id for c, _ in rows] or [""])).group_by(X.count_id))).all()}
    names = await people(db, [u for c, _ in rows for u in (c.counter, c.planned_by, c.handed_in_by)])
    out = [_dict(ctx, c, s, sums.get(c.id, (0, 0, 0, 0)), names) for c, s in rows]
    return {**page(out, total, skip, limit), "counts": {k: await count(db, C.id, *base, *w) for k, w in views.items()}}


def _dict(ctx: InvContext, c: InvCount, s: InvStore, sums: Tuple, names: Dict[str, str]) -> Dict[str, Any]:
    n, m, off, value = sums
    open_ = c.state == "OPEN"
    return {"countNo": c.count_no, "kind": c.kind, "kindText": KINDS[c.kind], "store": s.code, "storeName": s.name, "what": c.what, "dueOn": c.due_on, "late": open_ and c.due_on < today(), "counter": names.get(c.counter or ""), "state": c.state,
            "stateText": STATES[c.state], "lines": n, "counted": m, "differences": None if open_ else off, "value": money(value) if not open_ and ctx.can("value.view") else None, "plannedBy": names.get(c.planned_by, c.planned_by), "plannedAt": c.planned_at,
            "countedBy": names.get(c.handed_in_by or ""), "countedAt": c.handed_in_at, "doneAt": c.done_at, "stopReason": c.stop_reason, "mayCount": _may_count(ctx, c)}


@router.get("/counts/{no}")
async def get_count(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What is recorded, and what differs, stays hidden until the count is handed in."""
    ctx.require("count.plan", "count.do", "report.view")
    c = await load_count(db, ctx, no)
    lines, bins = await lines_of(db, c), await bins_of(db, ctx.tenant_id)
    items, store, sees, shown = await items_of(db, ctx.tenant_id, [x.item_id for x in lines]), (await stores_of(db, ctx.tenant_id))[c.store_id], ctx.can("value.view"), c.state != "OPEN"
    names = await people(db, [c.counter, c.planned_by, c.handed_in_by] + [x.counted_by for x in lines])
    asked = {k.correction_no: k for k in (await db.execute(select(InvCorrection).where(InvCorrection.tenant_id == ctx.tenant_id, InvCorrection.ref_type == "COUNT", InvCorrection.ref_no == c.count_no))).scalars().all()}
    out = [{"id": x.id, "lineNo": x.line_no, "item": items[x.item_id].code, "name": items[x.item_id].name, "nameTe": items[x.item_id].name_te, "unit": items[x.item_id].unit, "bin": bins[x.bin_id].code if x.bin_id in bins else None,
            "binName": bins[x.bin_id].name if x.bin_id in bins else None, "lotNo": x.lot_no or None, "expiresOn": x.expires_on, "apart": x.from_state == "LOCKED", "foundExtra": x.found_extra, "counted": x.counted, "countedBy": names.get(x.counted_by or ""),
            "times": x.times, "again": x.times > 0 and x.counted is None, "note": x.note, "recorded": x.recorded if shown else None, "difference": x.difference if shown else None, "value": x.est_value if shown and sees else None,
            "reason": x.reason, "correctionNo": x.correction_no, "correctionState": asked[x.correction_no].state if x.correction_no in asked else None} for x in lines]
    sums = (len(lines), sum(1 for x in lines if x.counted is not None), sum(1 for x in lines if x.difference), sum((x.est_value for x in lines), ZERO))
    plans = ctx.can("count.plan")
    return {**_dict(ctx, c, store, sums, names), "items": out, "history": await history(db, ctx.tenant_id, "COUNT", c.count_no),
            "may": {"count": _may_count(ctx, c), "settle": plans and c.state == "COUNTED", "stop": plans and c.state in ("OPEN", "COUNTED") and not any(x.correction_no for x in lines)}}


async def nightly(db: AsyncSession, ctx: InvContext) -> int:
    """Starts the regular count of every store where something is due and no such count is open."""
    rule, made = await get_setting(db, ctx.tenant_id, "counts"), 0
    if not rule["byItself"]:
        return 0
    stores = await stores_of(db, ctx.tenant_id)
    busy = set((await db.execute(select(InvCount.store_id).where(InvCount.tenant_id == ctx.tenant_id, InvCount.kind == "CYCLE", InvCount.state.in_(("OPEN", "COUNTED", "SETTLING"))))).scalars().all())
    for store_id in await due_items(db, ctx):
        if store_id not in busy and stores[store_id].is_active:
            await start_count(db, ctx, CountIn(kind="CYCLE", store=stores[store_id].code, due_on=today() + datetime.timedelta(days=int(rule["days"]))))
            made += 1
    return made


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    C, out, base = InvCount, [], [InvCount.tenant_id == ctx.tenant_id, ctx.in_stores(InvCount.store_id)]
    if ctx.can("count.do"):
        mine = [*base, C.state == "OPEN", C.counter == ctx.username if ctx.store_ids is None and not ctx.can("count.plan") else or_(C.counter == ctx.username, C.counter.is_(None))]
        out += waiting("counts", "open", "Counts to make", await count(db, C.id, *mine), await count(db, C.id, *mine, C.due_on < today()))
    if ctx.can("count.plan"):
        out += waiting("counts", "settle", "Counts with differences to settle", await count(db, C.id, *base, C.state == "COUNTED"))
    return out


AFTER["COUNT"], BARRED["COUNT"] = _decided, _not_the_counter
JOBS["counts"] = nightly
QUEUES.append(_waiting)
