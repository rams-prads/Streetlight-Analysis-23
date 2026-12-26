"""
Module 3 (GRV) start-up data.

Always (any environment): the departments that resolve complaints, the kinds of complaint with their time limits and the words
that point to each, for the city. Who receives what and every time limit are PLACEHOLDERS until the city confirms them; they
are changed on the Departments and time limits screen, never in code.

Development only: the grievance cell, call centre and department staff accounts, and about 30 demo complaints in every state
(new, being worked on, late and escalated, fixed and rated, reopened, joined as repeats, waiting for more time, VIP), made
through the module's own functions so the dashboard shows real numbers.
"""
import datetime
import json
import logging
import struct
import zlib
from typing import Dict, List, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.db.grv_handoff_models import GrvHandoffRule
from app.db.grv_models import (
    GrvAsset, GrvAssetType, GrvCategory, GrvCategoryRule, GrvCounter, GrvDepartment, GrvEvidence, GrvGrievanceDay, GrvSetting, GrvSubcategory, GrvRepresentative, GrvTicket, GrvTicketEvent, utcnow,
)
from app.db.models import User, Ward

logger = logging.getLogger(__name__)

TENANT = "GWMC"
SEED_ACTOR = "system.seed"
DEMO_PASSWORD = "Grievance@123"

GRV_USERS = [
    # username, full name, role
    ("grievance.officer@gwmc.gov.in", "R. Swathi (Grievance Cell Officer)", "grievance_officer"),
    ("call.centre@gwmc.gov.in", "P. Naveen (Call Centre Agent)", "call_centre_agent"),
    ("health.officer@gwmc.gov.in", "Dr. A. Ramesh (Health Officer)", "health_officer"),
    ("sanitary.inspector@gwmc.gov.in", "G. Mallesh (Sanitary Inspector)", "sanitary_inspector"),
    ("ee.engineering@gwmc.gov.in", "V. Prasad (Executive Engineer)", "engineering_officer"),
    ("ae.roads@gwmc.gov.in", "S. Kavitha (Assistant Engineer, Roads)", "assistant_engineer"),
    ("ae.electrical@gwmc.gov.in", "M. Ravi (Assistant Engineer, Electrical)", "assistant_engineer"),
    ("addl.commissioner@gwmc.gov.in", "K. Srinivasa Rao (Additional Commissioner)", "additional_commissioner"),  # RTI first appeals
]
# Accounts made by the Water and Property Tax seeds that also work complaints
SHARED_ACCOUNTS = ["water.officer@gwmc.gov.in", "water.fieldstaff@gwmc.gov.in", "commissioner@gwmc.gov.in", "csc.operator@gwmc.gov.in",
                   "revenue.officer@gwmc.gov.in", "revenue.inspector@gwmc.gov.in", "planner@gwmc.gov.in"]

NODAL = "grievance.officer@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
DEMO_WARDS = [14, 22, 35, 48, 56]

