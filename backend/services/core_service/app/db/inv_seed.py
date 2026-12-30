"""
Inventory and Stores (SRS Module 17): its processes, and in development only, for the demonstration city, two sign-ins, four stores, their shelves and the
list of items. INV_DEMO=0 leaves out the stock and the work done with it (inv_demo.py). Every price, level and limit is a sample until the city's own are set.
"""
import datetime
import logging
import os
from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.module_kit import dumps, today
from app.core.security import hash_password
from app.db.inv_models import InvBin, InvItem, InvSetting, InvStore
from app.db.models import ComponentModel, ModuleModel, User, Ward
from app.db.tpl_seed import off
from app.db.water_seed import WARD_CENTRES

logger = logging.getLogger(__name__)
TENANT, SEED_ACTOR, DEMO_PASSWORD = "GWMC", "system.seed", "Stores@123"
OFFICER, KEEPER, COMMISSIONER = "stores.officer@gwmc.gov.in", "storekeeper@gwmc.gov.in", "commissioner@gwmc.gov.in"
WATER_OFFICER, CREW, ACCOUNTANT, ACCOUNTS = "water.officer@gwmc.gov.in", "water.fieldstaff@gwmc.gov.in", "accountant@gwmc.gov.in", "accounts.officer@gwmc.gov.in"
OTHERS = ("sanitary.inspector@gwmc.gov.in", "sanitation.staff@gwmc.gov.in", "engineering.dept@gwmc.gov.in", "water.sewer@gwmc.gov.in")

# (code, name, kind, screen); the screen is the last part of its address
INV_COMPONENTS = [
    ("INV-P01", "Item master and catalogue", "Process", "items"), ("INV-P02", "Stores, shelves and QR labels", "Process", "stores"), ("INV-P03", "Demand planning and reorder levels", "Process", "plan"),
    ("INV-P04", "Indents and approvals", "Workflow", "requests"), ("INV-P05", "Purchase through GeM, tender or rate contract", "Workflow", "purchases"), ("INV-P06", "Purchase orders and deliveries", "Process", "orders"),
    ("INV-P07", "Goods receipt and inspection", "Process", "goods"), ("INV-P08", "Issue to works and return", "Process", "slips"), ("INV-P09", "Transfer between stores", "Process", "moves"),
    ("INV-P10", "Stock value and job costing", "Service", "stock"), ("INV-P11", "Fuel issue and use", "Process", "fuel"), ("INV-P12", "Safety gear and uniforms", "Process", "gear"),
    ("INV-P13", "Stock counts and verification", "Process", "counts"), ("INV-P14", "Expiry and hazardous stock", "Process", "expiry"), ("INV-P15", "Condemnation and disposal", "Workflow", "disposal"),
    ("INV-P16", "Tools issue and return", "Process", "tools"), ("INV-P17", "Dashboards and reports", "Service", "home"),
]
OLD_COMPONENTS = ("INV-I01", "INV-I02", "INV-I03")

