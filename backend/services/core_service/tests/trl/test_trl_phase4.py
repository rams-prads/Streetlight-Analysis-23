"""
End-to-end test of Module 5 (Trade Licences), phase 4 (field and compliance), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The new rules are tested on their own first; then the inspection schedule, the inspector's report, the match of other records
into places that may be unlicensed, the monthly drive, a place found trading and its application with the one-time penalty,
and the Finance posting of that penalty are driven through the HTTP API. When this file runs after the other TRL tests in one
process, all share that database, so nothing here depends on what they changed.
"""
import asyncio
import json
import datetime
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="trl-p4-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.module_kit import today  # noqa: E402
from app.core.trl_calc import (add_months, checklist_for, month_end, next_inspection, place_key, strength,  # noqa: E402
                               unlicensed_penalty_percent)
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTORS = ["licensing.inspector@gwmc.gov.in", "licensing.inspector2@gwmc.gov.in", "licensing.inspector3@gwmc.gov.in"]
INSPECTOR = INSPECTORS[0]
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
ACCOUNTS = "accounts.officer@gwmc.gov.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, **{i: DEMO_PASSWORD for i in INSPECTORS}, COMMISSIONER: "Water@123", ADMIN: "Admin@123",
             CITIZEN: "Citizen@123", ACCOUNTS: "Finance@123"}
STEPS = [{"withinDays": 15, "percent": 25}, {"percent": 50}]


