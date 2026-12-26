"""Who did what in the module, and every message that went out (SRS section 5: every record shows its history)."""
import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, counted, loads, page, paginate
from app.core.uch_calc import inr
from app.db.session import get_read_db
from app.db.tpl_models import TplAuditLog, TplMessage

from .cases import FLOWS
from .common import TplContext, tpl_context
from .settings import SETTING_TEXT

router = APIRouter()
Say = Callable[[Dict[str, Any], str], str]
AREAS = {"CASES": "Applications and cases", "PLANS": "Plans", "RULES": "Rules and protected areas", "ROADS": "Roads and rights", "MONEY": "Money", "SETUP": "Settings and nightly work"}
# the page that opens each kind of record, under the names the screens use
PAGES = {"case": "case", "CASE": "case", "plan": "plan", "PLAN": "plan", "area": "areas", "AREA": "areas", "receipt": "receipts", "adjustment": "changes", "road": "road", "ROAD": "road", "tdr": "tdr", "TDR": "tdr", "street": "street", "STREET": "street", "ad-site": "sites", "handoff": "handoffs", "drive": "drive", "goods": "goods"}


def _why(v: Dict[str, Any], key: str = "reason") -> str:
    said = str(v.get(key) or "").strip()
    return f": {said}" if said else ""


