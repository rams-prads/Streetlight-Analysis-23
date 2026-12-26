"""
Shared plumbing for the Grievance API: request context (tenant, user, departments the user works in), permissions,
settings, ticket numbers, history, notifications through the stand-in sender, ward lookup from a location, and the
ticket as the screens see it.
"""
import datetime
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.auth import get_current_tenant, get_current_user
from app.core.permission_overrides import get_overrides
from app.db.gis_models import GisGeometry
from app.db.grv_models import (
    GrvCategory, GrvCounter, GrvDepartment, GrvNotification, GrvRtiUnit, GrvSetting, GrvTicket, GrvTicketEvent, utcnow,
)
from app.db.models import User, Ward, Zone
from app.db.session import get_read_db

logger = logging.getLogger("urban-grv")

# ------------------------------------------------------------------------------------------------
# Roles and permissions
# ------------------------------------------------------------------------------------------------

ADMIN = {"super_admin", "system_admin"}
COMMISSIONER = {"commissioner"}
NODAL = {"grievance_officer"}  # the city's grievance cell: triage, routing, extensions, quality checks
INTAKE = {"csc_operator", "call_centre_agent"}
# Department roles. Being named as a department's officer or field staff (grv_departments) gives the same rights,
# whatever the person's role, through the two marker roles below.
DEPT_OFFICER_MARK = "_grv_dept_officer"
DEPT_FIELD_MARK = "_grv_dept_field"
OFFICER = {"water_officer", "revenue_officer", "engineering_officer", "health_officer", "town_planner", DEPT_OFFICER_MARK}
FIELD = {"water_field_staff", "revenue_inspector", "sanitary_inspector", "assistant_engineer", DEPT_FIELD_MARK}
CITIZEN = {"citizen"}
# RTI: being named on an RTI unit (grv_rti_units) as its PIO, an assistant PIO or its first appellate authority gives these.
PIO = {"_rti_pio"}
APIO = {"_rti_apio"}
APPELLATE = {"_rti_appellate"}
STAFF = ADMIN | COMMISSIONER | NODAL | INTAKE | OFFICER | FIELD
CITY_WIDE = ADMIN | COMMISSIONER | NODAL

PERMISSIONS: Dict[str, Set[str]] = {
    "ticket.create": STAFF | CITIZEN,
    "ticket.view": STAFF,
    "ticket.view_all": CITY_WIDE,
    "ticket.assign": NODAL | OFFICER,
    "ticket.transfer": NODAL | OFFICER,
    "ticket.priority": NODAL | OFFICER | COMMISSIONER,
    "ticket.reject": NODAL,
    "ticket.merge": NODAL | OFFICER,
    "ticket.work": NODAL | OFFICER | FIELD,
    "extension.request": OFFICER | FIELD,
    "extension.decide": NODAL | COMMISSIONER,
    "audit.do": NODAL | COMMISSIONER,
    "feedback.on_behalf": NODAL | INTAKE,
    "guarantee.view": CITY_WIDE | OFFICER,
    "guarantee.decide": NODAL | COMMISSIONER,
    "dashboard.view": CITY_WIDE | OFFICER,
    "settings.manage": NODAL,
    "asset.manage": NODAL | OFFICER,
    "petition.view": STAFF,
    "petition.register": INTAKE | NODAL,
    "petition.days": NODAL | COMMISSIONER,
    "petition.review": NODAL | COMMISSIONER,
    "referral.view": CITY_WIDE | INTAKE,
    "referral.manage": NODAL,
    "log.view": NODAL | COMMISSIONER,
    "jobs.run": NODAL | COMMISSIONER,
    "citizen.self": CITIZEN,
    "status.find": INTAKE | CITY_WIDE,
    "chat.ask": CITIZEN,
    "governance.view": CITY_WIDE,
    "governance.report": NODAL,
    "feedback.give": CITIZEN,
    "feedback.counter": INTAKE | NODAL,
    "hotspot.view": CITY_WIDE | OFFICER | FIELD,
    "hotspot.act": NODAL | OFFICER,
    "suggestion.view": CITY_WIDE | OFFICER,
    "survey.manage": ADMIN | NODAL,
    "survey.view": CITY_WIDE | OFFICER,
    "survey.ask": NODAL | INTAKE | FIELD,
    "survey.answer": CITIZEN,
    "knowledge.manage": ADMIN | NODAL | OFFICER,
    # Right to Information (GRV-G20..G25); NODAL is the corporation's RTI cell
    "rti.apply": CITIZEN | INTAKE | NODAL | APIO,
    "rti.view": NODAL | COMMISSIONER | PIO | APIO | APPELLATE,
    "rti.view_all": NODAL | COMMISSIONER,
    "rti.route": NODAL | PIO,
    "rti.reply": PIO,
    "rti.input": NODAL | OFFICER,
    "rti.fee_record": INTAKE | NODAL | APIO | PIO,
    "rti.appeal_decide": APPELLATE,
    "rti.sic_record": NODAL,
    "rti.returns": NODAL | COMMISSIONER,
    "rti.returns_file": NODAL,
    "rti.disclosure_manage": NODAL | PIO,
    "rti.units_manage": NODAL,
}

