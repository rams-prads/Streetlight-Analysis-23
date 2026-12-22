"""
Right to Information (GRV-G20..G25), under the RTI Act 2005.

- G20 intake and fee: online (fee paid through the stand-in payment gateway) or at a counter (cash, draft, postal order or
  court-fee stamp recorded by staff). People below the poverty line pay nothing (Section 7(5)). The clock starts when the fee
  is paid or waived.
- G21 routing: to the RTI unit whose subjects match the words, else the RTI cell; the unit's PIO answers. Applications taken
  by an assistant PIO get 5 more days (Section 5(2)); the cell or the PIO can send one to another unit, or to another public
  authority within 5 days (Section 6(3)).
- G22 reply: granted, partly or refused (with the Section 8/9 grounds), with documents; a copy fee pauses the clock until it is
  paid (Section 7(3)). No reply in time is a deemed refusal (Section 7(2)).
- G23 first appeal within 30 days to the unit's appellate authority, decided in 30 days (45 with reasons), with a hearing.
- G24 second appeal within 90 days to the State Information Commission, recorded through a stand-in until the Commission's
  system is linked; the RTI cell records the Commission's updates by hand.
- G25 the Section 4(1)(b) proactive disclosure register, each item reviewed at least once a year.
- G26 the RTI dashboard.
Every fee, time limit and refusal ground is a setting; every PIO, assistant PIO and appellate authority is data.
"""
import datetime
import secrets
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import (
    GrvRtiAppeal, GrvRtiApplication, GrvRtiDisclosure, GrvRtiEvent, GrvRtiPortalRef, GrvRtiUnit, utcnow,
)
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import (
    RtiActionIn, RtiAppealActionIn, RtiAppealIn, RtiCreate, RtiDisclosureUpdate, RtiPayIn, RtiUnitUpdate,
)
from .common import (
    ADMIN, GrvContext, bad_request, conflict, dumps, get_setting, grv_context, loads, mask_mobile, next_number, not_found,
    notify, page, people, short_name,
)

router = APIRouter(prefix="/rti")

from . import rti_inputs as inputs, rti_penalties as penalties, rti_returns as returns, rti_third_party as third_party  # noqa: E402  (they use the helpers below)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
OPEN = ("FEE_DUE", "WITH_PIO", "COPY_FEE_DUE")
DONE = ("REPLIED", "TRANSFERRED")
APPEAL_OPEN = ("FILED", "HEARING", "WITH_SIC")
DECISION_TEXT = {"GRANTED": "Information given", "PARTLY": "Information given in part", "REFUSED": "Information refused"}
CHANNEL_TEXT = {"PORTAL": "online", "WALK_IN": "at the counter", "POST": "by post", "EMAIL": "by e-mail",
                "STATE_PORTAL": "from the state RTI portal"}
APPEAL_TEXT = {"ALLOWED": "Appeal allowed", "PARTLY": "Appeal allowed in part", "DISMISSED": "Appeal dismissed"}


# ------------------------------------------------------------------------------------------------
# Who sees what
# ------------------------------------------------------------------------------------------------

def rti_filter(ctx: GrvContext):
    """SQL condition limiting applications to the ones this person may see."""
    A = GrvRtiApplication
    if ctx.can("rti.view_all"):
        return true()
    conds = [A.citizen_username == ctx.username, A.created_by == ctx.username, A.pio_username == ctx.username]
    units = ctx.pio_of | ctx.apio_of | ctx.appellate_of
    if units:
        conds.append(A.unit_code.in_(sorted(units)))
    return or_(*conds)


def may_see(ctx: GrvContext, a: GrvRtiApplication) -> bool:
    if ctx.can("rti.view_all"):
        return True
    return (ctx.username in (a.citizen_username, a.created_by, a.pio_username)
            or (a.unit_code or "") in (ctx.pio_of | ctx.apio_of | ctx.appellate_of))


def is_owner(ctx: GrvContext, a: GrvRtiApplication) -> bool:
    return bool(a.citizen_username) and a.citizen_username == ctx.username


def is_pio(ctx: GrvContext, a: GrvRtiApplication) -> bool:
    return bool(ctx.roles & ADMIN) or a.pio_username == ctx.username or (a.unit_code or "") in ctx.pio_of


def may_route(ctx: GrvContext, a: GrvRtiApplication) -> bool:
    return ctx.can("rti.route") and (ctx.can("rti.view_all") or is_pio(ctx, a))


def is_authority(ctx: GrvContext, ap: GrvRtiAppeal, a: GrvRtiApplication) -> bool:
    return bool(ctx.roles & ADMIN) or ap.authority_username == ctx.username or (a.unit_code or "") in ctx.appellate_of


# ------------------------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------------------------

async def units_by_code(db: AsyncSession, tenant_id: str) -> Dict[str, GrvRtiUnit]:
    rows = (await db.execute(select(GrvRtiUnit).where(GrvRtiUnit.tenant_id == tenant_id)
                             .order_by(GrvRtiUnit.sort_order, GrvRtiUnit.code))).scalars().all()
    return {u.code: u for u in rows}


def route_unit(text: str, units: Dict[str, GrvRtiUnit]) -> Optional[GrvRtiUnit]:
    """The active unit whose words appear most in the application; None if none match."""
    low = f" {text.lower()} "
    best, best_score = None, 0
    for u in units.values():
        if not u.is_active:
            continue
        score = sum(1 for w in loads(u.keywords_json, []) if w and w.lower() in low)
        if score > best_score:
            best, best_score = u, score
    return best


def fallback_unit(units: Dict[str, GrvRtiUnit]) -> Optional[GrvRtiUnit]:
    if "GENERAL" in units and units["GENERAL"].is_active:
        return units["GENERAL"]
    return next((u for u in units.values() if u.is_active), None)


def add_event(db: AsyncSession, ctx_or_actor, a: GrvRtiApplication, action: str, remark: Optional[str] = None, *,
              appeal: Optional[GrvRtiAppeal] = None, data: Any = None, internal: bool = False) -> None:
    if isinstance(ctx_or_actor, GrvContext):
        actor, ip = ctx_or_actor.username, ctx_or_actor.ip
    else:
        actor, ip = str(ctx_or_actor), None
    db.add(GrvRtiEvent(tenant_id=a.tenant_id, application_id=a.id, appeal_id=appeal.id if appeal else None, action=action,
                       remark=remark, data_json=dumps(data) if data is not None else None, internal=internal, actor=actor,
                       ip_address=ip))


async def tell_applicant(db: AsyncSession, a: GrvRtiApplication, template: str, en: str, te: str) -> None:
    await notify(db, a.tenant_id, recipient=a.mobile, template=template, ticket_no=a.rti_no, channel="SMS",
                 message_en=f"RTI {a.rti_no}: {en}", message_te=f"RTI {a.rti_no}: {te}")


async def tell_staff(db: AsyncSession, a: GrvRtiApplication, username: Optional[str], template: str, en: str,
                     dedupe_key: Optional[str] = None) -> None:
    if username:
        await notify(db, a.tenant_id, recipient=username, template=template, ticket_no=a.rti_no, channel="IN_APP",
                     message_en=f"RTI {a.rti_no}: {en}", dedupe_key=dedupe_key)


def ist_date(utc_naive: Optional[datetime.datetime]) -> str:
    if not utc_naive:
        return ""
    return utc_naive.replace(tzinfo=datetime.timezone.utc).astimezone(IST).strftime("%d %b %Y")


def parse_ist(text: str) -> datetime.datetime:
    """An ISO date-time from a screen (India time unless it says otherwise) as naive UTC."""
    try:
        value = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise bad_request("Give the hearing date and time, for example 2026-12-20T11:00.")
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value.astimezone(datetime.timezone.utc).replace(tzinfo=None)


def day_received(day: Optional[datetime.date]) -> datetime.datetime:
    """The moment to count from for something that reached the office on a day that may be past; now if it came today."""
    today = datetime.datetime.now(IST).date()
    if day is None or day == today:
        return utcnow()
    if day > today:
        raise bad_request("The day it was received cannot be in the future.")
    if (today - day).days > 60:
        raise bad_request("The day it was received is more than 60 days ago. Check the date.")
    return datetime.datetime.combine(day, datetime.time(17, 30), IST).astimezone(datetime.timezone.utc).replace(tzinfo=None)