# what each entry of the log says, and the part of the module it belongs to; a later part of the module adds its own
ACTIONS: Dict[str, Tuple[str, Say]] = {
    "CASE_OPENED": ("CASES", lambda v, no: f"Opened {FLOWS[v['kind']].label.lower() if v.get('kind') in FLOWS else 'case'} {no}, {v.get('title') or ''}".rstrip(", ")),
    "VISIT_REPORTED": ("CASES", lambda v, no: f"Reported visit {no}" + (f", {v['awayM']} m from the site" if v.get("awayM") else "")),
    "OBJECTION_ANSWERED": ("PLANS", lambda v, no: f"Answered objection {no}"),
    "PLAN_STARTED": ("PLANS", lambda v, no: f"Started plan {no}, {v.get('name') or ''}".rstrip(", ")),
    "PLAN_FILE": ("PLANS", lambda v, no: f"Loaded a file into plan {no}, {counted(v.get('loaded') or 0, 'piece')}"),
    "PLAN_PUBLISHED": ("PLANS", lambda v, no: f"Published plan {no} for objections"),
    "PLAN_APPROVED": ("PLANS", lambda v, no: f"Approved plan {no}"),
    "PLAN_IN_FORCE": ("PLANS", lambda v, no: f"Plan {no} came into force"),
    "PLAN_WITHDRAWN": ("PLANS", lambda v, no: f"Withdrew plan {no}{_why(v)}"),
    "RULES_PROPOSED": ("RULES", lambda v, no: f"Proposed version {no} of the building rules{_why(v)}"),
    "RULES_APPROVED": ("RULES", lambda v, no: f"Approved version {no} of the building rules"),
    "RULES_REFUSED": ("RULES", lambda v, no: f"Refused version {no} of the building rules{_why(v, 'note')}"),
    "RULES_TAKEN_BACK": ("RULES", lambda v, no: f"Took back version {no} of the building rules{_why(v)}"),
    "AREA_ADDED": ("RULES", lambda v, no: f"Added the protected area {v.get('name') or no}"),
    "AREA_CHANGED": ("RULES", lambda v, no: f"Changed the protected area {v.get('name') or no}{_why(v)}"),
    "AREA_ENDED": ("RULES", lambda v, no: f"Ended the protected area {v.get('name') or no}{_why(v)}"),
    "AREA_FILE": ("RULES", lambda v, no: f"Loaded a file of protected areas, {v.get('loaded') or 0} of them"),
    "SITE_ADDED": ("SETUP", lambda v, no: f"Added the hoarding site {no}, {v.get('name') or ''}".rstrip(", ")),
    "SITE_CHANGED": ("SETUP", lambda v, no: f"Changed the hoarding site {no}, {v.get('name') or ''}".rstrip(", ")),
    "STREET_PROPOSED": ("ROADS", lambda v, no: f"Proposed the street name {v.get('name') or no}"),
    "STREET_DECIDED": ("ROADS", lambda v, no: f"Recorded that the Council {'agreed to' if v.get('approve') else 'did not agree to'} street name {no}, resolution {v.get('resolutionNo') or ''}".rstrip(", ")),
    "DOORS_NUMBERED": ("ROADS", lambda v, no: f"Numbered {counted(v.get('doors') or 0, 'door')} on street {no}"),
    "DRIVE_PLANNED": ("CASES", lambda v, no: f"Planned the removal drive {no}, {counted(len(v.get('cases') or []), 'case')}"),
    "DRIVE_REPORTED": ("CASES", lambda v, no: f"Reported the removal drive {no}"),
    "DRIVE_CALLED_OFF": ("CASES", lambda v, no: f"Called off the removal drive {no}{_why(v)}"),
    "GOODS_DONE": ("CASES", lambda v, no: f"{'Gave back' if v.get('how') == 'RETURNED' else 'Disposed of'} the goods {no}{_why(v, 'note')}"),
    "ROAD_WORK_OPENED": ("ROADS", lambda v, no: f"Opened the road widening {no}, {counted(v.get('plots') or 0, 'plot')} touched"),
    "TDR_PROPOSED": ("ROADS", lambda v, no: f"Proposed the development rights {no}, {v.get('rightsSqm') or 0} sq m"),
    "TDR_DECIDED": ("ROADS", lambda v, no: f"{'Issued' if v.get('approved') else 'Refused'} the development rights {no}{_why(v, 'note')}"),
    "TDR_TRANSFERRED": ("ROADS", lambda v, no: f"Transferred {v.get('sqm') or 0} sq m of {no} to {v.get('to') or 'a buyer'}"),
    "TDR_USED": ("ROADS", lambda v, no: f"Used development rights {no} on {v.get('appNo') or 'a building'}"),
    "TDR_STOP": ("ROADS", lambda v, no: f"Stopped the development rights {no}{_why(v)}"),
    "TDR_RESUME": ("ROADS", lambda v, no: f"Allowed the development rights {no} again{_why(v)}"),
    "HANDOFF_AGAIN": ("CASES", lambda v, no: f"Sent {no} to the other module again"),
    "PAYMENT_TAKEN": ("MONEY", lambda v, no: f"Took {inr(v.get('amount') or 0)} for {no}, receipt {v.get('receiptNo', '')}"),
    "CHEQUE_RETURNED": ("MONEY", lambda v, no: f"Marked the cheque of receipt {no} as returned{_why(v)}"),
    "DAY_CLOSED": ("MONEY", lambda v, no: "Closed the day and handed over the cash"),
    "DAY_CLOSE_CHECKED": ("MONEY", lambda v, no: "Checked a cashier's day"),
    "ADJUSTMENT_ASKED": ("MONEY", lambda v, no: f"Asked for a change of {inr(v.get('amount') or 0)} to what is owed on {v.get('ref', '')}, {no}{_why(v)}"),
    "ADJUSTMENT_APPROVED": ("MONEY", lambda v, no: f"Approved the change {no} of {inr(v.get('amount') or 0)}"),
    "ADJUSTMENT_REFUSED": ("MONEY", lambda v, no: f"Refused the change {no}{_why(v, 'note')}"),
    "SETTING_CHANGED": ("SETUP", lambda v, no: f"Changed the setting “{SETTING_TEXT[no][0] if no in SETTING_TEXT else no}”{_why(v)}"),
    "DAILY_JOBS_RUN": ("SETUP", lambda v, no: "Ran the nightly work: plans and rules that came into force, and whatever had run out of time"),
}


def _step_label(action: str) -> Optional[str]:
    """The words on the button that took this step of a case."""
    from .roads import TAKING_ACTS, WORK_ACTS
    kind, code = action.split("_", 1)
    acts = [a for f in FLOWS.values() for a in f.acts] if kind == "CASE" else [*WORK_ACTS, *TAKING_ACTS]
    return next((a.label for a in acts if a.code == code), None)


def area_of(action: str) -> str:
    return ACTIONS[action][0] if action in ACTIONS else "CASES" if action.startswith("CASE_") else "ROADS" if action.startswith("ROAD_") else "SETUP"


def said_of(r: TplAuditLog) -> str:
    """One entry of the log in plain words. One this list does not know still reads as words."""
    value = loads(r.new_json, {}) or {}
    value = value if isinstance(value, dict) else {}
    no = r.entity_id or ""
    if r.action in ACTIONS:
        return ACTIONS[r.action][1](value, no)
    if r.action.startswith(("CASE_", "ROAD_")) and (label := _step_label(r.action)):
        return f"“{label}” on {no}"
    return f"{r.action.replace('_', ' ').capitalize()} {no}".strip()