OPEN_STATES = ("OPEN", "ASSIGNED", "IN_PROGRESS", "REOPENED")
DONE_STATES = ("CLOSED", "MERGED", "REJECTED")
CHANNELS = ["PORTAL", "APP", "WALK_IN", "CALL_CENTRE", "WHATSAPP", "EMAIL", "LETTER", "SOCIAL_MEDIA"]


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


@dataclass
class GrvContext:
    tenant_id: str
    sub_tenant_id: Optional[str]
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str]
    officer_of: Set[str] = field(default_factory=set)  # department codes where this person receives complaints
    field_of: Set[str] = field(default_factory=set)  # department codes where this person is field staff
    pio_of: Set[str] = field(default_factory=set)  # RTI unit codes where this person is the PIO
    apio_of: Set[str] = field(default_factory=set)
    appellate_of: Set[str] = field(default_factory=set)
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def effective_roles(self) -> Set[str]:
        marks = ({DEPT_OFFICER_MARK} if self.officer_of else set()) | ({DEPT_FIELD_MARK} if self.field_of else set())
        marks |= (PIO if self.pio_of else set()) | (APIO if self.apio_of else set()) | (APPELLATE if self.appellate_of else set())
        return self.roles | marks

    def can(self, permission: str) -> bool:
        if self.roles & ADMIN:
            return True
        overrides = self.extra.get("overrides", {}).get(permission, {})
        defaults = PERMISSIONS.get(permission, set())
        for role in self.effective_roles:
            if role in overrides:
                if overrides[role]:
                    return True
            elif role in defaults:
                return True
        return False

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail=f"Your role does not allow this ({permission}). Ask the grievance cell for access.")

    @property
    def city_wide(self) -> bool:
        return self.can("ticket.view_all")

    @property
    def is_citizen_only(self) -> bool:
        return (bool(self.roles) and self.roles <= CITIZEN and not self.officer_of and not self.field_of
                and not (self.pio_of or self.apio_of or self.appellate_of))

    @property
    def departments(self) -> Set[str]:
        return self.officer_of | self.field_of

    def ticket_filter(self):
        """SQL condition limiting tickets to the ones this person may see."""
        if self.city_wide:
            return true()
        if self.is_citizen_only or not self.can("ticket.view"):
            return GrvTicket.citizen_username == self.username
        conds = [GrvTicket.assigned_to == self.username, GrvTicket.created_by == self.username, GrvTicket.escalated_to == self.username]
        if self.departments:
            conds.append(GrvTicket.department_code.in_(sorted(self.departments)))
        return or_(*conds)

    def may_see(self, t: GrvTicket) -> bool:
        if self.city_wide:
            return True
        if self.is_citizen_only or not self.can("ticket.view"):
            return t.citizen_username == self.username
        return (t.department_code in self.departments or self.username in (t.assigned_to, t.created_by, t.escalated_to))

    def manages(self, department_code: str) -> bool:
        """May assign, transfer and set priority for this department's tickets."""
        return bool(self.roles & (ADMIN | NODAL)) or department_code in self.officer_of


