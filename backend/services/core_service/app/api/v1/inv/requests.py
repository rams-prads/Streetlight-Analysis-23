"""
Asking for material (SRS INV-FR-004). A department asks for a job; its officer decides, or the Commissioner above a value; what the stores have is kept
aside at once, in the nearest store first; what no store has waits for a purchase and is kept aside the moment it comes in.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.inv_calc import NIL, ZERO, amount, money, qty, qty_text
from app.core.module_kit import bad_request, conflict, counted, forbidden, not_found, page, paginate, today, utcnow
from app.db.inv_models import InvHold, InvItem, InvRequest, InvRequestLine, InvSlip, InvSlipLine, InvStore
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterComplaint
from app.schemas.inv import ReasonIn, RequestDecideIn, RequestIn

from .common import (
    ADMIN, COMMISSIONER, InvContext, audit, departments, get_setting, history, inv_context, items_of, load_item, load_store, my_departments, named, new_doc_no, note, people, stores_of, tell, wards_of,
)
from .items import unit_cost
from .ledger import free_by_store, lock_items

router = APIRouter()
STATES = {"ASKED": "Waiting for a decision", "READY": "Kept aside, ready to give", "PART": "Part of it is ready", "WAITING": "Waiting for stock", "GIVEN": "Given", "REFUSED": "Refused", "CANCELLED": "Called off"}
OPEN = ("ASKED", "READY", "PART", "WAITING")
JOBS = {"WATER_COMPLAINT": "Water complaint", "WORK": "Work", "VEHICLE": "Vehicle", "OFFICE": "Office", "OTHER": "Other"}


# ---- who sees and who decides ------------------------------------------------------------------------------------------

async def in_reach(db: AsyncSession, ctx: InvContext):
    """The stores see every request, a storekeeper those of their stores, everyone else their department's and their own."""
    R = InvRequest
    if not ctx.can("request.view"):
        return or_(R.department.in_(await my_departments(db, ctx) or [""]), R.asked_by == ctx.username)
    if ctx.store_ids is None:
        return true()
    held = select(InvHold.request_no).where(InvHold.tenant_id == ctx.tenant_id, InvHold.store_id.in_(ctx.store_ids or {""}))
    return or_(R.store_id.in_(ctx.store_ids or {""}), R.request_no.in_(held), R.asked_by == ctx.username)


async def may_decide(db: AsyncSession, ctx: InvContext, r: InvRequest) -> bool:
    if r.state != "ASKED" or r.asked_by == ctx.username or not ctx.can("request.approve"):
        return False
    if ctx.roles & (ADMIN | COMMISSIONER):
        return True
    return r.needs == "DEPARTMENT" and r.department in await my_departments(db, ctx, deciding=True)


