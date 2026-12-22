"""
End-to-end test of Module 3 (Grievance core) against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/grv -q

The app is started in-process (lifespan runs every seed, including the grievance demo), then each grievance flow is driven
through the HTTP API with real sign-ins: citizen filing with automatic classification and ward lookup, counter and call
centre filing with a one-time code, repeats and joining, field resolution with photo proof, rating, quality check,
reopening, transfer, VIP priority, extra time, escalation, automatic closing, who sees what, and the dashboard.
"""
import asyncio
import base64
import datetime
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="grv-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/grv.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["GRV_STORAGE_DIR"] = os.path.join(_TMP, "grv-storage")
os.environ["ENVIRONMENT"] = "development"
os.environ["GRV_AUTO_JOBS"] = "0"

import httpx  # noqa: E402

from app.main import app  # noqa: E402

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
G = "/api/v1/grv"

NODAL = "grievance.officer@gwmc.gov.in"
CALL = "call.centre@gwmc.gov.in"
HEALTH = "health.officer@gwmc.gov.in"
SANITARY = "sanitary.inspector@gwmc.gov.in"
EE = "ee.engineering@gwmc.gov.in"
AE_ROADS = "ae.roads@gwmc.gov.in"
AE_ELEC = "ae.electrical@gwmc.gov.in"
WATER_OFFICER = "water.officer@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
CSC = "csc.operator@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"
ANITHA = "anitha@citizen.in"
PASSWORDS = {CITIZEN: "Citizen@123", ANITHA: "Demo@123", WATER_OFFICER: "Water@123", COMMISSIONER: "Water@123", CSC: "Water@123"}
WARD14 = (17.9812, 79.5982)  # the Water demo's ward 14 centre; the City Map draws ward outlines around the demo records


class Api:
    def __init__(self, client: httpx.AsyncClient):
        self.c = client
        self.tokens = {}

    async def login(self, user: str) -> None:
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS.get(user, "Grievance@123")})
        assert r.status_code == 200, f"{user}: {r.text}"
        self.tokens[user] = r.json()["accessToken"]

    def h(self, user):
        return {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}

    async def get(self, path, user, expect=200, **params):
        r = await self.c.get(G + path, headers=self.h(user), params=params)
        assert r.status_code == expect, f"GET {path} as {user} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, body, user, expect=(200, 201)):
        r = await self.c.post(G + path, headers=self.h(user), json=body)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"POST {path} as {user} -> {r.status_code}: {r.text}"
        return r.json()

    async def put(self, path, body, user, expect=200):
        r = await self.c.put(G + path, headers=self.h(user), json=body)
        assert r.status_code == expect, f"PUT {path} as {user} -> {r.status_code}: {r.text}"
        return r.json()

    async def act(self, no, user, expect=(200,), **body):
        return await self.post(f"/tickets/{no}/actions", body, user, expect)