def receipt_no(prefix: str) -> str:
    return f"{prefix}-{utcnow():%y%m%d}-{secrets.token_hex(3).upper()}"


async def start_clock(db: AsyncSession, a: GrvRtiApplication, at: Optional[datetime.datetime] = None) -> None:
    """The fee is paid or waived: the PIO's time limit starts now, or from the day it reached the office with its fee."""
    time = await get_setting(db, a.tenant_id, "rti.time")
    now = at or utcnow()
    a.received_at = now
    if a.life_liberty:
        a.due_at = now + datetime.timedelta(hours=float(time["lifeLibertyHours"]))
    else:
        days = int(time["replyDays"]) + (int(time["apioExtraDays"]) if a.received_by_apio else 0)
        a.due_at = now + datetime.timedelta(days=days)
    a.status = "WITH_PIO"


async def load_application(db: AsyncSession, ctx: GrvContext, rti_no: str, for_update: bool = False) -> GrvRtiApplication:
    q = select(GrvRtiApplication).where(GrvRtiApplication.tenant_id == ctx.tenant_id, GrvRtiApplication.rti_no == rti_no.strip().upper())
    if for_update:
        q = q.with_for_update()
    a = await db.scalar(q)
    if a is None or not may_see(ctx, a):
        raise not_found(f"RTI application {rti_no} was not found, or is not one you can see.")
    return a


def is_late(a: GrvRtiApplication, now: Optional[datetime.datetime] = None) -> bool:
    return a.status == "WITH_PIO" and a.due_at is not None and (now or utcnow()) > a.due_at


def application_dict(a: GrvRtiApplication, *, units: Dict[str, GrvRtiUnit], names: Dict[str, str], public: bool,
                     appeals: Optional[List[GrvRtiAppeal]] = None, portal_no: Optional[str] = None) -> Dict:
    now = utcnow()
    unit = units.get(a.unit_code or "")
    open_appeal = next((ap for ap in sorted(appeals or [], key=lambda x: x.level, reverse=True) if ap.status in APPEAL_OPEN), None)
    data = {
        "id": a.id, "rtiNo": a.rti_no, "channel": a.channel, "applicantName": a.applicant_name, "subject": a.subject,
        "information": a.information, "lifeLiberty": a.life_liberty, "isBpl": a.is_bpl, "status": a.status,
        "unitCode": a.unit_code, "unitEn": unit.name_en if unit else None, "unitTe": unit.name_te if unit else None,
        "pioName": short_name(names.get(a.pio_username or "")),
        "appellateName": short_name(names.get(unit.appellate_username or "")) if unit else None,
        "feeAmount": a.fee_amount, "feeStatus": a.fee_status, "feeMode": a.fee_mode, "feeReference": a.fee_reference,
        "feePaidAt": a.fee_paid_at, "copyPages": a.copy_pages, "copyFee": a.copy_fee, "copyFeeStatus": a.copy_fee_status,
        "copyFeeReference": a.copy_fee_reference, "receivedAt": a.received_at, "dueAt": a.due_at, "late": is_late(a, now),
        "daysLeft": round((a.due_at - now).total_seconds() / 86400, 1) if a.due_at and a.status == "WITH_PIO" else None,
        "deemedRefusal": a.deemed_refusal, "transferredTo": a.transferred_to, "decision": a.decision, "replyText": a.reply_text,
        "refusalGrounds": loads(a.refusal_grounds_json, []), "documents": loads(a.documents_json, []), "repliedAt": a.replied_at,
        "repliedInTime": a.replied_in_time, "createdAt": a.created_at,
        "appealLevel": max((ap.level for ap in appeals or []), default=0),
        "openAppealNo": open_appeal.appeal_no if open_appeal else None, "portalRegistrationNo": portal_no,
    }
    if not public:
        data.update({
            "address": a.address, "mobileMasked": mask_mobile(a.mobile), "email": a.email, "bplCardNo": a.bpl_card_no,
            "bplProofRef": a.bpl_proof_ref, "pioUsername": a.pio_username, "receivedByApio": a.received_by_apio,
            "citizenUsername": a.citizen_username, "createdBy": a.created_by, "createdByName": short_name(names.get(a.created_by)),
            "repliedByName": short_name(names.get(a.replied_by or "")),
        })
    else:
        data.update({"address": a.address, "mobileMasked": mask_mobile(a.mobile), "email": a.email})
    return data


def appeal_dict(ap: GrvRtiAppeal, a: GrvRtiApplication, names: Dict[str, str], public: bool) -> Dict:
    now = utcnow()
    data = {
        "id": ap.id, "appealNo": ap.appeal_no, "rtiNo": a.rti_no, "subject": a.subject, "applicantName": a.applicant_name,
        "level": ap.level, "grounds": ap.grounds, "delayReason": ap.delay_reason, "status": ap.status, "filedAt": ap.filed_at,
        "dueAt": ap.due_at, "extended": ap.extended, "late": ap.status in ("FILED", "HEARING") and bool(ap.due_at) and now > ap.due_at,
        "hearingAt": ap.hearing_at, "decision": ap.decision, "orderText": ap.order_text, "orderRef": ap.order_ref,
        "decidedAt": ap.decided_at, "authorityName": short_name(names.get(ap.authority_username or "")),
        "sicReference": ap.sic_reference, "sicStatus": ap.sic_status, "unitCode": a.unit_code,
    }
    if not public:
        data.update({"authorityUsername": ap.authority_username, "decidedByName": short_name(names.get(ap.decided_by or "")),
                     "filedByName": short_name(names.get(ap.filed_by)) or ap.filed_by})
    return data


async def describe(db: AsyncSession, tenant_id: str, apps: List[GrvRtiApplication], public: bool) -> List[Dict]:
    units = await units_by_code(db, tenant_id)
    ids = [a.id for a in apps]
    appeals: Dict[str, List[GrvRtiAppeal]] = defaultdict(list)
    if ids:
        for ap in (await db.execute(select(GrvRtiAppeal).where(GrvRtiAppeal.application_id.in_(ids)))).scalars().all():
            appeals[ap.application_id].append(ap)
    portal = {r.application_id: r.registration_no for r in (await db.execute(select(GrvRtiPortalRef).where(
        GrvRtiPortalRef.application_id.in_([a.id for a in apps if a.channel == "STATE_PORTAL"] or ["-"])))).scalars().all()}
    names = await people(db, [x for a in apps for x in (a.pio_username, a.created_by, a.replied_by)]
                         + [u.appellate_username for u in units.values()])
    return [application_dict(a, units=units, names=names, public=public, appeals=appeals.get(a.id),
                             portal_no=portal.get(a.id)) for a in apps]


# ------------------------------------------------------------------------------------------------
# What the screens need
# ------------------------------------------------------------------------------------------------

def unit_dict(u: GrvRtiUnit, names: Dict[str, str], with_people: bool) -> Dict:
    data = {"code": u.code, "nameEn": u.name_en, "nameTe": u.name_te, "subjectsEn": u.subjects_en, "isActive": u.is_active,
            "pioName": short_name(names.get(u.pio_username or "")),
            "appellateName": short_name(names.get(u.appellate_username or ""))}
    if with_people:
        def person(x: Optional[str]):
            return {"username": x, "name": short_name(names.get(x)) or x} if x else None
        data.update({"pio": person(u.pio_username), "apio": [person(x) for x in loads(u.apio_usernames_json, [])],
                     "appellate": person(u.appellate_username), "keywords": loads(u.keywords_json, [])})
    return data