def test_phase4_rules():
    d = datetime.date
    assert add_months(d(2026, 8, 31), 6) == d(2027, 2, 28) and add_months(d(2024, 2, 29), 12) == d(2025, 2, 28)
    assert add_months(d(2026, 12, 8), 1) == d(2027, 1, 8) and month_end(d(2027, 2, 3)) == d(2027, 2, 28)
    assert next_inspection(d(2026, 6, 10), "HIGH", {"HIGH": 6, "MEDIUM": 12}) == d(2026, 12, 10)
    assert next_inspection(d(2026, 6, 10), "LOW", {"HIGH": 6, "MEDIUM": 12}) is None, "low risk is checked on a sample instead"
    assert place_key("w1", "H.No 2-4-123") == place_key("w1", "2/4/123") == "W:w1:D:2-4-123"
    assert place_key("w1", "2-4-123", None, "gwmc-p-1") == "P:GWMC-P-1" and place_key("w1", "", "Main Road") == "W:w1:R:MAIN-ROAD"
    assert [strength(n, 3) for n in (1, 2, 3, 5)] == ["WEAK", "LIKELY", "STRONG", "STRONG"]
    notice = d(2026, 12, 1)
    assert unlicensed_penalty_percent(STEPS, notice, d(2026, 12, 16)) == 25 and unlicensed_penalty_percent(STEPS, notice, d(2026, 12, 17)) == 50
    assert unlicensed_penalty_percent(STEPS, None, d(2026, 12, 1)) == 50 and unlicensed_penalty_percent([], notice, notice) == 0
    settings = {"checklists": {"HIGH": ["A", "B", "Licence on display"], "LOW": ["L"]}, "byRegistration": {"FIRE_NOC": "Fire NOC in date"}}
    assert checklist_for("HIGH", ["FIRE_NOC", "POLICE"], settings) == ["A", "B", "Fire NOC in date", "Licence on display"]
    assert checklist_for("MEDIUM", [], settings) == ["L"], "a risk with no list of its own uses the low-risk list"


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    def headers(self, user, tenant="GWMC"):
        return {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, expect=(200, 201), body=None, tenant="GWMC", base=T, **params):
        r = await self.c.request(method, base + path, headers=self.headers(user, tenant), json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, tenant="GWMC", base=T, **params):
        return await self.call("GET", path, user, expect, tenant=tenant, base=base, **params)

    async def post(self, path, user, body=None, expect=(200, 201), base=T):
        return await self.call("POST", path, user, expect, body=body or {}, base=base)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)
            now = today()

            # ---- who may do what ----------------------------------------------------------------------------
            perms = (await api.get("/access", INSPECTOR))["permissions"]
            assert "inspections.report" in perms and "unlicensed.manage" not in perms
            await api.get("/inspections", CITIZEN, expect=403)
            await api.post("/unlicensed/match", INSPECTOR, expect=403)
            await api.post("/drives/current/send", COMMISSIONER, expect=403)

            # ---- the schedule ---------------------------------------------------------------------------------
            setup = await api.get("/inspections/setup", OFFICER)
            assert len(setup["inspectors"]) == 3 and setup["everyMonths"] == {"HIGH": 6, "MEDIUM": 12} and setup["trades"]
            s = await api.get("/inspections/summary", OFFICER)
            assert s["week"] >= 10 and 0 < s["high"] < s["week"] and s["overdue"] >= 1 and len(s["byInspector"]) == 3
            assert sum(i["due"] for i in s["byInspector"]) == s["week"]
            week = await api.get("/inspections", OFFICER, view="week", limit=100)
            assert week["total"] == s["week"] and all(r["status"] == "DUE" for r in week["items"])
            assert [r["dueOn"] for r in week["items"]] == sorted(r["dueOn"] for r in week["items"]), "nearest first"
            overdue = await api.get("/inspections", OFFICER, view="overdue")
            assert overdue["total"] == s["overdue"] and all(r["dueOn"] < now.isoformat() for r in overdue["items"])
            done = await api.get("/inspections", OFFICER, view="done", limit=5)
            assert done["total"] > 0 and done["items"][0]["doneOn"]
            assert (await api.get("/inspections", OFFICER, view="week", search=week["items"][0]["licenceNo"] or "zz"))["total"] >= 1

            # ---- moving a visit and reporting it --------------------------------------------------------------
            visit = next(r for r in week["items"] if r["kind"] == "ROUTINE" and r["risk"] == "HIGH")
            other = next(i for i in INSPECTORS if i != visit["inspector"])
            await api.post(f"/inspections/{visit['id']}/assign", INSPECTOR, {"inspector": other, "dueOn": now.isoformat()}, expect=403)
            await api.post(f"/inspections/{visit['id']}/assign", OFFICER, {"inspector": CITIZEN, "dueOn": now.isoformat()}, expect=400)
            yesterday = (now - datetime.timedelta(days=1)).isoformat()
            await api.post(f"/inspections/{visit['id']}/assign", OFFICER, {"inspector": other, "dueOn": yesterday}, expect=400)
            moved = await api.post(f"/inspections/{visit['id']}/assign", OFFICER, {"inspector": other, "dueOn": now.isoformat()})
            assert moved["inspection"]["inspector"] == other and "Moved to" in moved["message"]
            detail = await api.get(f"/inspections/{visit['id']}", other)
            questions = detail["questions"]
            assert len(questions) >= 6 and detail["every"] == "every 6 months"
            stranger = next(i for i in INSPECTORS if i != other)
            all_yes = [{"question": q, "ok": True} for q in questions]
            await api.post(f"/inspections/{visit['id']}/report", stranger, {"answers": all_yes}, expect=409)
            await api.post(f"/inspections/{visit['id']}/report", OFFICER, {"answers": all_yes}, expect=403)
            await api.post(f"/inspections/{visit['id']}/report", other, {"answers": all_yes[1:]}, expect=400)
            one_no = [{**a, "ok": i != 0} for i, a in enumerate(all_yes)]
            await api.post(f"/inspections/{visit['id']}/report", other, {"answers": one_no}, expect=400)
            r = await client.post(f"{T}/inspections/uploads", headers=api.headers(other), files={"file": ("ext.jpg", b"\xff\xd8\xff photo", "image/jpeg")})
            assert r.status_code == 201, r.text
            photo = r.json()["ref"]
            reported = await api.post(f"/inspections/{visit['id']}/report", other, {
                "answers": one_no, "note": "Extinguisher expired; told to refill within a week.", "photos": [{"name": "Extinguisher", "ref": photo}],
                "latitude": 17.9689, "longitude": 79.5941, "awayReason": "The trader was met at the godown."})
            got = reported["inspection"]
            assert got["status"] == "DONE" and got["result"] == "FINDINGS" and got["findings"] == 1 and "next visit is due" in reported["message"]
            assert got["answers"][0] == {"question": questions[0], "ok": False} and got["photos"][0]["ref"] == photo
            r = await client.get(f"{T}/inspections/{visit['id']}/photos/{photo}", headers=api.headers(OFFICER))
            assert r.status_code == 200 and r.content.startswith(b"\xff\xd8")
            await api.post(f"/inspections/{visit['id']}/report", other, {"answers": all_yes}, expect=409)
            record = await api.get(f"/establishments/{visit['licenceNo']}", OFFICER)
            nxt = record["nextInspection"]
            assert nxt and nxt["dueOn"] == add_months(now, 6).isoformat(), "the next visit is six months on for a high-risk trade"
            assert any(e["type"] == "INSPECTION" and "1 finding" in e["text"] for e in record["events"])

            # ---- places that may be unlicensed ------------------------------------------------------------------
            u = await api.get("/unlicensed/summary", OFFICER)
            assert u["open"] >= 50 and 0 < u["strong"] < u["open"] and u["strongAt"] == 3 and u["matchedAt"] and u["notices"] >= 1
            assert [x["code"] for x in u["sources"]] == ["PROPERTY_TAX", "POWER", "PHOTO", "COMPLAINT", "ONLINE"]
            assert all(x["sample"] and not x["live"] for x in u["sources"] if x["code"] != "PROPERTY_TAX")
            assert next(x for x in u["sources"] if x["code"] == "PROPERTY_TAX")["live"], "Property Tax's own records are read live"
            strong = await api.get("/unlicensed", OFFICER, show="strong", limit=100)
            assert strong["total"] == u["strong"] and all(r["score"] >= 3 and r["strength"] == "STRONG" for r in strong["items"])
            stays = await api.get("/unlicensed", OFFICER, show="stay", limit=100)
            assert stays["total"] > 0 and all("ONLINE" in r["sources"] for r in stays["items"])
            # Property Tax's own record of a shop with no licence: Plot 45, told to apply six days ago
            plot45 = next(r for r in (await api.get("/unlicensed", OFFICER, show="notice", limit=100))["items"] if r["propertyUpin"] == "GWMC-P-00000002")
            case = await api.get(f"/unlicensed/{plot45['ref']}", INSPECTOR)
            pt = next(x for x in case["records"] if x["code"] == "PROPERTY_TAX")
            assert pt["items"] and not pt["items"][0]["sample"] and "GWMC-P-00000002" in pt["items"][0]["text"]
            assert case["status"] == "NOTICE" and case["penalty"]["nowPercent"] == 25 and case["score"] >= 3
            await api.post("/unlicensed/match", OFFICER)  # shops added to Property Tax since the sample records become cases now
            matched = await api.post("/unlicensed/match", OFFICER)
            assert matched["places"] >= u["open"] and matched["propertyTax"] >= 2 and matched["created"] == 0 and "places checked" in matched["message"]

            # ---- the month's drive ------------------------------------------------------------------------------------
            drive = await api.get("/drives/current", OFFICER)
            assert drive["status"] == "PLANNING" and drive["places"] == 0 and drive["sampleSize"] == 20 and len(drive["byInspector"]) == 3
            fresh = [r for r in (await api.get("/unlicensed", OFFICER, show="strong", limit=100))["items"] if r["status"] == "NEW"][:3]
            assert len(fresh) == 3
            await api.post("/drives/current/places", INSPECTOR, {"ref": fresh[0]["ref"]}, expect=403)
            await api.post("/drives/current/places", OFFICER, {"ref": plot45["ref"]}, expect=409)
            for r in fresh:
                drive = await api.post("/drives/current/places", OFFICER, {"ref": r["ref"]})
            drive = await api.post("/drives/current/places", OFFICER, {"ref": fresh[2]["ref"], "add": False})
            assert drive["places"] == 2 and sum(b["visits"] for b in drive["byInspector"]) == 2
            sent = await api.post("/drives/current/send", OFFICER)
            assert sent["status"] == "SENT" and sent["places"] == 2 and sent["visits"] == 2 + sent["sampleSize"] and "inspectors' phones" in sent["message"]
            await api.post("/drives/current/send", OFFICER, expect=409)
            await api.post("/drives/current/places", OFFICER, {"ref": fresh[2]["ref"]}, expect=409)
            assert (await api.get(f"/unlicensed/{fresh[0]['ref']}", OFFICER))["status"] == "IN_DRIVE"
            history = await api.get("/drives", OFFICER)
            assert history["total"] == 2 and history["items"][1]["trading"] >= 1, "last month's drive found trades"

            # ---- the inspector at the place: one trading, one not a trade --------------------------------------------
            visits = (await api.get("/inspections", OFFICER, view="all", kind="DRIVE", limit=100))["items"]
            first = next(v for v in visits if v.get("suspectRef") == fresh[0]["ref"])
            second = next(v for v in visits if v.get("suspectRef") == fresh[1]["ref"])
            kirana = next(t for t in setup["trades"] if t["name"] == "Kirana and general store")
            await api.post(f"/inspections/{first['id']}/report", first["inspector"], {"result": "TRADING"}, expect=400)
            await api.post(f"/inspections/{first['id']}/report", first["inspector"], {}, expect=400)
            found = await api.post(f"/inspections/{first['id']}/report", first["inspector"],
                                   {"result": "TRADING", "categoryId": kirana["id"], "signText": "Sri Sai Kirana", "note": "Open, about 200 sq ft."})
            assert "apply by" in found["message"]
            after = await api.get(f"/unlicensed/{fresh[0]['ref']}", OFFICER)
            assert after["status"] == "NOTICE" and after["looksLike"] == "Kirana and general store" and after["penalty"]["nowPercent"] == 25
            await api.post(f"/inspections/{second['id']}/report", second["inspector"], {"result": "NOT_A_TRADE"}, expect=400)
            await api.post(f"/inspections/{second['id']}/report", second["inspector"], {"result": "NOT_A_TRADE", "note": "A house."})
            assert (await api.get(f"/unlicensed/{fresh[1]['ref']}", OFFICER))["status"] == "CLOSED"

            # ---- the trade at Plot 45 applies: its first fee carries the 25% penalty, and the case closes when it pays -----
            # the property has property tax unpaid, which the city's rules would stop; this test is about the penalty, so the rule is off for it
            from app.api.v1.trl.common import DEFAULT_SETTINGS
            from app.db.session import AsyncSessionLocal
            from app.db.trl_models import TrlSetting
            import copy
            off = copy.deepcopy(DEFAULT_SETTINGS["requirements"])
            off["propertyTax"] = "OFF"
            async with AsyncSessionLocal() as db:
                db.add(TrlSetting(tenant_id="GWMC", key="requirements", value_json=json.dumps(off), effective_from=today(), created_by="test"))
                await db.commit()
            r = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN), files={"file": ("consent.pdf", b"%PDF-1.4 consent", "application/pdf")})
            ref = r.json()["ref"]
            body = {"kind": "NEW", "mobile": "9100000702", "declarations": ["1", "2", "3", "4"], "registrations": [], "categoryId": kirana["id"],
                    "tradeName": "Kakatiya Stores", "propertyNumber": "GWMC-P-00000002", "tenure": "RENT", "areaSqft": 200, "roadWidthFt": 30,
                    "constitution": "INDIVIDUAL",
                    "documents": [{"name": n, "ref": ref, "code": c} for c, n in (("PHOTO_ID", "Photo ID"), ("SITE_PHOTO", "Photograph of the premises"),
                                                                                  ("RENT_AGREEMENT", "Rent agreement"), ("OWNER_NOC", "Owner's consent"))]}
            q = await api.get("/portal/quote", CITIZEN, categoryId=kirana["id"], area=200, width=30)
            made = await api.post("/portal/applications", CITIZEN, body)
            a = made["application"]
            assert a["status"] == "PAYMENT_DUE" and a["penalty"]["percent"] == 25 and a["penalty"]["caseRef"] == plot45["ref"]
            assert a["penalty"]["amount"] == round(q["fee"] * 0.25) and a["fee"] == q["fee"] + a["penalty"]["amount"]
            assert "one-time penalty" in made["message"]
            paid = await api.post(f"/portal/applications/{a['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex})
            assert paid["amount"] == a["fee"]
            closed = await api.get(f"/unlicensed/{plot45['ref']}", OFFICER)
            assert closed["status"] == "LICENSED" and closed["licence"]["licenceNo"] == paid["licenceNo"]
            lic = await api.get(f"/establishments/{paid['licenceNo']}", OFFICER)
            assert lic["years"][0]["fee"] == q["fee"], "the licence year keeps the fee; the penalty is booked on its own"
            run = await api.post("/postings/run", ACCOUNTS, base="/api/v1/fin")
            assert not [p for p in run["problems"] if "Trade Licences" in p], run
            stuck = await api.get("/postings/exceptions", ACCOUNTS, base="/api/v1/fin", module="TRL")
            assert stuck["total"] == 0, "the penalty has its own account in Finance"

            # ---- closing a case without a visit ----------------------------------------------------------------------
            spare = next(r for r in (await api.get("/unlicensed", OFFICER, limit=100))["items"] if r["status"] == "NEW")
            await api.post(f"/unlicensed/{spare['ref']}/close", INSPECTOR, {"reason": "Wrong record."}, expect=403)
            await api.post(f"/unlicensed/{spare['ref']}/close", OFFICER, {"reason": "no"}, expect=422)
            await api.post(f"/unlicensed/{spare['ref']}/close", OFFICER, {"reason": "The power record is for the house next door."})
            assert (await api.get(f"/unlicensed/{spare['ref']}", OFFICER))["status"] == "CLOSED"

            # ---- one city never sees another's ---------------------------------------------------------------------
            assert (await api.get("/inspections", ADMIN, tenant="GHMC", view="all"))["total"] == 0
            assert (await api.get("/unlicensed", ADMIN, tenant="GHMC"))["total"] == 0


def test_field_and_compliance_end_to_end():
    asyncio.run(scenario())