async def load_request(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvRequest:
    stmt = select(InvRequest).where(InvRequest.tenant_id == ctx.tenant_id, InvRequest.request_no == no.strip().upper(), await in_reach(db, ctx))
    r = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if r is None:
        raise not_found(f"Request {no} was not found.")
    return r


async def lines_of(db: AsyncSession, r: InvRequest) -> List[InvRequestLine]:
    return list((await db.execute(select(InvRequestLine).where(InvRequestLine.request_id == r.id).order_by(InvRequestLine.line_no).execution_options(populate_existing=True))).scalars().all())


# ---- keeping stock aside -----------------------------------------------------------------------------------------------

def _far(r: InvRequest, s: InvStore) -> Optional[int]:
    """Metres from the store to the job."""
    if None in (r.latitude, r.longitude, s.latitude, s.longitude):
        return None
    return round(geo.distance_m((r.longitude, r.latitude), (s.longitude, s.latitude)))


async def _nearest(db: AsyncSession, r: InvRequest) -> List[InvStore]:
    """Stores stock can be given from, in the order they are tried: the chosen one, the ward's own, the nearest."""
    rows = [s for s in (await stores_of(db, r.tenant_id)).values() if s.is_active and (s.kind != "SITE" or s.job_ref == r.job_ref)]
    return sorted(rows, key=lambda s: (s.id != r.store_id, not (s.ward_id and s.ward_id == r.ward_id), _far(r, s) if _far(r, s) is not None else 10 ** 9, s.kind != "CENTRAL", s.code))


async def held_for(db: AsyncSession, line_ids: Iterable[str]) -> Dict[str, List[InvHold]]:
    out: Dict[str, List[InvHold]] = {}
    for h in (await db.execute(select(InvHold).where(InvHold.line_id.in_(list(line_ids) or [""])).execution_options(populate_existing=True))).scalars().all():
        out.setdefault(h.line_id, []).append(h)
    return out


async def _keep_aside(db: AsyncSession, r: InvRequest, line: InvRequestLine) -> Decimal:
    """Keeps as much as is free, up to what the line still needs; the rest is left to buy. The item is locked by the caller."""
    holds = {h.store_id: h for h in (await held_for(db, [line.id])).get(line.id, [])}
    need = qty(line.approved - line.given - sum((h.quantity for h in holds.values()), NIL))
    free = await free_by_store(db, r.tenant_id, [line.item_id]) if need > 0 else {}
    stores, kept = await _nearest(db, r) if need > 0 else [], NIL
    # one store with all of it saves a second trip
    whole = [s for s in stores if free.get((line.item_id, s.id), {}).get("free", NIL) >= need and s.id != r.store_id]
    first = [s for s in stores if s.id == r.store_id]
    if first and free.get((line.item_id, first[0].id), {}).get("free", NIL) < need:
        stores = first + whole[:1] + [s for s in stores if s not in first and s not in whole[:1]]
    elif not first and whole:
        stores = whole[:1] + [s for s in stores if s is not whole[0]]
    for s in stores:
        take = min(need, free.get((line.item_id, s.id), {}).get("free", NIL))
        if take <= 0:
            continue
        if s.id in holds:
            holds[s.id].quantity = qty(holds[s.id].quantity + take)
        else:
            db.add(InvHold(tenant_id=r.tenant_id, request_no=r.request_no, line_id=line.id, item_id=line.item_id, store_id=s.id, quantity=take))
        need, kept = qty(need - take), qty(kept + take)
    line.to_buy = max(need, NIL)
    await db.flush()
    return kept


async def restate(db: AsyncSession, ctx: InvContext, r: InvRequest) -> None:
    """Where the request stands, from its lines and what is kept aside for them."""
    lines = await lines_of(db, r)
    holds = await held_for(db, [x.id for x in lines])
    left = sum((x.approved - x.given for x in lines), NIL)
    held = sum((h.quantity for hs in holds.values() for h in hs), NIL)
    was, there = r.state, [h for hs in holds.values() for h in hs]
    if there and not any(h.store_id == r.store_id for h in there):
        r.store_id = max(there, key=lambda h: (h.quantity, h.store_id)).store_id  # it is given from where it lies
    r.state = "GIVEN" if left <= 0 else "READY" if held >= left else "PART" if held > 0 else "WAITING"
    if r.state == "GIVEN":
        r.closed_at = r.closed_at or utcnow()
    if r.state in ("READY", "PART") and was not in ("READY", "PART"):
        r.ready_at = utcnow()
        await tell(db, ctx.tenant_id, r.asked_by, f"{'All' if r.state == 'READY' else 'Part'} of the material you asked for ({r.request_no}) is kept aside. Collect it from the store.", ref=("REQUEST", r.request_no),
                   once=f"ready:{r.request_no}:{r.state}")
    await db.flush()


async def fill_waiting(db: AsyncSession, ctx: InvContext, item_ids: Sequence[str]) -> int:
    """Stock came in or became free: those who wait get it, urgent first, then by the day it is needed. The items are locked by the caller."""
    R, X = InvRequest, InvRequestLine
    await db.flush()
    rows = (await db.execute(select(R, X).join(X, X.request_id == R.id).where(R.tenant_id == ctx.tenant_id, R.state.in_(("WAITING", "PART")), X.item_id.in_(list(item_ids) or [""]), X.to_buy > 0)
                             .order_by(R.urgent.desc(), R.needed_by, R.asked_at))).all()
    filled = {}
    for r, line in rows:
        kept = await _keep_aside(db, r, line)
        if kept:
            filled[r.id] = r
            note(db, ctx, "REQUEST", r.request_no, f"{qty_text(kept)} more kept aside")
    for r in filled.values():
        await restate(db, ctx, r)
    return len(filled)


async def trim_holds(db: AsyncSession, ctx: InvContext, item: InvItem, store: InvStore) -> None:
    """Less can be given out than was promised (damage, expiry, a count): the last promised gives way, and is looked for in another store."""
    await db.flush()
    there = (await free_by_store(db, ctx.tenant_id, [item.id])).get((item.id, store.id))
    over = qty(there["held"] - there["usable"]) if there else NIL
    if over <= 0:
        return
    touched = {}
    for h, line, r in (await db.execute(select(InvHold, InvRequestLine, InvRequest).join(InvRequestLine, InvRequestLine.id == InvHold.line_id).join(InvRequest, InvRequest.id == InvRequestLine.request_id)
                                        .where(InvHold.item_id == item.id, InvHold.store_id == store.id).order_by(InvRequest.urgent, InvRequest.needed_by.desc(), InvHold.held_at.desc()))).all():
        cut = min(over, h.quantity)
        if cut <= 0:
            break
        h.quantity, over = qty(h.quantity - cut), qty(over - cut)
        if h.quantity <= 0:
            await db.delete(h)
        await db.flush()
        touched[r.id] = (r, line)
    for r, line in touched.values():
        await _keep_aside(db, r, line)
        await restate(db, ctx, r)
        note(db, ctx, "REQUEST", r.request_no, f"Less {item.name} is ready than before: some of it in {store.name} cannot be given out")


async def let_go(db: AsyncSession, line_ids: Sequence[str]) -> List[str]:
    """Puts what was kept aside back for others; returns the items this frees."""
    freed = []
    for hs in (await held_for(db, line_ids)).values():
        for h in hs:
            freed.append(h.item_id)
            await db.delete(h)
    await db.flush()
    return freed


# ---- the job ------------------------------------------------------------------------------------------------------------

async def _job(db: AsyncSession, ctx: InvContext, p: RequestIn) -> Dict[str, Any]:
    """Name, ward and place of the job. A water complaint gives them itself."""
    if p.job_type == "WATER_COMPLAINT":
        c = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.complaint_no == (p.job_ref or "").strip().upper()))
        if c is None:
            raise bad_request("Give the number of a water complaint.")
        if c.status == "CLOSED":
            raise bad_request(f"Complaint {c.complaint_no} is closed.")
        return {"job_ref": c.complaint_no, "job_title": f"{c.complaint_type.replace('_', ' ').capitalize()}: {c.description}"[:250], "ward_id": c.ward_id, "latitude": c.latitude, "longitude": c.longitude}
    if not p.job_title:
        raise bad_request("Say what the material is for.")
    if p.ward_id and p.ward_id not in await wards_of(db, ctx.tenant_id):
        raise bad_request("Choose a ward of this city.")
    return {"job_ref": (p.job_ref or "").upper() or None, "job_title": p.job_title, "ward_id": p.ward_id, "latitude": p.latitude, "longitude": p.longitude}


