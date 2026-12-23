"""
Who did what (SRS section 5, "every record shows its history"): the activity of the whole module, the messages that went out, and what happened to one
record of any list. Everything is read from what the other files write down as they work: UchAuditLog, UchEvent and UchMessage.
"""
import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, loads, not_found, page, paginate
from app.core.uch_calc import inr
from app.db.session import get_read_db
from app.db.uch_models import UchAdjustment, UchAuditLog, UchConcession, UchEvent, UchFine, UchMessage, UchMismatch, UchNotice, UchPickup, UchReceipt, UchUser
from app.db.uch_place_models import UchOrder, UchParkAction, UchParkLeaseMonth, UchParkPass, UchParkPlace, UchParkTicket
from .common import DEFAULT_SETTINGS, UchContext, uch_context

router = APIRouter()

REF_WORDS = {"USER": "account", "FINE": "fine", "PICKUP": "pickup", "BOOKING": "booking", "TICKET": "parking ticket", "PASS": "parking pass", "ACTION": "parking fine", "LEASE": "contractor's bill", "EVENT": "road permit"}
# the page that shows each kind of record, under the names the screens use
REF_PAGES = {"USER": "accounts", "FINE": "fines", "PICKUP": "pickups", "BOOKING": "bookings", "TICKET": "tickets", "PASS": "passes", "ACTION": "parking-fines", "LEASE": "leases", "EVENT": "events", "DISPUTE": "disputes", "CASE": "cases",
             "COMMITTEE": "committees"}
TYPE_PAGES = {**REF_PAGES, "user": "accounts", "fine": "fines", "pickup": "pickups", "receipt": "receipts", "adjustment": "changes", "parking place": "parking", "parking pass": "passes", "parking action": "parking-fines", "case": "cases",
              "concession": "concessions", "dispute": "disputes", "road event": "events", "committee": "committees", "work order": "orders", "booking": "bookings"}
AREAS = {"MONEY": "Money", "ACCOUNTS": "Accounts and bills", "DUES": "Dues and disputes", "STREET": "On the street", "PLACES": "Places and roads", "PARKING": "Parking", "SETUP": "Settings and nightly work"}

Say = Callable[[Dict[str, Any], str], str]


def _why(v: Dict[str, Any], key: str = "reason") -> str:
    said = str(v.get(key) or "").strip()
    return f": {said}" if said else ""


def _count(v: Dict[str, Any], key: str, one: str, many: str) -> str:
    n = int(v.get(key) or 0)
    return f"{n:,} {one if n == 1 else many}"


def _synced(v: Dict[str, Any], _: str) -> str:
    said = [f"{v.get(k)} {word}" for k, word in (("opened", "opened"), ("changed", "changed"), ("closed", "closed")) if v.get(k)]
    return "Brought the accounts up to date with the registers" + (f": {', '.join(said)}" if said else ". Nothing had changed")


