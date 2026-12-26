"""
Status and information queries (SRS GRV-FR-025, interface I-33): what a person owes the city and where their applications,
complaints and RTI requests stand, read live from each module when they ask. Two ways in: a signed-in citizen's own things, and one
thing by its number, for the desk and the call centre or for anyone who also knows the mobile number registered with it.

This is the one file in Grievance that reads the other modules' records. Each module has one reader for "mine" and one for "by
number", so a new module is added by writing its two readers.
"""
import datetime
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.cases import TYPE_LABEL as PTX_CASES, plain_status as ptx_status
from app.api.v1.ptx.common import balances as ptx_balances, dues_total as ptx_dues
from app.api.v1.tpl.cases import FLOWS as TPL_FLOWS
from app.api.v1.tpl.common import owed_by as tpl_owed
from app.api.v1.trl.renewals import renewal_quote
from app.api.v1.uch.citizen import users_of
from app.api.v1.uch.common import balances as uch_balances, day_text, owed, owed_by, when_text as moment_text
from app.api.v1.water.common import balances as wtr_balances, dues_total as wtr_dues
from app.api.v1.water.supply import supply_for
from app.api.v1.water.trips import SERVICES, when_text
from app.db.bpm_models import BpmApplication
from app.db.fnc_models import FncApplication
from app.db.grv_insight_models import GrvStatusQuery
from app.db.grv_models import GrvCategory, GrvRtiApplication, GrvTicket, utcnow
from app.db.ptx_models import PtxApplication, PtxCitizenLink, PtxDemand, PtxParty, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplCase
from app.db.trl_models import TrlApplication, TrlCitizenLink, TrlEstablishment
from app.db.uch_models import UchBill, UchFine, UchUser
from app.db.uch_place_models import UchBooking, UchParkPass, UchRoadEvent
from app.db.water_models import WaterApplication, WaterBill, WaterComplaint, WaterConnection
from app.db.water_network_models import WaterBooking
from app.schemas.grv import StatusFind

from .common import IST, OPEN_STATES, GrvContext, bad_request, grv_context, loads, mask_mobile, not_found, page, short_name

router = APIRouter(prefix="/status")

Thing = Dict[str, Any]
WRONG_TRIES_PER_HOUR = 10


def _today() -> datetime.date:
    return (utcnow() + IST).date()


def _date(value: Any) -> Optional[datetime.date]:
    """A day in India: the database keeps moments in UTC, and plain dates as they are."""
    if isinstance(value, datetime.datetime):
        return (value + IST).date()
    return value


def _day(value: Any) -> str:
    d = _date(value)
    return f"{d.day} {d:%b %Y}" if d else ""


def _digits(mobile: Optional[str]) -> str:
    return "".join(ch for ch in (mobile or "") if ch.isdigit())[-10:]


def thing(module: str, kind: str, number: str, title: str, text: str, *, place: Optional[str] = None, due: Optional[Decimal] = None,
          due_on: Any = None, needs_you: bool = False, finished_at: Any = None, holder: Optional[str] = None, mobile: Optional[str] = None,
          owner: Optional[str] = None) -> Thing:
    """One thing a person can ask about. Keys that start with "_" are for checking who asks, and never leave the server."""
    owed = due if due is not None and due > 0 else None
    return {"moduleCode": module, "kind": kind, "number": number, "title": title, "text": text, "place": place, "amountDue": owed,
            "dueOn": _date(due_on), "overdue": bool(owed and due_on and _date(due_on) < _today()), "needsYou": needs_you or bool(owed),
            "finished": finished_at is not None, "finishedAt": finished_at, "_holder": holder, "_mobile": _digits(mobile), "_owner": (owner or "").lower()}


def _public(x: Thing) -> Thing:
    return {k: v for k, v in x.items() if not k.startswith("_")}


# ------------------------------------------------------------------------------------------------
# Property Tax and Water
# ------------------------------------------------------------------------------------------------

