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


def test_referrals_are_followed_and_answered_by_letter(run):  # GRV-FR-008
    R = "/referrals"

    async def steps(api):
        # the register is the grievance cell's; the counter only chooses from it
        who = {"name": "K.  Sudha Rani", "office": "COUNCILLOR", "area": "Ward 14", "address": "Main road", "mobile": "9848011111"}
        await api.post(f"{R}/representatives", who, CSC, 403)
        await api.post(f"{R}/representatives", {**who, "office": "KING"}, NODAL, 422)
        rani = await api.post(f"{R}/representatives", who, NODAL)
        assert rani["title"] == "K. Sudha Rani, Ward Councillor (Ward 14)" and not rani["letterDue"]
        await api.post(f"{R}/representatives", {**who, "name": "k. sudha rani"}, NODAL, 409)
        mla = await api.post(f"{R}/representatives", {"name": "Test Legislator", "office": "MLA", "area": "Warangal East"}, NODAL)
        assert (await api.get(f"{R}/representatives", CSC, search="sudha"))["total"] == 1
        await api.get(f"{R}/representatives", CITIZEN, 403)

        # the counter takes a complaint with her letter: it is marked, moved up in priority, and counted under her name
        letter = {"representativeId": rani["id"], "letterNo": "WC14/22", "letterDate": f"{utc_now():%Y-%m-%d}"}
        extra = {"channel": "LETTER", "complainantName": "R. Ramesh"}
        ahead = f"{utc_now() + datetime.timedelta(days=3):%Y-%m-%d}"
        r = await api.c.post(G + "/tickets", headers=api.h(CSC), json={"categoryCode": "GARBAGE", "description": "Heap by the school gate", "latitude": LAT, "longitude": LNG,
                                                                       **extra, "referral": {**letter, "letterDate": ahead}})
        assert r.status_code == 400
        one = await file(api, "Garbage heap by the school gate", user=CSC, **extra, referral=letter)
        t = await api.get(f"/tickets/{one}", NODAL)
        assert t["isVip"] and t["priority"] == "URGENT" and t["vipReference"].startswith("K. Sudha Rani") and t["referral"]["letterNo"] == "WC14/22"

        # a citizen cannot claim a referral; the cell can add one when the letter comes later, and take it off again
        two = await file(api, "Garbage behind the temple", referral=letter)
        assert (await api.get(f"/tickets/{two}", NODAL))["referral"] is None and "referral" not in await api.get(f"/tickets/{two}", CITIZEN)
        await api.post(f"{R}/tickets/{two}", letter, CSC, 403)
        before = (await api.get(f"/tickets/{two}", NODAL))["slaDueAt"]
        await api.post(f"{R}/tickets/{two}", {"representativeId": rani["id"]}, NODAL)
        t = await api.get(f"/tickets/{two}", NODAL)
        assert t["priority"] == "URGENT" and t["slaDueAt"] < before
        three = await file(api, "Garbage near the market")
        await api.post(f"{R}/tickets/{three}", {"representativeId": mla["id"]}, NODAL)
        assert (await api.get(R, NODAL, representativeId=rani["id"], state="open"))["total"] == 2
        assert (await api.get(R, NODAL, office="MLA"))["items"][0]["referral"]["name"] == "Test Legislator"
        await api.act(three, NODAL, action="SET_PRIORITY", isVip=False)
        assert (await api.get(R, NODAL, office="MLA"))["total"] == 0
        assert [x["ticketNo"] for x in (await api.get(R, NODAL, search="WC14/22"))["items"]] == [one]

        # her first letter: one fixed, one going on; kept as sent, and nobody's name or number in it
        await fix(api, one)
        draft = await api.get(f"{R}/representatives/{rani['id']}/letter", NODAL)
        assert draft["letterNo"] is None and (draft["open"], draft["done"]) == (1, 1) and draft["lines"][0]["ticketNo"] == two
        assert draft["lines"][1]["state"].startswith("Fixed on") and "Ramesh" not in str(draft)
        await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "HAND"}, CSC, 403)
        await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "EMAIL"}, NODAL, 400)  # no address
        sent = await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "HAND", "note": "Thank you for writing."}, NODAL)
        assert sent["letterNo"].startswith("GWMC-SL-") and sent["lines"] == draft["lines"]
        await fix(api, two)
        assert await api.get(f"{R}/letters/{sent['letterNo']}", COMMISSIONER) == sent
        # the next one leaves out what the first already said was fixed
        again = await api.get(f"{R}/representatives/{rani['id']}/letter", NODAL)
        assert [x["ticketNo"] for x in again["lines"]] == [two]
        await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "POST"}, NODAL)
        await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "POST"}, NODAL, 400)  # nothing new to tell
        assert (await api.get(f"{R}/letters", NODAL, representativeId=rani["id"]))["total"] == 2

        # while something stays open, a letter falls due every 30 days; the cell is told once
        four = await file(api, "Garbage at the bus stop", user=CSC, **extra, referral=letter)
        assert (await api.get(f"{R}/representatives", NODAL, letterDue=True))["total"] == 0
        await age_referral(four, days=31)
        await age_letters(rani["id"], days=31)
        due = await api.get(f"{R}/representatives", NODAL, letterDue=True)
        assert [x["id"] for x in due["items"]] == [rani["id"]] and (await api.get("/dashboard/work", NODAL))["letters"]["count"] == 1
        assert (await api.post("/jobs/run", {}, NODAL))["lettersDue"] == 1
        assert (await api.post("/jobs/run", {}, NODAL))["lettersDue"] == 0
        await api.post(f"{R}/representatives/{rani['id']}/letter", {"sentBy": "POST"}, NODAL)
        assert (await api.get("/dashboard/work", NODAL))["letters"]["count"] == 0

        # out of office: kept with its history, not offered for new complaints
        await api.put(f"{R}/representatives/{rani['id']}", {**who, "isActive": False}, NODAL)
        five = await file(api, "Garbage on the corner")
        await api.post(f"{R}/tickets/{five}", {"representativeId": rani["id"]}, NODAL, 400)
        assert (await api.get(R, NODAL, representativeId=rani["id"]))["total"] == 3
    run(steps)


