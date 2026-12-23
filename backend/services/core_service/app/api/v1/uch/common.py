"""
What every User Charges route shares: who may do what, the city's settings, numbers, history, messages and the money ledger.

Everything that can be owed is a pair (ref_type, ref_no). USER is an account billed every period; the others are paid once: FINE, PICKUP,
BOOKING, TICKET and PASS (parking), ACTION (a vehicle fined, clamped or towed), LEASE (a contractor's month), EVENT (a road permit).
"""
import datetime
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from fastapi import Depends, Request
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, dumps, forbidden, today, utcnow
from app.core.permission_overrides import get_overrides
from app.core.uch_calc import ZERO, gst_on, money
from app.db.models import User, Ward
from app.db.session import get_read_db
from app.db.uch_models import UchAuditLog, UchCounter, UchEvent, UchLedger, UchMessage, UchSetting, UchUser

ADMIN = {"super_admin", "system_admin", "tenant_admin"}
OFFICER, COMMISSIONER, CASHIER = {"revenue_officer"}, {"commissioner"}, {"cashier"}
INSPECTOR, STAFF_FIELD = {"sanitary_inspector"}, {"sanitation_staff"}
PARKING, CONTRACTOR = {"parking_attendant"}, {"parking_contractor"}
CITIZEN = {"citizen"}
OFFICE = OFFICER | COMMISSIONER | CASHIER | INSPECTOR

PERMISSIONS: Dict[str, Set[str]] = {
    # who is billed, and as what
    "users.view": OFFICE | STAFF_FIELD,
    "users.manage": OFFICER,
    "bulk.manage": OFFICER | INSPECTOR,
    "rates.view": OFFICE,
    "rates.propose": OFFICER,
    "rates.approve": COMMISSIONER,
    # service and bills
    "service.record": OFFICER | INSPECTOR,
    "bills.view": OFFICE | STAFF_FIELD,
    "bills.run": OFFICER,
    # money
    "money.view": OFFICE,
    "payment.collect": OFFICER | CASHIER,
    "payment.field": STAFF_FIELD | INSPECTOR | PARKING,
    "payment.return": OFFICER | CASHIER,
    "dayclose.submit": OFFICER | CASHIER | STAFF_FIELD | INSPECTOR | PARKING,
    "dayclose.verify": CASHIER | OFFICER,
    # recovery and changes to what is owed
    "recovery.manage": OFFICER,
    "concession.ask": OFFICER | CASHIER,
    "concession.decide": OFFICER,
    "dispute.decide": OFFICER,
    "adjust.ask": OFFICER | CASHIER,
    "adjust.approve": COMMISSIONER,
    # in the street
    "fines.view": OFFICE | STAFF_FIELD,
    "fines.issue": INSPECTOR | STAFF_FIELD,
    "pickups.view": OFFICE | STAFF_FIELD,
    "pickups.manage": OFFICER | INSPECTOR,
    "pickups.do": INSPECTOR | STAFF_FIELD,
    "vending.view": OFFICE | STAFF_FIELD,
    "vending.collect": OFFICER | CASHIER | STAFF_FIELD,
    # public places
    "spaces.view": OFFICE,
    "spaces.manage": OFFICER,
    "bookings.decide": OFFICER,
    "bookings.inspect": OFFICER | INSPECTOR,
    "events.view": OFFICE,
    "events.decide": OFFICER | COMMISSIONER,
    "events.inspect": OFFICER | INSPECTOR,
    "orders.do": OFFICER | INSPECTOR | STAFF_FIELD,
    # parking
    "parking.view": OFFICE | PARKING,
    "parking.manage": OFFICER,
    "parking.attend": PARKING,
    "parking.enforce": PARKING | INSPECTOR | OFFICER,
    "parking.contract": CONTRACTOR,
    # oversight, the map and settings
    "home.view": OFFICE,
    "map.view": OFFICE | PARKING | STAFF_FIELD,
    "activity.view": OFFICER | COMMISSIONER,
    "settings.view": OFFICER | COMMISSIONER,
    "settings.manage": COMMISSIONER,
    # a citizen's, organiser's or motorist's own pages
    "portal.use": CITIZEN,
}


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


