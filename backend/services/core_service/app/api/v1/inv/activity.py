"""Who did what in the stores, and every message that went out."""
import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, counted, loads, page, paginate
from app.db.inv_models import InvAuditLog, InvMessage
from app.db.session import get_read_db

from .common import InvContext, inv_context, people
from .settings import SETTING_TEXT

router = APIRouter()
Say = Callable[[Dict[str, Any], str], str]
AREAS = {"STOCK": "Items and stock", "REQUESTS": "Requests and slips", "BUYING": "Buying", "CARE": "Fuel, gear and tools", "CHECKS": "Counts and disposal", "SETUP": "Settings and nightly work"}
# the page that opens each kind of record, under the names the screens use
PAGES = {"item": "item", "store": "store", "request": "request", "slip": "slip", "transfer": "transfer", "correction": "corrections", "purchase": "purchase", "order": "order", "receipt": "receipt", "plan": "plan", "vehicle": "vehicle",
         "worker": "worker", "tool": "tool", "count": "count", "disposal": "disposal"}


def why(v: Dict[str, Any], key: str = "reason") -> str:
    said = str(v.get(key) or "").strip()
    return f": {said}" if said else ""


# what each entry of the log says, and the part of the module it belongs to; later parts add their own
ACTIONS: Dict[str, Tuple[str, Say]] = {
    "ITEM_ADDED": ("STOCK", lambda v, no: f"Added {v.get('name') or 'an item'}, {no}"),
    "ITEM_CHANGED": ("STOCK", lambda v, no: f"Changed item {no}"),
    "OPENING_LOADED": ("STOCK", lambda v, no: f"Took in the opening stock of {counted(v.get('items') or 0, 'item')} at store {no}"),
    "STORE_OPENED": ("STOCK", lambda v, no: f"Opened the store {v.get('name') or no}"),
    "STORE_CHANGED": ("STOCK", lambda v, no: f"Changed the store {v.get('name') or no}"),
    "SHELF_ADDED": ("STOCK", lambda v, no: f"Added shelf {v.get('shelf') or ''} to store {no}"),
    "SHELF_CHANGED": ("STOCK", lambda v, no: f"Changed shelf {v.get('shelf') or ''} of store {no}"),
    "SET_APART": ("STOCK", lambda v, no: f"Set {v.get('quantity')} of {no} apart{why(v)}"),
    "PUT_BACK": ("STOCK", lambda v, no: f"Put {v.get('quantity')} of {no} back{why(v)}"),
    "TRANSFER_SENT": ("STOCK", lambda v, no: f"Sent {counted(v.get('items') or 0, 'item')} from {v.get('from')} to {v.get('to')}, {no}"),
    "TRANSFER_RECEIVED": ("STOCK", lambda v, no: f"Received {no}" + (f", {counted(v['short'], 'item')} short" if v.get("short") else "")),
    "TRANSFER_CANCELLED": ("STOCK", lambda v, no: f"Called back {no}{why(v)}"),
    "REQUEST_ASKED": ("REQUESTS", lambda v, no: f"Asked for {counted(v.get('items') or 0, 'item')}, {no}: {v.get('job') or ''}".rstrip(": ")),
    "REQUEST_DECIDED": ("REQUESTS", lambda v, no: f"{'Approved' if v.get('approve') else 'Refused'} {no}{why(v, 'note')}"),
    "REQUEST_CANCELLED": ("REQUESTS", lambda v, no: f"Called off {no}{why(v)}"),
    "STOCK_GIVEN": ("REQUESTS", lambda v, no: f"Gave {counted(v.get('items') or 0, 'item')} to {v.get('to') or ''}, slip {no}"),
    "STOCK_USED": ("REQUESTS", lambda v, no: f"Recorded what was used from slip {no}"),
    "STOCK_RETURNED": ("REQUESTS", lambda v, no: f"Took back material from slip {no}"),
    "CONTRACT_ADDED": ("BUYING", lambda v, no: f"Kept the rate contract {v.get('contract') or no} with {v.get('vendor') or 'a supplier'}"),
    "CONTRACT_ENDED": ("BUYING", lambda v, no: f"Ended the rate contract {v.get('contract') or no}{why(v)}"),
    "LEVELS_SET": ("BUYING", lambda v, no: f"Set the reorder levels of {counted(v.get('items') or 0, 'item')}"),
    "PLAN_MADE": ("BUYING", lambda v, no: f"Worked out the buying plan of {no}"),
    "PLAN_SENT": ("BUYING", lambda v, no: f"Sent the buying plan of {no} for approval"),
    "PLAN_DECIDED": ("BUYING", lambda v, no: f"{'Approved' if v.get('approve') else 'Sent back'} the buying plan of {no}{why(v, 'note')}"),
    "PURCHASE_STARTED": ("BUYING", lambda v, no: f"Started the purchase {no}: {v.get('title') or ''}"),
    "OFFER_ADDED": ("BUYING", lambda v, no: f"Added the offer of {v.get('vendor')} to {no}"),
    "OFFER_REMOVED": ("BUYING", lambda v, no: f"Took the offer of {v.get('vendor')} out of {no}"),
    "OFFER_CHOSEN": ("BUYING", lambda v, no: f"Chose the offer of {v.get('vendor')} for {no}{why(v)}"),
    "ROUTE_SET": ("BUYING", lambda v, no: f"Set the route of {no} to {v.get('route')}{why(v)}"),
    "MINUTES_KEPT": ("BUYING", lambda v, no: f"Kept the committee’s minutes for {no}"),
    "PURCHASE_SENT": ("BUYING", lambda v, no: f"Sent {no} for approval"),
    "PURCHASE_DECIDED": ("BUYING", lambda v, no: f"{'Approved' if v.get('approve') else 'Sent back' if v.get('sendBack') else 'Refused'} {no}{why(v, 'note')}"),
    "PURCHASE_CANCELLED": ("BUYING", lambda v, no: f"Called off {no}{why(v)}"),
    "ORDER_PLACED": ("BUYING", lambda v, no: f"Placed the order {no} with {v.get('vendor')}"),
    "ORDER_EXTENDED": ("BUYING", lambda v, no: f"Gave more time on {no}{why(v)}"),
    "ORDER_CLOSED": ("BUYING", lambda v, no: f"Closed {no} before all of it came{why(v)}"),
    "ORDER_CANCELLED": ("BUYING", lambda v, no: f"Cancelled {no}{why(v)}"),
    "GOODS_COUNTED": ("BUYING", lambda v, no: f"Counted the goods on {v.get('order')}, {no}"),
    "GOODS_INSPECTED": ("BUYING", lambda v, no: f"Inspected the goods on {no}" + (", some rejected" if v.get("rejected") else "")),
    "GOODS_SENT_BACK": ("BUYING", lambda v, no: f"Sent back what was not accepted on {no}"),
    "RECEIPT_CANCELLED": ("BUYING", lambda v, no: f"Called off {no}{why(v)}"),
    "EXPIRED_LOCKED": ("STOCK", lambda v, no: f"Expired stock of {no} was set apart"),
    "VEHICLE_ADDED": ("CARE", lambda v, no: f"Added the vehicle {no}"),
    "VEHICLE_CHANGED": ("CARE", lambda v, no: f"Changed the vehicle {no}"),
    "FUEL_GIVEN": ("CARE", lambda v, no: f"Recorded fuel for {no}"),
    "FUEL_LOOKED_INTO": ("CARE", lambda v, no: f"Looked into the fuel use of {no}{why(v, 'note')}"),
    "FUEL_TAKEN_BACK": ("CARE", lambda v, no: f"Took back a fuel entry of {no}{why(v)}"),
    "WORKER_ADDED": ("CARE", lambda v, no: f"Added {v.get('name') or 'a worker'}, {no}"),
    "WORKER_CHANGED": ("CARE", lambda v, no: f"Changed {v.get('name') or 'a worker'}, {no}"),
    "GEAR_GIVEN": ("CARE", lambda v, no: f"Gave {v.get('name') or no} safety gear, {v.get('gear') or ''}" + (f", early{why(v, 'early')}" if v.get("early") else "")),
    "TOOLS_NUMBERED": ("CARE", lambda v, no: f"Numbered {counted(v.get('tools') or 0, 'tool')} of {no} in {v.get('store') or ''}"),
    "TOOL_LENT": ("CARE", lambda v, no: f"Lent {no} to {v.get('to') or ''}"),
    "TOOL_RETURNED": ("CARE", lambda v, no: f"Took {no} back from {v.get('from') or ''}" + (", broken" if v.get("damaged") else "")),
    "TOOL_REPAIRED": ("CARE", lambda v, no: f"{no} was repaired{why(v)}"),
    "TOOL_UNNUMBERED": ("CARE", lambda v, no: f"Put {no} back into stock without its number{why(v)}"),
    "TOOL_RECOVERED": ("CARE", lambda v, no: f"Settled the price of {no} with {v.get('from') or ''}: {str(v.get('how') or '').lower()}"),
    "COUNT_STARTED": ("CHECKS", lambda v, no: f"Started {no}, {str(v.get('kind') or 'a count').lower()} of {v.get('store') or ''}"),
    "COUNT_HANDED_IN": ("CHECKS", lambda v, no: f"Handed in {no}: " + (f"{counted(v['differences'], 'line')} differ" + ("s" if v["differences"] == 1 else "") if v.get("differences") else "everything agrees")),
    "COUNT_AGAIN": ("CHECKS", lambda v, no: f"Asked for {counted(v.get('lines') or 0, 'line')} of {no} to be counted again"),
    "COUNT_SETTLED": ("CHECKS", lambda v, no: f"Explained {counted(v.get('differences') or 0, 'difference')} of {no}"),
    "COUNT_STOPPED": ("CHECKS", lambda v, no: f"Stopped {no}{why(v)}"),
    "DISPOSAL_PROPOSED": ("CHECKS", lambda v, no: f"Proposed {no}: {v.get('title') or ''}"),
    "DISPOSAL_DECIDED": ("CHECKS", lambda v, no: f"{'Approved' if v.get('approve') else 'Refused'} {no}{why(v, 'note')}"),
    "DISPOSAL_SOLD": ("CHECKS", lambda v, no: f"Recorded the sale of {no} to {v.get('buyer') or ''}"),
    "DISPOSAL_DONE": ("CHECKS", lambda v, no: f"{no} left: {v.get('title') or ''}"),
    "DISPOSAL_STOPPED": ("CHECKS", lambda v, no: f"Stopped {no}{why(v)}"),
    "CORRECTION_ASKED": ("CHECKS", lambda v, no: f"Asked for the correction {no} of {v.get('item')}{why(v)}"),
    "CORRECTION_DECIDED": ("CHECKS", lambda v, no: f"{'Approved' if v.get('approve') else 'Refused'} the correction {no} of {v.get('item')}{why(v, 'note')}"),
    "SETTING_CHANGED": ("SETUP", lambda v, no: f"Changed the setting “{SETTING_TEXT[no][0] if no in SETTING_TEXT else no}”{why(v)}"),
    "FINANCE_JOINED": ("SETUP", lambda v, no: f"{counted(v.get('items') or 0, 'item')} joined to Finance’s stock register"),
    "DAILY_JOBS_RUN": ("SETUP", lambda v, no: "Ran the nightly work"),
}