async def grv_context(
    request: Request,
    tenant_id: str = Depends(get_current_tenant),
    user: Dict = Depends(get_current_user),
    x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID"),
    db: AsyncSession = Depends(get_read_db),
) -> GrvContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = GrvContext(tenant_id=tenant_id, sub_tenant_id=(x_sub_tenant_id or "").strip().upper() or None, user=user,
                     username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "GRV")
    for d in (await db.execute(select(GrvDepartment).where(GrvDepartment.tenant_id == tenant_id))).scalars().all():
        if d.officer_username == username:
            ctx.officer_of.add(d.code)
        if username in loads(d.field_usernames_json, []):
            ctx.field_of.add(d.code)
    for u in (await db.execute(select(GrvRtiUnit).where(GrvRtiUnit.tenant_id == tenant_id, GrvRtiUnit.is_active.is_(True)))).scalars().all():
        if u.pio_username == username:
            ctx.pio_of.add(u.code)
        if username in loads(u.apio_usernames_json, []):
            ctx.apio_of.add(u.code)
        if u.appellate_username == username:
            ctx.appellate_of.add(u.code)
    return ctx


# ------------------------------------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------------------------------------

DEFAULT_SETTINGS: Dict[str, Any] = {
    "priority.slaFactor": {"NORMAL": 1.0, "HIGH": 0.5, "URGENT": 0.25},
    "vip.priority": "URGENT",
    "duplicate": {"radiusM": 150, "days": 7, "textSimilarity": 0.5},
    "reopen.days": 7,
    "reopen.flag": {"ticketTimes": 2, "officerTimes": 3, "categoryTimes": 5, "days": 90},
    "autoClose.days": 7,
    "audit": {"samplePercent": 10, "sampleMinimum": 5},
    "evidence": {"radiusM": 100},
    "evidence.officeKinds": [],
    "extension": {"maxHours": 168, "maxCount": 2},
    "reminder": {"sharePercent": 25, "hoursBefore": 24},
    "referral": {"letterDays": 30},
    "petition": {"reportDays": 7, "seats": 40, "minutesEach": 10},
    "knowledge": {"reviewMonths": 6},
    "survey": {"leastAnswers": 5},
    "governance": {"ackHours": 1, "leagueLeast": 5},
    "happiness": {"transaction": 50, "quality": 25, "perception": 25, "leastAnswers": 5, "surveyMonths": 12},
    "hotspot": {"days": 60, "radiusM": 150, "placeTimes": 4, "assetTimes": 3, "quietDays": 30},
    "handoff.modules": {"WTR": True, "PTX": True, "UCH": True, "TPL": True},
    "guarantee": {"inForce": False, "law": "", "fromDate": ""},
    "otp": {"minutes": 10, "maxPerHour": 5, "maxAttempts": 5},
    # Right to Information Act 2005 and the state's RTI fee rules
    "rti.fees": {"application": 10, "perPage": 2, "bplExempt": True},
    "rti.time": {"replyDays": 30, "lifeLibertyHours": 48, "apioExtraDays": 5, "transferDays": 5, "firstAppealWithinDays": 30,
                 "firstAppealDecideDays": 30, "firstAppealMaxDays": 45, "secondAppealWithinDays": 90, "complianceDays": 15,
                 "reminderDays": 5, "thirdPartyNoticeDays": 5, "thirdPartyAnswerDays": 10, "thirdPartyReplyDays": 40, "departmentDays": 7, "returnDays": 30},
    "rti.refusalGrounds": [
        {"code": "8(1)(a)", "en": "Would harm the sovereignty, security or economic interests of the State"},
        {"code": "8(1)(b)", "en": "Forbidden from publication by a court"},
        {"code": "8(1)(c)", "en": "Would breach the privilege of Parliament or the State Legislature"},
        {"code": "8(1)(d)", "en": "Commercial confidence, trade secrets or intellectual property of a third party"},
        {"code": "8(1)(e)", "en": "Held in a fiduciary relationship"},
        {"code": "8(1)(g)", "en": "Would endanger the life or safety of a person"},
        {"code": "8(1)(h)", "en": "Would impede an investigation or prosecution"},
        {"code": "8(1)(j)", "en": "Personal information with no public interest, an unwarranted invasion of privacy"},
        {"code": "9", "en": "Would infringe a copyright held by someone other than the State"},
        {"code": "7(9)", "en": "Asked-for form would divert resources disproportionately (offered in another form)"},
        {"code": "2(f)", "en": "Not information as defined in the Act (an opinion, a question why, or something to be created)"},
    ],
    "rti.penalty": {"perDay": 250, "maximum": 25000},
    "rti.secondAppeal": {"commission": "Telangana State Information Commission", "linked": False},
}