ACID = "Keep the lid tight, away from acids and metal. Gloves and goggles when handling."
FIRE = "Keep away from flame and sparks. No smoking within 10 m."
BAG = "Keep dry, off the floor, on pallets."
# code, name, Telugu name, unit, kind, need (V E D), least, reorder, most, days to come, price with tax, tax %, more
ITEMS: List[tuple] = [
    ("CEMENT", "Cement, 50 kg bag", "సిమెంటు, 50 కిలోల బస్తా", "bag", "CONSTRUCTION", "E", 40, 90, 400, 7, 380, 28, {"shelf_days": 90, "care_note": BAG, "gem_category": "Ordinary Portland Cement"}),
    ("SAND", "River sand", "ఇసుక", "cu m", "CONSTRUCTION", "E", 5, 12, 40, 5, 1450, 5, {}),
    ("AGG20", "Stone aggregate, 20 mm", "కంకర, 20 మి.మీ.", "cu m", "CONSTRUCTION", "E", 5, 12, 40, 5, 1250, 5, {}),
    ("BRICK", "Fly ash bricks", "ఫ్లై యాష్ ఇటుకలు", "no.", "CONSTRUCTION", "D", 500, 1200, 5000, 7, 7, 12, {}),
    ("TMT12", "Steel bar, 12 mm", "ఇనుప కడ్డీ, 12 మి.మీ.", "kg", "CONSTRUCTION", "E", 200, 450, 2000, 10, 68, 18, {"gem_category": "TMT Steel Bars"}),
    ("COLDMIX", "Cold mix for potholes, 25 kg bag", "గుంతలకు కోల్డ్ మిక్స్, 25 కిలోలు", "bag", "CONSTRUCTION", "V", 40, 100, 400, 10, 325, 18, {"shelf_days": 180}),
    ("MANHOLE", "Manhole cover, ductile iron, 600 mm", "మ్యాన్‌హోల్ మూత, 600 మి.మీ.", "no.", "CONSTRUCTION", "V", 6, 12, 50, 20, 6200, 18, {"gem_category": "Manhole Covers"}),
    ("PIPE110", "PVC pipe, 110 mm", "పీవీసీ పైపు, 110 మి.మీ.", "m", "PIPE", "V", 80, 180, 700, 10, 140, 18, {"gem_category": "Unplasticized PVC Pipes"}),
    ("PIPE160", "HDPE pipe, 160 mm", "హెచ్‌డీపీఈ పైపు, 160 మి.మీ.", "m", "PIPE", "V", 40, 90, 350, 15, 465, 18, {"gem_category": "HDPE Pipes"}),
    ("PIPE90", "HDPE pipe, 90 mm", "హెచ్‌డీపీఈ పైపు, 90 మి.మీ.", "m", "PIPE", "E", 60, 120, 500, 15, 182, 18, {"gem_category": "HDPE Pipes"}),
    ("COUP110", "Coupling, 110 mm", "కప్లింగ్, 110 మి.మీ.", "no.", "PIPE", "V", 20, 50, 200, 10, 96, 18, {}),
    ("CLAMP110", "Repair clamp, 110 mm", "మరమ్మతు క్లాంప్, 110 మి.మీ.", "no.", "PIPE", "V", 10, 24, 80, 15, 740, 18, {}),
    ("CLAMP160", "Repair clamp, 160 mm", "మరమ్మతు క్లాంప్, 160 మి.మీ.", "no.", "PIPE", "V", 6, 14, 50, 15, 1180, 18, {}),
    ("VALVE100", "Sluice valve, 100 mm", "స్లూయిస్ వాల్వ్, 100 మి.మీ.", "no.", "PIPE", "V", 3, 6, 20, 25, 5400, 18, {"gem_category": "Sluice Valves"}),
    ("FERRULE15", "Ferrule, 15 mm", "ఫెర్రూల్, 15 మి.మీ.", "no.", "PIPE", "E", 30, 70, 300, 10, 165, 18, {}),
    ("METER15", "Water meter, 15 mm", "నీటి మీటరు, 15 మి.మీ.", "no.", "PIPE", "E", 25, 60, 250, 20, 1120, 18, {"gem_category": "Water Meters"}),
    ("SOLVENT", "Solvent cement, 500 ml", "సాల్వెంట్ సిమెంటు, 500 మి.లీ.", "tin", "PIPE", "E", 10, 24, 80, 7, 210, 18, {"shelf_days": 365, "hazardous": True, "care_note": FIRE}),
    ("SEWER150", "Stoneware pipe, 150 mm", "స్టోన్‌వేర్ పైపు, 150 మి.మీ.", "m", "PIPE", "E", 20, 50, 200, 15, 260, 18, {}),
    ("BLEACH", "Bleaching powder", "బ్లీచింగ్ పౌడరు", "kg", "CHEMICAL", "V", 100, 220, 900, 7, 48, 18, {"shelf_days": 180, "hazardous": True, "care_note": ACID, "gem_category": "Stable Bleaching Powder"}),
    ("ALUM", "Alum, solid", "పటిక", "kg", "CHEMICAL", "V", 400, 900, 4000, 10, 19, 18, {"care_note": BAG, "gem_category": "Alumina Ferric"}),
    ("HYPO", "Sodium hypochlorite, 35 litre can", "సోడియం హైపోక్లోరైట్, 35 లీటర్ల క్యాను", "can", "CHEMICAL", "V", 8, 18, 60, 5, 690, 18, {"shelf_days": 60, "hazardous": True, "care_note": ACID}),
    ("CHLORTAB", "Chlorine tablets, strip of 50", "క్లోరిన్ మాత్రలు, 50", "strip", "CHEMICAL", "V", 50, 120, 500, 10, 32, 12, {"shelf_days": 720}),
    ("PHENYL", "Phenyl, 5 litre can", "ఫినాయిల్, 5 లీటర్లు", "can", "CONSUMABLE", "E", 15, 35, 150, 7, 285, 18, {"shelf_days": 365}),
    ("LIME", "Lime powder, 25 kg bag", "సున్నపు పొడి, 25 కిలోలు", "bag", "CONSUMABLE", "E", 20, 50, 200, 7, 240, 5, {"care_note": BAG}),
    ("MALATHION", "Malathion, technical, 1 litre", "మలాథియాన్, 1 లీటరు", "bottle", "CONSUMABLE", "V", 10, 24, 80, 15, 780, 18, {"shelf_days": 540, "hazardous": True, "care_note": "Poison. Locked shelf. Mask, gloves and a full-sleeve coat when mixing."}),
    ("BROOM", "Road broom with handle", "రోడ్డు చీపురు", "no.", "CONSUMABLE", "V", 60, 150, 600, 7, 95, 12, {}),
    ("GARBBAG", "Garbage bag, large", "చెత్త సంచి, పెద్దది", "no.", "CONSUMABLE", "E", 300, 700, 3000, 7, 9, 18, {}),
    ("BIN120", "Litter bin, 120 litre", "చెత్త డబ్బా, 120 లీటర్లు", "no.", "EQUIPMENT", "E", 5, 12, 40, 20, 2350, 18, {"is_asset": True, "gem_category": "Waste Containers"}),
    ("LED70", "LED street light, 70 W", "ఎల్‌ఈడీ వీధి దీపం, 70 వాట్లు", "no.", "ELECTRICAL", "V", 20, 45, 200, 20, 3150, 18, {"gem_category": "LED Luminaire for Road and Street Lights"}),
    ("LED35", "LED street light, 35 W", "ఎల్‌ఈడీ వీధి దీపం, 35 వాట్లు", "no.", "ELECTRICAL", "E", 25, 60, 250, 20, 1780, 18, {"gem_category": "LED Luminaire for Road and Street Lights"}),
    ("DRIVER70", "LED driver, 70 W", "ఎల్‌ఈడీ డ్రైవరు, 70 వాట్లు", "no.", "SPARE", "V", 10, 25, 100, 20, 640, 18, {}),
    ("CABLE4", "Armoured cable, 4 core 6 sq mm", "ఆర్మర్డ్ కేబుల్, 4 కోర్", "m", "ELECTRICAL", "E", 100, 220, 1000, 15, 168, 18, {"gem_category": "Armoured Cables"}),
    ("MCB32", "Circuit breaker, 32 A", "సర్క్యూట్ బ్రేకరు, 32 ఆంపియర్లు", "no.", "ELECTRICAL", "E", 8, 18, 60, 10, 390, 18, {}),
    ("TAPE", "Insulation tape", "ఇన్సులేషన్ టేపు", "roll", "ELECTRICAL", "E", 30, 70, 300, 5, 14, 18, {}),
    ("BEARING", "Pump bearing, 6309", "పంపు బేరింగు, 6309", "no.", "SPARE", "V", 4, 8, 24, 15, 860, 18, {}),
    ("SEAL40", "Pump seal, 40 mm", "పంపు సీలు, 40 మి.మీ.", "no.", "SPARE", "V", 4, 8, 24, 15, 1250, 18, {}),
    ("FILTER", "Oil filter for tipper", "టిప్పరు ఆయిల్ ఫిల్టరు", "no.", "SPARE", "E", 6, 14, 50, 10, 420, 28, {}),
    ("TYRE", "Tyre, 7.50 R16", "టైరు, 7.50 R16", "no.", "SPARE", "E", 4, 8, 24, 10, 9800, 28, {"gem_category": "Automotive Tyres"}),
    ("DIESEL", "Diesel", "డీజిల్", "litre", "FUEL", "V", 500, 1200, 4000, 2, 96, 0, {"hazardous": True, "care_note": FIRE}),
    ("PETROL", "Petrol", "పెట్రోల్", "litre", "FUEL", "E", 100, 250, 800, 2, 109, 0, {"hazardous": True, "care_note": FIRE}),
    ("ENGOIL", "Engine oil, 15W-40", "ఇంజిన్ ఆయిల్", "litre", "FUEL", "E", 30, 70, 250, 7, 265, 18, {"care_note": FIRE}),
    ("GLOVES", "Rubber gloves, pair", "రబ్బరు చేతి తొడుగులు, జత", "pair", "PPE", "V", 100, 250, 1000, 10, 68, 12, {"gem_category": "Safety Gloves"}),
    ("BOOTS", "Gumboots, pair", "గమ్ బూట్లు, జత", "pair", "PPE", "V", 30, 80, 300, 15, 420, 18, {"gem_category": "Gumboots"}),
    ("MASK", "Mask, N95", "మాస్కు, ఎన్95", "no.", "PPE", "V", 200, 500, 2000, 10, 24, 5, {"shelf_days": 1095}),
    ("VEST", "Reflective vest", "మెరిసే చొక్కా", "no.", "PPE", "V", 40, 100, 400, 10, 145, 12, {}),
    ("HELMET", "Safety helmet", "భద్రతా హెల్మెట్", "no.", "PPE", "V", 15, 40, 150, 10, 210, 18, {"gem_category": "Industrial Safety Helmets"}),
    ("RAINCOAT", "Raincoat", "రెయిన్ కోటు", "no.", "PPE", "E", 30, 80, 300, 15, 380, 12, {}),
    ("UNIFORM", "Uniform, set", "యూనిఫాం, సెట్టు", "set", "PPE", "E", 40, 100, 400, 25, 890, 12, {}),
    ("HARNESS", "Safety harness with rope", "సేఫ్టీ హార్నెస్, తాడుతో", "no.", "PPE", "V", 2, 4, 15, 20, 2650, 18, {"is_asset": True}),
    ("SAPLING", "Tree sapling, 6 ft", "మొక్క, 6 అడుగులు", "no.", "GARDEN", "D", 50, 120, 800, 10, 85, 0, {}),
    ("COMPOST", "Compost, 50 kg bag", "కంపోస్టు, 50 కిలోలు", "bag", "GARDEN", "D", 20, 50, 200, 5, 180, 5, {}),
    ("PAPERA4", "Paper, A4 ream", "కాగితం, ఏ4 రీము", "ream", "OFFICE", "E", 20, 50, 200, 5, 265, 12, {"gem_category": "Plain Copier Paper"}),
    ("TONER", "Printer toner", "ప్రింటరు టోనరు", "no.", "OFFICE", "E", 4, 10, 30, 7, 2150, 18, {}),
    ("REGISTER", "Register, 200 pages", "రిజిస్టరు, 200 పేజీలు", "no.", "OFFICE", "D", 10, 25, 100, 5, 120, 12, {}),
    ("DRILL", "Drilling machine", "డ్రిల్లింగ్ యంత్రం", "no.", "TOOL", "E", 1, 2, 6, 15, 6800, 18, {"is_asset": True}),
    ("CUTTER", "Pipe cutter, 4 inch", "పైపు కట్టరు, 4 అంగుళాలు", "no.", "TOOL", "E", 1, 2, 8, 15, 3400, 18, {"is_asset": True}),
    ("WRENCH", "Pipe wrench, 24 inch", "పైపు రెంచి, 24 అంగుళాలు", "no.", "TOOL", "E", 2, 4, 15, 10, 1150, 18, {"is_asset": True}),
    ("DEWATER", "Dewatering pump, 5 HP", "నీటిని తోడే పంపు, 5 హెచ్‌పీ", "no.", "TOOL", "V", 1, 1, 4, 30, 38500, 18, {"is_asset": True, "gem_category": "Portable Pump Sets"}),
    ("LADDER", "Aluminium ladder, 20 ft", "అల్యూమినియం నిచ్చెన, 20 అడుగులు", "no.", "TOOL", "E", 1, 2, 6, 15, 7200, 18, {"is_asset": True}),
    ("GASMETER", "Gas detector for sewers", "మురుగు కాల్వల గ్యాస్ డిటెక్టరు", "no.", "TOOL", "V", 1, 1, 4, 30, 24500, 18, {"is_asset": True}),
]
# code, name, kind, ward, metres east and north of its centre, address, the work it serves, shelves
STORES = [
    ("CEN", "Central store, Balasamudram", "CENTRAL", 22, 90, 60, "Municipal yard, Balasamudram, Hanamkonda", None, [("A1", "Pipes and fittings"), ("A2", "Valves and clamps"), ("B1", "Electrical"), ("B2", "Safety gear"),
     ("C1", "Office and small items"), ("D1", "Chemicals, locked"), ("T1", "Tools"), ("Y1", "Yard")]),
    ("WGL", "Warangal zone store", "ZONAL", 56, -80, 120, "Beside the ward office, Mandi Bazar, Warangal", None, [("A1", "Pipes and fittings"), ("B1", "Sanitation"), ("D1", "Chemicals, locked")]),
    ("KZP", "Kazipet zone store", "ZONAL", 48, 60, -90, "Municipal compound, Nayeem Nagar", None, [("A1", "Pipes and fittings"), ("B1", "Sanitation")]),
    ("SITE1", "Drain work store, Nayeem Nagar", "SITE", 48, -140, -40, "Beside the drain work", "WRK-NN-DRAIN", []),
]
#: who keeps which store
KEEPS = {"CEN": [KEEPER], "WGL": [KEEPER], "KZP": [], "SITE1": []}


