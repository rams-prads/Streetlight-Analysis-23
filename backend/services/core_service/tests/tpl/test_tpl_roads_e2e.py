"""Widening a road, from its line on the map to the land given, and the development rights earned by it (SRS TPL-FR-005, 015, 016)."""
import asyncio
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import B, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, books_agree, change, d, rows, today
from app.core import geo
from app.db.gis_models import GisFeature, GisGeometry
from app.db.ptx_models import PtxProperty
from app.db.session import AsyncSessionLocal
from app.db.tpl_land_models import TplHandoff, TplRoadWork, TplTdr
from app.db.tpl_models import TplPlanFeature
from app.db.tpl_seed import off
from test_tpl_plot_e2e import block

DAY = datetime.timedelta(days=1)
W, X, Y = 22, 4000, 1500
MINE, NEXT = "GWMC-P-00000001", "GWMC-P-00000002"
HOUSE = {"projectName": "House with more floors", "address": "Postal Colony, Hanamkonda", "zone": "R", "buildingUse": "HOUSE", "plotSqm": 200, "roadWidthM": 9, "heightM": 9, "floors": 3, "groundCoverSqm": 120, "builtUpSqm": 330,
         "setbackFrontM": 3, "setbackRearM": 1.5, "setbackSideM": 1.5, "parkingSlots": 1, "applicantName": "K. Venkateshwarlu", "applicantMobile": "9000000101", "selfCertified": True}


async def survey(upin, x):
    shape = block(W, x, Y, 14, 14)
    b, (lng, lat) = geo.bbox(shape), geo.middle(shape)
    prop = (await rows(PtxProperty, PtxProperty.upin == upin))[0]
    await change(GisGeometry, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == prop.id, geometry=shape, is_approximate=False, min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3])
    await change(PtxProperty, PtxProperty.id == prop.id, latitude=lat, longitude=lng, site_area_sqyd=234)


async def road(name, width):
    """A road on the plan, 5 m south of the plots."""
    line = {"type": "LineString", "coordinates": [off(W, X - 100, Y - 5), off(W, X + 300, Y - 5)]}
    plan, b = (await rows(TplPlanFeature))[0].plan_id, geo.line_bbox(line)
    async with AsyncSessionLocal() as db:
        db.add(TplPlanFeature(tenant_id="GWMC", plan_id=plan, layer="ROAD", feature_key=name, name=name, geometry=line, width_m=width, is_approximate=False, valid_from=today() - 30 * DAY, min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3]))
        await db.commit()
    return line