def role_catalog() -> Set[str]:
    return ADMIN | set().union(*PERMISSIONS.values())


@dataclass
class UchContext:
    tenant_id: str
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str] = None
    ward_ids: Optional[Set[str]] = None  # None: the whole city; field staff with a ward see only that ward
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

    def require(self, *permissions: str) -> None:
        """Any one of these is enough."""
        if not any(self.can(p) for p in permissions):
            raise forbidden(f"Your role does not allow this action ({permissions[0]}). Ask the revenue section's administrator for access.")

    def in_scope(self, column):
        return true() if self.ward_ids is None else column.in_(self.ward_ids or {""})

    def ensure_scope(self, ward_id: Optional[str]) -> None:
        if self.ward_ids is not None and ward_id not in self.ward_ids:
            raise forbidden("This is outside your ward.")

    @property
    def is_citizen(self) -> bool:
        return self.can("portal.use") and not self.can("users.view") and not self.roles & ADMIN


FIELD_ROLES = STAFF_FIELD | PARKING


async def uch_context(request: Request, tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user), db: AsyncSession = Depends(get_read_db)) -> UchContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = UchContext(tenant_id=tenant_id, user=user, username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "UCH")
    if roles and roles <= FIELD_ROLES:
        assigned = await db.scalar(select(User.assigned_ward).where(User.username == username))
        numbers = [int(n) for n in re.findall(r"\d+", assigned or "")]
        if numbers:
            ctx.ward_ids = set((await db.execute(select(Ward.id).where(Ward.tenant_id == tenant_id, Ward.ward_number.in_(numbers)))).scalars().all())
    return ctx


def system_context(tenant_id: str, actor: str = "system") -> UchContext:
    return UchContext(tenant_id=tenant_id, user={}, username=actor, roles={"super_admin"})


# ------------------------------------------------------------------------------------------------
# Settings: everything a council decides is data with the date it applies from
# ------------------------------------------------------------------------------------------------

