"""
Tools and other things that come back (SRS INV-FR-016). A tool gets a number and a label of its own; from then on its unit of stock is kept under the state
TOOL, so that no request can take it, while its worth stays in the store. It is lent to one worker until a day, and lost only when somebody else agrees:
then its stock is written off and the worker owes what the city recovers for it.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, amount, money
from app.core.module_kit import bad_request, commas, conflict, counted, day_text, forbidden, not_found, page, paginate, today
from app.db.inv_care_models import InvTool, InvToolLoan, InvWorker
from app.db.inv_models import InvCorrection, InvItem, InvStock
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import LendIn, PapersIn, ReasonIn, RecoveredIn, ToolBackIn, ToolsIn

from .common import InvContext, audit, bins_of, get_setting, history, inv_context, items_of, keep_papers, load_store, new_doc_no, note, papers_of, people, stores_of, tell
from .corrections import AFTER, ask_correction, decider
from .gear import load_worker
from .items import unit_cost
from .jobs import JOBS
from .ledger import Why, free_by_store, lock_items, lock_up
from .oversight import QUEUES, count, waiting
from .stores import SCANS, _place

router = APIRouter()
STATES = {"IN": "In the store", "OUT": "Lent", "REPAIR": "Broken, to be repaired", "LOST": "Reported lost", "SELL": "Put up for disposal", "GONE": "Written off"}
HOW = {"PAY": "From their pay", "CASH": "Paid at the counter", "WAIVED": "Waived"}


async def load_tool(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvTool:
    stmt = select(InvTool).where(InvTool.tenant_id == ctx.tenant_id, InvTool.tool_no == no.strip().upper())
    t = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if t is None:
        raise not_found(f"Tool {no} was not found.")
    return t


async def open_loan(db: AsyncSession, t: InvTool) -> Optional[InvToolLoan]:
    return await db.scalar(select(InvToolLoan).where(InvToolLoan.tool_id == t.id, InvToolLoan.state == "OUT").with_for_update())


async def place_of(db: AsyncSession, t: InvTool) -> InvStock:
    """The stock this tool is one of."""
    row = await db.scalar(select(InvStock).where(InvStock.store_id == t.store_id, InvStock.item_id == t.item_id, InvStock.bin_id == t.bin_id, InvStock.lot_no == t.lot_no, InvStock.state == "TOOL")
                          .with_for_update().execution_options(populate_existing=True))
    if row is None or row.quantity < 1:
        raise conflict(f"The stock of {t.tool_no} was not found. Tell the stores officer.")
    return row


def _seen(ctx: InvContext, t: InvTool) -> None:
    t.seen_on, t.seen_by = today(), ctx.username


async def number_tools(db: AsyncSession, ctx: InvContext, p: ToolsIn) -> List[InvTool]:
    row, item, store = await _place(db, ctx, p.stock_id)
    if not item.is_asset:
        raise bad_request(f"{item.name} is used up, not returned. Mark it as something that is kept in the item list first.")
    if row.state != "GOOD":
        raise bad_request("Stock set apart cannot be lent.")
    free = (await free_by_store(db, ctx.tenant_id, [item.id])).get((item.id, store.id), {}).get("free", NIL)
    if p.how_many > min(free, row.quantity):
        raise bad_request(f"Only {amount(min(free, row.quantity), item.unit)} of {item.name} lies there free.")
    serials = [s.strip() for s in p.serials if s.strip()]
    if len(serials) > p.how_many or len(set(serials)) < len(serials):
        raise bad_request("Give each maker’s number once, and not more than there are tools.")
    await lock_up(db, ctx, item, row, Decimal(p.how_many), "", Why("TOOL", store.code, note=f"{counted(p.how_many, 'tool')} numbered"), tool=True)
    out = []
    for i in range(p.how_many):
        t = InvTool(tenant_id=ctx.tenant_id, tool_no=await new_doc_no(db, ctx.tenant_id, "TL"), item_id=item.id, store_id=store.id, bin_id=row.bin_id, lot_no=row.lot_no, serial_no=serials[i] if i < len(serials) else None,
                    price=money(p.price or unit_cost(item)), added_by=ctx.username, seen_on=today(), seen_by=ctx.username)
        db.add(t)
        out.append(t)
        note(db, ctx, "TOOL", t.tool_no, f"Numbered in {store.name}")
    audit(db, ctx, "TOOLS_NUMBERED", "item", item.code, None, {"tools": p.how_many, "store": store.name, "first": out[0].tool_no})
    await db.flush()
    return out


@router.post("/tools", status_code=201)
async def create_tools(p: ToolsIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tools.manage")
    made = await number_tools(db, ctx, p)
    await db.commit()
    return {"tools": [t.tool_no for t in made], "message": f"{counted(len(made), 'tool')} numbered. Print {'its label' if len(made) == 1 else 'their labels'} now."}


async def lend(db: AsyncSession, ctx: InvContext, no: str, p: LendIn) -> InvToolLoan:
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    if t.state != "IN":
        raise conflict(f"{t.tool_no} cannot be lent. {STATES[t.state]}.")
    w = await load_worker(db, ctx, p.worker)
    if w.left_on:
        raise bad_request(f"{w.name} has left the service.")
    due = p.due_on or today() + datetime.timedelta(days=(await get_setting(db, ctx.tenant_id, "tools"))["returnDays"])
    if due < today():
        raise bad_request("The day it comes back is in the past.")
    item = (await items_of(db, ctx.tenant_id, [t.item_id]))[t.item_id]
    loan = InvToolLoan(tenant_id=ctx.tenant_id, loan_no=await new_doc_no(db, ctx.tenant_id, "LN"), tool_id=t.id, worker_id=w.id, job_ref=p.job_ref, lent_on=today(), due_on=due, lent_by=ctx.username)
    db.add(loan)
    t.state = "OUT"
    _seen(ctx, t)
    text = f"Lent to {w.name} until {day_text(due)}" + (f", for {p.job_ref}" if p.job_ref else "")
    note(db, ctx, "TOOL", t.tool_no, text)
    note(db, ctx, "WORKER", w.worker_no, f"Took {item.name}, {t.tool_no}, until {day_text(due)}")
    audit(db, ctx, "TOOL_LENT", "tool", t.tool_no, None, {"to": w.name, "until": due})
    await db.flush()
    return loan


@router.post("/tools/{no}/lend", status_code=201)
async def lend_tool(no: str, p: LendIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tools.manage")
    loan = await lend(db, ctx, no, p)
    await db.commit()
    return {"loanNo": loan.loan_no, "dueOn": loan.due_on, "message": f"Lent until {day_text(loan.due_on)}."}


@router.post("/tools/{no}/return")
async def take_back(no: str, p: ToolBackIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tools.manage")
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    loan = await open_loan(db, t)
    if loan is None or t.state != "OUT":
        raise conflict(f"{t.tool_no} is not lent. {STATES[t.state]}.")
    w = await db.scalar(select(InvWorker).where(InvWorker.id == loan.worker_id))
    loan.state, loan.returned_on, loan.returned_to, loan.damaged, loan.note = "BACK", today(), ctx.username, p.damaged, p.note
    t.state, t.condition = ("REPAIR", p.note) if p.damaged else ("IN", None)
    _seen(ctx, t)
    keep_papers(db, ctx, "TOOL", t.tool_no, p.papers, "Photo on return")
    late = (today() - loan.due_on).days
    text = f"Brought back by {w.name}" + (f", {counted(late, 'day')} late" if late > 0 else "") + (f". Broken: {p.note}" if p.damaged else f". {p.note}" if p.note else "")
    note(db, ctx, "TOOL", t.tool_no, text)
    note(db, ctx, "WORKER", w.worker_no, f"Brought back {t.tool_no}" + (f", broken: {p.note}" if p.damaged else ""))
    audit(db, ctx, "TOOL_RETURNED", "tool", t.tool_no, None, {"from": w.name, "damaged": p.damaged, "note": p.note})
    await db.commit()
    return {"message": f"{t.tool_no} is back{' and waits for repair' if p.damaged else ''}."}


@router.post("/tools/{no}/repaired")
async def repaired(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tools.manage")
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    if t.state != "REPAIR":
        raise conflict(f"{t.tool_no} does not wait for repair.")
    t.state, t.condition = "IN", None
    _seen(ctx, t)
    note(db, ctx, "TOOL", t.tool_no, f"Repaired: {p.reason}")
    audit(db, ctx, "TOOL_REPAIRED", "tool", t.tool_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": f"{t.tool_no} can be lent again."}


@router.post("/tools/{no}/seen")
async def seen(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """The yearly check of a tool that lies in the store: somebody has held it in their hands."""
    ctx.require("tools.manage", "count.do")
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    if t.state not in ("IN", "REPAIR"):
        raise conflict(f"{t.tool_no} should not be in the store. {STATES[t.state]}.")
    _seen(ctx, t)
    note(db, ctx, "TOOL", t.tool_no, "Seen in the store")
    await db.commit()
    return {"message": f"{t.tool_no} was seen today."}


@router.post("/tools/{no}/unnumber")
async def unnumber(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """Back among the loose stock, for example to move it to another store."""
    ctx.require("tools.manage")
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    if t.state != "IN":
        raise conflict(f"Only a tool that lies in the store in order can lose its number. {STATES[t.state]}.")
    item = (await lock_items(db, ctx, [t.item_id]))[t.item_id]
    await lock_up(db, ctx, item, await place_of(db, t), Decimal(1), "", Why("TOOL", t.tool_no, note=p.reason), unlock=True)
    from .requests import fill_waiting
    await fill_waiting(db, ctx, [item.id])
    t.state, t.condition = "GONE", f"Back in stock without a number: {p.reason}"[:300]
    note(db, ctx, "TOOL", t.tool_no, f"Back in stock without a number: {p.reason}")
    audit(db, ctx, "TOOL_UNNUMBERED", "tool", t.tool_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": f"{t.tool_no} is ordinary stock again."}


@router.post("/tools/{no}/lost", status_code=201)
async def lost(no: str, p: PapersIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tools.manage")
    t = await load_tool(db, ctx, no, lock=True)
    ctx.ensure_store(t.store_id)
    if t.state not in ("OUT", "IN", "REPAIR"):
        raise conflict(f"{t.tool_no}: {STATES[t.state].lower()}.")
    item = (await lock_items(db, ctx, [t.item_id]))[t.item_id]
    await place_of(db, t)
    loan = await open_loan(db, t)
    c = await ask_correction(db, ctx, kind="LOST", item=item, quantity=Decimal(-1), reason=p.reason, store_id=t.store_id, bin_id=t.bin_id, lot_no=t.lot_no, from_state="TOOL", ref=("TOOL", t.tool_no), line_id=loan.id if loan else None)
    keep_papers(db, ctx, "CORRECTION", c.correction_no, p.papers, "Report")
    t.condition, t.state = t.state, "LOST"  # what it was, in case the report is refused
    note(db, ctx, "TOOL", t.tool_no, f"Reported lost: {p.reason}, {c.correction_no}")
    await db.commit()
    return {"correctionNo": c.correction_no, "message": f"{t.tool_no} is reported lost. {c.correction_no} is with {decider(ctx, c)}."}


async def _lost_decided(db: AsyncSession, ctx: InvContext, c: InvCorrection, approved: bool) -> None:
    t = await load_tool(db, ctx, c.ref_no, lock=True)
    loan = await db.scalar(select(InvToolLoan).where(InvToolLoan.id == (c.line_id or "")).with_for_update())
    if not approved:
        t.state, t.condition = (t.condition if t.condition in ("IN", "OUT", "REPAIR") else "IN"), None
        note(db, ctx, "TOOL", t.tool_no, f"Not accepted as lost: {c.decide_note}")
        return
    t.state, t.condition = "GONE", "Lost"
    owed = ZERO
    if loan is not None:
        percent = Decimal(str((await get_setting(db, ctx.tenant_id, "tools"))["recoverPercent"]))
        owed = money(t.price * percent / 100)
        loan.state, loan.recover, loan.note = "LOST", owed, c.reason[:500]
        w = await db.scalar(select(InvWorker).where(InvWorker.id == loan.worker_id))
        note(db, ctx, "WORKER", w.worker_no, f"Lost {t.tool_no}. " + (f"₹{commas(owed)} is to be recovered" if owed else "Nothing is recovered"))
    note(db, ctx, "TOOL", t.tool_no, "Accepted as lost and written off")


@router.post("/loans/{no}/recovered")
async def recovered(no: str, p: RecoveredIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    """How the price of a lost tool came back. Only the Commissioner waives it."""
    ctx.require("tools.manage", "settings.manage")
    if p.how == "WAIVED" and not ctx.can("settings.manage"):
        raise forbidden("Only the Commissioner can waive it.")
    if p.how != "WAIVED":
        ctx.require("tools.manage")
    loan = await db.scalar(select(InvToolLoan).where(InvToolLoan.tenant_id == ctx.tenant_id, InvToolLoan.loan_no == no.strip().upper()).with_for_update())
    if loan is None or loan.state != "LOST" or not loan.recover:
        raise bad_request("There is nothing to recover on this.")
    if loan.recovered_on:
        raise conflict(f"This was settled on {day_text(loan.recovered_on)} already.")
    t = await db.scalar(select(InvTool).where(InvTool.id == loan.tool_id))
    loan.recovered_on, loan.recovered_how, loan.recovered_ref, loan.recovered_by = today(), p.how, p.reference, ctx.username
    w = await db.scalar(select(InvWorker).where(InvWorker.id == loan.worker_id))
    for ref in (("TOOL", t.tool_no), ("WORKER", w.worker_no)):
        note(db, ctx, *ref, f"{t.tool_no}: {HOW[p.how].lower()}, {p.reference}")
    audit(db, ctx, "TOOL_RECOVERED", "tool", t.tool_no, None, {"how": HOW[p.how], "reference": p.reference, "from": w.name})
    await db.commit()
    return {"message": f"Settled: {HOW[p.how].lower()}."}


# ---- reading --------------------------------------------------------------------------------------------------------------

@router.get("/tools")
async def list_tools(search: Optional[str] = Query(None), view: str = Query("all"), store: Optional[str] = Query(None), item: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: late, out, in, repair, unseen (in a store and not checked for a year), owed (lost and not yet recovered), gone or all (still the city's)."""
    ctx.require("tools.manage", "workers.view")
    T, L, W, I, day = InvTool, InvToolLoan, InvWorker, InvItem, today()
    late = T.id.in_(select(L.tool_id).where(L.tenant_id == ctx.tenant_id, L.state == "OUT", L.due_on < day))
    owed = T.id.in_(select(L.tool_id).where(L.tenant_id == ctx.tenant_id, L.state == "LOST", L.recover > 0, L.recovered_on.is_(None)))
    views = {"late": [T.state == "OUT", late], "out": [T.state == "OUT"], "in": [T.state == "IN"], "repair": [T.state == "REPAIR"],
             "unseen": [T.state.in_(("IN", "REPAIR")), or_(T.seen_on.is_(None), T.seen_on < day - datetime.timedelta(days=365))], "owed": [owed], "gone": [T.state == "GONE"], "all": [T.state != "GONE"]}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    base = [T.tenant_id == ctx.tenant_id, ctx.in_stores(T.store_id)]
    stmt = select(T, I).join(I, I.id == T.item_id).where(*base, *views[view])
    if store:
        stmt = stmt.where(T.store_id == (await load_store(db, ctx, store, open_only=False)).id)
    if item:
        stmt = stmt.where(I.code == item.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        with_them = select(L.tool_id).join(W, W.id == L.worker_id).where(L.tenant_id == ctx.tenant_id, L.state.in_(("OUT", "LOST")), or_(W.name.ilike(like), W.worker_no.ilike(like)))
        stmt = stmt.where(or_(T.tool_no.ilike(like), T.serial_no.ilike(like), I.name.ilike(like), I.code.ilike(like), T.id.in_(with_them)))
    rows, total = await paginate(db, stmt.order_by(I.name, T.tool_no), skip, limit)
    loans = {x.tool_id: (x, w) for x, w in (await db.execute(select(L, W).join(W, W.id == L.worker_id).where(L.tool_id.in_([t.id for t, _ in rows] or [""]), L.state.in_(("OUT", "LOST"))))).all()}
    stores, bins, sees = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), ctx.can("value.view")
    counts = {k: await count(db, T.id, *base, *w) for k, w in views.items()}
    return {**page([_dict(t, i, loans.get(t.id), stores, bins, sees) for t, i in rows], total, skip, limit), "counts": counts}


