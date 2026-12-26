"""
Sample work for the demonstration city, on a new database only (TPL_DEMO=0 leaves it out). The plan gets Warangal's main roads and city-wide zones, traced
from the base map and marked approximate, so that a click anywhere in the city has an answer; and a draft plan people can object to.
"""
import logging

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import dumps, today
from app.db.gis_models import GisFeature
from app.db.models import User
from app.db.tpl_models import TplCounter, TplPlan, TplPlanFeature, TplSetting
from app.db.tpl_seed import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, TENANT, off, there

logger = logging.getLogger(__name__)

# (name, Telugu name, metres wide now, metres planned, corners)
ROADS = [
    ("National Highway 163", "జాతీయ రహదారి 163", 24.0, 30.0, [(79.56504, 18.00881), (79.57052, 18.00637), (79.57509, 18.00341), (79.58012, 18.00167), (79.5847, 17.99975), (79.58835, 17.99688), (79.59064, 17.9947), (79.59155, 17.99208), (79.59137, 17.9886), (79.59293, 17.98468), (79.59521, 17.98076), (79.5964, 17.97553), (79.59722, 17.97074)]),
    ("Hunter Road", "హంటర్ రోడ్డు", 15.0, 24.0, [(79.56504, 17.99017), (79.57052, 17.98668), (79.57509, 17.98424), (79.57921, 17.9818), (79.58012, 17.97945), (79.58195, 17.97771), (79.5879, 17.97597), (79.59613, 17.97466)]),
    ("MG Road", "ఎం.జి. రోడ్డు", 12.0, 18.0, [(79.59155, 17.99121), (79.59521, 17.99017), (79.59978, 17.9886), (79.60207, 17.9879)]),
    ("Narsampet Road", "నర్సంపేట రోడ్డు", 12.0, 18.0, [(79.60207, 17.98642), (79.60436, 17.98337), (79.60801, 17.97945), (79.61076, 17.9771), (79.61816, 17.97335)]),
    ("Desaipet Road", "దేశాయిపేట రోడ్డు", 12.0, 18.0, [(79.60207, 17.9879), (79.60527, 17.99296), (79.60801, 17.99644), (79.61076, 18.00036), (79.61259, 18.00428), (79.6135, 18.00951)]),
    ("Jayaprakash Narayan Road", "జయప్రకాశ్ నారాయణ్ రోడ్డు", 9.0, 12.0, [(79.60207, 17.98642), (79.60024, 17.98337), (79.59905, 17.97727), (79.59814, 17.97466)]),
]
# (key, name, land use, corners)
ZONES = [
    ("city homes", "Homes, city", "RESIDENTIAL", [(79.54213, 18.02197), (79.56042, 18.02545), (79.59334, 18.02633), (79.61894, 18.02197), (79.63723, 18.00977), (79.64089, 17.98538), (79.63723, 17.96795), (79.61711, 17.95575), (79.59334, 17.95227), (79.56956, 17.95401), (79.54944, 17.96272), (79.5403, 17.98538)]),
    ("lakeside green", "Lakeside green belt", "GREEN", [(79.58012, 17.98799), (79.5815, 17.98651), (79.58378, 17.98564), (79.5847, 17.9845), (79.58653, 17.98407), (79.5879, 17.98268), (79.58954, 17.98337), (79.59082, 17.98076), (79.58698, 17.98015), (79.58332, 17.98189), (79.58104, 17.9845)]),
    ("railway industry", "Industrial area by the railway", "INDUSTRIAL", [(79.60436, 17.97248), (79.61076, 17.97422), (79.61716, 17.97117), (79.61624, 17.96769), (79.60527, 17.96856)]),
]
# roads whose shopfronts are zoned for shops, with the depth of the strip on each side
SHOPS = {"National Highway 163": 60.0, "MG Road": 45.0, "Narsampet Road": 45.0}


async def _person(db: AsyncSession, username: str):
    """The context a real sign-in would have, so the sample goes through the same steps and checks as real work."""
    from app.api.v1.tpl.common import TplContext
    u = await db.scalar(select(User).where(User.username == username))
    return TplContext(tenant_id=TENANT, user={"id": u.id, "name": u.full_name, "email": u.email, "role": u.role}, username=u.username, roles={u.role})


async def _once(db: AsyncSession, step: str) -> bool:
    name = f"demo:{step}"
    if await db.scalar(select(TplCounter.value).where(TplCounter.tenant_id == TENANT, TplCounter.name == name)):
        return False
    db.add(TplCounter(tenant_id=TENANT, name=name, value=1))
    return True


async def _whole_city(db: AsyncSession) -> None:
    """The main roads and the zones between the wards, in the master plan itself."""
    plan = await db.scalar(select(TplPlan).where(TplPlan.tenant_id == TENANT, TplPlan.kind == "MASTER", TplPlan.state == "IN_FORCE").order_by(TplPlan.effective_from).limit(1))
    if plan is None or not await _once(db, "map"):
        return

    def piece(layer: str, key: str, name: str, geometry, **facts) -> None:
        b = geo.shape_bbox(geometry)
        db.add(TplPlanFeature(tenant_id=TENANT, plan_id=plan.id, layer=layer, feature_key=key, name=name, geometry=geometry, is_approximate=True, valid_from=plan.effective_from,
                              min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3], **facts))
    # the sample roads of Trade Licences run straight across a ward; the main roads traced here take their place in the plan
    await db.execute(delete(TplPlanFeature).where(TplPlanFeature.tenant_id == TENANT, TplPlanFeature.plan_id == plan.id, TplPlanFeature.feature_key.like("%@%")))
    for name, _, wide, planned, spots in ROADS:
        line = there(spots, line=True)
        piece("ROAD", name, name, line, width_m=wide, planned_width_m=planned, notified=True)
        if name in SHOPS:
            piece("LANDUSE", f"shops {name}", f"Along {name}", geo.strip(line, SHOPS[name]), kind="COMMERCIAL")
    for key, name, use, spots in ZONES:
        piece("LANDUSE", key, name, there(spots), kind=use)
    await db.commit()