DEFAULT_SETTINGS: Dict[str, Any] = {
    "integrationLinks": {
        "I-27": {"module": "Property Tax: units, owners and declared guest rooms", "direction": "In", "enabled": True},
        "I-22": {"module": "Trade Licences: licensed trades and vendors", "direction": "In", "enabled": True},
        "I-06": {"module": "Solid Waste: days waste was not collected", "direction": "In", "enabled": False},
        "I-09": {"module": "Finance: bills, receipts and refunds posted to the ledger", "direction": "Out", "enabled": False},
    },
    # the module's own account codes; Finance maps each to its chart of accounts
    "accountHeads": {
        "WASTE_CHARGE": "AH-UCH-1101", "VENDING_FEE": "AH-UCH-1102", "PICKUP_CHARGE": "AH-UCH-1103", "SPACE_CHARGE": "AH-UCH-1104", "PARKING": "AH-UCH-1105",
        "PARKING_LEASE": "AH-UCH-1106", "ROAD_PERMIT": "AH-UCH-1107", "DAMAGE": "AH-UCH-1108", "LATE_FEE": "AH-UCH-1201", "SPOT_FINE": "AH-UCH-1202", "PARKING_FINE": "AH-UCH-1203",
        "CHEQUE_RETURN": "AH-UCH-1301", "GST": "AH-UCH-3301", "DEPOSIT": "AH-UCH-3401", "ADVANCE": "AH-UCH-3402", "REFUND": "AH-UCH-3403",
        "MISSED_REBATE": "AH-UCH-2101", "CONCESSION": "AH-UCH-2102", "WRITE_OFF": "AH-UCH-2103", "CORRECTION": "AH-UCH-2104",
    },
    # what a Property Tax unit or a licensed trade is billed as, until an officer says otherwise
    "categoryRules": {
        "propertyUse": {"RESIDENTIAL": "HOUSEHOLD", "COMMERCIAL": "SHOP", "INSTITUTIONAL": "INSTITUTION", "INDUSTRIAL": "INDUSTRY"},
        "accommodation": {"HOMESTAY": "HOMESTAY", "BNB": "HOMESTAY", "SHORT_TERM": "HOMESTAY", "default": "PG_HOSTEL"},
        "trade": {"tiffin": "EATERY", "bakery": "EATERY", "tea": "EATERY", "lodge": "HOTEL", "hall": "FUNCTION_HALL", "hostel": "PG_HOSTEL", "stay": "HOMESTAY", "clinic": "HOSPITAL",
                  "mill": "INDUSTRY", "press": "MSME", "workshop": "MSME", "office": "OFFICE", "coaching": "OFFICE"},
        "tradeClass": {"E": "INDUSTRY", "H": "PG_HOSTEL", "S": "HOMESTAY"}, "tradeDefault": "SHOP",
        # where a trade's size is not known: the least a trade of this kind is taken to make
        "kgPer100Sqft": {"INDUSTRY": 1, "MSME": 1},
    },
    # a bulk generator: this much a day, or this built-up area, or this many beds
    "bulk": {"kgPerDay": 100, "areaSqft": 50000, "beds": 100, "registerDays": 7, "checkEveryMonths": 6, "chargeProcessed": False},
    "billing": {"dueDays": 20, "cycles": ["MONTHLY", "QUARTERLY", "YEARLY"], "homeCycle": "MONTHLY"},
    "missedRebate": {"enabled": True, "freeDays": 2},
    "lateFee": {"percentPerMonth": 1, "graceDays": 0},
    "combinedBill": {"enabled": True},
    "chequeReturnCharge": 200,
    # GST on each kind of charge, for the council's tax adviser to confirm. `included`: the price people see has the tax in it
    "gst": {
        "WASTE": {"percent": 0, "name": "Waste collection charge"}, "VENDING": {"percent": 0, "name": "Street vending fee"}, "PICKUP": {"percent": 0, "name": "One-time waste pickup"},
        "SPACE": {"percent": 18, "name": "Booking of parks, grounds and halls"}, "PARKING": {"percent": 18, "included": True, "name": "Parking"},
        "LEASE": {"percent": 18, "name": "Parking lots given to contractors"}, "ROAD": {"percent": 0, "name": "Permits to use a road"},
    },
    "collect": {"door": ["CASH", "UPI", "CARD"], "counter": ["CASH", "UPI", "CARD", "CHEQUE", "DD"], "parking": ["CASH", "UPI", "FASTAG"]},
    # reminders and notices: how many days after the last day to pay each one goes, and how long there is to answer it
    "recovery": {"steps": [{"code": "REMINDER", "name": "Reminder", "afterDays": 7, "answerDays": 7}, {"code": "NOTICE", "name": "Notice", "afterDays": 30, "answerDays": 15},
                           {"code": "FINAL", "name": "Final notice", "afterDays": 60, "answerDays": 15}], "leastAmount": 100, "casePrefix": "UC"},
    "concessions": {"decideDays": 7, "kinds": [
        {"code": "BPL", "name": "Below the poverty line", "nameTe": "దారిద్ర్య రేఖకు దిగువన", "percent": 50, "maxMonths": 12, "proof": "Ration card number", "groups": ["HOME"]},
        {"code": "SCHEME", "name": "Under a government scheme", "nameTe": "ప్రభుత్వ పథకం కింద", "percent": 100, "maxMonths": 12, "proof": "Beneficiary number", "groups": ["HOME", "VENDOR"]},
        {"code": "CHARITY", "name": "Charity the council exempts", "nameTe": "మినహాయింపు పొందిన ధార్మిక సంస్థ", "percent": 100, "maxMonths": 36, "proof": "Council resolution number", "groups": ["INSTITUTION"]}]},
    # disputes come through the grievance desk as one of these
    "disputes": {"decideDays": 15, "appeal": "You can appeal to the Commissioner within 30 days of this decision.", "kinds": [
        {"code": "CHARGE", "name": "The waste charge is wrong", "nameTe": "చెత్త రుసుము తప్పుగా ఉంది"}, {"code": "NOT_COLLECTED", "name": "Billed, but waste is not collected", "nameTe": "బిల్లు వచ్చింది, కానీ చెత్త తీసుకెళ్లడం లేదు"},
        {"code": "PAYMENT", "name": "A payment is not shown", "nameTe": "చెల్లింపు కనిపించడం లేదు"}, {"code": "FINE", "name": "A fine is wrong", "nameTe": "జరిమానా తప్పు"},
        {"code": "BOOKING", "name": "A booking, permit or deposit", "nameTe": "బుకింగ్, అనుమతి లేదా డిపాజిట్"}, {"code": "PARKING", "name": "Parking charge, fine or towing", "nameTe": "పార్కింగ్ రుసుము, జరిమానా లేదా టోయింగ్"}]},
    "fines": {"payDays": 7, "repeatMonths": 12, "repeatTimes": 3, "kinds": [
        {"code": "LITTER", "name": "Throwing waste in public", "nameTe": "బహిరంగంగా చెత్త వేయడం", "amounts": [100, 200, 500]}, {"code": "UNSORTED", "name": "Waste not separated", "nameTe": "చెత్తను వేరు చేయకపోవడం", "amounts": [100, 200, 500]},
        {"code": "BURNING", "name": "Burning waste", "nameTe": "చెత్తను కాల్చడం", "amounts": [500, 1000, 2000]}, {"code": "DEBRIS", "name": "Dumping building debris", "nameTe": "నిర్మాణ వ్యర్థాలను పడేయడం", "amounts": [5000, 10000, 25000]},
        {"code": "PLASTIC", "name": "Banned plastic", "nameTe": "నిషేధిత ప్లాస్టిక్", "amounts": [500, 1000, 2000]}, {"code": "SPITTING", "name": "Spitting or urinating in public", "nameTe": "బహిరంగంగా ఉమ్మివేయడం లేదా మూత్రవిసర్జన", "amounts": [100, 200, 500]}]},
    "pickup": {"leadDays": 1, "kinds": [
        {"code": "DEBRIS", "name": "Building debris", "nameTe": "నిర్మాణ వ్యర్థాలు", "unit": "tonne", "unitTe": "టన్ను", "base": 500, "perUnit": 300}, {"code": "EVENT", "name": "Waste from an event", "nameTe": "కార్యక్రమం వ్యర్థాలు", "unit": "guest", "unitTe": "అతిథి", "base": 500, "perUnit": 2},
        {"code": "GARDEN", "name": "Garden waste", "nameTe": "తోట వ్యర్థాలు", "unit": "load", "unitTe": "లోడు", "base": 0, "perUnit": 400}, {"code": "BULKY", "name": "Old furniture and bulky things", "nameTe": "పాత ఫర్నిచర్, పెద్ద వస్తువులు", "unit": "piece", "unitTe": "వస్తువు", "base": 100, "perUnit": 100}]},
    # street vending: a month's fee by kind of vendor and zone, the fee a day in time-shared markets, food trucks and markets by the month
    "vending": {"monthly": {"STATIONARY": {"FREE": 200, "RESTRICTED": 400}, "MOBILE": {"FREE": 150, "RESTRICTED": 250}}, "daily": {"TIME_SHARED": {"FREE": 20, "RESTRICTED": 30}}, "upkeepMonthly": 50,
                "units": {"FOOD_TRUCK": 1500, "ROUTE_TRUCK": 1200, "GAS_CART": 300, "NIGHT_MARKET_STALL": 400}, "blockRenewalOver": 0},
    "spaces": {
        "kinds": [{"code": "PARK", "name": "Park", "nameTe": "పార్కు"}, {"code": "GROUND", "name": "Ground", "nameTe": "మైదానం"}, {"code": "THEATRE", "name": "Open-air theatre", "nameTe": "బహిరంగ రంగస్థలం"}, {"code": "HALL", "name": "Community hall", "nameTe": "కమ్యూనిటీ హాలు"}, {"code": "OPEN", "name": "Open space", "nameTe": "ఖాళీ స్థలం"}],
        "purposes": [{"code": "FAMILY", "name": "Wedding or family function", "nameTe": "వివాహం లేదా కుటుంబ వేడుక"}, {"code": "CULTURAL", "name": "Cultural or religious event", "nameTe": "సాంస్కృతిక లేదా మతపరమైన కార్యక్రమం"},
                     {"code": "MEETING", "name": "Community meeting", "nameTe": "సమావేశం"}, {"code": "FITNESS", "name": "Yoga or fitness group", "nameTe": "యోగా లేదా వ్యాయామ బృందం"},
                     {"code": "EXHIBITION", "name": "Exhibition or fair", "nameTe": "ప్రదర్శన లేదా జాతర"}, {"code": "SHOOT", "name": "Film or photo shoot", "nameTe": "సినిమా లేదా ఫోటో షూటింగ్"}],
        "decideDays": 3, "payHours": 48, "aheadDays": 180, "leadDays": 1, "policeOver": 300, "refundDays": 7,
        "cancel": [{"daysBefore": 7, "refundPercent": 100}, {"daysBefore": 2, "refundPercent": 50}, {"daysBefore": 0, "refundPercent": 0}],
    },
    "parking": {
        "classes": [{"code": "TWO", "name": "Two-wheeler", "nameTe": "ద్విచక్ర వాహనం", "commercial": False}, {"code": "CAR", "name": "Car", "nameTe": "కారు", "commercial": False}, {"code": "AUTO", "name": "Auto or taxi", "nameTe": "ఆటో లేదా టాక్సీ", "commercial": True},
                    {"code": "GOODS", "name": "Goods vehicle or lorry", "nameTe": "సరుకు వాహనం లేదా లారీ", "commercial": True}, {"code": "BUS", "name": "Private bus", "nameTe": "ప్రైవేట్ బస్సు", "commercial": True}, {"code": "COACH", "name": "Tourist coach", "nameTe": "పర్యాటక బస్సు", "commercial": True}],
        "zones": [{"code": "A", "name": "Zone A, city centre"}, {"code": "B", "name": "Zone B, other market areas"}],
        "kinds": [{"code": "ROAD", "name": "Bays along a road", "nameTe": "రోడ్డు పక్కన పార్కింగ్"}, {"code": "LOT", "name": "Parking lot", "nameTe": "పార్కింగ్ స్థలం"}, {"code": "BUILDING", "name": "Parking building", "nameTe": "పార్కింగ్ భవనం"}, {"code": "GROUND", "name": "Open ground", "nameTe": "ఖాళీ మైదానం"}],
        "roadTimes": 2, "graceMinutes": 10, "peaks": [{"days": [1, 2, 3, 4, 5, 6, 7], "from": "17:00", "to": "21:00", "times": 1.5}],
        # high demand: once this share of the bays is full, the price goes up by this much (0 switches it off)
        "fullTimes": {"overPercent": 85, "times": 1.25},
        "junctionM": 25, "residentLimit": 2, "leaseDueDays": 10, "overstayAfterMinutes": 30,
        "fines": [{"code": "NO_PARKING", "name": "Parked where parking is not allowed", "amount": 500}, {"code": "OVERSTAY", "name": "Stayed long past the time paid for", "amount": 200},
                  {"code": "NOT_PAID", "name": "Parked without paying", "amount": 200}, {"code": "BLOCKING", "name": "Blocking a road, gate or footpath", "amount": 1000}],
        "clampCharge": {"TWO": 200, "default": 500}, "towCharge": {"TWO": 300, "CAR": 1000, "default": 2500},
    },
    # public use of roads: each kind's fee, deposit, departments and conditions. The council may make any of them free
    "roads": {
        "decideDaysBefore": 7, "leadDays": 10, "committeeYears": 5, "largeCrowd": 500, "festivals": [],
        "kinds": [
            {"code": "PROCESSION", "name": "Religious procession or immersion", "nameTe": "మత ఊరేగింపు లేదా నిమజ్జనం", "route": True, "base": 500, "perDay": 0, "per100m": 20, "deposit": 5000, "concessionPercent": 50, "nocs": ["POLICE", "TRAFFIC"], "yearly": True},
            {"code": "PANDAL", "name": "Festival pandal or arch", "nameTe": "పండుగ మండపం లేదా ఆర్చి", "route": False, "base": 300, "perDay": 100, "per100sqm": 200, "deposit": 5000, "concessionPercent": 50, "nocs": ["POLICE", "TRAFFIC", "FIRE"], "yearly": True},
            {"code": "RALLY", "name": "Rally or march", "nameTe": "ర్యాలీ లేదా ప్రదర్శన", "route": True, "base": 2000, "per100m": 50, "per100people": 50, "deposit": 10000, "nocs": ["POLICE", "TRAFFIC"]},
            {"code": "WEDDING", "name": "Wedding procession", "nameTe": "పెళ్లి ఊరేగింపు", "route": True, "base": 1000, "per100m": 50, "deposit": 2000, "nocs": ["POLICE", "TRAFFIC"]},
            {"code": "FEAST", "name": "Community feast", "nameTe": "సామూహిక భోజనం", "route": False, "base": 500, "perDay": 200, "deposit": 3000, "concessionPercent": 100, "nocs": ["POLICE"], "yearly": True},
            {"code": "SHOOT", "name": "Film or advertisement shoot", "nameTe": "సినిమా లేదా ప్రకటన చిత్రీకరణ", "route": False, "base": 5000, "perDay": 10000, "per100sqm": 500, "deposit": 25000, "nocs": ["POLICE", "TRAFFIC"]}],
        "nocs": {"POLICE": "Police", "TRAFFIC": "Traffic police", "FIRE": "Fire department"},
        "conditions": ["The road and footpath are not dug or broken", "Sound stays within the limit and stops by 10 pm", "Volunteers keep one lane open for ambulances and fire engines",
                       "Fire extinguishers are kept at the site", "The site is cleaned and put back as it was"],
    },
    # who does the work a booking or permit needs, until their own modules can take a work order (I-36)
    "departments": {"SANITATION": "Sanitation", "LIGHTING": "Street lights", "WATER": "Water supply", "ENGINEERING": "Engineering"},
    "orders": {"PROCESSION": [["SANITATION", "Clean the route after the procession"], ["LIGHTING", "Check the lights along the route"], ["ENGINEERING", "Barricades and a check of the road"]],
               "PANDAL": [["SANITATION", "Bins at the pandal, emptied every day"], ["LIGHTING", "Check the lights near the pandal"], ["WATER", "A water tanker at the pandal"]],
               "FEAST": [["SANITATION", "Bins and cleaning after the feast"], ["WATER", "A water tanker at the feast"]], "RALLY": [["SANITATION", "Clean the route after the rally"], ["ENGINEERING", "Barricades along the route"]],
               "WEDDING": [["SANITATION", "Clean the route after the procession"]], "SHOOT": [["ENGINEERING", "Barricades around the site"]]},
}


