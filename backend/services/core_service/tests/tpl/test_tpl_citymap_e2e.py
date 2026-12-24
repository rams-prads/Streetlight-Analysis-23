"""The plan and the City Map never disagree: the planning layers on the map, and a road file loaded there becomes a dated plan (SRS TPL-FR-001)."""
from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CITIZEN, PLANNER, change, rows
from app.core.security import hash_password
from app.db.models import User
from app.db.gis_models import GisFeature
from app.db.session import AsyncSessionLocal
from app.db.tpl_models import TplPlan, TplPlanFeature
import tpl_kit

M = "/api/v1/gis"
ADMIN = "map.admin@test.local"


def test_planning_on_the_city_map(run):
    async def steps(api):
        async with AsyncSessionLocal() as db:
            db.add(User(tenant_id="GWMC", username=ADMIN, email=ADMIN, password_hash=hash_password(tpl_kit.PASSWORDS[CITIZEN]), full_name="Map admin", role="super_admin", assigned_modules="ALL"))
            await db.commit()
        tpl_kit.PASSWORDS[ADMIN] = tpl_kit.PASSWORDS[CITIZEN]
        await api.open("CERTIFICATE", number="GWMC-P-00000004", purpose="BUILD")
        mine = {x["id"] for x in (await api.get("/layers", PLANNER, base=M))["layers"]}
        assert {"tpl-areas", "tpl-widening", "tpl-cases"} <= mine
        theirs = {x["id"] for x in (await api.get("/layers", CITIZEN, base=M))["layers"]}
        assert {"tpl-areas", "tpl-widening"} <= theirs and "tpl-cases" not in theirs
        await api.get("/layers/tpl-cases", CITIZEN, 403, base=M)
        lakes = await api.get("/layers/tpl-areas", CITIZEN, base=M)
        assert any(f["properties"]["name"] == "Bhadrakali Lake" and f["properties"]["limit"].startswith("30 m") for f in lakes["features"])
        cases = await api.get("/layers/tpl-cases", PLANNER, base=M)
        assert len(cases["features"]) == 1 and "person" not in cases["features"][0]["properties"]

        # a surveyed road file loaded on the map: the plan follows, the older width stays in its history
        road = next(g for g in await rows(GisFeature, GisFeature.layer == "ROAD") if g.name == "Subedari Main Road")
        plans = len(await rows(TplPlan))
        file = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"id": road.feature_key, "name": road.name, "width_m": 15}, "geometry": road.geometry}]}
        out = await api.post("/import", ADMIN, {"kind": "ROAD", "featureCollection": file, "reason": "Survey of main roads"}, base=M)
        assert out["replaced"] == 1 and len(await rows(TplPlan)) == plans + 1
        pieces = await rows(TplPlanFeature, TplPlanFeature.layer == "ROAD", TplPlanFeature.feature_key == road.feature_key)
        assert len(pieces) == 2 and [round(p.width_m) for p in pieces if p.valid_to is None] == [15]
        # the same file again changes nothing
        await api.post("/import", ADMIN, {"kind": "ROAD", "featureCollection": file, "reason": "The same file again"}, base=M)
        assert len(await rows(TplPlan)) == plans + 1
        # widened on the plan: the strip shows on the map
        await change(TplPlanFeature, TplPlanFeature.id == next(p.id for p in pieces if p.valid_to is None), planned_width_m=30)
        strips = await api.get("/layers/tpl-widening", CITIZEN, base=M)
        assert [f["properties"]["planned"] for f in strips["features"]] == ["30 m"] and strips["features"][0]["geometry"]["type"] in ("Polygon", "MultiPolygon")
    run(steps)