SETTING_DESCRIPTIONS: Dict[str, str] = {
    "priority.slaFactor": "Time limit multiplied by this for each priority (urgent complaints get a quarter of the time)",
    "vip.priority": "Priority given to a complaint raised through a councillor, MLA or other VIP reference",
    "duplicate": "A complaint is flagged as a possible repeat of an open one of the same kind within this distance and number of days",
    "reopen.days": "Days after a complaint is fixed or turned down during which the citizen may reopen it; it then goes to a higher level",
    "reopen.flag": "Flag a complaint reopened this many times, and the people and kinds of complaint reopened this often within the days given",
    "autoClose.days": "A fixed complaint the citizen has not answered about is closed after this many days, and marked closed without feedback",
    "audit": "Quality checks: each month this share of the complaints closed the month before is picked at random, and never fewer than the smallest number. Complaints with an unhappy citizen are always checked as well",
    "evidence": "The photos before and after the work must be taken within this distance of the complaint's place",
    "evidence.officeKinds": "Kinds of complaint settled at a desk, not on the spot: only the result is attached, with no photo before the work and no distance check",
    "extension": "Most extra time one request may ask for, and how many extensions a complaint may have",
    "reminder": "Whoever has a complaint is reminded before its time limit: when this share of the time is left, but never earlier than this many hours before",
    "petition": "Days a department gets for an action-taken report, and what a new grievance day starts with: how many people, and minutes for each",
    "referral": "How often each public representative gets a letter saying how the complaints they sent are going, while any is open.",
    "governance": "Good governance figures: the hours a new complaint may wait before someone has it, and how many complaints a ward, department or officer must have fixed in the month to be ranked",
    "happiness": "The Citizen Happiness Index: how much dealings with the city, the quality of fixes and ward surveys each count, how many answers a ward or department needs before it is shown, and how many months a survey counts for",
    "hotspot": "A hotspot is the same kind of complaint this many times within the distance and days given, or about the same thing with a QR code. After preventive work, it counts as solved once this many days pass with no complaint",
    "survey": "A ward's survey score is shown, and counts in the happiness index, once at least this many people there have answered",
    "knowledge": "Each guide and answer in the knowledge base is looked over again after this many months",
    "handoff.modules": "The modules that take the complaints that are theirs: Water (WTR) and Property Tax (PTX). Switched off, the departments work on those complaints here",
    "guarantee": "The state's services guarantee law, where there is one: its name, and the day from which complaints count",
    "otp": "One-time code validity, codes per mobile per hour, and wrong tries allowed",
    "rti.fees": "RTI fees in rupees: the application fee, the fee per page copied, and whether people below the poverty line pay nothing",
    "rti.time": "RTI time limits in days: reply (or hours where life or liberty is at stake), extra days when an assistant PIO receives it, transfer to another office, appeals, complying with an appeal order, the notice to a third party whose information is asked for, a department's answer to a PIO, and filing a return after its quarter or year ends",
    "rti.refusalGrounds": "Grounds a PIO may give for refusing information, in whole or in part (Sections 8, 9, 7(9) and 2(f) of the Act)",
    "rti.penalty": "The most the Information Commission may charge an officer under Section 20, in rupees: for each day of delay, and in all",
    "rti.secondAppeal": "The Information Commission that hears second appeals, and whether its system is linked (until then a stand-in records them)",
}