async def get_setting(db: AsyncSession, tenant_id: str, key: str, as_of: Optional[datetime.date] = None) -> Any:
    """The value in force on `as_of` (default today); the shipped default when the city has not set one."""
    row = await db.scalar(select(UchSetting).where(UchSetting.tenant_id == tenant_id, UchSetting.key == key, UchSetting.effective_from <= (as_of or today()))
                          .order_by(UchSetting.effective_from.desc(), UchSetting.created_at.desc()).limit(1))
    if row is not None:
        return json.loads(row.value_json)
    if key not in DEFAULT_SETTINGS:
        raise KeyError(key)
    return json.loads(json.dumps(DEFAULT_SETTINGS[key]))


def named(rows: Sequence[Dict], code: str) -> Optional[Dict]:
    return next((r for r in rows if r["code"] == code), None)


# ------------------------------------------------------------------------------------------------
# Numbers, history, audit and messages
# ------------------------------------------------------------------------------------------------

async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(UchCounter).where(UchCounter.tenant_id == tenant_id, UchCounter.name == name).with_for_update())
    if row is None:
        row = UchCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


async def take_numbers(db: AsyncSession, tenant_id: str, name: str, count: int) -> int:
    """Takes `count` numbers at once and returns the first, for long runs."""
    first = await next_number(db, tenant_id, name)
    if count > 1:
        row = await db.scalar(select(UchCounter).where(UchCounter.tenant_id == tenant_id, UchCounter.name == name).with_for_update())
        row.value += count - 1
        await db.flush()
    return first


