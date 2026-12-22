"""
Grievance tickets: intake from every channel (GRV-G01) with contact verification (G02), automatic classification and routing
(G03), ward from location (G06), duplicate detection and merging (G07), priority and VIP references (G08), time limits (G09),
assignment (G10), field resolution with photo proof (G11), transfer between departments (G12), extra time (G13), reopening
(G14), escalation (G15), quality checks (G16) and the citizen's rating (G17).
"""
import datetime
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.grv_models import GrvAsset, GrvCategory, GrvDepartment, GrvExtension, GrvOtp, GrvTicket, GrvTicketAsset, GrvTicketEvent, GrvTicketTopic, utcnow
from app.db.models import User, Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import AuditIn, DecisionIn, ExtensionIn, FeedbackIn, ReopenIn, TicketActionIn, TicketCreate
from app.db.grv_handoff_models import GrvHandoff
from . import evidence
from .common import (
    DONE_STATES, HAPPINESS, NODAL, OPEN_STATES, PRIORITY_RANK, GrvContext, add_event, bad_request, categories, conflict, departments,
    describe, get_setting, grv_context, ist_text, loads, new_ticket_no, not_found, notify, page, people, short_name,
    sla_hours_for, tell_citizen, tell_staff, ward_at, ward_centres, ward_maps,
)
from .fixing import mark_fixed
from .handoff import WITH_MODULE, area_notices, follow_topic, hand_over, handoff_of, refuse_if_with_module, rule_for, send_change, withdraw
from .guarantee import run_guarantee, settle as settle_guarantee, ticket_guarantee
from .quality import draw_last_month, record_check
from .reopening import check_reopen, reopen, window_open as reopen_window
from .assets import asset_types, find_asset, on_asset
from .petitions import register as register_petition, remind as remind_petitions, ticket_petition
from .referrals import check_letter_date, find_representative, refer, remind as remind_letters, ticket_referral, unrefer
from .taxonomy import chain_of, choose_sub, kind_rules, request_type_is, set_topic, ticket_hours

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# Classification, routing and duplicates
# ------------------------------------------------------------------------------------------------

def classify(text: str, cats: Dict[str, GrvCategory]) -> Tuple[Optional[GrvCategory], int]:
    """The category whose words appear most in what the citizen wrote (GRV-G03). Longer phrases count for more."""
    words = f" {' '.join(text.lower().split())} "
    best, best_score = None, 0
    for c in cats.values():
        if not c.is_active:
            continue
        score = sum(len(k.split()) for k in loads(c.keywords_json, []) if k and f"{k.lower()}" in words)
        if score > best_score:
            best, best_score = c, score
    return best, best_score


def fallback_category(cats: Dict[str, GrvCategory]) -> Optional[GrvCategory]:
    """Where a complaint goes when its words point nowhere: the 'something else' category, which the grievance cell sorts."""
    for c in cats.values():
        if c.is_active and not loads(c.keywords_json, []):
            return c
    return None


def route(dept: GrvDepartment, ward_number: Optional[int]) -> Optional[str]:
    """Who receives a new complaint (GRV-G10): the field person named for its ward, else the department's officer."""
    by_ward = loads(dept.ward_assignees_json, {}) or {}
    return by_ward.get(str(ward_number)) if ward_number is not None and by_ward.get(str(ward_number)) else dept.officer_username


async def similar_open(db: AsyncSession, tenant_id: str, *, category_code: str, ward_id: Optional[str], lat: Optional[float],
                       lng: Optional[float], text: str, exclude_id: Optional[str] = None,
                       asset_id: Optional[str] = None) -> List[Tuple[GrvTicket, Optional[float], float]]:
    """Open complaints of the same kind close by, newest first: within the set distance when both have a location, else in the
    same ward with similar words (GRV-G07). The same scanned thing comes first, whatever the words. Returns (ticket, metres or None, word similarity 0-1)."""
    rule = await get_setting(db, tenant_id, "duplicate")
    since = utcnow() - datetime.timedelta(days=float(rule.get("days", 7)))
    stmt = select(GrvTicket).where(GrvTicket.tenant_id == tenant_id, GrvTicket.category_code == category_code,
                                   GrvTicket.status.in_(OPEN_STATES + ("RESOLVED",)), GrvTicket.created_at >= since)
    if exclude_id:
        stmt = stmt.where(GrvTicket.id != exclude_id)
    found = [(t, 0.0, 1.0) for t in (await on_asset(db, tenant_id, asset_id, category_code=category_code, since=since) if asset_id else [])
             if t.id != exclude_id]
    seen = {t.id for t, _, _ in found}
    for t in (await db.execute(stmt.order_by(GrvTicket.created_at.desc()).limit(200))).scalars().all():
        if t.id in seen:
            continue
        sim = SequenceMatcher(None, text.lower(), (t.description or "").lower()).ratio()
        if lat is not None and lng is not None and t.latitude is not None and t.longitude is not None:
            d = geo.distance_m((lng, lat), (t.longitude, t.latitude))
            if d <= float(rule.get("radiusM", 150)):
                found.append((t, round(d), sim))
        elif ward_id and t.ward_id == ward_id and sim >= float(rule.get("textSimilarity", 0.5)):
            found.append((t, None, sim))
    return found


async def load_ticket(db: AsyncSession, ctx: GrvContext, ticket_no: str, for_update: bool = False) -> GrvTicket:
    stmt = select(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id, GrvTicket.ticket_no == ticket_no.strip().upper())
    if for_update:
        stmt = stmt.with_for_update()
    t = await db.scalar(stmt)
    if t is None or not ctx.may_see(t):
        raise not_found(f"No complaint {ticket_no} was found. Check the number and try again.")
    return t


async def nodal_officers(db: AsyncSession, tenant_id: str) -> List[str]:
    rows = (await db.execute(select(User.username).where(User.tenant_id == tenant_id, User.role.in_(sorted(NODAL)),
                                                         User.is_active.is_(True)))).scalars().all()
    return list(rows)


# ------------------------------------------------------------------------------------------------
# Intake (GRV-G01, G02, G03, G06, G07, G08, G09)
# ------------------------------------------------------------------------------------------------