def _between(column: Any, since: Optional[datetime.date], until: Optional[datetime.date]) -> List[Any]:
    """The city's days, on a column kept in UTC."""
    if since and until and until < since:
        raise bad_request("The last day is before the first.")
    start = lambda day: datetime.datetime.combine(day, datetime.time()) - BUSINESS_UTC_OFFSET  # noqa: E731
    return ([column >= start(since)] if since else []) + ([column < start(until + datetime.timedelta(days=1))] if until else [])


@router.get("/activity")
async def list_activity(search: Optional[str] = Query(None), area: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Everything done in the module, the newest first. The search looks at the number, the person and what was done."""
    ctx.require("activity.view")
    A = TplAuditLog
    stmt = select(A).where(A.tenant_id == ctx.tenant_id, *_between(A.created_at, since, until))
    if area:
        want = area.upper()
        if want not in AREAS:
            raise bad_request("Choose a part of the module from the list.")
        known = A.action.in_([k for k, (part, _) in ACTIONS.items() if part == want])
        steps_of = {"CASES": "CASE_", "ROADS": "ROAD_"}.get(want)
        stmt = stmt.where(or_(known, A.action.startswith(steps_of, autoescape=True)) if steps_of else known)
    word = (search or "").strip()
    if word:
        like, low = f"%{word}%", word.lower()
        steps = {f"CASE_{a.code}" for f in FLOWS.values() for a in f.acts if low in a.label.lower()}
        said = [k for k, (_, say) in ACTIONS.items() if low in say({}, "").lower()]
        stmt = stmt.where(or_(A.entity_id.ilike(like), A.actor.ilike(like), A.new_json.ilike(like), A.action.in_([*said, *steps])))
    rows, total = await paginate(db, stmt.order_by(A.created_at.desc(), A.id), skip, limit)
    return page([{"id": r.id, "at": r.created_at, "actor": r.actor, "text": said_of(r), "area": area_of(r.action), "areaText": AREAS[area_of(r.action)], "no": r.entity_id if r.entity_type in PAGES else None,
                  "page": PAGES.get(r.entity_type), "address": r.ip_address} for (r,) in rows], total, skip, limit)


MESSAGE_WORDS = {"NOTICE": "Enforcement notice", "ORDER": "Enforcement order", "FIXED": "Case closed", "COST": "Cost to pay", "REGULARISED": "Building regularised", "IN_ORDER": "Nothing out of order", "ROAD_NOTICE": "Land needed for a road", "ROAD_DROPPED": "Road not widened",
                 "ROAD_PAID": "Money paid for land", "ROAD_LEFT_OUT": "Land not needed", "TDR": "Development rights", "RECEIVED": "Application received", "RECEIPT": "Receipt", "REFUND": "Refund", "CHEQUE_RETURNED": "Returned cheque", "REFUSED": "Refused", "SENT_BACK": "Something is needed", "CERTIFICATE": "Certificate ready", "OBJECTION_IN": "Objection received",
                 "OBJECTION_OUT": "Objection answered", "NOTICE_OUT": "Public notice", "CHARGES": "Charges to pay", "ORDER_OUT": "Land use order", "DRAFT_OUT": "Draft layout approved",
                 "WORKS_CHECKED": "Works checked", "PLOTS_FREE": "Plots released", "LAYOUT_OUT": "Final layout", "PLOTS_OUT": "Plots approved", "LRS_OUT": "Regularised", "REBATE_OVER": "Rebate over",
                 "AD_LIVE": "Advertisement permitted", "AD_REMIND": "Advertisement ending", "AD_OVER": "Advertisement over", "TAKEN_DOWN": "Taken down by the city", "DEPOSIT_BACK": "Deposit returned", "PERMIT_OUT": "Telecom permit"}


@router.get("/messages")
async def list_messages(search: Optional[str] = Query(None), state: Optional[str] = Query(None), since: Optional[datetime.date] = Query(None), until: Optional[datetime.date] = Query(None), skip: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Every message as it was worded. `state`: KEPT (written down by the stand-in sender) or NO_NUMBER."""
    ctx.require("activity.view")
    M = TplMessage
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
    return {**page([{"id": m.id, "at": m.created_at, "to": m.recipient, "kindText": MESSAGE_WORDS.get(m.template) or m.template.replace("_", " ").capitalize(), "text": m.message_en, "textTe": m.message_te, "no": m.ref_no,
                     "page": PAGES.get(m.ref_type or ""), "state": "NO_NUMBER" if m.status == "NO_RECIPIENT" else "KEPT"} for (m,) in rows], total, skip, limit), "counts": counts}
