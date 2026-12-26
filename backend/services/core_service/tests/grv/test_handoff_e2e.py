"""
End-to-end tests of complaints handed to the module that owns the work (SRS GRV-FR-011 and 014, WTR-FR-028 to 030, PTX-FR-031), one
test per process, against a fresh database: a citizen complains once, Water or Property Tax works on it, and the citizen hears of it here.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_handoff_e2e.py -q
"""
import datetime

from sqlalchemy import func, select

from test_closure_e2e import AT, file, photo, run, step  # noqa: F401  (run is a fixture)
from app.db.ptx_seed import DEMO_PASSWORD as PTAX
from test_grv_e2e import ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, G, HEALTH, NODAL, PASSWORDS, PNG, WATER_OFFICER, backdate

W, P = "/api/v1/water", "/api/v1/ptx"
CREW, SEWER, REVENUE = "water.fieldstaff@gwmc.gov.in", "water.sewer@gwmc.gov.in", "revenue.officer@gwmc.gov.in"
FAR = {"latitude": 17.9945, "longitude": 79.5872}  # ward 35, kilometres away


async def call(api, method, base, path, user, body=None, expect=(200, 201), **params):
    r = await api.c.request(method, base + path, headers=api.h(user), json=body, params=params)
    assert r.status_code in (expect if isinstance(expect, tuple) else (expect,)), f"{method} {path} as {user} -> {r.status_code}: {r.text}"
    return r.json()


async def ready(api):
    PASSWORDS.update({CREW: PASSWORDS[WATER_OFFICER], SEWER: PASSWORDS[WATER_OFFICER], REVENUE: PTAX})
    for u in (WATER_OFFICER, CREW, SEWER, REVENUE):
        if u not in api.tokens:
            await api.login(u)


async def water_photo(api, user=CREW):
    r = await api.c.post(W + "/uploads", headers=api.h(user), files={"file": ("p.png", PNG, "image/png")})
    assert r.status_code == 200 or r.status_code == 201, r.text
    return r.json()["ref"]


def when(hours):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).isoformat()


async def messages(api, no):
    return [n for n in (await api.get("/notifications", NODAL, search=no, limit=100))["items"]]