async def _property(db: AsyncSession, p: PtxProperty) -> Thing:
    owed = ptx_dues(await ptx_balances(db, p.tenant_id, p.id))
    owner = await db.scalar(select(PtxParty).where(PtxParty.property_id == p.id, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)).limit(1))
    due_on = await db.scalar(select(func.max(PtxDemand.due_date)).where(PtxDemand.tenant_id == p.tenant_id, PtxDemand.property_id == p.id)) if owed > 0 else None
    text = "Property tax is due." if owed > 0 else "No property tax is due."
    if p.status != "ACTIVE":
        text = "This property is no longer on the tax register."
    return thing("PTX", "DUES", p.upin, "Property tax", text, place=p.address, due=owed, due_on=due_on, holder=owner.full_name if owner else None,
                 mobile=owner.mobile_number if owner else None)


def _ptx_case(a: PtxApplication) -> Thing:
    return thing("PTX", "APPLICATION", a.application_no, PTX_CASES.get(a.app_type, "Property tax application"), ptx_status(a), holder=a.applicant_name,
                 mobile=a.mobile_number, owner=a.created_by, finished_at=a.completed_at if a.status != "IN_PROGRESS" else None)


async def _connection(db: AsyncSession, c: WaterConnection) -> Thing:
    owed = wtr_dues(await wtr_balances(db, c.tenant_id, connection_id=c.id))
    due_on = await db.scalar(select(func.max(WaterBill.due_date)).where(WaterBill.connection_id == c.id)) if owed > 0 else None
    supply = await supply_for(db, c)
    comes = f" Next water: {when_text(supply['next']['startsAt'])}." if supply["next"] and c.status == "ACTIVE" else ""
    stops = f" No supply from {when_text(supply['shutdowns'][0]['startsAt'])} to {when_text(supply['shutdowns'][0]['endsAt'])}: {supply['shutdowns'][0]['reason']}." if supply["shutdowns"] else ""
    state = {"ACTIVE": "", "DISCONNECTED": " The supply is disconnected.", "CLOSED": " The connection is closed."}.get(c.status, "")
    return thing("WTR", "DUES", c.consumer_no, "Water bill", ("Water charges are due." if owed > 0 else "No water charges are due.") + state + comes + stops, place=c.address,
                 due=owed, due_on=due_on, holder=c.consumer_name, mobile=c.mobile_number)


def _trip(b: WaterBooking) -> Thing:
    slot = f"{when_text(b.slot_starts_at)} to {(b.slot_ends_at + IST):%H:%M}"
    text = {"TO_PAY": f"Pay to keep the slot of {slot}.", "BOOKED": f"Booked for {slot}.", "SENT": f"Booked for {slot}; a vehicle is chosen.", "ON_WAY": "The vehicle is on its way.",
            "CANCELLED": f"Cancelled: {b.cancel_reason}."}.get(b.status, f"Done on {_day(b.done_at)}.")
    return thing("WTR", "APPLICATION", b.booking_no, SERVICES[b.service][0], text, place=b.address, due=b.charge if b.status == "TO_PAY" else None,
                 finished_at=b.done_at if b.status in ("DONE", "COLLECTED") else b.created_at if b.status == "CANCELLED" else None, holder=b.name, mobile=b.mobile, owner=b.created_by)


def _wtr_case(a: WaterApplication) -> Thing:
    title = a.app_type.replace("_", " ").capitalize()
    if a.status == "COMPLETED":
        text = "Completed."
    elif a.status == "REJECTED":
        text = "Not approved."
    else:
        now = next((s for s in loads(a.steps_json, []) if s.get("status") == "CURRENT"), None)
        by = f", due by {_day(datetime.datetime.fromisoformat(now['dueAt']))}" if now and now.get("dueAt") else ""
        text = f"In progress: {now['label']}{by}." if now else "In progress."
    return thing("WTR", "APPLICATION", a.application_no, f"Water: {title.lower()}", text, place=a.address, holder=a.applicant_name, mobile=a.mobile_number,
                 owner=a.created_by, finished_at=a.completed_at if a.status != "IN_PROGRESS" else None)


