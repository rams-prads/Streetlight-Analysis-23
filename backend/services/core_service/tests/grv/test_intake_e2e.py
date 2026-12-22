"""
End-to-end tests of how complaints come in and are sorted (Module 3, SRS GRV-FR-003, 007, 008 and 009), one test per process,
against a fresh database. The app starts once; each test files its own complaints through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_intake_e2e.py -q
"""
import datetime

# sets the throwaway database and storage before the app is imported
from test_closure_e2e import AT, file, fix, photo, run, step  # noqa: F401  (run is a fixture)
from test_grv_e2e import AE_ELEC, AE_ROADS, ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, SANITARY, WARD14, backdate

LAT, LNG = WARD14


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def hours_given(t):
    made, due = (datetime.datetime.fromisoformat(t[k]) for k in ("createdAt", "slaDueAt"))
    return round((due - made).total_seconds() / 3600, 1)


async def kind(api, code, user=NODAL):
    found = await api.get("/taxonomy", user, search=code, limit=100)
    return next(k for k in found["items"] if k["code"] == code)


def rule(k, **changes):
    """What the edit form sends back for a kind, with some of it changed."""
    return {**{x: k[x] for x in ("requestType", "moduleCode", "slaHours", "defaultPriority", "onSite", "escalation", "isActive")}, **changes}


