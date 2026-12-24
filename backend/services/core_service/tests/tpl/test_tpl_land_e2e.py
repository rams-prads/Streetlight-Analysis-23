"""Applications about land, each from the form to its last paper: change of land use, layouts, splitting and joining plots, old layouts (SRS TPL-FR-004, 007 to 011, 016)."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, books_agree, change, d, nightly, rows, today
from app.core import geo
from app.db.gis_models import GisFeature
from app.db.ptx_models import PtxApplication
from app.db.tpl_land_models import TplHandoff, TplPlot
from app.db.tpl_models import TplCase, TplVisit
from test_tpl_plot_e2e import W, block

DAY = datetime.timedelta(days=1)
X, Y = 1900, 1100  # empty ground, still near enough to ward 22 to belong to it


async def upload(api, user=CITIZEN):
    return [await api.photo(user)]


def test_change_of_land_use(run):
    async def steps(api):
        form = await api.get("/case-kinds/LAND_USE/form", CITIZEN)
        assert form["preview"] and "newUse" in [f["key"] for f in form["fields"]]
        ask = {"number": "Sy. No. 91/1", "newUse": "COMMERCIAL", "why": "The road is wide now and the area needs shops."}
        shown = await api.post("/case-kinds/LAND_USE/preview", CITIZEN, {"values": ask})
        assert shown["rows"][1]["value"] == "₹2,000" and not shown.get("problem"), shown
        assert (await api.post("/case-kinds/LAND_USE/preview", CITIZEN, {"values": {}}))["problem"]
        no = (await api.open("LAND_USE", **ask, papers=await upload(api)))["caseNo"]
        before = await api.post("/check", PLANNER, {"number": "Sy. No. 91/1"})
        await api.act(no, "PUBLISH", expect=400, text="x" * 40)                   # not paid yet
        await api.pay_online(no)
        page = await api.case(no)
        assert page["state"] == "OFFICE" and {c["what"] for c in page["checks"]} >= {"Road"}
        publish = next(a for a in page["actions"] if a["code"] == "PUBLISH")
        await api.act(no, "PUBLISH", text=publish["fields"][0]["value"])

        # anybody but the applicant may object; the applicant's phone is nowhere in the notice
        await api.post(f"/cases/{no}/object", CITIZEN, {"person": "K. Venkateshwarlu", "text": "I object to my own file."}, 400)
        notice = next(x for x in await api.get("/open-plans", CITIZEN) if x["planNo"] == no)
        assert notice["refType"] == "CASE" and notice["features"][0]["geometry"] and "9000000101" not in str(notice)
        said = await api.post(f"/cases/{no}/object", PLANNER, {"person": "R. Sujatha", "text": "Lorries will stand in our lane all day.", "mobile": "9000000177"})
        page = await api.case(no)
        assert next(a for a in page["actions"] if a["code"] == "COUNCIL")["locked"] and page["objections"][0]["objectionNo"] == said["objectionNo"]
        await api.act(no, "COUNCIL", expect=400, advice="It fits the road and the area.")
        case = (await rows(TplCase, TplCase.case_no == no))[0]
        from app.core.module_kit import dumps, loads
        more = loads(case.details_json, {})
        more["notice"]["until"] = (today() - DAY).isoformat()
        await change(TplCase, TplCase.case_no == no, details_json=dumps(more))
        await api.act(no, "COUNCIL", expect=400, advice="It fits the road and the area.")   # an objection without an answer
        await api.post(f"/objections/{said['objectionNo']}/answer", PLANNER, {"accept": False, "answer": "Loading is kept inside the plot by a condition."})
        await api.act(no, "COUNCIL", advice="It fits the road and the area.")
        resolution = {"decision": "YES", "resolutionNo": "CR 51/2026", "resolutionOn": today().isoformat()}
        await api.act(no, "RESOLVE", PLANNER, 403, **resolution)
        await api.act(no, "RESOLVE", COMMISSIONER, **resolution)
        await api.act(no, "STATE", decision="YES", orderNo="G.O. Ms. 12", orderOn=(today() + DAY).isoformat(), expect=400)
        await api.act(no, "STATE", decision="YES", orderNo="G.O. Ms. 12", orderOn=today().isoformat())
        page = await api.case(no, CITIZEN)
        size = page["areaSqm"]
        lines = {x["component"]: d(x["amount"]) for x in page["money"]["lines"]}
        assert page["state"] == "CHARGES" and lines["LAND_USE_FEE"] == 2000 + round(size * 100) and "objections" in page
        await api.act(no, "SIGN", COMMISSIONER, 400)
        cheque = await api.pay(no, mode="CHEQUE", reference="110022", bank="SBI", instrumentDate=today().isoformat())
        assert (await api.case(no))["state"] == "ORDER"
        # the cheque comes back: it waits for its charges again, and goes on from the same place once they are paid
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        assert (await api.case(no))["state"] == "CHARGES"
        await api.pay(no)
        assert (await api.case(no))["state"] == "ORDER"
        await api.act(no, "SIGN", COMMISSIONER)
        paper = await api.get(f"/cases/{no}/paper", CITIZEN)
        assert paper["documentNo"].startswith("TLO") and "commercial" in paper["says"]
        after = await api.post("/check", PLANNER, {"number": "Sy. No. 91/1"})
        assert after["zone"]["code"] == "C" != (before["zone"] or {}).get("code")
        assert (await rows(GisFeature, GisFeature.layer == "LANDUSE", GisFeature.feature_key == f"case {no}"))[0].kind == "COMMERCIAL"
        assert all(x["planNo"] != no for x in await api.get("/open-plans", CITIZEN))

        # one the Council turns down owes nothing and changes nothing
        other = (await api.open("LAND_USE", PLANNER, plot=block(W, X, Y, 60, 60), newUse="MIXED", why="Homes above and shops below.", papers=await upload(api, PLANNER)))["caseNo"]
        await api.pay(other)
        await api.act(other, "PUBLISH", text="A notice of this change for people to read.")
        await change(TplCase, TplCase.case_no == other, details_json=dumps({**loads((await rows(TplCase, TplCase.case_no == other))[0].details_json, {}), "notice": {"on": today(), "until": today() - DAY, "text": "x"}}))
        await api.act(other, "COUNCIL", advice="The Council may decide.")
        await api.act(other, "RESOLVE", COMMISSIONER, 400, **{**resolution, "decision": "NO"})   # no reason
        await api.act(other, "RESOLVE", COMMISSIONER, **{**resolution, "decision": "NO", "note": "It is too far from a wide road."})
        assert (await api.case(other))["state"] == "REFUSED" and await api.due(other) == 0
    run(steps)


def test_a_layout_to_its_last_plot(run):
    async def steps(api):
        ask = {"name": "Sai Nagar", "number": "Sy. No. 312", "how": "DRAW", "frontM": 12, "depthM": 18, "roadM": 12, "planner": "M. Ravi, B.Plan", "licenceNo": "LTP/114"}
        shown = await api.post("/case-kinds/LAYOUT/preview", CITIZEN, {"values": ask})
        assert not shown.get("problem") and len(shown["marked"]) > 20 and shown["rows"][1]["label"] == "Plots", shown.get("problem")
        thin = await api.post("/case-kinds/LAYOUT/preview", CITIZEN, {"values": {**ask, "frontM": 5, "depthM": 10, "roadM": 5}})
        assert thin["warn"], "small plots on narrow roads are pointed out before anybody pays"
        # one property number of the tax roll is needed for a split later; this land has none
        no = (await api.open("LAYOUT", **ask, papers=await upload(api)))["caseNo"]
        await api.pay_online(no)
        page = await api.case(no)
        whole = geo.area_m2(page["map"]["plot"])
        assert page["state"] == "OFFICE" and abs(sum(p["areaSqm"] for p in page["plots"]) - whole) < 1, "the pieces fill the land"
        assert page["checks"] and all(c["textTe"] for c in page["checks"])
        advise = next(a for a in page["actions"] if a["code"] == "RECOMMEND")
        held = advise["fields"][0]["value"]
        why = {"why": "The shapes on the map are approximate; the survey settles it."} if any(f["key"] == "why" for f in advise["fields"]) else {}
        await api.act(no, "RECOMMEND", expect=400, mortgage=held[:1], **why)          # too little held
        await api.act(no, "RECOMMEND", mortgage=held, conditions="Plant trees along the roads.", **why)
        await api.act(no, "APPROVE", PLANNER, 403)
        await api.act(no, "APPROVE", COMMISSIONER)
        page = await api.case(no)
        dev = next(d(x["amount"]) for x in page["money"]["lines"] if x["component"] == "DEVELOPMENT")
        assert page["state"] == "CHARGES" and dev > 0 and page["documentNo"] is None
        await api.pay_online(no)
        page = await api.case(no, CITIZEN)
        assert page["state"] == "WORKS" and page["documentNo"].startswith("TLA") and sum(p["held"] for p in page["plots"]) == len(held)

        # buyers see the layout and which plots may not be sold
        listed = next(x for x in (await api.get("/layouts", CITIZEN))["items"] if x["caseNo"] == no)
        assert listed["held"] and "9000000101" not in str(listed)

        # nothing is released before a stage of works passes
        locked = {a["code"]: a["locked"] for a in (await api.case(no))["actions"]}
        assert locked["RELEASE"] and locked["DEED"]
        await api.act(no, "REPORT_WORKS", CITIZEN, stages=["ROADS", "DRAINS"], photos=await upload(api))
        visit = (await rows(TplVisit, TplVisit.ref_no == no, TplVisit.state == "PLANNED"))[0]
        spot = (page["longitude"], page["latitude"])
        await api.post(f"/visits/{visit.visit_no}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, spot), "note": "Roads are laid. The drain has no cover.", "stage_ROADS": "PASS", "stage_DRAINS": "FAIL"}}, 400)  # what is left is needed
        await api.post(f"/visits/{visit.visit_no}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, spot), "note": "Roads are laid. The drain has no cover.", "stage_ROADS": "PASS", "stage_DRAINS": "FAIL", "left_DRAINS": "Cover the drain on road 2."}})
        page = await api.case(no)
        assert {w["code"]: w["state"] for w in page["works"]} == {"ROADS": "PASSED", "DRAINS": "FAILED", "WATER": "WAITING", "LIGHTS": "WAITING"} and page["waitsFor"] == "OFFICE"
        release = next(a for a in page["actions"] if a["code"] == "RELEASE")
        may = release["fields"][0]["value"]
        assert 0 < len(may) < len(held)
        await api.act(no, "RELEASE", expect=400, plots=held)                             # more than the works allow
        await api.act(no, "RELEASE", plots=may)
        await api.act(no, "RELEASE", expect=400, plots=may)
        await api.act(no, "DEED", expect=400, deedNo="Doc 991/2026", deedOn=today().isoformat(), papers=await upload(api, PLANNER))
        await api.act(no, "REPORT_WORKS", CITIZEN, stages=["DRAINS", "WATER", "LIGHTS"])
        visit = (await rows(TplVisit, TplVisit.ref_no == no, TplVisit.state == "PLANNED"))[0]
        await api.post(f"/visits/{visit.visit_no}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, spot), "note": "All works are finished.", "stage_DRAINS": "PASS", "stage_WATER": "PASS", "stage_LIGHTS": "PASS"}})
        await api.act(no, "DEED", deedNo="Doc 991/2026", deedOn=today().isoformat(), papers=await upload(api, PLANNER))
        await api.act(no, "FINAL", COMMISSIONER)
        page = await api.case(no)
        plots = [p for p in page["plots"] if p["kind"] == "PLOT"]
        assert page["state"] == "DONE" and page["documentNo"].startswith("TLF") and not any(p["held"] for p in plots)
        assert all(p["deedNo"] == "Doc 991/2026" for p in page["plots"] if p["kind"] != "PLOT")

        # Property Tax has every plot, with its outline and size; the open spaces wait for their module
        out = (await api.get("/handoffs", PLANNER, search=no))["items"]
        tax = next(h for h in out if h["module"] == "PTX")
        assert tax["state"] == "DONE", tax["result"]
        parks = [h for h in out if h["kind"] == "OPEN_SPACE"]
        assert parks and all(h["state"] == "WAITING" for h in parks)
        await api.post(f"/handoffs/{tax['id']}/again", PLANNER, {}, 400)
        opened = await rows(PtxApplication, PtxApplication.app_type == "NEW_ASSESSMENT", PtxApplication.applicant_name == "K. Venkateshwarlu")
        assert len(opened) == len(plots) == len(await rows(TplPlot, TplPlot.case_no == no, TplPlot.sent_at.is_not(None)))

        # one already approved on the state's portal is only taken in, and goes on from the works
        taken = await api.open("LAYOUT", PLANNER, **{**ask, "name": "Green Homes", "number": "Sy. No. 127", "from": "STATE", "stateNo": "DTCP/2025/884", "stateOn": "2025-11-04"}, papers=await upload(api, PLANNER))
        page = await api.case(taken["caseNo"])
        assert page["state"] == "WORKS" and d(taken["due"]) == 0 and any(p["held"] for p in page["plots"])

        # the surveyor's own drawing, and one that does not fit is refused with the reason
        site = block(W, X, Y, 120, 80)
        piece = lambda no_, kind, x, y, w, t, **more: {"type": "Feature", "properties": {"plot_no": no_, "kind": kind, **more}, "geometry": block(W, X + x, Y + y, w, t)}  # noqa: E731
        shapes = [piece("1", "plot", 0, 0, 60, 30), piece("2", "plot", 60, 0, 60, 30), piece("R1", "road", 0, 30, 120, 12, width_m=12), piece("OS1", "open space", 0, 42, 60, 38), piece("3", "plot", 60, 42, 60, 38)]
        mine = {**ask, "name": "Drawn by hand", "number": None, "plot": site, "how": "FILE", "drawing": {"type": "FeatureCollection", "features": shapes}}
        shown = await api.post("/case-kinds/LAYOUT/preview", CITIZEN, {"values": mine})
        assert not shown.get("problem") and len(shown["marked"]) == 5, shown.get("problem")
        shown = await api.post("/case-kinds/LAYOUT/preview", CITIZEN, {"values": {**mine, "drawing": {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": site}]}}})
        assert shown["problem"]
    run(steps)


def test_split_join_and_old_layouts(run):
    async def steps(api):
        # a vacant plot of the tax roll, cut in two
        ask = {"what": "EQUAL", "number": "GWMC-P-00000023", "parts": 2}
        shown = await api.post("/case-kinds/PLOTS/preview", CITIZEN, {"values": ask})
        assert not shown.get("problem") and len(shown["marked"]) == 2, shown.get("problem")
        no = (await api.open("PLOTS", **ask, papers=await upload(api)))["caseNo"]
        await api.pay_online(no)
        page = await api.case(no)
        approve = next(a for a in page["actions"] if a["code"] == "APPROVE")
        why = {"why": "The lane on site is wider than the map says."} if any(f["key"] == "why" for f in approve["fields"]) else {}
        await api.act(no, "APPROVE", **why)
        cheque = await api.pay(no, mode="CHEQUE", reference="110023", bank="SBI", instrumentDate=today().isoformat())
        page = await api.case(no)
        assert page["state"] == "DONE" and page["documentNo"].startswith("TSP")
        handed = (await rows(TplHandoff, TplHandoff.ref_no == no))
        assert len(handed) == 1 and handed[0].state == "DONE", handed[0].result
        assert len(await rows(PtxApplication, PtxApplication.app_type == "SUBDIVISION")) == 1
        # the cheque comes back: the paper no longer stands, and paying again does not send the plots twice
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        page = await api.case(no)
        assert page["state"] == "CHARGES" and page["documentNo"] is None and page["closedOn"] is None
        await api.pay(no)
        assert (await api.case(no))["state"] == "DONE" and len(await rows(PtxApplication, PtxApplication.app_type == "SUBDIVISION")) == 1
        # a line that misses the plot, and plots that do not touch
        spot = (await api.post("/check", PLANNER, {"number": "GWMC-P-00000034"}))["place"]
        assert spot
        far = await api.post("/case-kinds/PLOTS/preview", CITIZEN, {"values": {"what": "LINE", "number": "GWMC-P-00000034", "line": {"type": "LineString", "coordinates": [[79.5, 17.9], [79.5001, 17.9]]}}})
        assert far["problem"]
        apart = await api.post("/case-kinds/PLOTS/preview", CITIZEN, {"values": {"what": "JOIN", "numbers": "GWMC-P-00000034, GWMC-P-00000023"}})
        assert "ward" in apart["problem"] or "touch" in apart["problem"]
        both = await api.post("/case-kinds/PLOTS/preview", PLANNER, {"values": {"what": "JOIN", "numbers": "Sy. No. 214/A, Sy. No. 214/B"}})
        assert not both.get("problem") and len(both["marked"]) == 1, both.get("problem")

        # LRS: only sales before the date; the charge by size and value, less the rebate that is open
        lrs = {"plot": block(W, X + 500, Y, 20, 10), "areaSqm": 200, "plotNo": "14", "deedNo": "4410", "deedOn": "2015-06-01", "value": "4000"}
        late = await api.post("/case-kinds/LRS/preview", CITIZEN, {"values": {**lrs, "deedOn": "2021-01-01"}})
        assert "before" in late["problem"]
        no = (await api.open("LRS", **lrs, papers=await upload(api)))["caseNo"]
        await api.open("LRS", expect=400, **lrs, papers=await upload(api))                 # the same deed twice
        await api.pay_online(no)
        await api.act(no, "APPROVE", areaSqm=200, value="4000", openSpace=False)
        page = await api.case(no)
        lines = {x["component"]: d(x["amount"]) for x in page["money"]["lines"]}
        # 200 sq m: Rs 400 a sq m, 30% of it for land worth Rs 4,000; 14% of Rs 8,00,000; and the development charge of Rs 40 a sq m, which has no rebate
        assert lines["REGULARISATION"] == 24000 and lines["OPEN_SPACE"] == 112000 and lines["REBATE"] == -34000 and lines["DEVELOPMENT"] == 8000 and d(page["due"]) == 110000
        # the window closes unpaid: the nightly work charges the rebate again, once
        from app.core.module_kit import dumps, loads
        more = loads((await rows(TplCase, TplCase.case_no == no))[0].details_json, {})
        await change(TplCase, TplCase.case_no == no, details_json=dumps({**more, "rebateUntil": (today() - DAY).isoformat()}))
        for _ in range(2):
            await nightly()
            assert await api.due(no) == 144000
        await api.pay_online(no)
        assert (await api.case(no))["documentNo"].startswith("TRG")

        # government land is refused by the check, and a list from the sub-registrar opens its good lines once
        bad = (await api.open("LRS", PLANNER, **{**lrs, "from": "REGISTRAR", "fromNo": "SR-1", "deedNo": "7712", "plot": None, "number": "Sy. No. 88"}, papers=await upload(api, PLANNER)))["caseNo"]
        await api.pay(bad)
        assert any(c["what"] == "Prohibited land" and c["state"] != "ok" for c in (await api.case(bad))["checks"])
        line = {"fromNo": "SR-9", "number": "Sy. No. 312", "areaSqm": 180, "deedNo": "5521", "deedOn": "2016-02-10", "value": 5200, "person": "G. Latha", "mobile": "9000000188"}
        sent = {"source": "REGISTRAR", "rows": [line, {**line, "fromNo": "SR-10", "deedNo": "5522", "deedOn": "2022-01-01"}, {**line, "fromNo": "SR-11", "mobile": "12"}]}
        out = await api.post("/lrs/list", PLANNER, sent)
        assert len(out["opened"]) == 1 and [w["line"] for w in out["wrong"]] == [2, 3]
        assert (await api.post("/lrs/list", PLANNER, sent))["opened"] == []
        await api.post("/lrs/list", CITIZEN, sent, 403)
        await books_agree(api)
    run(steps)