async def _draft(db: AsyncSession) -> None:
    """A change to the plan that is open for objections now, with two objections, one of them answered."""
    if not await _once(db, "draft"):
        return
    from app.api.v1.tpl.objections import answer as answer_objection
    from app.api.v1.tpl.plans import add_piece, new_plan, object_to_plan, publish
    from app.schemas.tpl import AnswerIn, ObjectionIn, PlanIn, PlanPieceIn, PublishIn
    planner, citizen = await _person(db, PLANNER), await _person(db, CITIZEN)
    no = (await new_plan(PlanIn(name="Lakeside and Hunter Road variation", name_te="చెరువు ఒడ్డు, హంటర్ రోడ్డు మార్పు", kind="CHANGE",
                                about="A wider green belt beside Bhadrakali Lake, shops along Desaipet Road, and Hunter Road planned at 30 m.",
                                about_te="భద్రకాళి చెరువు పక్కన విశాలమైన పచ్చదనం, దేశాయిపేట రోడ్డు వెంట దుకాణాలు, హంటర్ రోడ్డు 30 మీటర్లకు."), planner, db))["planNo"]
    hunter = next(r for r in ROADS if r[0] == "Hunter Road")
    desaipet = next(r for r in ROADS if r[0] == "Desaipet Road")
    await add_piece(no, PlanPieceIn(layer="ROAD", key="Hunter Road", name="Hunter Road", width_m=hunter[2], planned_width_m=30, geometry=there(hunter[4], line=True)), planner, db)
    await add_piece(no, PlanPieceIn(layer="LANDUSE", name="Along Desaipet Road", kind="COMMERCIAL", geometry=geo.strip(there(desaipet[4], line=True), 40.0)), planner, db)
    await add_piece(no, PlanPieceIn(layer="LANDUSE", name="Lakeside park, east bank", kind="GREEN", geometry=there(
        [(79.58735, 17.9914), (79.58835, 17.9905), (79.58975, 17.98905), (79.59035, 17.98645), (79.59115, 17.98655), (79.59095, 17.9892), (79.58955, 17.99085), (79.58815, 17.99215)])), planner, db)
    await publish(no, PublishIn(days=30), planner, db)
    first = await object_to_plan(no, ObjectionIn(person="K. Venkateshwarlu", mobile="9000000101", text="Shops on Desaipet Road will bring more traffic past the school. Please keep that part for homes.",
                                                 latitude=17.99644, longitude=79.60801), citizen, db)
    await object_to_plan(no, ObjectionIn(person="Hunter Road Traders' Association", mobile="9000000102", text="At 30 m, forty shops lose their front. Please keep the plan at 24 m.",
                                         latitude=17.9798, longitude=79.5802), planner, db)
    await answer_objection(first["objectionNo"], AnswerIn(accept=True, answer="The part beside the school will stay residential in the final plan."), planner, db)


# (kind, name, ward, metres east and north of the ward's centre)
PLACES = [("HOSPITAL", "Urban health centre, Subedari", 14, -140, 90), ("HOSPITAL", "Urban health centre, Mandi Bazar", 56, 120, -80), ("MARKET", "Vegetable market, Mandi Bazar", 56, -90, 60),
          ("MARKET", "Rythu Bazar, Balasamudram", 22, 160, -110), ("SCHOOL", "Zilla Parishad High School, Mandi Bazar", 56, 60, 150)]
#: people in each ward, so that the ward analysis has something to measure: samples, not the census
PEOPLE = {"14": 11800, "22": 9600, "35": 13400, "48": 7200, "56": 14900}


async def _public_places(db: AsyncSession) -> None:
    """Clinics, markets and a second school beside the schools the City Map has, and how many people each ward holds."""
    if not await _once(db, "places"):
        return
    for kind, name, ward, east, north in PLACES:
        lng, lat = off(ward, east, north)
        db.add(GisFeature(tenant_id=TENANT, layer="PLACE", feature_key=name, name=name, kind=kind, geometry={"type": "Point", "coordinates": [lng, lat]}, min_lng=lng, max_lng=lng, min_lat=lat, max_lat=lat,
                          source="DEMO_APPROX", is_approximate=True, updated_by=PLANNER))
    db.add(TplSetting(tenant_id=TENANT, key="people", effective_from=today(), reason="Sample counts for the demonstration", created_by=COMMISSIONER,
                      value_json=dumps({"perHome": 4.3, "wards": PEOPLE, "source": "Sample counts for the demonstration. Enter the census count of each ward here."})))


async def seed_demo(db: AsyncSession) -> None:
    from app.db.tpl_demo_work import seed_work
    for step in (_whole_city, _public_places, _draft):
        await step(db)
    if await _once(db, "work"):
        await db.commit()
        await seed_work(db, {who: await _person(db, who) for who in (PLANNER, COMMISSIONER, INSPECTOR, CASHIER, CITIZEN)})
    logger.info("Town planning: sample work added.")