def test_kinds_sub_categories_and_their_rules(run):  # GRV-FR-009
    async def steps(api):
        await api.login(AE_ELEC)
        light = await kind(api, "LIGHT_OUT")
        assert light["moduleCode"] == "SLM" and light["moduleName"] and light["requestType"] == "COMPLAINT" and light["onSite"]
        assert {s["code"] for s in light["subcategories"]} == {"ONE", "ROW", "WIRE", "NEW"}
        assert (await api.get("/taxonomy", NODAL, search="septic"))["items"][0]["code"] == "DRAIN_BLOCK"  # found by a sub-category
        assert {k["code"] for k in (await api.get("/taxonomy", NODAL, requestType="SUGGESTION"))["items"]} == {"SUGGESTION"}
        assert (await api.get("/taxonomy", NODAL, moduleCode="PTX"))["total"] == 2
        mine = await api.get("/me", CITIZEN)
        shown = next(c for d in mine["departments"] for c in d["categories"] if c["code"] == "LIGHT_OUT")
        assert len(shown["subcategories"]) == 4

        # the sub-category sets the time limit, the request type and the owning module
        async def filed(text, **more):
            return await api.get(f"/tickets/{await file(api, text, categoryCode='LIGHT_OUT', **more)}", NODAL)
        wire = await filed("Something is wrong with the pole at the corner.", subcategoryCode="WIRE")
        assert hours_given(wire) == 4 and wire["subcategoryEn"] == "Hanging wire or damaged pole" and wire["moduleCode"] == "SLM"
        wanted = await filed("Please give us a new street light near the temple.")  # sorted from the words
        assert wanted["subcategoryCode"] == "NEW" and wanted["requestType"] == "SERVICE_REQUEST" and hours_given(wanted) == 360
        plain = await filed("It has been off since Monday evening here.")
        assert plain["subcategoryCode"] is None and plain["requestType"] == "COMPLAINT" and hours_given(plain) == 48
        r = await api.c.post(G + "/tickets", headers=api.h(CITIZEN), json={"categoryCode": "LIGHT_OUT", "subcategoryCode": "BURST",
                                                                          "description": "Pole at the corner is off", **AT})
        assert r.status_code == 400
        asked = await api.get("/tickets", NODAL, requestType="SERVICE_REQUEST", limit=100)
        numbers = {t["ticketNo"] for t in asked["items"]}
        assert wanted["ticketNo"] in numbers and wire["ticketNo"] not in numbers
        assert [t["ticketNo"] for t in (await api.get("/tickets", NODAL, subcategoryCode="WIRE", limit=100))["items"]] == [wire["ticketNo"]]
        public = await api.get(f"/tickets/{wanted['ticketNo']}", CITIZEN)
        assert public["subcategoryEn"] == "A new street light is wanted"

        # the officer sorts it more closely; the field person cannot; priority still counts on the new limit
        await api.act(plain["ticketNo"], AE_ELEC, expect=403, action="SET_TOPIC", subcategoryCode="WIRE")
        await api.act(plain["ticketNo"], EE, expect=400, action="SET_TOPIC")
        await api.act(plain["ticketNo"], EE, action="SET_TOPIC", subcategoryCode="WIRE", remark="Wire is hanging low")
        now = await api.get(f"/tickets/{plain['ticketNo']}", NODAL)
        assert hours_given(now) == 4 and step(now, "SORTED")
        assert not step(await api.get(f"/tickets/{plain['ticketNo']}", CITIZEN), "SORTED")
        await api.act(plain["ticketNo"], EE, action="SET_PRIORITY", priority="HIGH")
        assert hours_given(await api.get(f"/tickets/{plain['ticketNo']}", NODAL)) == 2
        # another kind of complaint drops the old sub-category
        await api.act(plain["ticketNo"], EE, action="TRANSFER", departmentCode="ENGINEERING", categoryCode="TREES", subcategoryCode="FALLEN", remark="It is a tree on the wire")
        moved = await api.get(f"/tickets/{plain['ticketNo']}", NODAL)
        assert moved["subcategoryCode"] == "FALLEN" and moved["moduleCode"] == "PRK" and hours_given(moved) == 2

        # only the grievance cell changes the rules
        for user in (EE, CITIZEN):
            r = await api.c.put(G + "/taxonomy/LIGHT_OUT", headers=api.h(user), json=rule(light))
            assert r.status_code == 403, r.text
        async def put(path, body, expect=200):
            r = await api.c.put(G + path, headers=api.h(NODAL), json=body)
            assert r.status_code == expect, r.text
            return r.json()
        await put("/taxonomy/LIGHT_OUT", rule(light, moduleCode="NOPE"), 400)
        await put("/taxonomy/LIGHT_OUT", rule(light, escalation=["nobody@gwmc.gov.in"]), 400)

        # its own chain: a late one goes to the Commissioner first, not to the department's officer
        saved = await put("/taxonomy/LIGHT_OUT", rule(light, escalation=[COMMISSIONER], slaHours=24))
        assert saved["ownEscalation"] and len(saved["movesUpTo"]) == 1 and saved["slaHours"] == 24
        await backdate(wire["ticketNo"], sla_due_at=utc_now() - datetime.timedelta(hours=1))
        await api.post("/jobs/run", {}, NODAL)
        assert (await api.get(f"/tickets/{wire['ticketNo']}", NODAL))["escalatedTo"] == COMMISSIONER
        # settled at a desk: no photo before the work is asked for
        await put("/taxonomy/LIGHT_OUT", rule(light, onSite=False))
        assert not (await api.get(f"/tickets/{wire['ticketNo']}", AE_ELEC))["proof"]["onSite"]
        rules = {s["key"]: s["value"] for s in await api.get("/settings", NODAL)}
        assert "LIGHT_OUT" in rules["evidence.officeKinds"]
        assert (await put("/taxonomy/LIGHT_OUT", rule(light)))["onSite"]

        # a new kind and a new sub-category, used at once; one taken out of use is no longer offered but stays on old complaints
        made = await api.post("/taxonomy", {"departmentCode": "GENERAL", "nameEn": "Lost and found", "slaHours": 48, "requestType": "SERVICE_REQUEST"}, NODAL)
        assert made["code"] == "LOST_AND_FOUND" and made["requestType"] == "SERVICE_REQUEST"
        r = await api.c.post(G + "/taxonomy", headers=api.h(NODAL), json={"departmentCode": "GENERAL", "nameEn": "lost and  found", "slaHours": 48})
        assert r.status_code == 409
        made = await api.post("/taxonomy/LOST_AND_FOUND/subcategories", {"nameEn": "Bag or purse", "slaHours": 10}, NODAL)
        bag = made["subcategories"][0]
        lost = await file(api, "Left my bag in the ward office on Monday.", categoryCode="LOST_AND_FOUND", subcategoryCode=bag["code"])
        assert hours_given(await api.get(f"/tickets/{lost}", NODAL)) == 10
        await put(f"/taxonomy/LOST_AND_FOUND/subcategories/{bag['code']}", {"nameEn": "Bag or purse", "slaHours": 10, "isActive": False})
        assert (await api.get(f"/tickets/{lost}", NODAL))["subcategoryEn"] == "Bag or purse"
        mine = await api.get("/me", CITIZEN)
        assert next(c for d in mine["departments"] for c in d["categories"] if c["code"] == "LOST_AND_FOUND")["subcategories"] == []
    run(steps)