# what each entry of the log says, and the part of the module it belongs to
ACTIONS: Dict[str, Tuple[str, Say]] = {
    "PAYMENT_TAKEN": ("MONEY", lambda v, no: f"Took {inr(v.get('amount') or 0)} for {v.get('_ref', 'account')} {no}, receipt {v.get('receiptNo', '')}"),
    "MARKET_DAY_PAID": ("MONEY", lambda v, no: f"Took the day's market fee of {inr(v.get('amount') or 0)} from {no}, receipt {v.get('receiptNo', '')}"),
    "CHEQUE_RETURNED": ("MONEY", lambda v, no: f"Marked the cheque of receipt {no} as returned{_why(v)}"),
    "DAY_CLOSED": ("MONEY", lambda v, no: "Closed the day and handed over the cash"),
    "DAY_CLOSE_CHECKED": ("MONEY", lambda v, no: "Checked a collector's day"),
    "ADJUSTMENT_ASKED": ("MONEY", lambda v, no: f"Asked for a change of {inr(v.get('amount') or 0)} to what is owed on {v.get('ref', '')}, {no}{_why(v)}"),
    "ADJUSTMENT_APPROVED": ("MONEY", lambda v, no: f"Approved the change {no} of {inr(v.get('amount') or 0)}"),
    "ADJUSTMENT_REFUSED": ("MONEY", lambda v, no: f"Refused the change {no}{_why(v, 'note')}"),
    "USER_ADDED": ("ACCOUNTS", lambda v, no: f"Opened account {no}"),
    "USER_CHANGED": ("ACCOUNTS", lambda v, no: f"Changed account {no}"),
    "USER_CLOSED": ("ACCOUNTS", lambda v, no: f"Closed account {no}{_why(v)}"),
    "USERS_REFRESHED": ("ACCOUNTS", _synced),
    "ACCOUNT_LINKED": ("ACCOUNTS", lambda v, no: f"Added account {no} to their own sign-in"),
    "BILLS_RUN": ("ACCOUNTS", lambda v, no: f"Raised the bills for {no}"),
    "MISSED_DAYS": ("ACCOUNTS", lambda v, no: "Recorded days waste was not collected"),
    "MISSED_DAYS_FILE": ("ACCOUNTS", lambda v, no: f"Loaded a file of missed days, {_count(v, 'lines', 'line', 'lines')}"),
    "CATEGORY_SAVED": ("ACCOUNTS", lambda v, no: f"Saved the kind of user {v.get('nameEn') or no}"),
    "RATE_PROPOSED": ("ACCOUNTS", lambda v, no: f"Proposed a new rate, resolution {v.get('resolutionNo') or v.get('resolution_no') or ''}".rstrip(", ")),
    "RATE_APPROVED": ("ACCOUNTS", lambda v, no: "Approved a new rate"),
    "RATE_REFUSED": ("ACCOUNTS", lambda v, no: f"Refused a new rate{_why(v, 'note')}"),
    "WASTE_REGISTERED": ("ACCOUNTS", lambda v, no: f"Registered the waste of {no}"),
    "WASTE_CHECKED": ("ACCOUNTS", lambda v, no: f"Checked how {no} handles its waste{_why(v, 'note')}"),
    "MISMATCH_SETTLED": ("ACCOUNTS", lambda v, no: f"Settled a difference between registers{_why(v, 'outcome')}"),
    "NOTICES_SENT": ("DUES", lambda v, no: f"Sent {_count(v, 'count', 'notice', 'notices')}"),
    "CASE_OPENED": ("DUES", lambda v, no: f"Opened case {no} for {inr(v.get('amount') or 0)}"),
    "CASE_STEP": ("DUES", lambda v, no: f"Added a step to case {no}{_why(v, 'note')}"),
    "CASE_CLOSED": ("DUES", lambda v, no: f"Closed case {no}{_why(v, 'note')}"),
    "CONCESSION_ASKED": ("DUES", lambda v, no: f"Asked for concession {no}"),
    "CONCESSION_GIVEN": ("DUES", lambda v, no: f"Gave concession {no}"),
    "CONCESSION_REFUSED": ("DUES", lambda v, no: f"Refused concession {no}{_why(v, 'note')}"),
    "CONCESSION_ENDED": ("DUES", lambda v, no: f"Ended concession {no}{_why(v)}"),
    "DISPUTE_FILED": ("DUES", lambda v, no: f"Took down dispute {no}"),
    "DISPUTE_DECIDED": ("DUES", lambda v, no: f"Decided dispute {no}{_why(v, 'answer')}"),
    "FINE_GIVEN": ("STREET", lambda v, no: f"Gave fine {no} of {inr(v.get('amount') or 0)}"),
    "FINE_ADDED": ("STREET", lambda v, no: f"Added fine {no} to the dues of {v.get('userNo', '')}"),
    "PICKUP_ASKED": ("STREET", lambda v, no: f"Asked for pickup {no}"),
    "PICKUP_DONE": ("STREET", lambda v, no: f"Fetched pickup {no}"),
    "PICKUP_CANCELLED": ("STREET", lambda v, no: f"Cancelled pickup {no}{_why(v)}"),
    "WORK_ORDER_DONE": ("STREET", lambda v, no: f"Finished job {no}{_why(v, 'note')}"),
    "SPACE_ADDED": ("PLACES", lambda v, no: f"Added {v.get('name') or no} to the places to book"),
    "SPACE_CHANGED": ("PLACES", lambda v, no: f"Changed {v.get('name') or no}"),
    "SPACE_CLOSED": ("PLACES", lambda v, no: f"Closed {no} for some days{_why(v)}"),
    "BOOKING_ASKED": ("PLACES", lambda v, no: f"Asked for booking {no}, {v.get('title') or ''}".rstrip(", ")),
    "BOOKING_POLICE": ("PLACES", lambda v, no: f"Added the police permission to booking {no}"),
    "BOOKING_CONFIRMED": ("PLACES", lambda v, no: f"Agreed to booking {no}"),
    "BOOKING_BOOKED": ("PLACES", lambda v, no: f"Agreed to booking {no}, with nothing to pay"),
    "BOOKING_REFUSED": ("PLACES", lambda v, no: f"Refused booking {no}{_why(v, 'note')}"),
    "BOOKING_CANCELLED": ("PLACES", lambda v, no: f"Cancelled booking {no}{_why(v)}"),
    "BOOKING_INSPECTED": ("PLACES", lambda v, no: f"Checked the place after booking {no}{_why(v, 'note')}"),
    "ROAD_EVENT_ASKED": ("PLACES", lambda v, no: f"Asked for road permit {no}, {v.get('title') or ''}".rstrip(", ")),
    "ROAD_EVENT_NOC": ("PLACES", lambda v, no: f"Recorded a department's answer on road permit {no}"),
    "ROAD_EVENT_AGREED": ("PLACES", lambda v, no: f"Agreed to road permit {no}"),
    "ROAD_EVENT_PERMITTED": ("PLACES", lambda v, no: f"Gave road permit {no}"),
    "ROAD_EVENT_REFUSED": ("PLACES", lambda v, no: f"Refused road permit {no}{_why(v, 'note')}"),
    "ROAD_EVENT_CANCELLED": ("PLACES", lambda v, no: f"Cancelled road permit {no}{_why(v)}"),
    "ROAD_EVENT_INSPECTED": ("PLACES", lambda v, no: f"Checked the road after {no}{_why(v, 'note')}"),
    "COMMITTEE_ASKED": ("PLACES", lambda v, no: f"Asked for standing permit {no}"),
    "COMMITTEE_GIVEN": ("PLACES", lambda v, no: f"Gave standing permit {no}"),
    "COMMITTEE_REFUSED": ("PLACES", lambda v, no: f"Refused standing permit {no}{_why(v, 'note')}"),
    "PARKING_PLACE_ADDED": ("PARKING", lambda v, no: f"Added the parking place {v.get('name') or no}"),
    "PARKING_PLACE_CHANGED": ("PARKING", lambda v, no: f"Changed the parking place {v.get('name') or no}"),
    "PARKING_RATE": ("PARKING", lambda v, no: "Set a parking price"),
    "PARKING_PASS_ASKED": ("PARKING", lambda v, no: f"Asked for parking pass {no}"),
    "PARKING_PASS_AGREED": ("PARKING", lambda v, no: f"Agreed to parking pass {no}"),
    "PARKING_PASS_REFUSED": ("PARKING", lambda v, no: f"Refused parking pass {no}{_why(v, 'note')}"),
    "PARKING_PASS_CANCELLED": ("PARKING", lambda v, no: f"Cancelled parking pass {no}{_why(v)}"),
    "PARKING_FINE": ("PARKING", lambda v, no: f"Fined a vehicle, {no}"),
    "PARKING_CLAMP": ("PARKING", lambda v, no: f"Clamped a vehicle, {no}"),
    "PARKING_TOW": ("PARKING", lambda v, no: f"Towed a vehicle, {no}"),
    "PARKING_RELEASED": ("PARKING", lambda v, no: f"Gave the vehicle back, {no}"),
    "PARKING_RETURN": ("PARKING", lambda v, no: f"Sent a day's collection for {no}"),
    "LEASE_MONTH_CLOSED": ("PARKING", lambda v, no: f"Closed a contractor's month for {no}"),
    "SETTING_CHANGED": ("SETUP", lambda v, no: f"Changed the setting “{_setting_name(no)}”{_why(v)}"),
    "DAILY_JOBS_RUN": ("SETUP", lambda v, no: "Ran the nightly work: accounts, reminders and whatever had run out of time"),
}