async def open_request(db: AsyncSession, ctx: InvContext, p: RequestIn) -> InvRequest:
    if p.client_key:
        same = await db.scalar(select(InvRequest).where(InvRequest.tenant_id == ctx.tenant_id, InvRequest.client_key == p.client_key, InvRequest.asked_by == ctx.username))
        if same is not None:
            return same
    if named(await departments(db, ctx), p.department) is None:
        raise bad_request("Choose the department from the list.")
    if not ctx.can("request.view") and p.department not in await my_departments(db, ctx):
        raise forbidden("You can ask for your own department only.")
    if p.needed_by < today():
        raise bad_request("The day it is needed has passed.")
    job, items = await _job(db, ctx, p), [await load_item(db, ctx, x.item) for x in p.lines]
    if len({i.id for i in items}) < len(items):
        raise bad_request("The same item is there twice. Put it in one line.")
    gone = next((i for i in items if not i.is_active), None)
    if gone:
        raise bad_request(f"{gone.name} is no longer kept.")
    est = sum((money(unit_cost(i) * x.quantity) for i, x in zip(items, p.lines)), ZERO)
    limit = Decimal(str((await get_setting(db, ctx.tenant_id, "approvals"))["requestOfficerUpTo"]))
    days = (await get_setting(db, ctx.tenant_id, "days"))["decideRequest"]
    r = InvRequest(tenant_id=ctx.tenant_id, request_no=await new_doc_no(db, ctx.tenant_id, "REQ"), department=p.department, job_type=p.job_type, **job, needed_by=p.needed_by, urgent=p.urgent,
                   needs="COMMISSIONER" if est > limit else "DEPARTMENT", est_value=est, due_on=today() if p.urgent else today() + datetime.timedelta(days=days), asked_by=ctx.username, asked_at=utcnow(), client_key=p.client_key)
    db.add(r)
    await db.flush()
    for n, (item, x) in enumerate(zip(items, p.lines), start=1):
        db.add(InvRequestLine(tenant_id=ctx.tenant_id, request_id=r.id, line_no=n, item_id=item.id, asked=x.quantity))
    audit(db, ctx, "REQUEST_ASKED", "request", r.request_no, None, {"items": len(items), "job": r.job_title})
    note(db, ctx, "REQUEST", r.request_no, f"Asked for {counted(len(items), 'item')}" + (f": {p.note}" if p.note else ""))
    await db.flush()
    return r


