"""
Changing the recorded stock (SRS INV-FR-013, 014): damage, expiry, a loss on the way, a count that differs. Whoever finds it asks; somebody else decides,
the Commissioner above a value; only then does the stock change and Finance hear of it.
"""
import datetime
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import NIL, ZERO, amount, money, qty
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.db.inv_models import InvCorrection, InvItem, InvStock
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import CorrectionIn, DecideIn

from .common import ADMIN, COMMISSIONER, InvContext, audit, bins_of, get_setting, inv_context, keep_papers, new_doc_no, note, papers_of, people, stores_of
from .items import unit_cost
from .ledger import Why, bring_in, give_out, lock_items, lock_up

router = APIRouter()
KINDS = {"COUNT": "A count differs", "TRANSIT": "Lost on the way", "DAMAGED": "Damaged", "EXPIRED": "Past its last day", "LOST": "Lost"}
#: what else has to happen once a correction is decided: ref_type -> what(db, ctx, correction, approved)
AFTER: Dict[str, Callable[[AsyncSession, InvContext, InvCorrection, bool], Awaitable[Any]]] = {}
#: who else may not decide it: ref_type -> check(db, ctx, correction), which raises
BARRED: Dict[str, Callable[[AsyncSession, InvContext, InvCorrection], Awaitable[None]]] = {}
#: what else waits on stock that is set apart: waits(db, row) -> quantity
WAITING_ON: List[Callable[[AsyncSession, InvStock], Awaitable[Decimal]]] = []


def decider(ctx: InvContext, c: InvCorrection) -> str:
    """Who decides it, for the person who asks: nobody decides what they asked for."""
    if c.needs == "COMMISSIONER":
        return "the Commissioner"
    return "another stores officer, or the Commissioner" if ctx.can("correct.approve") else "the stores officer"


async def ask_correction(db: AsyncSession, ctx: InvContext, *, kind: str, item: InvItem, quantity: Decimal, reason: str, store_id: Optional[str] = None, bin_id: str = "", lot_no: str = "",
                         expires_on: Optional[datetime.date] = None, from_state: str = "GOOD", ref: Optional[Sequence[str]] = None, line_id: Optional[str] = None) -> InvCorrection:
    est = money(unit_cost(item) * abs(quantity))
    limit = Decimal(str((await get_setting(db, ctx.tenant_id, "approvals"))["correctionOfficerUpTo"]))
    c = InvCorrection(tenant_id=ctx.tenant_id, correction_no=await new_doc_no(db, ctx.tenant_id, "COR"), kind=kind, item_id=item.id, store_id=store_id, bin_id=bin_id, lot_no=lot_no, expires_on=expires_on,
                      from_state=from_state, quantity=qty(quantity), est_value=est, reason=reason, ref_type=ref[0] if ref else None, ref_no=ref[1] if ref else None, line_id=line_id,
                      needs="COMMISSIONER" if est > limit else "OFFICER", asked_by=ctx.username, asked_at=utcnow())
    db.add(c)
    await db.flush()
    audit(db, ctx, "CORRECTION_ASKED", "correction", c.correction_no, None, {"item": item.code, "quantity": quantity, "reason": reason})
    note(db, ctx, "CORRECTION", c.correction_no, f"Asked for: {reason}")
    return c


async def pending_on(db: AsyncSession, row: InvStock) -> Decimal:
    """How much of the stock set apart on this shelf already waits for a decision."""
    C = InvCorrection
    others = sum([await waits(db, row) for waits in WAITING_ON], NIL)
    return qty(others - (await db.scalar(select(func.sum(C.quantity)).where(C.tenant_id == row.tenant_id, C.state == "ASKED", C.from_state == "LOCKED", C.item_id == row.item_id, C.store_id == row.store_id,
                                                                     C.bin_id == row.bin_id, C.lot_no == row.lot_no)) or 0))


async def write_off_from(db: AsyncSession, ctx: InvContext, stock_id: str, kind: str, quantity: Decimal, reason: str) -> InvCorrection:
    """Sets the stock apart at once, so that nobody gives it out while it waits for the decision."""
    from .requests import trim_holds
    from .stores import _place
    row, item, store = await _place(db, ctx, stock_id)
    if kind == "EXPIRED" and not (row.expires_on and row.expires_on < today()):
        raise bad_request("It is not past its last day yet.")
    if row.state == "TOOL":
        raise bad_request("This tool has a number of its own. Report it on its page under Tools.")
    free = row.quantity if row.state == "GOOD" else qty(row.quantity - await pending_on(db, row))
    if quantity > free:
        raise bad_request(f"Only {amount(max(free, NIL), item.unit)} of it can be written off." if row.state == "GOOD" else f"{amount(max(free, NIL), item.unit)} is left that does not already wait for a decision.")
    place = {"bin_id": row.bin_id, "lot_no": row.lot_no, "expires_on": row.expires_on}
    if row.state == "GOOD":
        await lock_up(db, ctx, item, row, quantity, reason, Why("LOCK", store.code, note=reason))
        await trim_holds(db, ctx, item, store)
    return await ask_correction(db, ctx, kind=kind, item=item, quantity=-quantity, reason=reason, store_id=store.id, from_state="LOCKED", **place)