def test_a_complaint_goes_to_the_module_that_owns_it(run):  # GRV-FR-011, GRV-FR-014, WTR-FR-028, WTR-FR-029
    async def steps(api):
        await ready(api)
        no = await file(api, "The main pipe has burst and water is all over the road.", categoryCode="PIPE_LEAK", photoRef=await photo(api, CITIZEN))
        t = await api.get(f"/tickets/{no}", WATER_OFFICER)
        ref = t["handoff"]["ref"]
        assert t["handoff"]["moduleCode"] == "WTR" and t["handoff"]["status"] == "WITH_MODULE" and ref.startswith("WCP-")
        assert t["assignedTo"] == CREW and t["priority"] == "URGENT"  # a burst main is an emergency
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert c["callCode"] == "MAIN_BURST" and c["emergency"] and c["respondDueAt"] and c["ticketNo"] == no and c["crewName"] == "Pipes and supply crew"
        assert c["slaDueAt"] == t["slaDueAt"] and c["firstSteps"] and c["source"] == "GRIEVANCE"
        r = await api.c.get(f"{W}/uploads/{c['photoRef']}", headers=api.h(CREW))
        assert r.status_code == 200  # the citizen's photo went along
        # it is listed once among the citizen's things, and Water sends no message of its own
        found = await api.get("/tickets", CITIZEN, search=no)
        assert found["total"] == 1 and found["items"][0]["handoff"]["ref"] == ref and "subjectNo" not in found["items"][0]["handoff"]

        # the work is done in Water, not here
        assert not t["can"]["start"] and not t["can"]["resolve"] and not t["can"]["assign"]
        refused = await api.act(no, WATER_OFFICER, expect=400, action="START", photoRef="x", **AT)
        assert ref in refused["detail"]
        act = f"/complaints/{ref}/actions"
        await call(api, "POST", W, act, CREW, {"action": "CLOSE", "remark": "Pipe joined", "photoRef": await water_photo(api), **AT}, expect=400)  # not started
        await call(api, "POST", W, act, CREW, {"action": "START", "remark": "On the way"}, expect=400)  # no photo from before
        pic = await water_photo(api)
        away = await call(api, "POST", W, act, CREW, {"action": "START", "remark": "Valve shut", "photoRef": pic, **FAR}, expect=400)
        assert "km from" in away["detail"]
        await call(api, "POST", W, act, CREW, {"action": "START", "remark": "Valve shut, digging", "photoRef": pic, **AT})
        assert (await api.get(f"/tickets/{no}", CITIZEN))["status"] == "IN_PROGRESS"
        # materials and the road
        await call(api, "POST", W, f"/complaints/{ref}/materials", CREW, {"item": "DI pipe 150 mm", "quantity": "2.5", "unit": "m"})
        await call(api, "POST", W, f"/complaints/{ref}/materials", CREW, {"item": "Joint", "quantity": "0", "unit": "no"}, expect=422)
        await call(api, "POST", W, f"/complaints/{ref}/road", CREW, {"cut": True}, expect=400)
        await call(api, "POST", W, f"/complaints/{ref}/road", CREW, {"cut": True, "note": "2 m by 1 m near the bus stop"})
        done = await water_photo(api)
        await call(api, "POST", W, act, CREW, {"action": "CLOSE", "remark": "Pipe joined and tested", "photoRef": done, **AT})
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert c["status"] == "CLOSED" and c["materials"][0]["quantity"] == "2.5" and c["roadCut"] and not c["roadRestoredAt"]
        assert ref in [x["complaintNo"] for x in (await call(api, "GET", W, "/complaints", WATER_OFFICER, road="true"))["items"]]
        await call(api, "POST", W, f"/complaints/{ref}/road", CREW, {"cut": True, "restored": True})
        assert ref not in [x["complaintNo"] for x in (await call(api, "GET", W, "/complaints", WATER_OFFICER, road="true"))["items"]]

        # the citizen sees both photos and what was done, and says it is not fixed
        mine = await api.get(f"/tickets/{no}", CITIZEN)
        assert mine["status"] == "RESOLVED" and mine["resolutionRemark"] == "Pipe joined and tested"
        assert [e["stage"] for e in mine["evidence"]] == ["BEFORE", "AFTER"]
        assert (await api.c.get(f"{G}/uploads/{done}", headers=api.h(CITIZEN))).status_code == 200
        await api.post(f"/tickets/{no}/reopen", {"reason": "Water is still coming out"}, CITIZEN)
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert c["status"] == "OPEN" and c["reopenCount"] == 1 and c["assignedTo"] == WATER_OFFICER
        # the officer sends the crew again
        crews = (await call(api, "GET", W, "/crews", WATER_OFFICER))["items"]
        crew = next(k for k in crews if k["name"] == "Pipes and supply crew")
        await call(api, "POST", W, f"/complaints/{ref}/triage", CREW, {"action": "DISPATCH", "crewId": crew["id"]}, expect=403)
        await call(api, "POST", W, f"/complaints/{ref}/triage", WATER_OFFICER, {"action": "DISPATCH", "crewId": crew["id"]})
        assert (await api.get(f"/tickets/{no}", NODAL))["assignedTo"] == CREW
        await call(api, "POST", W, act, CREW, {"action": "START", "remark": "Second visit", "photoRef": await water_photo(api), **AT})
        await call(api, "POST", W, act, CREW, {"action": "CLOSE", "remark": "Second joint replaced", "photoRef": await water_photo(api), **AT})
        await api.post(f"/tickets/{no}/feedback", {"level": "HAPPY"}, CITIZEN)
        assert (await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER))["answer"] == "FIXED"
        # one person told the citizen, not two
        from app.db.session import AsyncSessionLocal
        from app.db.water_models import WaterNotification
        async with AsyncSessionLocal() as db:
            sent = (await db.execute(select(WaterNotification.channel).where(WaterNotification.ref_no == ref))).scalars().all()
        assert "SMS" not in sent and "IN_APP" in sent  # only its own staff
        assert {"REGISTERED", "STARTED", "RESOLVED", "REOPENED"} <= {m["template"] for m in await messages(api, no)}
    run(steps)