async def new_doc_no(db: AsyncSession, tenant_id: str, prefix: str, counter: str) -> str:
    return f"{prefix}-{tenant_id}-{today():%Y%m}-{await next_number(db, tenant_id, counter):06d}"


def audit(db: AsyncSession, ctx: UchContext, action: str, entity_type: str, entity_id: Optional[str], old: Any = None, new: Any = None) -> None:
    db.add(UchAuditLog(tenant_id=ctx.tenant_id, actor=ctx.username, ip_address=ctx.ip, action=action, entity_type=entity_type, entity_id=entity_id,
                       old_json=None if old is None else dumps(old), new_json=None if new is None else dumps(new)))


def note(db: AsyncSession, ctx: UchContext, ref_type: str, ref_no: str, text: str, public: bool = True) -> None:
    """One line in a record's history."""
    db.add(UchEvent(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, text=text, is_public=public, actor=ctx.username))


async def history(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str, public: bool = False) -> List[Dict]:
    stmt = select(UchEvent).where(UchEvent.tenant_id == tenant_id, UchEvent.ref_type == ref_type, UchEvent.ref_no == ref_no)
    if public:
        stmt = stmt.where(UchEvent.is_public.is_(True))
    rows = (await db.execute(stmt.order_by(UchEvent.at.desc(), UchEvent.id))).scalars().all()
    return [{"text": e.text, "at": e.at, **({} if public else {"actor": e.actor})} for e in rows]