def test_a_road_is_widened(run):
    async def steps(api):
        await survey(MINE, X)
        await survey(NEXT, X + 40)
        await road("Test Market Road", 9.0)
        ask = {"roadKey": "Test Market Road", "plannedWidthM": 18}
        await api.post("/road-works/preview", CITIZEN, ask, 403)
        await api.post("/road-works/preview", PLANNER, {**ask, "plannedWidthM": 8}, 400)
        seen = await api.post("/road-works/preview", PLANNER, ask)
        # 9 m on each side of the middle, which is 5 m from the plots: 4 m of each 14 m front
        assert {p["upin"] for p in seen["plots"]} == {MINE, NEXT} and all(abs(p["areaSqm"] - 56) < 1 and abs(p["deepM"] - 4) < 0.2 for p in seen["plots"]), seen["plots"]
        no = (await api.post("/road-works", PLANNER, {**ask, "reason": "Buses cannot pass each other near the market."}))["workNo"]
        await api.post("/road-works", PLANNER, {**ask, "reason": "The same road asked for again."}, 400)
        await api.post(f"/road-works/{no}/act/RECOUNT", PLANNER, {"values": {}})
        assert not await api.get("/my-land", CITIZEN), "a draft is nobody's business yet"

        yes = {"values": {"resolutionNo": "CR 60/2026", "resolutionOn": today().isoformat()}}
        await api.post(f"/road-works/{no}/act/APPROVE", PLANNER, yes, 403)
        await api.post(f"/road-works/{no}/act/APPROVE", COMMISSIONER, yes)
        mine = (await api.get("/my-land", CITIZEN))[0]
        assert mine["upin"] == MINE and mine["canObject"] and (await api.get(f"/takings/{mine['takingNo']}/paper", CITIZEN))["documentNo"].startswith("TNT")
        check = await api.post("/check", PLANNER, {"number": MINE})
        assert check["road"]["plannedWidthM"] == 18 and "widen" in str(check).lower(), (check["road"], check.get("conditions"))
        open_ = next(p for p in await api.get("/open-plans", CITIZEN) if p["planNo"] == no)
        assert open_["refType"] == "ROAD" and MINE not in str(open_) and "Venkateshwarlu" not in str(open_)
        said = await api.post(f"/road-works/{no}/object", CITIZEN, {"person": "K. Venkateshwarlu", "text": "Take the land from the other side, it is empty there."})

        page = await api.get(f"/road-works/{no}", PLANNER)
        acts = {a["code"]: a for a in page["actions"]}
        assert acts["BEGIN"]["locked"] and page["plots"] == 2 and page["objectionCount"]
        await change(TplRoadWork, TplRoadWork.work_no == no, objections_until=today() - DAY)
        await api.post(f"/road-works/{no}/act/BEGIN", PLANNER, {"values": {}}, 400)        # an objection has no answer
        await api.post(f"/objections/{said['objectionNo']}/answer", PLANNER, {"accept": False, "answer": "The other side is a drain that has to stay open."})
        await api.post(f"/road-works/{no}/act/BEGIN", PLANNER, {"values": {}})

        # the owner takes rights, the neighbour money
        other = next(k for k in page["takings"] if k["upin"] == NEXT)["takingNo"]
        await api.post(f"/takings/{other}/act/CHOOSE", CITIZEN, {"values": {"choice": "MONEY"}}, 404)
        await api.post(f"/takings/{mine['takingNo']}/act/CHOOSE", CITIZEN, {"values": {"choice": "TDR"}})
        await api.post(f"/takings/{other}/act/CHOOSE", PLANNER, {"values": {"choice": "MONEY"}})
        deed = {"givenSqm": 50, "deedNo": "GD 812/2026", "deedOn": today().isoformat(), "papers": [await api.photo(PLANNER)]}
        await api.post(f"/takings/{mine['takingNo']}/act/GIVE", CITIZEN, {"values": {**deed, "landValue": 6000}}, 403)
        await api.post(f"/takings/{mine['takingNo']}/act/GIVE", PLANNER, {"values": {**deed, "landValue": 6000}})
        await api.post(f"/takings/{other}/act/GIVE", PLANNER, {"values": {**deed, "deedNo": "GD 813/2026", "amount": "450000.50"}})
        await api.post(f"/takings/{other}/act/PAID", PLANNER, {"values": {"reference": "PV-2026-11", "on": today().isoformat()}})
        page = await api.get(f"/road-works/{no}", PLANNER)
        assert {a["code"]: a for a in page["actions"]}["FINISH"]["locked"], "a certificate still waits"
        tdr = next(k for k in page["takings"] if k["upin"] == MINE)["tdrNo"]
        await api.post(f"/tdrs/{tdr}/decide", PLANNER, {"approve": True}, 403)
        await api.post(f"/tdrs/{tdr}/decide", COMMISSIONER, {"approve": True})
        sent = await rows(TplHandoff, TplHandoff.module == "PTX", TplHandoff.kind == "ROAD")
        assert len(sent) == 2 and all(h.state == "DONE" for h in sent), [(h.state, h.result) for h in sent]
        assert [round(float(p.site_area_sqyd), 1) for p in await rows(PtxProperty, PtxProperty.upin == MINE)] == [174.2], "50 sq m is 59.8 sq yd less to be taxed"
        await api.post(f"/road-works/{no}/act/FINISH", PLANNER, {"values": {}})
        assert [r.width_m for r in await rows(TplPlanFeature, TplPlanFeature.feature_key == "Test Market Road", TplPlanFeature.valid_to.is_(None))] == [18]
        assert [h.state for h in await rows(TplHandoff, TplHandoff.module == "ENG", TplHandoff.ref_no == no)] == ["WAITING"]
        assert await rows(GisFeature, GisFeature.name == "Test Market Road", GisFeature.width_ft > 59), "the City Map follows"

        # a road that is not widened after all: the plan forgets it
        await road("Test Lane", 6.0)
        lane = (await api.post("/road-works", PLANNER, {"roadKey": "Test Lane", "plannedWidthM": 30, "reason": "A wider lane was asked for."}))["workNo"]
        await api.post(f"/road-works/{lane}/act/APPROVE", COMMISSIONER, yes)
        await api.post(f"/road-works/{lane}/act/DROP", COMMISSIONER, {"values": {"reason": "The bypass makes it needless."}})
        assert [r.planned_width_m for r in await rows(TplPlanFeature, TplPlanFeature.feature_key == "Test Lane", TplPlanFeature.valid_to.is_(None))] == [None]
        assert lane not in [p["planNo"] for p in await api.get("/open-plans", CITIZEN)]
    run(steps)