def _wtr_complaint(c: WaterComplaint) -> Thing:
    text = f"Fixed on {_day(c.closed_at)}." if c.status == "CLOSED" else f"{'Work has started' if c.status == 'IN_PROGRESS' else 'Received'}; to be fixed by {_day(c.sla_due_at)}."
    return thing("WTR", "COMPLAINT", c.complaint_no, "Water complaint", text, place=c.address, holder=c.complainant_name, mobile=c.complainant_mobile,
                 owner=c.created_by, finished_at=c.closed_at)


async def _my_properties(db: AsyncSession, tenant: str, user: str) -> List[PtxProperty]:
    return list((await db.execute(select(PtxProperty).join(PtxCitizenLink, PtxCitizenLink.property_id == PtxProperty.id)
                                  .where(PtxCitizenLink.tenant_id == tenant, PtxCitizenLink.username == user, PtxProperty.status == "ACTIVE")
                                  .order_by(PtxProperty.upin))).scalars().unique().all())


async def _ptx_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    cases = (await db.execute(select(PtxApplication).where(PtxApplication.tenant_id == tenant, PtxApplication.created_by == user))).scalars().all()
    return [await _property(db, p) for p in await _my_properties(db, tenant, user)] + [_ptx_case(a) for a in cases]


async def _ptx_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    p = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == tenant, or_(PtxProperty.upin == number, PtxProperty.old_assessment_no == number)))
    if p:
        return await _property(db, p)
    a = await db.scalar(select(PtxApplication).where(PtxApplication.tenant_id == tenant, PtxApplication.application_no == number))
    return _ptx_case(a) if a else None


async def _wtr_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    from app.api.v1.water.property_link import _on_property, link_enabled
    found: Dict[str, WaterConnection] = {}
    if await link_enabled(db, tenant):
        for p in await _my_properties(db, tenant, user):
            for c in (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == tenant, WaterConnection.status != "CLOSED", _on_property(p)))).scalars():
                found[c.id] = c
    cases = (await db.execute(select(WaterApplication).where(WaterApplication.tenant_id == tenant, WaterApplication.created_by == user))).scalars().all()
    told = (await db.execute(select(WaterComplaint).where(WaterComplaint.tenant_id == tenant, WaterComplaint.created_by == user))).scalars().all()
    trips = (await db.execute(select(WaterBooking).where(WaterBooking.tenant_id == tenant, WaterBooking.created_by == user))).scalars().all()
    return [await _connection(db, c) for c in found.values()] + [_wtr_case(a) for a in cases] + [_wtr_complaint(c) for c in told] + [_trip(b) for b in trips]


async def _wtr_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    c = await db.scalar(select(WaterConnection).where(WaterConnection.tenant_id == tenant, WaterConnection.consumer_no == number))
    if c:
        return await _connection(db, c)
    a = await db.scalar(select(WaterApplication).where(WaterApplication.tenant_id == tenant, WaterApplication.application_no == number))
    if a:
        return _wtr_case(a)
    told = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == tenant, WaterComplaint.complaint_no == number))
    if told:
        return _wtr_complaint(told)
    trip = await db.scalar(select(WaterBooking).where(WaterBooking.tenant_id == tenant, WaterBooking.booking_no == number))
    return _trip(trip) if trip else None


# ------------------------------------------------------------------------------------------------
# Trade licences, building permissions and fire NOCs
# ------------------------------------------------------------------------------------------------