def said_of(r: InvAuditLog) -> str:
    """One entry of the log in plain words. One this list does not know still reads as words."""
    value = loads(r.new_json, {}) or {}
    no = r.entity_id or ""
    if r.action in ACTIONS:
        return ACTIONS[r.action][1](value if isinstance(value, dict) else {}, no)
    return f"{r.action.replace('_', ' ').capitalize()} {no}".strip()


def between(column: Any, since: Optional[datetime.date], until: Optional[datetime.date]) -> List[Any]:
    """The city's days, on a column kept in UTC."""
    if since and until and until < since:
        raise bad_request("The last day is before the first.")
    start = lambda day: datetime.datetime.combine(day, datetime.time()) - BUSINESS_UTC_OFFSET  # noqa: E731
    return ([column >= start(since)] if since else []) + ([column < start(until + datetime.timedelta(days=1))] if until else [])


@router.get("/activity")
async def list_activity(search: Optional[str] = Query(None), area: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """Everything done in the module, the newest first. The search looks at the number, the person and what was done."""
    ctx.require("activity.view")
    A = InvAuditLog
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, *between(A.created_at, since, until))
    if area:
        if area.upper() not in AREAS:
            raise bad_request("Choose a part of the module from the list.")
        stmt = stmt.where(A.action.in_([k for k, (part, _) in ACTIONS.items() if part == area.upper()]))
    word = (search or "").strip()
    if word:
        like = f"%{word}%"
        said = [k for k, (_, say) in ACTIONS.items() if word.lower() in say({}, "").lower()]
        stmt = stmt.where(or_(A.entity_id.ilike(like), A.actor.ilike(like), A.new_json.ilike(like), A.action.in_(said)))
    rows, total = await paginate(db, stmt.order_by(A.created_at.desc(), A.id), skip, limit)
    names = await people(db, [r.actor for (r,) in rows])
    part = lambda r: ACTIONS[r.action][0] if r.action in ACTIONS else "SETUP"  # noqa: E731
    return page([{"id": r.id, "at": r.created_at, "actor": names.get(r.actor, r.actor), "text": said_of(r), "area": part(r), "areaText": AREAS[part(r)], "no": r.entity_id if r.entity_type in PAGES else None,
                  "page": PAGES.get(r.entity_type), "address": r.ip_address} for (r,) in rows], total, skip, limit)


