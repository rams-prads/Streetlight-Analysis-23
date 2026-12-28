"""
Town Planning (SRS Module 13): its processes, and in development only, for the demonstration city, a believable plan: land use, roads and wards taken from
the City Map, building rules, protected areas, survey numbers and sign-ins. TPL_DEMO=0 leaves out the applications and cases (tpl_demo.py). Every shape is
marked approximate and every rate a sample until the city's own are loaded.
"""
import datetime
import logging
import os
from typing import Any, Dict, List, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.config import settings
from app.core.module_kit import dumps, today
from app.core.security import hash_password
from app.core.tpl_rules import DEFAULT_RULES
from app.db.models import ComponentModel, ModuleModel, User, Ward
from app.db.tpl_models import TplArea, TplPlanFeature, TplRuleSet
from app.db.water_seed import WARD_CENTRES

logger = logging.getLogger(__name__)
TENANT, SEED_ACTOR, DEMO_PASSWORD = "GWMC", "system.seed", "Planning@123"
PLANNER, COMMISSIONER, CASHIER, CITIZEN, INSPECTOR = "planner@gwmc.gov.in", "commissioner@gwmc.gov.in", "cashier@gwmc.gov.in", "citizen@gmail.com", "building.inspector@gwmc.gov.in"

# (code, name, kind, screen); the screen is the last part of its address
TPL_COMPONENTS = [
    ("TPL-P01", "Master plan and zoning layers", "Process", "plans"), ("TPL-P02", "Zoning and development control rules", "Process", "rules"), ("TPL-P03", "Zoning check and land-use certificate", "Process", "check"),
    ("TPL-P04", "Change of land use and master plan variation", "Workflow", "land-use"), ("TPL-P05", "Master plan roads and road widening", "Process", "widening"), ("TPL-P06", "Planning analytics", "Service", "wards"),
    ("TPL-P07", "Layout permission", "Workflow", "layouts"), ("TPL-P08", "Layout development works and mortgage release", "Process", "layouts"), ("TPL-P09", "Open spaces and amenity sites to the city", "Process", "open-spaces"),
    ("TPL-P10", "Sub-division and amalgamation of plots", "Process", "plots"), ("TPL-P11", "Layout regularisation (LRS)", "Workflow", "old-layouts"), ("TPL-P12", "Building regularisation and penalisation", "Workflow", "deviations"),
    ("TPL-P13", "Unauthorised construction enforcement", "Process", "illegal"), ("TPL-P14", "Encroachment removal", "Process", "encroachments"), ("TPL-P15", "Transferable development rights (TDR)", "Process", "tdr"),
    ("TPL-P16", "Development, impact and open space charges", "Service", "collect"), ("TPL-P17", "Advertisements and hoardings", "Process", "hoardings"), ("TPL-P18", "Telecom towers and right of way", "Process", "towers"),
    ("TPL-P19", "Heritage and protected monuments", "Process", "areas"), ("TPL-P20", "Street naming and door numbering", "Process", "streets"), ("TPL-P21", "Public planning portal", "Service", "public"),
    ("TPL-P22", "Dashboards", "Service", "home"), ("TPL-P23", "Restricted and buffer zone catalogue", "Process", "areas"),
]
# replaced by the process list of the SRS above
OLD_COMPONENTS = ("TPL-T01", "TPL-T02", "TPL-T03")

Metres = Tuple[float, float]


def off(ward: int, east: float, north: float) -> List[float]:
    lat, lng = WARD_CENTRES[ward]
    return [round(lng + east / geo.m_per_deg_lng(lat), 6), round(lat + north / geo.M_PER_DEG_LAT, 6)]


def block(ward: int, spots: Sequence[Metres]) -> Dict[str, Any]:
    ring = [off(ward, *s) for s in spots]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


def path(ward: int, spots: Sequence[Metres]) -> Dict[str, Any]:
    return {"type": "LineString", "coordinates": [off(ward, *s) for s in spots]}