# code, English, Telugu, officer, field staff, ward assignee (every demo ward), escalation chain
DEPARTMENTS = [
    ("WATER", "Water supply", "నీటి సరఫరా", "water.officer@gwmc.gov.in", ["water.fieldstaff@gwmc.gov.in"], "water.fieldstaff@gwmc.gov.in",
     ["water.officer@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("SANITATION", "Public health and sanitation", "ప్రజారోగ్యం మరియు పారిశుధ్యం", "health.officer@gwmc.gov.in",
     ["sanitary.inspector@gwmc.gov.in"], "sanitary.inspector@gwmc.gov.in", ["health.officer@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("ENGINEERING", "Engineering: roads and drains", "ఇంజనీరింగ్: రోడ్లు, కాలువలు", "ee.engineering@gwmc.gov.in",
     ["ae.roads@gwmc.gov.in"], "ae.roads@gwmc.gov.in", ["ee.engineering@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("STREET_LIGHTS", "Street lights", "వీధి దీపాలు", "ee.engineering@gwmc.gov.in", ["ae.electrical@gwmc.gov.in"],
     "ae.electrical@gwmc.gov.in", ["ee.engineering@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("REVENUE", "Property tax and revenue", "ఆస్తి పన్ను, రెవెన్యూ", "revenue.officer@gwmc.gov.in", ["revenue.inspector@gwmc.gov.in"], None,
     ["revenue.officer@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("TOWN_PLANNING", "Town planning", "పట్టణ ప్రణాళిక", "planner@gwmc.gov.in", [], None, ["planner@gwmc.gov.in", NODAL, COMMISSIONER]),
    ("GENERAL", "Grievance cell", "ఫిర్యాదుల విభాగం", NODAL, [], None, [NODAL, COMMISSIONER]),
]

# code, department, English, Telugu, time limit (hours), priority, words that point to it, icon
CATEGORIES = [
    ("NO_WATER", "WATER", "No water supply", "నీటి సరఫరా లేదు", 24, "HIGH", ["no water", "water not coming", "no supply", "water supply", "not received water"], "ri-drop-line"),
    ("PIPE_LEAK", "WATER", "Pipeline leak or burst", "పైప్‌లైన్ లీకేజీ", 24, "HIGH", ["leak", "leakage", "leaking", "burst", "pipeline", "pipe broken"], "ri-contrast-drop-2-line"),
    ("DIRTY_WATER", "WATER", "Dirty or smelly water", "మురికి నీరు", 24, "HIGH", ["dirty water", "smell", "contaminated", "muddy", "yellow water", "worms"], "ri-flask-line"),
    ("LOW_PRESSURE", "WATER", "Low water pressure", "తక్కువ నీటి ఒత్తిడి", 72, "NORMAL", ["low pressure", "pressure", "slow water"], "ri-dashboard-3-line"),
    ("GARBAGE", "SANITATION", "Garbage not collected", "చెత్త సేకరించలేదు", 24, "NORMAL", ["garbage", "waste", "trash", "dustbin", "dump", "not collected", "rubbish"], "ri-delete-bin-6-line"),
    ("DRAIN_BLOCK", "SANITATION", "Drain blocked or overflowing", "కాలువ మూసుకుపోయింది", 48, "HIGH", ["drain", "sewage", "overflow", "overflowing", "gutter", "nala", "manhole"], "ri-water-flash-line"),
    ("DEAD_ANIMAL", "SANITATION", "Dead animal to be removed", "చనిపోయిన జంతువు తొలగింపు", 12, "HIGH", ["dead animal", "dead dog", "dead cow", "dead pig", "carcass"], "ri-alarm-warning-line"),
    ("MOSQUITO", "SANITATION", "Mosquitoes, fogging needed", "దోమలు, ఫాగింగ్ అవసరం", 72, "NORMAL", ["mosquito", "mosquitoes", "fogging", "dengue", "malaria"], "ri-bug-line"),
    ("STRAY_DOGS", "SANITATION", "Stray dogs", "వీధి కుక్కలు", 72, "NORMAL", ["stray dog", "stray dogs", "dog bite", "dogs"], "ri-footprint-line"),
    ("POTHOLE", "ENGINEERING", "Pothole or damaged road", "గుంతలు, దెబ్బతిన్న రోడ్డు", 168, "NORMAL", ["pothole", "potholes", "road damaged", "damaged road", "broken road", "road"], "ri-road-map-line"),
    ("WATERLOGGING", "ENGINEERING", "Water standing after rain", "వర్షపు నీరు నిలిచిపోయింది", 48, "HIGH", ["waterlogging", "water logging", "flooded", "stagnant", "rain water", "standing water"], "ri-rainy-line"),
    ("FOOTPATH", "ENGINEERING", "Broken footpath or drain cover", "విరిగిన ఫుట్‌పాత్, కాలువ మూత", 120, "NORMAL", ["footpath", "drain cover", "slab", "manhole cover", "open drain"], "ri-walk-line"),
    ("LIGHT_OUT", "STREET_LIGHTS", "Street light not working", "వీధి దీపం పనిచేయడం లేదు", 48, "NORMAL", ["street light", "streetlight", "light not working", "lamp", "dark", "lights"], "ri-lightbulb-line"),
    ("LIGHT_DAY", "STREET_LIGHTS", "Street light on during the day", "పగలు వెలుగుతున్న వీధి దీపం", 72, "NORMAL", ["on during the day", "burning in the day", "day time", "daytime"], "ri-sun-line"),
    ("TAX_BILL", "REVENUE", "Property tax bill wrong", "ఆస్తి పన్ను బిల్లు తప్పు", 168, "NORMAL", ["property tax", "tax bill", "assessment", "tax"], "ri-bill-line"),
    ("PAYMENT_MISSING", "REVENUE", "Payment not shown", "చెల్లింపు కనిపించడం లేదు", 72, "NORMAL", ["paid but", "payment not", "receipt", "not updated"], "ri-file-paper-2-line"),
    ("ILLEGAL_BUILDING", "TOWN_PLANNING", "Building without permission", "అనుమతి లేని నిర్మాణం", 336, "NORMAL", ["unauthorised", "unauthorized", "illegal construction", "without permission", "construction"], "ri-building-2-line"),
    ("ENCROACHMENT", "TOWN_PLANNING", "Road or footpath taken over", "రోడ్డు ఆక్రమణ", 168, "NORMAL", ["encroachment", "encroached", "occupied the road", "shop on footpath"], "ri-store-2-line"),
    ("OTHER", "GENERAL", "Something else", "ఇతర సమస్య", 168, "NORMAL", [], "ri-question-line"),
]

# Kinds settled at a desk: a photo of the result is enough (changed on the Rules screen)
OFFICE_KINDS = ["TAX_BILL", "PAYMENT_MISSING", "OTHER"]


# Kinds added with the call-for-service list (SRS module 3, "Call-for-service catalogue"); same columns as CATEGORIES
SERVICE_KINDS = [
    ("PUBLIC_TOILET", "SANITATION", "Public toilet dirty or broken", "పబ్లిక్ టాయిలెట్ మురికిగా లేదా పాడై ఉంది", 24, "NORMAL", ["toilet", "urinal", "washroom"], "ri-hand-sanitizer-line"),
    ("TREES", "ENGINEERING", "Trees and branches", "చెట్లు, కొమ్మలు", 168, "NORMAL", ["fallen tree", "tree fell", "a tree", "trees", "branches", "sapling"], "ri-plant-line"),
    ("FIRE_RISK", "GENERAL", "Fire risk in a building", "భవనంలో అగ్ని ప్రమాద ముప్పు", 72, "HIGH", ["fire hazard", "fire risk", "fire exit", "fire extinguisher"], "ri-fire-line"),
    ("ASK_INFO", "GENERAL", "A question about a service", "సేవ గురించి ప్రశ్న", 72, "NORMAL", ["i want to know", "please tell me", "what are the timings"], "ri-information-line"),
    ("SUGGESTION", "GENERAL", "A suggestion for the city", "నగరానికి ఒక సూచన", 360, "NORMAL", ["suggest", "suggestion"], "ri-chat-smile-2-line"),
]

# kind -> request type, owning module (platform module codes), and its sub-categories:
# (code, English, Telugu, time limit in hours or None for the kind's, request type or None for the kind's, words)
C, S = "COMPLAINT", "SERVICE_REQUEST"
TAXONOMY = {
    "NO_WATER": (C, "WTR", [("WHOLE_AREA", "No water in the whole area", "ప్రాంతమంతా నీరు లేదు", None, None, ["whole", "colony", "entire", "block"]),
                            ("ONE_HOUSE", "No water in one house", "ఒక ఇంట్లో నీరు లేదు", None, None, ["our house", "my house"]),
                            ("TANKER", "Send a water tanker", "నీటి ట్యాంకర్ పంపండి", 12, S, ["tanker"])]),
    "PIPE_LEAK": (C, "WTR", [("BURST", "Main pipe burst", "ప్రధాన పైపు పగిలింది", 12, None, ["burst"]), ("LEAK", "Small leak", "చిన్న లీకేజీ", 48, None, ["leak", "leaking"])]),
    "DIRTY_WATER": (C, "WTR", []),
    "LOW_PRESSURE": (C, "WTR", []),
    "GARBAGE": (C, "SWM", [("NOT_LIFTED", "Collection missed", "చెత్త సేకరణ రాలేదు", None, None, ["not collected", "not come", "not lifted"]),
                           ("DUMPED", "Dumped on open land", "ఖాళీ స్థలంలో చెత్త వేశారు", 168, None, ["open plot", "dumped", "dumping"]),
                           ("BIN_FULL", "Bin overflowing", "చెత్త డబ్బా నిండిపోయింది", None, None, ["bin", "bins", "dustbin"]),
                           ("BULK", "Take away bulky or building waste", "పెద్ద లేదా నిర్మాణ వ్యర్థాలు తీసుకెళ్లండి", 48, S, ["debris", "furniture", "construction waste"])]),
    "DRAIN_BLOCK": (C, "WTR", [("SEWER", "Sewer or manhole overflowing", "మురుగు కాలువ పొంగుతోంది", 24, None, ["sewage", "manhole", "sewer"]),
                               ("SIDE_DRAIN", "Roadside drain blocked", "రోడ్డు పక్క కాలువ మూసుకుపోయింది", None, None, ["drain in front", "gutter"]),
                               ("DESLUDGE", "Empty a septic tank", "సెప్టిక్ ట్యాంక్ ఖాళీ చేయండి", 72, S, ["septic"])]),
    "DEAD_ANIMAL": (C, "SWM", [("SMALL", "Dog, cat or other small animal", "కుక్క, పిల్లి వంటి చిన్న జంతువు", 6, None, ["dog", "cat"]),
                               ("LARGE", "Cow, buffalo or other large animal", "ఆవు, గేదె వంటి పెద్ద జంతువు", None, None, ["cow", "buffalo", "pig"])]),
    "MOSQUITO": (S, "SWM", []),
    "STRAY_DOGS": (S, "SWM", [("BITE", "Someone was bitten", "ఎవరినైనా కరిచింది", 24, C, ["bite", "bitten"]),
                              ("STERILISE", "Catch, sterilise and vaccinate", "పట్టుకొని స్టెరిలైజ్ చేసి టీకా వేయండి", None, None, ["sterilise", "vaccinate"])]),
    "PUBLIC_TOILET": (C, "SWM", [("CLEAN", "Needs cleaning", "శుభ్రం చేయాలి", None, None, ["dirty", "smell", "clean"]), ("REPAIR", "Something is broken", "ఏదో పాడైంది", None, None, ["broken", "no water", "door"])]),
    "POTHOLE": (C, "ENG", [("DEEP", "Deep, people are falling", "లోతైనది, జనం పడిపోతున్నారు", 48, None, ["deep", "accident", "falling"]),
                           ("BREAKER", "Speed breaker or road sign wanted", "స్పీడ్ బ్రేకర్ లేదా రోడ్డు గుర్తు కావాలి", 360, S, ["speed breaker", "sign board", "signboard"])]),
    "WATERLOGGING": (C, "ENG", []),
    "FOOTPATH": (C, "ENG", [("COVER", "Drain cover missing or broken", "కాలువ మూత లేదు లేదా విరిగింది", 24, None, ["cover", "open drain"]), ("PATH", "Footpath broken", "ఫుట్‌పాత్ విరిగింది", None, None, ["footpath"])]),
    "LIGHT_OUT": (C, "SLM", [("ONE", "One light", "ఒక దీపం", None, None, ["pole number", "one light"]), ("ROW", "Several lights or a dark street", "అనేక దీపాలు లేదా చీకటి వీధి", None, None, ["lights", "dark"]),
                             ("WIRE", "Hanging wire or damaged pole", "వేలాడే వైరు లేదా దెబ్బతిన్న స్తంభం", 4, None, ["wire", "wiring", "damaged pole", "shock"]),
                             ("NEW", "A new street light is wanted", "కొత్త వీధి దీపం కావాలి", 360, S, ["new light", "new street light", "no light"])]),
    "LIGHT_DAY": (C, "SLM", []),
    "TAX_BILL": (C, "PTX", []),
    "PAYMENT_MISSING": (C, "PTX", []),
    "ILLEGAL_BUILDING": (C, "TPL", []),
    "ENCROACHMENT": (C, "TPL", [("SHOP", "By a shop or stall", "దుకాణం లేదా స్టాల్", None, None, ["shop", "stall"]), ("HOARDING", "Hoarding or banner without permission", "అనుమతి లేని హోర్డింగ్ లేదా బ్యానర్", None, None, ["hoarding", "banner"])]),
    "TREES": (S, "PRK", [("FALLEN", "Fallen across a road or on a building", "రోడ్డుపై లేదా భవనంపై పడిపోయింది", 4, C, ["fallen", "fell"]), ("UNSAFE", "Dead or about to fall", "ఎండిపోయింది లేదా పడిపోయేలా ఉంది", 48, C, ["dead tree", "about to fall", "leaning"]),
                         ("PRUNE", "Cut back branches", "కొమ్మలు కత్తిరించండి", None, None, ["branches", "prune", "trim"]), ("PLANT", "Plant a tree or give saplings", "చెట్టు నాటండి లేదా మొక్కలు ఇవ్వండి", 720, None, ["sapling", "plant"])]),
    "FIRE_RISK": (C, "FNC", []),
    "ASK_INFO": ("INFORMATION", None, []),
    "SUGGESTION": ("SUGGESTION", None, []),
    "OTHER": (C, None, []),
}


async def _seed_taxonomy(db: AsyncSession) -> None:
    """Sub-categories, request types and owning modules (SRS GRV-FR-009). Once per city: after that the grievance cell keeps them."""
    if await db.scalar(select(GrvCategoryRule.id).where(GrvCategoryRule.tenant_id == TENANT)):
        return
    have = {c.code: c for c in (await db.execute(select(GrvCategory).where(GrvCategory.tenant_id == TENANT))).scalars().all()}
    depts = set((await db.execute(select(GrvDepartment.code).where(GrvDepartment.tenant_id == TENANT))).scalars().all())
    last = max([c.sort_order for c in have.values()], default=0)
    for i, (code, dept, en, te, hours, priority, words, icon) in enumerate(SERVICE_KINDS, 1):
        if code not in have and dept in depts:
            have[code] = GrvCategory(tenant_id=TENANT, code=code, department_code=dept, name_en=en, name_te=te, sla_hours=hours, default_priority=priority,
                                     keywords_json=json.dumps(words), icon=icon, sort_order=last + i)
            db.add(have[code])
    for code, (kind, module, subs) in TAXONOMY.items():
        if code not in have:
            continue
        db.add(GrvCategoryRule(tenant_id=TENANT, category_code=code, request_type=kind, module_code=module, updated_by=SEED_ACTOR))
        for i, (sub, en, te, hours, sub_kind, words) in enumerate(subs):
            db.add(GrvSubcategory(tenant_id=TENANT, category_code=code, code=sub, name_en=en, name_te=te, sla_hours=hours, request_type=sub_kind,
                                  keywords_json=json.dumps(words), sort_order=i, updated_by=SEED_ACTOR))
    # a question or a suggestion is answered at a desk
    office = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == TENANT, GrvSetting.key == "evidence.officeKinds"))
    if office is not None:
        listed = json.loads(office.value_json)
        office.value_json = json.dumps(listed + [k for k in ("ASK_INFO", "SUGGESTION") if k in have and k not in listed])
    await db.commit()


# (letters on the label, English, Telugu, icon, kinds of complaint about it)
ASSET_TYPES = [
    ("SL", "Street light", "వీధి దీపం", "ri-lightbulb-flash-line", ["LIGHT_OUT", "LIGHT_DAY"]),
    ("BIN", "Public bin", "పబ్లిక్ చెత్త డబ్బా", "ri-delete-bin-line", ["GARBAGE"]),
    ("PT", "Public toilet", "పబ్లిక్ టాయిలెట్", "ri-hand-sanitizer-line", ["PUBLIC_TOILET", "NO_WATER", "DRAIN_BLOCK"]),
    ("WM", "Water meter or public tap", "నీటి మీటర్ లేదా పబ్లిక్ కుళాయి", "ri-drop-line", ["NO_WATER", "PIPE_LEAK", "DIRTY_WATER", "LOW_PRESSURE"]),
    ("PK", "Park", "పార్కు", "ri-plant-line", ["TREES", "GARBAGE", "LIGHT_OUT", "FOOTPATH"]),
]


async def _seed_asset_types(db: AsyncSession) -> None:
    """The sorts of things that carry a QR code (SRS GRV-FR-007). Once per city."""
    if await db.scalar(select(GrvAssetType.id).where(GrvAssetType.tenant_id == TENANT)):
        return
    have = set((await db.execute(select(GrvCategory.code).where(GrvCategory.tenant_id == TENANT))).scalars().all())
    for i, (prefix, en, te, icon, kinds) in enumerate(ASSET_TYPES):
        kinds = [k for k in kinds if k in have]
        if kinds:
            db.add(GrvAssetType(tenant_id=TENANT, code=prefix, prefix=prefix, name_en=en, name_te=te, icon=icon, categories_json=json.dumps(kinds),
                                sort_order=i, updated_by=SEED_ACTOR))
    await db.commit()


async def _seed_demo_assets(db: AsyncSession) -> None:
    """A few things to scan in the demo wards."""
    from app.api.v1.grv.common import next_number
    from app.db.water_seed import WARD_CENTRES
    if await db.scalar(select(GrvAsset.id).where(GrvAsset.tenant_id == TENANT)):
        return
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT))).scalars().all()}
    things = [("SL", "Pole 1", 0.0004), ("SL", "Pole 2", 0.0009), ("BIN", "Bin at the main road", 0.0013), ("PT", "Toilet block by the bus stop", 0.0017),
              ("PK", "Ward park", 0.0022)]
    for n in DEMO_WARDS:
        if n not in wards or n not in WARD_CENTRES:
            continue
        lat, lng = WARD_CENTRES[n]
        for prefix, name, off in things:
            db.add(GrvAsset(tenant_id=TENANT, type_code=prefix, code=f"{prefix}-{await next_number(db, TENANT, 'asset.' + prefix):05d}",
                            name=f"{name}, ward {n}", ward_id=wards[n].id, address=f"Ward {n}, {wards[n].ward_name}",
                            latitude=round(lat + off, 6), longitude=round(lng - off / 2, 6), updated_by=SEED_ACTOR))
    await db.commit()