def test_a_scanned_code_gives_the_place_and_the_choices(run):  # GRV-FR-007
    async def steps(api):
        sorts = {t["code"]: t for t in await api.get("/assets/types", NODAL)}
        assert {"SL", "BIN", "PT", "WM", "PK"} <= set(sorts) and sorts["SL"]["categoryCodes"] == ["LIGHT_OUT", "LIGHT_DAY"]

        # an engineer adds a street light; the ward is found from the place; another department's things are not theirs
        body = {"typeCode": "SL", "name": "Pole by the temple", "address": "Temple street", "latitude": LAT, "longitude": LNG}
        await api.post("/assets", body, SANITARY, 403)
        await api.post("/assets", {**body, "typeCode": "BIN"}, EE, 403)
        await api.post("/assets", {"typeCode": "SL", "name": "Pole nowhere"}, EE, 400)
        pole = await api.post("/assets", body, EE)
        assert pole["code"].startswith("SL-") and pole["wardNumber"] == 14 and pole["openComplaints"] == 0
        second = await api.post("/assets", {**body, "name": "Pole opposite the temple"}, EE)
        assert second["code"] != pole["code"]
        assert [a["code"] for a in (await api.get("/assets", EE, search="opposite the temple"))["items"]] == [second["code"]]

        # the citizen scans it: its place and only what can go wrong with a light
        seen = await api.get(f"/assets/scan/{pole['code'].lower()}", CITIZEN)
        assert seen["name"] == "Pole by the temple" and set(seen["categoryCodes"]) == {"LIGHT_OUT", "LIGHT_DAY"} and seen["known"] == []
        await api.get("/assets/scan/SL-99999", CITIZEN, 404)
        await api.get("/assets", CITIZEN, 403)
        async def report(expect=201, user=CITIZEN, **more):
            r = await api.c.post(G + "/tickets", headers=api.h(user), json={"assetCode": pole["code"], "description": "It went off two nights ago.", **more})
            assert r.status_code == expect, r.text
            return r.json()
        await report(400, categoryCode="GARBAGE")
        await report(400)  # the words do not say which of the two
        first = await report(categoryCode="LIGHT_OUT")
        assert first["wardNumber"] == 14 and first["latitude"] == LAT and first["address"] == "Temple street" and first["assetCode"] == pole["code"]
        words = await report(description="The street light at our corner is not working.")
        assert words["categoryCode"] == "LIGHT_OUT"

        # known by its code, not by distance and words: the pole across the road, a few metres away, is offered after it
        assert words["possibleDuplicates"][0]["ticketNo"] == first["ticketNo"] and words["possibleDuplicates"][0]["distanceM"] == 0
        known = (await api.get(f"/assets/scan/{pole['code']}", ANITHA))["known"]
        assert {k["ticketNo"] for k in known} == {first["ticketNo"], words["ticketNo"]} and "complainantName" not in known[0]
        listed = await api.get("/tickets", NODAL, assetCode=pole["code"])
        assert listed["total"] == 2
        worst = await api.get("/assets", EE, state="complaints", search=pole["code"])
        assert worst["items"][0]["openComplaints"] == 2

        # taken down: the label no longer opens the form, and the complaints keep the name
        gone = await api.put(f"/assets/{pole['id']}", {**body, "wardId": pole["wardId"], "isActive": False}, EE)
        assert not gone["isActive"]
        await api.get(f"/assets/scan/{pole['code']}", CITIZEN, 400)
        assert (await api.get(f"/tickets/{first['ticketNo']}", NODAL))["assetName"] == "Pole by the temple"

        # a new sort, only by the grievance cell, with letters no other sort uses
        sort = {"nameEn": "Drinking water kiosk", "categoryCodes": ["DIRTY_WATER"], "prefix": "wk"}
        await api.post("/assets/types", sort, EE, 403)
        await api.post("/assets/types", {**sort, "categoryCodes": ["NOPE"]}, NODAL, 400)
        assert (await api.post("/assets/types", sort, NODAL))["code"] == "WK"
        await api.post("/assets/types", {**sort, "nameEn": "Another"}, NODAL, 409)
        kiosk = await api.post("/assets", {"typeCode": "WK", "name": "Kiosk at the market", "wardId": pole["wardId"]}, NODAL)
        assert kiosk["code"] == "WK-00001"
        one = await api.c.post(G + "/tickets", headers=api.h(CITIZEN), json={"assetCode": "WK-00001", "description": "Something is wrong with it today."})
        assert one.status_code == 201 and one.json()["categoryCode"] == "DIRTY_WATER"  # its only choice
    run(steps)