async def _licence(db: AsyncSession, e: TrlEstablishment) -> Thing:
    place = ", ".join(x for x in (e.door_no, e.road_name) if x)
    if e.status not in ("IN_FORCE", "NOT_RENEWED"):
        return thing("TRL", "LICENCE", e.licence_no, f"Trade licence: {e.name}", f"The licence is {e.status.replace('_', ' ').lower()}.", place=place, holder=e.owner_name, mobile=e.owner_mobile)
    q = await renewal_quote(db, e)
    if q["canRenew"]:
        late = f", with a {q['latePercent']}% late fee" if q["latePercent"] else ""
        text = f"{'In force to ' + _day(e.valid_to) if e.status == 'IN_FORCE' else 'Not renewed'}. Renew for {q['yearLabel']}{late}."
    else:
        text = f"In force to {_day(e.valid_to)}." if e.status == "IN_FORCE" else q["reason"]
    return thing("TRL", "LICENCE", e.licence_no, f"Trade licence: {e.name}", text, place=place, due=Decimal(str(q["total"])) if q["canRenew"] else None,
                 due_on=e.valid_to if q["canRenew"] else None, holder=e.owner_name, mobile=e.owner_mobile)


def _trl_case(a: TrlApplication) -> Thing:
    done = a.status in ("ISSUED", "REJECTED")
    text = {"PAYMENT_DUE": "Approved. Pay the fee and the licence is issued.", "RETURNED": "Sent back to you: read the officer's note and answer it.",
            "WITH_DESK": f"With the licensing officer{f', to be decided by {_day(a.due_on)}' if a.due_on else ''}.",
            "ISSUED": f"Approved{f'; licence {a.licence_no}' if a.licence_no else ''}.", "REJECTED": "Not approved."}.get(a.status, "Being processed.")
    return thing("TRL", "APPLICATION", a.application_no, f"Trade licence application: {a.trade_name}", text, due=a.fee if a.status == "PAYMENT_DUE" else None,
                 needs_you=a.status == "RETURNED", holder=a.applicant_name, mobile=a.applicant_mobile, owner=a.submitted_by, finished_at=a.updated_at if done else None)


async def _trl_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    own = (await db.execute(select(TrlEstablishment).join(TrlCitizenLink, TrlCitizenLink.establishment_id == TrlEstablishment.id)
                            .where(TrlCitizenLink.tenant_id == tenant, func.lower(TrlCitizenLink.username) == user.lower()))).scalars().unique().all()
    cases = (await db.execute(select(TrlApplication).where(TrlApplication.tenant_id == tenant, func.lower(TrlApplication.submitted_by) == user.lower()))).scalars().all()
    return [await _licence(db, e) for e in own if e.status != "CLOSED"] + [_trl_case(a) for a in cases]


async def _trl_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    e = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant, func.upper(TrlEstablishment.licence_no) == number))
    if e:
        return await _licence(db, e)
    a = await db.scalar(select(TrlApplication).where(TrlApplication.tenant_id == tenant, func.upper(TrlApplication.application_no) == number))
    return _trl_case(a) if a else None


def _bpm_case(a: BpmApplication) -> Thing:
    text = {"FEE_DUE": "Waiting for the fee.", "SCRUTINY": "The plan is being checked.", "INSPECTION": f"Site visit{f' on {_day(a.inspection_at)}' if a.inspection_at else ' to be fixed'}.",
            "APPROVED": f"Approved; permit {a.permit_no}.", "CONSTRUCTION": f"Permit {a.permit_no}: construction is under way.", "OC_ISSUED": "Occupancy certificate issued.",
            "REJECTED": "Not approved.", "REVOKED": "The permit has been revoked."}.get(a.status, "Being processed.")
    done = a.oc_issued_at if a.status == "OC_ISSUED" else a.approved_at if a.status in ("APPROVED", "CONSTRUCTION") else a.updated_at if a.status in ("REJECTED", "REVOKED") else None
    return thing("BPM", "APPLICATION", a.app_no, f"Building permission: {a.project_name}", text, place=a.address, due=Decimal(str(a.fee)).quantize(Decimal("0.01")) if a.status == "FEE_DUE" else None,
                 holder=a.applicant_name, mobile=a.applicant_mobile, owner=a.applicant_username, finished_at=done)


