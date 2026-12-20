"""
End-to-end test of Right to Information (GRV-G20..G26) against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_rti_e2e.py -q

The app is started in-process (lifespan runs every seed, including the RTI units, the Section 4 register and the demo
applications), then each RTI flow is driven through the HTTP API with real sign-ins: online application with the fee through
the stand-in gateway, counter application with cash, below-poverty-line exemption, life or liberty, routing by words and by
hand, fee for copies pausing the clock, reply with grounds and documents, deemed refusal, transfer to another authority,
first appeal with hearing, extension and order, second appeal through the Commission stand-in, the disclosure register,
RTI units, who sees what, the home counts and the dashboard.
"""
import asyncio
import datetime
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="rti-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/rti.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["GRV_STORAGE_DIR"] = os.path.join(_TMP, "grv-storage")
os.environ["ENVIRONMENT"] = "development"
os.environ["GRV_AUTO_JOBS"] = "0"

import httpx  # noqa: E402

from app.main import app  # noqa: E402

G = "/api/v1/grv"
R = "/rti"
NODAL = "grievance.officer@gwmc.gov.in"
APPELLATE = "addl.commissioner@gwmc.gov.in"
HEALTH = "health.officer@gwmc.gov.in"
EE = "ee.engineering@gwmc.gov.in"
WATER_OFFICER = "water.officer@gwmc.gov.in"
CSC = "csc.operator@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"
ANITHA = "anitha@citizen.in"
PASSWORDS = {CITIZEN: "Citizen@123", ANITHA: "Demo@123", WATER_OFFICER: "Water@123", CSC: "Water@123"}
PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
HOME = "H.No 2-4-118, Subedari, Hanamkonda, Warangal 506001"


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

    async def patch(self, path, body, user, expect=200):
        r = await self.c.patch(G + path, headers=self.h(user), json=body)
        assert r.status_code == expect, f"PATCH {path} as {user} -> {r.status_code}: {r.text}"
        return r.json()

    async def act(self, no, user, expect=(200,), **body):
        return await self.post(f"{R}/applications/{no}/actions", body, user, expect)

    async def appeal_act(self, no, user, expect=(200,), **body):
        return await self.post(f"{R}/appeals/{no}/actions", body, user, expect)


async def backdate(rti_no: str, **days_ago) -> None:
    """Moves an application's dates back by the given days, as if time had passed."""
    from sqlalchemy import select
    from app.db.grv_models import GrvRtiApplication
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        a = await s.scalar(select(GrvRtiApplication).where(GrvRtiApplication.rti_no == rti_no))
        for k, v in days_ago.items():
            setattr(a, k, getattr(a, k) - datetime.timedelta(days=v))
        await s.commit()


async def messages(rti_no: str):
    from sqlalchemy import select
    from app.db.grv_models import GrvNotification
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(GrvNotification).where(GrvNotification.ticket_no == rti_no))).scalars().all()


