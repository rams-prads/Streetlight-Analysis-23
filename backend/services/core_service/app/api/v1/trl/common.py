"""
Shared plumbing for the Trade Licences API (Module 5): request context, permissions, settings, number series and audit.
Licences belong to the city, which is the data tenant (X-Tenant-ID), as in Property Tax, Water and Finance.
"""
import datetime
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, Optional, Set, Tuple

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import dumps, forbidden, today
from app.core.permission_overrides import get_overrides
from app.core.trl_calc import year_label
from app.core.uch_calc import gst_on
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
    # what other modules were told of each licence, and trying again (TRL-FR-018)
    "publish.view": OFFICER | COMMISSIONER | REVENUE,
    "publish.manage": OFFICER,
    # how renewals, GST and concessions are set: changed by the Commissioner from a date
    "options.view": OFFICER | COMMISSIONER,
    "options.manage": COMMISSIONER,
    # industries and startups: their numbers looked up, and applications of the state single window (TRL-FR-020)
    "enterprise.view": OFFICER | COMMISSIONER,
    "enterprise.manage": OFFICER,
    # oversight (TRL-T20): reports by ward, trade and road width, and the Commissioner's home, the city by licensed share
    "reports.view": OFFICER | COMMISSIONER,
    "home.city": COMMISSIONER,
    # trades on the City Map (GIS phase G1): see the trade layers, and move a trade's pin to where it really stands
    "map.view": STAFF,
    "map.edit": OFFICER | INSPECTOR,
    # the supervisor's view of the visits made: where each report was sent from, against where the shop stands (GIS phase G5)
    "visits.supervise": OFFICER | COMMISSIONER,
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
        "VENDING_FINE": "AH-TRL-1203", "VENDING_RENEWAL": "AH-TRL-1104", "GST": "AH-TRL-3301",
    },
    # GST, in percent, on what the city charges here (SRS TRL-FR-019). A licence is a statutory duty of the city and carries none; space given to a tower or a
    # hoarding does. The city's finance section confirms each rate.
    "gst": {"components": {"LICENCE_FEE": 0, "TEMPORARY_FEE": 0, "VENDING_RENEWAL": 0}, "parts": {"TOWER": 18, "HOARDING": 18}},
    # what may be licensed in part of a building (TRL-FR-002). `roof`: always on the roof; `rooftopType`: its name in Property Tax's list.
    "spotKinds": [
        {"code": "ATM", "name": "ATM"}, {"code": "KIOSK", "name": "Kiosk or counter"}, {"code": "ROOM", "name": "One-room clinic, office or shop"},
        {"code": "TOWER", "name": "Telecom tower or antenna", "roof": True, "rooftopType": "MOBILE_TOWER"},
        {"code": "HOARDING", "name": "Hoarding on the roof", "roof": True, "rooftopType": "HOARDING"},
        {"code": "OTHER", "name": "Something else"},
    ],
    # the use Property Tax records for a licensed trade, by fee class
    "taxUse": {"default": "COMMERCIAL", "byClass": {"E": "INDUSTRIAL"}},
    # industries, small enterprises, startups, IT offices and home businesses (TRL-FR-020). `lets`: what a kind or a size is let off, never for a high-risk
    # trade: an at-once licence on its own word, the first years without routine visits, and the fee concession of the fee schedule.
    "enterprise": {
        "kinds": [
            {"code": "INDUSTRY", "name": "Factory, mill or workshop", "asks": ["scale", "udyam"]},
            {"code": "MSME_SERVICE", "name": "Small service business", "asks": ["scale", "udyam"]},
            {"code": "STARTUP", "name": "Recognised startup", "asks": ["startup"]},
            {"code": "IT_OFFICE", "name": "IT or IT-enabled office", "asks": ["scale", "udyam"]},
            {"code": "HOME_BASED", "name": "Business run from home", "asks": ["udyam"]},
        ],
        "scales": [{"code": "MICRO", "name": "Micro"}, {"code": "SMALL", "name": "Small"}, {"code": "MEDIUM", "name": "Medium"}, {"code": "LARGE", "name": "Large"}],
        "startupPattern": "^DIPP[0-9]{4,7}$", "startupHint": "A startup recognition number looks like DIPP12345.",
        "lets": {"STARTUP": {"ownWord": True, "noVisitYears": 3, "concession": True}, "MICRO": {"ownWord": True, "noVisitYears": 2, "concession": True},
                 "SMALL": {"noVisitYears": 1, "concession": True}, "MEDIUM": {"concession": True}},
    },
    # applications from the state's industrial single window are decided within these days (I-27)
    "singleWindow": {"name": "State single window", "decideDays": 30},
    # renewing a certificate of vending: its fee, and how many days before the end it opens
    "vending.renewal": {"fee": 100, "opensDays": 90, "source": "SAMPLE"},
    # the committee may decide only when this share of its members came
    "vending.meeting": {"quorumPercent": 50, "vendorSharePercent": 40, "vendorWomenPercent": 33},
    # registrations from other authorities a trade may need before its licence (TRL-T16, T17)
    "registrationKinds": [
        {"code": "FIRE_NOC", "name": "Fire NOC", "issuedBy": "Fire department", "example": "FN-2026-0291"},
        {"code": "FOOD_SAFETY", "name": "Food safety registration", "issuedBy": "Food safety authority", "example": "23626012000123",
         "pattern": "^[0-9]{14}$", "patternHint": "A food safety (FSSAI) number has 14 digits."},
        {"code": "DRUG_LICENCE", "name": "Retail drug licence", "issuedBy": "Drugs control administration", "example": "RLF20B-1234"},
        {"code": "HAZARDOUS_WASTE", "name": "Hazardous waste authorisation", "issuedBy": "State pollution control board", "example": "HWA-2026-0077"},
        {"code": "POLLUTION", "name": "Pollution control consent", "issuedBy": "State pollution control board", "example": "CTO-2026-0418"},
        {"code": "PETROLEUM", "name": "Petroleum storage licence", "issuedBy": "Petroleum and explosives safety organisation", "example": "P/SC/TS/14/1234"},
        {"code": "POLICE", "name": "Police registration", "issuedBy": "Local police station", "example": "PS-HNK-2026-118"},
        # paid receipts the city asks for when a residential property is put to trade use
        {"code": "CONVERSION", "name": "Conversion charges receipt", "issuedBy": "Municipal corporation", "example": "CN-2026-004512", "hasEnd": False},
        {"code": "PARKING", "name": "Parking charges receipt", "issuedBy": "Municipal corporation", "example": "PK-2026-001204", "hasEnd": False},
        # a pollution-board undertaking, in place of consent, for the least polluting trades
        {"code": "POLL_UNDERTAKING", "name": "Pollution control undertaking", "issuedBy": "State pollution control board", "example": "WH-2026-0099"},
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
        "Fire safety, pollution control and any other clearance this trade needs are my own responsibility, and this licence does not replace them",
    ],
    "certificate": {"signerTitle": "Commissioner", "display": "Display this licence where customers can see it. Scan the code to check it is genuine."},
    # renewals open on this day (month-day) before the licence year starts; a renewal notice asks for payment within these days
    "renewal": {"opensOn": "01-01", "noticeReplyDays": 15, "autoRenewal": False,
                # reminders before a licence ends; and, for these risks only, how many years may be paid for together and the days to pay the fee
                # of a licence that renewed by itself (TRL-FR-007)
                "remindDays": [60, 30, 7], "maxYears": 1, "forRisks": ["LOW"], "autoPayDays": 30},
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
        # a visit reported within this distance of the shop counts as at the place; a phone position no worse than
        # goodAccuracyM may set the shop's position; a day plan holds this many stops
        "atPlaceMetres": 75,
        "goodAccuracyM": 25,
        "visitsPerDay": 12,
        "weekDays": 7,
    },
    # which inspector covers which ward: {ward id: username}. A ward with no one named is shared among the inspectors in turn.
    "inspection.beats": {},
    # the monthly verification drive (TRL-T12): how many low-risk licences are picked at random for a visit
    "drive": {"sampleSize": 20, "sampleRisks": ["LOW"], "fromMapMax": 60},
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
        "prefixes": {"certificate": "CV", "action": "VA", "decision": "TVC", "survey": "SV", "meeting": "TM", "audit": "SA"},
    },
    # where a trade is (GIS phase G3): how far from the plot its road may be, whether a mismatch with an approximate road
    # sends an application to the desk, the width taken for an OpenStreetMap road of each class (feet), and the master plan's
    # land uses
    "siting": {
        "frontageM": 40,
        "approximateRoadToDesk": True,
        "roadWidthByClass": {"motorway": 150, "trunk": 100, "primary": 80, "secondary": 60, "tertiary": 40, "residential": 30,
                             "unclassified": 30, "living_street": 20, "service": 15},
        "landUses": [{"code": "RESIDENTIAL", "name": "Residential"}, {"code": "COMMERCIAL", "name": "Commercial"},
                     {"code": "MIXED", "name": "Mixed use"}, {"code": "INDUSTRIAL", "name": "Industrial"},
                     {"code": "PUBLIC", "name": "Public and semi-public"}, {"code": "GREEN", "name": "Parks and open space"}],
    },
    # the Town Vending Committee's calendar
    "vending.committee": {"nextMeeting": "2026-12-18", "lastAudit": "2026-03-14", "auditEveryMonths": 12},
    # what an application must satisfy before a licence is issued (TRL-T01), as data the city sets. The shipped rules follow
    # the Municipal Corporation of Delhi's checklist, as reported: property tax up to date, a photo ID and a photograph of the
    # premises, occupancy and the owner's consent for a rented place, a business's deed or certificate, fire safety by the size
    # of the building, pollution-board categories, and conversion and parking charges for trade in a residential property.
    "requirements": {
        # what unpaid property tax on the premises does: BLOCK the application, send it to the DESK, or OFF
        "propertyTax": "BLOCK",
        # days the licensing section has for a general trade that its rules send to the desk instead of issuing at once
        "deskDecideDays": 7,
        "constitutions": [
            {"code": "INDIVIDUAL", "name": "Individual or sole proprietor", "pan": ["P"]},
            {"code": "PARTNERSHIP", "name": "Partnership firm", "pan": ["F"]},
            {"code": "LLP", "name": "Limited liability partnership", "pan": ["F"]},
            {"code": "COMPANY", "name": "Company", "pan": ["C"]},
            {"code": "TRUST", "name": "Trust or society", "pan": ["T", "A"]},
            {"code": "HUF", "name": "Hindu undivided family", "pan": ["H"]},
            {"code": "OTHER", "name": "Another kind of body", "pan": []},
        ],
        # trades that may be run from a home without converting it, while they use no more than this share of what is built
        "homeBased": {"categories": ["tiffin", "tailor", "coaching", "office"], "maxSharePercent": 50},
        # the pollution board's colour for a trade: RED (not permitted), ORANGE or GREEN (consent), WHITE (an undertaking).
        # The city loads the board's list here; until it does, only the registrations set for each trade are asked for.
        "pollution": {"byClass": {}, "byCategory": {}},
        "rules": [
            {"id": "PHOTO_ID", "when": {"kinds": ["NEW", "PART_AREA", "TEMPORARY"]},
             "then": {"document": {"code": "PHOTO_ID", "name": "Photo ID of the applicant"}},
             "why": "To know who is applying: Aadhaar, voter ID, PAN, passport, driving licence or a bank passbook with a photo",
             "source": "Municipal Corporation of Delhi, general trade licence documents"},
            {"id": "SITE_PHOTO", "when": {"kinds": ["NEW", "PART_AREA"]},
             "then": {"document": {"code": "SITE_PHOTO", "name": "Photograph of the premises"}},
             "why": "A photograph of the frontage that shows the trade being carried on",
             "source": "Municipal Corporation of Delhi, general trade licence documents"},
            {"id": "RENT_AGREEMENT", "when": {"kinds": ["NEW", "PART_AREA"], "tenure": "RENT"},
             "then": {"document": {"code": "RENT_AGREEMENT", "name": "Rent agreement or lease deed"}},
             "why": "Proof that you may use a place you rent", "source": "Municipal Corporation of Delhi, proof of legal occupancy"},
            {"id": "OWNER_NOC", "when": {"kinds": ["NEW", "PART_AREA"], "tenure": "RENT"},
             "then": {"document": {"code": "OWNER_NOC", "name": "Owner's consent"}},
             "why": "The owner of the place must agree to the trade", "source": "Municipal Corporation of Delhi, proof of legal occupancy"},
            {"id": "SITE_PLAN", "when": {"kinds": ["NEW", "PART_AREA"], "general": False},
             "then": {"document": {"code": "SITE_PLAN", "name": "Site plan and key plan"}},
             "why": "A trade that needs an inspection is checked against the plan of the premises",
             "source": "Municipal Corporation of Delhi, general trade licence documents"},
            {"id": "CONSTITUTION_PROOF", "when": {"kinds": ["NEW", "PART_AREA"], "constitutionsNot": ["INDIVIDUAL"]},
             "then": {"document": {"code": "CONSTITUTION_PROOF", "name": "Deed, certificate or registration of the business"}},
             "why": "A firm, company or trust shows its partnership deed, certificate of incorporation or trust deed",
             "source": "Municipal Corporation of Delhi, proof of constitution"},
            {"id": "FIRE_STOREYS", "when": {"kinds": ["NEW", "PART_AREA"], "classes": ["A", "B", "C", "D", "E"], "minStoreys": 3},
             "then": {"registration": "FIRE_NOC"},
             "why": "The building has 3 or more storeys; shops, assembly places and industrial buildings of 9 metres or 3 storeys need a Fire NOC",
             "source": "Delhi Fire Service Rules 2010"},
            {"id": "FIRE_RESTAURANT", "when": {"kinds": ["NEW", "PART_AREA"], "categories": ["tiffin"], "minAreaSqft": 970},
             "then": {"registration": "FIRE_NOC"},
             "why": "A restaurant of 90 sq m (970 sq ft) or more needs a Fire NOC",
             "source": "Delhi Fire Service circular of 2019, as cited by the Delhi High Court"},
            # land use from the master plan layer (GIS phase G3): an approximate layer only sends these to the desk
            {"id": "INDUSTRY_ON_RESIDENTIAL_LAND", "when": {"kinds": ["NEW", "PART_AREA"], "classes": ["E"], "landUse": ["RESIDENTIAL"]},
             "then": {"block": "The master plan keeps this land residential, where an industrial trade cannot be licensed."},
             "why": "Industry is not allowed on residential land", "source": "City's master plan"},
            {"id": "TRADE_ON_RESIDENTIAL_LAND",
             "when": {"kinds": ["NEW", "PART_AREA"], "classes": ["A", "B", "C", "D"], "landUse": ["RESIDENTIAL"], "onNotifiedStreet": False,
                      "homeBased": False},
             "then": {"check": {"state": "wait", "what": "Land use",
                                "text": "The master plan shows this place as residential and its road is not notified for trade."}},
             "why": "A shop on residential land away from a notified street", "source": "City's master plan"},
            {"id": "INDUSTRY_IN_HOME", "when": {"kinds": ["NEW", "PART_AREA"], "classes": ["E"], "residentialOnly": True},
             "then": {"block": "An industrial trade cannot be licensed in a residential property. It has to be on land the master plan allows for industry."},
             "why": "Industry is not allowed in a residential area", "source": "Delhi Master Plan"},
            {"id": "CONVERSION", "when": {"kinds": ["NEW", "PART_AREA"], "classes": ["A", "B", "C", "D"], "residentialOnly": True, "homeBased": False},
             "then": {"registration": ["CONVERSION", "PARKING"],
                      "desk": "A shop or workshop in a residential property needs its use converted first; the licensing section checks the conversion and parking charges."},
             "why": "The property is residential and this trade is more than a home-based use, so conversion and parking charges must be paid",
             "source": "Municipal Corporation of Delhi, conversion and parking charges; Delhi Master Plan"},
            {"id": "POLLUTION_RED", "when": {"kinds": ["NEW", "PART_AREA"], "pollution": ["RED"]},
             "then": {"block": "This trade is in the pollution control board's red category, which is not permitted in the city."},
             "why": "Red-category trades are not permitted", "source": "Delhi Pollution Control Committee"},
            {"id": "POLLUTION_CONSENT", "when": {"kinds": ["NEW", "PART_AREA"], "pollution": ["ORANGE", "GREEN"]},
             "then": {"registration": "POLLUTION"},
             "why": "The pollution control board puts this trade in a category that needs its consent",
             "source": "Delhi Pollution Control Committee"},
            {"id": "POLLUTION_WHITE", "when": {"kinds": ["NEW", "PART_AREA"], "pollution": ["WHITE"]},
             "then": {"registration": "POLL_UNDERTAKING"},
             "why": "A white-category trade gives the pollution control board an online undertaking instead of seeking consent",
             "source": "Delhi Pollution Control Committee"},
            {"id": "NO_BUILDING_APPROVAL", "when": {"kinds": ["NEW", "PART_AREA"], "risk": ["HIGH"], "noBuildingApproval": True},
             "then": {"check": {"state": "wait", "what": "Building approval",
                                "text": "Property Tax records no building permission or occupancy certificate for this property. Ask for them at the inspection."}},
             "why": "A high-risk trade should be in a building with an approved plan", "source": "Municipal Corporation of Delhi"},
        ],
    },
    # oversight (TRL-T20): the licensed share the city counts as good, how many records must agree before a place found counts
    # as likely unlicensed, and how many of the lowest wards the Commissioner's home shows
    "reports": {"goodSharePercent": 85, "likelyAt": 2, "homeWards": 12},
    # the City Map: a pin may be dropped at most this far outside the city's ward outlines; a click finds trades this close;
    # "near me" lists what is within this distance of the officer
    "map": {"outsideCityM": 1000, "nearM": 12, "nearMeM": 500,
            # a vending zone this near is named to an officer; a spot or vendor this far outside a zone still counts as in it
            "nearZoneM": 200, "spotSlackM": 15,
            # opens directions to a stop in the phone's map app; {lat} and {lng} are filled in
            "directionsUrl": "https://www.google.com/maps/dir/?api=1&destination={lat},{lng}"},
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
    # a component added after the city stored its own list keeps the shipped code
    return heads.get(component) or DEFAULT_SETTINGS["accountHeads"].get(component) or "AH-TRL-UNMAPPED"


async def gst_on_fee(db: AsyncSession, tenant_id: str, component: str, amount: Any, spot_kind: Optional[str] = None) -> Tuple[Decimal, Decimal]:
    """(percent, tax) on a fee, to the paisa. The kind of part licensed goes before the kind of fee."""
    rules = await get_setting(db, tenant_id, "gst")
    percent = (rules.get("parts") or {}).get(spot_kind or "") or (rules.get("components") or {}).get(component) or 0
    return Decimal(str(percent)), gst_on({"percent": percent}, amount)[1]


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


async def renewal_settings(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    """The renewal rules in force; anything the city's own list does not name keeps the shipped value."""
    return {**DEFAULT_SETTINGS["renewal"], **(await get_setting(db, tenant_id, "renewal") or {})}