@router.post("/tickets", status_code=201)
async def create_ticket(payload: TicketCreate, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("ticket.create")
    staff = not ctx.is_citizen_only
    cats = await categories(db, ctx.tenant_id)
    depts = await departments(db, ctx.tenant_id)

    # who is complaining, and how we know it is them
    channel = payload.channel
    identity, verified = "NONE", False
    name, mobile = payload.complainant_name, payload.mobile
    citizen_username = None
    if not staff:
        channel = channel if channel in ("PORTAL", "APP") else "PORTAL"
        citizen_username = ctx.username
        identity = "ACCOUNT"
        if not name:
            name = short_name(await db.scalar(select(User.full_name).where(User.username == ctx.username)))
    else:
        if channel in ("WALK_IN", "CALL_CENTRE") and not (name or "").strip():
            raise bad_request("Enter the name of the person complaining.")
        if channel in ("WALK_IN", "CALL_CENTRE", "WHATSAPP") and not mobile:
            raise bad_request("Enter the person's mobile number, so they can be told how the complaint goes.")
        if payload.id_seen:
            identity = "ID_SEEN"
    if payload.verification_token:
        otp = await db.scalar(select(GrvOtp).where(GrvOtp.tenant_id == ctx.tenant_id, GrvOtp.token == payload.verification_token)
                              .with_for_update())
        if otp is None or otp.used_at is not None or otp.mobile != mobile or otp.verified_at is None \
                or utcnow() > otp.verified_at + datetime.timedelta(minutes=30):
            raise bad_request("The mobile number check has expired or does not match. Send a new code.")
        otp.used_at = utcnow()
        identity, verified = "OTP", True

    # a scanned thing (SRS GRV-FR-007): it says where it is, and limits what can be wrong with it
    asset = await find_asset(db, ctx.tenant_id, payload.asset_code) if (payload.asset_code or "").strip() else None
    if asset:
        sort = (await asset_types(db, ctx.tenant_id)).get(asset.type_code)
        allowed = [c for c in loads(sort.categories_json, []) if c in cats and cats[c].is_active] if sort else []
        if payload.category_code and payload.category_code.strip().upper() not in allowed:
            raise bad_request(f"That is not something to report about {asset.name}. Choose from its list.")
        if not payload.category_code:
            cat, _ = classify(payload.description, {c: cats[c] for c in allowed})
            if cat is None and len(allowed) != 1:
                raise bad_request(f"Choose what is wrong with {asset.name}.")
            payload.category_code = cat.code if cat else allowed[0]
        payload.ward_id, payload.latitude, payload.longitude = asset.ward_id, asset.latitude, asset.longitude
        payload.address = payload.address or asset.address or asset.name

    # what it is about (G03)
    auto = False
    if payload.category_code:
        cat = cats.get(payload.category_code.strip().upper())
        if cat is None or not cat.is_active:
            raise bad_request("Choose what the complaint is about from the list.")
    else:
        cat, score = classify(payload.description, cats)
        if cat is None:
            cat = fallback_category(cats)
        if cat is None:
            raise bad_request("Choose what the complaint is about from the list.")
        auto = True
    sub = await choose_sub(db, cat, payload.subcategory_code if not auto else None, payload.description)
    dept = depts.get(cat.department_code)
    if dept is None or not dept.is_active:
        raise bad_request("No department takes this kind of complaint yet. Ask the grievance cell to set it up.")

    # where (G06)
    ward_id, ward_source = None, None
    if payload.ward_id:
        if not await db.scalar(select(Ward.id).where(Ward.id == payload.ward_id, Ward.tenant_id == ctx.tenant_id)):
            raise bad_request("That ward was not found. Choose it from the list.")
        ward_id, ward_source = payload.ward_id, "CHOSEN"
    elif payload.latitude is not None and payload.longitude is not None:
        ward_id, ward_source = await ward_at(db, ctx.tenant_id, payload.latitude, payload.longitude)
    if not ward_id:
        raise bad_request("Choose the ward, or share the location of the problem, so it reaches the right team.")
    wards = await ward_maps(db, ctx.tenant_id)
    ward = wards.get(ward_id, {})

    # priority and VIP reference (G08); only staff may raise either
    priority = cat.default_priority or "NORMAL"
    is_vip = False
    rep = None
    if staff and payload.referral:
        check_letter_date(payload.referral.letter_date)
        rep = await find_representative(db, ctx.tenant_id, payload.referral.representative_id)
        payload.is_vip = True
    if staff and (payload.priority or payload.is_vip):
        if payload.priority and PRIORITY_RANK.get(payload.priority, 0) > PRIORITY_RANK.get(priority, 0):
            priority = payload.priority
        if payload.is_vip and not rep:
            if not (payload.vip_reference or "").strip():
                raise bad_request("Say who referred the complaint (for example the ward councillor).")
        if payload.is_vip:
            is_vip = True
            vip_priority = await get_setting(db, ctx.tenant_id, "vip.priority")
            if PRIORITY_RANK.get(vip_priority, 0) > PRIORITY_RANK.get(priority, 0):
                priority = vip_priority

    # time limit (G09) and who gets it (G10)
    hours = await sla_hours_for(db, ctx.tenant_id, cat, priority, base=sub.sla_hours if sub else None)
    now = utcnow()
    assignee = route(dept, ward.get("wardNumber"))
    duplicates = await similar_open(db, ctx.tenant_id, category_code=cat.code, ward_id=ward_id, lat=payload.latitude,
                                    lng=payload.longitude, text=payload.description, asset_id=asset.id if asset else None)
    t = GrvTicket(
        tenant_id=ctx.tenant_id, sub_tenant_id=ctx.sub_tenant_id, ticket_no=await new_ticket_no(db, ctx.tenant_id),
        channel=channel, category_code=cat.code, department_code=dept.code, auto_classified=auto,
        description=payload.description, citizen_username=citizen_username, complainant_name=(name or "").strip() or None,
        mobile=mobile, email=payload.email, identity_method=identity, mobile_verified=verified,
        ward_id=ward_id, zone_id=ward.get("zoneId"), ward_source=ward_source, address=payload.address, landmark=payload.landmark,
        latitude=payload.latitude, longitude=payload.longitude, photo_ref=payload.photo_ref,
        priority=priority, is_vip=is_vip, vip_reference=(payload.vip_reference or "").strip() or None if is_vip else None,
        status="ASSIGNED" if assignee else "OPEN", assigned_to=assignee, assigned_at=now if assignee else None,
        sla_hours=hours, sla_due_at=now + datetime.timedelta(hours=hours),
        possible_duplicate_of=duplicates[0][0].id if duplicates else None, created_by=ctx.username, created_at=now,
    )
    db.add(t)
    await db.flush()
    if staff and payload.petition:
        ctx.require("petition.register")
        await register_petition(db, ctx, t, payload.petition)
    if rep:
        await refer(db, ctx.tenant_id, t, rep, payload.referral, ctx.username)
    if asset:
        db.add(GrvTicketAsset(tenant_id=ctx.tenant_id, ticket_id=t.id, asset_id=asset.id))
    await set_topic(db, t, sub, chosen=bool(sub and payload.subcategory_code and not auto))
    add_event(db, ctx, t, "RECEIVED", f"{cat.name_en}{f' ({sub.name_en})' if sub else ''}, through {channel.replace('_', ' ').lower()}", to_status="OPEN")
    if auto:
        add_event(db, "system", t, "CLASSIFIED", f"Sorted as '{cat.name_en}' from the words used; sent to {dept.name_en}", internal=True)
    handed = await hand_over(db, t, payload.subject_no)  # to the module that owns the work, where there is one (SRS GRV-FR-011)
    assignee = t.assigned_to
    if assignee:
        add_event(db, "system", t, "ASSIGNED", f"Sent to {dept.name_en}", from_status="OPEN", to_status="ASSIGNED",
                  data={"assignedTo": assignee})
        await tell_staff(db, t, assignee, "NEW_COMPLAINT", f"new {cat.name_en.lower()} complaint, to be fixed by {ist_text(t.sla_due_at)}.")
    if duplicates:
        add_event(db, "system", t, "POSSIBLE_REPEAT", f"Looks like {duplicates[0][0].ticket_no}, which is still open", internal=True)
    await tell_citizen(db, t, "REGISTERED",
                       f"registered with {dept.name_en}. It is to be fixed by {ist_text(t.sla_due_at)}."
                       + (" It is part of a problem already known in your area." if handed and handed.incident_no else ""),
                       f"{dept.name_te}కు నమోదైంది. పరిష్కార గడువు {ist_text(t.sla_due_at)}.")
    await db.commit()
    data = (await describe(db, ctx.tenant_id, [t], public=not staff))[0]
    if staff and payload.petition:
        data["petition"] = await ticket_petition(db, ctx, t, False)
    data["possibleDuplicates"] = [{"ticketNo": d.ticket_no, "status": d.status, "distanceM": m, "createdAt": d.created_at}
                                  for d, m, _ in duplicates[:5]]
    return data


@router.get("/tickets/similar")
async def similar_tickets(category_code: str = Query(..., alias="categoryCode"), ward_id: Optional[str] = Query(None, alias="wardId"),
                          latitude: Optional[float] = Query(None), longitude: Optional[float] = Query(None),
                          text: str = Query("", max_length=2000), ctx: GrvContext = Depends(grv_context),
                          db: AsyncSession = Depends(get_read_db)):
    """Open complaints like the one about to be filed, without anyone's personal details, so a citizen can see it is already known."""
    ctx.require("ticket.create")
    if not ward_id and latitude is not None and longitude is not None:
        ward_id, _ = await ward_at(db, ctx.tenant_id, latitude, longitude)
    found = await similar_open(db, ctx.tenant_id, category_code=category_code.upper(), ward_id=ward_id, lat=latitude, lng=longitude,
                               text=text)
    wards = await ward_maps(db, ctx.tenant_id)
    return [{"ticketNo": t.ticket_no, "status": t.status, "distanceM": d, "createdAt": t.created_at, "address": t.address,
             "wardNumber": wards.get(t.ward_id or "", {}).get("wardNumber"), "slaDueAt": t.sla_due_at} for t, d, _ in found[:5]]


# ------------------------------------------------------------------------------------------------
# Lists and the full record
# ------------------------------------------------------------------------------------------------

@router.get("/tickets")
async def list_tickets(
    view: Optional[str] = Query(None, description="open, late, resolved, closed or all"),
    status: Optional[str] = Query(None), department_code: Optional[str] = Query(None, alias="departmentCode"),
    category_code: Optional[str] = Query(None, alias="categoryCode"), ward_id: Optional[str] = Query(None, alias="wardId"),
    priority: Optional[str] = Query(None), channel: Optional[str] = Query(None), mine: bool = Query(False),
    vip: bool = Query(False), repeats: bool = Query(False), reopened: bool = Query(False, description="Reopened again and again"), audit: Optional[str] = Query(None),
    request_type: Optional[str] = Query(None, alias="requestType"), subcategory_code: Optional[str] = Query(None, alias="subcategoryCode"),
    asset_code: Optional[str] = Query(None, alias="assetCode", description="Complaints about one thing with a QR code"),
    handoff: Optional[str] = Query(None, description="WITH_MODULE, NEEDS_NUMBER or RETURNED: open complaints another module works on, or cannot yet"),
    search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
    ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db),
):
    stmt = select(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id, ctx.ticket_filter())
    now = utcnow()
    v = (view or "").lower()
    if v == "open":
        stmt = stmt.where(GrvTicket.status.in_(OPEN_STATES))
    elif v == "late":
        stmt = stmt.where(GrvTicket.status.in_(OPEN_STATES), GrvTicket.sla_due_at < now)
    elif v == "resolved":
        stmt = stmt.where(GrvTicket.status == "RESOLVED")
    elif v == "closed":
        stmt = stmt.where(GrvTicket.status.in_(DONE_STATES))
    if status:
        stmt = stmt.where(GrvTicket.status.in_([s.strip().upper() for s in status.split(",") if s.strip()]))
    if department_code:
        stmt = stmt.where(GrvTicket.department_code == department_code.upper())
    if category_code:
        stmt = stmt.where(GrvTicket.category_code == category_code.upper())
    if subcategory_code:
        stmt = stmt.where(GrvTicket.id.in_(select(GrvTicketTopic.ticket_id).where(
            GrvTicketTopic.tenant_id == ctx.tenant_id, GrvTicketTopic.subcategory_code == subcategory_code.upper())))
    if asset_code:
        stmt = stmt.where(GrvTicket.id.in_(select(GrvTicketAsset.ticket_id).join(GrvAsset, GrvAsset.id == GrvTicketAsset.asset_id).where(
            GrvAsset.tenant_id == ctx.tenant_id, GrvAsset.code == asset_code.strip().upper())))
    if request_type:
        stmt = stmt.where(await request_type_is(db, ctx.tenant_id, request_type.upper()))
    if ward_id:
        stmt = stmt.where(GrvTicket.ward_id == ward_id)
    if priority:
        stmt = stmt.where(GrvTicket.priority == priority.upper())
    if channel:
        stmt = stmt.where(GrvTicket.channel == channel.upper())
    if mine:
        stmt = stmt.where(GrvTicket.assigned_to == ctx.username)
    if vip:
        stmt = stmt.where(GrvTicket.is_vip.is_(True))
    if repeats:
        stmt = stmt.where(GrvTicket.possible_duplicate_of.is_not(None), GrvTicket.status.in_(OPEN_STATES))
    if reopened:
        stmt = stmt.where(GrvTicket.reopen_count >= (await get_setting(db, ctx.tenant_id, "reopen.flag")).get("ticketTimes", 2))
    if audit:
        stmt = stmt.where(GrvTicket.audit_status == audit.upper())
    if handoff:
        stmt = stmt.where(GrvTicket.status.in_(OPEN_STATES), GrvTicket.id.in_(select(GrvHandoff.ticket_id).where(
            GrvHandoff.tenant_id == ctx.tenant_id, GrvHandoff.status.in_(handoff.upper().split(",")))))
    text = (search or "").strip()
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(GrvTicket.ticket_no.ilike(like), GrvTicket.description.ilike(like), GrvTicket.address.ilike(like),
                              GrvTicket.complainant_name.ilike(like), GrvTicket.mobile.ilike(like), GrvTicket.landmark.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    if v in ("open", "late"):
        order = [GrvTicket.sla_due_at.asc()]
    else:
        order = [GrvTicket.created_at.desc()]
    rows = (await db.execute(stmt.order_by(*order).offset(skip).limit(limit))).scalars().all()
    return page(await describe(db, ctx.tenant_id, list(rows), public=ctx.is_citizen_only), total, skip, limit)


def abilities(ctx: GrvContext, t: GrvTicket, *, pending_extension: bool, window_open: bool, needs_before: bool = False, elsewhere: bool = False,
              can_hand_over: bool = False) -> Dict[str, bool]:
    """What this person may do to this ticket now, so the screen shows only those actions. Elsewhere: another module does the work."""
    open_ = t.status in OPEN_STATES
    manages = ctx.manages(t.department_code)
    member = t.department_code in ctx.departments or bool(ctx.roles & NODAL)
    worker = ctx.username == t.assigned_to or manages
    own = t.citizen_username == ctx.username
    return {
        "handOver": open_ and can_hand_over and not elsewhere and ctx.can("ticket.transfer") and manages,
        "assign": open_ and not elsewhere and ctx.can("ticket.assign") and manages,
        "start": not elsewhere and (t.status in ("ASSIGNED", "REOPENED") or (open_ and needs_before)) and ctx.can("ticket.work") and worker,
        "resolve": open_ and not elsewhere and ctx.can("ticket.work") and worker and not needs_before,
        "setPlace": open_ and ctx.can("ticket.assign") and manages,
        "setTopic": open_ and ctx.can("ticket.transfer") and manages,
        "transfer": open_ and ctx.can("ticket.transfer") and manages,
        "priority": open_ and ctx.can("ticket.priority") and (manages or ctx.can("ticket.view_all")),
        "reject": open_ and ctx.can("ticket.reject"),
        "merge": open_ and ctx.can("ticket.merge") and manages,
        "note": ctx.can("ticket.view") and not ctx.is_citizen_only,
        "requestExtension": open_ and ctx.can("extension.request") and (worker or member) and not pending_extension,
        "decideExtension": pending_extension and ctx.can("extension.decide"),
        "audit": t.status in ("RESOLVED", "CLOSED") and t.audit_status in (None, "DUE") and ctx.can("audit.do") and t.resolved_at is not None,
        "reopenAsStaff": t.status in ("RESOLVED", "CLOSED", "REJECTED") and manages,
        "rate": t.status == "RESOLVED" and t.rating is None and (own or ctx.can("feedback.on_behalf")),
        "reopen": window_open and (own or ctx.can("feedback.on_behalf")),
    }


@router.get("/tickets/{ticket_no}")
async def get_ticket(ticket_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    t = await load_ticket(db, ctx, ticket_no)
    public = ctx.is_citizen_only
    data = (await describe(db, ctx.tenant_id, [t], public=public))[0]
    events = (await db.execute(select(GrvTicketEvent).where(GrvTicketEvent.ticket_id == t.id).order_by(GrvTicketEvent.at))).scalars().all()
    actors = await people(db, [e.actor for e in events])
    def shown_remark(e: GrvTicketEvent) -> Optional[str]:
        # escalation remarks name the officer it moved to: staff see who, the citizen only that it moved up
        if public and e.action == "ESCALATED":
            return "Past its time limit; taken up with a senior officer"
        if public and e.action == "REASSIGNED":  # why it changed hands is between staff
            return None
        return e.remark

    data["timeline"] = [{"action": e.action, "remark": shown_remark(e), "fromStatus": e.from_status, "toStatus": e.to_status, "at": e.at,
                         "internal": e.internal, "actor": None if public else e.actor,
                         "actorName": None if public else (short_name(actors.get(e.actor)) or e.actor)}
                        for e in events if not (public and e.internal)]
    exts = (await db.execute(select(GrvExtension).where(GrvExtension.ticket_id == t.id).order_by(GrvExtension.requested_at))).scalars().all()
    pending = any(e.status == "PENDING" for e in exts)
    if not public:
        data["extensions"] = [{"id": e.id, "hours": e.hours, "reason": e.reason, "status": e.status, "requestedBy": e.requested_by,
                               "requestedAt": e.requested_at, "decidedBy": e.decided_by, "decidedAt": e.decided_at,
                               "decisionRemark": e.decision_remark} for e in exts]
        joined = (await db.execute(select(GrvTicket).where(GrvTicket.merged_into_id == t.id))).scalars().all()
        data["joined"] = [{"ticketNo": j.ticket_no, "complainantName": j.complainant_name, "createdAt": j.created_at} for j in joined]
        if t.status in OPEN_STATES:
            similar = await similar_open(db, ctx.tenant_id, category_code=t.category_code, ward_id=t.ward_id, lat=t.latitude,
                                         lng=t.longitude, text=t.description, exclude_id=t.id,
                                         asset_id=await db.scalar(select(GrvTicketAsset.asset_id).where(GrvTicketAsset.ticket_id == t.id)))
            data["similar"] = [{"ticketNo": s.ticket_no, "status": s.status, "distanceM": d, "createdAt": s.created_at,
                                "description": s.description} for s, d, _ in similar[:5]]
        dept = (await departments(db, ctx.tenant_id)).get(t.department_code)
        if dept:
            team = [dept.officer_username] + loads(dept.field_usernames_json, [])
            names = await people(db, team)
            data["team"] = [{"username": u, "name": short_name(names.get(u)) or u, "isOfficer": u == dept.officer_username}
                            for u in dict.fromkeys(x for x in team if x)]
    window_open = reopen_window(t, await get_setting(db, ctx.tenant_id, "reopen.days"))
    proof = await evidence.photos(db, t)
    on_site = await evidence.on_site(db, t)
    data["evidence"] = await evidence.evidence_view(db, proof, public)
    needs_before = on_site and t.status in OPEN_STATES and evidence.before_photo(proof, t) is None
    if not public:
        centre = (await ward_centres(db, ctx.tenant_id)).get(t.ward_id or "") if t.latitude is None else None
        data["proof"] = {"onSite": on_site, "needsBefore": needs_before,
                         "radiusM": (await get_setting(db, ctx.tenant_id, "evidence")).get("radiusM", 100),
                         "wardLatitude": centre[1] if centre else None, "wardLongitude": centre[0] if centre else None}
    if ctx.can("audit.do") and t.audit_status == "DUE" and t.status in ("RESOLVED", "CLOSED"):
        data["checkMobile"] = t.mobile  # the person checking has to be able to ring; shown to no one else, and only until it is done
    data["guarantee"] = await ticket_guarantee(db, t, public)
    data["petition"] = await ticket_petition(db, ctx, t, public)
    data["canPetition"] = data["petition"] is None and ctx.can("petition.register") and t.status in OPEN_STATES
    if not public:
        data["referral"] = await ticket_referral(db, t)
        data["canRefer"] = ctx.can("referral.manage") and t.status in OPEN_STATES
    h = await handoff_of(db, t)
    data["areaIncidents"] = await area_notices(db, ctx.tenant_id, t.ward_id, t.category_code) if t.status in OPEN_STATES else []
    data["can"] = abilities(ctx, t, pending_extension=pending, window_open=window_open, needs_before=needs_before, elsewhere=bool(h and h.status == WITH_MODULE),
                            can_hand_over=not public and await rule_for(db, t) is not None)
    return data


# ------------------------------------------------------------------------------------------------
# Work on a ticket (G08, G10, G11, G12, G07, G14 by staff)
# ------------------------------------------------------------------------------------------------

def _rebase_due(t: GrvTicket, hours: float) -> None:
    """A new time limit, counted from when the complaint came in (or was last reopened), plus any extra time given."""
    start = t.assigned_at if t.reopen_count and t.assigned_at else t.created_at
    t.sla_hours = hours
    t.sla_due_at = start + datetime.timedelta(hours=hours + (t.extension_hours or 0))


@router.post("/tickets/{ticket_no}/actions")
async def act_on_ticket(ticket_no: str, payload: TicketActionIn, ctx: GrvContext = Depends(grv_context),
                        db: AsyncSession = Depends(get_write_db)):
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    a = payload.action
    remark = (payload.remark or "").strip()
    before = t.status
    depts = await departments(db, ctx.tenant_id)
    cats = await categories(db, ctx.tenant_id)
    if a != "NOTE" and a != "REOPEN" and t.status not in OPEN_STATES:
        raise bad_request("This complaint is no longer open.")
    if a in ("ASSIGN", "START", "RESOLVE"):
        await refuse_if_with_module(db, t)
    message = ""

    if a == "ASSIGN":
        ctx.require("ticket.assign")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can give this complaint to someone.")
        who = (payload.assign_to or "").strip()
        dept = depts.get(t.department_code)
        team = ([dept.officer_username] + loads(dept.field_usernames_json, [])) if dept else []
        if not who:
            raise bad_request("Choose who to give the complaint to.")
        if who not in team and not (ctx.roles & NODAL or ctx.can("ticket.view_all")):
            raise bad_request(f"{who} does not work in this department.")
        if not await db.scalar(select(User.id).where(User.username == who, User.is_active.is_(True))):
            raise bad_request(f"No active account {who} was found.")
        had = t.assigned_to
        if who == had:
            raise bad_request("They already have this complaint. Choose someone else.")
        if had and len(remark) < 5:  # GRV-FR-012: a reason for every reassignment
            raise bad_request("Say why it moves to someone else (5 letters or more).")
        t.assigned_to, t.assigned_at = who, utcnow()
        t.status = "ASSIGNED" if t.status in ("OPEN", "ASSIGNED") else t.status
        names = await people(db, [who, had])
        name = short_name(names.get(who)) or who
        if had:
            add_event(db, ctx, t, "REASSIGNED", f"From {short_name(names.get(had)) or had} to {name}: {remark}", from_status=before,
                      to_status=t.status, data={"from": had, "assignedTo": who, "reason": remark})
            await tell_staff(db, t, had, "REASSIGNED", f"given to {name} instead: {remark}")
        else:
            add_event(db, ctx, t, "ASSIGNED", remark or f"Given to {name}", from_status=before, to_status=t.status, data={"assignedTo": who})
        await tell_staff(db, t, who, "ASSIGNED", f"given to you, to be fixed by {ist_text(t.sla_due_at)}.")
        message = f"Given to {name}"

    elif a == "START":
        ctx.require("ticket.work")
        if ctx.username != t.assigned_to and not ctx.manages(t.department_code):
            raise bad_request("Only the person the complaint is given to can start the work.")
        needs_photo = await evidence.on_site(db, t) and evidence.before_photo(await evidence.photos(db, t), t) is None
        if t.status not in ("ASSIGNED", "REOPENED", "OPEN") and not needs_photo:
            raise bad_request("The work has already started.")
        proof = {}
        if needs_photo:
            photo = await evidence.add_photo(db, ctx, t, "BEFORE", payload)
            proof = {"photoRef": photo.photo_ref, "latitude": photo.latitude, "longitude": photo.longitude, "distanceM": photo.distance_m}
        if t.status == "IN_PROGRESS":  # begun before photos were asked for: only the photo was missing
            add_event(db, ctx, t, "PHOTO_BEFORE", remark or None, data=proof, internal=True)
            message = "Photo from before the work added"
        else:
            t.status = "IN_PROGRESS"
            add_event(db, ctx, t, "STARTED", remark or None, from_status=before, to_status="IN_PROGRESS", data=proof or None)
            await tell_citizen(db, t, "STARTED", "the work has started.", "పని ప్రారంభమైంది.")
            message = "Work started"

    elif a == "RESOLVE":
        ctx.require("ticket.work")
        if ctx.username != t.assigned_to and not ctx.manages(t.department_code):
            raise bad_request("Only the person the complaint is given to can mark it fixed.")
        if len(remark) < 5:
            raise bad_request("Say what was done (5 letters or more). The citizen reads it.")
        if not payload.photo_ref:
            raise bad_request("Attach a photo of the work done: it is the proof the citizen and the quality check see.")
        photo = await evidence.add_photo(db, ctx, t, "AFTER", payload)
        await mark_fixed(db, ctx, t, remark, payload.photo_ref, payload.latitude, payload.longitude, photo.distance_m)
        message = "Marked fixed"

    elif a == "SET_PLACE":  # the citizen pinned the wrong spot, or gave only a ward: without this the photo check could never pass
        ctx.require("ticket.assign")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can correct the place.")
        if payload.latitude is None or payload.longitude is None:
            raise bad_request("Mark the right place on the map.")
        if len(remark) < 5:
            raise bad_request("Say why the place is changed (5 letters or more).")
        old = {"latitude": t.latitude, "longitude": t.longitude, "wardId": t.ward_id}
        t.latitude, t.longitude = payload.latitude, payload.longitude
        ward_id, source = await ward_at(db, ctx.tenant_id, payload.latitude, payload.longitude)
        if ward_id and ward_id != t.ward_id:
            t.ward_id, t.ward_source = ward_id, source
            t.zone_id = (await ward_maps(db, ctx.tenant_id)).get(ward_id, {}).get("zoneId")
        add_event(db, ctx, t, "PLACE_CORRECTED", remark, internal=True,
                  data={"from": old, "to": {"latitude": t.latitude, "longitude": t.longitude, "wardId": t.ward_id}})
        await send_change(db, t, f"Place corrected: {remark}", place=True)
        if t.assigned_to != ctx.username:
            await tell_staff(db, t, t.assigned_to, "PLACE_CORRECTED", f"its place was corrected: {remark}")
        message = "Place corrected"

    elif a == "SET_TOPIC":  # the same kind of complaint and the same team; only the closer description, and with it the time limit
        ctx.require("ticket.transfer")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can change what the complaint is about.")
        cat = cats.get(t.category_code)
        if cat is None or not payload.subcategory_code:
            raise bad_request("Choose what it is, more closely, from the list.")
        sub = await choose_sub(db, cat, payload.subcategory_code, "")
        old_due = t.sla_due_at
        await set_topic(db, t, sub, chosen=True)
        _rebase_due(t, await ticket_hours(db, t, cat, t.priority))
        await follow_topic(db, t, sub.name_en)
        add_event(db, ctx, t, "SORTED", sub.name_en + (f": {remark}" if remark else ""), internal=True,
                  data={"subcategory": sub.code, "dueBefore": old_due, "dueNow": t.sla_due_at})
        if t.sla_due_at != old_due:
            await tell_staff(db, t, t.assigned_to, "SORTED", f"now \u201c{sub.name_en}\u201d; to be fixed by {ist_text(t.sla_due_at)}.")
        message = f"Now \u201c{sub.name_en}\u201d"

    elif a == "TRANSFER":
        ctx.require("ticket.transfer")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can send this complaint to another department.")
        target = depts.get((payload.department_code or "").upper())
        if target is None or not target.is_active:
            raise bad_request("Choose the department to send it to.")
        if target.code == t.department_code and (payload.category_code or "").upper() in ("", t.category_code):
            raise bad_request("It is already with that department.")
        if len(remark) < 5:
            raise bad_request("Say why it belongs to the other department (5 letters or more).")
        cat = cats.get((payload.category_code or "").upper())
        if cat is None:
            cat = next((c for c in cats.values() if c.department_code == target.code and c.is_active), None)
        if cat is None or cat.department_code != target.code:
            raise bad_request(f"Choose what the complaint is about, from {target.name_en}'s list.")
        wards = await ward_maps(db, ctx.tenant_id)
        old = depts.get(t.department_code)
        sub = await choose_sub(db, cat, payload.subcategory_code, t.description)
        t.department_code, t.category_code, t.auto_classified = target.code, cat.code, False
        await set_topic(db, t, sub, chosen=bool(payload.subcategory_code))
        _rebase_due(t, await ticket_hours(db, t, cat, t.priority))  # the new department's time limit
        t.assigned_to = route(target, wards.get(t.ward_id or "", {}).get("wardNumber"))
        t.assigned_at = utcnow() if t.assigned_to else None
        t.status = "ASSIGNED" if t.assigned_to else "OPEN"
        t.escalation_level, t.escalated_to = 0, None
        await follow_topic(db, t, f"sent to {target.name_en}: {remark}")
        add_event(db, ctx, t, "TRANSFERRED", remark, from_status=before, to_status=t.status,
                  data={"from": old.code if old else None, "to": target.code, "category": cat.code, "assignedTo": t.assigned_to,
                        "dueNow": t.sla_due_at})
        await tell_staff(db, t, t.assigned_to, "TRANSFERRED_IN", f"sent to your department from {old.name_en if old else 'another department'}: {remark}")
        await tell_citizen(db, t, "TRANSFERRED", f"sent to {target.name_en}, who handle this.", f"{target.name_te}కు పంపబడింది.")
        message = f"Sent to {target.name_en}"

    elif a == "SET_PRIORITY":
        ctx.require("ticket.priority")
        if not (ctx.manages(t.department_code) or ctx.can("ticket.view_all")):
            raise bad_request("Only the department's officer or the grievance cell can change the priority.")
        new_priority = payload.priority or t.priority
        if payload.is_vip:
            if not (payload.vip_reference or t.vip_reference or "").strip():
                raise bad_request("Say who referred the complaint (for example the ward councillor).")
            vip_priority = await get_setting(db, ctx.tenant_id, "vip.priority")
            if PRIORITY_RANK.get(vip_priority, 0) > PRIORITY_RANK.get(new_priority, 0):
                new_priority = vip_priority
        if payload.is_vip is not None:
            t.is_vip = payload.is_vip
            t.vip_reference = (payload.vip_reference or t.vip_reference or "").strip() or None if payload.is_vip else None
            if not payload.is_vip:
                await unrefer(db, ctx.tenant_id, t.id)
        old_due = t.sla_due_at
        cat = cats.get(t.category_code)
        if cat and new_priority != t.priority:
            _rebase_due(t, await ticket_hours(db, t, cat, new_priority))
        t.priority = new_priority
        if t.sla_due_at != old_due:
            await send_change(db, t, f"Priority now {new_priority.lower()}")
        add_event(db, ctx, t, "PRIORITY", remark or None, data={"priority": t.priority, "isVip": t.is_vip,
                                                                "vipReference": t.vip_reference, "dueBefore": old_due, "dueNow": t.sla_due_at},
                  internal=True)
        if t.sla_due_at != old_due:
            await tell_staff(db, t, t.assigned_to, "PRIORITY", f"priority now {t.priority.lower()}; to be fixed by {ist_text(t.sla_due_at)}.")
        message = f"Priority {t.priority.lower()}"

    elif a == "REJECT":
        ctx.require("ticket.reject")
        if len(remark) < 10:
            raise bad_request("Say why this is not a complaint the city can act on (10 letters or more). The citizen reads it.")
        await withdraw(db, t, f"closed without action: {remark}")
        t.status, t.closed_at, t.close_reason = "REJECTED", utcnow(), "REJECTED"
        add_event(db, ctx, t, "REJECTED", remark, from_status=before, to_status="REJECTED")
        await tell_citizen(db, t, "REJECTED", f"closed without action: {remark}", f"చర్య లేకుండా మూసివేయబడింది: {remark}")
        message = "Closed without action"

    elif a == "MERGE":
        ctx.require("ticket.merge")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can join complaints.")
        into = await db.scalar(select(GrvTicket).where(GrvTicket.tenant_id == ctx.tenant_id,
                                                       GrvTicket.ticket_no == (payload.into_ticket_no or "").strip().upper()))
        if into is None or into.id == t.id:
            raise bad_request("Enter the number of the other complaint about the same problem.")
        if into.status not in OPEN_STATES + ("RESOLVED",):
            raise bad_request(f"{into.ticket_no} is closed; it cannot take another complaint.")
        if into.merged_into_id:
            raise bad_request(f"{into.ticket_no} was itself joined to another complaint.")
        await withdraw(db, t, f"the same problem as {into.ticket_no}")
        t.status, t.merged_into_id, t.closed_at, t.close_reason = "MERGED", into.id, utcnow(), "MERGED"
        for child in (await db.execute(select(GrvTicket).where(GrvTicket.merged_into_id == t.id))).scalars().all():
            child.merged_into_id = into.id
        add_event(db, ctx, t, "MERGED", remark or f"Same problem as {into.ticket_no}", from_status=before, to_status="MERGED",
                  data={"into": into.ticket_no})
        add_event(db, ctx, into, "JOINED", f"{t.ticket_no} ({t.complainant_name or 'a citizen'}) reported the same problem", internal=True)
        await tell_citizen(db, t, "MERGED", f"the same problem is already being fixed as {into.ticket_no}. You will be told when it is fixed.",
                           f"ఇదే సమస్య {into.ticket_no}గా పరిష్కారంలో ఉంది. పూర్తయినప్పుడు మీకు తెలియజేస్తాం.")
        message = f"Joined to {into.ticket_no}"

    elif a == "HAND_OVER":
        ctx.require("ticket.transfer")
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can hand this over.")
        if await rule_for(db, t) is None:
            raise bad_request("No other module takes this kind of complaint.")
        h = await hand_over(db, t, payload.subject_no)
        if h.status != WITH_MODULE:
            raise bad_request(f"{payload.subject_no.strip()} was not found. Check the number and try again." if (payload.subject_no or "").strip()
                              else "Enter the number it is about.")
        message = f"Handed over as {h.module_ref}"

    elif a == "NOTE":
        ctx.require("ticket.view")
        if ctx.is_citizen_only:
            raise bad_request("Notes are for staff.")
        if len(remark) < 3:
            raise bad_request("Write the note (3 letters or more).")
        add_event(db, ctx, t, "NOTE", remark, internal=True)
        message = "Note added"

    elif a == "REOPEN":
        if not ctx.manages(t.department_code):
            raise bad_request("Only the department's officer or the grievance cell can reopen a complaint.")
        if t.status not in ("RESOLVED", "CLOSED", "REJECTED"):
            raise bad_request("Only a complaint marked fixed, or closed without action, can be reopened.")
        if len(remark) < 5:
            raise bad_request("Say why it is reopened (5 letters or more).")
        await reopen(db, ctx, t, remark, "STAFF")
        message = "Reopened"

    if a in ("REJECT", "MERGE"):
        await settle_guarantee(db, ctx, t)
    await db.commit()
    return {"message": message, "ticketNo": t.ticket_no, "status": t.status}


# ------------------------------------------------------------------------------------------------
# More time (G13)
# ------------------------------------------------------------------------------------------------

def extension_dict(e: GrvExtension, t: GrvTicket, names: Dict[str, str]) -> Dict:
    return {"id": e.id, "ticketNo": t.ticket_no, "categoryCode": t.category_code, "departmentCode": t.department_code,
            "description": t.description, "slaDueAt": t.sla_due_at, "hours": e.hours, "reason": e.reason, "status": e.status,
            "requestedBy": e.requested_by, "requestedByName": short_name(names.get(e.requested_by)) or e.requested_by,
            "requestedAt": e.requested_at, "decidedBy": e.decided_by, "decidedAt": e.decided_at, "decisionRemark": e.decision_remark}


@router.post("/tickets/{ticket_no}/extensions", status_code=201)
async def request_extension(ticket_no: str, payload: ExtensionIn, ctx: GrvContext = Depends(grv_context),
                            db: AsyncSession = Depends(get_write_db)):
    ctx.require("extension.request")
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.status not in OPEN_STATES:
        raise bad_request("This complaint is no longer open.")
    if ctx.username != t.assigned_to and t.department_code not in ctx.departments:
        raise bad_request("Only the people working on this complaint can ask for more time.")
    rule = await get_setting(db, ctx.tenant_id, "extension")
    if payload.hours > float(rule.get("maxHours", 168)):
        raise bad_request(f"One request can ask for at most {rule.get('maxHours')} hours.")
    exts = (await db.execute(select(GrvExtension).where(GrvExtension.ticket_id == t.id))).scalars().all()
    if any(e.status == "PENDING" for e in exts):
        raise conflict("A request for more time is already waiting for a decision.")
    if sum(1 for e in exts if e.status == "APPROVED") >= int(rule.get("maxCount", 2)):
        raise bad_request(f"This complaint has already had {rule.get('maxCount')} extensions; no more can be given.")
    e = GrvExtension(tenant_id=ctx.tenant_id, ticket_id=t.id, hours=payload.hours, reason=payload.reason.strip(), requested_by=ctx.username)
    db.add(e)
    await db.flush()
    add_event(db, ctx, t, "MORE_TIME_ASKED", f"{payload.hours:g} hours: {payload.reason.strip()}", internal=True,
              data={"extensionId": e.id})
    for who in await nodal_officers(db, ctx.tenant_id):
        await tell_staff(db, t, who, "EXTENSION_ASKED", f"{payload.hours:g} more hours asked: {payload.reason.strip()}")
    await db.commit()
    names = await people(db, [ctx.username])
    return extension_dict(e, t, names)


@router.get("/extensions")
async def list_extensions(status: Optional[str] = Query("PENDING"), search: Optional[str] = Query(None),
                          skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    if not ctx.can("extension.decide"):
        ctx.require("extension.request")
    stmt = select(GrvExtension, GrvTicket).join(GrvTicket, GrvTicket.id == GrvExtension.ticket_id).where(
        GrvExtension.tenant_id == ctx.tenant_id)
    if not ctx.can("extension.decide"):
        stmt = stmt.where(GrvExtension.requested_by == ctx.username)
    if status:
        stmt = stmt.where(GrvExtension.status.in_([s.strip().upper() for s in status.split(",") if s.strip()]))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvTicket.ticket_no.ilike(like), GrvExtension.reason.ilike(like), GrvTicket.description.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvExtension.requested_at.desc()).offset(skip).limit(limit))).all()
    names = await people(db, [e.requested_by for e, _ in rows])
    return page([extension_dict(e, t, names) for e, t in rows], total, skip, limit)