def days_until(iso: str) -> float:
    return (datetime.datetime.fromisoformat(iso) - datetime.datetime.utcnow()).total_seconds() / 86400


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for u in (NODAL, APPELLATE, HEALTH, EE, WATER_OFFICER, CSC, CITIZEN, ANITHA):
                await api.login(u)

            # ---- the seed: units, the register, demo applications in every state --------------------------
            setup = await api.get(f"{R}/setup", NODAL)
            assert len(setup["units"]) == 6 and setup["fees"]["application"] == 10 and setup["time"]["replyDays"] == 30
            assert setup["units"][0]["pio"]["username"] == NODAL and setup["units"][0]["appellate"]["username"] == APPELLATE
            citizen_setup = await api.get(f"{R}/setup", CITIZEN)
            assert "pio" not in citizen_setup["units"][0] and citizen_setup["units"][0]["pioName"]
            demo = await api.get(f"{R}/applications", NODAL, limit=100)
            states = {a["status"] for a in demo["items"]}
            assert demo["total"] >= 10 and {"FEE_DUE", "WITH_PIO", "COPY_FEE_DUE", "REPLIED", "TRANSFERRED"} <= states, states
            assert any(a["deemedRefusal"] for a in demo["items"]) and any(a["lifeLiberty"] for a in demo["items"])
            sic = await api.get(f"{R}/appeals", NODAL, level=2)
            assert sic["total"] >= 1 and sic["items"][0]["sicReference"].startswith("SIC-SIM-")
            hearing = await api.get(f"{R}/appeals", APPELLATE, view="mine")
            assert any(p["status"] == "HEARING" for p in hearing["items"])
            doc = next(d for a in demo["items"] for d in a["documents"])
            r = await client.get(G + f"/uploads/{doc['ref']}", headers=api.h(ANITHA))
            assert r.status_code == 200 and r.content.startswith(b"%PDF")

            # ---- G20: applying online, paying through the stand-in gateway -----------------------------------
            await api.post(f"{R}/applications", {"applicantName": "Ravi Kumar", "address": HOME, "subject": "Tanker",
                                                 "information": "too short"}, CITIZEN, expect=422)
            a = await api.post(f"{R}/applications", {
                "applicantName": "Ravi Kumar", "address": HOME, "mobile": "9848022331", "subject": "Water tanker bills",
                "information": "Copies of the bills paid for water tanker trips to ward 14 in November 2026.",
            }, CITIZEN)
            no = a["rtiNo"]
            assert no.startswith("GWMC-RTI-") and a["status"] == "FEE_DUE" and a["feeAmount"] == 10 and a["unitCode"] == "WATER"
            assert a["dueAt"] is None and "pioUsername" not in a
            await api.post(f"{R}/applications/{no}/pay", {"kind": "APPLICATION", "mode": "CASH"}, CITIZEN, expect=403)
            await api.get(f"{R}/applications/{no}", ANITHA, expect=404)
            await api.get(f"{R}/applications/{no}", HEALTH, expect=404)
            a = await api.post(f"{R}/applications/{no}/pay", {"kind": "APPLICATION", "mode": "ONLINE"}, CITIZEN)
            assert a["status"] == "WITH_PIO" and a["feeReference"].startswith("SIM-PG-") and 29.9 < days_until(a["dueAt"]) <= 30
            await api.post(f"{R}/applications/{no}/pay", {"kind": "APPLICATION", "mode": "ONLINE"}, CITIZEN, expect=409)
            mine = await api.get(f"{R}/applications", WATER_OFFICER, view="mine")
            assert no in [x["rtiNo"] for x in mine["items"]]
            sms = [m for m in await messages(no) if m.channel == "SMS"]
            assert sms and all(m.recipient == "9848022331" and m.status == "LOGGED_STAND_IN" for m in sms)
            await api.act(no, CITIZEN, expect=403, action="REPLY", decision="GRANTED", remark="I answer myself here")

            # ---- counter: cash, assistant PIO's extra days, BPL, life or liberty -----------------------------
            c = await api.post(f"{R}/applications", {
                "channel": "WALK_IN", "applicantName": "S. Farooq", "address": "Ward 14, Subedari, Hanamkonda", "mobile": "9000011103",
                "subject": "Garbage vehicles", "information": "The list of garbage vehicles and their routes for ward 14.",
                "feeMode": "CASH"}, CSC)
            assert c["status"] == "WITH_PIO" and c["feeReference"].startswith("RCPT-") and c["unitCode"] == "HEALTH"
            assert c["receivedByApio"] and 34.9 < days_until(c["dueAt"]) <= 35
            await api.post(f"{R}/applications", {
                "channel": "WALK_IN", "applicantName": "G. Yellaiah", "address": "Ward 35, Gandhinagar, Warangal", "mobile": "9000011301",
                "subject": "Ration", "information": "The list of drains cleaned in ward 35 this month, with dates.", "isBpl": True}, CSC, expect=400)
            b = await api.post(f"{R}/applications", {
                "channel": "WALK_IN", "applicantName": "G. Yellaiah", "address": "Ward 35, Gandhinagar, Warangal", "mobile": "9000011301",
                "subject": "Drains cleaned", "information": "The list of drains cleaned in ward 35 this month, with dates.", "isBpl": True,
                "bplCardNo": "WAP-35-118204"}, CSC)
            assert b["feeStatus"] == "EXEMPT" and b["feeAmount"] == 0 and b["status"] == "WITH_PIO" and b["unitCode"] == "ENGINEERING"
            ll = await api.post(f"{R}/applications", {
                "channel": "WALK_IN", "applicantName": "B. Lakshmi", "address": "Ward 56, Hasanparthy, Warangal", "mobile": "9000011502",
                "subject": "Demolition", "information": "Whether a demolition order was passed for my house in ward 56.",
                "lifeLiberty": True, "unitCode": "PLANNING", "feeMode": "DEMAND_DRAFT"}, CSC, expect=400)
            ll = await api.post(f"{R}/applications", {
                "channel": "WALK_IN", "applicantName": "B. Lakshmi", "address": "Ward 56, Hasanparthy, Warangal", "mobile": "9000011502",
                "subject": "Demolition", "information": "Whether a demolition order was passed for my house in ward 56.",
                "lifeLiberty": True, "unitCode": "PLANNING", "feeMode": "CASH"}, CSC)
            assert 0.9 < days_until(ll["dueAt"]) * 24 / 48 <= 1.0

            # ---- G21: routing by hand ------------------------------------------------------------------------
            await api.act(no, WATER_OFFICER, expect=(400,), action="ROUTE", unitCode="WATER")
            d = await api.act(no, WATER_OFFICER, action="ROUTE", unitCode="ENGINEERING", remark="Tanker hire is an engineering contract")
            assert d["unitCode"] == "ENGINEERING" and d["pioUsername"] == EE
            await api.get(f"{R}/applications/{no}", WATER_OFFICER, expect=404)
            await api.act(no, HEALTH, expect=(404,), action="REPLY", decision="GRANTED", remark="Not my application at all")

            # ---- G22: copy fee pauses the clock; reply with grounds and documents ----------------------------
            due_before = d["dueAt"]
            d = await api.act(no, EE, action="ASK_COPY_FEE", pages=5)
            assert d["status"] == "COPY_FEE_DUE" and d["copyFee"] == 10
            await api.act(no, EE, expect=(409,), action="REPLY", decision="GRANTED", remark="Here are the bills you asked for")
            await backdate(no, copy_fee_asked_at=3)
            d = await api.post(f"{R}/applications/{no}/pay", {"kind": "COPIES", "mode": "ONLINE"}, CITIZEN)
            pause = (datetime.datetime.fromisoformat(d["dueAt"]) - datetime.datetime.fromisoformat(due_before)).total_seconds() / 86400
            assert d["status"] == "WITH_PIO" and 2.9 < pause < 3.1, pause
            await api.act(no, EE, action="NOTE", remark="Bills are in the stores section file 14/2026")
            await api.act(no, EE, expect=(400,), action="REPLY", decision="REFUSED", remark="Not given to you at all")
            await api.act(no, EE, expect=(400,), action="REPLY", decision="PARTLY", remark="Some of it is withheld", grounds=["99"])
            up = await client.post(G + "/uploads", headers=api.h(EE), files={"file": ("bills.pdf", PDF, "application/pdf")})
            assert up.status_code == 201
            d = await api.act(no, EE, action="REPLY", decision="PARTLY", grounds=["8(1)(d)"],
                              remark="Copies of the bills are attached. The contractor's rate analysis is withheld.",
                              documents=[{"ref": up.json()["ref"], "name": "Tanker bills.pdf"}])
            assert d["status"] == "REPLIED" and d["repliedInTime"] and d["refusalGrounds"] == ["8(1)(d)"] and len(d["documents"]) == 1
            seen = await api.get(f"{R}/applications/{no}", CITIZEN)
            assert seen["decision"] == "PARTLY" and seen["appellateName"] and seen["can"]["firstAppeal"] and not seen["can"]["secondAppeal"]
            assert all(not e["internal"] for e in seen["timeline"]) and all("@" not in (e["remark"] or "") for e in seen["timeline"])
            assert not any("stores section" in (e["remark"] or "") for e in seen["timeline"])
            staff_view = await api.get(f"{R}/applications/{no}", EE)
            assert any(e["internal"] for e in staff_view["timeline"]) and not staff_view["can"]["reply"]

            # ---- G23: first appeal, hearing, extension, order ------------------------------------------------
            await api.post(f"{R}/applications/{no}/appeals", {"level": 2, "grounds": "Straight to the Commission please"}, CITIZEN, expect=409)
            d = await api.post(f"{R}/applications/{no}/appeals", {"level": 1, "grounds": "The rate analysis is part of a public contract."}, CITIZEN)
            first = d["appeals"][0]
            assert first["level"] == 1 and first["status"] == "FILED" and first["authorityName"] and 29.9 < days_until(first["dueAt"]) <= 30
            await api.post(f"{R}/applications/{no}/appeals", {"level": 1, "grounds": "Again the same appeal, filed twice"}, CITIZEN, expect=409)
            await api.appeal_act(first["appealNo"], EE, expect=(403,), action="DECIDE", decision="ALLOWED", remark="I decide my own appeal")
            await api.appeal_act(first["appealNo"], APPELLATE, expect=(400,), action="HEARING", hearingAt="2020-01-01T11:00")
            when = (datetime.datetime.utcnow() + datetime.timedelta(days=5)).strftime("%Y-%m-%dT11:00")
            d = await api.appeal_act(first["appealNo"], APPELLATE, action="HEARING", hearingAt=when)
            assert d["appeals"][0]["status"] == "HEARING"
            await api.appeal_act(first["appealNo"], APPELLATE, expect=(400,), action="EXTEND", remark="busy")
            d = await api.appeal_act(first["appealNo"], APPELLATE, action="EXTEND", remark="Records to be called from the stores section")
            assert d["appeals"][0]["extended"] and 44.9 < days_until(d["appeals"][0]["dueAt"]) <= 45
            await api.appeal_act(first["appealNo"], APPELLATE, expect=(409,), action="EXTEND", remark="Records to be called again later")
            d = await api.appeal_act(first["appealNo"], APPELLATE, action="DECIDE", decision="ALLOWED",
                                     remark="The rate analysis of a public contract is not a trade secret. Give it within 15 days.")
            assert d["status"] == "WITH_PIO" and 14.9 < days_until(d["dueAt"]) <= 15 and d["appeals"][0]["decision"] == "ALLOWED"
            work = await api.get("/dashboard/work", EE)
            assert work["rtiMine"]["count"] >= 1
            d = await api.act(no, EE, action="REPLY", decision="GRANTED", remark="The rate analysis is attached as ordered on appeal.",
                              documents=[{"ref": up.json()["ref"], "name": "Rate analysis.pdf"}])
            assert d["decision"] == "GRANTED" and len(d["documents"]) == 2

            # ---- G24: second appeal through the Commission stand-in ------------------------------------------
            d = await api.post(f"{R}/applications/{no}/appeals", {"level": 2, "grounds": "Pages are missing from the rate analysis."}, CITIZEN)
            second = next(p for p in d["appeals"] if p["level"] == 2)
            assert second["status"] == "WITH_SIC" and second["sicReference"].startswith("SIC-SIM-")
            assert any(m.channel == "SIC" and m.status == "LOGGED_STAND_IN" for m in await messages(no))
            await api.appeal_act(second["appealNo"], CITIZEN, expect=(403,), action="SIC_UPDATE", sicStatus="Decided by me")
            d = await api.appeal_act(second["appealNo"], NODAL, action="SIC_UPDATE", sicStatus="Hearing listed",
                                     hearingAt=(datetime.datetime.utcnow() + datetime.timedelta(days=30)).strftime("%Y-%m-%dT15:00"))
            assert next(p for p in d["appeals"] if p["level"] == 2)["sicStatus"] == "Hearing listed"
            d = await api.appeal_act(second["appealNo"], NODAL, action="SIC_UPDATE", sicStatus="Order passed", decision="DISMISSED",
                                     remark="The PIO has given all the pages; nothing further to give.")
            assert next(p for p in d["appeals"] if p["level"] == 2)["status"] == "DECIDED" and d["status"] == "REPLIED"

            # ---- late first appeal needs a reason --------------------------------------------------------
            await backdate(c["rtiNo"], due_at=0)
            await api.act(c["rtiNo"], HEALTH, action="REPLY", decision="GRANTED", remark="The vehicle list and routes are attached.")
            await backdate(c["rtiNo"], replied_at=40)
            await api.post(f"{R}/applications/{c['rtiNo']}/appeals", {"level": 1, "grounds": "Routes are not complete."}, CSC, expect=400)
            d = await api.post(f"{R}/applications/{c['rtiNo']}/appeals", {"level": 1, "grounds": "Routes are not complete.",
                                                                          "delayReason": "I was in hospital"}, CSC)
            assert d["appeals"][0]["delayReason"] == "I was in hospital"

            # ---- deemed refusal, then an appeal on it ---------------------------------------------------------
            await backdate(b["rtiNo"], due_at=40)
            jobs = await api.post("/jobs/run", {}, NODAL)
            assert jobs["deemedRefusals"] >= 1
            d = await api.get(f"{R}/applications/{b['rtiNo']}", CSC)
            assert d["deemedRefusal"] and d["late"] and d["can"]["firstAppeal"] and any(e["action"] == "DEEMED_REFUSAL" for e in d["timeline"])
            again = await api.post("/jobs/run", {}, NODAL)
            assert again["deemedRefusals"] == 0
            late_list = await api.get(f"{R}/applications", NODAL, view="late")
            assert b["rtiNo"] in [x["rtiNo"] for x in late_list["items"]]

            # ---- transfer to another public authority -----------------------------------------------------
            await api.act(ll["rtiNo"], NODAL, expect=(400,), action="TRANSFER_OUT", transferTo="")
            d = await api.act(ll["rtiNo"], NODAL, action="TRANSFER_OUT", transferTo="Revenue Divisional Officer, Warangal")
            assert d["status"] == "TRANSFERRED" and d["transferredTo"].startswith("Revenue Divisional")
            await api.act(ll["rtiNo"], NODAL, expect=(409,), action="TRANSFER_OUT", transferTo="Somewhere else entirely")

            # ---- G25: the disclosure register ---------------------------------------------------------------
            reg = await api.get(f"{R}/disclosures", NODAL)
            assert reg["total"] == 17 and any(x["reviewDue"] for x in reg["items"])
            due = await api.get(f"{R}/disclosures", NODAL, view="review_due")
            item = due["items"][0]
            general = next(x for x in reg["items"] if x["unitCode"] == "GENERAL")
            await api.patch(f"{R}/disclosures/{general['id']}", {"summary": "Changed by water"}, WATER_OFFICER, expect=403)
            await api.patch(f"{R}/disclosures/{item['id']}", {"link": "javascript:alert(1)"}, NODAL, expect=400)
            done = await api.patch(f"{R}/disclosures/{item['id']}", {"reviewed": True}, NODAL)
            assert not done["reviewDue"] and done["updatedByName"]
            await api.patch(f"{R}/disclosures/{general['id']}", {"published": False}, NODAL)
            public = await api.get(f"{R}/disclosures", CITIZEN)
            assert public["total"] == 16 and "published" not in public["items"][0]
            await api.patch(f"{R}/disclosures/{general['id']}", {"summary": "x"}, CITIZEN, expect=403)
            search = await api.get(f"{R}/disclosures", CITIZEN, search="Information Officers")
            assert search["total"] == 1

            # ---- RTI units and settings ------------------------------------------------------------------
            await api.patch(f"{R}/units/WATER", {"pioUsername": APPELLATE}, CITIZEN, expect=403)
            await api.patch(f"{R}/units/WATER", {"pioUsername": "nobody@gwmc.gov.in"}, NODAL, expect=400)
            await api.patch(f"{R}/units/WATER", {"pioUsername": APPELLATE}, NODAL, expect=400)
            u = await api.patch(f"{R}/units/WATER", {"keywords": ["Water", "tanker", " "]}, NODAL)
            assert u["keywords"] == ["water", "tanker"]
            r = await client.put(G + "/settings/rti.time", headers=api.h(NODAL), json={"value": {"replyDays": 30}})
            assert r.status_code == 400
            r = await client.put(G + "/settings/rti.fees", headers=api.h(NODAL), json={"value": {"application": 10, "perPage": 2, "bplExempt": True}})
            assert r.status_code == 200

            # ---- who may do what, home counts, the dashboard ------------------------------------------------
            me = await api.get("/me", APPELLATE)
            assert not me["isCitizen"] and "rti.appeal_decide" in me["permissions"] and "rti.reply" not in me["permissions"]
            me = await api.get("/me", CITIZEN)
            assert me["isCitizen"] and "rti.apply" in me["permissions"] and "rti.view" not in me["permissions"]
            own = await api.get(f"{R}/applications", CITIZEN, limit=100)
            assert own["total"] >= 1 and all("pioUsername" not in x for x in own["items"])
            work = await api.get("/dashboard/work", APPELLATE)
            assert "rtiAppeals" in work and work["rtiAppeals"]["count"] >= 1
            work = await api.get("/dashboard/work", NODAL)
            assert work["rtiSic"]["count"] >= 1 and "rtiLate" in work and "rtiDisclosure" in work
            dash = await api.get(f"{R}/dashboard", NODAL, days=90)
            f = dash["figures"]
            assert f["received"] >= 14 and f["secondAppeals"] >= 2 and f["feesCollected"] > 0 and dash["scope"] == "city"
            assert len(dash["trend"]) == 90 and dash["units"] and dash["disclosures"]["total"] == 17
            assert sum(x["count"] for x in dash["decisions"]) >= 3 and any(g["code"] == "8(1)(d)" for g in dash["grounds"])
            await api.get(f"{R}/dashboard", CITIZEN, expect=403)
            unit_dash = await api.get(f"{R}/dashboard", WATER_OFFICER)
            assert unit_dash["scope"] == "units"
            ap = await api.get(f"{R}/appeals", CITIZEN)
            assert ap["total"] >= 1 and "authorityUsername" not in ap["items"][0]


def test_rti_end_to_end():
    asyncio.run(scenario())


if __name__ == "__main__":
    import time
    t0 = time.time()
    test_rti_end_to_end()
    print(f"PASS test_rti_end_to_end {time.time() - t0:.0f} s")