def test_changes_at_the_desk_reach_the_module_and_back(run):  # GRV-FR-011, GRV-FR-014
    async def steps(api):
        await ready(api)
        # a roadside drain stays with Public health; once it turns out to be the sewer, Water has it
        no = await file(api, "The drain in front of my gate is blocked.", categoryCode="DRAIN_BLOCK", subcategoryCode="SIDE_DRAIN")
        assert (await api.get(f"/tickets/{no}", HEALTH))["handoff"] is None
        await api.act(no, HEALTH, action="SET_TOPIC", subcategoryCode="SEWER")
        t = await api.get(f"/tickets/{no}", HEALTH)
        ref = t["handoff"]["ref"]
        assert t["assignedTo"] == SEWER
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert c["callCode"] == "SEWER_OVERFLOW" and c["slaDueAt"] == t["slaDueAt"]
        # not Water's after all: it comes back to the department with the reason
        await call(api, "POST", W, f"/complaints/{ref}/triage", SEWER, {"action": "RETURN"}, expect=400)
        await call(api, "POST", W, f"/complaints/{ref}/triage", SEWER, {"action": "RETURN", "remark": "Storm drain, no sewer here"})
        t = await api.get(f"/tickets/{no}", HEALTH)
        assert t["handoff"]["status"] == "RETURNED" and t["assignedTo"] == HEALTH and step(t, "SENT_BACK") and t["can"]["handOver"] and t["can"]["start"]
        assert step(await api.get(f"/tickets/{no}", CITIZEN), "SENT_BACK") == []  # between the two offices
        assert no in [x["ticketNo"] for x in (await api.get("/tickets", NODAL, handoff="RETURNED", limit=100))["items"]]

        # more time, a new priority and another kind go along; turning it down takes it back
        no = await file(api, "Low pressure on the first floor since Sunday.", categoryCode="LOW_PRESSURE")
        ref = (await api.get(f"/tickets/{no}", NODAL))["handoff"]["ref"]
        await api.act(no, NODAL, action="SET_PRIORITY", priority="URGENT")
        t = await api.get(f"/tickets/{no}", NODAL)
        assert (await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER))["slaDueAt"] == t["slaDueAt"]
        await api.act(no, NODAL, action="TRANSFER", departmentCode="WATER", categoryCode="DIRTY_WATER", remark="It is dirty as well")
        t = await api.get(f"/tickets/{no}", NODAL)
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert t["handoff"]["ref"] == ref and c["callCode"] == "CONTAMINATED" and c["emergency"] and c["slaDueAt"] == t["slaDueAt"]
        await api.act(no, NODAL, action="REJECT", remark="Asked again: there is no problem")
        assert (await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER))["status"] == "CLOSED"

        # late: it moves up here, once, and Water sees how far
        no = await file(api, "No water in our lane since the morning.", categoryCode="NO_WATER", subcategoryCode="ONE_HOUSE")
        ref = (await api.get(f"/tickets/{no}", NODAL))["handoff"]["ref"]
        await backdate(no, sla_due_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=1))
        await api.post("/jobs/run", {}, NODAL)
        c = await call(api, "GET", W, f"/complaints/{ref}", WATER_OFFICER)
        assert c["escalationLevel"] == (await api.get(f"/tickets/{no}", NODAL))["escalationLevel"] >= 1

        # the grievance cell keeps the rules, and can switch a module off
        rules = await api.get("/handoffs/rules", NODAL, search="No water")
        assert rules["total"] == 1 and {r["workCode"] for r in rules["items"][0]["rules"]} == {"NO_SUPPLY", "TANKER"}
        assert {o["code"] for o in await api.get("/handoffs/options", NODAL)} == {"WTR", "PTX", "UCH", "TPL"}
        await api.put("/handoffs/rules/LOW_PRESSURE", {"rules": [{"moduleCode": "WTR", "workCode": "NOPE"}]}, NODAL, expect=400)
        await api.put("/handoffs/rules/LOW_PRESSURE", {"rules": []}, HEALTH, expect=403)
        await api.put("/handoffs/rules/LOW_PRESSURE", {"rules": []}, NODAL)
        no = await file(api, "Very low pressure in the evening.", categoryCode="LOW_PRESSURE")
        assert (await api.get(f"/tickets/{no}", NODAL))["handoff"] is None
        await api.put("/handoffs/rules/LOW_PRESSURE", {"rules": [{"moduleCode": "WTR", "workCode": "LOW_PRESSURE"}]}, NODAL)
        await api.put("/settings/handoff.modules", {"value": {"WTR": False, "PTX": True, "UCH": True, "TPL": True}}, NODAL)
        no = await file(api, "Very low pressure again this evening.", categoryCode="LOW_PRESSURE")
        assert (await api.get(f"/tickets/{no}", NODAL))["handoff"] is None
        await api.put("/settings/handoff.modules", {"value": {"WTR": True, "PTX": True, "UCH": True, "TPL": True}}, NODAL)
        await api.act(no, NODAL, action="HAND_OVER")
        assert (await api.get(f"/tickets/{no}", NODAL))["handoff"]["status"] == "WITH_MODULE"
    run(steps)


