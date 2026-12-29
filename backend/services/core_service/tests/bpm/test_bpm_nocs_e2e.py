"""NOCs asked together (SRS BPM-FR-006) and the Fire NOC decided inside the system, before the permit and before people move in (I-02, FNC-FR-003, FNC-FR-004)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, CITIZEN, COMMISSIONER, FIRE, HALL, N, PLANNER, REVENUE, SITE, X, act, applied, built, change, fire_block, inspected, measured, mortgaged, notice, on, rows, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmNocRequest
from app.db.fnc_models import FncApplication
from app.db.session import AsyncSessionLocal


async def clock():
    from app.api.v1.bpm import noc_clock
    async with AsyncSessionLocal() as db:
        return await noc_clock(db, "GWMC")


async def provisional(api, fire_no, *blocks, expect=200):
    return await api.post(f"/applications/{fire_no}/plan", CITIZEN, {"site": SITE, "blocks": list(blocks)}, expect, base=N)


def noc(a, code):
    return next(n for n in a["nocs"] if n["code"] == code)


def test_every_department_is_asked_at_once(run):
    async def steps(api):
        a = await applied(api, HALL)
        no = a["appNo"]
        asked = {r.code: r for r in await rows(BpmNocRequest, BpmNocRequest.app_no == no)}
        assert set(asked) == {"FIRE", "IRRIGATION"} and len({r.asked_at.date() for r in asked.values()}) == 1
        fire = noc(a, "FIRE")["linkNo"]
        assert fire and noc(a, "IRRIGATION")["state"] == "ASKED"

        # the fire cell's application was opened with everything filled in, for the owner to see and pay
        f = await api.get(f"/applications/{fire}", CITIZEN, base=N)
        assert f["kind"] == "PROVISIONAL" and f["permitAppNo"] == no and f["builtUpSqm"] == 4500 and f["heightM"] == 20 and f["occupancy"] == "COMMERCIAL" and f["status"] == "FEE_DUE"
        assert (await api.get("/applications", FIRE, base=N, view="permits", search=fire))["total"] == 1
        listed = (await api.get("/applications", FIRE, base=N, view="permits"))["total"]
        assert (await api.get("/dashboard", FIRE, base=N))["figures"]["fromPermits"] == listed    # the home page and the list it opens say the same
        await provisional(api, fire, fire_block("Hall", 20, 3000), expect=400)              # not the building the permit is for
        # one NOC for two blocks; the first plan has too long a walk to the stairs and no fire lift in one block
        short = await provisional(api, fire, fire_block("Block A", 20, 2500), fire_block("Block B", 20, 2000, travelM=50, fireLifts=0, alarms=None))
        assert not short["planOk"] and {(r["block"], r["code"], r["state"]) for r in short["planChecks"] if r["state"] != "OK"} == {("Block B", "TRAVEL", "SHORT"), ("Block B", "FIRE_LIFT", "SHORT"), ("Block B", "ALARM", "MISSING")}
        assert (await api.post(f"/applications/{fire}/pay", CITIZEN, {}, base=N))["daysLeft"] in (13, 14)  # taller than 15 m: 14 days
        await act(api, fire, "ISSUE", COMMISSIONER, 409, base=N)
        good = await provisional(api, fire, fire_block("Block A", 20, 2500), fire_block("Block B", 20, 2000))
        assert good["planOk"]
        await act(api, fire, "ISSUE", CITIZEN, 403, base=N)

        # the fire cell refuses, the permit hears it at once and asks again
        await act(api, fire, "REJECT", FIRE, base=N, remark="The gate opens on a lane too narrow for a tender")
        got = await api.get(f"/applications/{no}", CITIZEN, base=B)
        assert noc(got, "FIRE")["state"] == "REFUSED" and "narrow" in noc(got, "FIRE")["remark"]
        await inspected(api, no)
        await act(api, no, "APPROVE", expect=409)
        again = await api.post(f"/nocs/{noc(got, 'FIRE')['id']}", PLANNER, {"answer": "ASK_AGAIN"}, base=B)
        second = noc(again, "FIRE")["linkNo"]
        assert second != fire and noc(again, "FIRE")["state"] == "ASKED"
        await api.post(f"/applications/{second}/pay", CITIZEN, {}, base=N)
        await act(api, second, "ISSUE", COMMISSIONER, 409, base=N)                          # no fire plan yet
        await provisional(api, second, fire_block("Hall", 20, 4500))
        issued = await act(api, second, "ISSUE", COMMISSIONER, base=N)                      # from the plan alone: nothing is built yet
        got = await api.get(f"/applications/{no}", CITIZEN, base=B)
        assert noc(got, "FIRE")["ref"] == issued["certificateNo"] and noc(got, "FIRE")["state"] == "RECEIVED"

        # silence: the irrigation department's is a yes, others are reminded, once a week
        await act(api, no, "APPROVE", expect=409)
        late = utcnow() - datetime.timedelta(days=1)  # noqa: F405
        await change(BpmNocRequest, BpmNocRequest.app_no == no, BpmNocRequest.code == "IRRIGATION", due_at=late)
        other = (await applied(api, HALL, projectName="Another hall", nearWaterBody=False))["appNo"]
        await change(BpmNocRequest, BpmNocRequest.app_no == other, due_at=late)
        assert (await clock())["deemed"] >= 1 and (await clock()) == {"deemed": 0, "reminded": 0}
        got = await api.get(f"/applications/{no}", PLANNER, base=B)
        assert noc(got, "IRRIGATION")["state"] == "DEEMED" and got["can"]["approve"]
        slow = (await rows(BpmNocRequest, BpmNocRequest.app_no == other))[0]
        assert slow.state == "ASKED" and slow.reminders == 1
        listed = await api.get("/nocs", PLANNER, base=B, state="LATE", search=other)
        assert listed["total"] == 1 and listed["counts"]["LATE"] >= 1
        await api.get("/nocs", CITIZEN, 403, base=B)
        assert (await act(api, no, "APPROVE"))["status"] == "APPROVED"
    run(steps)


def test_nobody_moves_in_before_the_systems_are_tried(run):
    async def steps(api):
        async def fire_ok(plan_no, **blocks):
            await api.post(f"/applications/{plan_no}/pay", CITIZEN, {}, base=N)
            await provisional(api, plan_no, fire_block("Hall", 20, 4500))
            await act(api, plan_no, "ISSUE", COMMISSIONER, base=N)
        a = await applied(api, HALL, projectName="Hall to live in", nearWaterBody=False)
        no = a["appNo"]
        await fire_ok(noc(a, "FIRE")["linkNo"])
        await inspected(api, no)
        await act(api, no, "APPROVE")
        await mortgaged(api, no, 450)
        now = await api.get(f"/applications/{no}", PLANNER, base=B)
        await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER, **await at_site(api, now, CITIZEN))
        await act(api, no, "STAGE", measuredSqm=900, **await at_site(api, now))
        await act(api, no, "STAGE", measuredSqm=4500, **await at_site(api, now))
        await rain_certified(api, no, **await at_site(api, now))
        told = await notice(api, no, [(f, f"Hall {f}", "COMMERCIAL", 900) for f in range(5)], height=20)
        last = told["completions"][-1]
        final = last["fire"]["linkNo"]
        await measured(api, no, HALL, 4500)
        await act(api, no, "OC", expect=409)                                                # the final Fire NOC is not in

        f = await api.post(f"/applications/{final}/pay", CITIZEN, {}, base=N)
        assert f["kind"] == "FINAL" and f["daysLeft"] in (14, 15)
        codes = [t["code"] for t in f["tests"]]
        assert codes == ["ALARM", "HYDRANT", "PUMP", "SPRINKLER", "FIRE_LIFT"]              # 20 m: no fire tower or command centre
        await act(api, final, "SCHEDULE", FIRE, base=N, inspectionAt=on(1))
        items = {c["code"]: True for c in f["checklist"]}
        spot = {}
        if f["lat"] is not None:                                                           # the fire officer is at the building, with a photo
            sent = await api.c.post(f"{N}/applications/{final}/files", headers=await api._head(FIRE), files={"file": ("site.png", PNG, "image/png")})
            spot = {"spot": {"lat": f["lat"], "lng": f["lng"], "accuracyM": 9}, "photos": [sent.json()["ref"]]}
        tests = {c: {"ok": True} for c in codes if c != "HYDRANT"}
        await act(api, final, "INSPECT", FIRE, 400, base=N, **spot, checklist=items, tests=tests)   # a system was left out
        weak = await act(api, final, "INSPECT", FIRE, base=N, **spot, checklist=items, tests={**tests, "HYDRANT": {"reading": 2.0, "ok": True}})
        assert weak["deficiencyDueAt"] and not next(t for t in weak["tests"] if t["code"] == "HYDRANT")["ok"]  # the gauge decides
        await act(api, final, "ISSUE", COMMISSIONER, 409, base=N)
        await act(api, final, "REINSPECT", FIRE, base=N, inspectionAt=on(5))
        good = await act(api, final, "INSPECT", FIRE, base=N, **spot, checklist=items, tests={**tests, "HYDRANT": {"reading": 3.6}})
        assert not good["deficiencyDueAt"] and good["issueNeedsAnotherOfficer"]
        await act(api, final, "ISSUE", FIRE, 409, base=N)
        issued = await act(api, final, "ISSUE", COMMISSIONER, base=N)
        done = await act(api, no, "OC")
        assert done["ocNo"] and done["completions"][-1]["fire"]["ref"] == issued["certificateNo"]
        assert (await api.get(f"/verify/{issued['verifyCode']}", CITIZEN, base=N))["valid"]

        # once Property Tax gives the building a number, both NOCs are found from it
        intake = (await api.get("/occupancy-certificates", REVENUE, base=X, search=done["ocNo"]))["items"][0]
        opened = intake if intake["status"] == "OPENED" else await api.post(f"/occupancy-certificates/{intake['id']}/open", REVENUE, {} if intake["wardId"] else {"wardId": (await api.get("/me", REVENUE, base=X))["wards"][0]["wardId"]}, base=X)
        assert opened["applicationNo"]
        from app.api.v1.fnc import find_properties
        from app.db.ptx_models import PtxProperty
        permit = (await rows(BpmApplication, BpmApplication.app_no == no))[0].permit_no
        some = (await rows(PtxProperty, PtxProperty.tenant_id == "GWMC"))[0]
        await change(PtxProperty, PtxProperty.id == some.id, building_permission_no=permit)
        async with AsyncSessionLocal() as db:
            assert await find_properties(db, "GWMC") == 2
            assert await find_properties(db, "GWMC") == 0
        assert {x.property_upin for x in await rows(FncApplication, FncApplication.building_name == "Hall to live in")} == {some.upin}
        assert (await api.get(f"/register/property/{some.upin}", COMMISSIONER, base=N))["valid"]
    run(steps)
