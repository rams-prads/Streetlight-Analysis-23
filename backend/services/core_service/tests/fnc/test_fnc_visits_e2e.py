"""An inspection at the place, questions that stop the clock, what is missing until it is put right, and regular visits accepted by someone else (SRS FNC-FR-005, 007, 008)."""
import datetime

from fnc_kit import *  # noqa: F403


def test_inspection_is_recorded_at_the_building_and_missing_measures_are_followed_to_the_end(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.post("/applications", CITIZEN, **HOTEL)
        no = a["appNo"]
        assert {"ROOM_PLAN", "KITCHEN_GAS", "DRILL"} <= {c["code"] for c in a["checklist"]}       # what a hotel is asked besides
        assert "OXYGEN" not in {c["code"] for c in a["checklist"]}
        await f.post(f"/applications/{no}/pay", CITIZEN)
        await f.act(no, "SCHEDULE", inspectionAt=on(1))
        todo = await f.get("/visits", search=no)
        assert [v["purpose"] for v in todo["items"]] == ["APPLICATION"] and todo["map"][0]["appNo"] == no

        marks = {c["code"]: True for c in a["checklist"]}
        there = await f.there(no)
        tests = {t["code"]: {"ok": True, "reading": 9} for t in a["tests"] or []}
        await f.act(no, "INSPECT", expect=400, checklist=marks, tests=tests, photos=there["photos"])   # no position
        await f.act(no, "INSPECT", expect=400, checklist=marks, tests=tests, spot=there["spot"])       # no photo
        await f.act(no, "INSPECT", expect=400, checklist=marks, tests=tests, **await f.there(no, east_m=900))  # 900 m away and no reason
        seen = await f.inspect(no, missing=("ROOM_PLAN", "EXTINGUISHERS"), found={"ROOM_PLAN": {"note": "None on two floors"}})
        assert seen["deficiencyDueAt"] and {x["code"] for x in seen["findings"]} == {"ROOM_PLAN", "EXTINGUISHERS"}
        assert next(x for x in seen["findings"] if x["code"] == "ROOM_PLAN")["note"] == "None on two floors"
        assert seen["visits"][0]["awayM"] < 20 and not seen["visits"][0]["far"]
        b = await f.building(no)
        assert b["noc"] == "ASKED" and b["openFindings"] == 2
        assert b["score"] == b["baseScore"] + 8                                                       # 4 points for each

        # the owner sends proof; a stranger cannot, and the proof alone closes nothing
        one, two = seen["findings"]
        proof = await f.photo(no, CITIZEN)
        assert await f.open_file(proof, CITIZEN) == 200 and await f.open_file(proof, CASHIER) == 404
        await f.post(f"/findings/{one['id']}/fixed", CASHIER, 404, note="Done now", papers=[proof])
        await f.post(f"/findings/{one['id']}/fixed", CITIZEN, 422, note="Done now", papers=[])
        await f.post(f"/findings/{one['id']}/fixed", CITIZEN, note="Done now", papers=[proof])
        assert "MEASURES_FIXED" not in {e["action"] for e in (await f.get(f"/applications/{no}"))["events"]}
        await f.post(f"/findings/{two['id']}/fixed", CITIZEN, note="Done now", papers=[proof])
        assert "MEASURES_FIXED" in {e["action"] for e in (await f.get(f"/applications/{no}"))["events"]}
        await f.act(no, "ISSUE", COMMISSIONER, 409)
        await f.act(no, "REINSPECT", inspectionAt=on(2))
        clean = await f.inspect(no)
        assert not clean["findings"] and not clean["deficiencyDueAt"]
        done = await f.act(no, "ISSUE", COMMISSIONER)
        assert done["status"] == "ISSUED" and {v["state"] for v in done["visits"]} == {"ACCEPTED"}
        b = await f.building(no)
        assert (b["noc"], b["openFindings"], b["score"]) == ("VALID", 0, b["baseScore"])
        whole = await f.get(f"/buildings/{b['buildingNo']}")
        assert len(whole["findings"]) == 2 and {x["state"] for x in whole["findings"]} == {"CLOSED"}
        assert (await f.get(f"/buildings/{b['buildingNo']}", CITIZEN))["name"] == HOTEL["buildingName"]
        await f.get(f"/buildings/{b['buildingNo']}", CASHIER, 404)
        await f.get("/buildings", CITIZEN, 403)
    run(scenario)


def test_a_question_stops_the_clock(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.post("/applications", CITIZEN, **HOTEL)
        no = a["appNo"]
        await f.post(f"/applications/{no}/queries", expect=409, question="Send the drawing of the stairs.")   # not paid yet
        paid = await f.post(f"/applications/{no}/pay", CITIZEN)
        await f.post(f"/applications/{no}/queries", CITIZEN, 403, question="Send the drawing of the stairs.")
        asked = await f.post(f"/applications/{no}/queries", question="Send the drawing of the stairs.")
        assert asked["waitingForAnswer"] and not asked["can"]["ask"]
        await f.post(f"/applications/{no}/queries", expect=409, question="And one more question for you.")
        await change(FncQuery, FncQuery.app_no == no, asked_at=now() - datetime.timedelta(days=6, hours=6))
        await change(FncApplication, FncApplication.app_no == no, fee_paid_at=now() - datetime.timedelta(days=8))
        waiting = await f.get(f"/applications/{no}", CITIZEN)
        assert waiting["daysLeft"] in (12, 13) and waiting["can"]["answer"]                              # 15 days, 8 gone, 6 of them the owner's
        told = await f.post(f"/applications/{no}/queries/answer", CITIZEN, answer="Attached.", papers=[await f.photo(no, CITIZEN)])
        assert told["queries"][0]["answer"] == "Attached." and abs(told["daysLeft"] - waiting["daysLeft"]) <= 1 and not told["waitingForAnswer"]
        await f.post(f"/applications/{no}/queries/answer", CITIZEN, 409, answer="Once more")
        assert paid["status"] == "SCRUTINY"
    run(scenario)


def test_a_regular_visit_counts_once_someone_else_accepts_it(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.issued(lat=18.0201)
        b = await f.building(a["appNo"])
        no = b["buildingNo"]
        months = {"LOW": 24, "MODERATE": 12, "HIGH": 6, "SEVERE": 3}[b["grade"]]
        assert 28 * months <= (datetime.date.fromisoformat(b["visitDue"]) - today()).days <= 31 * months + 1

        # its turn comes: the nightly job puts it on the list, once
        await change(FncBuilding, FncBuilding.building_no == no, visited_on=today() - datetime.timedelta(days=31 * months))
        await nightly_fire()
        await nightly_fire()
        mine = (await f.get("/visits", search=no, view="TODO"))["items"]
        assert [v["purpose"] for v in mine] == ["PERIODIC"]
        v = mine[0]["visitNo"]
        await f.post(f"/visits/{v}/report", expect=400, found={}, **await f.there(no))                   # nothing marked
        told = await f.report(v, missing=("DRILL",))
        assert told["state"] == "REPORTED" and told["needsAnother"] and told["missing"] == 1
        assert (await f.building(a["appNo"]))["openFindings"] == 0                                         # not before it is accepted
        await f.post(f"/visits/{v}/decide", FIRE, 403, accept=True)
        await f.post(f"/visits/{v}/decide", COMMISSIONER, 400, accept=False)
        back = await f.post(f"/visits/{v}/decide", COMMISSIONER, accept=False, note="Which floor was the drill for?")
        assert back["state"] == "RETURNED"
        await f.report(v, missing=("DRILL",))
        ok = await f.post(f"/visits/{v}/decide", COMMISSIONER, accept=True)
        assert ok["state"] == "ACCEPTED"
        b = await f.building(a["appNo"])
        assert b["openFindings"] == 1 and b["visitedOn"] == str(today())
        assert [m.template for m in await rows(FncMessage, FncMessage.ref_no == no)] == ["MEASURES_MISSING"]

        # the owner's proof brings a second look, at that measure alone; it keeps its days when it is still missing
        x = next(i for i in (await f.get("/mine", CITIZEN))["items"] if i["buildingNo"] == no)["findings"]
        x = next(m for m in x if m["state"] == "OPEN")
        due = x["dueOn"]
        await f.post(f"/findings/{x['id']}/fixed", CITIZEN, note="Drill held today", papers=[await f.photo(no, CITIZEN)])
        look = (await f.get("/visits", search=no, view="TODO"))["items"][0]
        assert look["purpose"] == "RECHECK" and [i["code"] for i in (await f.get(f"/visits/{look['visitNo']}"))["items"]] == ["DRILL"]
        await f.report(look["visitNo"], missing=("DRILL",))
        await f.post(f"/visits/{look['visitNo']}/decide", COMMISSIONER, accept=True)
        still = (await f.get("/findings", search=no))["items"][0]
        assert (still["state"], still["dueOn"]) == ("OPEN", due)
        await f.post(f"/findings/{still['id']}/fixed", CITIZEN, note="Held again, with a register", papers=[await f.photo(no, CITIZEN)])
        look = (await f.get("/visits", search=no, view="TODO"))["items"][0]
        await f.report(look["visitNo"])
        await f.post(f"/visits/{look['visitNo']}/decide", COMMISSIONER, accept=True)
        assert (await f.building(a["appNo"]))["openFindings"] == 0
        assert (await f.get("/findings", search=no, view="CLOSED"))["total"] == 1
    run(scenario)


def test_a_figure_decides_and_an_old_application_is_not_held_to_new_measures(run):
    async def scenario(api):
        f = Fire(api)
        store = {**HOTEL, "buildingName": "Test Godown", "occupancy": "STORAGE", "lat": 18.0401}
        a = await f.post("/applications", CITIZEN, **store)
        no = a["appNo"]
        await f.post(f"/applications/{no}/pay", CITIZEN)
        await f.act(no, "SCHEDULE", inspectionAt=on(1))
        await f.inspect(no, expect=400, found={})                                                       # a gap marked fine without its figure
        low = await f.inspect(no, found={"STACKS": {"reading": 0.3}})
        x = next(x for x in low["findings"] if x["code"] == "STACKS")
        assert "0.3 m" in x["note"] and "0.5" in x["note"]
        # one of the first sample NOCs was inspected before these measures were added
        old = next(x for x in (await f.get("/applications", search="Ratna Grand"))["items"])
        assert "ROOM_PLAN" not in {c["code"] for c in old["checklist"]} and old["status"] == "ISSUED"
    run(scenario)


def test_the_same_name_somewhere_else_is_another_building(run):
    async def scenario(api):
        f = Fire(api)
        one = await f.building((await f.issued(buildingName="Twin Lodge", lat=18.2001))["appNo"])
        two = await f.building((await f.issued(buildingName="Twin Lodge", lat=18.2101))["appNo"])
        assert one["buildingNo"] != two["buildingNo"]
        again = await f.issued(buildingName="Twin Lodge", lat=18.2002)                                 # 11 m off: the same one, asked for again
        assert (await f.building(again["appNo"]))["buildingNo"] == one["buildingNo"]
        layers = {k: await api.get(f"/layers/{k}", COMMISSIONER, base="/api/v1/gis") for k in ("fnc-unsafe", "fnc-stations")}
        assert all(x["features"] for x in layers.values())
    run(scenario)