@router.post("/extensions/{extension_id}/decide")
async def decide_extension(extension_id: str, payload: DecisionIn, ctx: GrvContext = Depends(grv_context),
                           db: AsyncSession = Depends(get_write_db)):
    ctx.require("extension.decide")
    e = await db.scalar(select(GrvExtension).where(GrvExtension.id == extension_id, GrvExtension.tenant_id == ctx.tenant_id)
                        .with_for_update())
    if e is None:
        raise not_found("That request for more time was not found.")
    if e.status != "PENDING":
        raise bad_request("This request has already been decided.")
    if e.requested_by == ctx.username:
        raise bad_request("A second person must decide a request for more time.")
    t = await db.get(GrvTicket, e.ticket_id)
    remark = (payload.remark or "").strip()
    if payload.decision == "REJECT" and len(remark) < 3:
        raise bad_request("Say why the extra time is not given.")
    e.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    e.decided_by, e.decided_at, e.decision_remark = ctx.username, utcnow(), remark or None
    if e.status == "APPROVED" and t.status in OPEN_STATES:
        t.sla_due_at = t.sla_due_at + datetime.timedelta(hours=e.hours)
        t.extension_hours = (t.extension_hours or 0) + e.hours
        await send_change(db, t, f"{e.hours:g} more hours given")
        add_event(db, ctx, t, "MORE_TIME_GIVEN", f"{e.hours:g} more hours" + (f": {remark}" if remark else ""), data={"dueNow": t.sla_due_at})
        await tell_citizen(db, t, "EXTENDED", f"needs more time. It is now to be fixed by {ist_text(t.sla_due_at)}.",
                           f"మరింత సమయం అవసరం. కొత్త గడువు {ist_text(t.sla_due_at)}.")
    else:
        add_event(db, ctx, t, "MORE_TIME_REFUSED", remark or None, internal=True)
    await tell_staff(db, t, e.requested_by, "EXTENSION_DECIDED", f"more time {'given' if e.status == 'APPROVED' else 'refused'}.")
    await db.commit()
    return {"message": "More time given" if e.status == "APPROVED" else "More time refused", "status": e.status,
            "ticketNo": t.ticket_no, "slaDueAt": t.sla_due_at}