async def backdate(ticket_no: str, **fields) -> None:
    """Moves a ticket's dates, as if time had passed."""
    from sqlalchemy import select
    from app.db.grv_models import GrvTicket
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        t = await s.scalar(select(GrvTicket).where(GrvTicket.ticket_no == ticket_no))
        for k, v in fields.items():
            setattr(t, k, v)
        await s.commit()


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for u in (NODAL, CALL, HEALTH, SANITARY, EE, AE_ROADS, AE_ELEC, WATER_OFFICER, COMMISSIONER, CSC, CITIZEN, ANITHA):
                await api.login(u)

            # ---- the seed: departments, kinds, and demo complaints in every state ----------------------------
            me = await api.get("/me", NODAL)
            assert {"extension.decide", "audit.do", "ticket.reject", "settings.manage"} <= set(me["permissions"])
            assert len(me["departments"]) == 7 and me["cityWide"] and len(me["wards"]) >= 5
            assert me["departments"][0]["officer"] and "categories" in me["departments"][0]
            field_me = await api.get("/me", SANITARY)
            assert field_me["fieldOf"] == ["SANITATION"] and "ticket.work" in field_me["permissions"]
            assert "ticket.reject" not in field_me["permissions"] and not field_me["cityWide"]
            citizen_me = await api.get("/me", CITIZEN)
            assert citizen_me["isCitizen"] and "officer" not in citizen_me["departments"][0]
            demo = await api.get("/tickets", NODAL, limit=100)
            states = {t["status"] for t in demo["items"]}
            assert demo["total"] >= 28 and {"ASSIGNED", "IN_PROGRESS", "CLOSED", "MERGED", "REOPENED", "REJECTED"} <= states, states
            assert any(t["escalationLevel"] for t in demo["items"]), "late demo complaints are escalated at start-up"
            assert any(t["closeReason"] == "NO_RESPONSE" for t in demo["items"])
            assert (await api.get("/extensions", NODAL))["total"] >= 1
            assert (await api.get("/tickets", NODAL, audit="DUE"))["total"] >= 2  # rated 2 or lower

            # ---- a citizen files with no category: the words and the location decide (G01, G03, G06) -------------
            lat, lng = WARD14[0] + 0.0003, WARD14[1] + 0.0002
            mine = await api.post("/tickets", {"description": "Garbage heap near my gate has not been collected for four days.",
                                               "latitude": lat, "longitude": lng, "address": "2-4-125, Postal Colony",
                                               "channel": "WALK_IN"}, CITIZEN)
            no = mine["ticketNo"]
            assert no.startswith("GWMC-G-") and mine["channel"] == "PORTAL"  # a citizen cannot claim a counter channel
            assert mine["categoryCode"] == "GARBAGE" and mine["departmentCode"] == "SANITATION" and mine["wardNumber"] == 14
            assert mine["status"] == "ASSIGNED" and "assignedTo" not in mine and mine["assignedToName"] == "G. Mallesh"
            assert mine["identityMethod"] == "ACCOUNT" and mine["hoursLeft"] > 0
            staff_view = await api.get(f"/tickets/{no}", NODAL)
            assert staff_view["assignedTo"] == SANITARY and staff_view["autoClassified"] and staff_view["wardSource"] in ("MAP", "NEAREST")
            assert any(e["action"] == "CLASSIFIED" and e["internal"] for e in staff_view["timeline"])
            citizen_view = await api.get(f"/tickets/{no}", CITIZEN)
            assert not any(e["internal"] for e in citizen_view["timeline"]) and citizen_view["can"]["rate"] is False
            await api.get(f"/tickets/{no}", ANITHA, expect=404)  # another citizen's complaint is not found
            await api.get(f"/tickets/{no}", AE_ELEC, expect=404)  # nor is another department's
            listed = await api.get("/tickets", CITIZEN, view="open")
            assert no in [t["ticketNo"] for t in listed["items"]] and all("assignedTo" not in t for t in listed["items"])
            similar = await api.get("/tickets/similar", ANITHA, categoryCode="GARBAGE", latitude=lat, longitude=lng, text="garbage")
            assert no in [s["ticketNo"] for s in similar] and "complainantName" not in similar[0]
            await api.post("/tickets", {"description": "Something is wrong somewhere in the city"}, CITIZEN, expect=400)  # no place

            # ---- counter and call centre: name, mobile, one-time code (G02) --------------------------------------
            await api.post("/tickets", {"channel": "WALK_IN", "description": "Street light near the temple is off", "wardId": mine["wardId"]},
                           CSC, expect=400)  # no name
            sent = await api.post("/verify/send", {"mobile": "9000099001"}, CALL)
            assert sent["sent"] and len(sent["devCode"]) == 6
            await api.post("/verify/check", {"mobile": "9000099001", "code": "000000" if sent["devCode"] != "000000" else "111111"}, CALL, expect=400)
            token = (await api.post("/verify/check", {"mobile": "9000099001", "code": sent["devCode"]}, CALL))["verificationToken"]
            body = {"channel": "CALL_CENTRE", "complainantName": "B. Saidulu", "mobile": "9000099001", "verificationToken": token,
                    "description": "Garbage pile at the gate of 2-4-125 not collected, dogs spreading it.", "categoryCode": "GARBAGE",
                    "latitude": lat + 0.0002, "longitude": lng}
            dup = await api.post("/tickets", body, CALL)
            assert dup["mobileVerified"] and dup["identityMethod"] == "OTP"
            assert no in [d["ticketNo"] for d in dup["possibleDuplicates"]] and dup["possibleDuplicateOf"] == no  # G07
            await api.post("/tickets", {**body, "description": "Another garbage problem in the same lane today"}, CALL, expect=400)  # token used
            log = await api.get("/notifications", NODAL, search="9000099001")
            assert not any(sent["devCode"] in n["messageEn"] for n in log["items"])  # the code itself is never logged

            # ---- the repeat is joined to the first (G07) ----------------------------------------------------------
            await api.act(dup["ticketNo"], AE_ROADS, expect=404, action="MERGE", intoTicketNo=no)  # another department cannot see it
            await api.act(dup["ticketNo"], HEALTH, action="MERGE", intoTicketNo=no, remark="Same heap")
            parent = await api.get(f"/tickets/{no}", HEALTH)
            assert [j["ticketNo"] for j in parent["joined"]] == [dup["ticketNo"]]
            assert (await api.get(f"/tickets/{dup['ticketNo']}", NODAL))["status"] == "MERGED"

            # ---- field resolution needs a photo (G10, G11) ---------------------------------------------------------
            r = await client.post(G + "/uploads", headers=api.h(SANITARY), files={"file": ("proof.png", PNG, "image/png")})
            assert r.status_code == 201, r.text
            photo = r.json()["ref"]
            await api.act(no, AE_ELEC, expect=404, action="START")
            await api.act(no, SANITARY, expect=400, action="START", remark="At the spot")  # no photo from before the work
            await api.act(no, SANITARY, action="START", remark="At the spot", photoRef=photo, latitude=lat, longitude=lng)
            await api.act(no, SANITARY, expect=400, action="RESOLVE", remark="Heap cleared")
            await api.act(no, SANITARY, action="RESOLVE", remark="Heap cleared and area swept", photoRef=photo, latitude=lat, longitude=lng)
            done = await api.get(f"/tickets/{no}", CITIZEN)
            assert done["status"] == "RESOLVED" and done["resolvedWithinSla"] and done["can"]["rate"] and done["can"]["reopen"]
            texts = [n["template"] for n in (await api.get("/notifications", NODAL, search=no, limit=100))["items"]]
            assert {"REGISTERED", "STARTED", "RESOLVED"} <= set(texts)
            joined_msgs = await api.get("/notifications", NODAL, search=dup["ticketNo"])
            assert "RESOLVED_JOINED" in [n["template"] for n in joined_msgs["items"]]  # the joined complainant hears too

            # ---- a low rating calls for a quality check; a failed check reopens it (G16, G17) ---------------------
            await api.post(f"/tickets/{no}/feedback", {"level": "UNHAPPY", "comment": "Only half cleared"}, ANITHA, expect=404)
            await api.post(f"/tickets/{no}/feedback", {"level": "UNHAPPY", "comment": "Only half cleared"}, CITIZEN)
            rated = await api.get(f"/tickets/{no}", NODAL)
            assert rated["status"] == "CLOSED" and rated["auditStatus"] == "DUE" and rated["can"]["audit"]
            await api.post(f"/tickets/{no}/audit", {"method": "VISIT", "result": "FAILED", "remark": "Half the heap still there"}, SANITARY, expect=403)
            await api.post(f"/tickets/{no}/audit", {"method": "VISIT", "result": "FAILED", "remark": "Half the heap still there"}, NODAL)
            back = await api.get(f"/tickets/{no}", NODAL)
            assert back["status"] == "REOPENED" and back["assignedTo"] == HEALTH and back["reopenCount"] == 1  # one level up
            assert back["auditStatus"] == "FAILED" and back["happiness"] is None and back["hoursLeft"] > 0

            # ---- the citizen reopens within the window, then is happy (G14) ---------------------------------------
            await api.act(no, HEALTH, action="START", photoRef=photo, latitude=lat, longitude=lng)
            await api.act(no, HEALTH, action="RESOLVE", remark="Rest of the heap removed", photoRef=photo, latitude=lat, longitude=lng)
            await api.post(f"/tickets/{no}/reopen", {"reason": "They left the bags at the corner"}, CITIZEN)
            assert (await api.get(f"/tickets/{no}", CITIZEN))["reopenCount"] == 2
            await api.act(no, NODAL, action="START", photoRef=photo, latitude=lat, longitude=lng)
            await api.act(no, NODAL, action="RESOLVE", remark="Bags taken away", photoRef=photo, latitude=lat, longitude=lng)
            await api.post(f"/tickets/{no}/feedback", {"level": "HAPPY"}, CITIZEN)
            assert (await api.get(f"/tickets/{no}", CITIZEN))["status"] == "CLOSED"
            await api.post(f"/tickets/{no}/feedback", {"level": "NEUTRAL"}, CITIZEN, expect=400)

            # ---- transfer to the right department (G12), VIP priority (G08) ---------------------------------------
            wrong = await api.post("/tickets", {"channel": "WALK_IN", "complainantName": "S. Ramulu", "mobile": "9000099002",
                                                "categoryCode": "DRAIN_BLOCK", "wardId": mine["wardId"], "idSeen": True,
                                                "description": "The drain cover slab in front of the school is broken and open."}, CSC)
            assert wrong["departmentCode"] == "SANITATION" and wrong["identityMethod"] == "ID_SEEN"
            await api.act(wrong["ticketNo"], SANITARY, expect=403, action="TRANSFER", departmentCode="ENGINEERING", remark="Engineering job")
            await api.act(wrong["ticketNo"], HEALTH, expect=400, action="TRANSFER", departmentCode="ENGINEERING", categoryCode="NO_WATER",
                          remark="Engineering job")
            await api.act(wrong["ticketNo"], HEALTH, action="TRANSFER", departmentCode="ENGINEERING", categoryCode="FOOTPATH",
                          remark="Slab repair is an engineering job")
            moved = await api.get(f"/tickets/{wrong['ticketNo']}", EE)
            assert moved["departmentCode"] == "ENGINEERING" and moved["assignedTo"] == AE_ROADS and moved["can"]["transfer"]
            await api.get(f"/tickets/{wrong['ticketNo']}", HEALTH, expect=404)  # once sent on, it is the other department's
            due_before = moved["slaDueAt"]
            await api.act(wrong["ticketNo"], EE, expect=400, action="SET_PRIORITY", isVip=True)  # who referred it?
            await api.act(wrong["ticketNo"], EE, action="SET_PRIORITY", isVip=True, vipReference="Ward 14 councillor")
            vip = await api.get(f"/tickets/{wrong['ticketNo']}", EE)
            assert vip["isVip"] and vip["priority"] == "URGENT" and vip["slaDueAt"] < due_before
            await api.act(wrong["ticketNo"], AE_ROADS, expect=403, action="SET_PRIORITY", priority="NORMAL")

            # ---- extra time (G13) ------------------------------------------------------------------------------------
            ext = await api.post(f"/tickets/{wrong['ticketNo']}/extensions", {"hours": 24, "reason": "Precast slab on order"}, AE_ROADS)
            await api.post(f"/tickets/{wrong['ticketNo']}/extensions", {"hours": 24, "reason": "Asking again"}, AE_ROADS, expect=409)
            await api.post(f"/extensions/{ext['id']}/decide", {"decision": "APPROVE"}, AE_ROADS, expect=403)
            decided = await api.post(f"/extensions/{ext['id']}/decide", {"decision": "APPROVE", "remark": "ok"}, NODAL)
            later = await api.get(f"/tickets/{wrong['ticketNo']}", EE)
            assert decided["status"] == "APPROVED" and later["extensionHours"] == 24 and later["slaDueAt"] > vip["slaDueAt"]
            await api.post(f"/tickets/{wrong['ticketNo']}/extensions", {"hours": 500, "reason": "A long time please"}, AE_ROADS, expect=400)

            # ---- escalation and automatic closing (G15) -------------------------------------------------------------
            now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            await backdate(wrong["ticketNo"], sla_due_at=now - datetime.timedelta(hours=40), escalation_level=0, escalated_to=None)
            await api.post("/jobs/run", {}, SANITARY, expect=403)
            ran = await api.post("/jobs/run", {}, NODAL)
            esc = await api.get(f"/tickets/{wrong['ticketNo']}", NODAL)
            assert ran["escalated"] >= 1 and esc["escalationLevel"] >= 2 and esc["escalatedTo"] in (NODAL, COMMISSIONER)
            assert esc["late"] and any(e["action"] == "ESCALATED" for e in esc["timeline"])
            again = await api.post("/jobs/run", {}, NODAL)  # nothing new to do a second time
            assert (await api.get(f"/tickets/{wrong['ticketNo']}", NODAL))["escalationLevel"] == esc["escalationLevel"]
            assert again["escalated"] == 0
            # escalated tickets are visible to the person they went to
            assert esc["ticketNo"] in [t["ticketNo"] for t in (await api.get("/tickets", COMMISSIONER, view="late", limit=100))["items"]]
            await api.act(wrong["ticketNo"], AE_ROADS, action="START", photoRef=photo, latitude=lat, longitude=lng)
            await api.act(wrong["ticketNo"], AE_ROADS, action="RESOLVE", remark="Slab replaced", photoRef=photo, latitude=lat, longitude=lng)
            await backdate(wrong["ticketNo"], resolved_at=now - datetime.timedelta(days=10))
            await api.post("/jobs/run", {}, COMMISSIONER)
            closed = await api.get(f"/tickets/{wrong['ticketNo']}", NODAL)
            assert closed["status"] == "CLOSED" and closed["closeReason"] == "NO_RESPONSE" and closed["resolvedWithinSla"] is False

            # ---- closing without action is the grievance cell's call ---------------------------------------------------
            other = await api.post("/tickets", {"description": "I want a new bus route to my colony from the station.",
                                                "wardId": mine["wardId"]}, CITIZEN)
            assert other["categoryCode"] == "OTHER" and other["departmentCode"] == "GENERAL"
            # once it is late and moves up, the citizen sees that it moved up but not to whom
            dry = await api.post("/tickets", {"categoryCode": "NO_WATER", "description": "No water in our lane since this morning at all.",
                                              "wardId": mine["wardId"]}, CITIZEN)
            await backdate(dry["ticketNo"], sla_due_at=now - datetime.timedelta(hours=5), escalation_level=0, escalated_to=None)
            await api.post("/jobs/run", {}, NODAL)
            seen = await api.get(f"/tickets/{dry['ticketNo']}", CITIZEN)
            moved = [e for e in seen["timeline"] if e["action"] == "ESCALATED"]
            assert moved and all("@" not in (e["remark"] or "") for e in seen["timeline"]), seen["timeline"]
            staff_seen = await api.get(f"/tickets/{dry['ticketNo']}", NODAL)
            assert any("@" in (e["remark"] or "") for e in staff_seen["timeline"] if e["action"] == "ESCALATED")
            await api.act(other["ticketNo"], HEALTH, expect=404, action="REJECT", remark="Not a city service at all")
            await api.act(other["ticketNo"], NODAL, expect=400, action="REJECT", remark="No")
            await api.act(other["ticketNo"], NODAL, action="REJECT", remark="Bus routes are run by the state transport corporation (TSRTC).")
            rejected = await api.get(f"/tickets/{other['ticketNo']}", CITIZEN)
            assert rejected["status"] == "REJECTED" and rejected["can"]["reopen"]

            # ---- who sees what, lists and paging ------------------------------------------------------------------------
            water_list = await api.get("/tickets", WATER_OFFICER, limit=100)
            assert water_list["items"] and {t["departmentCode"] for t in water_list["items"]} == {"WATER"}
            csc_list = await api.get("/tickets", CSC, limit=100)
            assert all(t["createdBy"] == CSC for t in csc_list["items"])
            page1 = await api.get("/tickets", NODAL, limit=1)
            assert len(page1["items"]) == 1 and page1["total"] > 1
            assert (await api.get("/tickets", NODAL, search=no))["items"][0]["ticketNo"] == no
            assert (await api.get("/tickets", NODAL, view="late"))["total"] >= 1
            assert all(t["isVip"] for t in (await api.get("/tickets", NODAL, vip="true"))["items"])

            # ---- dashboard (G26) and the home page's work counts ----------------------------------------------------------
            dash = await api.get("/dashboard", NODAL)
            f = dash["figures"]
            assert dash["scope"] == "city" and f["open"] > 0 and f["late"] > 0 and f["resolved"] > 0 and f["happyPct"] is not None
            assert len(dash["trend"]) == 30 and sum(d["received"] for d in dash["trend"]) >= f["received"] - 1
            sanitation = next(d for d in dash["departments"] if d["code"] == "SANITATION")
            assert sanitation["resolved"] >= 1 and sanitation["withinLimitPct"] is not None
            assert dash["wards"] and all(w["received"] >= 0 for w in dash["wards"]) and dash["categories"]
            assert [r["level"] for r in dash["ratings"]] == ["HAPPY", "NEUTRAL", "UNHAPPY"] and sum(r["count"] for r in dash["ratings"]) == f["ratedCount"]
            water_dash = await api.get("/dashboard", WATER_OFFICER)
            assert water_dash["scope"] == "department" and {d["code"] for d in water_dash["departments"] if d["open"] or d["received"]} <= {"WATER"}
            await api.get("/dashboard", CITIZEN, expect=403)
            await api.get("/dashboard", SANITARY, expect=403)  # field staff work from their list
            work = await api.get("/dashboard/work", NODAL)
            assert {"extensions", "checks", "unassigned", "late", "mine"} <= set(work)
            assert "extensions" not in await api.get("/dashboard/work", SANITARY)

            # ---- settings belong to the grievance cell ---------------------------------------------------------------------
            await api.put("/settings/reopen.days", {"value": 3}, SANITARY, expect=403)
            await api.put("/settings/reopen.days", {"value": 3}, NODAL)
            assert next(s for s in await api.get("/settings", NODAL) if s["key"] == "reopen.days")["value"] == 3
            await api.put("/settings/reopen.days", {"value": "three"}, NODAL, expect=400)
            r = await client.patch(G + "/categories/GARBAGE", headers=api.h(NODAL), json={"slaHours": 12})
            assert r.status_code == 200 and r.json()["slaHours"] == 12
            r = await client.patch(G + "/departments/SANITATION", headers=api.h(NODAL), json={"fieldUsernames": ["nobody@x.in"]})
            assert r.status_code == 400


def test_grievance_end_to_end():
    asyncio.run(scenario())


if __name__ == "__main__":
    import time
    t0 = time.time()
    test_grievance_end_to_end()
    print(f"PASS test_grievance_end_to_end {time.time() - t0:.0f} s")