def _fnc_case(a: FncApplication) -> Thing:
    text = {"FEE_DUE": "Waiting for the fee.", "SCRUTINY": "The papers are being checked.", "INSPECTION": f"Fire inspection{f' on {_day(a.inspection_at)}' if a.inspection_at else ' to be fixed'}.",
            "ISSUED": f"Issued; certificate {a.certificate_no}{f', valid to {_day(a.valid_until)}' if a.valid_until else ''}.", "REJECTED": "Not approved."}.get(a.status, "Being processed.")
    if a.status == "INSPECTION" and a.deficiency_due_at:
        text = f"Safety measures are missing. Put them right by {_day(a.deficiency_due_at)}."
    return thing("FNC", "APPLICATION", a.app_no, f"Fire NOC: {a.building_name}", text, place=a.address, due=a.fee if a.status == "FEE_DUE" else None,
                 needs_you=a.status == "INSPECTION" and a.deficiency_due_at is not None, holder=a.applicant_name, mobile=a.applicant_mobile, owner=a.applicant_username,
                 finished_at=a.issued_at if a.status == "ISSUED" else a.updated_at if a.status == "REJECTED" else None)


async def _bpm_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    return [_bpm_case(a) for a in (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == tenant, BpmApplication.applicant_username == user))).scalars()]


async def _bpm_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant, or_(BpmApplication.app_no == number, BpmApplication.permit_no == number, BpmApplication.oc_no == number)))
    return _bpm_case(a) if a else None


async def _fnc_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    return [_fnc_case(a) for a in (await db.execute(select(FncApplication).where(FncApplication.tenant_id == tenant, FncApplication.applicant_username == user))).scalars()]


async def _fnc_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    a = await db.scalar(select(FncApplication).where(FncApplication.tenant_id == tenant, or_(FncApplication.app_no == number, FncApplication.certificate_no == number)))
    return _fnc_case(a) if a else None


# ------------------------------------------------------------------------------------------------
# This module's own: complaints and RTI
# ------------------------------------------------------------------------------------------------

async def _tickets(db: AsyncSession, tenant: str, *where: Any) -> List[Thing]:
    out = []
    for t, name in (await db.execute(select(GrvTicket, GrvCategory.name_en).outerjoin(GrvCategory, (GrvCategory.tenant_id == GrvTicket.tenant_id) & (GrvCategory.code == GrvTicket.category_code))
                                     .where(GrvTicket.tenant_id == tenant, *where))).all():
        if t.status in OPEN_STATES:
            state = {"OPEN": "Received", "ASSIGNED": "Given to the department", "IN_PROGRESS": "Work has started", "REOPENED": "Opened again"}[t.status]
            text = f"{state}; to be fixed by {_day(t.sla_due_at)}."
            if utcnow() > t.sla_due_at:
                text = f"Late: it was to be fixed by {_day(t.sla_due_at)}{', and is now with a senior officer' if t.escalation_level else ''}."
        else:
            text = {"RESOLVED": "Marked fixed. Tell us if it really is.", "CLOSED": f"Fixed on {_day(t.resolved_at)}." if t.resolved_at else "Closed.",
                    "MERGED": "Joined to another complaint about the same problem.", "REJECTED": "Not taken up."}[t.status]
        out.append(thing("GRV", "COMPLAINT", t.ticket_no, name or t.category_code, text, place=t.address, needs_you=t.status == "RESOLVED" and t.rating is None, holder=t.complainant_name,
                         mobile=t.mobile, owner=t.citizen_username, finished_at=(t.closed_at or t.updated_at) if t.status not in (*OPEN_STATES, "RESOLVED") else None))
    return out


def _rti(a: GrvRtiApplication) -> Thing:
    text = {"FEE_DUE": "Waiting for the application fee.", "WITH_PIO": f"With the Public Information Officer; a reply is due by {_day(a.due_at)}." if a.due_at else "With the Public Information Officer.",
            "COPY_FEE_DUE": "Waiting for the fee for copies.", "REPLIED": f"Answered on {_day(a.replied_at)}.",
            "TRANSFERRED": f"Sent to {a.transferred_to}, which holds the information."}.get(a.status, "Being processed.")
    owed = a.fee_amount if a.status == "FEE_DUE" else a.copy_fee if a.status == "COPY_FEE_DUE" else None
    done = a.status in ("REPLIED", "TRANSFERRED")
    return thing("GRV", "RTI", a.rti_no, f"RTI: {a.subject}", text, due=Decimal(str(owed)).quantize(Decimal("0.01")) if owed else None, holder=a.applicant_name, mobile=a.mobile, owner=a.citizen_username,
                 finished_at=(a.replied_at or a.updated_at) if done else None)