async def seed_inv_data(db: AsyncSession) -> None:
    await _sync_components(db)
    if settings.ENVIRONMENT != "development":
        return
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(WARD_CENTRES)))).scalars().all()}
    if len(wards) < len(WARD_CENTRES):
        return
    await _seed_users(db)
    if await db.scalar(select(InvStore.id).where(InvStore.tenant_id == TENANT).limit(1)):
        return
    _settings(db)
    for code, name, kind, ward, east, north, address, job, shelves in STORES:
        lng, lat = off(ward, east, north)
        store = InvStore(tenant_id=TENANT, code=code, name=name, kind=kind, ward_id=wards[ward].id, address=address, latitude=lat, longitude=lng, keepers_json=dumps(KEEPS[code]), job_ref=job, created_by=SEED_ACTOR)
        db.add(store)
        await db.flush()
        db.add_all([InvBin(tenant_id=TENANT, store_id=store.id, code=b, name=n) for b, n in shelves])
    for code, name, te, unit, kind, need, least, again, most, days, rate, gst, more in ITEMS:
        db.add(InvItem(tenant_id=TENANT, code=code, name=name, name_te=te, unit=unit, category=kind, need=need, min_qty=least, reorder_qty=again, max_qty=most, lead_days=days, rate=Decimal(rate), gst_percent=gst,
                       created_by=SEED_ACTOR, held_qty=0, held_value=0, **more))
    await db.commit()
    logger.info("Stores: %d stores and %d items.", len(STORES), len(ITEMS))
    if os.getenv("INV_DEMO", "1") != "0":
        from app.db.inv_demo import seed_demo
        await seed_demo(db)