def there(spots: Sequence[Metres], line: bool = False) -> Dict[str, Any]:
    """A shape traced from the base map: (longitude, latitude)."""
    ring = [list(s) for s in spots]
    return {"type": "LineString", "coordinates": ring} if line else {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


def square(lng: float, lat: float, east: float, north: float) -> Dict[str, Any]:
    x, y = east / 2 / geo.m_per_deg_lng(lat), north / 2 / geo.M_PER_DEG_LAT
    return there([(round(lng + i * x, 6), round(lat + j * y, 6)) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


# (kind, name, Telugu name, shape, facts)
AREAS: List[Tuple[str, str, str, Dict[str, Any], Dict[str, Any]]] = [
    ("LAKE", "Bhadrakali Lake", "భద్రకాళి చెరువు", there([(79.57583, 17.99714), (79.57875, 17.99644), (79.5815, 17.99627), (79.58378, 17.99513), (79.58698, 17.99252), (79.58726, 17.99017), (79.58863, 17.98877), (79.58927, 17.98599), (79.58899, 17.98381), (79.5879, 17.98285), (79.58653, 17.98424), (79.5847, 17.98468), (79.58378, 17.98581), (79.5815, 17.98668), (79.58058, 17.98816), (79.57875, 17.98877), (79.57647, 17.98877), (79.57372, 17.9893), (79.57217, 17.99078), (79.57253, 17.99226), (79.57464, 17.99296), (79.57601, 17.99383), (79.57528, 17.99557)]), {}),
    ("LAKE", "Tank beside Desaipet Road", "దేశాయిపేట రోడ్డు చెరువు", there([(79.61112, 18.0001), (79.61213, 17.99818), (79.61186, 17.99557), (79.61533, 17.99252), (79.6135, 17.99139), (79.60984, 17.99069), (79.61003, 17.9947)]), {}),
    ("LAKE", "Tank on the Paidipalle road", "పైడిపల్లి రోడ్డు చెరువు", there([(79.59882, 18.01064), (79.60248, 18.01099), (79.60687, 18.01186), (79.60431, 18.0089), (79.60157, 18.00594), (79.59809, 18.00507), (79.59846, 18.00803)]), {}),
    ("DRAIN", "Nayeem Nagar Nala", "నయీంనగర్ నాలా", path(48, [(-300, -700), (-160, -260), (-60, 120), (40, 560)]), {"width_m": 12.0}),
    ("DRAIN", "Bondi Vagu", "బొంది వాగు", path(56, [(-620, -260), (-240, -200), (140, -300), (560, -240)]), {"width_m": 18.0}),
    ("FLOOD", "Low-lying land beside Bondi Vagu", "బొంది వాగు పక్కన లోతట్టు ప్రాంతం", block(56, [(-500, -330), (520, -400), (540, -150), (-480, -120)]), {"grade": "MEDIUM"}),
    ("MONUMENT", "Thousand Pillar Temple", "వేయి స్తంభాల గుడి", square(79.5748, 18.0036, 90, 80), {"order_no": "ASI protected monument, Hanamkonda"}),
    ("HERITAGE", "Old Bungalow, Subedari", "పాత బంగ్లా, సుబేదారి", square(79.5475, 17.9905, 45, 45), {}),
    ("RAILWAY", "Kazipet to Warangal line", "కాజీపేట - వరంగల్ రైల్వే లైను", there([(79.56504, 17.97579), (79.57967, 17.97527), (79.59521, 17.97466), (79.60248, 17.97318), (79.61163, 17.97109), (79.62626, 17.96795), (79.64473, 17.96185)], line=True), {}),
    ("POWER", "132 kV line, Hasanparthy", "132 కె.వి. లైను, హసన్‌పర్తి", path(48, [(-700, -330), (-100, -290), (500, -270), (900, -240)]), {"voltage_kv": 132.0}),
    ("AIRPORT", "Mamnoor airport height zone", "మామునూరు విమానాశ్రయ ఎత్తు పరిధి", block(56, [(-1200, -1200), (1200, -1200), (1200, -500), (-1200, -500)]), {"max_height_m": 24.0}),
    ("WASTE", "Old dumping yard, Rampur", "పాత డంపింగ్ యార్డు, రాంపూర్", block(22, [(-900, 520), (-760, 520), (-760, 640), (-900, 640)]), {}),
    ("NO_ADS", "Temple street without hoardings", "హోర్డింగులు లేని గుడి వీధి", square(79.5750, 18.0034, 420, 300), {"order_no": "Council resolution 118 of 2025"}),
]
# (survey number, owner on record, ward, corners in metres from its centre); ward 0: longitudes and latitudes
SURVEY = [
    ("214/A", "PRIVATE", 48, [(180, -520), (420, -520), (420, -330), (180, -330)]), ("214/B", "PRIVATE", 48, [(420, -520), (560, -520), (560, -330), (420, -330)]),
    ("88", "GOVERNMENT", 56, [(240, 420), (420, 420), (420, 540), (240, 540)]), ("91/1", "PRIVATE", 56, [(-420, 60), (-230, 60), (-230, 220), (-420, 220)]),
    ("305", "ENDOWMENT", 0, [(79.5755, 18.0033), (79.5765, 18.0033), (79.5765, 18.0041), (79.5755, 18.0041)]), ("312", "PRIVATE", 22, [(-520, -480), (-300, -480), (-300, -300), (-520, -300)]),
    ("127", "PRIVATE", 35, [(-620, 200), (-430, 200), (-430, 360), (-620, 360)]), ("128", "ASSIGNED", 35, [(-430, 200), (-300, 200), (-300, 360), (-430, 360)]),
]


async def seed_tpl_data(db: AsyncSession) -> None:
    await _sync_components(db)
    if settings.ENVIRONMENT != "development":
        return
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(WARD_CENTRES)))).scalars().all()}
    if len(wards) < len(WARD_CENTRES):
        return
    await _seed_users(db)
    await _seed_plan(db)
    from app.db.fin_seed import seed_module_posting
    await seed_module_posting(db, "TPL")
    if os.getenv("TPL_DEMO", "1") != "0":
        from app.db.tpl_demo import seed_demo
        await seed_demo(db)
        from app.db.bpm_seed import OFFICER
        from app.db.bpm_site_seed import seed_bpm_survey
        await seed_bpm_survey(db, TENANT, OFFICER)  # laid over this plan, so it comes after it