@router.get("/setup")
async def rti_setup(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """RTI units with their officers, fees, time limits, refusal grounds and the Commission, for the screens."""
    units = await units_by_code(db, ctx.tenant_id)
    names = await people(db, [x for u in units.values() for x in (u.pio_username, u.appellate_username, *loads(u.apio_usernames_json, []))])
    staff = not ctx.is_citizen_only
    return {
        "units": [unit_dict(u, names, staff) for u in units.values()],
        "fees": await get_setting(db, ctx.tenant_id, "rti.fees"),
        "time": await get_setting(db, ctx.tenant_id, "rti.time"),
        "refusalGrounds": await get_setting(db, ctx.tenant_id, "rti.refusalGrounds"),
        "secondAppeal": await get_setting(db, ctx.tenant_id, "rti.secondAppeal"),
        "pioOf": sorted(ctx.pio_of), "apioOf": sorted(ctx.apio_of), "appellateOf": sorted(ctx.appellate_of),
    }


@router.patch("/units/{code}")
async def update_unit(code: str, payload: RtiUnitUpdate, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Who is the PIO, the assistant PIOs and the appellate authority for a unit (kept by the RTI cell)."""
    ctx.require("rti.units_manage")
    u = await db.scalar(select(GrvRtiUnit).where(GrvRtiUnit.tenant_id == ctx.tenant_id, GrvRtiUnit.code == code.upper()))
    if u is None:
        raise not_found(f"RTI unit {code} was not found.")
    wanted = [x for x in [payload.pio_username, payload.appellate_username, *(payload.apio_usernames or [])] if x]
    if wanted:
        found = set((await db.execute(select(User.username).where(User.username.in_(wanted)))).scalars().all())
        missing = [x for x in wanted if x not in found]
        if missing:
            raise bad_request(f"No account for {', '.join(missing)}.")
    fields = payload.model_dump(exclude_unset=True)
    if "pio_username" in fields:
        u.pio_username = payload.pio_username or None
    if "appellate_username" in fields:
        u.appellate_username = payload.appellate_username or None
    if u.pio_username and u.pio_username == u.appellate_username:
        raise bad_request("The appellate authority must be a different, more senior officer than the PIO.")
    if payload.apio_usernames is not None:
        u.apio_usernames_json = dumps(sorted(set(payload.apio_usernames)))
    if payload.keywords is not None:
        u.keywords_json = dumps([k.strip().lower() for k in payload.keywords if k.strip()])
    if "subjects_en" in fields:
        u.subjects_en = payload.subjects_en
    if payload.is_active is not None:
        u.is_active = payload.is_active
    await db.commit()
    names = await people(db, [u.pio_username, u.appellate_username, *loads(u.apio_usernames_json, [])])
    return unit_dict(u, names, True)


# ------------------------------------------------------------------------------------------------
# G20 intake and fee
# ------------------------------------------------------------------------------------------------

@router.post("/applications", status_code=201)
async def create_application(payload: RtiCreate, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rti.apply")
    citizen = ctx.is_citizen_only
    fees = await get_setting(db, ctx.tenant_id, "rti.fees")
    units = await units_by_code(db, ctx.tenant_id)
    if citizen and payload.fee_mode:
        raise bad_request("Pay the fee online after sending the application.")
    from_portal = payload.channel == "STATE_PORTAL" and not citizen
    portal_no = (payload.portal_registration_no or "").strip().upper()
    received = utcnow() if citizen else day_received(payload.received_on)
    if from_portal:
        if len(portal_no) < 3:
            raise bad_request("Enter the state RTI portal's registration number.")
        if await db.scalar(select(GrvRtiPortalRef.id).where(GrvRtiPortalRef.tenant_id == ctx.tenant_id, GrvRtiPortalRef.registration_no == portal_no)):
            raise conflict(f"{portal_no} is already registered here.")
        if not payload.is_bpl and payload.fee_mode != "ONLINE":
            raise bad_request("The state portal takes the fee online: record it as paid online, or give the BPL card.")
        payload.fee_reference = payload.fee_reference or (portal_no if payload.fee_mode else None)
    elif not citizen and payload.fee_mode == "ONLINE":
        raise bad_request("Only the applicant, or the state portal, pays online. Choose how the fee was taken here.")
    if payload.fee_mode:
        ctx.require("rti.fee_record")
        if payload.fee_mode != "CASH" and not payload.fee_reference:
            raise bad_request("Enter the draft, postal order or stamp number.")
    if payload.is_bpl and not (payload.bpl_card_no or payload.bpl_proof_ref):
        raise bad_request("Give the BPL (white ration) card number, or add a copy of it, to apply without a fee.")
    if not citizen and not (payload.mobile or payload.email) and payload.channel in ("WALK_IN",):
        raise bad_request("Enter the applicant's mobile number or e-mail, so they hear how it goes.")
    auto = False
    if payload.unit_code:
        unit = units.get(payload.unit_code.upper())
        if unit is None or not unit.is_active:
            raise bad_request(f"RTI unit {payload.unit_code} was not found.")
    else:
        unit = route_unit(f"{payload.subject} {payload.information}", units)
        auto = unit is not None
        unit = unit or fallback_unit(units)
    if unit is None:
        raise conflict("No RTI unit is set up yet. Ask the RTI cell to name the Public Information Officers.")
    no = f"{ctx.tenant_id}-RTI-{await next_number(db, ctx.tenant_id, 'rti'):07d}"
    a = GrvRtiApplication(
        tenant_id=ctx.tenant_id, rti_no=no, channel="PORTAL" if citizen else payload.channel,
        citizen_username=ctx.username if citizen else None, applicant_name=payload.applicant_name, address=payload.address.strip(),
        mobile=payload.mobile, email=(payload.email or "").strip() or None, is_bpl=payload.is_bpl, bpl_card_no=payload.bpl_card_no,
        bpl_proof_ref=payload.bpl_proof_ref, subject=payload.subject, information=payload.information,
        life_liberty=payload.life_liberty, received_by_apio=bool(ctx.apio_of) and not citizen and payload.channel == "WALK_IN",
        unit_code=unit.code, pio_username=unit.pio_username, fee_amount=0 if (payload.is_bpl and fees.get("bplExempt")) else float(fees["application"]),
        fee_status="DUE", status="FEE_DUE", documents_json="[]", created_by=ctx.username,
    )
    db.add(a)
    await db.flush()
    if from_portal:
        db.add(GrvRtiPortalRef(tenant_id=ctx.tenant_id, application_id=a.id, registration_no=portal_no, recorded_by=ctx.username))
    earlier = f" on {ist_date(received)}" if ist_date(received) != ist_date(utcnow()) else ""
    add_event(db, ctx, a, "RECEIVED", "Received " + CHANNEL_TEXT.get(a.channel, a.channel.lower()) + (f", number {portal_no}" if from_portal else "") + earlier,
              data={"channel": a.channel, "lifeLiberty": a.life_liberty})
    if a.fee_amount == 0:
        a.fee_status = "EXEMPT"
        await start_clock(db, a, received)
        add_event(db, ctx, a, "FEE_EXEMPT", "No fee: the applicant is below the poverty line (Section 7(5))")
    elif payload.fee_mode:
        a.fee_status, a.fee_mode, a.fee_paid_at = "PAID", payload.fee_mode, received
        a.fee_reference = payload.fee_reference or receipt_no("RCPT")
        await start_clock(db, a, received)
        add_event(db, ctx, a, "FEE_PAID", f"Fee of Rs {a.fee_amount:g} taken ({a.fee_mode.replace('_', ' ').lower()}, {a.fee_reference})")
    add_event(db, ctx, a, "ROUTED", f"Sent to {unit.name_en}" + (" (matched from its words)" if auto else ""),
              data={"unit": unit.code, "auto": auto})
    if a.status == "WITH_PIO":
        due = f"by {ist_date(a.due_at)}" + (" (life or liberty: 48 hours)" if a.life_liberty else "")
        await tell_applicant(db, a, "RTI_RECEIVED", f"received. The reply is due {due}.", f"అందింది. సమాధానం {ist_date(a.due_at)} లోగా.")
        await tell_staff(db, a, a.pio_username, "RTI_NEW", f"new application, reply due {due}: {a.subject}")
    else:
        await tell_applicant(db, a, "RTI_FEE_DUE", f"saved. Pay the fee of Rs {a.fee_amount:g} to send it to the PIO.",
                             f"నమోదైంది. రూ. {a.fee_amount:g} రుసుము చెల్లించండి.")
    await db.commit()
    return (await describe(db, ctx.tenant_id, [a], public=citizen))[0]


@router.post("/applications/{rti_no}/pay")
async def pay_fee(rti_no: str, payload: RtiPayIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The application fee, or the fee for copies. Online payments go through the stand-in gateway, which always succeeds."""
    a = await load_application(db, ctx, rti_no, for_update=True)
    owner = is_owner(ctx, a)
    if payload.mode == "ONLINE":
        if not owner and not ctx.can("rti.fee_record"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the applicant can pay online.")
    else:
        ctx.require("rti.fee_record")
        if payload.mode != "CASH" and not payload.reference:
            raise bad_request("Enter the draft, postal order or stamp number.")
    reference = payload.reference if payload.mode != "ONLINE" else f"SIM-PG-{secrets.token_hex(4).upper()}"
    reference = reference or receipt_no("RCPT")
    now = utcnow()
    if payload.kind == "APPLICATION":
        if a.status != "FEE_DUE":
            raise conflict("The application fee is already settled.")
        a.fee_status, a.fee_mode, a.fee_reference, a.fee_paid_at = "PAID", payload.mode, reference, now
        await start_clock(db, a)
        add_event(db, ctx, a, "FEE_PAID", f"Fee of Rs {a.fee_amount:g} paid ({payload.mode.replace('_', ' ').lower()}, {reference})")
        await tell_applicant(db, a, "RTI_RECEIVED", f"fee received. The reply is due by {ist_date(a.due_at)}.",
                             f"రుసుము అందింది. సమాధానం {ist_date(a.due_at)} లోగా.")
        await tell_staff(db, a, a.pio_username, "RTI_NEW", f"new application, reply due by {ist_date(a.due_at)}: {a.subject}")
    else:
        if a.status != "COPY_FEE_DUE":
            raise conflict("No fee for copies is waiting on this application.")
        paused = now - (a.copy_fee_asked_at or now)
        a.copy_fee_status, a.copy_fee_reference, a.copy_fee_paid_at = "PAID", reference, now
        a.due_at = (a.due_at or now) + paused  # the time spent waiting for the fee does not count, Section 7(3)
        a.status = "WITH_PIO"
        add_event(db, ctx, a, "COPY_FEE_PAID", f"Fee of Rs {a.copy_fee:g} for {a.copy_pages} pages paid ({reference}). "
                  f"Reply now due by {ist_date(a.due_at)}.")
        await tell_staff(db, a, a.pio_username, "RTI_COPY_FEE_PAID", f"fee for copies paid; reply due by {ist_date(a.due_at)}")
    await db.commit()
    return (await describe(db, ctx.tenant_id, [a], public=ctx.is_citizen_only))[0]


# ------------------------------------------------------------------------------------------------
# Lists and one application
# ------------------------------------------------------------------------------------------------

@router.get("/applications")
async def list_applications(
    view: str = Query("all", description="all, open, mine, late, fee_due, replied, transferred"),
    search: Optional[str] = Query(None), unit_code: Optional[str] = Query(None, alias="unitCode"),
    skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
    ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db),
):
    A = GrvRtiApplication
    now = utcnow()
    conds = [A.tenant_id == ctx.tenant_id, rti_filter(ctx)]
    if view == "open":
        conds.append(A.status.in_(OPEN))
    elif view == "mine":
        conds += [A.status.in_(("WITH_PIO", "COPY_FEE_DUE")),
                  or_(A.pio_username == ctx.username, A.unit_code.in_(sorted(ctx.pio_of or {"-"})))]
    elif view == "late":
        conds += [A.status == "WITH_PIO", A.due_at < now]
    elif view == "fee_due":
        conds.append(A.status.in_(("FEE_DUE", "COPY_FEE_DUE")))
    elif view == "replied":
        conds.append(A.status == "REPLIED")
    elif view == "transferred":
        conds.append(A.status == "TRANSFERRED")
    if unit_code:
        conds.append(A.unit_code == unit_code.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        conds.append(or_(A.rti_no.ilike(like), A.subject.ilike(like), A.applicant_name.ilike(like), A.information.ilike(like),
                         A.id.in_(select(GrvRtiPortalRef.application_id).where(GrvRtiPortalRef.tenant_id == ctx.tenant_id,
                                                                              GrvRtiPortalRef.registration_no.ilike(like)))))
    total = await db.scalar(select(func.count()).select_from(A).where(*conds)) or 0
    order = [A.due_at.asc()] if view in ("mine", "late", "open") else [A.created_at.desc()]
    rows = (await db.execute(select(A).where(*conds).order_by(*order).offset(skip).limit(limit))).scalars().all()
    return page(await describe(db, ctx.tenant_id, list(rows), public=ctx.is_citizen_only), total, skip, limit)


def abilities(ctx: GrvContext, a: GrvRtiApplication, appeals: List[GrvRtiAppeal], time: Dict) -> Dict[str, Any]:
    now = utcnow()
    owner = is_owner(ctx, a)
    staff_for_applicant = ctx.can("rti.apply") and not ctx.is_citizen_only
    first = next((ap for ap in appeals if ap.level == 1), None)
    second = next((ap for ap in appeals if ap.level == 2), None)
    may_first = (first is None and (a.status == "REPLIED" or is_late(a, now)))
    first_base = a.replied_at or a.due_at
    may_second = (first is not None and second is None
                  and (first.status == "DECIDED" or (first.due_at is not None and now > first.due_at)))
    second_base = (first.decided_at or first.due_at) if first else None
    return {
        "pay": owner and a.status in ("FEE_DUE", "COPY_FEE_DUE"),
        "recordFee": ctx.can("rti.fee_record") and a.status in ("FEE_DUE", "COPY_FEE_DUE"),
        "route": may_route(ctx, a) and a.status in OPEN,
        "transferOut": may_route(ctx, a) and a.status == "WITH_PIO",
        "askCopyFee": ctx.can("rti.reply") and is_pio(ctx, a) and a.status == "WITH_PIO" and a.copy_fee_status is None,
        "reply": ctx.can("rti.reply") and is_pio(ctx, a) and a.status == "WITH_PIO",
        "thirdParty": ctx.can("rti.reply") and is_pio(ctx, a) and a.status == "WITH_PIO",
        "askDepartment": ctx.can("rti.reply") and is_pio(ctx, a) and a.status in ("WITH_PIO", "COPY_FEE_DUE"),
        "note": not ctx.is_citizen_only and ctx.can("rti.view"),
        "firstAppeal": (owner or staff_for_applicant) and may_first,
        "firstAppealLate": bool(may_first and first_base and now > first_base + datetime.timedelta(days=int(time["firstAppealWithinDays"]))),
        "secondAppeal": (owner or staff_for_applicant) and may_second,
        "secondAppealLate": bool(may_second and second_base and now > second_base + datetime.timedelta(days=int(time["secondAppealWithinDays"]))),
    }


def appeal_abilities(ctx: GrvContext, ap: GrvRtiAppeal, a: GrvRtiApplication) -> Dict[str, bool]:
    first_open = ap.level == 1 and ap.status in ("FILED", "HEARING") and ctx.can("rti.appeal_decide") and is_authority(ctx, ap, a)
    return {"hearing": first_open, "extend": first_open and not ap.extended, "decide": first_open,
            "sicUpdate": ap.level == 2 and ap.status == "WITH_SIC" and ctx.can("rti.sic_record"),
            "penalty": ap.level == 2 and ctx.can("rti.sic_record")}


@router.get("/applications/{rti_no}")
async def get_application(rti_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    a = await load_application(db, ctx, rti_no)
    public = ctx.is_citizen_only
    appeals = (await db.execute(select(GrvRtiAppeal).where(GrvRtiAppeal.application_id == a.id).order_by(GrvRtiAppeal.level))).scalars().all()
    events = (await db.execute(select(GrvRtiEvent).where(GrvRtiEvent.application_id == a.id).order_by(GrvRtiEvent.at))).scalars().all()
    names = await people(db, [e.actor for e in events] + [x for ap in appeals for x in (ap.authority_username, ap.decided_by, ap.filed_by)])
    time = await get_setting(db, ctx.tenant_id, "rti.time")
    data = (await describe(db, ctx.tenant_id, [a], public=public))[0]
    data["appeals"] = [{**appeal_dict(ap, a, names, public), "can": appeal_abilities(ctx, ap, a)} for ap in appeals]
    data["timeline"] = [
        {"action": e.action, "remark": e.remark, "at": e.at, "internal": e.internal,
         "by": None if public else (short_name(names.get(e.actor)) or e.actor), "appealId": e.appeal_id}
        for e in events if not (public and e.internal)
    ]
    data["can"] = abilities(ctx, a, list(appeals), time)
    if not public:
        data["thirdParties"] = await third_party.listed(db, ctx, a)
        data["inputs"] = await inputs.listed(db, ctx, a)
        data["penalties"] = await penalties.listed(db, ctx, a)
    return data


# ------------------------------------------------------------------------------------------------
# G21, G22: routing and the PIO's work
# ------------------------------------------------------------------------------------------------

@router.post("/applications/{rti_no}/actions")
async def act_on_application(rti_no: str, payload: RtiActionIn, ctx: GrvContext = Depends(grv_context),
                             db: AsyncSession = Depends(get_write_db)):
    a = await load_application(db, ctx, rti_no, for_update=True)
    now = utcnow()
    act = payload.action
    remark = (payload.remark or "").strip()
    units = await units_by_code(db, ctx.tenant_id)

    if act == "NOTE":
        if ctx.is_citizen_only or not ctx.can("rti.view"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only staff can add notes.")
        if len(remark) < 3:
            raise bad_request("Write the note.")
        add_event(db, ctx, a, "NOTE", remark, internal=True)

    elif act == "ROUTE":
        if not may_route(ctx, a):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the RTI cell or this application's PIO can send it on.")
        if a.status not in OPEN:
            raise conflict("This application is already answered or transferred.")
        unit = units.get((payload.unit_code or "").upper())
        if unit is None or not unit.is_active:
            raise bad_request("Choose the unit that holds the information.")
        if unit.code == a.unit_code:
            raise bad_request("It is already with that unit.")
        if not unit.pio_username:
            raise conflict(f"{unit.name_en} has no PIO named yet.")
        old = units.get(a.unit_code or "")
        a.unit_code, a.pio_username = unit.code, unit.pio_username
        add_event(db, ctx, a, "ROUTED", f"Sent from {old.name_en if old else 'the RTI cell'} to {unit.name_en}"
                  + (f": {remark}" if remark else ""), data={"from": old.code if old else None, "to": unit.code})
        await tell_staff(db, a, unit.pio_username, "RTI_ROUTED", f"sent to you; reply due by {ist_date(a.due_at)}: {a.subject}")

    elif act == "TRANSFER_OUT":
        if not may_route(ctx, a):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the RTI cell or this application's PIO can transfer it.")
        if a.status != "WITH_PIO":
            raise conflict("Only an application waiting for a reply can be transferred.")
        to = (payload.transfer_to or "").strip()
        if len(to) < 3:
            raise bad_request("Name the public authority that holds the information.")
        time = await get_setting(db, ctx.tenant_id, "rti.time")
        late = bool(a.received_at and now > a.received_at + datetime.timedelta(days=int(time["transferDays"])))
        a.status, a.transferred_to = "TRANSFERRED", to
        add_event(db, ctx, a, "TRANSFERRED_OUT", f"Transferred to {to} under Section 6(3)" + (f": {remark}" if remark else "")
                  + (f" (after the {time['transferDays']}-day limit)" if late else ""), data={"to": to, "afterLimit": late})
        await tell_applicant(db, a, "RTI_TRANSFERRED", f"the information is held by {to}; your application has been sent there.",
                             f"సమాచారం {to} వద్ద ఉంది; మీ దరఖాస్తు అక్కడికి పంపబడింది.")

    elif act == "ASK_COPY_FEE":
        if not (ctx.can("rti.reply") and is_pio(ctx, a)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only this application's PIO can ask for a fee for copies.")
        if a.status != "WITH_PIO" or a.copy_fee_status is not None:
            raise conflict("A fee for copies can be asked once, while the application waits for a reply.")
        if not payload.pages:
            raise bad_request("Enter how many pages will be copied.")
        fees = await get_setting(db, ctx.tenant_id, "rti.fees")
        a.copy_pages = payload.pages
        if a.is_bpl and fees.get("bplExempt"):
            a.copy_fee, a.copy_fee_status = 0, "EXEMPT"
            add_event(db, ctx, a, "COPY_FEE_EXEMPT", f"{payload.pages} pages to copy; no fee (below the poverty line)")
        else:
            a.copy_fee = round(payload.pages * float(fees["perPage"]), 2)
            a.copy_fee_status, a.copy_fee_asked_at, a.status = "DUE", now, "COPY_FEE_DUE"
            add_event(db, ctx, a, "COPY_FEE_ASKED", f"{payload.pages} pages at Rs {fees['perPage']} a page: Rs {a.copy_fee:g}. "
                      "The time limit is paused until it is paid." + (f" {remark}" if remark else ""))
            await tell_applicant(db, a, "RTI_COPY_FEE", f"pay Rs {a.copy_fee:g} for {payload.pages} pages of copies to get the information.",
                                 f"{payload.pages} పేజీల ప్రతులకు రూ. {a.copy_fee:g} చెల్లించండి.")

    elif act == "REPLY":
        if not (ctx.can("rti.reply") and is_pio(ctx, a)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only this application's PIO can reply.")
        if a.status != "WITH_PIO":
            raise conflict("Only an application waiting for a reply can be answered" +
                           (" (the fee for copies is not paid yet)." if a.status == "COPY_FEE_DUE" else "."))
        if not payload.decision:
            raise bad_request("Choose whether the information is given, given in part, or refused.")
        if len(remark) < 10:
            raise bad_request("Write the reply to the applicant.")
        grounds = payload.grounds or []
        known = {g["code"] for g in await get_setting(db, ctx.tenant_id, "rti.refusalGrounds")}
        if payload.decision in ("PARTLY", "REFUSED"):
            if not grounds:
                raise bad_request("Give the section of the Act the information is withheld under.")
            unknown = [g for g in grounds if g not in known]
            if unknown:
                raise bad_request(f"Unknown grounds: {', '.join(unknown)}.")
        await third_party.settle(db, ctx, a, payload.decision, payload.third_parties_given)
        docs = [d.model_dump() for d in payload.documents or []]
        a.decision, a.reply_text, a.refusal_grounds_json = payload.decision, remark, dumps(grounds if payload.decision != "GRANTED" else [])
        a.documents_json = dumps(loads(a.documents_json, []) + docs)
        a.replied_at, a.replied_by, a.status = now, ctx.username, "REPLIED"
        a.replied_in_time = bool(a.due_at and now <= a.due_at)
        add_event(db, ctx, a, "REPLIED", f"{DECISION_TEXT[payload.decision]}"
                  + (f" under {', '.join(grounds)}" if payload.decision != "GRANTED" else "")
                  + (f"; {len(docs)} document{'s' if len(docs) != 1 else ''}" if docs else ""),
                  data={"decision": payload.decision, "inTime": a.replied_in_time,
                        "grounds": grounds if payload.decision != "GRANTED" else []})
        unit = units.get(a.unit_code or "")
        names = await people(db, [unit.appellate_username if unit else None])
        appellate = short_name(names.get(unit.appellate_username or "")) if unit else None
        await tell_applicant(db, a, "RTI_REPLIED", f"{DECISION_TEXT[payload.decision].lower()}. See it on the portal."
                             + (f" Not satisfied? Appeal to {appellate} within 30 days." if appellate else ""),
                             "సమాధానం వచ్చింది. పోర్టల్‌లో చూడండి.")
    if act in ("REPLY", "TRANSFER_OUT"):
        await inputs.close_open(db, a)
    await db.commit()
    if not may_see(ctx, a):  # sent to another unit: this person no longer has it
        return (await describe(db, ctx.tenant_id, [a], public=False))[0]
    return await get_application(a.rti_no, ctx=ctx, db=db)


# ------------------------------------------------------------------------------------------------
# G23, G24: appeals
# ------------------------------------------------------------------------------------------------

@router.post("/applications/{rti_no}/appeals", status_code=201)
async def file_appeal(rti_no: str, payload: RtiAppealIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    a = await load_application(db, ctx, rti_no, for_update=True)
    appeals = list((await db.execute(select(GrvRtiAppeal).where(GrvRtiAppeal.application_id == a.id))).scalars().all())
    time = await get_setting(db, ctx.tenant_id, "rti.time")
    can = abilities(ctx, a, appeals, time)
    now = utcnow()
    delay = (payload.delay_reason or "").strip() or None
    units = await units_by_code(db, ctx.tenant_id)
    unit = units.get(a.unit_code or "")
    if payload.level == 1:
        if not can["firstAppeal"]:
            raise conflict("A first appeal can be filed once, after the reply, or when no reply came in time.")
        if can["firstAppealLate"] and not delay:
            raise bad_request(f"It is more than {time['firstAppealWithinDays']} days since the reply was due. Say why the appeal is late.")
        authority = unit.appellate_username if unit else None
        if not authority:
            raise conflict("No appellate authority is named for this unit. Ask the RTI cell.")
        ap = GrvRtiAppeal(tenant_id=a.tenant_id, appeal_no=f"{a.tenant_id}-RTA-{await next_number(db, a.tenant_id, 'rti_appeal'):07d}",
                          application_id=a.id, level=1, grounds=payload.grounds.strip(), delay_reason=delay, authority_username=authority,
                          status="FILED", filed_by=ctx.username, filed_at=now,
                          due_at=now + datetime.timedelta(days=int(time["firstAppealDecideDays"])))
        db.add(ap)
        await db.flush()
        names = await people(db, [authority])
        add_event(db, ctx, a, "FIRST_APPEAL", f"First appeal {ap.appeal_no} filed with {short_name(names.get(authority)) or 'the appellate authority'}",
                  appeal=ap)
        await tell_staff(db, a, authority, "RTI_APPEAL", f"first appeal {ap.appeal_no} to decide by {ist_date(ap.due_at)}")
        await tell_staff(db, a, a.pio_username, "RTI_APPEAL", f"first appeal {ap.appeal_no} filed against the reply")
        await tell_applicant(db, a, "RTI_APPEAL", f"first appeal {ap.appeal_no} filed. It is to be decided by {ist_date(ap.due_at)}.",
                             f"మొదటి అప్పీలు {ap.appeal_no} నమోదైంది.")
    else:
        if not can["secondAppeal"]:
            raise conflict("A second appeal can be filed once, after the first appeal is decided or was not decided in time.")
        if can["secondAppealLate"] and not delay:
            raise bad_request(f"It is more than {time['secondAppealWithinDays']} days since the first appeal. Say why the appeal is late.")
        commission = await get_setting(db, ctx.tenant_id, "rti.secondAppeal")
        n = await next_number(db, a.tenant_id, "rti_appeal")
        ap = GrvRtiAppeal(tenant_id=a.tenant_id, appeal_no=f"{a.tenant_id}-RTA-{n:07d}", application_id=a.id, level=2,
                          grounds=payload.grounds.strip(), delay_reason=delay, status="WITH_SIC", filed_by=ctx.username, filed_at=now,
                          sic_reference=f"SIC-SIM-{now:%Y}-{n:06d}", sic_status="Received by the Commission (stand-in)")
        db.add(ap)
        await db.flush()
        # Stand-in for the State Information Commission's system: the filing is logged, not sent.
        await notify(db, a.tenant_id, recipient=commission.get("commission"), template="RTI_SIC_FILE", ticket_no=a.rti_no, channel="SIC",
                     message_en=f"Second appeal {ap.appeal_no} on RTI {a.rti_no} ({a.subject}); Commission reference {ap.sic_reference}")
        add_event(db, ctx, a, "SECOND_APPEAL", f"Second appeal {ap.appeal_no} sent to the {commission.get('commission')}, reference "
                  f"{ap.sic_reference}" + ("" if commission.get("linked") else " (recorded by a stand-in until the Commission's system is linked)"),
                  appeal=ap)
        await tell_applicant(db, a, "RTI_APPEAL", f"second appeal sent to the {commission.get('commission')}, reference {ap.sic_reference}.",
                             f"రెండవ అప్పీలు సమాచార కమిషన్‌కు పంపబడింది, సంఖ్య {ap.sic_reference}.")
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


async def _comply(db: AsyncSession, ctx: GrvContext, a: GrvRtiApplication, ap: GrvRtiAppeal) -> None:
    """An appeal allowed in whole or part: the PIO has to give the information within the compliance period."""
    time = await get_setting(db, ctx.tenant_id, "rti.time")
    a.status, a.deemed_refusal = "WITH_PIO", False
    a.due_at = utcnow() + datetime.timedelta(days=int(time["complianceDays"]))
    add_event(db, ctx, a, "APPEAL_ORDER", f"Back with the PIO to comply with appeal {ap.appeal_no} by {ist_date(a.due_at)}", appeal=ap)
    await tell_staff(db, a, a.pio_username, "RTI_APPEAL_ORDER", f"appeal {ap.appeal_no} allowed; give the information by {ist_date(a.due_at)}")


@router.get("/appeals")
async def list_appeals(
    level: Optional[int] = Query(None, ge=1, le=2), view: str = Query("all", description="all, open, mine, late, decided"),
    search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
    ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db),
):
    P, A = GrvRtiAppeal, GrvRtiApplication
    now = utcnow()
    conds = [P.tenant_id == ctx.tenant_id, rti_filter(ctx)]
    if level:
        conds.append(P.level == level)
    if view == "open":
        conds.append(P.status.in_(APPEAL_OPEN))
    elif view == "mine":
        conds += [P.status.in_(("FILED", "HEARING")), or_(P.authority_username == ctx.username, A.unit_code.in_(sorted(ctx.appellate_of or {"-"})))]
    elif view == "late":
        conds += [P.status.in_(("FILED", "HEARING")), P.due_at < now]
    elif view == "decided":
        conds.append(P.status == "DECIDED")
    if search and search.strip():
        like = f"%{search.strip()}%"
        conds.append(or_(P.appeal_no.ilike(like), A.rti_no.ilike(like), A.subject.ilike(like), A.applicant_name.ilike(like)))
    base = select(P, A).join(A, A.id == P.application_id).where(*conds)
    total = await db.scalar(select(func.count()).select_from(P).join(A, A.id == P.application_id).where(*conds)) or 0
    rows = (await db.execute(base.order_by(P.status.in_(("FILED", "HEARING")).desc(), P.due_at.asc(), P.filed_at.desc())
                             .offset(skip).limit(limit))).all()
    names = await people(db, [x for p, _ in rows for x in (p.authority_username, p.decided_by, p.filed_by)])
    return page([appeal_dict(p, a, names, ctx.is_citizen_only) for p, a in rows], total, skip, limit)


@router.post("/appeals/{appeal_no}/actions")
async def act_on_appeal(appeal_no: str, payload: RtiAppealActionIn, ctx: GrvContext = Depends(grv_context),
                        db: AsyncSession = Depends(get_write_db)):
    ap = await db.scalar(select(GrvRtiAppeal).where(GrvRtiAppeal.tenant_id == ctx.tenant_id,
                                                    GrvRtiAppeal.appeal_no == appeal_no.strip().upper()).with_for_update())
    if ap is None:
        raise not_found(f"Appeal {appeal_no} was not found.")
    a = await db.scalar(select(GrvRtiApplication).where(GrvRtiApplication.id == ap.application_id).with_for_update())
    if a is None or not may_see(ctx, a):
        raise not_found(f"Appeal {appeal_no} was not found, or is not one you can see.")
    can = appeal_abilities(ctx, ap, a)
    remark = (payload.remark or "").strip()
    now = utcnow()
    act = payload.action
    if act in ("HEARING", "EXTEND", "DECIDE") and not can["decide"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the appellate authority can do this, while the first appeal is open.")
    if act == "HEARING":
        if not payload.hearing_at:
            raise bad_request("Choose the hearing date and time.")
        when = parse_ist(payload.hearing_at)
        if when < now:
            raise bad_request("The hearing has to be in the future.")
        ap.hearing_at, ap.status = when, "HEARING"
        when_text = when.replace(tzinfo=datetime.timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M %p")
        add_event(db, ctx, a, "HEARING", f"Hearing on appeal {ap.appeal_no} set for {when_text}" + (f". {remark}" if remark else ""), appeal=ap)
        await tell_applicant(db, a, "RTI_HEARING", f"hearing on your appeal on {when_text}.", f"మీ అప్పీలు విచారణ {when_text}.")
        await tell_staff(db, a, a.pio_username, "RTI_HEARING", f"hearing on appeal {ap.appeal_no} on {when_text}")
    elif act == "EXTEND":
        if not can["extend"]:
            raise conflict("The time to decide can be extended once.")
        if len(remark) < 10:
            raise bad_request("Write the reasons for taking longer; the Act asks for them in writing.")
        time = await get_setting(db, ctx.tenant_id, "rti.time")
        ap.due_at, ap.extended = ap.filed_at + datetime.timedelta(days=int(time["firstAppealMaxDays"])), True
        add_event(db, ctx, a, "APPEAL_EXTENDED", f"Time to decide appeal {ap.appeal_no} extended to {ist_date(ap.due_at)}: {remark}", appeal=ap)
    elif act == "DECIDE":
        if not payload.decision:
            raise bad_request("Choose the decision.")
        if len(remark) < 10:
            raise bad_request("Write the order.")
        ap.decision, ap.order_text, ap.order_ref = payload.decision, remark, payload.order_ref
        ap.decided_at, ap.decided_by, ap.status = now, ctx.username, "DECIDED"
        add_event(db, ctx, a, "APPEAL_DECIDED", f"{APPEAL_TEXT[payload.decision]} ({ap.appeal_no})", appeal=ap)
        await tell_applicant(db, a, "RTI_APPEAL_DECIDED", f"{APPEAL_TEXT[payload.decision].lower()}. See the order on the portal.",
                             "అప్పీలుపై నిర్ణయం వచ్చింది. పోర్టల్‌లో చూడండి.")
        if payload.decision in ("ALLOWED", "PARTLY"):
            await _comply(db, ctx, a, ap)
    elif act == "SIC_UPDATE":
        if not can["sicUpdate"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the RTI cell records the Commission's updates.")
        if not (payload.sic_status or "").strip():
            raise bad_request("Say what the Commission did, for example 'Hearing listed' or 'Order passed'.")
        ap.sic_status = payload.sic_status.strip()
        if payload.hearing_at:
            ap.hearing_at = parse_ist(payload.hearing_at)
        text = f"Commission: {ap.sic_status}"
        if payload.decision:
            if len(remark) < 10:
                raise bad_request("Write what the Commission ordered.")
            ap.decision, ap.order_text, ap.order_ref = payload.decision, remark, payload.order_ref
            ap.decided_at, ap.decided_by, ap.status = now, ctx.username, "DECIDED"
            text += f"; {APPEAL_TEXT[payload.decision].lower()}"
        elif remark:
            text += f". {remark}"
        add_event(db, ctx, a, "SIC_UPDATE", text, appeal=ap, data={"sicReference": ap.sic_reference})
        await tell_applicant(db, a, "RTI_SIC_UPDATE", f"Information Commission update on {ap.sic_reference}: {ap.sic_status}.",
                             f"సమాచార కమిషన్ సమాచారం: {ap.sic_status}.")
        if payload.decision in ("ALLOWED", "PARTLY"):
            await _comply(db, ctx, a, ap)
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


# ------------------------------------------------------------------------------------------------
# G25: the proactive disclosure register
# ------------------------------------------------------------------------------------------------

def disclosure_dict(d: GrvRtiDisclosure, units: Dict[str, GrvRtiUnit], names: Dict[str, str], public: bool) -> Dict:
    unit = units.get(d.unit_code or "")
    data = {"id": d.id, "clause": d.clause, "titleEn": d.title_en, "titleTe": d.title_te, "unitCode": d.unit_code,
            "unitEn": unit.name_en if unit else None, "unitTe": unit.name_te if unit else None, "summary": d.summary,
            "documentRef": d.document_ref, "link": d.link, "updatedAt": d.updated_at,
            "reviewDueAt": d.review_due_at, "reviewDue": bool(d.review_due_at and utcnow() > d.review_due_at)}
    if not public:
        data.update({"published": d.published, "updatedByName": short_name(names.get(d.updated_by or "")) or d.updated_by})
    return data


@router.get("/disclosures")
async def list_disclosures(search: Optional[str] = Query(None), view: str = Query("all", description="all, review_due"),
                           skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                           ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What the corporation publishes without being asked (Section 4(1)(b)). Citizens see the published items."""
    D = GrvRtiDisclosure
    manager = ctx.can("rti.disclosure_manage")
    conds = [D.tenant_id == ctx.tenant_id]
    if not manager:
        conds.append(D.published.is_(True))
    if view == "review_due":
        conds.append(D.review_due_at < utcnow())
    if search and search.strip():
        like = f"%{search.strip()}%"
        conds.append(or_(D.title_en.ilike(like), D.title_te.ilike(like), D.summary.ilike(like), D.clause.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(D).where(*conds)) or 0
    rows = (await db.execute(select(D).where(*conds).order_by(D.sort_order).offset(skip).limit(limit))).scalars().all()
    units = await units_by_code(db, ctx.tenant_id)
    names = await people(db, [d.updated_by for d in rows])
    return page([disclosure_dict(d, units, names, not manager) for d in rows], total, skip, limit)


@router.patch("/disclosures/{disclosure_id}")
async def update_disclosure(disclosure_id: str, payload: RtiDisclosureUpdate, ctx: GrvContext = Depends(grv_context),
                            db: AsyncSession = Depends(get_write_db)):
    ctx.require("rti.disclosure_manage")
    d = await db.scalar(select(GrvRtiDisclosure).where(GrvRtiDisclosure.tenant_id == ctx.tenant_id, GrvRtiDisclosure.id == disclosure_id))
    if d is None:
        raise not_found("Disclosure item not found.")
    if not ctx.can("rti.view_all") and d.unit_code and d.unit_code not in ctx.pio_of:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This item is kept by another unit's PIO.")
    fields = payload.model_dump(exclude_unset=True)
    for key in ("summary", "document_ref", "link"):
        if key in fields:
            setattr(d, key, (fields[key] or "").strip() or None)
    if "unit_code" in fields:
        if not ctx.can("rti.view_all"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the RTI cell decides which unit keeps an item.")
        d.unit_code = (payload.unit_code or "").upper() or None
    if payload.published is not None:
        d.published = payload.published
    if payload.link and not payload.link.startswith(("https://", "http://")):
        raise bad_request("The link has to start with https://.")
    now = utcnow()
    d.updated_by, d.updated_at = ctx.username, now
    if payload.reviewed or "summary" in fields or "document_ref" in fields:
        d.review_due_at = now + datetime.timedelta(days=365)
    await db.commit()
    units = await units_by_code(db, ctx.tenant_id)
    return disclosure_dict(d, units, await people(db, [d.updated_by]), False)


# ------------------------------------------------------------------------------------------------
# G26: the RTI dashboard, and the home page's counts
# ------------------------------------------------------------------------------------------------

async def rti_work(db: AsyncSession, ctx: GrvContext) -> Dict[str, Dict[str, int]]:
    """RTI counts for the "needs your attention" list."""
    A, P = GrvRtiApplication, GrvRtiAppeal
    now = utcnow()
    work: Dict[str, Dict[str, int]] = {}
    if ctx.can("rti.reply") and ctx.pio_of:
        mine = [A.tenant_id == ctx.tenant_id, A.status == "WITH_PIO", or_(A.pio_username == ctx.username, A.unit_code.in_(sorted(ctx.pio_of)))]
        work["rtiMine"] = {"count": await db.scalar(select(func.count()).select_from(A).where(*mine)) or 0,
                           "late": await db.scalar(select(func.count()).select_from(A).where(*mine, A.due_at < now)) or 0}
    if ctx.can("rti.input") and ctx.officer_of:
        work["rtiInputs"] = await inputs.waiting(db, ctx, now)
    if ctx.can("rti.view_all"):
        work["rtiLate"] = {"count": await db.scalar(select(func.count()).select_from(A).where(
            A.tenant_id == ctx.tenant_id, A.status == "WITH_PIO", A.due_at < now)) or 0, "late": 0}
    if ctx.can("rti.appeal_decide") and ctx.appellate_of:
        mine = [P.tenant_id == ctx.tenant_id, P.level == 1, P.status.in_(("FILED", "HEARING")),
                or_(P.authority_username == ctx.username, A.unit_code.in_(sorted(ctx.appellate_of)))]
        q = select(func.count()).select_from(P).join(A, A.id == P.application_id)
        work["rtiAppeals"] = {"count": await db.scalar(q.where(*mine)) or 0, "late": await db.scalar(q.where(*mine, P.due_at < now)) or 0}
    if ctx.can("rti.sic_record"):
        work["rtiSic"] = {"count": await db.scalar(select(func.count()).select_from(P).where(
            P.tenant_id == ctx.tenant_id, P.status == "WITH_SIC")) or 0, "late": 0}
    if ctx.can("rti.returns_file"):
        work["rtiReturns"] = await returns.waiting(db, ctx.tenant_id)
    if ctx.can("rti.disclosure_manage"):
        D = GrvRtiDisclosure
        conds = [D.tenant_id == ctx.tenant_id, D.review_due_at < now]
        if not ctx.can("rti.view_all"):
            conds.append(D.unit_code.in_(sorted(ctx.pio_of or {"-"})))
        work["rtiDisclosure"] = {"count": await db.scalar(select(func.count()).select_from(D).where(*conds)) or 0, "late": 0}
    return work


def _pct(part: int, whole: int):
    return round(100 * part / whole) if whole else None


@router.get("/dashboard")
async def rti_dashboard(days: int = Query(30, ge=7, le=365), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rti.view")
    now = utcnow()
    since = now - datetime.timedelta(days=days)
    A, P = GrvRtiApplication, GrvRtiAppeal
    apps = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, rti_filter(ctx)))).scalars().all()
    ids = {a.id for a in apps}
    appeals = [p for p in (await db.execute(select(P).where(P.tenant_id == ctx.tenant_id))).scalars().all() if p.application_id in ids]
    units = await units_by_code(db, ctx.tenant_id)
    received = [a for a in apps if a.created_at >= since]
    replied = [a for a in apps if a.replied_at and a.replied_at >= since]
    pending = [a for a in apps if a.status in ("WITH_PIO", "COPY_FEE_DUE")]
    late = [a for a in apps if is_late(a, now)]
    fees = sum(a.fee_amount for a in apps if a.fee_status == "PAID" and a.fee_paid_at and a.fee_paid_at >= since)
    fees += sum(a.copy_fee or 0 for a in apps if a.copy_fee_status == "PAID" and a.copy_fee_paid_at and a.copy_fee_paid_at >= since)
    unit_of = {a.id: a.unit_code for a in apps}
    per_unit = []
    for u in units.values():
        mine = [a for a in apps if a.unit_code == u.code]
        if not mine and not u.is_active:
            continue
        rep = [a for a in mine if a.replied_at and a.replied_at >= since]
        per_unit.append({
            "code": u.code, "nameEn": u.name_en, "nameTe": u.name_te,
            "received": sum(1 for a in mine if a.created_at >= since),
            "pending": sum(1 for a in mine if a.status in ("WITH_PIO", "COPY_FEE_DUE")),
            "late": sum(1 for a in mine if is_late(a, now)), "replied": len(rep),
            "inTimePct": _pct(sum(1 for a in rep if a.replied_in_time), len(rep)),
            "appeals": sum(1 for p in appeals if unit_of.get(p.application_id) == u.code and p.filed_at >= since),
        })
    per_unit.sort(key=lambda x: (-x["late"], -x["pending"], x["code"]))
    grounds = Counter(g for a in replied for g in loads(a.refusal_grounds_json, []))
    trend = []
    for i in range(days - 1, -1, -1):
        day = (now.replace(tzinfo=datetime.timezone.utc).astimezone(IST) - datetime.timedelta(days=i)).date()
        trend.append({"date": day.isoformat(),
                      "received": sum(1 for a in received if a.created_at.replace(tzinfo=datetime.timezone.utc).astimezone(IST).date() == day),
                      "replied": sum(1 for a in replied if a.replied_at.replace(tzinfo=datetime.timezone.utc).astimezone(IST).date() == day)})
    D = GrvRtiDisclosure
    disc_total = await db.scalar(select(func.count()).select_from(D).where(D.tenant_id == ctx.tenant_id)) or 0
    disc_due = await db.scalar(select(func.count()).select_from(D).where(D.tenant_id == ctx.tenant_id, D.review_due_at < now)) or 0
    return {
        "days": days, "scope": "city" if ctx.can("rti.view_all") else "units",
        "figures": {
            "received": len(received), "pending": len(pending), "late": len(late), "replied": len(replied),
            "inTimePct": _pct(sum(1 for a in replied if a.replied_in_time), len(replied)),
            "feeDue": sum(1 for a in apps if a.status in ("FEE_DUE", "COPY_FEE_DUE")), "feesCollected": round(fees, 2),
            "firstAppeals": sum(1 for p in appeals if p.level == 1 and p.filed_at >= since),
            "secondAppeals": sum(1 for p in appeals if p.level == 2 and p.filed_at >= since),
            "appealsOpen": sum(1 for p in appeals if p.status in APPEAL_OPEN),
            "transferred": sum(1 for a in apps if a.status == "TRANSFERRED" and a.created_at >= since),
            "lifeLiberty": sum(1 for a in received if a.life_liberty), "bpl": sum(1 for a in received if a.is_bpl),
        },
        "decisions": [{"decision": k, "count": sum(1 for a in replied if a.decision == k)} for k in ("GRANTED", "PARTLY", "REFUSED")],
        "appealOutcomes": [{"decision": k, "count": sum(1 for p in appeals if p.decision == k and p.decided_at and p.decided_at >= since)}
                           for k in ("ALLOWED", "PARTLY", "DISMISSED")],
        "units": per_unit,
        "grounds": [{"code": g, "count": c} for g, c in grounds.most_common(8)],
        "trend": trend,
        "disclosures": {"total": disc_total, "reviewDue": disc_due},
    }


# ------------------------------------------------------------------------------------------------
# Timed work: deemed refusals, reminders, late appeals, disclosure reviews
# ------------------------------------------------------------------------------------------------

async def run_rti_jobs(db: AsyncSession, tenant_id: str, actor: str = "system") -> Dict[str, int]:
    now = utcnow()
    time = await get_setting(db, tenant_id, "rti.time")
    remind = datetime.timedelta(days=int(time["reminderDays"]))
    A, P = GrvRtiApplication, GrvRtiAppeal
    out = {"deemedRefusals": 0, "reminders": 0, "lateAppeals": 0, "disclosureReviews": 0}
    out["thirdPartySilent"] = await third_party.remind_pios(db, tenant_id, now)
    out["returnReminders"] = await returns.remind(db, tenant_id)
    out["hearingReminders"] = await penalties.remind_hearings(db, tenant_id, now)
    out["inputsLate"] = await inputs.remind_departments(db, tenant_id, now)
    rows = (await db.execute(select(A).where(A.tenant_id == tenant_id, A.status == "WITH_PIO"))).scalars().all()
    for a in rows:
        if a.due_at and now > a.due_at and not a.deemed_refusal:
            a.deemed_refusal = True
            add_event(db, actor, a, "DEEMED_REFUSAL", "No reply within the time limit: treated as refused (Section 7(2))")
            await tell_applicant(db, a, "RTI_DEEMED_REFUSAL", "no reply came in time. You may file a first appeal on the portal.",
                                 "గడువులోగా సమాధానం రాలేదు. మొదటి అప్పీలు చేయవచ్చు.")
            await tell_staff(db, a, a.pio_username, "RTI_LATE", "past the time limit, no reply given", dedupe_key=f"rti-late-{a.id}")
            out["deemedRefusals"] += 1
        elif a.due_at and now <= a.due_at and a.due_at - now <= remind:
            if await notify(db, tenant_id, recipient=a.pio_username, template="RTI_REMINDER", ticket_no=a.rti_no, channel="IN_APP",
                            message_en=f"RTI {a.rti_no}: reply due by {ist_date(a.due_at)}", dedupe_key=f"rti-remind-{a.id}-{a.due_at:%Y%m%d}"):
                out["reminders"] += 1
    for p in (await db.execute(select(P).where(P.tenant_id == tenant_id, P.level == 1, P.status.in_(("FILED", "HEARING")),
                                               P.due_at < now))).scalars().all():
        if await notify(db, tenant_id, recipient=p.authority_username, template="RTI_APPEAL_LATE", channel="IN_APP",
                        message_en=f"First appeal {p.appeal_no} is past its time to decide", dedupe_key=f"rti-appeal-late-{p.id}"):
            out["lateAppeals"] += 1
    from .tickets import nodal_officers  # the RTI cell sits with the grievance cell
    cell = await nodal_officers(db, tenant_id)
    for d in (await db.execute(select(GrvRtiDisclosure).where(GrvRtiDisclosure.tenant_id == tenant_id,
                                                              GrvRtiDisclosure.review_due_at < now))).scalars().all():
        for who in cell[:1]:
            if await notify(db, tenant_id, recipient=who, template="RTI_DISCLOSURE_REVIEW", channel="IN_APP",
                            message_en=f"Section {d.clause} '{d.title_en}' is due for its yearly review",
                            dedupe_key=f"rti-disc-{d.id}-{now:%Y%m}"):
                out["disclosureReviews"] += 1
    await db.commit()
    return out