async def decide_request(db: AsyncSession, ctx: InvContext, r: InvRequest, p: RequestDecideIn) -> None:
    ctx.not_own(r.asked_by, "asked for this")
    if r.state != "ASKED":
        raise conflict(f"{r.request_no} was decided already.")
    if not await may_decide(db, ctx, r):
        raise forbidden("This is above an officer’s limit, so the Commissioner decides it." if r.needs == "COMMISSIONER" else "The officer of the department that asked decides this.")
    r.decided_by, r.decided_at, r.decide_note = ctx.username, utcnow(), p.note
    if not p.approve:
        r.state, r.closed_at = "REFUSED", utcnow()
        note(db, ctx, "REQUEST", r.request_no, f"Refused: {p.note}")
    else:
        lines, wanted = await lines_of(db, r), {x.line_no: x.quantity for x in p.lines}
        items = await lock_items(db, ctx, [x.item_id for x in lines])
        if set(wanted) - {x.line_no for x in lines}:
            raise bad_request("One of the lines is not in this request.")
        for x in lines:
            x.approved = qty(wanted.get(x.line_no, x.asked))
            if x.approved > x.asked:
                raise bad_request(f"Only {amount(x.asked, items[x.item_id].unit)} of {items[x.item_id].name} was asked for.")
        if not any(x.approved for x in lines):
            raise bad_request("Nothing is left to give. Refuse the request instead.")
        if p.store:
            r.store_id = (await load_store(db, ctx, p.store)).id
        if not r.store_id:
            free = await free_by_store(db, ctx.tenant_id, [x.item_id for x in lines])
            most = lambda s: sum(1 for x in lines if x.approved and free.get((x.item_id, s.id), {}).get("free", NIL) >= x.approved)  # noqa: E731
            stores = await _nearest(db, r)
            r.store_id = max(stores, key=most).id if stores else None
        for x in lines:
            await _keep_aside(db, r, x)
        await restate(db, ctx, r)
        cut = [x for x in lines if x.approved < x.asked]
        note(db, ctx, "REQUEST", r.request_no, ("Approved" if not cut else f"Approved, with less of {counted(len(cut), 'item')}") + (f": {p.note}" if p.note else "") + f". {STATES[r.state]}")
    audit(db, ctx, "REQUEST_DECIDED", "request", r.request_no, None, {"approve": p.approve, "note": p.note})
    await tell(db, ctx.tenant_id, r.asked_by, f"Your request {r.request_no} was {'approved' if p.approve else 'refused: ' + (p.note or '')}.", ref=("REQUEST", r.request_no), once=f"decided:{r.request_no}")


