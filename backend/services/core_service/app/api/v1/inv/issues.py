"""
Giving material out (SRS INV-FR-008): an issue slip for what one person takes, what was used on the job, what came back, and what still lies with each
job. Every slip is charged to its job at what the stock was worth; a return goes back in at the cost it left at.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import ZERO, amount, money, qty, share
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today, utcnow
from app.db.inv_models import InvItem, InvRequest, InvSlip, InvSlipLine
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterCallMaterial
from app.db.water_models import WaterComplaint
from app.schemas.inv import GiveIn, SlipPartIn
from app.api.v1.water.common import timeline

from .common import InvContext, audit, bins_of, departments, history, inv_context, items_of, load_bin, load_store, my_departments, named, new_doc_no, note, people, stores_of
from .ledger import Why, bring_in, give_out, lock_items
from .requests import JOBS, fill_waiting, held_for, lines_of, load_request, restate

router = APIRouter()


async def _function(db: AsyncSession, ctx: InvContext, department: str) -> Optional[str]:
    return (named(await departments(db, ctx), department) or {}).get("function") or None


async def _tell_water(db: AsyncSession, ctx: InvContext, slip: InvSlip, line: InvSlipLine, item: InvItem) -> None:
    """The complaint's list of material used follows the slip: given, less what came back."""
    if slip.job_type != "WATER_COMPLAINT":
        return
    left = qty(line.quantity - line.returned)
    row = await db.scalar(select(WaterCallMaterial).where(WaterCallMaterial.tenant_id == ctx.tenant_id, WaterCallMaterial.id == (line.job_row_id or "")))
    if row is not None:
        if left > 0:
            row.quantity = left
        else:
            await db.delete(row)
            line.job_row_id = None
        return
    job = await db.scalar(select(WaterComplaint.id).where(WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.complaint_no == slip.job_ref))
    if job and left > 0:
        row = WaterCallMaterial(tenant_id=ctx.tenant_id, complaint_id=job, item=item.name[:120], quantity=left, unit=item.unit, added_by=slip.given_username or ctx.username)
        db.add(row)
        await db.flush()
        line.job_row_id = row.id
        timeline(db, ctx.tenant_id, "complaint", job, "MATERIAL", f"{item.name}: {amount(left, item.unit)}, from the stores on {slip.slip_no}", actor=ctx.username)


async def give(db: AsyncSession, ctx: InvContext, r: InvRequest, p: GiveIn) -> InvSlip:
    """Hands over what was approved, whole or in parts."""
    if p.client_key:
        same = await db.scalar(select(InvSlip).where(InvSlip.tenant_id == ctx.tenant_id, InvSlip.client_key == p.client_key))
        if same is not None:
            return same
    if r.state not in ("READY", "PART", "WAITING"):
        raise conflict(f"{r.request_no} has nothing to give.")
    store = await load_store(db, ctx, p.store)
    ctx.ensure_store(store.id)
    lines = {x.line_no: x for x in await lines_of(db, r)}
    if len({x.line_no for x in p.lines}) < len(p.lines) or not {x.line_no for x in p.lines} <= set(lines):
        raise bad_request("Choose each line of the request once.")
    items = await lock_items(db, ctx, [lines[x.line_no].item_id for x in p.lines])
    user = await db.scalar(select(User.username).where(User.tenant_id == ctx.tenant_id, or_(User.username == p.given_to.lower(), User.full_name == p.given_to)).limit(1))
    slip = InvSlip(tenant_id=ctx.tenant_id, slip_no=await new_doc_no(db, ctx.tenant_id, "SLP"), request_no=r.request_no, store_id=store.id, department=r.department, job_type=r.job_type, job_ref=r.job_ref,
                   job_title=r.job_title, given_to=p.given_to, given_username=user, mobile=p.mobile, given_by=ctx.username, given_on=today(), given_at=utcnow(), client_key=p.client_key)
    db.add(slip)
    await db.flush()
    why = Why("SLIP", slip.slip_no, department=r.department, function=await _function(db, ctx, r.department), job_type=r.job_type, job_ref=r.job_ref)
    told = []
    for x in p.lines:
        line, item = lines[x.line_no], items[lines[x.line_no].item_id]
        left = qty(line.approved - line.given)
        if x.quantity > left:
            raise bad_request(f"Only {amount(left, item.unit)} of {item.name} is still to be given.")
        where: Dict[str, Any] = {}
        if x.bin:
            where["bin_id"] = await load_bin(db, ctx, store, x.bin)
        if x.lot_no:
            where["lot_no"] = x.lot_no
        for t in await give_out(db, ctx, item, store, x.quantity, why, line_id=line.id, **where):
            row = InvSlipLine(tenant_id=ctx.tenant_id, slip_id=slip.id, request_line_id=line.id, item_id=item.id, bin_id=t.bin_id, lot_no=t.lot_no, expires_on=t.expires_on, quantity=t.quantity, value=t.value)
            db.add(row)
            await db.flush()
            await _tell_water(db, ctx, slip, row, item)
        line.given = qty(line.given + x.quantity)
        # given from another store than the one that kept it aside: what is kept beyond the need goes back to the others
        need, holds = qty(line.approved - line.given), (await held_for(db, [line.id])).get(line.id, [])
        for h in holds:
            keep = min(h.quantity, need)
            need = qty(need - keep)
            if keep <= 0:
                await db.delete(h)
            else:
                h.quantity = keep
        line.to_buy = need
        told.append(f"{amount(x.quantity, item.unit)} of {item.name}")
    await db.flush()
    await restate(db, ctx, r)
    audit(db, ctx, "STOCK_GIVEN", "slip", slip.slip_no, None, {"request": r.request_no, "to": p.given_to, "items": len(p.lines)})
    text = f"{'; '.join(told)} given to {p.given_to}, slip {slip.slip_no}"
    note(db, ctx, "REQUEST", r.request_no, text)
    note(db, ctx, "SLIP", slip.slip_no, text)
    await fill_waiting(db, ctx, list(items))
    return slip


