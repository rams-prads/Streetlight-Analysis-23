"""
End-to-end test of Module 5 (Trade Licences), phase 3 (renewals and changes), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The new rules are tested on their own first; then the renewal season, renewing at the counter and online, the counter's
day-end close, changing, moving and closing a licence, show-cause and revision cases, and the Finance posting of it all are
driven through the HTTP API. When this file runs after the other TRL tests in one process, all share that database, so
nothing here depends on what they changed.
"""
import asyncio
import datetime
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="trl-p3-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.module_kit import today  # noqa: E402
from app.core.trl_calc import extra_fee, licence_year_of, renewal_opens, renewal_year, year_end, year_label  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
CASHIER = "cashier@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
ACCOUNTS = "accounts.officer@gwmc.gov.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", CASHIER: "Water@123", ADMIN: "Admin@123",
             CITIZEN: "Citizen@123", ACCOUNTS: "Finance@123"}


def test_phase3_rules():
    d = datetime.date
    assert renewal_opens(2027, "01-01") == d(2027, 1, 1) and renewal_opens(2027, "12-01") == d(2026, 12, 1)
    assert renewal_year("NOT_RENEWED", d(2026, 3, 31), d(2026, 12, 8), "01-01") == 2026
    assert renewal_year("IN_FORCE", d(2027, 3, 31), d(2026, 12, 8), "01-01") is None, "next season opens on 1 January"
    assert renewal_year("IN_FORCE", d(2027, 3, 31), d(2027, 1, 1), "01-01") == 2027
    assert renewal_year("CLOSED", None, d(2027, 1, 5), "01-01") is None
    assert extra_fee(Decimal("600"), Decimal("520")) == Decimal("80") and extra_fee(Decimal("400"), Decimal("500")) == Decimal("0")


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def call(self, method, path, user, expect=(200, 201), body=None, tenant="GWMC", base=T, **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}
        r = await self.c.request(method, base + path, headers=headers, json=body, params=params)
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
            year = licence_year_of(now)

            # ---- who may do what ----------------------------------------------------------------------------
            assert "dayclose.verify" in (await api.get("/access", CASHIER))["permissions"]
            await api.post("/renewals/notices", INSPECTOR, expect=403)
            await api.get("/cases", CITIZEN, expect=403)

            # ---- the season in figures and day by day -------------------------------------------------------
            s = await api.get("/renewals/summary", OFFICER)
            assert s["notRenewed"] >= 215 and s["renewed"] > 0 and s["ended"] == s["renewed"] + s["notRenewed"]
            assert s["latePercentNow"] in (0, 25, 50) and s["owed"] > 0 and s["next"]["ending"] > 0 and s["lateSteps"]
            curve = await api.get("/renewals/curve", OFFICER)
            assert curve["points"][-1]["date"] == now.isoformat() and curve["points"][-1]["count"] == s["renewed"]
            counts = [p["count"] for p in curve["points"]]
            assert counts == sorted(counts), "renewals only add up"

            ren = await api.get("/renewals", OFFICER, limit=20)
            assert ren["total"] == s["notRenewed"] and [r["owes"] for r in ren["items"]] == sorted((r["owes"] for r in ren["items"]), reverse=True)
            await api.get("/renewals", OFFICER, expect=422, limit=101)

            # ---- renewal notices, once a day -----------------------------------------------------------------
            preview = await api.get("/renewals/notices/preview", OFFICER)
            assert preview["count"] == s["notRenewed"] and preview["sms"] + preview["post"] == preview["count"] and preview["example"]
            sent = await api.post("/renewals/notices", OFFICER)
            assert sent["count"] == s["notRenewed"]
            await api.post("/renewals/notices", OFFICER, expect=409)
            first = (await api.get("/renewals", OFFICER, limit=1))["items"][0]
            assert first["notice"]["on"] == now.isoformat()
            record = await api.get(f"/establishments/{first['licenceNo']}", OFFICER)
            assert record["events"][0]["type"] == "NOTICE"

            # ---- renewing at the counter ----------------------------------------------------------------------
            quote = await api.get(f"/establishments/{first['licenceNo']}/renewal", OFFICER)
            assert quote["canRenew"] and quote["year"] == year and quote["latePercent"] == s["latePercentNow"]
            assert quote["total"] == quote["fee"] + quote["lateFee"] == first["owes"]
            await api.post(f"/establishments/{first['licenceNo']}/renew", INSPECTOR, {"mode": "CASH", "idempotencyKey": uuid.uuid4().hex}, expect=403)
            key = uuid.uuid4().hex
            paid = await api.post(f"/establishments/{first['licenceNo']}/renew", OFFICER, {"mode": "CASH", "idempotencyKey": key})
            assert paid["amount"] == quote["total"] and paid["validTo"] == year_end(year).isoformat()
            assert (await api.post(f"/establishments/{first['licenceNo']}/renew", OFFICER, {"mode": "CASH", "idempotencyKey": key}))["receiptNo"] == paid["receiptNo"]
            after = await api.get(f"/establishments/{first['licenceNo']}", OFFICER)
            assert after["status"] == "IN_FORCE" and after["years"][0]["outcome"] in ("LATE", "ON_TIME") and after["years"][0]["paid"] == quote["total"]
            again = await api.get(f"/establishments/{first['licenceNo']}/renewal", OFFICER)
            assert not again["canRenew"] and "open on" in again["reason"]
            second = (await api.get("/renewals", OFFICER, limit=1))["items"][0]
            upi = await api.post(f"/establishments/{second['licenceNo']}/renew", OFFICER, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex})
            assert (await api.get("/renewals/summary", OFFICER))["renewed"] == s["renewed"] + 2

            # ---- the counter's day-end close ------------------------------------------------------------------
            mine = await api.get("/counter/today", OFFICER)
            assert mine["count"] >= 2 and mine["cash"] >= paid["amount"] and mine["nonCash"] >= upi["amount"] and mine["closed"] is None
            await api.post("/counter/day-close", OFFICER, {"declaredCash": mine["cash"] - 20})
            await api.post("/counter/day-close", OFFICER, {"declaredCash": 0}, expect=409)
            closes = (await api.get("/counter/day-closes", CASHIER, status="SUBMITTED"))["items"]
            close = next(c for c in closes if c["collector"] == OFFICER)
            assert close["systemCash"] == mine["cash"] and close["declaredCash"] == mine["cash"] - 20
            await api.post(f"/counter/day-closes/{close['id']}/verify", OFFICER, {"receivedCash": 1}, expect=403)
            checked = await api.post(f"/counter/day-closes/{close['id']}/verify", CASHIER, {"receivedCash": mine["cash"] - 20, "remark": "Rs 20 short"})
            assert checked["status"] == "VERIFIED" and checked["variance"] == -20
            await api.post(f"/counter/day-closes/{close['id']}/verify", CASHIER, {"receivedCash": 1}, expect=409)

            # ---- the trader renews online, then petitions against the late fee --------------------------------
            licences = {x["name"]: x for x in (await api.get("/portal/licences", CITIZEN))["items"]}
            bakery = licences["Lakshmi Sweets and Bakery"]
            assert bakery["status"] == "NOT_RENEWED" and bakery["renewal"]["canRenew"]
            q = await api.get(f"/portal/licences/{bakery['licenceNo']}/renewal", CITIZEN)
            assert q["total"] == q["fee"] + q["lateFee"] and q["yearLabel"] == year_label(year)
            renewed = await api.post(f"/portal/licences/{bakery['licenceNo']}/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex})
            assert renewed["certificate"]["how"] == "renewed" and renewed["certificate"]["licenceNo"] == bakery["licenceNo"]
            await api.post(f"/portal/licences/{bakery['licenceNo']}/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex}, expect=409)
            await api.post("/portal/licences/TL-100001/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex}, expect=404)
            if q["lateFee"]:
                filed = await api.post(f"/portal/licences/{bakery['licenceNo']}/petitions", CITIZEN,
                                       {"year": year, "text": "We were away for a family illness and renewed as soon as we returned."})
                await api.post(f"/portal/licences/{bakery['licenceNo']}/petitions", CITIZEN, {"year": year, "text": "Again, the same petition."}, expect=409)
                assert (await api.get(f"/cases/{filed['caseNo']}", OFFICER))["amount"] == q["lateFee"]

            # ---- change, move and close ----------------------------------------------------------------------
            kirana = licences["Sri Venkateswara Kirana and General Stores"]
            cq = await api.get(f"/portal/licences/{kirana['licenceNo']}/change-quote", CITIZEN, kind="CHANGE", area=600)
            assert cq["extra"] == max(cq["newFee"] - cq["paidThisYear"], 0)
            await api.post(f"/portal/licences/{kirana['licenceNo']}/changes", CITIZEN, {"kind": "CHANGE", "note": "Nothing really changes here."}, expect=400)
            asked = await api.post(f"/portal/licences/{kirana['licenceNo']}/changes", CITIZEN,
                                   {"kind": "CHANGE", "areaSqft": 600, "note": "Took the shop next door and joined the two."})
            change = asked["application"]
            assert change["status"] == "WITH_DESK" and change["fee"] == cq["extra"] and change["change"]["before"]["areaSqft"] == 220
            await api.post(f"/portal/licences/{kirana['licenceNo']}/changes", CITIZEN, {"kind": "SURRENDER", "note": "Closing it now, actually."}, expect=409)
            sheet = await api.get(f"/applications/{change['applicationNo']}", OFFICER)
            assert {c["what"]: c["state"] for c in sheet["checks"]}["Licence"] == "ok"
            decided = await api.post(f"/applications/{change['applicationNo']}/decide", OFFICER, {"decision": "APPROVE", "note": "Area measured."})
            if cq["extra"]:
                assert decided["application"]["status"] == "PAYMENT_DUE"
                await api.post(f"/portal/applications/{change['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex})
            changed = await api.get(f"/establishments/{kirana['licenceNo']}", OFFICER)
            assert changed["areaSqft"] == 600 and changed["licenceNo"] == kirana["licenceNo"]

            desk = (await api.get("/applications", OFFICER, status="WITH_DESK", limit=100))["items"]
            closing = next(a for a in desk if a["kind"] == "SURRENDER")
            closed = await api.post(f"/applications/{closing['applicationNo']}/decide", OFFICER, {"decision": "APPROVE"})
            assert closed["application"]["status"] == "ISSUED" and "closed" in closed["message"]
            assert (await api.get(f"/establishments/{closing['licenceNo']}", OFFICER))["status"] == "CLOSED"
            moving = next(a for a in desk if a["kind"] == "SHIFT")
            assert (await api.get(f"/applications/{moving['applicationNo']}", OFFICER))["change"]["after"]["propertyUpin"]

            # ---- show-cause: a notice, a hearing, the Commissioner's decision -----------------------------------
            target = (await api.get("/establishments", OFFICER, status="IN_FORCE", limit=1))["items"][0]["licenceNo"]
            reasons = ["Trading beyond the licensed area or trade"]
            await api.post(f"/establishments/{target}/show-cause", INSPECTOR, {"reason": reasons[0], "proposal": "SUSPEND", "found": "Goods stacked on the footpath."}, expect=403)
            await api.post(f"/establishments/{target}/show-cause", OFFICER, {"reason": "Because", "proposal": "SUSPEND", "found": "Goods stacked on the footpath."}, expect=400)
            raised = await api.post(f"/establishments/{target}/show-cause", OFFICER,
                                    {"reason": reasons[0], "proposal": "SUSPEND", "found": "Goods stacked on the footpath beyond the licensed area."})
            case = raised["case"]
            assert case["status"] == "OPEN" and case["notice"]["no"].startswith("SCN-") and case["hearingOn"] > now.isoformat()
            await api.post(f"/establishments/{target}/show-cause", OFFICER, {"reason": reasons[0], "proposal": "CANCEL", "found": "Again the same thing."}, expect=409)
            assert (await api.get(f"/establishments/{target}", OFFICER))["openCase"]["ref"] == case["caseNo"]
            await api.post(f"/cases/{case['caseNo']}/decide", OFFICER, {"decision": "SUSPEND", "note": "Not mine to decide."}, expect=403)
            await api.post(f"/cases/{case['caseNo']}/decide", COMMISSIONER, {"decision": "WAIVE", "note": "Wrong kind of decision."}, expect=400)
            suspended = await api.post(f"/cases/{case['caseNo']}/decide", COMMISSIONER, {"decision": "SUSPEND", "note": "Heard the trader; footpath blocked again."})
            assert suspended["case"]["status"] == "DECIDED" and suspended["case"]["suspendUntil"]
            assert (await api.get(f"/establishments/{target}", OFFICER))["status"] == "SUSPENDED"
            await api.get(f"/establishments/{target}/certificate", OFFICER, expect=409)
            r = await client.get(f"{T}/public/licences/{target}", params={"tenant": "GWMC"})
            assert r.json()["state"] == "SUSPENDED"
            await api.post(f"/cases/{case['caseNo']}/lift", OFFICER, expect=409)

            # ---- a petition: advised, decided, refunded through Finance ----------------------------------------
            petitions = (await api.get("/cases", OFFICER, kind="REVISION", status="OPEN", limit=100))["items"]
            hotel = next(c for c in petitions if c["tradeName"] == "Hotel Kakatiya Residency")
            await api.post(f"/cases/{hotel['caseNo']}/recommend", OFFICER, {"recommendation": "REDUCE", "note": "The Fire NOC was late."}, expect=400)
            advised = await api.post(f"/cases/{hotel['caseNo']}/recommend", OFFICER,
                                     {"recommendation": "REDUCE", "percent": 25, "note": "The Fire department renewed the NOC late; the trader renewed soon after."})
            assert advised["case"]["status"] == "RECOMMENDED" and advised["case"]["recommendedPercent"] == 25
            await api.post(f"/cases/{hotel['caseNo']}/decide", COMMISSIONER, {"decision": "REDUCE", "percent": 75, "note": "Not a reduction at all."}, expect=400)
            done = await api.post(f"/cases/{hotel['caseNo']}/decide", COMMISSIONER, {"decision": "REDUCE", "percent": 25, "note": "Agreed with the advice."})
            assert done["case"]["refund"] == hotel["amount"] / 2 and "refunded" in done["message"] and done["case"]["appeal"]
            await api.post(f"/cases/{hotel['caseNo']}/decide", COMMISSIONER, {"decision": "KEEP", "note": "Changing my mind now."}, expect=409)
            year_row = (await api.get(f"/establishments/{hotel['licenceNo']}", OFFICER))["years"][0]
            assert year_row["latePercent"] == 25 and year_row["lateFee"] == hotel["amount"] / 2

            run = await api.post("/postings/run", ACCOUNTS, base="/api/v1/fin")
            assert run["entries"] > 0 and not [p for p in run["problems"] if "Trade Licences" in p], run
            stuck = await api.get("/postings/exceptions", ACCOUNTS, base="/api/v1/fin", module="TRL")
            assert stuck["total"] == 0, "renewals, late fees, waivers and refunds all have accounts"

            # ---- one city never sees another's cases -----------------------------------------------------------
            assert (await api.get("/cases", ADMIN, tenant="GHMC"))["total"] == 0
            assert (await api.get("/renewals", ADMIN, tenant="GHMC"))["total"] == 0


def test_renewals_and_changes_end_to_end():
    asyncio.run(scenario())