async def cancel_request(db: AsyncSession, ctx: InvContext, r: InvRequest, reason: str) -> None:
    if r.state not in OPEN:
        raise conflict(f"{r.request_no} is finished.")
    if r.asked_by != ctx.username and not ctx.can("request.approve"):
        raise forbidden("The person who asked, or an officer, can call it off.")
    lines = await lines_of(db, r)
    items = await lock_items(db, ctx, [x.item_id for x in lines])
    await let_go(db, [x.id for x in lines])
    some = any(x.given for x in lines)
    for x in lines:
        x.approved, x.to_buy = x.given, NIL
    r.state, r.closed_at = "GIVEN" if some else "CANCELLED", utcnow()
    audit(db, ctx, "REQUEST_CANCELLED", "request", r.request_no, None, {"reason": reason})
    note(db, ctx, "REQUEST", r.request_no, f"{'The rest was called' if some else 'Called'} off: {reason}")
    await fill_waiting(db, ctx, list(items))


# ---- reading ------------------------------------------------------------------------------------------------------------

async def request_rows(db: AsyncSession, ctx: InvContext, rows: Sequence[InvRequest]) -> List[Dict[str, Any]]:
    wards, stores, names, deps = await wards_of(db, ctx.tenant_id), await stores_of(db, ctx.tenant_id), await people(db, [r.asked_by for r in rows]), await departments(db, ctx)
    lines = (await db.execute(select(InvRequestLine.request_id, InvItem.name, InvRequestLine.asked, InvItem.unit).join(InvItem, InvItem.id == InvRequestLine.item_id)
                              .where(InvRequestLine.request_id.in_([r.id for r in rows] or [""])).order_by(InvRequestLine.line_no))).all()
    first: Dict[str, List[str]] = {}
    for rid, name, n, unit in lines:
        first.setdefault(rid, []).append(f"{name}, {amount(n, unit)}")
    day = today()
    return [{
        "requestNo": r.request_no, "department": r.department, "departmentName": (named(deps, r.department) or {}).get("name") or r.department, "jobType": r.job_type, "jobTypeText": JOBS.get(r.job_type, r.job_type),
        "jobRef": r.job_ref, "jobTitle": r.job_title, "wardNumber": wards[r.ward_id].ward_number if r.ward_id in wards else None, "latitude": r.latitude, "longitude": r.longitude, "neededBy": r.needed_by,
        "urgent": r.urgent, "store": stores[r.store_id].code if r.store_id in stores else None, "storeName": stores[r.store_id].name if r.store_id in stores else None, "state": r.state, "stateText": STATES[r.state],
        "needs": r.needs, "estValue": r.est_value, "dueOn": r.due_on, "late": (r.state == "ASKED" and r.due_on < day) or (r.state in ("READY", "PART", "WAITING") and r.needed_by < day),
        "askedBy": names.get(r.asked_by, r.asked_by), "askedAt": r.asked_at, "items": first.get(r.id, []), "mine": r.asked_by == ctx.username,
    } for r in rows]