def _setting_name(key: str) -> str:
    from .oversight import SETTING_TEXT  # that file reads this module's numbers for the home page
    return SETTING_TEXT[key][0] if key in DEFAULT_SETTINGS else key


def said_of(r: UchAuditLog) -> str:
    """One entry of the log in plain words. One this list does not know still reads as words."""
    value = loads(r.new_json, {}) or {}
    value = value if isinstance(value, dict) else {}
    if r.entity_type in REF_WORDS:
        value["_ref"] = REF_WORDS[r.entity_type]
    known = ACTIONS.get(r.action)
    return known[1](value, r.entity_id or "") if known else f"{r.action.replace('_', ' ').capitalize()} {r.entity_id or ''}".strip()


def _between(column: Any, since: Optional[datetime.date], until: Optional[datetime.date]) -> List[Any]:
    """The city's days, on a column kept in UTC."""
    if since and until and until < since:
        raise bad_request("The last day is before the first.")
    start = lambda day: datetime.datetime.combine(day, datetime.time()) - BUSINESS_UTC_OFFSET  # noqa: E731
    return ([column >= start(since)] if since else []) + ([column < start(until + datetime.timedelta(days=1))] if until else [])


@router.get("/activity")
async def list_activity(search: Optional[str] = Query(None), area: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Everything done in the module, the newest first. The search looks at the number, the person and what was done."""
    ctx.require("activity.view")
    A = UchAuditLog
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, *_between(A.created_at, since, until))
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
    return page([{"id": r.id, "at": r.created_at, "actor": r.actor, "text": said_of(r), "area": ACTIONS[r.action][0] if r.action in ACTIONS else None, "areaText": AREAS[ACTIONS[r.action][0]] if r.action in ACTIONS else "Other",
                  "no": r.entity_id if r.entity_type in TYPE_PAGES else None, "page": TYPE_PAGES.get(r.entity_type), "address": r.ip_address} for (r,) in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Messages
# ------------------------------------------------------------------------------------------------

MESSAGE_WORDS = {
    "BILL": "Bill", "RECEIPT": "Receipt", "REFUND": "Refund", "CHEQUE_RETURNED": "Returned cheque", "FINE": "Spot fine", "PICKUP_DONE": "Pickup", "BULK_FOUND": "Big generator", "WASTE_CHECK": "Waste check", "LEASE_BILL": "Contractor's bill",
    "PARKING_ACTION": "Parking fine", "PASS_DECIDED": "Parking pass", "COMMITTEE_DECIDED": "Standing permit",
}
MESSAGE_GROUPS = {"BOOKING_": "Booking", "EVENT_": "Road permit", "CONCESSION_": "Concession", "DISPUTE_": "Dispute", "DUES_": "Reminder or notice"}


def _kind_of(template: str) -> str:
    return MESSAGE_WORDS.get(template) or next((text for start, text in MESSAGE_GROUPS.items() if template.startswith(start)), template.replace("_", " ").capitalize())


@router.get("/messages")
async def list_messages(search: Optional[str] = Query(None), state: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Every reminder, notice and SMS as it was worded. `state`: KEPT (written down by the stand-in sender) or NO_NUMBER."""
    ctx.require("activity.view")
    M = UchMessage
    base = select(M).where(M.tenant_id == ctx.tenant_id, *_between(M.created_at, since, until))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(M.recipient.ilike(like), M.message_en.ilike(like), M.message_te.ilike(like), M.ref_no.ilike(like)))
    tests = {"KEPT": M.status != "NO_RECIPIENT", "NO_NUMBER": M.status == "NO_RECIPIENT"}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).with_only_columns(M.id).subquery())) for k, t in tests.items()}
    if state:
        if state.upper() not in tests:
            raise bad_request("Choose a group from the list.")
        base = base.where(tests[state.upper()])
    rows, total = await paginate(db, base.order_by(M.created_at.desc(), M.id), skip, limit)
    return {**page([{"id": m.id, "at": m.created_at, "to": m.recipient, "kindText": _kind_of(m.template), "text": m.message_en, "textTe": m.message_te, "no": m.ref_no, "page": REF_PAGES.get(m.ref_type or ""),
                     "state": "NO_NUMBER" if m.status == "NO_RECIPIENT" else "KEPT"} for (m,) in rows], total, skip, limit), "counts": counts}