def test_water_sorts_joins_and_closes_its_own_calls(run):  # WTR-FR-028, WTR-FR-029
    async def steps(api):
        await ready(api)
        conns = (await call(api, "GET", W, "/connections", WATER_OFFICER, limit=5, search="Manjula"))["items"]
        conn = next(c for c in conns if c["consumerName"] == "G. Manjula")
        types = await call(api, "GET", W, "/call-types", CITIZEN, active="true")
        assert types["total"] == 12 and types["items"][0]["priority"] == "EMERGENCY"
        body = {"callCode": "METER", "source": "CALL_CENTRE", "wardId": conn["wardId"], "description": "The meter is not turning", "complainantMobile": "9000000102"}
        a = await call(api, "POST", W, "/complaints", CSC, body)
        full = await call(api, "GET", W, f"/complaints/{a['complaintNo']}", WATER_OFFICER)
        assert full["consumerNo"] == conn["consumerNo"] and full["identifiedBy"] == "MOBILE" and full["priority"] == "LOW"
        # the same thing again: flagged, joined by the officer, and closed together
        b = await call(api, "POST", W, "/complaints", CSC, body)
        full = await call(api, "GET", W, f"/complaints/{b['complaintNo']}", WATER_OFFICER)
        assert full["possibleRepeatOf"] == a["complaintNo"]
        triage = f"/complaints/{b['complaintNo']}/triage"
        await call(api, "POST", W, triage, WATER_OFFICER, {"action": "LINK", "complaintNo": b["complaintNo"]}, expect=400)
        await call(api, "POST", W, triage, WATER_OFFICER, {"action": "LINK", "complaintNo": a["complaintNo"]})
        await call(api, "POST", W, f"/complaints/{b['complaintNo']}/actions", CREW, {"action": "START", "remark": "Going there"}, expect=400)
        await call(api, "POST", W, f"/complaints/{a['complaintNo']}/actions", CREW, {"action": "CLOSE", "remark": "Meter changed", "photoRef": await water_photo(api)}, expect=400)
        await call(api, "POST", W, f"/complaints/{a['complaintNo']}/actions", CREW,
                   {"action": "CLOSE", "remark": "Meter changed", "photoRef": await water_photo(api), "latitude": full["latitude"], "longitude": full["longitude"]})
        assert (await call(api, "GET", W, f"/complaints/{b['complaintNo']}", WATER_OFFICER))["status"] == "CLOSED"

        # what it is decides the urgency; an emergency is flagged at once
        c = await call(api, "POST", W, "/complaints", CITIZEN, {"callCode": "LOW_PRESSURE", "source": "PORTAL", "wardId": conn["wardId"], "description": "Water smells bad", **AT})
        no = c["complaintNo"]
        await call(api, "POST", W, f"/complaints/{no}/triage", WATER_OFFICER, {"action": "SET_CALL", "callCode": "CONTAMINATED"})
        await call(api, "POST", W, f"/complaints/{no}/triage", WATER_OFFICER, {"action": "IDENTIFY", "consumerNo": "GWMC-W-00000000"}, expect=400)
        await call(api, "POST", W, f"/complaints/{no}/triage", WATER_OFFICER, {"action": "IDENTIFY", "consumerNo": conn["consumerNo"]})
        full = await call(api, "GET", W, f"/complaints/{no}", WATER_OFFICER)
        assert full["emergency"] and full["identifiedBy"] == "STAFF" and full["respondDueAt"]
        assert no in [x["complaintNo"] for x in (await call(api, "GET", W, "/complaints", WATER_OFFICER, emergency="true", limit=100))["items"]]
        # the citizen who complained to Water directly answers there
        await call(api, "POST", W, f"/complaints/{no}/actions", CREW, {"action": "CLOSE", "remark": "Line flushed", "photoRef": await water_photo(api), **AT})
        await call(api, "POST", W, f"/complaints/{no}/answer", ANITHA, {"fixed": True}, expect=404)
        await call(api, "POST", W, f"/complaints/{no}/answer", CITIZEN, {"fixed": False}, expect=400)
        await call(api, "POST", W, f"/complaints/{no}/answer", CITIZEN, {"fixed": False, "remark": "It still smells"})
        full = await call(api, "GET", W, f"/complaints/{no}", CITIZEN)
        assert full["status"] == "OPEN" and "priority" not in full
        await call(api, "POST", W, f"/complaints/{no}/actions", WATER_OFFICER, {"action": "CLOSE", "remark": "Flushed again", "photoRef": await water_photo(api), **AT})
        await call(api, "POST", W, f"/complaints/{no}/answer", CITIZEN, {"fixed": True})
        assert (await call(api, "GET", W, f"/complaints/{no}", CITIZEN))["answer"] == "FIXED"

        # crews: a crew off duty gets nothing by itself
        opts = await call(api, "GET", W, "/crew-options", WATER_OFFICER)
        assert CREW in [p["username"] for p in opts["people"]] and "TANKER" in [s["code"] for s in opts["skills"]]
        local = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
        crew = {"name": "Tanker crew", "leadUsername": SEWER, "skills": ["TANKER"], "wardIds": [conn["wardId"]], "weekdays": [(local.weekday() + 3) % 7]}
        await call(api, "POST", W, "/crews", CREW, crew, expect=403)
        await call(api, "POST", W, "/crews", WATER_OFFICER, {**crew, "skills": ["FLYING"]}, expect=400)
        made = await call(api, "POST", W, "/crews", WATER_OFFICER, crew)
        await call(api, "POST", W, "/crews", WATER_OFFICER, crew, expect=409)
        pipes = next(k for k in (await call(api, "GET", W, "/crews", WATER_OFFICER))["items"] if k["name"] == "Pipes and supply crew")
        rest = {k: pipes[k] for k in ("name", "leadUsername", "members", "wardIds", "weekdays", "startsAt", "endsAt")}
        await call(api, "PUT", W, f"/crews/{pipes['id']}", WATER_OFFICER, {**rest, "skills": ["NETWORK", "QUALITY", "METER"]})
        tank = {"callCode": "TANKER", "source": "PORTAL", "wardId": conn["wardId"], "description": "Please send a tanker for a function"}
        assert not made["onDuty"] and (await call(api, "POST", W, "/complaints", CITIZEN, tank))["crewName"] is None
        await call(api, "PUT", W, f"/crews/{made['id']}", WATER_OFFICER, {**crew, "weekdays": list(range(7))})
        assert (await call(api, "POST", W, "/complaints", CITIZEN, tank))["assignedTo"] == SEWER
        # the table itself
        meter = next(t for t in types["items"] if t["code"] == "METER")
        change = {k: meter[k] for k in ("priority", "resolveHours", "skill", "onSite")}
        await call(api, "PUT", W, "/call-types/METER", CREW, change, expect=403)
        await call(api, "PUT", W, "/call-types/METER", WATER_OFFICER, {**change, "respondHours": 100, "resolveHours": 48}, expect=400)
        assert (await call(api, "PUT", W, "/call-types/METER", WATER_OFFICER, {**change, "resolveHours": 48}))["resolveHours"] == 48
    run(steps)


