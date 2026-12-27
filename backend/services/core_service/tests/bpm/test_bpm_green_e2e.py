"""Rainwater, trees, waste, groundwater and green features (SRS BPM-FR-017, 020, 022, 024)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import ACCOUNTS, B, BLOCK, CITIZEN, COMMISSIONER, ENGINEER, HOUSE, PITS, PLANNER, X, act, applied, books_agree, change, d, inspected, notice, paper, rows, signed, today, promised, measured, mortgaged, rain_certified
from app.api.v1.bpm import tell_property_tax
from app.db.bpm_site_models import BpmRain
from app.db.bpm_work_models import BpmLedger
from app.db.ptx_models import PtxProperty

AT = {"lat": 18.0101, "lng": 79.5601}
SMALL = {**HOUSE, "groundCoverSqm": 75, "builtUpSqm": 150, "floors": 2, "heightM": 6}
SPOT = {"spot": {**AT, "accuracyM": 5}}


async def rain_photo(api, no, user=PLANNER):
    r = await api.c.post(f"{B}/rain/{no}/files", headers=await api._head(user), files={"file": ("pit.png", b"\x89PNG\r\n\x1a\n", "image/png")})
    assert r.status_code == 201, r.text
    return r.json()["ref"]


def test_rain_goes_into_the_ground_before_anybody_moves_in(run):
    async def steps(api):
        assert not (await api.post("/preview", CITIZEN, {**HOUSE, "builtUpSqm": 190, "groundCoverSqm": 95}, 200, base=B))["rain"]["needed"]
        a = await api.post("/applications", CITIZEN, {**HOUSE, "projectName": "Keeps its rain"}, base=B)
        no = a["appNo"]
        await signed(api, no)
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        await act(api, no, "COMMENCE", CITIZEN, 409)                                                          # no design yet
        small = {"parts": [{**PITS[0], "deepM": 1}], "firstFlush": True, "engineerLicence": ENGINEER}          # holds 2, needs 3.1
        r = await api.post(f"/applications/{no}/rain", CITIZEN, small, 400, base=B)
        assert "3.1" in r["detail"], r
        await api.post(f"/applications/{no}/rain", CITIZEN, {**small, "parts": PITS, "firstFlush": False}, 400, base=B)
        await api.post(f"/applications/{no}/rain", CITIZEN, {**small, "parts": PITS, "engineerLicence": "TS/ENG/0231"}, 400, base=B)
        assert (await api.post("/rain/preview", CITIZEN, {**small, "parts": PITS}, 200, base=B, roofSqm=120)) == {"holdsM3": 5, "needM3": 3.1, "rechargeM3": 80.8, "ok": True}
        await api.post(f"/applications/{no}/rain", CITIZEN, {**small, "parts": PITS}, base=B)
        await act(api, no, "COMMENCE", CITIZEN)
        await act(api, no, "STAGE", measuredSqm=120)
        await act(api, no, "STAGE", measuredSqm=330)
        await notice(api, no, [(f, f"Floor {f}", "HOUSE", 110) for f in range(3)], height=9)
        await measured(api, no, HOUSE, 330)
        await act(api, no, "OC", expect=409)                                                                  # the pit was not looked at
        look = {"parts": [{**PITS[0], "deepM": 1}], "firstFlush": True, "works": True}
        assert (await api.post(f"/applications/{no}/rain/inspect", PLANNER, look, base=B))["site"]["rain"]["state"] == "FIX"
        await api.post(f"/applications/{no}/rain/inspect", CITIZEN, look, 403, base=B)
        await api.post(f"/applications/{no}/rain/ready", CITIZEN, {}, base=B)
        good = await api.post(f"/applications/{no}/rain/inspect", PLANNER, {**look, "parts": PITS}, base=B)
        r = good["site"]["rain"]
        assert r["state"] == "CERTIFIED" and r["certificateNo"] and r["seal"]
        seen = await api.get(f"/verify/{r['verifyCode']}", CITIZEN, base=B)
        assert seen["rain"]["valid"] and seen["rain"]["holdsM3"] == 5 and "ownerName" not in seen["rain"]
        assert (await act(api, no, "OC"))["ocNo"]
    run(steps)


def test_a_standing_building_and_the_look_before_the_monsoon(run):
    async def steps(api):
        taken = {r.upin for r in await rows(BpmRain)}
        prop = next(p for p in await rows(PtxProperty, PtxProperty.status == "ACTIVE", PtxProperty.upin.like("GWMC-P-%")) if p.upin not in taken)
        body = {"parts": PITS, "firstFlush": True, "engineerLicence": ENGINEER, "upin": prop.upin, "ownerName": "K. Vasudha", "address": "Postal Colony, Hanamkonda", "roofSqm": 150, **AT}
        await api.post("/rain", CITIZEN, {**body, "upin": "GWMC-P-99999999"}, 400, base=B)
        r = await api.post("/rain", CITIZEN, body, 201, base=B)
        no = r["rainNo"]
        assert r["state"] == "ASKED" and r["daysLeft"] in (6, 7)
        await api.post("/rain", CITIZEN, body, 409, base=B)
        assert (await api.get("/visits", PLANNER, base=B, kind="RAIN", search=no))["total"] == 1
        look = {"parts": PITS, "firstFlush": True, "works": True, "photos": [await rain_photo(api, no)]}
        await api.post(f"/rain/{no}/inspect", PLANNER, look, 400, base=B)                                    # where?
        away = {"spot": {"lat": AT["lat"] + 0.01, "lng": AT["lng"], "accuracyM": 5}}
        await api.post(f"/rain/{no}/inspect", PLANNER, {**look, **away}, 400, base=B)                        # certified only where it stands
        done = await api.post(f"/rain/{no}/inspect", PLANNER, {**look, **SPOT}, base=B)
        assert done["state"] == "CERTIFIED" and not done["can"]["season"]                                   # just looked at
        row = (await rows(BpmRain, BpmRain.rain_no == no))[0]
        assert row.tax_told == "CERTIFIED" or row.tax_note, (row.tax_told, row.tax_note)                     # Property Tax heard of it
        assert (await api.get("/rain", CITIZEN, base=B, search=no))["total"] == 1

        await api.post(f"/rain/{no}/season", PLANNER, {"works": True}, 409, base=B)
        await change(BpmRain, BpmRain.rain_no == no, season_on=datetime.date(2025, 1, 1))
        assert no in [x["rainNo"] for x in (await api.get("/rain", PLANNER, base=B, state="CHECK", limit=100))["items"]]
        await api.post(f"/rain/{no}/season", PLANNER, {"works": False}, 400, base=B)
        bad = await api.post(f"/rain/{no}/season", PLANNER, {"works": False, "remark": "Full of silt"}, base=B)
        assert bad["state"] == "STOPPED" and not (await api.get(f"/verify/{done['verifyCode']}", CITIZEN, base=B))["rain"]["valid"]
        told = (await rows(BpmRain, BpmRain.rain_no == no))[0].tax_told
        assert told != "CERTIFIED"
        await api.post(f"/rain/{no}/ready", CITIZEN, {}, base=B)
        look["photos"] = [await rain_photo(api, no)]
        assert (await api.post(f"/rain/{no}/inspect", PLANNER, {**look, **SPOT}, base=B))["state"] == "CERTIFIED"
        async with AsyncSessionLocal() as db:
            again = await tell_property_tax(db, "GWMC")
            assert await tell_property_tax(db, "GWMC") == 0, again                                         # each is told once
    run(steps)


def test_trees_come_back_and_so_does_the_deposit(run):
    async def steps(api):
        a = await applied(api, BLOCK, projectName="Under the neems")
        no = a["appNo"]
        trees = [{"species": "Neem", "girthCm": 90, "what": "FELL"}, {"species": "Neem", "girthCm": 60, "what": "FELL"}, {"species": "Peepal", "girthCm": 200, "what": "KEEP"}, {"species": "Teak", "girthCm": 40, "what": "SHIFT"}]
        await api.post(f"/applications/{no}/trees", CITIZEN, {"trees": trees}, 400, base=B)                   # why?
        await api.post(f"/applications/{no}/trees", CITIZEN, {"trees": trees, "reason": "They stand on the ramp"}, 400, base=B)
        ask = {"trees": trees, "reason": "They stand on the ramp", "photos": [await paper(api, no)]}
        got = await api.post(f"/applications/{no}/trees", CITIZEN, ask, 201, base=B)
        t = got["site"]["trees"][-1]
        assert t["state"] == "ASKED" and t["toPlant"] == 7 and d(t["deposit"]) == 12500
        await inspected(api, no)
        assert (await act(api, no, "APPROVE"))["permitNo"]                                                   # the permit does not wait for the trees, the works do
        await mortgaged(api, no, 450)
        r = await act(api, no, "COMMENCE", CITIZEN, 409, licenceNo=ENGINEER)
        assert "trees" in r["detail"], r
        await api.post(f"/applications/{no}/trees/decide", CITIZEN, {"ok": True}, 403, base=B)
        got = await api.post(f"/applications/{no}/trees/decide", PLANNER, {"ok": True, "keep": [1], "remark": "One neem can stay"}, base=B)
        t = got["site"]["trees"][-1]
        assert t["state"] == "DEPOSIT" and t["toPlant"] == 4 and d(t["deposit"]) == 7500 and t["leaveNo"] is None
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        got = await api.get(f"/applications/{no}", CITIZEN, base=B)
        assert got["site"]["trees"][-1]["leaveNo"] and 7500 in [d(r["amount"]) for r in got["money"]["receipts"]]
        await books_agree(api)
        await api.post(f"/applications/{no}/trees/check", PLANNER, {"alive": 4}, 409, base=B)
        plant = {"count": 3, "species": "Neem and pongamia", "where": "Along the back wall", "photos": [await paper(api, no)]}
        await api.post(f"/applications/{no}/trees/planted", CITIZEN, plant, 400, base=B)
        await api.post(f"/applications/{no}/trees/planted", CITIZEN, {**plant, "count": 4}, base=B)
        got = await api.post(f"/applications/{no}/trees/check", PLANNER, {"alive": 3}, base=B)
        assert got["site"]["trees"][-1]["state"] == "CLOSED"
        ask = next(r for r in (await api.get("/money/refunds", COMMISSIONER, base=B, search=no))["items"])
        assert d(ask["amount"]) == 5625                                                                    # three of four live: 3/4 of 7,500
        await api.post(f"/money/refunds/{ask['refundNo']}/decide", COMMISSIONER, {"approve": True, "note": "Agreed"}, base=B)
        await books_agree(api)
        assert (await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER))["status"] == "CONSTRUCTION"
        await api.get("/trees", CITIZEN, 403, base=B)
        assert (await api.get("/trees", PLANNER, base=B, state="CLOSED", search=no))["total"] == 1
    run(steps)


def test_groundwater_is_given_on_the_rainwater_design(run):
    async def steps(api):
        a = await api.post("/applications", CITIZEN, {**BLOCK, "groundWaterM3": 25, "projectName": "A deep borewell"}, base=B)
        no = a["appNo"]
        await signed(api, no)
        a = await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        a = await api.get(f"/applications/{no}", PLANNER, base=B)
        ask = next(n["id"] for n in a["nocs"] if n["code"] == "GROUNDWATER")
        early = await api.post(f"/nocs/{ask}", PLANNER, {"answer": "RECEIVED", "ref": "GW/2026/17"}, 409, base=B)
        assert "rainwater design" in early["detail"], early
        await promised(api, await api.get(f"/applications/{no}", CITIZEN, base=B))
        done = await api.post(f"/nocs/{ask}", PLANNER, {"answer": "RECEIVED", "ref": "GW/2026/17"}, 200, base=B)
        assert next(n for n in done["nocs"] if n["code"] == "GROUNDWATER")["ref"] == "GW/2026/17"
        # A small house needs no design by its size, but it does once it draws that much.
        assert not (await api.post("/preview", CITIZEN, SMALL, 200, base=B))["rain"]["needed"]
        assert (await api.post("/preview", CITIZEN, {**SMALL, "groundWaterM3": 25}, 200, base=B))["rain"]["needed"]
    run(steps)


def test_green_for_less_and_waste_with_an_address(run):
    async def steps(api):
        green = {"way": "REBATE", "features": ["SOLAR", "EV"]}
        await api.post("/preview", CITIZEN, {**BLOCK, "green": {"way": "REBATE", "features": ["WINDMILL"]}}, 400, base=B)
        plain = await api.post("/preview", CITIZEN, BLOCK, 200, base=B)
        less = await api.post("/preview", CITIZEN, {**BLOCK, "green": green}, 200, base=B)
        permit = lambda p: next(f["amount"] for f in p["feeLines"] if f["code"] == "PERMIT")  # noqa: E731
        cut = permit(plain) - permit(less)
        assert cut == permit(plain) * 0.10, (permit(plain), permit(less))
        wet = await api.post("/preview", CITIZEN, {**BLOCK, "groundWaterM3": 25}, 200, base=B)
        assert "GROUNDWATER" in [n["code"] for n in wet["nocs"]] and "GROUNDWATER" not in [n["code"] for n in plain["nocs"]]

        a = await api.post("/applications", CITIZEN, {**BLOCK, "green": green, "projectName": "Sun on the roof"}, base=B)
        no = a["appNo"]
        await signed(api, no)
        assert a["site"]["waste"]["expectedT"] == 225 and a["can"]["waste"]
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        await inspected(api, no)
        r = await act(api, no, "APPROVE", expect=409)
        assert "waste" in r["detail"].lower() or "rain" in r["detail"].lower(), r
        await promised(api, await api.get(f"/applications/{no}", CITIZEN, base=B))
        a = await act(api, no, "APPROVE")
        assert a["site"]["waste"]["sent"]
        await mortgaged(api, no, 450)
        await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER)
        await act(api, no, "STAGE", measuredSqm=900)
        await act(api, no, "STAGE", measuredSqm=4500)
        await rain_certified(api, no)
        await notice(api, no, [(f, f"{f}01", "APARTMENT", 900) for f in range(5)])
        codes = [c["code"] for c in (await api.get(f"/applications/{no}", PLANNER, base=B))["completions"][-1]["checks"]]
        assert any("SOLAR" in c for c in codes), codes
        solar = next(c for c in codes if "SOLAR" in c)
        got = await measured(api, no, BLOCK, 4500, checks={**{c: True for c in codes}, solar: False})
        assert got["can"]["dropGreen"]
        got = await api.post(f"/applications/{no}/green/drop", PLANNER, {"features": ["SOLAR"], "remark": "No panels were put up"}, base=B)
        assert got["penaltyDue"] == 0 or d(got["site"]["green"]["owed"]) > 0
        assert d(got["site"]["green"]["owed"]) == d(str(permit(plain) * 0.05))
        await act(api, no, "OC", expect=409)
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        await measured(api, no, BLOCK, 4500, checks={c: True for c in codes if c != solar})
        assert (await act(api, no, "OC"))["ocNo"]
        assert sum(x.amount for x in await rows(BpmLedger, BpmLedger.ref_no == no)) == 0
        await books_agree(api)
    run(steps)