async def _sync_components(db: AsyncSession) -> None:
    if not await db.scalar(select(ModuleModel.code).where(ModuleModel.code == "TPL")):
        return
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "TPL"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(TPL_COMPONENTS, start=1):
        row, path_ = rows.get(code), f"/modules/tpl/{screen}"
        if row is None:
            db.add(ComponentModel(parent_module_code="TPL", code=code, name=name, description=f"{name} - Granular RBAC process under TPL", component_type=kind, route_path=path_, frontend_permission_key=f"{code}:VIEW",
                                  backend_api_permission_key=f"TPL:{code}:EXECUTE", supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"], dependencies=[], status="Published", display_order=order))
        elif row.name != name or row.route_path != path_:
            row.name, row.component_type, row.route_path, row.display_order, row.description = name, kind, path_, order, f"{name} - Granular RBAC process under TPL"
    for code in OLD_COMPONENTS:
        if code in rows:
            rows[code].status = "Deprecated"
    await db.commit()


async def _seed_users(db: AsyncSession) -> None:
    if not await db.scalar(select(User.id).where(User.username == INSPECTOR)):
        db.add(User(tenant_id=TENANT, username=INSPECTOR, email=INSPECTOR, password_hash=hash_password(DEMO_PASSWORD), full_name="G. Rajender (Building Inspector)", role="building_inspector", assigned_modules="TPL"))
    for username in (PLANNER, COMMISSIONER, CASHIER, CITIZEN):  # people who already have a sign-in for other modules
        user = await db.scalar(select(User).where(User.username == username))
        if user is not None and "TPL" not in (user.assigned_modules or "").split(","):
            user.assigned_modules = ",".join(filter(None, [user.assigned_modules, "TPL"]))
    await db.commit()


def _box(shape: Dict[str, Any]) -> Dict[str, float]:
    b = geo.shape_bbox(shape)
    return dict(min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3])


async def _seed_plan(db: AsyncSession) -> None:
    """The first set of rules, the plan as the City Map has it, survey numbers and protected areas. Once only."""
    if await db.scalar(select(TplRuleSet.id).where(TplRuleSet.tenant_id == TENANT).limit(1)):
        return
    from app.api.v1.tpl.common import new_doc_no, system_context
    from app.api.v1.tpl.plans import follow_map
    start = datetime.date(today().year - 1, 4, 1)
    ctx = system_context(TENANT, SEED_ACTOR)
    db.add(TplRuleSet(tenant_id=TENANT, version_no=1, state="IN_FORCE", rules_json=dumps(DEFAULT_RULES), order_no="Sample rules", reason="The first set, the same as Building Permissions had", effective_from=start, proposed_by=SEED_ACTOR,
                      decided_by=SEED_ACTOR))
    await db.flush()
    plan = await follow_map(db, ctx, "Warangal master plan 2041")
    if plan is not None:
        plan.kind, plan.name_te, plan.prepared_by, plan.source = "MASTER", "వరంగల్ మాస్టర్ ప్లాన్ 2041", "Kakatiya Urban Development Authority", "Approximate sample shapes from the City Map"
        plan.effective_from, plan.resolution_no, plan.resolution_on = start, "Sample", start - datetime.timedelta(days=30)
        plan.about = "Land use, roads and ward outlines of the whole city. The shapes are samples until the authority's own files are loaded."
        plan.about_te = "నగరమంతటి భూ వినియోగం, రోడ్లు, వార్డు హద్దులు. అసలు ఫైళ్లు వచ్చే వరకు ఇవి నమూనా ఆకారాలు."
        for no, owner, ward, spots in SURVEY:
            shape = block(ward, spots) if ward else there(spots)
            db.add(TplPlanFeature(tenant_id=TENANT, plan_id=plan.id, layer="SURVEY", feature_key=no, name=no, kind=owner, geometry=shape, is_approximate=True, valid_from=start, **_box(shape)))
        await db.flush()
        for f in (await db.execute(select(TplPlanFeature).where(TplPlanFeature.plan_id == plan.id))).scalars().all():
            f.valid_from = start
    for kind, name, te, shape, facts in AREAS:
        if kind == "LAKE":
            facts = {**facts, "size_ha": round(geo.area_m2(shape) / 10000, 1)}
        db.add(TplArea(tenant_id=TENANT, area_no=await new_doc_no(db, TENANT, "TPA", "area"), kind=kind, name=name, name_te=te, geometry=shape, is_approximate=True, valid_from=start, created_by=SEED_ACTOR, **facts, **_box(shape)))
    await db.commit()
    logger.info("Town planning: a sample plan, %d protected areas and %d survey numbers.", len(AREAS), len(SURVEY))