@router.get("/messages")
async def list_messages(search: Optional[str] = Query(None), state: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    """Every message as it was worded. `state`: KEPT (written down by the stand-in sender) or NO_NUMBER."""
    ctx.require("activity.view")
    M = InvMessage
    base = select(M).where(M.tenant_id == ctx.tenant_id, *between(M.created_at, since, until))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(M.recipient.ilike(like), M.message.ilike(like), M.ref_no.ilike(like)))
    tests = {"KEPT": M.status != "NO_RECIPIENT", "NO_NUMBER": M.status == "NO_RECIPIENT"}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(M.id).subquery())) for k, t in tests.items()}
    if state:
        if state.upper() not in tests:
            raise bad_request("Choose a group from the list.")
        base = base.where(tests[state.upper()])
    rows, total = await paginate(db, base.order_by(M.created_at.desc(), M.id), skip, limit)
    names = await people(db, [m.recipient for (m,) in rows])
    return {**page([{"id": m.id, "at": m.created_at, "to": names.get(m.recipient or "") or m.recipient, "text": m.message, "no": m.ref_no, "page": PAGES.get(m.ref_type.lower()),
                     "state": "NO_NUMBER" if m.status == "NO_RECIPIENT" else "KEPT"} for (m,) in rows], total, skip, limit), "counts": counts}
