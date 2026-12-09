"""
Shared plumbing for the Trade Licences API (Module 5): request context, permissions, settings, number series and audit.
Licences belong to the city, which is the data tenant (X-Tenant-ID), as in Property Tax, Water and Finance.
"""
import datetime
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import dumps, forbidden, today
from app.core.permission_overrides import get_overrides
from app.core.trl_calc import year_label
from app.db.models import User
from app.db.session import get_read_db
from app.db.trl_models import TrlAuditLog, TrlCounter, TrlLicenceYear, TrlSetting

ADMIN = {"super_admin", "system_admin"}
OFFICER = {"licensing_officer"}
INSPECTOR = {"licensing_inspector"}
COMMISSIONER = {"commissioner"}
# Property Tax's revenue officers look trades up when they assess a shop
REVENUE = {"revenue_officer"}
CITIZEN = {"citizen"}
# the cashier checks the counter's cash at the end of each day, as for Property Tax and Water
CASHIER = {"cashier"}
STAFF = OFFICER | INSPECTOR | COMMISSIONER | REVENUE

PERMISSIONS: Dict[str, Set[str]] = {
    "register.view": STAFF,
    "fees.view": STAFF,
    # trade classes, trades and fee schedules; a schedule records the council's notification and the date it takes effect
    "fees.manage": OFFICER,
    # the licensing desk: applications, the checks against other records and the note sheet
    "applications.view": OFFICER | INSPECTOR | COMMISSIONER,
    # a note on the sheet, such as the inspector's visit
    "applications.note": OFFICER | INSPECTOR,
    # approve, return or reject an application
    "applications.decide": OFFICER,
    # a trader's own licences and applications: apply, pay, print the licence
    "portal.use": CITIZEN,
    # the renewal season: who has not renewed, what they owe, and the notices
    "renewals.view": OFFICER | INSPECTOR | COMMISSIONER,
    "renewals.notify": OFFICER,
    # take a renewal fee at the licensing counter and close the day's cash
    "counter.collect": OFFICER,
    "dayclose.verify": CASHIER,
    # show-cause and revision cases: raised and advised by the licensing officer, heard and decided by the Commissioner
    "cases.view": OFFICER | INSPECTOR | COMMISSIONER,
    "cases.raise": OFFICER,
    "cases.decide": COMMISSIONER,
    # inspections: the schedule by risk, the inspector's field checklist, and moving a visit to another day or inspector
    "inspections.view": OFFICER | INSPECTOR | COMMISSIONER,
    "inspections.report": INSPECTOR,
    "inspections.assign": OFFICER,
    # places that may be trading without a licence, matched from other records, and the monthly drive that checks them
    "unlicensed.view": OFFICER | INSPECTOR | COMMISSIONER,
    "unlicensed.manage": OFFICER,
    # street vending: the survey, zones, the lottery and certificates (the licensing officer is the committee's secretary),
    # and enforcement in the street by officers and inspectors
    "vending.view": OFFICER | INSPECTOR | COMMISSIONER,
    "vending.manage": OFFICER,
    "vending.enforce": OFFICER | INSPECTOR,
    # oversight (TRL-T20): reports by ward, trade and road width, and the Commissioner's home, the city by licensed share
    "reports.view": OFFICER | COMMISSIONER,
    "home.city": COMMISSIONER,
}


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


def role_catalog() -> Set[str]:
    return ADMIN | set().union(*PERMISSIONS.values())


@dataclass
class TrlContext:
    tenant_id: str
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def can(self, permission: str) -> bool:
        if self.roles & ADMIN:
            return True
        overrides = self.extra.get("overrides", {}).get(permission, {})
        defaults = PERMISSIONS.get(permission, set())
        for role in self.roles:
            if role in overrides:
                if overrides[role]:
                    return True
            elif role in defaults:
                return True
        return False

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise forbidden(f"Your role does not allow this action ({permission}). Ask the licensing section administrator for access.")


async def trl_context(request: Request, tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                      db: AsyncSession = Depends(get_read_db)) -> TrlContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = TrlContext(tenant_id=tenant_id, user=user, username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "TRL")
    return ctx


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(TrlCounter).where(TrlCounter.tenant_id == tenant_id, TrlCounter.name == name).with_for_update())
    if row is None:
        row = TrlCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


def audit(db: AsyncSession, ctx: TrlContext, action: str, entity_type: str, entity_id: Optional[str], old: Any = None, new: Any = None) -> None:
    db.add(TrlAuditLog(tenant_id=ctx.tenant_id, actor=ctx.username, ip_address=ctx.ip, action=action, entity_type=entity_type,
                       entity_id=entity_id, old_json=None if old is None else dumps(old), new_json=None if new is None else dumps(new)))