@router.get("/requests")
async def list_requests(search: Optional[str] = Query(None), view: str = Query("open"), department: Optional[str] = Query(None), state: Optional[str] = Query(None), item: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """`view`: decide (waits for me), give (ready to hand over), buy (waits for stock), mine, open or all. Urgent first, then by the day it is needed."""
    ctx.require("request.view", "request.ask", "request.approve")
    R = InvRequest
    base = [R.tenant_id == ctx.tenant_id, await in_reach(db, ctx)]
    deciding = [R.state == "ASKED", R.asked_by != ctx.username]
    if not ctx.can("request.approve"):
        deciding.append(R.id.is_(None))
    elif not ctx.roles & (ADMIN | COMMISSIONER):
        deciding += [R.needs == "DEPARTMENT", R.department.in_(await my_departments(db, ctx, deciding=True) or [""])]
    here = [] if ctx.store_ids is None else [R.request_no.in_(select(InvHold.request_no).where(InvHold.tenant_id == ctx.tenant_id, InvHold.store_id.in_(ctx.store_ids or {""})))]
    views = {"decide": deciding, "give": [R.state.in_(("READY", "PART")), *here], "buy": [R.state.in_(("WAITING", "PART"))], "mine": [R.asked_by == ctx.username], "open": [R.state.in_(OPEN)], "all": []}
    if view not in views:
        raise bad_request("Choose a list from the page.")
    stmt = select(R).where(*base, *views[view])
    if search and search.strip():
        like = f"%{search.strip()}%"
        has = select(InvRequestLine.request_id).join(InvItem, InvItem.id == InvRequestLine.item_id).where(InvRequestLine.tenant_id == ctx.tenant_id, or_(InvItem.name.ilike(like), InvItem.code.ilike(like)))
        stmt = stmt.where(or_(R.request_no.ilike(like), R.job_title.ilike(like), R.job_ref.ilike(like), R.id.in_(has)))
    if department:
        stmt = stmt.where(R.department == department)
    if state:
        stmt = stmt.where(R.state == state.upper())
    if item:
        stmt = stmt.where(R.id.in_(select(InvRequestLine.request_id).join(InvItem, InvItem.id == InvRequestLine.item_id).where(InvRequestLine.tenant_id == ctx.tenant_id, func.upper(InvItem.code) == item.upper())))
    still = case((R.state.in_(OPEN), 0), else_=1)
    rows, total = await paginate(db, stmt.order_by(still, case((still == 0, R.urgent), else_=None).desc(), case((still == 0, R.needed_by), else_=None), R.asked_at.desc(), R.id), skip, limit)
    counts = {k: await db.scalar(select(func.count(R.id)).where(*base, *w)) or 0 for k, w in views.items()}
    return {**page(await request_rows(db, ctx, [r for (r,) in rows]), total, skip, limit), "counts": counts}


def _steps(r: InvRequest, used: bool) -> List[Dict[str, Any]]:
    """The five steps of a request, for the strip at the top of its page."""
    at = {"ASKED": 1, "REFUSED": 1, "CANCELLED": 1, "WAITING": 2, "PART": 2, "READY": 3, "GIVEN": 4}[r.state]
    if used and r.state == "GIVEN":
        at = 5
    names = ["Asked", "Refused" if r.state == "REFUSED" else "Called off" if r.state == "CANCELLED" else "Approved", "Kept aside", "Given", "Used on the job"]
    when = [r.asked_at, r.decided_at, r.ready_at, r.closed_at if r.state == "GIVEN" else None, None]
    return [{"name": n, "at": when[i], "state": "done" if i < at else "stop" if r.state in ("REFUSED", "CANCELLED") and i == 1 else "now" if i == at and r.state not in ("REFUSED", "CANCELLED") else "next"} for i, n in enumerate(names)]


@router.get("/requests/{no}")
async def get_request(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("request.view", "request.ask", "request.approve")
    r = await load_request(db, ctx, no)
    out, lines = (await request_rows(db, ctx, [r]))[0], await lines_of(db, r)
    items, stores = await items_of(db, ctx.tenant_id, [x.item_id for x in lines]), await stores_of(db, ctx.tenant_id)
    free, holds, sees = await free_by_store(db, ctx.tenant_id, list(items)), await held_for(db, [x.id for x in lines]), ctx.can("value.view") or ctx.can("request.approve")
    near = [s for s in await _nearest(db, r)]
    slips = (await db.execute(select(InvSlip).where(InvSlip.tenant_id == ctx.tenant_id, InvSlip.request_no == r.request_no).order_by(InvSlip.given_at))).scalars().all()
    given = (await db.execute(select(InvSlipLine).where(InvSlipLine.slip_id.in_([s.id for s in slips] or [""])))).scalars().all()
    names = await people(db, [r.asked_by, r.decided_by, *[s.given_by for s in slips]])
    settled = bool(given) and all(g.settled_at for g in given)
    out["lines"] = [{
        "lineNo": x.line_no, "item": items[x.item_id].code, "name": items[x.item_id].name, "nameTe": items[x.item_id].name_te, "unit": items[x.item_id].unit, "hazardous": items[x.item_id].hazardous,
        "careNote": items[x.item_id].care_note, "asked": x.asked, "approved": x.approved, "given": x.given, "toBuy": x.to_buy, "purchaseNo": x.purchase_no,
        "held": [{"store": stores[h.store_id].code, "name": stores[h.store_id].name, "quantity": h.quantity} for h in holds.get(x.id, [])],
        "where": [{"store": s.code, "name": s.name, "metres": _far(r, s), "free": free[(x.item_id, s.id)]["free"]} for s in near if free.get((x.item_id, s.id), {}).get("free", NIL) > 0],
        **({"estValue": money(unit_cost(items[x.item_id]) * (x.approved if r.state != "ASKED" else x.asked))} if sees else {}),
    } for x in lines]
    out["slips"] = [{"slipNo": s.slip_no, "store": stores[s.store_id].name, "givenTo": s.given_to, "givenOn": s.given_on, "givenBy": names.get(s.given_by), "lines": sum(1 for g in given if g.slip_id == s.id)} for s in slips]
    out["cost"] = sum((g.value - g.returned_value for g in given), ZERO) if sees else None
    out["steps"], out["history"] = _steps(r, settled), await history(db, ctx.tenant_id, "REQUEST", r.request_no)
    out["decidedBy"], out["decidedAt"], out["decideNote"] = names.get(r.decided_by), r.decided_at, r.decide_note
    mine = [h for hs in holds.values() for h in hs if ctx.store_ids is None or h.store_id in ctx.store_ids]
    out["may"] = {"decide": await may_decide(db, ctx, r), "give": ctx.can("stock.give") and r.state in ("READY", "PART") and bool(mine), "cancel": r.state in OPEN and (r.asked_by == ctx.username or ctx.can("request.approve"))}
    out["stores"] = [{"code": s.code, "name": s.name, "metres": _far(r, s)} for s in near if ctx.store_ids is None or s.id in ctx.store_ids]
    return out


@router.post("/requests", status_code=201)
async def ask(p: RequestIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("request.ask")
    r = await open_request(db, ctx, p)
    await db.commit()
    who = "the Commissioner" if r.needs == "COMMISSIONER" else "the department’s officer"
    return {"requestNo": r.request_no, "message": f"{r.request_no} is with {who}."}


@router.post("/requests/{no}/decide")
async def decide(no: str, p: RequestDecideIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("request.approve")
    r = await load_request(db, ctx, no, lock=True)
    await decide_request(db, ctx, r, p)
    await db.commit()
    return {"requestNo": r.request_no, "state": r.state, "message": f"{r.request_no}: {STATES[r.state].lower()}."}


@router.post("/requests/{no}/cancel")
async def call_off(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("request.ask", "request.approve")
    r = await load_request(db, ctx, no, lock=True)
    await cancel_request(db, ctx, r, p.reason)
    await db.commit()
    return {"requestNo": r.request_no, "state": r.state, "message": f"{r.request_no} is called off."}


async def of_job(db: AsyncSession, ctx: InvContext, job_type: str, ref: str) -> Tuple[List[InvRequest], List[InvSlip]]:
    R, S = InvRequest, InvSlip
    asked = (await db.execute(select(R).where(R.tenant_id == ctx.tenant_id, R.job_type == job_type, R.job_ref == ref, await in_reach(db, ctx)).order_by(R.asked_at.desc()))).scalars().all()
    slips = (await db.execute(select(S).where(S.tenant_id == ctx.tenant_id, S.job_type == job_type, S.job_ref == ref).order_by(S.given_at.desc()))).scalars().all()
    return list(asked), list(slips)


@router.get("/jobs/{job_type}/{ref}")
async def for_job(job_type: str, ref: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """The material side of one job, for the page of the module the job belongs to."""
    ctx.require("request.view", "request.ask", "request.approve")
    from .common import linked
    if job_type.upper() == "WATER_COMPLAINT" and not await linked(db, ctx.tenant_id, "I-14"):
        return {"on": False, "requests": []}
    asked, _ = await of_job(db, ctx, job_type.upper(), ref.upper())
    return {"on": True, "department": "WATER" if job_type.upper() == "WATER_COMPLAINT" else None, "canAsk": ctx.can("request.ask"), "requests": await request_rows(db, ctx, asked)}