# ------------------------------------------------------------------------------------------------
# What happened to one record
# ------------------------------------------------------------------------------------------------

# list -> (who may open it, its table, the column with its number, how its story is found). A story is what was noted on the record itself (the type of
# reference), what was noted anywhere that names it (MENTION), or its entries in the log (the entity's name there).
MENTION = "*"
STORIES: Dict[str, Tuple[Tuple[str, ...], Any, str, str]] = {
    "bulk": (("users.view",), UchUser, "user_no", "USER"), "overdue": (("bills.view",), UchUser, "user_no", "USER"), "vending": (("vending.view",), UchUser, "user_no", "USER"),
    "receipts": (("money.view", "payment.field"), UchReceipt, "receipt_no", MENTION), "notices": (("bills.view",), UchNotice, "notice_no", MENTION),
    "concessions": (("concession.ask", "concession.decide", "bills.view"), UchConcession, "concession_no", MENTION), "changes": (("adjust.ask", "adjust.approve"), UchAdjustment, "adjustment_no", "adjustment"),
    "differences": (("users.view",), UchMismatch, "id", "mismatch"), "fines": (("fines.view",), UchFine, "fine_no", "FINE"), "pickups": (("pickups.view",), UchPickup, "pickup_no", "PICKUP"),
    "orders": (("events.view", "orders.do"), UchOrder, "order_no", "work order"), "tickets": (("parking.view",), UchParkTicket, "ticket_no", "TICKET"), "passes": (("parking.view",), UchParkPass, "pass_no", "PASS"),
    "parking-fines": (("parking.view", "parking.enforce"), UchParkAction, "action_no", "ACTION"), "leases": (("parking.view",), UchParkLeaseMonth, "lease_bill_no", "LEASE"), "parking": (("parking.view",), UchParkPlace, "code", "parking place"),
}