# ------------------------------------------------------------------------------------------------
# Settings: every service time, registration kind and certificate wording is data the city sets, with the date it applies from
# ------------------------------------------------------------------------------------------------

DEFAULT_SETTINGS: Dict[str, Any] = {
    "integrationLinks": {
        "I-27": {"module": "Property Tax & Revenue (Module 1): the property a trade sits in", "direction": "To Module 5", "enabled": True},
        "I-09": {"module": "Finance & Accounting (Module 4)", "direction": "From Module 5", "enabled": False},
    },
    # the module's own account codes; Finance maps each to its chart of accounts (I-09)
    "accountHeads": {
        "LICENCE_FEE": "AH-TRL-1101", "TEMPORARY_FEE": "AH-TRL-1102", "LATE_FEE": "AH-TRL-1201", "ADVANCE": "AH-TRL-3402",
        "REFUND": "AH-TRL-3403", "WAIVER": "AH-TRL-2101", "UNLICENSED_PENALTY": "AH-TRL-1202",
        "VENDING_FINE": "AH-TRL-1203",
    },
    # registrations from other authorities a trade may need before its licence (TRL-T16, T17)
    "registrationKinds": [
        {"code": "FIRE_NOC", "name": "Fire NOC", "issuedBy": "Fire department", "example": "FN-2026-0291"},
        {"code": "FOOD_SAFETY", "name": "Food safety registration", "issuedBy": "Food safety authority", "example": "23626012000123"},
        {"code": "DRUG_LICENCE", "name": "Retail drug licence", "issuedBy": "Drugs control administration", "example": "RLF20B-1234"},
        {"code": "POLLUTION", "name": "Pollution control consent", "issuedBy": "State pollution control board", "example": "CTO-2026-0418"},
        {"code": "PETROLEUM", "name": "Petroleum storage licence", "issuedBy": "Petroleum and explosives safety organisation", "example": "P/SC/TS/14/1234"},
        {"code": "POLICE", "name": "Police registration", "issuedBy": "Local police station", "example": "PS-HNK-2026-118"},
        # the business's GST number: optional, as many small traders are below the GST threshold; it has no end date
        {"code": "GST", "name": "GST registration", "issuedBy": "GST department", "example": "36ABCPK1234F1Z6"},
    ],
    "registrations.reminderDays": 30,
    # a temporary stall is decided within these days, for at most this many days of trading
    "temporary": {"decideDays": 3, "maxDays": 60},
    # part of a building (an ATM, a kiosk, a tower) always goes to the desk, which checks the owner's consent for the part
    "partArea": {"decideDays": 7},
    # what the trader confirms when applying; {trade} is the trade's name
    "declarations": [
        "I own this place, or have the owner's consent to trade there",
        "The trade follows the safety and cleanliness rules for {trade}",
        "What I have given is true. I understand a false statement can cancel the licence",
    ],
    "certificate": {"signerTitle": "Commissioner", "display": "Display this licence where customers can see it. Scan the code to check it is genuine."},
    # renewals open on this day (month-day) before the licence year starts; a renewal notice asks for payment within these days
    "renewal": {"opensOn": "01-01", "noticeReplyDays": 15, "autoRenewal": False},
    # a change of trade, area, partners or owner, or a move, is decided within these days; closing a trade sooner
    "change": {"decideDays": 7},
    "surrender": {"decideDays": 3},
    # a licence is suspended or cancelled only after a show-cause notice and a hearing
    "showCause": {
        "reasons": [
            "Trading beyond the licensed area or trade",
            "Unsafe premises found on inspection",
            "Conditions on the licence not met by their date",
            "Nuisance complaints upheld after a visit",
            "False statement in the self-certification",
        ],
        "replyDays": 7, "hearingDays": 15, "suspendDays": 30,
    },
    # a revision petition is decided by the Commissioner within these days; the note on a decision says where to appeal next
    "revision": {"decideDays": 30, "appeal": "A further appeal lies with the Collector within 30 days of this decision."},
    # the ways the licensing counter takes money; cheques are taken by the cash counters of Property Tax and Water
    "counter.modes": ["CASH", "UPI", "CARD"],
    # Legal case numbers, until the Legal module (Module 16) is linked
    "cases.prefix": "LC",
    # risk-based inspection (TRL-T14): how often each risk is visited (low-risk trades are checked on a sample in the monthly
    # drive), the questions on the inspector's phone, a question for each registration a trade must hold, and how near the
    # inspector must be for the visit to count as "at the place"
    "inspection": {
        "everyMonths": {"HIGH": 6, "MEDIUM": 12},
        "checklists": {
            "HIGH": ["Fire extinguishers in date and easy to reach", "Exits and stairs clear, with signs", "Area in use matches the licence",
                     "Fuel, gas or chemicals stored as licensed", "Wiring safe, no loose cables", "Licence on display"],
            "MEDIUM": ["Area in use matches the licence", "Clean, with covered waste bins", "Fire extinguisher in date", "Licence on display"],
            "LOW": ["Trade is the one licensed", "Area in use matches the licence", "Licence on display"],
        },
        "byRegistration": {
            "FOOD_SAFETY": "Food covered; food safety registration on display",
            "FIRE_NOC": "Fire NOC in date and on display",
            "PETROLEUM": "Petroleum storage licence in date",
            "DRUG_LICENCE": "Drug licence on display; a pharmacist present",
        },
        "atPlaceMetres": 100,
        "weekDays": 7,
    },
    # which inspector covers which ward: {ward id: username}. A ward with no one named is shared among the inspectors in turn.
    "inspection.beats": {},
    # the monthly verification drive (TRL-T12): how many low-risk licences are picked at random for a visit
    "drive": {"sampleSize": 20, "sampleRisks": ["LOW"]},
    # unlicensed trades (TRL-T13): the records matched, how many must agree for a strong case, the Property Tax uses that
    # count as a trade, the days given to apply, and the one-time penalty for having traded without a licence
    "unlicensed": {
        "sources": {
            "PROPERTY_TAX": {"name": "Property tax", "says": "Property tax records the place as a shop, office or works"},
            "POWER": {"name": "Power", "says": "A commercial electricity connection"},
            "PHOTO": {"name": "Survey photo", "says": "A signboard in the street survey photos"},
            "COMPLAINT": {"name": "Complaint", "says": "A citizen complained about a trade here"},
            "ONLINE": {"name": "Listed online", "says": "Rooms or beds offered on a booking site"},
        },
        "strongAt": 3,
        "tradeUses": ["COMMERCIAL", "INDUSTRIAL"],
        "replyDays": 15,
        "penaltySteps": [{"withinDays": 15, "percent": 25}, {"percent": 50}],
        "prefix": "UL",
    },
    # street vending (TRL-T22 to T26): the city's people and the share that may vend, the spots kept in each draw, how long a
    # certificate of vending runs, the notice before a move, the days to return seized goods, the fines, and the gas check
    "vending": {
        "population": 811844, "populationNote": "Sample figure; the city sets its own", "capPercent": 2.5,
        "kept": [{"group": "WOMEN", "label": "Women", "percent": 20}, {"group": "SC_ST", "label": "SC and ST vendors", "percent": 15},
                 {"group": "DISABLED", "label": "Vendors with a disability", "percent": 5}],
        "certificateYears": 3, "surveyEveryYears": 5, "noticeDays": 30, "appealDays": 30, "returnWorkingDays": 2, "gasCheckDays": 42,
        "fines": [
            {"code": "NO_VENDING_ZONE", "reason": "Vending in a no-vending zone", "amount": 500},
            {"code": "NO_CERTIFICATE", "reason": "Vending without a certificate of vending", "amount": 500},
            {"code": "BEYOND_SPOT", "reason": "Spreading beyond the marked spot", "amount": 250},
            {"code": "AFTER_HOURS", "reason": "Vending outside the zone's hours", "amount": 250},
            {"code": "WASTE", "reason": "Leaving waste at the spot", "amount": 200},
        ],
        "prefixes": {"certificate": "CV", "action": "VA", "decision": "TVC", "survey": "SV"},
    },
    # the Town Vending Committee's calendar
    "vending.committee": {"nextMeeting": "2026-12-18", "lastAudit": "2026-03-14", "auditEveryMonths": 12},
    # oversight (TRL-T20): the licensed share the city counts as good, how many records must agree before a place found counts
    # as likely unlicensed, and how many of the lowest wards the Commissioner's home shows
    "reports": {"goodSharePercent": 85, "likelyAt": 2, "homeWards": 12},
}