@router.post("/requests/{no}/give", status_code=201)
async def give_request(no: str, p: GiveIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.give")
    r = await load_request(db, ctx, no, lock=True)
    slip = await give(db, ctx, r, p)
    await db.commit()
    return {"slipNo": slip.slip_no, "state": r.state, "message": f"Given to {slip.given_to}. The slip is {slip.slip_no}."}


# ---- after it left the store ---------------------------------------------------------------------------------------------

async def _reach(db: AsyncSession, ctx: InvContext):
    S = InvSlip
    if ctx.can("request.view"):
        return true() if ctx.store_ids is None else S.store_id.in_(ctx.store_ids or {""})
    return or_(S.department.in_(await my_departments(db, ctx) or [""]), S.given_username == ctx.username)


async def load_slip(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvSlip:
    stmt = select(InvSlip).where(InvSlip.tenant_id == ctx.tenant_id, InvSlip.slip_no == no.strip().upper(), await _reach(db, ctx))
    s = await db.scalar(stmt.with_for_update() if lock else stmt)
    if s is None:
        raise not_found(f"Slip {no} was not found.")
    return s


def _out(x: InvSlipLine) -> Decimal:
    """Still with the job: neither used nor brought back."""
    return qty(x.quantity - x.used - x.returned)


async def _part(db: AsyncSession, ctx: InvContext, slip: InvSlip, p: SlipPartIn):
    rows = {x.id: x for x in (await db.execute(select(InvSlipLine).where(InvSlipLine.slip_id == slip.id).with_for_update().execution_options(populate_existing=True))).scalars().all()}
    if len({x.line_id for x in p.lines}) < len(p.lines) or not {x.line_id for x in p.lines} <= set(rows):
        raise bad_request("Choose each line of the slip once.")
    items = await items_of(db, ctx.tenant_id, [x.item_id for x in rows.values()])
    for x in p.lines:
        row = rows[x.line_id]
        if x.quantity > _out(row):
            raise bad_request(f"Only {amount(_out(row), items[row.item_id].unit)} of {items[row.item_id].name} is still with the job.")
    return rows, items


@router.post("/slips/{no}/used")
async def used(no: str, p: SlipPartIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("request.ask", "stock.give")
    slip = await load_slip(db, ctx, no, lock=True)
    rows, items = await _part(db, ctx, slip, p)
    told = []
    for x in p.lines:
        row = rows[x.line_id]
        row.used = qty(row.used + x.quantity)
        if _out(row) <= 0:
            row.settled_at = utcnow()
        told.append(f"{amount(x.quantity, items[row.item_id].unit)} of {items[row.item_id].name}")
    note(db, ctx, "SLIP", slip.slip_no, f"Used on the job: {'; '.join(told)}" + (f". {p.note}" if p.note else ""))
    audit(db, ctx, "STOCK_USED", "slip", slip.slip_no, None, {"items": len(p.lines)})
    await db.commit()
    return {"message": f"Recorded as used: {'; '.join(told)}."}


async def bring_back(db: AsyncSession, ctx: InvContext, slip: InvSlip, p: SlipPartIn) -> List[str]:
    """Unused material comes back to the store it left, at the cost it left at. Damaged or expired, it is set apart."""
    ctx.ensure_store(slip.store_id)
    store = (await stores_of(db, ctx.tenant_id))[slip.store_id]
    if not store.is_active:
        raise bad_request(f"{store.name} is closed.")
    ids = (await db.execute(select(InvSlipLine.item_id).where(InvSlipLine.slip_id == slip.id))).scalars().all()
    locked = await lock_items(db, ctx, ids)
    rows, _ = await _part(db, ctx, slip, p)
    why = Why("SLIP", slip.slip_no, department=slip.department, function=await _function(db, ctx, slip.department), job_type=slip.job_type, job_ref=slip.job_ref, note=p.note)
    told = []
    for x in p.lines:
        row, item = rows[x.line_id], locked[rows[x.line_id].item_id]
        worth = share(money(row.value - row.returned_value), qty(row.quantity - row.returned), x.quantity)
        old = row.expires_on is not None and row.expires_on < today()
        await bring_in(db, ctx, item, store, x.quantity, worth, why, kind="RETURN", bin_id=await load_bin(db, ctx, store, x.bin) if x.bin else row.bin_id, lot_no=row.lot_no, expires_on=row.expires_on,
                       state="LOCKED" if x.damaged or old else "GOOD", locked_for="Brought back damaged" if x.damaged else "Brought back past its last day" if old else None)
        row.returned, row.returned_value = qty(row.returned + x.quantity), money(row.returned_value + worth)
        if _out(row) <= 0:
            row.settled_at = utcnow()
        await _tell_water(db, ctx, slip, row, item)
        told.append(f"{amount(x.quantity, item.unit)} of {item.name}{' (damaged)' if x.damaged else ''}")
    await fill_waiting(db, ctx, list(locked))
    return told


@router.post("/slips/{no}/return")
async def returned(no: str, p: SlipPartIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("stock.give")
    slip = await load_slip(db, ctx, no, lock=True)
    told = await bring_back(db, ctx, slip, p)
    note(db, ctx, "SLIP", slip.slip_no, f"Brought back: {'; '.join(told)}" + (f". {p.note}" if p.note else ""))
    if slip.request_no:
        note(db, ctx, "REQUEST", slip.request_no, f"Brought back: {'; '.join(told)}")
    audit(db, ctx, "STOCK_RETURNED", "slip", slip.slip_no, None, {"items": len(p.lines)})
    await db.commit()
    return {"message": f"Taken back: {'; '.join(told)}."}


def _slip_dict(s: InvSlip, stores: Dict, names: Dict[str, str], deps: Sequence[Dict]) -> Dict[str, Any]:
    return {"slipNo": s.slip_no, "requestNo": s.request_no, "store": stores[s.store_id].code, "storeName": stores[s.store_id].name, "department": s.department,
            "departmentName": (named(deps, s.department) or {}).get("name") or s.department, "jobType": s.job_type, "jobTypeText": JOBS.get(s.job_type, s.job_type), "jobRef": s.job_ref, "jobTitle": s.job_title,
            "givenTo": s.given_to, "mobile": s.mobile, "givenBy": names.get(s.given_by, s.given_by), "givenOn": s.given_on, "givenAt": s.given_at}


@router.get("/slips")
async def list_slips(search: Optional[str] = Query(None), store: Optional[str] = Query(None), view: str = Query("all"), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: today, out (something still lies with the job) or all. The latest first."""
    ctx.require("request.view", "request.ask")
    S, X = InvSlip, InvSlipLine
    base = [S.tenant_id == ctx.tenant_id, await _reach(db, ctx)]
    out = S.id.in_(select(X.slip_id).where(X.tenant_id == ctx.tenant_id, X.settled_at.is_(None)))
    views = {"today": [S.given_on == today()], "out": [out], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(S).where(*base, *views[view])
    if store:
        stmt = stmt.where(S.store_id == (await load_store(db, ctx, store, open_only=False)).id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        has = select(X.slip_id).join(InvItem, InvItem.id == X.item_id).where(X.tenant_id == ctx.tenant_id, or_(InvItem.name.ilike(like), InvItem.code.ilike(like)))
        stmt = stmt.where(or_(S.slip_no.ilike(like), S.request_no.ilike(like), S.given_to.ilike(like), S.job_ref.ilike(like), S.job_title.ilike(like), S.id.in_(has)))
    rows, total = await paginate(db, stmt.order_by(S.given_at.desc(), S.slip_no.desc()), skip, limit)
    slips = [s for (s,) in rows]
    stores, names, deps = await stores_of(db, ctx.tenant_id), await people(db, [s.given_by for s in slips]), await departments(db, ctx)
    lines: Dict[str, List] = {}
    for x, i in (await db.execute(select(X, InvItem).join(InvItem, InvItem.id == X.item_id).where(X.slip_id.in_([s.id for s in slips] or [""])).order_by(InvItem.name))).all():
        lines.setdefault(x.slip_id, []).append((x, i))
    items = [{**_slip_dict(s, stores, names, deps), "items": [f"{i.name}, {amount(x.quantity, i.unit)}" for x, i in lines.get(s.id, [])], "stillOut": sum(1 for x, _ in lines.get(s.id, []) if not x.settled_at)} for s in slips]
    return {**page(items, total, skip, limit), "counts": {k: await db.scalar(select(func.count(S.id)).where(*base, *w)) or 0 for k, w in views.items()}}


@router.get("/slips/{no}")
async def get_slip(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("request.view", "request.ask")
    s = await load_slip(db, ctx, no)
    rows = (await db.execute(select(InvSlipLine, InvItem).join(InvItem, InvItem.id == InvSlipLine.item_id).where(InvSlipLine.slip_id == s.id).order_by(InvItem.name, InvSlipLine.id))).all()
    stores, bins, names, sees = await stores_of(db, ctx.tenant_id), await bins_of(db, ctx.tenant_id), await people(db, [s.given_by]), ctx.can("value.view")
    return {**_slip_dict(s, stores, names, await departments(db, ctx)), "lines": [{
        "id": x.id, "item": i.code, "name": i.name, "nameTe": i.name_te, "unit": i.unit, "hazardous": i.hazardous, "careNote": i.care_note, "bin": bins[x.bin_id].code if x.bin_id in bins else None, "lotNo": x.lot_no or None,
        "expiresOn": x.expires_on, "quantity": x.quantity, "used": x.used, "returned": x.returned, "out": _out(x), **({"value": x.value, "returnedValue": x.returned_value} if sees else {}),
    } for x, i in rows], "cost": sum((x.value - x.returned_value for x, _ in rows), ZERO) if sees else None, "history": await history(db, ctx.tenant_id, "SLIP", s.slip_no),
        "may": {"use": any(_out(x) > 0 for x, _ in rows), "takeBack": ctx.can("stock.give") and (ctx.store_ids is None or s.store_id in ctx.store_ids) and any(_out(x) > 0 for x, _ in rows)}}


@router.get("/at-jobs")
async def at_jobs(search: Optional[str] = Query(None), department: Optional[str] = Query(None), days: int = Query(0, ge=0, le=3650), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                  ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """What still lies at each place of work, item by item, the longest there first. `days`: only what has lain there so long."""
    ctx.require("request.view", "request.ask")
    S, X, I = InvSlip, InvSlipLine, InvItem
    left = X.quantity - X.used - X.returned
    stmt = select(S.job_type, S.job_ref, S.job_title, S.department, I.code, I.name, I.unit, func.sum(X.quantity), func.sum(X.used), func.sum(X.returned), func.sum(left), func.min(S.given_on), func.max(S.slip_no),
                  func.max(S.given_to)).join(X, X.slip_id == S.id).join(I, I.id == X.item_id).where(S.tenant_id == ctx.tenant_id, X.settled_at.is_(None), await _reach(db, ctx))
    if department:
        stmt = stmt.where(S.department == department)
    if days:
        stmt = stmt.where(S.given_on <= today() - datetime.timedelta(days=days))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.job_ref.ilike(like), S.job_title.ilike(like), I.name.ilike(like), I.code.ilike(like), S.given_to.ilike(like)))
    stmt = stmt.group_by(S.job_type, S.job_ref, S.job_title, S.department, I.code, I.name, I.unit)
    rows, total = await paginate(db, stmt.order_by(func.min(S.given_on), S.job_title, I.name), skip, limit)
    deps = await departments(db, ctx)
    return page([{"jobType": a[0], "jobTypeText": JOBS.get(a[0], a[0]), "jobRef": a[1], "jobTitle": a[2], "department": a[3], "departmentName": (named(deps, a[3]) or {}).get("name") or a[3], "item": a[4], "name": a[5], "unit": a[6],
                  "given": qty(a[7]), "used": qty(a[8]), "returned": qty(a[9]), "out": qty(a[10]), "since": a[11], "days": (today() - a[11]).days, "slipNo": a[12], "givenTo": a[13]} for a in rows], total, skip, limit)


async def from_stores(db: AsyncSession, tenant_id: str, material_id: str) -> Optional[str]:
    """The slip a complaint's material came on, for Water: such a line is changed by returning the material, not by deleting it."""
    return await db.scalar(select(InvSlip.slip_no).join(InvSlipLine, InvSlipLine.slip_id == InvSlip.id).where(InvSlip.tenant_id == tenant_id, InvSlipLine.job_row_id == material_id).limit(1))