def _dict(t: InvTool, i: InvItem, with_: Any, stores: Dict, bins: Dict, sees: bool) -> Dict[str, Any]:
    loan, w = with_ or (None, None)
    owes = loan is not None and loan.state == "LOST" and loan.recover and not loan.recovered_on
    return {"toolNo": t.tool_no, "item": i.code, "name": i.name, "unit": i.unit, "serialNo": t.serial_no, "store": stores[t.store_id].code, "storeName": stores[t.store_id].name, "bin": bins[t.bin_id].code if t.bin_id in bins else None,
            "price": t.price if sees else None, "state": t.state, "stateText": STATES[t.state], "condition": t.condition if t.state in ("REPAIR", "GONE") else None, "seenOn": t.seen_on, "worker": w.name if w else None, "workerNo": w.worker_no if w else None,
            "loanNo": loan.loan_no if loan else None, "lentOn": loan.lent_on if loan else None, "dueOn": loan.due_on if loan else None, "late": max((today() - loan.due_on).days, 0) if loan and loan.state == "OUT" else 0,
            "owed": loan.recover if owes else None}


@router.get("/tools/{no}")
async def get_tool(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("tools.manage", "workers.view")
    t = await load_tool(db, ctx, no)
    L, W = InvToolLoan, InvWorker
    item, stores = (await items_of(db, ctx.tenant_id, [t.item_id]))[t.item_id], await stores_of(db, ctx.tenant_id)
    loans = (await db.execute(select(L, W).join(W, W.id == L.worker_id).where(L.tool_id == t.id).order_by(L.lent_on.desc(), L.loan_no.desc()))).all()
    now = next(((x, w) for x, w in loans if x.state in ("OUT", "LOST")), None)
    names = await people(db, [u for x, _ in loans for u in (x.lent_by, x.returned_to)] + [t.seen_by])
    correction = await db.scalar(select(InvCorrection).where(InvCorrection.tenant_id == ctx.tenant_id, InvCorrection.ref_type == "TOOL", InvCorrection.ref_no == t.tool_no).order_by(InvCorrection.asked_at.desc()).limit(1))
    mine = ctx.store_ids is None or t.store_id in ctx.store_ids
    works = mine and ctx.can("tools.manage")
    return {**_dict(t, item, now, stores, await bins_of(db, ctx.tenant_id), ctx.can("value.view")), "seenBy": names.get(t.seen_by or ""), "correctionNo": correction.correction_no if correction is not None and t.state == "LOST" else None,
            "loans": [{"loanNo": x.loan_no, "worker": w.name, "workerNo": w.worker_no, "jobRef": x.job_ref, "lentOn": x.lent_on, "dueOn": x.due_on, "lentBy": names.get(x.lent_by, x.lent_by), "returnedOn": x.returned_on, "damaged": x.damaged,
                       "note": x.note, "state": x.state, "recover": x.recover or None, "recoveredOn": x.recovered_on, "recoveredText": HOW.get(x.recovered_how or ""), "recoveredRef": x.recovered_ref} for x, w in loans],
            "papers": await papers_of(db, ctx.tenant_id, "TOOL", t.tool_no), "history": await history(db, ctx.tenant_id, "TOOL", t.tool_no),
            "may": {"lend": works and t.state == "IN", "return": works and t.state == "OUT", "repaired": works and t.state == "REPAIR", "lost": works and t.state in ("IN", "OUT", "REPAIR"), "seen": works and t.state in ("IN", "REPAIR"),
                    "unnumber": works and t.state == "IN", "recovered": (ctx.can("tools.manage") or ctx.can("settings.manage")) and now is not None and bool(now[0].state == "LOST" and now[0].recover and not now[0].recovered_on), "receive": ctx.can("tools.manage"), "waive": ctx.can("settings.manage")}}


async def _scan(db: AsyncSession, ctx: InvContext, code: str) -> Optional[Dict[str, Any]]:
    found = (await db.execute(select(InvTool, InvItem).join(InvItem, InvItem.id == InvTool.item_id).where(InvTool.tenant_id == ctx.tenant_id, InvTool.tool_no == code))).first()
    return {"kind": "TOOL", "code": found[0].tool_no, "name": f"{found[1].name}, {found[0].tool_no}"} if found else None


async def nightly(db: AsyncSession, ctx: InvContext) -> int:
    """One reminder a week to whoever keeps a tool too long."""
    L, told = InvToolLoan, 0
    week = "{0}-{1}".format(*today().isocalendar()[:2])
    for x, t, i, w in (await db.execute(select(L, InvTool, InvItem, InvWorker).join(InvTool, InvTool.id == L.tool_id).join(InvItem, InvItem.id == InvTool.item_id).join(InvWorker, InvWorker.id == L.worker_id)
                                        .where(L.tenant_id == ctx.tenant_id, L.state == "OUT", L.due_on < today(), InvTool.state == "OUT"))).all():
        told += await tell(db, ctx.tenant_id, w.mobile, f"{i.name}, {t.tool_no}, was due back on {day_text(x.due_on)}. Bring it to the store.", ref=("TOOL", t.tool_no), once=f"tool:{x.loan_no}:{week}")
    return told


async def _waiting(db: AsyncSession, ctx: InvContext) -> List[Dict[str, Any]]:
    if not ctx.can("tools.manage"):
        return []
    L, T = InvToolLoan, InvTool
    here = L.tool_id.in_(select(T.id).where(T.tenant_id == ctx.tenant_id, T.state == "OUT", ctx.in_stores(T.store_id)))
    n = await count(db, L.id, L.tenant_id == ctx.tenant_id, L.state == "OUT", L.due_on < today(), here)
    return waiting("tools", "late", "Tools not brought back", n, n)


AFTER["TOOL"] = _lost_decided
JOBS["tools"] = nightly
QUEUES.append(_waiting)
SCANS.append(_scan)