async def _grv_mine(db: AsyncSession, tenant: str, user: str) -> List[Thing]:
    asked = (await db.execute(select(GrvRtiApplication).where(GrvRtiApplication.tenant_id == tenant, GrvRtiApplication.citizen_username == user))).scalars().all()
    return await _tickets(db, tenant, GrvTicket.citizen_username == user) + [_rti(a) for a in asked]


# ------------------------------------------------------------------------------------------------
# User charges: accounts, fines, bookings, road permits and parking passes
# ------------------------------------------------------------------------------------------------

async def _uch_account(db: AsyncSession, u: UchUser) -> Thing:
    due = owed(await uch_balances(db, u.tenant_id, "USER", u.user_no))
    due_on = await db.scalar(select(func.max(UchBill.due_date)).where(UchBill.tenant_id == u.tenant_id, UchBill.user_id == u.id)) if due > 0 else None
    text = "Charges are due." if due > 0 else "Nothing is due."
    return thing("UCH", "DUES", u.user_no, "Street vending fee" if u.source == "VENDOR" else f"Waste charge: {u.name}", text, place=u.address, due=due, due_on=due_on, holder=u.name, mobile=u.mobile)


def _uch_case(x: Any, due: Decimal) -> Thing:
    if isinstance(x, UchFine):
        text = {"PAID": "The fine is paid.", "ADDED": "Added to your account's dues.", "REMOVED": "The fine was removed."}.get(x.state, f"Pay by {day_text(x.pay_by)}.")
        return thing("UCH", "DUES", x.fine_no, f"Fine: {x.offence}", text, place=x.place, due=due if x.state == "DUE" else None, due_on=x.pay_by if x.state == "DUE" else None, holder=x.name, mobile=x.mobile,
                     finished_at=x.issued_at if x.state != "DUE" else None)
    if isinstance(x, UchParkPass):
        text = {"ASKED": "The city is checking your papers.", "TO_PAY": "Agreed. Pay and the pass starts.", "ACTIVE": f"In force to {day_text(x.valid_to)}.", "REFUSED": "Not given.", "CANCELLED": "Cancelled."}.get(x.state, "Being processed.")
        return thing("UCH", "APPLICATION", x.pass_no, f"Parking pass: {x.vehicle_no}", text, due=due if x.state == "TO_PAY" else None, holder=x.holder, mobile=x.mobile, owner=x.username,
                     finished_at=x.created_at if x.state not in ("ASKED", "TO_PAY") else None)
    booking = isinstance(x, UchBooking)
    text = {"ASKED": f"To be decided by {day_text(x.decide_by)}.", "CONFIRMED": "Confirmed. Pay to keep the date.", "AGREED": "Agreed. Pay and the permit is issued.", "BOOKED": f"Booked for {moment_text(x.starts_at)}.",
            "PERMITTED": f"Permitted for {moment_text(x.starts_at)}.", "REFUSED": "Not agreed to.", "CANCELLED": "Cancelled.", "LAPSED": "Lapsed: it was not paid in time.", "CLOSED": "Finished."}.get(x.state, "Being processed.")
    waits = x.state in ("CONFIRMED", "AGREED") or (x.state == "CLOSED" and due > 0)
    return thing("UCH", "APPLICATION", x.booking_no if booking else x.event_no, f"{'Booking' if booking else 'Road permit'}: {x.title}", text, place=None if booking else x.place, due=due if waits else None, holder=x.organiser,
                 mobile=x.mobile, owner=x.username, finished_at=(x.decided_at or x.created_at) if x.state not in ("ASKED", "CONFIRMED", "AGREED") and not waits else None)