async def get_setting(db: AsyncSession, tenant_id: str, key: str) -> Any:
    row = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == tenant_id, GrvSetting.key == key))
    if key not in DEFAULT_SETTINGS:
        raise KeyError(key)
    default = json.loads(json.dumps(DEFAULT_SETTINGS[key]))
    if row is None:
        return default
    saved = json.loads(row.value_json)
    if isinstance(default, dict) and isinstance(saved, dict):  # saved before a rule gained or lost a field
        return {k: saved.get(k, v) for k, v in default.items()}
    return saved


# ------------------------------------------------------------------------------------------------
# Numbers, history, notifications
# ------------------------------------------------------------------------------------------------

async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(GrvCounter).where(GrvCounter.tenant_id == tenant_id, GrvCounter.name == name).with_for_update())
    if row is None:
        row = GrvCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


async def new_ticket_no(db: AsyncSession, tenant_id: str) -> str:
    return f"{tenant_id}-G-{await next_number(db, tenant_id, 'ticket'):07d}"


def dumps(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


def loads(text: Optional[str], default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def add_event(db: AsyncSession, ctx_or_actor, ticket: GrvTicket, action: str, remark: Optional[str] = None, *,
              from_status: Optional[str] = None, to_status: Optional[str] = None, data: Any = None,
              internal: bool = False) -> None:
    if isinstance(ctx_or_actor, GrvContext):
        actor, ip = ctx_or_actor.username, ctx_or_actor.ip
    else:
        actor, ip = str(ctx_or_actor), None
    db.add(GrvTicketEvent(tenant_id=ticket.tenant_id, ticket_id=ticket.id, action=action, remark=remark,
                          from_status=from_status, to_status=to_status, data_json=dumps(data) if data is not None else None,
                          internal=internal, actor=actor, ip_address=ip))


async def notify(db: AsyncSession, tenant_id: str, *, recipient: Optional[str], template: str, message_en: str,
                 message_te: Optional[str] = None, ticket_no: Optional[str] = None, channel: str = "SMS",
                 dedupe_key: Optional[str] = None) -> bool:
    """Queues a message through the stand-in sender (logged, not sent). Returns False if it was already queued (dedupe)."""
    if dedupe_key and await db.scalar(select(GrvNotification.id).where(GrvNotification.tenant_id == tenant_id,
                                                                        GrvNotification.dedupe_key == dedupe_key)):
        return False
    db.add(GrvNotification(tenant_id=tenant_id, channel=channel, recipient=recipient, template=template, ticket_no=ticket_no,
                           message_en=message_en, message_te=message_te, dedupe_key=dedupe_key,
                           status="LOGGED_STAND_IN" if recipient else "NO_RECIPIENT"))
    return True


async def tell_citizen(db: AsyncSession, t: GrvTicket, template: str, en: str, te: str) -> None:
    """The person who complained hears of every step, by SMS to their mobile (stand-in sender)."""
    await notify(db, t.tenant_id, recipient=t.mobile, template=template, ticket_no=t.ticket_no, channel="SMS",
                 message_en=f"Complaint {t.ticket_no}: {en}", message_te=f"ఫిర్యాదు {t.ticket_no}: {te}")


IST = datetime.timedelta(hours=5, minutes=30)


def ist_text(utc_naive: datetime.datetime) -> str:
    """Messages state times in Indian Standard Time; the database keeps UTC."""
    local = utc_naive + IST
    return local.strftime("%d %b %Y, %I:%M %p").replace(" 0", " ").replace("AM", "am").replace("PM", "pm")


async def tell_staff(db: AsyncSession, t: GrvTicket, username: Optional[str], template: str, en: str,
                     dedupe_key: Optional[str] = None) -> None:
    await notify(db, t.tenant_id, recipient=username, template=template, ticket_no=t.ticket_no, channel="IN_APP",
                 message_en=f"Complaint {t.ticket_no}: {en}", dedupe_key=dedupe_key)


# ------------------------------------------------------------------------------------------------
# Code lists, people and wards
# ------------------------------------------------------------------------------------------------

async def departments(db: AsyncSession, tenant_id: str) -> Dict[str, GrvDepartment]:
    rows = (await db.execute(select(GrvDepartment).where(GrvDepartment.tenant_id == tenant_id)
                             .order_by(GrvDepartment.sort_order, GrvDepartment.code))).scalars().all()
    return {d.code: d for d in rows}


async def categories(db: AsyncSession, tenant_id: str) -> Dict[str, GrvCategory]:
    rows = (await db.execute(select(GrvCategory).where(GrvCategory.tenant_id == tenant_id)
                             .order_by(GrvCategory.sort_order, GrvCategory.code))).scalars().all()
    return {c.code: c for c in rows}


async def people(db: AsyncSession, usernames: Iterable[Optional[str]]) -> Dict[str, str]:
    """username -> full name, for showing who has a ticket."""
    wanted = sorted({u for u in usernames if u})
    if not wanted:
        return {}
    rows = (await db.execute(select(User.username, User.full_name).where(User.username.in_(wanted)))).all()
    return {u: n for u, n in rows}


def short_name(full_name: Optional[str]) -> Optional[str]:
    """'M. Yadagiri (Water Field Staff)' -> 'M. Yadagiri'."""
    if not full_name:
        return full_name
    return full_name.split(" (")[0].strip()


async def ward_maps(db: AsyncSession, tenant_id: str) -> Dict[str, Dict]:
    rows = (await db.execute(
        select(Ward.id, Ward.ward_number, Ward.ward_name, Ward.zone_id, Zone.name)
        .outerjoin(Zone, Zone.id == Ward.zone_id).where(Ward.tenant_id == tenant_id)
    )).all()
    return {r[0]: {"wardId": r[0], "wardNumber": r[1], "wardName": r[2], "zoneId": r[3], "zoneName": r[4]} for r in rows}


async def ward_centres(db: AsyncSession, tenant_id: str) -> Dict[str, Tuple[float, float]]:
    """ward id -> (lng, lat) of its outline's centre, from the City Map's ward outlines."""
    rows = (await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
        GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "WARD"))).all()
    out = {}
    for ref, shape in rows:
        c = geo.centroid(shape or {})
        if c:
            out[ref] = c
    return out