def _settings(db: AsyncSession) -> None:
    """This city's own values: its Finance accounts and functions, and what its workers are due. A new city starts from the shipped defaults."""
    from app.api.v1.inv.settings import DEFAULT_SETTINGS as D
    links = {**D["integrationLinks"], "I-13": {**D["integrationLinks"]["I-13"], "enabled": True}}
    function = {"WATER": "WS", "SANITATION": "SWM", "ENGINEERING": "PWR", "LIGHTING": "SL", "PARKS": "PWR", "OFFICE": "GAD"}
    months = lambda *rows: [{"item": i, "quantity": n, "months": m} for i, n, m in rows]  # noqa: E731
    gear = {"SANITATION": months(("GLOVES", 2, 3), ("BOOTS", 1, 12), ("MASK", 10, 1), ("VEST", 1, 12), ("RAINCOAT", 1, 24), ("UNIFORM", 2, 12)),
            "SEWER": months(("GLOVES", 2, 2), ("BOOTS", 1, 6), ("MASK", 10, 1), ("VEST", 1, 12), ("HELMET", 1, 36), ("UNIFORM", 2, 12)),
            "WATER": months(("GLOVES", 2, 4), ("BOOTS", 1, 12), ("VEST", 1, 12), ("HELMET", 1, 36), ("UNIFORM", 2, 12)),
            "ELECTRICAL": months(("GLOVES", 1, 6), ("HELMET", 1, 36), ("VEST", 1, 12), ("UNIFORM", 2, 12)), "GARDENER": months(("GLOVES", 2, 6), ("BOOTS", 1, 12), ("UNIFORM", 2, 12)),
            "DRIVER": months(("UNIFORM", 2, 12), ("VEST", 1, 12))}
    values: Dict[str, Any] = {
        "integrationLinks": links, "departments": [{**d, "function": function[d["code"]]} for d in D["departments"]],
        "accounts": {**D["accounts"], "stock": "4301001", "use": "2308001", "opening": "3101001", "bank": "4502101", "scrapIncome": "1808001", "fund": "GEN", "function": "PWR", "penalty": "PENALTY", "byCategory": [{"category": "FUEL", "stock": "4301001", "use": "2301001"}]},
        "gear": [{**g, "items": gear[g["kind"]]} for g in D["gear"]],
    }
    for key, value in values.items():
        since = today() - datetime.timedelta(days=400)
        db.add(InvSetting(tenant_id=TENANT, key=key, value_json=dumps(value), effective_from=since, reason="Sample values for the demonstration", created_by=SEED_ACTOR))