async def _seed_demo_representatives(db: AsyncSession) -> None:
    """Two councillors and an MLA to refer complaints in the demo; one complaint already came through one of them."""
    if await db.scalar(select(GrvRepresentative.id).where(GrvRepresentative.tenant_id == TENANT)):
        return
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT))).scalars().all()}
    people = [("Councillor of ward 14 (sample)", "COUNCILLOR", 14), ("Councillor of ward 7 (sample)", "COUNCILLOR", 7), ("Local MLA (sample)", "MLA", None)]
    for name, office, ward in people:
        db.add(GrvRepresentative(tenant_id=TENANT, name=name, office=office, area=f"Ward {ward}" if ward else None,
                                 ward_id=wards[ward].id if ward in wards else None, updated_by=SEED_ACTOR))
    await db.commit()


async def _seed_demo_day(db: AsyncSession) -> None:
    """One grievance day to come, so the demo has somewhere to book a petition."""
    if await db.scalar(select(GrvGrievanceDay.id).where(GrvGrievanceDay.tenant_id == TENANT)):
        return
    chief = await db.scalar(select(User.username).where(User.tenant_id == TENANT, User.role == "commissioner", User.is_active.is_(True)))
    if chief:
        db.add(GrvGrievanceDay(tenant_id=TENANT, held_on=(utcnow() + datetime.timedelta(days=5)).date(), starts_at="10:30", place="Council hall (sample)",
                               presiding=chief, seats=40, minutes_each=10, created_by=SEED_ACTOR))
        await db.commit()