async def age_referral(ticket_no: str, days: int) -> None:
    from sqlalchemy import select, update
    from app.db.grv_models import GrvReferral, GrvTicket
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        await db.execute(update(GrvReferral).where(GrvReferral.ticket_id.in_(select(GrvTicket.id).where(GrvTicket.ticket_no == ticket_no)))
                         .values(created_at=utc_now() - datetime.timedelta(days=days)))
        await db.commit()


async def age_letters(rep_id: str, days: int) -> None:
    from sqlalchemy import update
    from app.db.grv_models import GrvStatusLetter
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        await db.execute(update(GrvStatusLetter).where(GrvStatusLetter.representative_id == rep_id).values(issued_at=utc_now() - datetime.timedelta(days=days)))
        await db.commit()


def test_petitions_hearings_and_action_taken_reports(run):  # GRV-FR-003
    P = "/petitions"

    async def steps(api):
        now = utc_now() + datetime.timedelta(hours=5, minutes=30)
        day = lambda n: f"{now + datetime.timedelta(days=n):%Y-%m-%d}"  # noqa: E731
        plan = {"heldOn": day(0), "startsAt": "10:30", "place": "Council  hall", "presiding": COMMISSIONER, "seats": 2, "minutesEach": 15}
        await api.post(f"{P}/days", plan, CSC, 403)
        await api.post(f"{P}/days", {**plan, "heldOn": day(-1)}, NODAL, 400)
        await api.post(f"{P}/days", {**plan, "presiding": SANITARY}, NODAL, 400)  # not a senior officer
        assert COMMISSIONER in {o["username"] for o in await api.get(f"{P}/officers", NODAL)}
        today_ = await api.post(f"{P}/days", plan, NODAL)
        await api.post(f"{P}/days", {**plan, "place": "council hall"}, NODAL, 409)
        later = await api.post(f"{P}/days", {**plan, "heldOn": day(1)}, NODAL)

        # the counter registers petitions with the scanned letter; each gets a number and a turn
        letter = await photo(api, CSC)
        who = {"channel": "WALK_IN", "complainantName": "P. Lakshmi", "mobile": "9848022222"}
        def petition(**more):
            return {"letterRef": letter, "letterDate": day(-1), **more}
        for bad in ({"petition": {"letterDate": day(-1)}}, {"petition": petition(letterDate=day(2))}):
            r = await api.c.post(G + "/tickets", headers=api.h(CSC), json={"categoryCode": "GARBAGE", "description": "Garbage at our lane", **AT, **who, **bad})
            assert r.status_code in (400, 422), r.text
        r = await api.c.post(G + "/tickets", headers=api.h(CSC), json={"categoryCode": "GARBAGE", "description": "Garbage not lifted in our lane", **AT, **who, "petition": petition(dayId=today_["id"])})
        assert r.status_code == 201, r.text
        first = r.json()
        one, p1 = first["ticketNo"], first["petition"]["petitionNo"]
        assert first["assignedTo"] and first["petition"]["day"]["token"] == 1 and first["petition"]["day"]["time"] == "10:30 am"  # routed as any other
        two = await file(api, "Garbage by the well", user=CSC, **who, petition=petition(dayId=today_["id"]))
        p2 = (await api.get(f"/tickets/{two}", NODAL))["petition"]
        assert p2["day"]["time"] == "10:45 am"
        r = await api.c.post(G + "/tickets", headers=api.h(CSC), json={"categoryCode": "GARBAGE", "description": "Garbage by the pond", **AT, **who, "petition": petition(dayId=today_["id"])})
        assert r.status_code == 409  # both turns taken; nothing half-saved
        assert (await api.get("/tickets", NODAL, search="by the pond"))["total"] == 0

        # someone who complained online brings a letter; they see their hearing, not the staff's side
        three = await file(api, "Garbage beside the bus shelter")
        await api.post(f"{P}/tickets/{three}", petition(), CITIZEN, 403)
        await api.post(f"{P}/tickets/{three}", petition(), NODAL)
        await api.post(f"{P}/tickets/{three}", petition(), NODAL, 409)
        p3 = (await api.get(P, NODAL, view="unscheduled"))["items"][0]["petition"]["petitionNo"]
        await api.post(f"{P}/{p3}/schedule", {"dayId": later["id"]}, NODAL)
        mine = (await api.get(f"/tickets/{three}", CITIZEN))["petition"]
        assert mine["day"]["heldOn"] == day(1) and "letterRef" not in mine and "reports" not in mine
        await api.get(P, CITIZEN, 403)
        await api.post(f"{P}/{p3}/hearing", {"result": "ABSENT"}, NODAL, 400)  # not yet
        assert (await api.post("/jobs/run", {}, NODAL))["petitionReminders"] == 1  # told the day before
        assert (await api.post("/jobs/run", {}, NODAL))["petitionReminders"] == 0

        # the day is cancelled: the petition waits for another
        gone = await api.post(f"{P}/days/{later['id']}/cancel", {"reason": "The hall is not free"}, NODAL)
        assert gone["cancelled"] and gone["freed"] == 1
        assert (await api.get(f"/tickets/{three}", CITIZEN))["petition"]["day"] is None
        await api.post(f"{P}/{p3}/schedule", {"dayId": later["id"]}, NODAL, 400)
        await api.put(f"{P}/days/{today_['id']}", {**plan, "seats": 1}, NODAL, 400)

        # the hearing: one is heard and a report asked for, the other did not come and can have another day
        await api.post(f"{P}/{p1}/hearing", {"result": "HEARD", "direction": "Lift it daily"}, HEALTH, 403)
        await api.post(f"{P}/{p1}/hearing", {"result": "HEARD"}, COMMISSIONER, 422)
        heard = await api.post(f"{P}/{p1}/hearing", {"result": "HEARD", "direction": "Lift it daily for a month and report"}, COMMISSIONER)
        assert heard["petition"]["reportStatus"] == "DUE" and heard["petition"]["reportDue"] == day(7) and heard["petition"]["can"]["report"] is False
        await api.post(f"{P}/{p1}/hearing", {"result": "ABSENT"}, COMMISSIONER, 400)
        absent = await api.post(f"{P}/{p2['petitionNo']}/hearing", {"result": "ABSENT"}, COMMISSIONER)
        assert absent["petition"]["hearing"] == "ABSENT" and absent["petition"]["reportStatus"] is None
        assert (await api.get(f"{P}/{p2['petitionNo']}", NODAL))["petition"]["can"]["schedule"]

        # the report: written by whoever has the work, returned once, then accepted by someone senior
        worker = heard["assignedTo"]
        assert (await api.get("/dashboard/work", worker))["petitionReports"]["count"] == 1
        await api.post(f"{P}/{p1}/report", {"report": "Lifted every day since."}, EE, (403, 404))
        await api.post(f"{P}/{p1}/report", {"report": "Lifted every day since."}, worker)
        assert (await api.get("/dashboard/work", COMMISSIONER))["petitionReviews"]["count"] == 1
        await api.post(f"{P}/{p1}/review", {"result": "ACCEPTED"}, worker, 403)
        await api.post(f"{P}/{p1}/review", {"result": "RETURNED"}, COMMISSIONER, 422)
        back = await api.post(f"{P}/{p1}/review", {"result": "RETURNED", "note": "Attach the vehicle log"}, COMMISSIONER)
        assert back["petition"]["reportStatus"] == "RETURNED"
        await api.post(f"{P}/{p1}/report", {"report": "Lifted every day; log attached.", "fileRef": letter}, worker)
        done = await api.post(f"{P}/{p1}/review", {"result": "ACCEPTED"}, COMMISSIONER)
        assert [r["result"] for r in done["petition"]["reports"]] == ["RETURNED", "ACCEPTED"] and (await api.get(P, NODAL, view="accepted"))["total"] == 1
        steps_seen = {e["action"] for e in (await api.get(f"/tickets/{one}", NODAL))["timeline"]}
        assert {"PETITION", "HEARD", "REPORT_SENT", "REPORT_RETURNED", "REPORT_ACCEPTED"} <= steps_seen

        # a report can be asked for without a hearing, nobody reviews their own, and a late one is chased once
        asked = await api.post(f"{P}/{p3}/ask-report", {"direction": "Say what was done", "reportDue": day(0)}, NODAL)
        assert asked["petition"]["reportStatus"] == "DUE"
        await age_report(p3, days=2)
        assert (await api.get(P, NODAL, view="report_due"))["items"][0]["petition"]["reportLate"]
        assert (await api.post("/jobs/run", {}, NODAL))["petitionReminders"] == 2  # whoever has it, and the grievance cell
        assert (await api.post("/jobs/run", {}, NODAL))["petitionReminders"] == 0
        await api.post(f"{P}/{p3}/report", {"report": "Written by the grievance cell."}, NODAL)
        await api.post(f"{P}/{p3}/review", {"result": "ACCEPTED"}, NODAL, 403)
        await api.post(f"{P}/{p3}/review", {"result": "ACCEPTED"}, COMMISSIONER)
        assert (await api.get(P, NODAL, dayId=today_["id"]))["total"] == 2 and (await api.get(P, NODAL, search=p1))["total"] == 1
    run(steps)


async def age_report(petition_no: str, days: int) -> None:
    from sqlalchemy import update
    from app.db.grv_models import GrvPetition
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        await db.execute(update(GrvPetition).where(GrvPetition.petition_no == petition_no)
                         .values(report_due=(utc_now() - datetime.timedelta(days=days)).date()))
        await db.commit()
