"""Building Permissions from the plan check to the occupancy certificate: each route, the rules that stop a plan, stages, penalty and deemed approval."""
import datetime

from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, BLOCK, CITIZEN, COMMISSIONER, HOUSE, PLANNER, change, measured, mortgaged, notice
from app.db.bpm_models import BpmApplication


def test_a_house_is_approved_at_once(run):
    async def steps(api):
        async def post(path, user, body=None, expect=200):
            return await api.post(path, user, body or {}, expect, base=B)
        setup = await api.get("/setup", CITIZEN, base=B)
        assert not setup["staff"] and {z["code"] for z in setup["zones"]} == set("RCMIPG")
        seen = await post("/preview", CITIZEN, HOUSE)
        assert seen["route"] == "INSTANT" and seen["scrutinyOk"] and seen["nocs"] == [] and seen["fee"] == sum(x["amount"] for x in seen["feeLines"])
        await post("/applications", CITIZEN, {**HOUSE, "selfCertified": False}, 422)
        for wrong, code in (({"zone": "G"}, "ZONE"), ({"roadWidthM": 5}, "HEIGHT"), ({"groundCoverSqm": 190}, "COVERAGE"), ({"setbackFrontM": 1}, "FRONT"), ({"setbackSideM": 1}, "SIDE")):
            bad = await post("/preview", CITIZEN, {**HOUSE, **wrong})
            assert [r["code"] for r in bad["scrutiny"] if not r["ok"]] == [code], wrong
            await post("/applications", CITIZEN, {**HOUSE, **wrong}, 422)
        await post("/applications", CITIZEN, {**HOUSE, "groundCoverSqm": 400}, 422)
        a = await post("/applications", CITIZEN, HOUSE)
        await post(f"/applications/{a['appNo']}/pay", CITIZEN, expect=409)                  # not signed yet
        await promised(api, await signed(api, a["appNo"]))
        no = a["appNo"]
        assert a["status"] == "FEE_DUE" and a["fee"] == seen["fee"]
        paid = await post(f"/applications/{no}/pay", CITIZEN)
        assert paid["status"] == "APPROVED" and paid["permitNo"] and (await api.get(f"/verify/{paid['verifyCode']}", CITIZEN, base=B))
        await post(f"/applications/{no}/pay", CITIZEN, expect=409)
        checked = await post(f"/applications/{no}/actions", PLANNER, {"action": "POSTCHECK"})
        assert checked["postCheckedAt"]
        # what the office entered is not a citizen's to open
        desk = await post("/applications", PLANNER, {**HOUSE, "projectName": "Somebody else's house"})
        await api.get(f"/applications/{desk['appNo']}", CITIZEN, 404, base=B)
        mine = await api.get("/applications", CITIZEN, base=B, search="Test house", limit=5)
        assert mine["total"] == 1
        tiny = await post("/preview", CITIZEN, {**HOUSE, "plotSqm": 60, "groundCoverSqm": 44, "builtUpSqm": 88, "heightM": 6.5, "floors": 2, "setbackFrontM": 1.5, "setbackRearM": 1, "setbackSideM": 1})
        assert tiny["route"] == "EXEMPT" and tiny["fee"] == 1
    run(steps)


def test_apartments_to_the_occupancy_certificate(run):
    async def steps(api):
        async def act(no, action, user=PLANNER, expect=200, **more):
            return await api.post(f"/applications/{no}/actions", user, {"action": action, **more}, expect, base=B)
        a = await api.post("/applications", CITIZEN, {**BLOCK, "nearWaterBody": True}, base=B)
        no = a["appNo"]
        assert a["route"] == "SINGLE_WINDOW" and [n["code"] for n in a["nocs"]] == ["IRRIGATION"]
        await promised(api, await signed(api, no))
        assert (await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B))["status"] == "SCRUTINY"
        await act(no, "SCHEDULE", CITIZEN, 403, inspectionAt="2026-12-28T11:00:00")
        await act(no, "APPROVE", expect=409)
        await act(no, "SCHEDULE", inspectionAt="2026-12-28T11:00:00")
        codes = [c["code"] for c in (await api.get("/setup", PLANNER, base=B))["checklist"]]
        await act(no, "INSPECT", checklist={c: c != "EC" for c in codes})
        await act(no, "APPROVE", expect=409)                                   # one paper is missing
        await act(no, "INSPECT", checklist={c: True for c in codes})
        await act(no, "APPROVE", expect=409)                                   # the NOC is not in
        await act(no, "NOC", nocCode="IRRIGATION", nocRef="IRR/77/2026")
        assert (await act(no, "APPROVE"))["status"] == "APPROVED"
        await act(no, "COMMENCE", CITIZEN, 409)                                # nothing is mortgaged to the city yet
        assert (await mortgaged(api, no, 450))["mortgage"]["state"] == "REGISTERED"
        await act(no, "COMMENCE", CITIZEN, 400)                                # nobody licensed signs for the works
        await act(no, "COMMENCE", CITIZEN, licenceNo=ENGINEER)
        await act(no, "STAGE", measuredSqm=910)
        await act(no, "OC", expect=409)
        over = await act(no, "STAGE", measuredSqm=4900)                        # 9% over, 5% is let pass: 175 sq m
        assert over["penalty"] == 175000
        await act(no, "OC", expect=409)
        await notice(api, no, [(f, f"{f}0{i}", "APARTMENT", 490) for f in range(5) for i in (1, 2)])
        ready = await measured(api, no, BLOCK, 4900)                           # the extra area was charged at roof level, not a second time
        assert ready["penalty"] == 175000 and ready["completions"][-1]["state"] == "READY", ready["completions"]
        await act(no, "OC", expect=409)                                        # the charge is not paid
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        await rain_certified(api, no)
        done = await act(no, "OC")
        assert done["status"] == "OC_ISSUED" and done["ocNo"]
        assert (await api.get("/dashboard", COMMISSIONER, base=B))

        late = (await api.post("/applications", CITIZEN, {**BLOCK, "projectName": "Nobody looked"}, base=B))["appNo"]
        await signed(api, late)
        await api.post(f"/applications/{late}/pay", CITIZEN, {}, base=B)
        await change(BpmApplication, BpmApplication.app_no == late, fee_paid_at=datetime.datetime.utcnow() - datetime.timedelta(days=22))
        from app.api.v1.bpm import grant_deemed
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            assert await grant_deemed(db, "GWMC") >= 1
        got = await api.get(f"/applications/{late}", CITIZEN, base=B)
        assert got["deemed"] and got["status"] == "APPROVED"
        assert (await act(late, "REVOKE", remark="The sale deed was false"))["status"] == "REVOKED"
    run(steps)