async def get_setting(db: AsyncSession, tenant_id: str, key: str, as_of: Optional[datetime.date] = None) -> Any:
    """The value in force on `as_of` (default today); the shipped default when the city has not set one."""
    as_of = as_of or today()
    row = await db.scalar(select(TrlSetting).where(TrlSetting.tenant_id == tenant_id, TrlSetting.key == key, TrlSetting.effective_from <= as_of)
                          .order_by(TrlSetting.effective_from.desc(), TrlSetting.created_at.desc()).limit(1))
    if row is not None:
        return json.loads(row.value_json)
    if key not in DEFAULT_SETTINGS:
        raise KeyError(key)
    return json.loads(json.dumps(DEFAULT_SETTINGS[key]))


async def account_head(db: AsyncSession, tenant_id: str, component: str) -> str:
    heads = await get_setting(db, tenant_id, "accountHeads")
    return heads.get(component) or "AH-TRL-UNMAPPED"


async def new_doc_no(db: AsyncSession, tenant_id: str, prefix: str, counter: str) -> str:
    """A document number such as a bank deposit's, in the form Finance uses for every module."""
    return f"{prefix}-{tenant_id}-{today():%Y%m}-{await next_number(db, tenant_id, counter):06d}"


async def new_application_no(db: AsyncSession, tenant_id: str) -> str:
    year = today().year
    return f"AP-{year}-{await next_number(db, tenant_id, f'application:{year}'):05d}"