async def _sync_components(db: AsyncSession) -> None:
    if not await db.scalar(select(ModuleModel.code).where(ModuleModel.code == "INV")):
        return
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "INV"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(INV_COMPONENTS, start=1):
        row, path = rows.get(code), f"/modules/inv/{screen}"
        about = f"{name} - Granular RBAC process under INV"
        if row is None:
            db.add(ComponentModel(parent_module_code="INV", code=code, name=name, description=about, component_type=kind, route_path=path, frontend_permission_key=f"{code}:VIEW",
                                  backend_api_permission_key=f"INV:{code}:EXECUTE", supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"], dependencies=[], status="Published",
                                  display_order=order))
        elif row.name != name or row.route_path != path:
            row.name, row.component_type, row.route_path, row.display_order, row.description = name, kind, path, order, about
    for code in OLD_COMPONENTS:
        if code in rows:
            rows[code].status = "Deprecated"
    await db.commit()


async def _seed_users(db: AsyncSession) -> None:
    for username, name, role in ((OFFICER, "S. Padma (Stores Officer)", "stores_officer"), (KEEPER, "B. Ramesh (Storekeeper)", "storekeeper")):
        if not await db.scalar(select(User.id).where(User.username == username)):
            db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD), full_name=name, role=role, assigned_modules="INV", is_active=True))
    for username in (COMMISSIONER, WATER_OFFICER, CREW, ACCOUNTANT, ACCOUNTS, *OTHERS):  # people who already have a sign-in for other modules
        user = await db.scalar(select(User).where(User.username == username))
        if user is not None and "INV" not in (user.assigned_modules or "").split(","):
            user.assigned_modules = ",".join(filter(None, [user.assigned_modules, "INV"]))
    await db.commit()
