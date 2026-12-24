"""The master plan as versions with dates: drawn, loaded from a file, objected to, approved, and followed by the City Map (SRS TPL-FR-001)."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CITIZEN, COMMISSIONER, PLANNER, change, rows, today
from app.db.gis_models import GisFeature
from app.db.tpl_models import TplPlan, TplPlanFeature
from test_tpl_plot_e2e import W, X, Y, block

DAY = datetime.timedelta(days=1)


def test_a_plan_from_draft_to_the_city_map(run):
    async def steps(api):
        made = await api.post("/plans", PLANNER, {"name": "Variation 1: Balasamudram", "about": "A market and a wider road."})
        no = made["planNo"]
        await api.post("/plans", COMMISSIONER, {"name": "Not mine to draw"}, 403)
        await api.post(f"/plans/{no}/publish", PLANNER, {}, 400)                                      # empty
        await api.post(f"/plans/{no}/pieces", PLANNER, {"layer": "LANDUSE", "name": "New market", "kind": "COMMERCIAL", "surveyed": True, "geometry": block(W, X, Y, 100, 100)})
        await api.post(f"/plans/{no}/pieces", PLANNER, {"layer": "LANDUSE", "name": "Bad", "kind": "MOON", "geometry": block(W, X, Y, 100, 100)}, 400)
        # a road that stands is widened: its line is kept, only the planned width is new
        road = next(f for f in await rows(TplPlanFeature, TplPlanFeature.layer == "ROAD") if (f.name or "") == "Balasamudram Main Road")
        await api.post(f"/plans/{no}/pieces", PLANNER, {"layer": "ROAD", "key": road.feature_key, "widthM": 12.19, "plannedWidthM": 24})
        await api.post(f"/plans/{no}/pieces", PLANNER, {"layer": "ROAD", "key": road.feature_key, "widthM": 12.19, "plannedWidthM": 6}, 400)
        file = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"survey_no": "Sy. No. 700", "owner": "government"}, "geometry": block(W, X, Y + 200, 50, 50)},
            {"type": "Feature", "properties": {"owner": "private"}, "geometry": block(W, X, Y + 300, 50, 50)}]}
        out = await api.post(f"/plans/{no}/file", PLANNER, {"layer": "SURVEY", "features": file})
        assert (out["loaded"], out["problemCount"]) == (1, 1)
        page = await api.get(f"/plans/{no}", PLANNER)
        assert page["pieces"] == 3 and any("planned 24 m" in f["change"] for f in page["features"])
        middle = {"latitude": block(W, X, Y, 100, 100)["coordinates"][0][0][1] + 0.0003, "longitude": block(W, X, Y, 100, 100)["coordinates"][0][0][0] + 0.0003}
        assert (await api.post("/check", PLANNER, middle))["verdict"] == "UNKNOWN", "a draft changes nothing"

        await api.post(f"/plans/{no}/publish", PLANNER, {"days": 5}, 400)
        await api.post(f"/plans/{no}/publish", PLANNER, {"days": 20})
        said = await api.post(f"/plans/{no}/objections", CITIZEN, {"person": "K. Venkateshwarlu", "text": "The market will bring lorries into our street."})
        seen = await api.get("/open-plans", CITIZEN)
        assert [x["planNo"] for x in seen] == [no] and seen[0]["mine"][0]["objectionNo"] == said["objectionNo"] and not seen[0]["createdBy"]
        approve = {"resolutionNo": "CR 45/2026", "resolutionOn": today().isoformat(), "effectiveFrom": today().isoformat()}
        await api.post(f"/plans/{no}/approve", COMMISSIONER, approve, 400)                            # people can still object
        await change(TplPlan, TplPlan.plan_no == no, objections_until=today() - DAY)
        await api.post(f"/plans/{no}/objections", CITIZEN, {"person": "Somebody Late", "text": "I only heard of this today."}, 400)
        await api.post(f"/plans/{no}/approve", COMMISSIONER, approve, 400)                            # one objection has no answer
        await api.post(f"/objections/{said['objectionNo']}/answer", PLANNER, {"accept": False, "answer": "Lorries will use the bypass road."})
        await api.post(f"/plans/{no}/approve", PLANNER, approve, 403)
        done = await api.post(f"/plans/{no}/approve", COMMISSIONER, approve)
        assert "In force" in done["message"]

        now = await api.post("/check", PLANNER, middle)
        assert now["zone"]["code"] == "C"
        assert (await api.post("/check", PLANNER, {**middle, "on": (today() - DAY).isoformat()}))["verdict"] == "UNKNOWN", "yesterday it was not"
        owner = await api.post("/check", PLANNER, {"number": "Sy. No. 700"})
        assert owner["land"][0]["stops"] and owner["verdict"] == "NO"
        # the City Map follows
        g = (await rows(GisFeature, GisFeature.layer == "LANDUSE", GisFeature.name == "New market"))[0]
        assert g.kind == "COMMERCIAL" and not g.is_approximate
        old = [f for f in await rows(TplPlanFeature, TplPlanFeature.feature_key == road.feature_key)]
        assert len(old) == 2 and {f.valid_to for f in old} == {None, today()}
        wide = await api.get("/plan-map", CITIZEN, bbox=f"{road.min_lng},{road.min_lat},{road.max_lng},{road.max_lat}", layers="ROAD")
        assert any(f["plannedWidthM"] == 24 for f in wide["features"])
        # a plot beside it now gives land for the road
        listed = await api.get("/plans", PLANNER, search="Variation 1")
        assert listed["items"][0]["state"] == "IN_FORCE" and listed["items"][0]["objections"]["all"] == 1
        await api.post(f"/plans/{no}/withdraw", PLANNER, {"reason": "Too late for this"}, 400)

        # a plan approved for a later day waits for it, and the nightly work brings it
        later = (await api.post("/plans", PLANNER, {"name": "Variation 2: park"}))["planNo"]
        await api.post(f"/plans/{later}/pieces", PLANNER, {"layer": "LANDUSE", "name": "New park", "kind": "GREEN", "geometry": block(W, X + 300, Y, 100, 100)})
        await api.post(f"/plans/{later}/publish", PLANNER, {})
        await change(TplPlan, TplPlan.plan_no == later, objections_until=today() - DAY)
        await api.post(f"/plans/{later}/approve", COMMISSIONER, {**approve, "effectiveFrom": (today() + DAY).isoformat()})
        assert (await api.get(f"/plans/{later}", PLANNER))["state"] == "APPROVED"
        await change(TplPlan, TplPlan.plan_no == later, effective_from=today())
        from app.api.v1.tpl.common import system_context
        from app.api.v1.tpl.jobs import daily
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            assert (await daily(db, system_context("GWMC")))["plans"] == [later]
        assert (await api.get(f"/plans/{later}", PLANNER))["state"] == "IN_FORCE"
    run(steps)