UCH_KINDS = ((UchFine, "FINE", UchFine.fine_no), (UchBooking, "BOOKING", UchBooking.booking_no), (UchRoadEvent, "EVENT", UchRoadEvent.event_no), (UchParkPass, "PASS", UchParkPass.pass_no))


async def _uch_mine(db: AsyncSession, tenant: str, username: str) -> List[Thing]:
    users = await users_of(db, tenant, username)
    out = [await _uch_account(db, u) for u in users]
    for table, kind, column in UCH_KINDS:
        own = UchFine.user_id.in_([u.id for u in users] or [""]) if table is UchFine else func.lower(table.username) == username.lower()
        rows = (await db.execute(select(table).where(table.tenant_id == tenant, own))).scalars().all()
        due = await owed_by(db, tenant, kind, [getattr(r, column.key) for r in rows])
        out += [_uch_case(r, due.get(getattr(r, column.key), Decimal("0"))) for r in rows]
    return out


async def _uch_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    u = await db.scalar(select(UchUser).where(UchUser.tenant_id == tenant, UchUser.user_no == number))
    if u is not None:
        return await _uch_account(db, u)
    for table, kind, column in UCH_KINDS:
        row = await db.scalar(select(table).where(table.tenant_id == tenant, column == number))
        if row is not None:
            return _uch_case(row, owed(await uch_balances(db, tenant, kind, number)))
    return None


def _tpl_case(c: TplCase, due: Decimal) -> Thing:
    flow = TPL_FLOWS[c.kind]
    kind = "NOTICE" if flow.group == "ENFORCE" else "APPLICATION"
    text = flow.state_text(c.state)[0] + (f", valid until {_day(c.valid_until)}" if c.valid_until and not due else "")
    return thing("TPL", kind, c.case_no, flow.label, f"{text}.", place=c.address or c.title, due=due, due_on=c.due_on if c.waits_for == "PERSON" else None, needs_you=c.waits_for == "PERSON" and c.closed_on is None, finished_at=c.closed_on, holder=c.person or c.firm,
                 mobile=c.mobile, owner=c.username)


async def _tpl_mine(db: AsyncSession, tenant: str, username: str) -> List[Thing]:
    rows = (await db.execute(select(TplCase).where(TplCase.tenant_id == tenant, func.lower(TplCase.username) == username.lower()).order_by(TplCase.created_at.desc()))).scalars().all()
    due = await tpl_owed(db, tenant, "CASE", [c.case_no for c in rows])
    return [_tpl_case(c, due.get(c.case_no, Decimal("0"))) for c in rows]


async def _tpl_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    c = await db.scalar(select(TplCase).where(TplCase.tenant_id == tenant, or_(TplCase.case_no == number, TplCase.document_no == number)))
    return _tpl_case(c, (await tpl_owed(db, tenant, "CASE", [c.case_no])).get(c.case_no, Decimal("0"))) if c else None


async def _grv_find(db: AsyncSession, tenant: str, number: str) -> Optional[Thing]:
    t = await _tickets(db, tenant, GrvTicket.ticket_no == number)
    if t:
        return t[0]
    a = await db.scalar(select(GrvRtiApplication).where(GrvRtiApplication.tenant_id == tenant, GrvRtiApplication.rti_no == number))
    return _rti(a) if a else None


Mine = Callable[[AsyncSession, str, str], Awaitable[List[Thing]]]
Find = Callable[[AsyncSession, str, str], Awaitable[Optional[Thing]]]
READERS: Dict[str, "tuple[Mine, Find]"] = {
    "GRV": (_grv_mine, _grv_find), "PTX": (_ptx_mine, _ptx_find), "WTR": (_wtr_mine, _wtr_find),
    "TRL": (_trl_mine, _trl_find), "BPM": (_bpm_mine, _bpm_find), "FNC": (_fnc_mine, _fnc_find),
    "UCH": (_uch_mine, _uch_find), "TPL": (_tpl_mine, _tpl_find),
}