NEAREST_WARD_LIMIT_M = 3000


async def ward_at(db: AsyncSession, tenant_id: str, lat: float, lng: float) -> Tuple[Optional[str], Optional[str]]:
    """The ward a point falls in (GRV-G06): inside a ward outline on the City Map, else the nearest ward centre within 3 km.
    Returns (ward id, 'MAP' | 'NEAREST'), or (None, None)."""
    shapes = (await db.execute(select(GisGeometry).where(
        GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "WARD",
        or_(GisGeometry.min_lng.is_(None), GisGeometry.min_lng <= lng), or_(GisGeometry.max_lng.is_(None), GisGeometry.max_lng >= lng),
        or_(GisGeometry.min_lat.is_(None), GisGeometry.min_lat <= lat), or_(GisGeometry.max_lat.is_(None), GisGeometry.max_lat >= lat),
    ))).scalars().all()
    for s in shapes:
        if geo.contains(s.geometry or {}, lng, lat):
            return s.ref_id, "MAP"
    best, best_d = None, None
    for ward_id, (cx, cy) in (await ward_centres(db, tenant_id)).items():
        d = geo.distance_m((lng, lat), (cx, cy))
        if best_d is None or d < best_d:
            best, best_d = ward_id, d
    if best is not None and best_d is not None and best_d <= NEAREST_WARD_LIMIT_M:
        return best, "NEAREST"
    return None, None