@router.get("/history/{kind}")
async def one_history(kind: str, no: str = Query(..., min_length=1, max_length=60), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """What happened to one record of a list, the newest first, for those who may open it."""
    story = STORIES.get(kind)
    if story is None:
        raise not_found("There is no such list.")
    may, table, column, how = story
    ctx.require(*may)
    row = await db.scalar(select(table).where(table.tenant_id == ctx.tenant_id, getattr(table, column) == no))
    if row is None:
        raise not_found(f"{no} was not found.")
    if getattr(row, "ward_id", None):
        ctx.ensure_scope(row.ward_id)
    if how == MENTION or how in REF_PAGES:
        E = UchEvent
        where = E.text.contains(no, autoescape=True) if how == MENTION else (E.ref_type == how) & (E.ref_no == no)
        rows = (await db.execute(select(E).where(E.tenant_id == ctx.tenant_id, where).order_by(E.at.desc(), E.id).limit(100))).scalars().all()
        return {"items": [{"text": e.text, "at": e.at, "actor": e.actor} for e in rows]}
    A = UchAuditLog
    rows = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.entity_type == how, A.entity_id == no).order_by(A.created_at.desc(), A.id).limit(100))).scalars().all()
    return {"items": [{"text": said_of(r), "at": r.created_at, "actor": r.actor} for r in rows]}