# ------------------------------------------------------------------------------------------------
# The two ways to ask
# ------------------------------------------------------------------------------------------------

async def my_things(db: AsyncSession, tenant: str, username: str) -> List[Thing]:
    """Everything a citizen has with the city: what needs them first (late before due), then what is moving, then what is finished."""
    out: List[Thing] = []
    for mine, _ in READERS.values():
        out += await mine(db, tenant, username)
    out.sort(key=lambda x: (x["finished"], not x["needsYou"], not x["overdue"], str(x["dueOn"] or "9999"), x["title"], x["number"]))
    return out


async def find_thing(db: AsyncSession, ctx: GrvContext, number: str, mobile: Optional[str], channel: str) -> Optional[Thing]:
    """One thing by its number. A citizen gets it when it is theirs or they give the mobile registered with it; otherwise the answer
    is the same as for a number that does not exist. Leaves a trace; the caller commits."""
    number = " ".join(number.split()).upper()
    found = None
    for _, find in READERS.values():
        found = await find(db, ctx.tenant_id, number)
        if found:
            break
    if not ctx.can("status.find"):
        own = found is not None and (found["_owner"] == ctx.username.lower() or any(x["number"] == found["number"] for x in await my_things(db, ctx.tenant_id, ctx.username)))
        if not own:  # guessing at other people's numbers is limited; their own always opens
            hour_ago = utcnow() - datetime.timedelta(hours=1)
            wrong = await db.scalar(select(func.count()).select_from(GrvStatusQuery).where(
                GrvStatusQuery.tenant_id == ctx.tenant_id, GrvStatusQuery.asked_by == ctx.username, GrvStatusQuery.found.is_(False), GrvStatusQuery.at >= hour_ago)) or 0
            if wrong >= WRONG_TRIES_PER_HOUR:
                raise bad_request("Too many numbers that did not match. Try again in an hour, or ask at the Citizen Service Desk.")
            if not (found and found["_mobile"] and found["_mobile"] == _digits(mobile)):
                found = None
    db.add(GrvStatusQuery(tenant_id=ctx.tenant_id, number=number[:60], module_code=found["moduleCode"] if found else None, found=found is not None,
                          channel=channel, asked_by=ctx.username, at=utcnow()))
    return found


@router.get("/mine")
async def mine(search: Optional[str] = Query(None), state: Optional[str] = Query(None, pattern="^(open|finished)$"), skip: int = Query(0, ge=0),
               limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("citizen.self")
    rows = await my_things(db, ctx.tenant_id, ctx.username)
    totals = {"open": sum(not x["finished"] for x in rows), "finished": sum(x["finished"] for x in rows), "needsYou": sum(x["needsYou"] for x in rows),
              "amountDue": sum((x["amountDue"] for x in rows if x["amountDue"]), Decimal("0"))}
    if state:
        rows = [x for x in rows if x["finished"] == (state == "finished")]
    text = (search or "").strip().lower()
    if text:
        rows = [x for x in rows if text in f"{x['number']} {x['title']} {x['place'] or ''}".lower()]
    return {**page([_public(x) for x in rows[skip:skip + limit]], len(rows), skip, limit), "totals": totals}


@router.post("/find")
async def find(payload: StatusFind, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Answers one "where does it stand" question. Staff also see whose it is, so they can check who is asking."""
    staff = ctx.can("status.find")
    if not staff:
        ctx.require("citizen.self")
    found = await find_thing(db, ctx, payload.number, payload.mobile, payload.channel if staff else "PORTAL")
    await db.commit()
    if found is None:
        raise not_found("No record has that number. Check it against the bill, receipt or letter." if staff else
                        "We could not find that number with this mobile. Check both against your bill or receipt; the mobile must be the one registered with it.")
    out = _public(found)
    if staff:
        out.update({"holder": short_name(found["_holder"]), "mobileMasked": mask_mobile(found["_mobile"]) or None})
    return out