# ------------------------------------------------------------------------------------------------
# The citizen's rating and reopening (G17, G14), and the quality check (G16)
# ------------------------------------------------------------------------------------------------

@router.post("/tickets/{ticket_no}/feedback")
async def give_feedback(ticket_no: str, payload: FeedbackIn, ctx: GrvContext = Depends(grv_context),
                        db: AsyncSession = Depends(get_write_db)):
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.citizen_username != ctx.username:
        ctx.require("feedback.on_behalf")
    if t.status != "RESOLVED" or t.rating is not None:
        raise bad_request("Only a complaint marked fixed and not yet rated can be rated.")
    t.rating, t.feedback, t.feedback_at = HAPPINESS[payload.level], (payload.comment or "").strip() or None, utcnow()
    t.status, t.closed_at, t.close_reason = "CLOSED", utcnow(), "RATED"
    if payload.level == "UNHAPPY" and t.audit_status is None:  # fixed, but the citizen is not happy: always checked
        t.audit_status = "DUE"
    await send_change(db, t, answer="FIXED")
    add_event(db, ctx, t, "RATED", payload.level.capitalize() + (f": {t.feedback}" if t.feedback else ""), from_status="RESOLVED",
              to_status="CLOSED", data={"level": payload.level, "onBehalf": t.citizen_username != ctx.username})
    await db.commit()
    return {"message": "Thank you. The complaint is closed.", "ticketNo": t.ticket_no, "status": t.status}