async def new_temporary_no(db: AsyncSession, tenant_id: str) -> str:
    year = today().year
    return f"TT-{year}-{await next_number(db, tenant_id, f'temporary:{year}'):05d}"


async def new_receipt_no(db: AsyncSession, tenant_id: str, year: int) -> str:
    """
    TLR/2026-27/001906: receipts run on from the register's own numbers for the year, which were loaded before receipts were
    kept here, so no number is given twice.
    """
    name = f"receipt:{year}"
    if await db.scalar(select(TrlCounter.value).where(TrlCounter.tenant_id == tenant_id, TrlCounter.name == name)) is None:
        prefix = f"TLR/{year_label(year)}/"
        used = (await db.execute(select(TrlLicenceYear.receipt_no).where(TrlLicenceYear.tenant_id == tenant_id,
                                                                         TrlLicenceYear.receipt_no.like(f"{prefix}%")))).scalars().all()
        highest = max((int(n[len(prefix):]) for n in used if n and n[len(prefix):].isdigit()), default=0)
        db.add(TrlCounter(tenant_id=tenant_id, name=name, value=highest))
        await db.flush()
    return f"TLR/{year_label(year)}/{await next_number(db, tenant_id, name):06d}"


_ROLE_IN_NAME = re.compile(r"^(.*?)\s*\(([^)]*)\)\s*$")


async def person_label(db: AsyncSession, username: str, fallback: str = "") -> str:
    """'K. Naresh, Licensing inspector' for a note sheet, from the person's account; their username if they have none here."""
    full = await db.scalar(select(User.full_name).where(func.lower(User.username) == (username or "").lower()))
    if not full:
        return f"{username}, {fallback}" if fallback else username
    m = _ROLE_IN_NAME.match(full)
    if not m:
        # "Commissioner, GWMC" already says who it is
        return f"{full}, {fallback}" if fallback and fallback.lower() not in full.lower() else full
    name, role = m.group(1).strip(), m.group(2).strip()
    if role.lower() == "citizen":
        role = fallback or "applicant"
    return f"{name}, {role[:1].upper()}{role[1:].lower()}"


async def person_name(db: AsyncSession, username: str) -> str:
    """The person's name without the role their account name carries."""
    full = await db.scalar(select(User.full_name).where(func.lower(User.username) == (username or "").lower())) or ""
    m = _ROLE_IN_NAME.match(full)
    return (m.group(1).strip() if m else full.strip()) or username


#: How a notice went out, in words: "sent by SMS and post".
CHANNEL_TEXT = {"SMS": "SMS", "POST": "post", "SMS_POST": "SMS and post"}


def channel_text(code: Optional[str]) -> str:
    return CHANNEL_TEXT.get(code or "", (code or "").lower())


async def new_notice_no(db: AsyncSession, tenant_id: str, kind: str) -> str:
    """RN-2026-000123 for a renewal notice, SCN-2026-0147 for a show-cause notice."""
    year = today().year
    if kind == "SHOW_CAUSE":
        return f"SCN-{year}-{await next_number(db, tenant_id, f'scn:{year}'):04d}"
    return f"RN-{year}-{await next_number(db, tenant_id, f'renewal-notice:{year}'):06d}"


async def new_case_no(db: AsyncSession, tenant_id: str) -> str:
    year = today().year
    prefix = await get_setting(db, tenant_id, "cases.prefix")
    return f"{prefix}-{year}-{await next_number(db, tenant_id, f'case:{year}'):04d}"