def mask_mobile(mobile: Optional[str]) -> Optional[str]:
    if not mobile:
        return mobile
    return ("*" * max(0, len(mobile) - 4)) + mobile[-4:]


# ------------------------------------------------------------------------------------------------
# Time limits
# ------------------------------------------------------------------------------------------------

async def sla_hours_for(db: AsyncSession, tenant_id: str, category: GrvCategory, priority: str, base: Optional[int] = None) -> float:
    """The kind's time limit (or `base`, when its sub-category has its own), shortened by priority."""
    factors = await get_setting(db, tenant_id, "priority.slaFactor")
    return round(float(base or category.sla_hours) * float(factors.get(priority, 1.0)), 2)


def is_late(t: GrvTicket, now: Optional[datetime.datetime] = None) -> bool:
    return t.status in OPEN_STATES and (now or utcnow()) > t.sla_due_at


PRIORITY_RANK = {"NORMAL": 0, "HIGH": 1, "URGENT": 2}


# ------------------------------------------------------------------------------------------------
# The ticket as the screens see it
# ------------------------------------------------------------------------------------------------

# The three-level happiness scale (SRS GRV-FR-017), kept in the ticket's existing 1-to-5 rating column
HAPPINESS = {"HAPPY": 5, "NEUTRAL": 3, "UNHAPPY": 1}


def happiness(rating: Optional[int]) -> Optional[str]:
    """HAPPY, NEUTRAL or UNHAPPY; also reads the 1-to-5 stars given before the scale changed."""
    if rating is None:
        return None
    return "HAPPY" if rating >= 4 else "NEUTRAL" if rating == 3 else "UNHAPPY"