def test_an_area_incident_answers_every_caller(run):  # WTR-FR-030, GRV-FR-014
    async def steps(api):
        await ready(api)
        ward = next(w for w in (await api.get("/me", CITIZEN))["wards"] if w["wardNumber"] == 22)["wardId"]
        here = {"latitude": None, "longitude": None, "wardId": ward, "categoryCode": "NO_WATER"}
        nos = [await file(api, f"No water in the whole colony since {h} this morning.", user=u, **here) for h, u in ((5, CITIZEN), (6, ANITHA), (7, CITIZEN))]
        refs = [(await api.get(f"/tickets/{n}", NODAL))["handoff"]["ref"] for n in nos]
        hint = next(g for g in await call(api, "GET", W, "/incidents/suggested", WATER_OFFICER) if g["wardNumber"] == 22 and g["callCode"] == "NO_SUPPLY")
        assert set(refs) <= set(hint["complaintNos"]) and hint["calls"] >= 3
        body = {"callCode": "MAIN_BURST", "title": "Main pipe burst near the court", "wardIds": [ward], "etaAt": when(6), "note": "Tankers are on the way.", "complaintNos": refs}
        await call(api, "POST", W, "/incidents", CREW, body, expect=403)
        await call(api, "POST", W, "/incidents", WATER_OFFICER, {**body, "etaAt": when(-1)}, expect=400)
        made = await call(api, "POST", W, "/incidents", WATER_OFFICER, body)
        inc = made["incidentNo"]
        assert made["joined"] >= 3 and made["told"] >= 5  # everyone connected in the ward, and those who called

        # agents and citizens see it before they file; a new caller joins it and hears so at once
        seen = await api.get("/area-incidents", CALL, wardId=ward, categoryCode="NO_WATER")
        assert [i["ref"] for i in seen] == [inc] and seen[0]["title"] == body["title"]
        assert await api.get("/area-incidents", CITIZEN, wardId=ward, categoryCode="GARBAGE") == []
        assert await api.get("/area-incidents", CITIZEN) == []
        late = await file(api, "Water has not come today in our street.", user=ANITHA, **here)
        t = await api.get(f"/tickets/{late}", ANITHA)
        assert t["handoff"]["incidentNo"] == inc and step(t, "AREA_PROBLEM") and t["areaIncidents"][0]["ref"] == inc
        assert "already known" in next(m for m in await messages(api, late) if m["template"] == "REGISTERED")["messageEn"]

        # an update with a new time, one call that was something else, and the end
        await call(api, "POST", W, f"/incidents/{inc}/updates", WATER_OFFICER, {"note": "Pipe reached; welding now.", "etaAt": when(9)})
        await call(api, "DELETE", W, f"/incidents/{inc}/calls/{refs[2]}", WATER_OFFICER)
        await call(api, "POST", W, f"/incidents/{inc}/close", WATER_OFFICER, {"cause": "Old joint", "note": "Supply is back"}, expect=422)
        done = await call(api, "POST", W, f"/incidents/{inc}/close", WATER_OFFICER, {"cause": "Old joint gave way", "note": "Pipe welded, supply is back.", "photoRef": await water_photo(api)})
        assert done["closed"] >= 3
        report = await call(api, "GET", W, f"/incidents/{inc}", WATER_OFFICER)
        assert report["status"] == "CLOSED" and report["cause"] == "Old joint gave way" and report["withinFirstEta"] and [u["kind"] for u in report["updates"]] == ["RAISED", "UPDATE", "CLOSED"]
        assert (await api.get(f"/tickets/{nos[0]}", CITIZEN))["status"] == (await api.get(f"/tickets/{late}", ANITHA))["status"] == "RESOLVED"
        assert (await api.get(f"/tickets/{nos[2]}", CITIZEN))["status"] != "RESOLVED"
        assert await api.get("/area-incidents", CITIZEN, wardId=ward) == []
        # one message each: the raising, the update and the closing reach a mobile once
        from app.db.session import AsyncSessionLocal
        from app.db.water_models import WaterNotification as N
        async with AsyncSessionLocal() as db:
            most = await db.scalar(select(func.count()).where(N.ref_no == inc, N.template == "INCIDENT_CLOSED").group_by(N.recipient).order_by(func.count().desc()).limit(1))
        assert most == 1
        assert (await call(api, "GET", W, "/incidents", COMMISSIONER, search="burst", status="CLOSED"))["total"] == 1
    run(steps)


