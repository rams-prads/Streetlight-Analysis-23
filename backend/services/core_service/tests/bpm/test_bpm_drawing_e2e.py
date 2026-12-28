"""Before and beside an application (SRS BPM-FR-002, 005, 021): a plot found by its number, a drawing that is measured and checked, and protected areas on the plot."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, CITIZEN, HOUSE, INSPECTOR, PLANNER, act, applied, at_site, change, on, rows, utcnow
from test_bpm_planning_e2e import W, X, Y, block, draw, survey

from app.api.v1.bpm.site import SITE_SETTINGS
from app.core.dxf import Shape, write
from app.core.plan_drawing import sample
from app.db.bpm_drawing_models import BpmDrawing
from app.db.bpm_models import BpmSetting
from app.db.bpm_work_models import BpmNocRequest
from app.db.ptx_models import PtxProperty
from app.db.tpl_land_models import TplTdr
from app.db.tpl_models import TplCase

LAYERS = SITE_SETTINGS["drawing"]["layers"]


async def send(api, shapes, user=CITIZEN, expect=201, unit="M", say=None, data=None):
    r = await api.c.post(f"{B}/drawings", headers=await api._head(user), files={"file": ("plan.dxf", data if data is not None else write(shapes, unit).encode(), "application/octet-stream")}, data={"unit": say} if say else {})
    assert r.status_code == expect, r.text
    return r.json()


def house(**layers):
    """The sample house, with some layers drawn differently."""
    return [s for s in sample(LAYERS) if s.layer not in layers] + [Shape(k, *v) for k, v in layers.items() if v]


def test_a_drawing_counts_and_not_what_was_typed(run):
    async def steps(api):
        layers = (await api.get("/setup", CITIZEN, base=B))["drawing"]["layers"]
        assert {x["code"] for x in layers if x.get("need")} == {"PLOT", "ROAD", "BUILDING", "FLOOR", "HEIGHT"}
        got = await api.c.get(f"{B}/drawings/sample", headers=await api._head(CITIZEN))
        assert got.status_code == 200 and "FLOOR_1_TO_2" in got.text
        d = await send(api, None, data=got.content)
        assert d["measured"]["builtUpSqm"] == 351 and d["plan"]["shapes"] and d["appNo"] is None

        # what was typed does not matter once there is a drawing
        typed = {**HOUSE, "drawingId": d["id"], "heightM": 30, "builtUpSqm": 9000, "plotSqm": 9000}
        seen = await api.post("/preview", CITIZEN, typed, 200, base=B)
        assert seen["scrutinyOk"] and seen["route"] == "INSTANT" and {"DRAWN-STAIR", "DRAWN-EXIT", "DRAWN-RAIN"} <= {r["code"] for r in seen["scrutiny"]}
        # nobody else can see it or use it
        await api.get(f"/drawings/{d['id']}", PLANNER, 404, base=B)
        await api.post("/preview", PLANNER, typed, 400, base=B)
        a = await api.post("/applications", CITIZEN, typed, base=B)
        assert (a["heightM"], a["builtUpSqm"], a["plotSqm"], a["floors"], a["setbackRearM"]) == (9, 351, 216, 3, 2) and any(e["action"] == "DRAWING_READ" for e in a["events"])
        full = await api.get(f"/applications/{a['appNo']}", CITIZEN, base=B)
        assert len(full["drawings"]) == 1 and all(r["ok"] for r in full["drawings"][0]["report"]) and full["drawings"][0]["measured"]["stairs"] == [1.2]
        # it is with the application now: the office opens it, another application cannot take it
        assert (await api.get(f"/drawings/{d['id']}", PLANNER, base=B))["plan"]["shapes"]
        f = await api.c.get(f"{B}/drawings/{d['id']}/file", headers=await api._head(PLANNER))
        assert f.status_code == 200 and f.content == got.content
        await api.post("/preview", CITIZEN, typed, 400, base=B)

        # one rule broken, on the drawing alone: the report says which, and it cannot be sent
        narrow = await send(api, house(STAIR=([(21, 12), (21.7, 12)], False)))
        bad = await api.post("/preview", CITIZEN, {**HOUSE, "drawingId": narrow["id"]}, 200, base=B)
        assert [r["code"] for r in bad["scrutiny"] if not r["ok"]] == ["DRAWN-STAIR"] and not bad["scrutinyOk"]
        no = await api.post("/applications", CITIZEN, {**HOUSE, "drawingId": narrow["id"]}, 422, base=B)
        assert "Staircases" in no["detail"]
        assert "DWG" in (await send(api, None, data=b"AC1027....", expect=400))["detail"]
        assert "HEIGHT" in (await send(api, house(HEIGHT=None), expect=400))["detail"]
        assert "unit" in (await send(api, sample(LAYERS), unit=None, expect=400))["detail"]
        assert (await send(api, sample(LAYERS), unit=None, say="M"))["measured"]["plotSqm"] == 216
        # a drawing tried out and left is cleared away when the next one comes
        await change(BpmDrawing, BpmDrawing.id == narrow["id"], added_at=utcnow() - datetime.timedelta(days=2))
        await send(api, sample(LAYERS))
        assert not await rows(BpmDrawing, BpmDrawing.id == narrow["id"])

        # a revised plan by drawing
        await api.post(f"/applications/{a['appNo']}/sign", CITIZEN, {"code": (await api.post(f"/applications/{a['appNo']}/sign/code", CITIZEN, {}, base=B))["devCode"]}, base=B)
        if (await api.get(f"/applications/{a['appNo']}", CITIZEN, base=B))["can"]["rain"]:
            await api.post(f"/applications/{a['appNo']}/rain", CITIZEN, {"parts": [{"kind": "PIT", "count": 1, "acrossM": 2, "wideM": 2, "deepM": 2.5}], "firstFlush": True, "engineerLicence": "TS/ENG/0412"}, base=B)
        assert (await api.post(f"/applications/{a['appNo']}/pay", CITIZEN, {}, base=B))["status"] == "APPROVED"
        small = [Shape(s.layer, s.points, s.closed) for s in sample(LAYERS) if s.layer != "FLOOR_1_TO_2"] + [Shape("FLOOR_1", [(32, 3), (41, 3), (41, 16), (32, 16)], True)]
        two = await send(api, small)
        plan = {k: HOUSE[k] for k in ("heightM", "floors", "builtUpSqm", "groundCoverSqm", "setbackFrontM", "setbackRearM", "setbackSideM", "parkingSlots")}
        asked = {"kind": "REVISE", "reason": "One floor less than before", "plan": {**plan, "drawingId": two["id"]}}
        p = await api.post(f"/applications/{a['appNo']}/changes/preview", CITIZEN, asked, 200, base=B)
        assert p["wants"]["builtUpSqm"] == 234 and p["wants"]["floors"] == 2 and p["ok"]
        await api.post(f"/applications/{a['appNo']}/changes", CITIZEN, asked, base=B)
        assert [x["measured"]["floors"] for x in (await api.get(f"/applications/{a['appNo']}", CITIZEN, base=B))["drawings"]] == [2, 3]
    run(steps)


def test_a_plot_by_its_number_and_what_protects_it(run):
    async def steps(api):
        first, second = (await rows(PtxProperty, PtxProperty.upin.in_(["GWMC-P-00000010", "GWMC-P-00000011"])))[:2]
        here, wet = await survey(first, X), await survey(second, X + 300)
        await draw("LANDUSE", "homes", block(W, X - 100, Y - 100, 900, 300), kind="RESIDENTIAL")
        from app.db.tpl_seed import off
        await draw("ROAD", "Test Road", {"type": "LineString", "coordinates": [off(W, X - 100, Y - 6), off(W, X + 800, Y - 6)]}, width_m=9.0)

        # by number and by a click: the same plot, with what may stand there and about what it costs
        got = await api.get("/place", CITIZEN, base=B, number=first.upin.lower())
        assert got["known"] and got["plan"]["place"]["upin"] == first.upin and got["plan"]["zone"]["code"] == "R" and got["plan"]["limits"]["maxHeightM"] == 10
        clicked = await api.get("/place", CITIZEN, base=B, **here)
        assert clicked["largest"] == got["largest"] and got["largest"]["use"] == "HOUSE" and got["largest"]["floors"] == 3 and got["largest"]["fee"] == sum(x["amount"] for x in got["largest"]["feeLines"]) > 0
        # what it offers passes the plan check as it stands, and costs what it says, with more to pay outside an approved layout
        big, land = got["largest"], got["plan"]["place"]
        form = {"projectName": "Largest", "address": "Test Road", "lat": land["latitude"], "lng": land["longitude"], "zone": "R", "buildingUse": big["use"], "plotSqm": big["plotSqm"], "roadWidthM": got["plan"]["road"]["widthM"], "heightM": big["heightM"],
                "floors": big["floors"], "groundCoverSqm": big["groundCoverSqm"], "builtUpSqm": big["builtUpSqm"], "setbackFrontM": big["front"], "setbackRearM": big["back"], "setbackSideM": big["side"], "parkingSlots": big["parking"], "applicantName": "Preview"}
        tried = [await api.post("/preview", CITIZEN, {**form, "approvedLayout": inside}, base=B) for inside in (True, False)]
        assert all(t["scrutinyOk"] for t in tried) and [t["fee"] for t in tried] == [big["fee"], big["fee"] + big["outsideLayout"]] and big["outsideLayout"] > 0
        assert got["largest"]["groundCoverSqm"] == round(196 * 0.75) or abs(got["largest"]["groundCoverSqm"] - got["plan"]["place"]["areaSqm"] * 0.75) < 1
        await api.get("/place", CITIZEN, 404, base=B, number="NO-SUCH-1")
        await api.get("/place", CITIZEN, 400, base=B)
        # their own development rights, and nobody else's
        held = [t for t in await rows(TplTdr, TplTdr.state == "ACTIVE") if t.username == CITIZEN and t.left_sqm > 0]
        assert [r["tdrNo"] for r in got["rights"]] == [t.tdr_no for t in sorted(held, key=lambda t: (t.issued_on, t.tdr_no))]
        assert (await api.get("/place", INSPECTOR, base=B, number=first.upin))["rights"] == []

        # a surveyed pipeline along the edge: the building has to fit on the rest, and its operator is asked
        mid = block(W, X + 300, Y - 8, 14, 4)
        await api.post("/areas", PLANNER, {"kind": "PIPELINE", "name": "Gas main", "surveyed": True, "geometry": mid})
        share = next(z for z in (await api.get("/place", CITIZEN, base=B, **wet))["plan"]["areas"] if z["name"] == "Gas main")["share"]
        assert 0 < share < 0.95
        seen = await api.post("/preview", CITIZEN, {**HOUSE, **wet, "plotSqm": 196, "groundCoverSqm": round(196 * (1 - share)) + 5}, 200, base=B)
        assert [r["en"] for r in seen["scrutiny"] if not r["ok"]] == ["Room for the building outside the limit of Gas main"] and "PIPELINE" in [n["code"] for n in seen["nocs"]]
        fits = await applied(api, {**HOUSE, **wet, "plotSqm": 196, "groundCoverSqm": 100, "builtUpSqm": 190, "projectName": "Beside the main"})
        assert fits["route"] == "SINGLE_WINDOW"
        r = (await rows(BpmNocRequest, BpmNocRequest.app_no == fits["appNo"]))[0]
        assert (r.code, r.authority) == ("PIPELINE", "The pipeline's operator") and (r.due_at - r.asked_at).days == 30

        # the visit finds something in the strip that has to stay free: Town Planning gets it as an encroachment, once
        no = fits["appNo"]
        await act(api, no, "SCHEDULE", inspectionAt=on(2))
        codes = [c["code"] for c in (await api.get("/setup", PLANNER, base=B))["checklist"]]
        full = await api.get(f"/applications/{no}", INSPECTOR, base=B)
        assert full["keepFree"]
        done = await act(api, no, "INSPECT", INSPECTOR, checklist={c: c != "ENCROACH" for c in codes}, site={"boundaryOk": True, "roadWidthM": 9, "structures": "A tin shed", "inLimit": True}, encroachOn="LAND", remark="Shed over the pipe",
                         **await at_site(api, full, INSPECTOR))
        assert any("Not in order" in w for w in done["waits"])
        cases = await rows(TplCase, TplCase.source_no == no)
        assert [(c.kind, c.source) for c in cases] == [("ENCROACH", "BPM")] and any(e["action"] == "SENT_TO_PLANNING" and cases[0].case_no in e["remark"] for e in done["events"])
        case = await api.get(f"/cases/{cases[0].case_no}", PLANNER)
        assert "Gas main" in str(case) and "Shed over the pipe" in str(case)

        # a city that set its own days before these were added keeps them, and gets the new departments
        own = (await rows(BpmSetting, BpmSetting.key == "nocRules"))[0]
        import json
        await change(BpmSetting, BpmSetting.key == "nocRules", value_json=json.dumps({"default": {"days": 9, "deemed": False, "authority": "The department"}, "remindEveryDays": 7, "FIRE": json.loads(own.value_json)["FIRE"]}))
        rules = (await api.get("/setup", PLANNER, base=B))["nocRules"]
        assert rules["default"]["days"] == 9 and rules["NMA"]["authority"] == "National Monuments Authority"
    run(steps)