async def _seed_rules(db: AsyncSession) -> None:
    """Rules whose starting value names this city's own kinds of complaint. Never changes one that is already set."""
    if await db.scalar(select(GrvSetting.id).where(GrvSetting.tenant_id == TENANT, GrvSetting.key == "evidence.officeKinds")) is None:
        db.add(GrvSetting(tenant_id=TENANT, key="evidence.officeKinds", value_json=json.dumps(OFFICE_KINDS), updated_by=SEED_ACTOR))
        await db.commit()


async def _seed_reference(db: AsyncSession) -> bool:
    if await db.scalar(select(GrvDepartment.id).where(GrvDepartment.tenant_id == TENANT)):
        return False
    for i, (code, en, te, officer, field, ward_person, chain) in enumerate(DEPARTMENTS):
        db.add(GrvDepartment(tenant_id=TENANT, code=code, name_en=en, name_te=te, officer_username=officer,
                             field_usernames_json=json.dumps(field),
                             ward_assignees_json=json.dumps({str(w): ward_person for w in DEMO_WARDS} if ward_person else {}),
                             escalation_json=json.dumps(chain), sort_order=i))
    for i, (code, dept, en, te, hours, priority, words, icon) in enumerate(CATEGORIES):
        db.add(GrvCategory(tenant_id=TENANT, code=code, department_code=dept, name_en=en, name_te=te, sla_hours=hours,
                           default_priority=priority, keywords_json=json.dumps(words), icon=icon, sort_order=i))
    await db.commit()
    return True


async def _seed_accounts(db: AsyncSession) -> None:
    for username, name, role in GRV_USERS:
        if await db.scalar(select(User.id).where(User.username == username)) is None:
            db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD), full_name=name,
                        role=role, assigned_modules="GRV"))
    # staff who also work complaints, and every citizen (new citizen sign-ups get GRV by default, auth.ROLE_DEFAULT_MODULES)
    for user in (await db.execute(select(User).where(or_(User.username.in_(SHARED_ACCOUNTS), User.role == "citizen")))).scalars().all():
        modules = [m for m in (user.assigned_modules or "").split(",") if m]
        if "GRV" not in modules:
            user.assigned_modules = ",".join(modules + ["GRV"])
    await db.commit()


