"""What is built against what was permitted (SRS BPM-FR-013): at a stage, and from a survey flown over the city."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import AGENCY, B, BLOCK, CITIZEN, ENGINEER, INSPECTOR, PLANNER, act, applied, at_site, inspected, measured, mortgaged, notice, rain_certified, rows, today
from test_bpm_planning_e2e import W, X, Y, block

from app.core import geo
from app.db.bpm_drawing_models import BpmSurveyFind
from app.db.bpm_models import BpmApplication
from app.db.tpl_models import TplCase


def spot(x, y=Y):
    lng, lat = geo.middle(block(W, x, y, 1, 1))
    return {"lat": lat, "lng": lng}


async def started(api, x, name, **more):
    a = await applied(api, {**BLOCK, **spot(x), "projectName": name, **more})
    no = a["appNo"]
    await inspected(api, no)
    await act(api, no, "APPROVE")
    await mortgaged(api, no, 450)
    return await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER, **await at_site(api, a, CITIZEN))


def test_far_over_the_plan_goes_to_town_planning_and_is_never_charged(run):
    async def steps(api):
        a = await started(api, X, "Too big at the roof")
        no = a["appNo"]
        # the plinth is 4% over but one gap is 8% short: charged, as at the end
        gap = await act(api, no, "STAGE", measuredSqm=936, shape={"frontM": 5.52}, **await at_site(api, a))
        assert gap["stages"][0]["penalty"] == 10000 and not gap["stages"][0]["ok"] and gap["penaltyDue"] in (10000, "10000.00") and not await rows(TplCase, TplCase.source_no == no)
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        # 14% over at the roof: no charge can put that right
        big = await act(api, no, "STAGE", measuredSqm=5130, shape={"heightM": 17}, **await at_site(api, a))
        st = big["stages"][1]
        assert st["beyond"] and st["penalty"] == 0 and st["caseNo"] and float(big["penaltyDue"]) == 0 and "too much to be put right" in big["events"][-2]["remark"]
        assert [(c.kind, c.case_no) for c in await rows(TplCase, TplCase.source_no == no)] == [("ILLEGAL", st["caseNo"])]
        # the finished building: the same case, still no charge
        await rain_certified(api, no, **await at_site(api, a))
        await notice(api, no, [(0, "All", "APARTMENT", 5130)])
        end = await measured(api, no, BLOCK, 5130)
        assert end["completions"][-1]["planningCase"] == st["caseNo"] and float(end["completions"][-1]["charge"]) == 0 and len(await rows(TplCase, TplCase.source_no == no)) == 1
        # within 10% it is charged as before
        b = await started(api, X + 200, "A little over")
        await act(api, b["appNo"], "STAGE", measuredSqm=900, **await at_site(api, b))
        roof = await act(api, b["appNo"], "STAGE", measuredSqm=4900, **await at_site(api, b))
        assert roof["stages"][1]["penalty"] == 175000 and not roof["stages"][1].get("beyond")
    run(steps)


def test_a_survey_from_above(run):
    async def steps(api):
        fine, big, early = await started(api, X, "As permitted"), await started(api, X + 200, "Grown wide"), None
        waiting = await applied(api, {**BLOCK, **spot(X + 400), "projectName": "Not started"})
        await inspected(api, waiting["appNo"])
        await act(api, waiting["appNo"], "APPROVE")
        early = waiting["appNo"]
        await api.post("/areas", PLANNER, {"kind": "LAKE", "name": "Survey Tank", "sizeHa": 20, "surveyed": True, "geometry": block(W, X + 600, Y, 80, 80)})

        def outline(x, wide, tall, height=None, name=None, y=Y):
            return {"type": "Feature", "properties": {**({"height_m": height} if height else {}), **({"name": name} if name else {})}, "geometry": block(W, x - wide / 2, y - tall / 2, wide, tall)}
        body = {"kind": "DRONE", "source": "Test flight", "takenOn": str(today()), "features": {"type": "FeatureCollection", "features": [
            outline(X, 30, 30, 17.2), outline(X + 200, 36, 30, 21), outline(X + 400, 20, 20), outline(X + 640, 20, 20, 6, "Shed by the tank", Y + 40), outline(X + 900, 12, 10, name="Alone"), outline(X + 950, 2, 2, name="Hut"),
            {"type": "Feature", "properties": {"name": "A line"}, "geometry": {"type": "LineString", "coordinates": [[79.5, 18], [79.6, 18]]}}]}}
        await api.post("/surveys", CITIZEN, body, 403, base=B)
        await api.post("/surveys", INSPECTOR, body, 403, base=B)
        await api.post("/surveys", PLANNER, {**body, "takenOn": str(today() + datetime.timedelta(days=1))}, 400, base=B)
        await api.post("/surveys", PLANNER, {**body, "features": {"type": "FeatureCollection", "features": []}}, 400, base=B)
        s = await api.post("/surveys", PLANNER, body, base=B)
        assert s["outlines"] == 5 and len(s["problems"]) == 2 and s["counts"] == {"OK": 1, "BEYOND": 1, "EARLY": 1, "NO_PERMIT": 2} and s["waiting"] == 4
        got = {f["name"]: f for f in (await api.get("/survey-finds", PLANNER, base=B, survey=s["surveyNo"]))["items"]}
        assert got["As permitted"]["state"] == "OK" and got["As permitted"]["appNo"] == fine["appNo"]
        wide = got["Grown wide"]
        assert {r["code"]: r["state"] for r in wide["rows"]} == {"FOOTPRINT": "BEYOND", "HEIGHT": "BEYOND"} and wide["rows"][0]["seen"] > wide["rows"][0]["measured"] and "charge" not in wide["rows"][0]
        assert got["Not started"]["state"] == "EARLY" and got["Shed by the tank"]["limits"][0]["name"] == "Survey Tank" and got["Alone"]["limits"] == []
        assert not await rows(TplCase, TplCase.source_no == big["appNo"]), "a picture accuses nobody: an officer decides"

        async def say(name, answer, expect=200, **more):
            return await api.post(f"/survey-finds/{got[name]['id']}", PLANNER, {"answer": answer, **more}, expect, base=B)
        await say("As permitted", "SENT", 409)
        await say("Alone", "LEFT", 400)
        assert (await say("Alone", "LEFT", note="A bus shelter"))["answer"] == "LEFT"
        sent = await say("Grown wide", "SENT")
        await say("Grown wide", "SENT", 409)
        shed = await say("Shed by the tank", "SENT")
        cases = {c.case_no: c for c in await rows(TplCase, TplCase.case_no.in_([sent["caseNo"], shed["caseNo"]]))}
        assert cases[sent["caseNo"]].kind == "ILLEGAL" and cases[shed["caseNo"]].kind == "ENCROACH" and cases[shed["caseNo"]].source_no == s["surveyNo"]
        assert "ground covered" in str(await api.get(f"/cases/{sent['caseNo']}", PLANNER))
        now = await api.get(f"/applications/{big['appNo']}", PLANNER, base=B)
        assert any(e["action"] == "SENT_TO_PLANNING" for e in now["events"])
        left = await api.get("/survey-finds", PLANNER, base=B, waiting=True, survey=s["surveyNo"])
        assert [f["name"] for f in left["items"]] == ["Not started"] and left["items"][0]["appNo"] == early
        assert (await api.get("/survey-finds", PLANNER, base=B, search="Grown"))["total"] >= 1
        mine = await api.get("/surveys", PLANNER, base=B, search=s["surveyNo"])
        assert mine["total"] == 1 and mine["items"][0]["waiting"] == 1

        # a satellite picture is less sure of a wall, so the same outline says less; a building on the city's records is only counted
        rough = await api.post("/surveys", PLANNER, {**body, "kind": "SATELLITE", "features": {"type": "FeatureCollection", "features": [outline(X + 200, 33, 30)]}}, base=B)
        assert rough["counts"] == {"OK": 1}
        assert len(await rows(BpmSurveyFind, BpmSurveyFind.survey_no == rough["surveyNo"])) == 1 and (await rows(BpmApplication, BpmApplication.app_no == fine["appNo"]))[0].status == "CONSTRUCTION"
    run(steps)