async def decide_correction(db: AsyncSession, ctx: InvContext, c: InvCorrection, p: DecideIn) -> None:
    from .requests import fill_waiting, trim_holds
    ctx.not_own(c.asked_by, "asked for this correction")
    if c.state != "ASKED":
        raise conflict(f"{c.correction_no} was decided already.")
    if c.ref_type in BARRED:
        await BARRED[c.ref_type](db, ctx, c)
    if c.needs == "COMMISSIONER" and not ctx.roles & (COMMISSIONER | ADMIN):
        raise forbidden("This is above an officer’s limit, so the Commissioner decides it.")
    item = (await lock_items(db, ctx, [c.item_id]))[c.item_id]
    store = (await stores_of(db, ctx.tenant_id)).get(c.store_id or "")
    why = Why("CORRECTION", c.correction_no, note=f"{KINDS[c.kind]}: {c.reason}")
    c.state, c.decided_by, c.decided_at, c.decide_note = "APPROVED" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    if p.approve and store is not None:
        if c.quantity > 0:
            c.value = money(unit_cost(item) * c.quantity)
            await bring_in(db, ctx, item, store, c.quantity, c.value, why, kind="CORRECTION", bin_id=c.bin_id, lot_no=c.lot_no, expires_on=c.expires_on)
            await fill_waiting(db, ctx, [item.id])
        else:
            gone = await give_out(db, ctx, item, store, -c.quantity, why, kind="CORRECTION", state=c.from_state, bin_id=c.bin_id, lot_no=c.lot_no, any_date=True)
            c.value = -sum((t.value for t in gone), ZERO)
            await trim_holds(db, ctx, item, store)
    elif not p.approve and c.from_state == "LOCKED" and store is not None and not (c.expires_on and c.expires_on < today()):
        row = await db.scalar(select(InvStock).where(InvStock.store_id == store.id, InvStock.item_id == item.id, InvStock.bin_id == c.bin_id, InvStock.lot_no == c.lot_no, InvStock.state == "LOCKED").with_for_update())
        if row is not None and row.quantity >= -c.quantity:
            await lock_up(db, ctx, item, row, -c.quantity, "", why, unlock=True)
            await fill_waiting(db, ctx, [item.id])
    if c.ref_type in AFTER:
        await AFTER[c.ref_type](db, ctx, c, p.approve)
    audit(db, ctx, "CORRECTION_DECIDED", "correction", c.correction_no, None, {"approve": p.approve, "note": p.note, "item": item.code})
    note(db, ctx, "CORRECTION", c.correction_no, "Approved" if p.approve else f"Refused: {p.note}")
    note(db, ctx, "ITEM", item.code, f"{amount(abs(c.quantity), item.unit)} {'added' if c.quantity > 0 else 'taken off'} by {c.correction_no}" if p.approve else f"{c.correction_no} was refused")


@router.post("/corrections", status_code=201)
async def write_off(p: CorrectionIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("correct.ask")
    c = await write_off_from(db, ctx, p.stock_id, p.kind, p.quantity, p.reason)
    keep_papers(db, ctx, "CORRECTION", c.correction_no, p.papers, "Photo")
    await db.commit()
    return {"correctionNo": c.correction_no, "message": f"{c.correction_no} is with {decider(ctx, c)}. The stock is set apart until then."}


@router.post("/corrections/{no}/decide")
async def decide(no: str, p: DecideIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("correct.approve")
    c = await db.scalar(select(InvCorrection).where(InvCorrection.tenant_id == ctx.tenant_id, InvCorrection.correction_no == no.upper()).with_for_update())
    if c is None:
        raise not_found(f"Correction {no} was not found.")
    await decide_correction(db, ctx, c, p)
    await db.commit()
    return {"correctionNo": c.correction_no, "message": f"{c.correction_no} is {'approved and the stock is corrected' if p.approve else 'refused'}."}


@router.get("/corrections")
async def list_corrections(search: Optional[str] = Query(None), state: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                           ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("correct.ask", "correct.approve", "value.view")
    C, I = InvCorrection, InvItem
    base = [C.tenant_id == ctx.tenant_id] + ([] if ctx.store_ids is None else [or_(C.store_id.in_(ctx.store_ids or {""}), C.asked_by == ctx.username)])
    stmt = select(C, I).join(I, I.id == C.item_id).where(*base)
    if state:
        stmt = stmt.where(C.state == state.upper())
    if kind:
        stmt = stmt.where(C.kind == kind.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.correction_no.ilike(like), I.name.ilike(like), I.code.ilike(like), C.reason.ilike(like), C.ref_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(C.state != "ASKED", C.asked_at.desc(), C.correction_no.desc()), skip, limit)
    stores, bins, names = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), await people(db, [u for c, _ in rows for u in (c.asked_by, c.decided_by)])
    items: List[Dict[str, Any]] = [{
        "correctionNo": c.correction_no, "kind": c.kind, "kindText": KINDS[c.kind], "item": i.code, "name": i.name, "unit": i.unit, "store": stores[c.store_id].name if c.store_id in stores else None,
        "bin": bins[c.bin_id].code if c.bin_id in bins else None, "lotNo": c.lot_no or None, "quantity": c.quantity, "estValue": c.est_value, "value": c.value, "reason": c.reason, "refType": c.ref_type, "refNo": c.ref_no,
        "needs": c.needs, "state": c.state, "askedBy": names.get(c.asked_by, c.asked_by), "askedAt": c.asked_at, "decidedBy": names.get(c.decided_by or ""), "decidedAt": c.decided_at, "decideNote": c.decide_note,
        "papers": await papers_of(db, ctx.tenant_id, "CORRECTION", c.correction_no),
        "mayDecide": c.state == "ASKED" and c.asked_by != ctx.username and ctx.can("correct.approve") and (c.needs == "OFFICER" or bool(ctx.roles & (COMMISSIONER | ADMIN))),
    } for c, i in rows]
    counts = {s.lower(): await db.scalar(select(func.count(C.id)).where(*base, C.state == s)) or 0 for s in ("ASKED", "APPROVED", "REFUSED")}
    return {**page(items, total, skip, limit), "counts": {**counts, "all": sum(counts.values())}}