# ward, category ("" = let the words decide), channel, citizen account or None, name, mobile, what they said, hours ago,
# what happened next, extra
DEMO = [
    (14, "NO_WATER", "PORTAL", "citizen@gmail.com", None, "9848022331", "No water supply in our lane since yesterday morning. Tank is empty.", 30, "late", {}),
    (14, "", "PORTAL", "citizen@gmail.com", None, "9848022331", "Garbage not collected for three days near the temple, very bad smell.", 200, "rated", {"rating": 4, "fix": 20}),
    (14, "LIGHT_OUT", "PORTAL", "citizen@gmail.com", None, "9848022331", "Street light pole number 14 near the bus stop is not working for a week.", 20, "started", {}),
    (14, "POTHOLE", "WALK_IN", None, "K. Lakshmi", "9000011101", "Big pothole on Subedari main road near the bank, two-wheelers falling.", 90, "assigned", {}),
    (14, "DRAIN_BLOCK", "CALL_CENTRE", None, "M. Sudhakar", "9000011102", "Drain in front of house 2-4-310 is blocked and overflowing onto the road.", 70, "late", {}),
    (14, "DRAIN_BLOCK", "PORTAL", "anitha@citizen.in", None, "9100000103", "Drain overflowing near house 2-4-310, sewage on the road.", 60, "repeat", {}),
    (14, "GARBAGE", "WHATSAPP", None, "S. Farooq", "9000011103", "Garbage dumped on the open plot next to the school, not lifted.", 400, "rated", {"rating": 2, "fix": 30}),
    (22, "PIPE_LEAK", "CALL_CENTRE", None, "B. Ramesh", "9000011201", "Water pipeline burst near the Kazipet junction, water wasting since morning.", 8, "assigned", {"vip": "Ward 22 councillor"}),
    (22, "MOSQUITO", "PORTAL", None, "T. Swapna", "9000011202", "Too many mosquitoes in the colony, please do fogging. Two dengue cases.", 100, "late", {}),
    (22, "LIGHT_OUT", "WALK_IN", None, "R. Venu", "9000011203", "Three street lights not working on the railway colony road.", 150, "rated", {"rating": 5, "fix": 30}),
    (22, "STRAY_DOGS", "PORTAL", None, "N. Kavya", "9000011204", "Pack of stray dogs chasing children near the park every evening.", 50, "extension", {}),
    (22, "GARBAGE", "SOCIAL_MEDIA", None, "@kazipet_citizen", None, "Garbage bins overflowing at Kazipet market, photo posted on Twitter.", 26, "assigned", {}),
    (35, "DIRTY_WATER", "PORTAL", None, "P. Anjaiah", "9000011301", "Tap water is yellow and smells bad for two days in our street.", 40, "late", {}),
    (35, "WATERLOGGING", "CALL_CENTRE", None, "G. Shirisha", "9000011302", "Rain water standing on the main road near the bus depot, knee deep.", 260, "resolved", {"fix": 30}),
    (35, "TAX_BILL", "WALK_IN", None, "D. Raghu", "9000011303", "Property tax bill shows a wrong built-up area, double the real size.", 120, "started", {}),
    (35, "", "EMAIL", None, "Y. Prabhakar", "9000011304", "The road outside our office is dug up and left like that for two weeks.", 300, "rated", {"rating": 3, "fix": 100}),
    (35, "DEAD_ANIMAL", "CALL_CENTRE", None, "K. Rajesh", "9000011305", "Dead dog lying on the road near the temple since morning.", 5, "assigned", {}),
    (48, "ILLEGAL_BUILDING", "LETTER", None, "Residents' welfare association", "9000011401", "A third floor is being built without permission next to the community hall.", 500, "started", {}),
    (48, "NO_WATER", "PORTAL", None, "V. Saritha", "9000011402", "No water supply for the whole of block C for two days.", 300, "reopened", {"fix": 20}),
    (48, "GARBAGE", "PORTAL", None, "A. Mahesh", "9000011403", "Garbage collection vehicle has not come to our street for a week.", 600, "rated", {"rating": 5, "fix": 10}),
    (48, "FOOTPATH", "WALK_IN", None, "J. Padma", "9000011404", "Drain cover slab broken on the footpath near the school gate.", 30, "assigned", {}),
    (48, "OTHER", "WALK_IN", None, "E. Srinu", "9000011405", "Community hall is locked and the key holder is not available for functions.", 15, "triage", {}),
    (56, "LIGHT_DAY", "PORTAL", None, "C. Bhaskar", "9000011501", "Street lights in our colony are on during the day and off at night.", 80, "rated", {"rating": 1, "fix": 40}),
    (56, "ENCROACHMENT", "WALK_IN", None, "H. Ravi", "9000011502", "A shop has taken over the full footpath near the bus stop.", 200, "transferred", {}),
    (56, "DRAIN_BLOCK", "PORTAL", None, "I. Sunitha", "9000011503", "Drain in front of our house blocked, water entering houses.", 300, "noresponse", {"fix": 20}),
    (56, "POTHOLE", "CALL_CENTRE", None, "L. Naresh", "9000011504", "Deep pothole near the petrol bunk, an accident happened yesterday.", 400, "late", {}),
    (56, "", "PORTAL", None, "F. Sameera", "9000011505", "The community hall walls have cracks and the roof is in bad shape.", 10, "triage", {}),
    (22, "PAYMENT_MISSING", "PORTAL", None, "U. Krishna", "9000011206", "Paid property tax online last month but it still shows as due.", 220, "rejected", {}),
]


# Drawn stand-ins for the demo's photos, so a sample complaint shows a picture before and after the work
DEMO_BEFORE, DEMO_AFTER = "0000000000000000000000000000de01.png", "0000000000000000000000000000de02.png"