async def tell(db: AsyncSession, tenant_id: str, mobile: Optional[str], template: str, en: str, te: str, *, ref: Tuple[str, str], once: Optional[str] = None, first: bool = False) -> bool:
    """An SMS through the stand-in sender. False when the same message has gone already. `first`: it cannot have (its number was made just now), so a long run need not look."""
    if once and not first and await db.scalar(select(UchMessage.id).where(UchMessage.tenant_id == tenant_id, UchMessage.dedupe_key == once)):
        return False
    db.add(UchMessage(tenant_id=tenant_id, recipient=mobile, template=template, message_en=en, message_te=te, ref_type=ref[0], ref_no=ref[1], dedupe_key=once,
                      status="LOGGED_STAND_IN" if mobile else "NO_RECIPIENT"))
    return True


def local_now() -> datetime.datetime:
    """The city's clock, without a zone: bookings and permits are kept in it."""
    return utcnow() + BUSINESS_UTC_OFFSET


def day_text(day: datetime.date) -> str:
    return f"{day.day} {day:%b %Y}"


def when_text(moment: datetime.datetime) -> str:
    clock = f"{moment:%I:%M %p}".lstrip("0").lower()
    return f"{day_text(moment.date())}, {clock}"


def span_text(starts: datetime.datetime, ends: datetime.datetime) -> str:
    """From when to when, with the day said once when both are on it."""
    return f"{when_text(starts)} to {when_text(ends).split(', ', 1)[1] if starts.date() == ends.date() else when_text(ends)}"


