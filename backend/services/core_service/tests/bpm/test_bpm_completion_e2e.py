"""From a finished building to its certificate, whole (SRS BPM-FR-015) or in parts (BPM-FR-016), with the mortgage released and the units in Property Tax."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, BLOCK, CITIZEN, PLANNER, REVENUE, X, act, built, d, measured, notice, paper, rows
from app.db.bpm_models import BpmApplication
from app.db.ptx_parcel_models import PtxOccupancyIntake
from app.db.tpl_models import TplCase
from app.db.tpl_seed import off


def flats(floors, each=450):
    return [(f, f"{f}0{i}", "APARTMENT", each) for f in floors for i in (1, 2)]


def test_a_finished_part_first(run):
    async def steps(api):
        a = await built(api, BLOCK)
        no = a["appNo"]
        assert a["can"]["complete"] == ["FULL", "PART"] or set(a["can"]["complete"]) == {"FULL", "PART"}
        await notice(api, no, flats([0, 1]), kind="PART", expect=400)                                      # which part?
        await notice(api, no, flats([0, 1]) + flats([1]), kind="PART", partName="Floors 0 and 1", expect=400)   # a flat twice
        await notice(api, no, flats([0, 1]), kind="PART", partName="Floors 0 and 1")
        await notice(api, no, flats([2]), kind="PART", partName="Floor 2", expect=409)                       # one at a time
        await act(api, no, "OC", expect=409)
        await measured(api, no, BLOCK, 1800, 400)                                                            # what keeps people safe?
        await measured(api, no, BLOCK, 1800, conditions="The lift shaft and the terrace stay closed", checks={"PARKING": False})
        await act(api, no, "OC", expect=409)
        await measured(api, no, BLOCK, 1800, conditions="The lift shaft and the terrace stay closed")
        part = await act(api, no, "OC")
        assert part["status"] == "CONSTRUCTION" and not part["ocNo"] and part["mortgage"]["state"] == "REGISTERED"   # the works go on, the mortgage stays
        first = part["completions"][0]
        seen = await api.get(f"/verify/{first['verifyCode']}", CITIZEN, base=B)
        assert seen["certificate"]["partName"] == "Floors 0 and 1" and seen["certificate"]["conditions"]
        assert len((await api.get(f"/applications/{no}/completion", CITIZEN, base=B))["alreadyCertified"]) == 4

        # Property Tax opens the first part with its floors, then adds the rest to the same property
        one = (await rows(PtxOccupancyIntake, PtxOccupancyIntake.oc_no == first["certificateNo"]))[0]
        ward = one.ward_id or (await api.get("/me", REVENUE, base=X))["wards"][0]["wardId"]

        async def opened(intake, expect=(200, 201)):
            got = (await api.get("/occupancy-certificates", REVENUE, base=X, search=intake.oc_no))["items"][0]
            return got if got["status"] == "OPENED" else await api.post(f"/occupancy-certificates/{intake.id}/open", REVENUE, {"wardId": ward}, expect, base=X)
        case = await api.get(f"/cases/{(await opened(one))['applicationNo']}", REVENUE, base=X)
        floors = {f["floorNo"]: f["builtupSqft"] for f in case["details"]["floors"]} if "details" in case else {f["floorNo"]: f["builtupSqft"] for f in case["floors"]}
        assert set(floors) == {0, 1} and abs(floors[0] - 900 * 10.7639) < 2

        await notice(api, no, flats([1, 2]), expect=400)                                                     # floor 1 has its certificate
        await notice(api, no, flats([2, 3, 4]))
        await measured(api, no, BLOCK, 2700)
        whole = await act(api, no, "OC")
        assert whole["status"] == "OC_ISSUED" and whole["mortgage"]["state"] == "RELEASED" and whole["mortgage"]["releaseNo"]
        two = (await rows(PtxOccupancyIntake, PtxOccupancyIntake.oc_no == whole["ocNo"]))[0]
        assert two.status != "OPENED"
        await opened(two, 400)                                                                               # the first part has no number yet
    run(steps)


def test_what_was_built_against_what_was_allowed(run):
    async def steps(api):
        lng, lat = off(35, 2500, 2500)
        no = (await built(api, BLOCK, projectName="A little more", lat=lat, lng=lng))["appNo"]
        # paper by paper: an as-built drawing is a file, sent for this very application
        other = await paper(api, (await built(api, BLOCK, projectName="Somebody else's"))["appNo"])
        papers = [{"code": "DRAWINGS", "by": "Ar. S. Kavitha", "ref": "AB/1", "file": other}, {"code": "STRUCTURE", "by": "Er. M", "ref": "S1"}, {"code": "LIFT", "by": "Li", "ref": "L1"}, {"code": "POWER", "by": "Er. M", "ref": "P1"}]
        body = {"kind": "FULL", "heightM": 17, "units": [{"floorNo": 0, "name": "All", "use": "APARTMENT", "areaSqm": 4500}]}
        await api.post(f"/applications/{no}/completion", CITIZEN, {**body, "papers": papers}, 400, base=B)
        await api.post(f"/applications/{no}/completion", CITIZEN, {**body, "papers": papers[1:]}, 400, base=B)
        await notice(api, no, flats(range(5)))
        # 8% more floor area and one side 7% short: charged. 5% is let pass
        over = await measured(api, no, BLOCK, 4860, sideM=4.65)
        row = {r["code"]: r for r in over["completions"][-1]["deviations"]}
        assert row["AREA"]["state"] == "CHARGE" and row["AREA"]["charge"] == 135000 and row["SIDE"]["charge"] == 10000 and row["HEIGHT"]["state"] == "OK"
        assert d(over["penalty"]) == 145000 and over["can"]["pay"]
        again = await measured(api, no, BLOCK, 4860, sideM=4.65)                                             # looked at twice, charged once
        assert d(again["penalty"]) == 145000
        await act(api, no, "OC", expect=409)
        # a second look finds a floor too many: no charge can put that right, so Town Planning takes it
        beyond = await measured(api, no, BLOCK, 5400, heightM=20)
        last = beyond["completions"][-1]
        assert last["state"] == "FIX" and last["planningCase"] and {r["code"] for r in last["deviations"] if r["state"] == "BEYOND"} == {"AREA", "HEIGHT"}
        case = (await rows(TplCase, TplCase.case_no == last["planningCase"]))[0]
        assert case.kind == "ILLEGAL" and case.source_no == no
        await act(api, no, "OC", expect=409)
        # taken down again
        assert (await measured(api, no, BLOCK, 4860, sideM=4.65))["completions"][-1]["state"] == "READY"
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        done = await act(api, no, "OC")
        assert done["ocNo"] and (await api.get("/completions", PLANNER, base=B, state="ISSUED", search=no))["total"] == 1
        await books_agree(api)  # noqa: F405
        assert (await rows(BpmApplication, BpmApplication.app_no == no))[0].oc_no == done["ocNo"]
    run(steps)