def _demo_photo(done: bool) -> bytes:
    """A plain street scene as a PNG: a heap on the road before the work, a clear road after."""
    w, h = 480, 320
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            if y < 130:
                c = (203, 222, 235)  # sky
                if (40 < x < 190 and y > 50) or (270 < x < 430 and y > 30):
                    c = (226, 206, 178) if (x // 24 + y // 24) % 3 else (120, 140, 156)  # houses and windows
            elif y < 160:
                c = (170, 176, 170)  # footpath
            else:
                c = (238, 238, 230) if 232 < y < 240 and x % 80 < 44 else (92, 96, 102)  # road
            if not done:
                dx, dy = (x - 250) / 95, (y - 205) / 55
                if dx * dx + dy * dy < 1 and y < 225:
                    c = ((96, 74, 52), (126, 104, 60), (70, 92, 66), (150, 140, 128))[(x * 7 // 13 + y * 5 // 11) % 4]  # the heap
            rows += bytes(c)

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(bytes(rows))) + part(b"IEND", b"")


def _store_demo_photos() -> None:
    from app.api.v1.grv.admin import STORAGE_DIR
    folder = STORAGE_DIR / TENANT
    folder.mkdir(parents=True, exist_ok=True)
    for ref, done in ((DEMO_BEFORE, False), (DEMO_AFTER, True)):
        if not (folder / ref).exists():
            (folder / ref).write_bytes(_demo_photo(done))


def _ctx_for(username: str, roles: set, depts: Dict[str, GrvDepartment]):
    from app.api.v1.grv.common import GrvContext
    ctx = GrvContext(tenant_id=TENANT, sub_tenant_id=None, user={}, username=username, roles=roles, ip="127.0.0.1")
    for d in depts.values():
        if d.officer_username == username:
            ctx.officer_of.add(d.code)
        if username in json.loads(d.field_usernames_json or "[]"):
            ctx.field_of.add(d.code)
    return ctx


async def _age(db: AsyncSession, t: GrvTicket, created: datetime.datetime, fix_hours: Optional[float]) -> None:
    """Moves a demo ticket's dates back, so it looks received `hours ago` and, if fixed, fixed `fix_hours` later."""
    shift = created - t.created_at
    t.created_at = created
    t.sla_due_at = t.sla_due_at + shift
    t.assigned_at = created if t.assigned_at else None
    resolved = created + datetime.timedelta(hours=fix_hours) if fix_hours is not None and t.resolved_at else None
    if resolved:
        t.resolved_at = resolved
        t.resolved_within_sla = resolved <= t.sla_due_at
    if t.closed_at:
        t.closed_at = (resolved or created) + datetime.timedelta(hours=20)
    if t.feedback_at:
        t.feedback_at = t.closed_at
    events = (await db.execute(select(GrvTicketEvent).where(GrvTicketEvent.ticket_id == t.id).order_by(GrvTicketEvent.at))).scalars().all()
    for p in (await db.execute(select(GrvEvidence).where(GrvEvidence.ticket_id == t.id))).scalars().all():
        p.added_at = resolved if p.stage == "AFTER" and resolved else created + datetime.timedelta(hours=(fix_hours or 6) / 3)
    for e in events:
        if e.action in ("RESOLVED",) and resolved:
            e.at = resolved
        elif e.action in ("RATED", "CLOSED", "REJECTED") and t.closed_at:
            e.at = t.closed_at
        elif e.action == "STARTED":
            e.at = created + datetime.timedelta(hours=(fix_hours or 6) / 3)
        elif e.action in ("REOPENED", "MERGED", "TRANSFERRED", "MORE_TIME_ASKED", "PRIORITY"):
            e.at = e.at  # these happened just now
        else:
            e.at = created


async def _seed_demo(db: AsyncSession) -> None:
    from app.api.v1.grv.common import departments, happiness
    from app.api.v1.grv.tickets import act_on_ticket, create_ticket, give_feedback, request_extension, run_jobs
    from app.schemas.grv import ExtensionIn, FeedbackIn, TicketActionIn, TicketCreate
    from app.db.water_seed import WARD_CENTRES

    wards: Dict[int, Ward] = {}
    for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all():
        wards.setdefault(w.ward_number, w)
    if not all(n in wards for n in DEMO_WARDS):
        logger.warning("Grievance demo seed skipped: GWMC wards 14, 22, 35, 48, 56 not found.")
        return
    depts = await departments(db, TENANT)
    _store_demo_photos()
    now = utcnow()
    nodal = _ctx_for(NODAL, {"grievance_officer"}, depts)
    repeat_of: Optional[str] = None
    made: List[str] = []
    for i, (ward_no, cat, channel, citizen, name, mobile, text, hours_ago, outcome, extra) in enumerate(DEMO):
        lat0, lng0 = WARD_CENTRES[ward_no]
        lat, lng = round(lat0 + 0.0007 * (i % 4), 6), round(lng0 + 0.0006 * (i % 3), 6)
        if outcome == "repeat":
            lat, lng = round(lat0 + 0.0007 * ((i - 1) % 4), 6), round(lng0 + 0.0006 * ((i - 1) % 3), 6)  # beside the one before
        if citizen:
            ctx = _ctx_for(citizen, {"citizen"}, depts)
        else:
            ctx = _ctx_for("call.centre@gwmc.gov.in" if channel == "CALL_CENTRE" else "csc.operator@gwmc.gov.in",
                           {"call_centre_agent" if channel == "CALL_CENTRE" else "csc_operator"}, depts)
        payload = TicketCreate(channel=channel, category_code=cat or None, description=text, complainant_name=name, mobile=mobile,
                               ward_id=wards[ward_no].id, address=f"Ward {ward_no}, {wards[ward_no].ward_name}", latitude=lat, longitude=lng,
                               is_vip=bool(extra.get("vip")), vip_reference=extra.get("vip"), id_seen=channel == "WALK_IN")
        data = await create_ticket(payload, ctx=ctx, db=db)
        no = data["ticketNo"]
        made.append(no)
        t = await db.scalar(select(GrvTicket).where(GrvTicket.tenant_id == TENANT, GrvTicket.ticket_no == no))
        dept = depts[t.department_code]
        manager = _ctx_for(dept.officer_username, {"grievance_officer"} if dept.officer_username == NODAL else set(), depts)
        worker = _ctx_for(t.assigned_to, set(), depts) if t.assigned_to else manager
        fix = extra.get("fix")
        if outcome in ("started", "resolved", "rated", "reopened", "noresponse"):
            await act_on_ticket(no, TicketActionIn(action="START", remark="Team at the spot", photo_ref=DEMO_BEFORE, latitude=lat, longitude=lng),
                                ctx=worker, db=db)
        if outcome in ("resolved", "rated", "reopened", "noresponse"):
            await act_on_ticket(no, TicketActionIn(action="RESOLVE", remark="Fixed and checked on site", photo_ref=DEMO_AFTER,
                                                   latitude=lat, longitude=lng), ctx=worker, db=db)
        if outcome == "rated":
            await give_feedback(no, FeedbackIn(level=happiness(extra["rating"]), comment="Thank you" if extra["rating"] >= 4 else "Not happy with the work"),
                                ctx=ctx if citizen else nodal, db=db)
        if outcome == "extension":
            await request_extension(no, ExtensionIn(hours=48, reason="Dog catching team booked for Thursday"), ctx=worker, db=db)
        if outcome == "repeat" and repeat_of:
            await act_on_ticket(no, TicketActionIn(action="MERGE", into_ticket_no=repeat_of, remark="Same drain, same day"), ctx=manager, db=db)
        if outcome == "transferred":
            await act_on_ticket(no, TicketActionIn(action="TRANSFER", department_code="ENGINEERING", category_code="FOOTPATH",
                                                   remark="Footpath repair is an engineering job"), ctx=manager, db=db)
        if outcome == "rejected":
            await act_on_ticket(no, TicketActionIn(action="REJECT", remark="Payment found on the 3rd; the account was updated. Nothing pending."),
                                ctx=nodal, db=db)
        t = await db.scalar(select(GrvTicket).where(GrvTicket.tenant_id == TENANT, GrvTicket.ticket_no == no))
        await _age(db, t, now - datetime.timedelta(hours=hours_ago), fix)
        if outcome == "reopened":
            from app.api.v1.grv.tickets import reopen_ticket
            from app.schemas.grv import ReopenIn
            t.resolved_at = now - datetime.timedelta(hours=30)
            await db.commit()
            await reopen_ticket(no, ReopenIn(reason="Water came for one day only, stopped again"), ctx=_ctx_for(NODAL, {"grievance_officer"}, depts), db=db)
        await db.commit()
        repeat_of = no if outcome == "late" and cat == "DRAIN_BLOCK" else repeat_of
    # last month's draw, stretched to today so the demo has a sample to look at, with some of it already checked
    from app.api.v1.grv.quality import draw_sample, month_start
    from app.api.v1.grv.tickets import audit_ticket
    from app.schemas.grv import AuditIn
    await draw_sample(db, TENANT, SEED_ACTOR, month_start(now, 1), now + datetime.timedelta(minutes=1))
    await db.commit()
    due = (await db.execute(select(GrvTicket.ticket_no).where(GrvTicket.tenant_id == TENANT, GrvTicket.audit_status == "DUE", GrvTicket.resolved_by != NODAL)
                            .order_by(GrvTicket.ticket_no))).scalars().all()
    for no, (method, result, remark) in zip(due, [("CALL", "PASSED", "Caller says it was cleared the same day"), ("VISIT", "PASSED", "Seen on the spot; the work is good"),
                                                  ("CALL", "NO_ANSWER", None)]):
        await audit_ticket(no, AuditIn(method=method, result=result, remark=remark), ctx=nodal, db=db)
    await run_jobs(db, TENANT)
    db.add(GrvCounter(tenant_id=TENANT, name="seed_done", value=1))
    await db.commit()
    logger.info("Grievance demo data: %s complaints.", len(made))


# (kind, sub-category, module, what it is there): which module works on it (SRS GRV-FR-011). Roadside drains stay with Public health.
HANDOFFS = [
    ("NO_WATER", "", "WTR", "NO_SUPPLY"), ("NO_WATER", "TANKER", "WTR", "TANKER"),
    ("PIPE_LEAK", "", "WTR", "LEAK"), ("PIPE_LEAK", "BURST", "WTR", "MAIN_BURST"),
    ("DIRTY_WATER", "", "WTR", "CONTAMINATED"), ("LOW_PRESSURE", "", "WTR", "LOW_PRESSURE"),
    ("DRAIN_BLOCK", "SEWER", "WTR", "SEWER_OVERFLOW"), ("DRAIN_BLOCK", "DESLUDGE", "WTR", "DESLUDGING"),
    ("WATER_BILL", "", "WTR", "BILLING"), ("WATER_BILL", "METER", "WTR", "METER"),
    ("TAX_BILL", "", "PTX", "WRONG_AMOUNT"), ("TAX_BILL", "AREA", "PTX", "WRONG_AREA"), ("TAX_BILL", "OWNER", "PTX", "WRONG_OWNER"),
    ("TAX_BILL", "NOT_RECEIVED", "PTX", "BILL_NOT_RECEIVED"), ("PAYMENT_MISSING", "", "PTX", "PAYMENT_NOT_CREDITED"),
]
TAX_SUBS = [("AREA", "The area is wrong", "విస్తీర్ణం తప్పు", ["area", "measured", "square feet"]), ("OWNER", "The owner's name is wrong", "యజమాని పేరు తప్పు", ["owner name", "my name", "old owner"]),
            ("NOT_RECEIVED", "The bill has not come", "బిల్లు రాలేదు", ["not received", "did not get", "no bill"])]


async def _seed_handoffs(db: AsyncSession) -> None:
    """Which kinds go to Water and Property Tax, and the kinds those two were missing. Once per city, on existing databases too. It runs after
    the sample complaints, which their departments worked on here."""
    if await db.scalar(select(GrvHandoffRule.id).where(GrvHandoffRule.tenant_id == TENANT)):
        return
    have = {c.code: c for c in (await db.execute(select(GrvCategory).where(GrvCategory.tenant_id == TENANT))).scalars().all()}
    depts = set((await db.execute(select(GrvDepartment.code).where(GrvDepartment.tenant_id == TENANT))).scalars().all())
    subs = {(s.category_code, s.code) for s in (await db.execute(select(GrvSubcategory).where(GrvSubcategory.tenant_id == TENANT))).scalars().all()}
    if "WATER_BILL" not in have and "WATER" in depts:
        after = have["LOW_PRESSURE"].sort_order if "LOW_PRESSURE" in have else 0
        have["WATER_BILL"] = GrvCategory(tenant_id=TENANT, code="WATER_BILL", department_code="WATER", name_en="Water bill or meter", name_te="నీటి బిల్లు లేదా మీటర్", sla_hours=72,
                                         default_priority="NORMAL", keywords_json=json.dumps(["water bill", "water meter", "meter reading", "meter stopped"]), icon="ri-dashboard-3-line", sort_order=after)
        db.add(have["WATER_BILL"])
        db.add(GrvCategoryRule(tenant_id=TENANT, category_code="WATER_BILL", request_type="COMPLAINT", module_code="WTR", updated_by=SEED_ACTOR))
        for i, (code, en, te, words) in enumerate([("BILL", "The bill is wrong", "బిల్లు తప్పు", ["bill"]), ("METER", "The meter has stopped or is faulty", "మీటర్ ఆగిపోయింది లేదా పాడైంది", ["meter"])]):
            db.add(GrvSubcategory(tenant_id=TENANT, category_code="WATER_BILL", code=code, name_en=en, name_te=te, keywords_json=json.dumps(words), sort_order=i, updated_by=SEED_ACTOR))
        subs |= {("WATER_BILL", "BILL"), ("WATER_BILL", "METER")}
        office = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == TENANT, GrvSetting.key == "evidence.officeKinds"))
        if office is not None:
            office.value_json = json.dumps(json.loads(office.value_json) + ["WATER_BILL"])
    if "TAX_BILL" in have and not any(k == "TAX_BILL" for k, _ in subs):
        for i, (code, en, te, words) in enumerate(TAX_SUBS):
            db.add(GrvSubcategory(tenant_id=TENANT, category_code="TAX_BILL", code=code, name_en=en, name_te=te, keywords_json=json.dumps(words), sort_order=i, updated_by=SEED_ACTOR))
            subs.add(("TAX_BILL", code))
    for kind, sub, module, work in HANDOFFS:
        if kind in have and (not sub or (kind, sub) in subs):
            db.add(GrvHandoffRule(tenant_id=TENANT, category_code=kind, subcategory_code=sub, module_code=module, work_code=work, updated_by=SEED_ACTOR))
    await db.commit()