def ticket_dict(t: GrvTicket, *, depts: Dict[str, GrvDepartment], cats: Dict[str, GrvCategory], wards: Dict[str, Dict],
                names: Dict[str, str], numbers: Optional[Dict[str, str]] = None, public: bool = False,
                settings: Optional[Dict[str, Any]] = None) -> Dict:
    from .reopening import window_open  # reopening.py builds on this module
    now = utcnow()
    ward = wards.get(t.ward_id or "", {})
    dept = depts.get(t.department_code)
    cat = cats.get(t.category_code)
    numbers = numbers or {}
    late = is_late(t, now)
    hours_left = round((t.sla_due_at - now).total_seconds() / 3600, 1) if t.status in OPEN_STATES else None
    settings = settings or DEFAULT_SETTINGS
    data = {
        "id": t.id, "ticketNo": t.ticket_no, "channel": t.channel,
        "categoryCode": t.category_code, "categoryEn": cat.name_en if cat else t.category_code, "categoryTe": cat.name_te if cat else None,
        "departmentCode": t.department_code, "departmentEn": dept.name_en if dept else t.department_code,
        "departmentTe": dept.name_te if dept else None,
        "description": t.description, "complainantName": t.complainant_name, "mobileVerified": t.mobile_verified,
        "identityMethod": t.identity_method,
        "wardId": t.ward_id, "wardNumber": ward.get("wardNumber"), "wardName": ward.get("wardName"), "zoneName": ward.get("zoneName"),
        "address": t.address, "landmark": t.landmark, "latitude": t.latitude, "longitude": t.longitude, "photoRef": t.photo_ref,
        "priority": t.priority, "isVip": t.is_vip, "status": t.status, "assignedToName": short_name(names.get(t.assigned_to or "")),
        "slaHours": t.sla_hours, "slaDueAt": t.sla_due_at, "late": late, "hoursLeft": hours_left,
        "escalationLevel": t.escalation_level, "extensionHours": t.extension_hours,
        "resolutionRemark": t.resolution_remark, "resolutionPhotoRef": t.resolution_photo_ref, "resolvedAt": t.resolved_at,
        "resolvedWithinSla": t.resolved_within_sla, "closedAt": t.closed_at, "closeReason": t.close_reason,
        "reopenCount": t.reopen_count, "happiness": happiness(t.rating), "feedback": t.feedback, "auditStatus": t.audit_status,
        "mergedInto": numbers.get(t.merged_into_id or ""), "createdAt": t.created_at,
        "canRate": t.status == "RESOLVED" and t.rating is None,
        "canReopen": window_open(t, settings["reopen.days"]),
        "reopenedOften": t.reopen_count >= settings["reopen.flag"].get("ticketTimes", 2),
    }
    if not public:
        data.update({
            "mobileMasked": mask_mobile(t.mobile), "email": t.email, "vipReference": t.vip_reference, "wardSource": t.ward_source,
            "assignedTo": t.assigned_to, "assignedAt": t.assigned_at, "escalatedTo": t.escalated_to,
            "escalatedToName": short_name(names.get(t.escalated_to or "")), "resolvedBy": t.resolved_by,
            "resolvedByName": short_name(names.get(t.resolved_by or "")), "auditRemark": t.audit_remark, "auditedBy": t.audited_by,
            "possibleDuplicateOf": numbers.get(t.possible_duplicate_of or ""), "autoClassified": t.auto_classified,
            "citizenUsername": t.citizen_username, "createdBy": t.created_by,
            "resolutionLatitude": t.resolution_latitude, "resolutionLongitude": t.resolution_longitude,
        })
    return data


async def ticket_numbers(db: AsyncSession, ids: Iterable[Optional[str]]) -> Dict[str, str]:
    wanted = sorted({i for i in ids if i})
    if not wanted:
        return {}
    rows = (await db.execute(select(GrvTicket.id, GrvTicket.ticket_no).where(GrvTicket.id.in_(wanted)))).all()
    return {i: n for i, n in rows}


async def describe(db: AsyncSession, ctx_tenant: str, tickets: List[GrvTicket], public: bool = False) -> List[Dict]:
    """Many tickets as the screens see them, with one read of each code list."""
    depts = await departments(db, ctx_tenant)
    cats = await categories(db, ctx_tenant)
    wards = await ward_maps(db, ctx_tenant)
    names = await people(db, [x for t in tickets for x in (t.assigned_to, t.escalated_to, t.resolved_by)])
    numbers = await ticket_numbers(db, [x for t in tickets for x in (t.merged_into_id, t.possible_duplicate_of)])
    settings = {k: await get_setting(db, ctx_tenant, k) for k in ("reopen.days", "reopen.flag")}
    from .assets import add_assets  # both build on this module
    from .handoff import add_handoffs
    from .taxonomy import add_topics
    items = [ticket_dict(t, depts=depts, cats=cats, wards=wards, names=names, numbers=numbers, public=public, settings=settings)
             for t in tickets]
    await add_topics(db, ctx_tenant, tickets, items)
    await add_assets(db, ctx_tenant, tickets, items)
    await add_handoffs(db, tickets, items, public)
    return items


def page(items: List[Any], total: int, skip: int, limit: int) -> Dict:
    return {"items": items, "total": total, "skip": skip, "limit": limit}


def bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


def forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def not_found(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)