def test_development_rights(run):
    async def steps(api):
        t = (await rows(TplTdr, TplTdr.state == "ACTIVE"))[0].tdr_no
        page = await api.get(f"/tdrs/{t}", CITIZEN)
        assert d(page["rightsSqm"]) == 200 == d(page["leftSqm"]) and d(page["worth"]) == 300000 and page["can"]["transfer"]
        assert (await api.get(f"/tdrs/{t}/paper", CITIZEN))["code"]
        sale = {"to": "Sri Lakshmi Builders", "mobile": "9000000199", "sqm": 60, "deedNo": "TD 1/2026"}
        await api.post(f"/tdrs/{t}/transfer", CITIZEN, {**sale, "sqm": "200.01"}, 409)
        new = (await api.post(f"/tdrs/{t}/transfer", CITIZEN, sale))["tdrNo"]
        await api.get(f"/tdrs/{new}", CITIZEN, 404)
        assert d((await api.get(f"/tdrs/{t}", CITIZEN))["leftSqm"]) == 140
        await api.post(f"/tdrs/{new}/decide", COMMISSIONER, {"approve": False}, 400)
        await api.post(f"/tdrs/{new}/decide", COMMISSIONER, {"approve": False, "note": "The deed is not registered."})
        assert d((await api.get(f"/tdrs/{t}", CITIZEN))["leftSqm"]) == 200

        # two buyers at the same moment: only one gets it
        two = await asyncio.gather(*(api.post(f"/tdrs/{t}/transfer", CITIZEN, {**sale, "sqm": 120, "deedNo": f"TD {n}/2026"}, (201, 409)) for n in (2, 3)))
        assert sorted("tdrNo" in x for x in two) == [False, True], two
        new = next(x["tdrNo"] for x in two if "tdrNo" in x)
        await api.post(f"/tdrs/{new}/decide", COMMISSIONER, {"approve": True})
        assert d((await api.get(f"/tdrs/{t}", CITIZEN))["leftSqm"]) == 80

        # half on the permission, the rest before anybody moves in
        a = await api.post("/applications", CITIZEN, HOUSE, base=B)
        use = {"tdrNo": t, "appNo": a["appNo"], "sqm": 40}
        await api.post("/tdr-uses", INSPECTOR, use, 403)
        await api.post("/tdr-uses", CITIZEN, use)
        assert d((await api.get(f"/tdrs/{t}", CITIZEN))["leftSqm"]) == 60
        from app.api.v1.tpl.tdr import rights_waiting
        async with AsyncSessionLocal() as db:
            assert "20 sq m" in await rights_waiting(db, "GWMC", a["appNo"])
        shown = await api.get(f"/applications/{a['appNo']}", CITIZEN, base=B)
        assert any(e["action"] == "RIGHTS_USED" for e in shown["events"])
        await api.post(f"/tdrs/{t}/stop", COMMISSIONER, {"reason": "The land is doubted in court."})
        await api.post("/tdr-uses", CITIZEN, use, 409)
        await api.post(f"/tdrs/{t}/resume", COMMISSIONER, {"reason": "The court allowed it."})
        await api.post("/tdr-uses", CITIZEN, use)
        async with AsyncSessionLocal() as db:
            assert await rights_waiting(db, "GWMC", a["appNo"]) is None
        await api.post("/tdr-uses", CITIZEN, use, 400)

        # part of a development charge is paid with rights: 40 sq m left is worth 60,000
        photo = [await api.photo(CITIZEN)]
        lrs = {"plot": block(W, 2400, 1100, 20, 10), "areaSqm": 200, "plotNo": "14", "deedNo": "4499", "deedOn": "2015-06-01", "value": "4000"}
        no = (await api.open("LRS", **lrs, papers=photo))["caseNo"]
        await api.pay_online(no)
        await api.act(no, "APPROVE", areaSqm=200, value="4000", openSpace=False)
        due = await api.due(no)
        act = next(x for x in (await api.case(no, CITIZEN))["actions"] if x["code"] == "USE_RIGHTS")
        assert "60,000" in act["fields"][1]["hint"], act
        await api.act(no, "USE_RIGHTS", CITIZEN, 400, tdrNo=t, amount=60001)
        await api.act(no, "USE_RIGHTS", CITIZEN, tdrNo=t, amount=60000)
        assert await api.due(no) == due - 60000 and "USE_RIGHTS" not in [x["code"] for x in (await api.case(no, CITIZEN))["actions"]]
        page = await api.get(f"/tdrs/{t}", CITIZEN)
        assert page["state"] == "USED" and d(page["leftSqm"]) == 0 and sum(d(e["sqm"]) for e in page["ledger"]) == 0
        # the case ends before it was paid: the rights come back, and nothing is owed
        await api.act(no, "WITHDRAW", CITIZEN, reason="I am selling the plot instead.")
        page = await api.get(f"/tdrs/{t}", CITIZEN)
        assert page["state"] == "ACTIVE" and d(page["leftSqm"]) == 40 and await api.due(no) == 0
        sums = (await api.get("/tdrs", PLANNER))["sums"]
        assert d(sums["issued"]) == 200 and d(sums["left"]) == 160
        await books_agree(api)
    run(steps)