CHARGE_SUBS = [  # (code, English, Telugu, words, what it is in User Charges)
    ("WASTE", "The waste charge is wrong", "చెత్త రుసుము తప్పుగా ఉంది", ["waste charge", "garbage charge", "garbage bill"], "CHARGE"),
    ("NOT_COLLECTED", "Billed, but waste is not collected", "బిల్లు వచ్చింది, కానీ చెత్త తీసుకెళ్లడం లేదు", ["charged but"], "NOT_COLLECTED"),
    ("PAYMENT", "A payment is not shown", "చెల్లింపు కనిపించడం లేదు", ["receipt"], "PAYMENT"), ("FINE", "A fine is wrong", "జరిమానా తప్పు", ["spot fine", "wrongly fined"], "FINE"),
    ("BOOKING", "A booking, road permit or deposit", "బుకింగ్, రోడ్డు అనుమతి లేదా డిపాజిట్", ["booking", "deposit", "pandal"], "BOOKING"),
    ("PARKING", "A parking charge, fine or towing", "పార్కింగ్ రుసుము, జరిమానా లేదా టోయింగ్", ["parking fine", "towed", "clamped"], "PARKING"),
]


async def _seed_charge_kind(db: AsyncSession) -> None:
    """The kind of complaint that User Charges answers (UCH-FR-013). Once per city, on existing databases too."""
    kind, depts = "CHARGES", set((await db.execute(select(GrvDepartment.code).where(GrvDepartment.tenant_id == TENANT))).scalars().all())
    if "REVENUE" not in depts or await db.scalar(select(GrvCategory.id).where(GrvCategory.tenant_id == TENANT, GrvCategory.code == kind)):
        return
    after = await db.scalar(select(GrvCategory.sort_order).where(GrvCategory.tenant_id == TENANT, GrvCategory.code == "PAYMENT_MISSING"))
    db.add(GrvCategory(tenant_id=TENANT, code=kind, department_code="REVENUE", name_en="Waste charge, fine, booking or parking", name_te="చెత్త రుసుము, జరిమానా, బుకింగ్ లేదా పార్కింగ్", sla_hours=360,
                       default_priority="NORMAL", keywords_json=json.dumps(["waste charge", "garbage charge", "user charge", "spot fine", "parking charge", "parking fine"]), icon="ri-exchange-dollar-line", sort_order=after or 90))
    db.add(GrvCategoryRule(tenant_id=TENANT, category_code=kind, request_type="COMPLAINT", module_code="UCH", updated_by=SEED_ACTOR))
    db.add(GrvHandoffRule(tenant_id=TENANT, category_code=kind, subcategory_code="", module_code="UCH", work_code="CHARGE", updated_by=SEED_ACTOR))
    for i, (code, en, te, words, work) in enumerate(CHARGE_SUBS):
        db.add(GrvSubcategory(tenant_id=TENANT, category_code=kind, code=code, name_en=en, name_te=te, keywords_json=json.dumps(words), sort_order=i, updated_by=SEED_ACTOR))
        db.add(GrvHandoffRule(tenant_id=TENANT, category_code=kind, subcategory_code=code, module_code="UCH", work_code=work, updated_by=SEED_ACTOR))
    office = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == TENANT, GrvSetting.key == "evidence.officeKinds"))
    if office is not None and kind not in json.loads(office.value_json):
        office.value_json = json.dumps(json.loads(office.value_json) + [kind])
    await db.commit()