def mask_mobile(mobile: Optional[str]) -> Optional[str]:
    return f"{'X' * 6}{mobile[-4:]}" if mobile and len(mobile) >= 4 else None


async def wards_of(db: AsyncSession, tenant_id: str) -> Dict[str, Ward]:
    return {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id).order_by(Ward.ward_number))).scalars().all()}


def ward_number(wards: Dict[str, Ward], ward_id: Optional[str]) -> Optional[int]:
    w = wards.get(ward_id or "")
    return w.ward_number if w else None


async def ward_here(db: AsyncSession, tenant_id: str, lat: float, lng: float) -> Optional[str]:
    """The ward a place on the map is in."""
    from app.api.v1.grv.common import ward_at
    return (await ward_at(db, tenant_id, lat, lng))[0]


async def ward_or_refuse(db: AsyncSession, ctx: UchContext, ward_id: str) -> Ward:
    w = await db.scalar(select(Ward).where(Ward.id == ward_id, Ward.tenant_id == ctx.tenant_id))
    if w is None:
        raise bad_request("Choose a ward of this city.")
    return w


# ------------------------------------------------------------------------------------------------
# The ledger
# ------------------------------------------------------------------------------------------------

@dataclass
class Ref:
    """What an entry is about."""
    type: str
    no: str
    ward_id: Optional[str] = None
    user_id: Optional[str] = None
    name: str = ""
    mobile: Optional[str] = None
    label: str = ""  # "Parking pass UPP-..." for messages and the counter