@router.post("/tickets/{ticket_no}/reopen")
async def reopen_ticket(ticket_no: str, payload: ReopenIn, ctx: GrvContext = Depends(grv_context),
                        db: AsyncSession = Depends(get_write_db)):
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.citizen_username != ctx.username:
        ctx.require("feedback.on_behalf")
    await check_reopen(db, t)
    await reopen(db, ctx, t, payload.reason.strip(), "CITIZEN")
    await db.commit()
    return {"message": "Reopened", "ticketNo": t.ticket_no, "status": t.status, "slaDueAt": t.sla_due_at}


@router.post("/tickets/{ticket_no}/audit")
async def audit_ticket(ticket_no: str, payload: AuditIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("audit.do")
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.status not in ("RESOLVED", "CLOSED") or not t.resolved_at or t.audit_status not in (None, "DUE"):
        raise bad_request("Only a fixed complaint that has not been checked can be checked.")
    if t.resolved_by == ctx.username:
        raise bad_request("Someone other than the person who fixed it must check the work.")
    remark = (payload.remark or "").strip()
    how = "phone call" if payload.method == "CALL" else "visit"
    if payload.result == "NO_ANSWER":
        if payload.method != "CALL":
            raise bad_request("\u201cNo answer\u201d is for a phone call. After a visit, say whether the work is good.")
        await record_check(db, ctx, t, payload.method, payload.result, remark or None)
        t.audit_status = "DUE"
        add_event(db, ctx, t, "CHECKED", "No answer to the phone call" + (f": {remark}" if remark else ""), internal=True)
        await db.commit()
        return {"message": "No answer recorded; the check stays on the list", "ticketNo": t.ticket_no, "status": t.status}
    if len(remark) < 3:
        raise bad_request("Say what you found (3 letters or more).")
    await record_check(db, ctx, t, payload.method, payload.result, remark)
    t.audit_status, t.audit_remark, t.audited_by, t.audited_at = payload.result, remark, ctx.username, utcnow()
    add_event(db, ctx, t, "CHECKED", f"{'Passed' if payload.result == 'PASSED' else 'Failed'}, by {how}: {remark}", internal=True)
    if payload.result == "FAILED":
        await reopen(db, ctx, t, f"Quality check found it not fixed: {remark}", "CHECK")
        t.audit_status = "FAILED"
    await db.commit()
    return {"message": "Check recorded" if payload.result == "PASSED" else "Check failed; the complaint is reopened",
            "ticketNo": t.ticket_no, "status": t.status}


# ------------------------------------------------------------------------------------------------
# Escalation and automatic closing (G15)
# ------------------------------------------------------------------------------------------------

async def remind_before_limit(db: AsyncSession, tenant_id: str, depts: Dict[str, GrvDepartment], now: datetime.datetime) -> int:
    """GRV-FR-015: one reminder to whoever has the complaint (else the department's officer) shortly before its time limit; one more
    if the limit is moved by extra time, a new priority or a reopening."""
    rule = await get_setting(db, tenant_id, "reminder")
    most = float(rule["hoursBefore"])
    soon = (await db.execute(select(GrvTicket).where(GrvTicket.tenant_id == tenant_id, GrvTicket.status.in_(OPEN_STATES),
                                                     GrvTicket.sla_due_at >= now,
                                                     GrvTicket.sla_due_at <= now + datetime.timedelta(hours=most)))).scalars().all()
    sent = 0
    for t in soon:
        before = min(float(t.sla_hours or 0) * float(rule["sharePercent"]) / 100, most)
        if t.sla_due_at - now > datetime.timedelta(hours=before):
            continue
        dept = depts.get(t.department_code)
        who = t.assigned_to or (dept.officer_username if dept else None)
        if who and await notify(db, tenant_id, recipient=who, template="DUE_SOON", ticket_no=t.ticket_no, channel="IN_APP",
                                message_en=f"Complaint {t.ticket_no}: to be fixed by {ist_text(t.sla_due_at)}, soon.",
                                dedupe_key=f"grv-soon:{t.id}:{t.sla_due_at:%Y%m%d%H%M}"):
            sent += 1
    return sent


async def run_jobs(db: AsyncSession, tenant_id: str, actor: str = "system") -> Dict[str, int]:
    """Whoever has a complaint is reminded before its time limit; late ones move up their department's chain, one level each further
    time limit; ones past the services guarantee law's limit are recorded with their penalty; a fixed complaint the citizen has
    not answered about is closed after the set days; last month's random sample for quality checks is drawn once;
    hotspots are looked for once a day; the committee's report is made when a month has ended. Safe to run as often as wanted."""
    now = utcnow()
    depts = await departments(db, tenant_id)
    rules = await kind_rules(db, tenant_id)
    escalated = 0
    late = (await db.execute(select(GrvTicket).where(GrvTicket.tenant_id == tenant_id, GrvTicket.status.in_(OPEN_STATES),
                                                     GrvTicket.sla_due_at < now))).scalars().all()
    for t in late:
        chain = chain_of(depts.get(t.department_code), rules.get(t.category_code))
        period = datetime.timedelta(hours=max(float(t.sla_hours or 0), 1.0))
        while t.escalation_level < len(chain) and now > t.sla_due_at + period * t.escalation_level:
            target = chain[t.escalation_level]
            t.escalation_level += 1
            if target == t.escalated_to or (t.assigned_to in chain and chain.index(target) <= chain.index(t.assigned_to)):
                continue  # the person already holding it, or someone below them: go straight to the next level when it is due
            t.escalated_to = target
            await send_change(db, t, f"Late; the grievance desk has taken it up with {target}", level=t.escalation_level)
            hours_late = int((now - t.sla_due_at).total_seconds() // 3600)
            add_event(db, actor, t, "ESCALATED", f"Past its time limit by {hours_late} hours; taken up with {target} (level {t.escalation_level})",
                      data={"level": t.escalation_level, "to": target})
            await notify(db, tenant_id, recipient=target, template="ESCALATED", ticket_no=t.ticket_no, channel="EMAIL",
                         dedupe_key=f"grv-esc:{t.id}:{t.reopen_count}:{t.escalation_level}",
                         message_en=f"Complaint {t.ticket_no} is past its time limit by {hours_late} hours and is now with you (level {t.escalation_level}).")
            if t.escalation_level == 1:
                await tell_citizen(db, t, "ESCALATED", "is late and has been taken up with a senior officer.",
                                   "గడువు దాటింది, సీనియర్ అధికారికి పంపబడింది.")
            escalated += 1
    reminded = await remind_before_limit(db, tenant_id, depts, now)
    past_law = await run_guarantee(db, tenant_id, actor)
    days = await get_setting(db, tenant_id, "autoClose.days")
    cutoff = now - datetime.timedelta(days=float(days))
    closed = 0
    for t in (await db.execute(select(GrvTicket).where(GrvTicket.tenant_id == tenant_id, GrvTicket.status == "RESOLVED",
                                                       GrvTicket.resolved_at < cutoff))).scalars().all():
        t.status, t.closed_at, t.close_reason = "CLOSED", now, "NO_RESPONSE"
        await send_change(db, t, answer="NO_ANSWER")
        add_event(db, actor, t, "CLOSED", f"Closed without feedback: no answer within {days} days of being fixed", from_status="RESOLVED", to_status="CLOSED")
        closed += 1
    sampled = await draw_last_month(db, tenant_id, actor)
    letters = await remind_letters(db, tenant_id)
    hearings = await remind_petitions(db, tenant_id)
    from .hotspots import look_once_a_day
    hotspots = await look_once_a_day(db, tenant_id)
    from .governance import make_reports
    reports = await make_reports(db, tenant_id)
    await db.commit()
    from .rti import run_rti_jobs  # RTI deadlines run on the same timer
    return {"escalated": escalated, "closed": closed, "sampled": sampled, "reminded": reminded, "pastLaw": past_law, "lettersDue": letters, "petitionReminders": hearings, "hotspots": hotspots, "committeeReports": reports, **(await run_rti_jobs(db, tenant_id, actor))}


@router.post("/jobs/run")
async def run_jobs_now(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("jobs.run")
    result = await run_jobs(db, ctx.tenant_id, actor=ctx.username)
    return {"message": f"{result['escalated']} escalated, {result['closed']} closed", **result}