# (kind, sub-category, what it is in Town Planning)
PLANNING_KINDS = [("ILLEGAL_BUILDING", "", "ILLEGAL"), ("ENCROACHMENT", "", "ENCROACH"), ("ENCROACHMENT", "HOARDING", "ADVERT_OUT")]


async def _seed_planning_rules(db: AsyncSession) -> None:
    """Illegal buildings and encroachments go to Town Planning (TPL-FR-013, 014). Once per city, on existing databases too; a kind the cell already gave to someone stays there."""
    if await db.scalar(select(GrvHandoffRule.id).where(GrvHandoffRule.tenant_id == TENANT, GrvHandoffRule.module_code == "TPL").limit(1)):
        return
    have = set((await db.execute(select(GrvCategory.code).where(GrvCategory.tenant_id == TENANT))).scalars().all())
    subs = {(s.category_code, s.code) for s in (await db.execute(select(GrvSubcategory).where(GrvSubcategory.tenant_id == TENANT))).scalars().all()}
    taken = {(r.category_code, r.subcategory_code) for r in (await db.execute(select(GrvHandoffRule).where(GrvHandoffRule.tenant_id == TENANT))).scalars().all()}
    for kind, sub, work in PLANNING_KINDS:
        if kind in have and (not sub or (kind, sub) in subs) and (kind, sub) not in taken:
            db.add(GrvHandoffRule(tenant_id=TENANT, category_code=kind, subcategory_code=sub, module_code="TPL", work_code=work, updated_by=SEED_ACTOR))
    await db.commit()


async def seed_grv_data(db: AsyncSession) -> None:
    from app.db.grv_insight_seed import seed_articles
    from app.db.grv_rti_seed import seed_rti_data
    created = await _seed_reference(db)
    if created:
        logger.info("Grievance module reference data (departments, complaint kinds, time limits) seeded.")
    await _seed_rules(db)
    await _seed_taxonomy(db)
    await _seed_asset_types(db)
    await seed_articles(db)
    if settings.ENVIRONMENT != "development":
        await _seed_handoffs(db)
        await _seed_charge_kind(db)
        await _seed_planning_rules(db)
        await seed_rti_data(db, development=False)
        return
    await _seed_accounts(db)
    done = await db.scalar(select(GrvCounter.value).where(GrvCounter.tenant_id == TENANT, GrvCounter.name == "seed_done"))
    if not done and created:
        await _seed_demo(db)
    await _seed_handoffs(db)
    await _seed_charge_kind(db)
    await _seed_planning_rules(db)
    await _seed_demo_assets(db)
    await _seed_demo_representatives(db)
    await _seed_demo_day(db)
    await seed_rti_data(db, development=True)