def user_ref(u: UchUser) -> Ref:
    return Ref("USER", u.user_no, u.ward_id, u.id, u.name, u.mobile, f"account {u.user_no}")


async def heads_of(db: AsyncSession, ctx: UchContext) -> Dict[str, str]:
    if "heads" not in ctx.extra:
        ctx.extra["heads"] = await get_setting(db, ctx.tenant_id, "accountHeads")
    return ctx.extra["heads"]


async def post(db: AsyncSession, ctx: UchContext, ref: Ref, txn_type: str, component: str, bucket: str, amount: Any, *, on: Optional[datetime.date] = None,
               narration: str = "", reference: Optional[str] = None, mode: Optional[str] = None, receipt_id: Optional[str] = None, reversal_of: Optional[UchLedger] = None) -> None:
    amount = money(amount)
    if amount == 0:
        return
    db.add(UchLedger(tenant_id=ctx.tenant_id, ref_type=ref.type, ref_no=ref.no, user_id=ref.user_id, ward_id=ref.ward_id, entry_date=on or today(), txn_type=txn_type, component=component,
                     bucket=bucket, account_head=(await heads_of(db, ctx)).get(component) or "AH-UCH-UNMAPPED", amount=amount, payment_mode=mode, reference_no=reference or ref.no,
                     receipt_id=receipt_id, is_reversal=reversal_of is not None, reversal_of_id=reversal_of.id if reversal_of else None, narration=narration or None, created_by=ctx.username))


async def balances(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> Dict[str, Decimal]:
    await db.flush()
    rows = (await db.execute(select(UchLedger.bucket, func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.ref_type == ref_type, UchLedger.ref_no == ref_no)
                             .group_by(UchLedger.bucket))).all()
    return {b: money(v) for b, v in rows}


def owed(bal: Dict[str, Decimal]) -> Decimal:
    """What is to be paid; a deposit held is not money towards it, an advance is."""
    return money(sum((v for b, v in bal.items() if b != "DEPOSIT"), ZERO))


async def owed_by(db: AsyncSession, tenant_id: str, ref_type: str, numbers: Sequence[str]) -> Dict[str, Decimal]:
    """number -> what is owed, for a list on screen."""
    if not numbers:
        return {}
    rows = (await db.execute(select(UchLedger.ref_no, func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.ref_type == ref_type, UchLedger.ref_no.in_(list(numbers)),
                                                                                         UchLedger.bucket != "DEPOSIT").group_by(UchLedger.ref_no))).all()
    return {no: money(v) for no, v in rows}


async def charge_once(db: AsyncSession, ctx: UchContext, ref: Ref, component: str, amount: Any, *, gst: Any = 0, deposit: Any = 0, text: str = "", txn: str = "FEE") -> None:
    """A one-time charge, its tax and its deposit, each on its own account."""
    await post(db, ctx, ref, txn, component, "FEE", amount, narration=text)
    await post(db, ctx, ref, "FEE", "GST", "FEE", gst, narration=f"GST: {text}")
    await post(db, ctx, ref, "FEE", "DEPOSIT", "FEE", deposit, narration=f"Refundable deposit: {text}")


async def take_off(db: AsyncSession, ctx: UchContext, ref: Ref, amount: Any, component: str, txn: str, text: str) -> Decimal:
    """Lowers what is owed by up to `amount`, newest bucket last, and returns what was taken off."""
    from app.core.uch_calc import split_payment
    bal = await balances(db, ctx.tenant_id, ref.type, ref.no)
    done = ZERO
    for bucket, part in split_payment(money(amount), bal).items():
        if bucket != "ADVANCE":
            await post(db, ctx, ref, txn, component, bucket, -part, narration=text)
            done += part
    return done


async def tax_for(db: AsyncSession, ctx: UchContext, kind: str, amount: Any) -> Tuple[Decimal, Decimal]:
    return gst_on((await get_setting(db, ctx.tenant_id, "gst")).get(kind) or {}, amount)