def test_property_tax_takes_its_complaints_and_answers(run):  # PTX-FR-031, GRV-FR-011
    async def steps(api):
        await ready(api)
        props = (await call(api, "GET", P, "/properties", REVENUE, limit=3))["items"]
        upin, other = props[0]["upin"], props[1]["upin"]
        from app.db.ptx_models import PtxCitizenLink, PtxProperty
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:  # the citizen has more than one property on the account
            for p in (await db.execute(select(PtxProperty).where(PtxProperty.upin.in_([x["upin"] for x in props])))).scalars().all():
                if not await db.scalar(select(PtxCitizenLink.id).where(PtxCitizenLink.property_id == p.id, PtxCitizenLink.username == CITIZEN)):
                    db.add(PtxCitizenLink(tenant_id=p.tenant_id, username=CITIZEN, property_id=p.id, mobile_number="9848022331"))
            await db.commit()
        text = "The tax bill is much more than last year for the same house."
        # no number, and more than one property on the account: it waits here for the number
        no = await file(api, text, user=CITIZEN, categoryCode="TAX_BILL")
        t = await api.get(f"/tickets/{no}", NODAL)
        assert t["handoff"]["status"] == "NEEDS_NUMBER" and t["handoff"]["numberName"] == "property number" and t["can"]["handOver"]
        assert (await api.get(f"/tickets/{no}", CITIZEN))["handoff"] is None
        assert no in [x["ticketNo"] for x in (await api.get("/tickets", NODAL, handoff="NEEDS_NUMBER", limit=100))["items"]]
        await api.act(no, NODAL, expect=400, action="HAND_OVER")
        await api.act(no, NODAL, expect=400, action="HAND_OVER", subjectNo="GWMC-P-99999999")
        await api.act(no, NODAL, action="HAND_OVER", subjectNo=upin)
        t = await api.get(f"/tickets/{no}", NODAL)
        ref = t["handoff"]["ref"]
        c = await call(api, "GET", P, f"/complaints/{ref}", REVENUE)
        assert c["upin"] == upin and c["category"] == "WRONG_AMOUNT" and c["ticketNos"] == [no] and c["channel"] == "GRIEVANCE" and c["dueAt"] <= t["slaDueAt"]
        # a second one about the same bill goes to the same record: one answer for both
        two = (await api.post("/tickets", {"categoryCode": "TAX_BILL", "description": f"Property {upin}: the amount is wrong", "wardId": t["wardId"], "channel": "PORTAL"}, ANITHA))["ticketNo"]
        assert (await api.get(f"/tickets/{two}", NODAL))["handoff"]["ref"] == ref
        await call(api, "POST", P, f"/complaints/{ref}/actions", REVENUE, {"action": "START", "remark": "Checking the area"})
        assert {(await api.get(f"/tickets/{n}", NODAL))["status"] for n in (no, two)} == {"IN_PROGRESS"}
        reply = "The floor area was counted twice. The bill is corrected."
        await call(api, "POST", P, f"/complaints/{ref}/actions", REVENUE, {"action": "RESOLVE", "remark": reply, "outcome": "ACTION_TAKEN"})
        mine = await api.get(f"/tickets/{no}", CITIZEN)
        assert mine["status"] == "RESOLVED" and mine["resolutionRemark"] == f"Action taken. {reply}"
        assert (await api.get(f"/tickets/{two}", ANITHA))["status"] == "RESOLVED"
        # not satisfied: it opens again in Property Tax, not a new one
        await call(api, "POST", P, f"/complaints/{ref}/actions", REVENUE, {"action": "REOPEN", "remark": "Again"}, expect=400)
        await api.post(f"/tickets/{no}/reopen", {"reason": "The new bill is the same"}, CITIZEN)
        c = await call(api, "GET", P, f"/complaints/{ref}", REVENUE)
        assert c["status"] == "OPEN" and c["ticketNos"] == [no, two]

        # the sub-category decides what it is there; what is not Property Tax's comes back
        no = await file(api, f"Our bill has not come this year, property {other}", user=ANITHA, categoryCode="TAX_BILL", subcategoryCode="NOT_RECEIVED")
        ref = (await api.get(f"/tickets/{no}", NODAL))["handoff"]["ref"]
        assert (await call(api, "GET", P, f"/complaints/{ref}", REVENUE))["category"] == "BILL_NOT_RECEIVED"
        await call(api, "POST", P, f"/complaints/{ref}/actions", REVENUE, {"action": "RETURN", "remark": "This is about the water bill"})
        t = await api.get(f"/tickets/{no}", NODAL)
        assert t["handoff"]["status"] == "RETURNED" and t["assignedTo"] == REVENUE and t["status"] == "ASSIGNED"
        # it moves on to Water, as a bill question settled at the desk
        await api.act(no, NODAL, action="TRANSFER", departmentCode="WATER", categoryCode="WATER_BILL", remark="It is the water bill")
        t = await api.get(f"/tickets/{no}", NODAL)
        assert t["handoff"]["moduleCode"] == "WTR" and t["assignedTo"] == WATER_OFFICER
        act = f"/complaints/{t['handoff']['ref']}/actions"
        await call(api, "POST", W, act, WATER_OFFICER, {"action": "CLOSE", "remark": "Bill printed and sent again", "photoRef": await water_photo(api, WATER_OFFICER)})
        assert (await api.get(f"/tickets/{no}", ANITHA))["status"] == "RESOLVED"
    run(steps)
