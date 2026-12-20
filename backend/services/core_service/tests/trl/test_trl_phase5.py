"""
End-to-end test of Module 5 (Trade Licences), phase 5 (street vending), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The new rules are tested on their own first; then zones and the committee's decisions, the lottery with kept spots,
certificates of vending and their public check, food trucks' gas checks, warnings, fines paid at the counter and posted to
Finance, seized goods and their return, and moving vendors are driven through the HTTP API. When this file runs after the other
TRL tests in one process, all share that database, so nothing here depends on what they changed.
"""
import asyncio
import datetime
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="trl-p5-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.module_kit import today  # noqa: E402
from app.core.trl_calc import add_working_days, draw_spots, in_group, kept_spots, vending_cap  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
ACCOUNTS = "accounts.officer@gwmc.gov.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", ADMIN: "Admin@123", CITIZEN: "Citizen@123",
             ACCOUNTS: "Finance@123"}
KEPT = [{"group": "WOMEN", "label": "Women", "percent": 20}, {"group": "SC_ST", "label": "SC and ST vendors", "percent": 15},
        {"group": "DISABLED", "label": "Vendors with a disability", "percent": 5}]


def test_phase5_rules():
    d = datetime.date
    assert vending_cap(811844, 2.5) == 20296
    assert [k["count"] for k in kept_spots(8, KEPT)] == [2, 1, 0] and [k["count"] for k in kept_spots(20, KEPT)] == [4, 3, 1]
    assert [k["count"] for k in kept_spots(1, KEPT)] == [0, 0, 0], "a single spot is open to everyone"
    assert in_group({"social": "ST"}, "SC_ST") and not in_group({"social": "OBC"}, "SC_ST") and in_group({"isWoman": True}, "WOMEN")
    entrants = [{"id": str(i), "surveyNo": f"S{i:03d}", "isWoman": i % 4 == 0, "social": "SC" if i % 9 == 0 else "OBC", "hasDisability": False}
                for i in range(46)]
    a = draw_spots(entrants, 8, KEPT, 4821)
    assert a == draw_spots(entrants, 8, KEPT, 4821), "the same seed draws the same vendors"
    assert len(a) == 8 and len({w["id"] for w in a}) == 8
    women = [w for w in a if w["kept"] == "WOMEN"]
    assert len(women) == 2 and all(int(w["id"]) % 4 == 0 for w in women)
    assert all(int(w["id"]) % 9 == 0 for w in a if w["kept"] == "SC_ST")
    few = [e for e in entrants if not e["isWoman"]][:5]
    assert len(draw_spots(few, 8, KEPT, 1)) == 5, "never more winners than vendors"
    assert add_working_days(d(2026, 12, 5), 2) == d(2026, 12, 8) and add_working_days(d(2026, 12, 9), 0) == d(2026, 12, 9)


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

            # ---- who may do what ----------------------------------------------------------------------------
            assert {"vending.view", "vending.manage", "vending.enforce"} <= set((await api.get("/access", OFFICER))["permissions"])
            assert {"vending.view", "vending.enforce"} <= set((await api.get("/access", INSPECTOR))["permissions"])
            await api.get("/vending/summary", CITIZEN, expect=403)

            # ---- the picture ----------------------------------------------------------------------------------
            s = await api.get("/vending/summary", COMMISSIONER)
            assert s["certified"] >= 430 and s["waiting"] >= 77 and s["notEligible"] == 12 and s["zones"] == 8 and s["cap"] == 20296
            assert s["committee"]["members"] == 20 and s["committee"]["vendorMembers"] == 8 and s["committee"]["vendorWomen"] == 3
            assert sum(k["count"] for k in s["byKind"]) == s["certified"] and s["goodsHeld"] >= 1 and s["finesDue"] >= 2 and s["relocations"] == 1
            zones = await api.get("/vending/zones", OFFICER)
            assert zones["total"] == 8 and all(z["held"] <= z["spots"] or z["kind"] == "NONE" for z in zones["items"])
            bazaar = next(z for z in zones["items"] if z["code"] == "VZ-02")
            assert bazaar["kind"] == "RESTRICTED" and bazaar["free"] == 8 and bazaar["waiting"] == 46

            # ---- the committee changes a zone ---------------------------------------------------------------------
            night = next(z for z in zones["items"] if z["code"] == "VZ-05")
            change = {"kind": "FREE", "spots": 10, "hours": "6 pm to midnight", "decidedOn": now.isoformat(), "decision": "Hours extended for the festival season."}
            await api.post("/vending/zones/VZ-05/change", INSPECTOR, change, expect=403)
            await api.post("/vending/zones/VZ-05/change", OFFICER, change, expect=400)  # fewer spots than vendors holding them
            future = (now + datetime.timedelta(days=3)).isoformat()
            await api.post("/vending/zones/VZ-05/change", OFFICER, {**change, "spots": night["spots"], "decidedOn": future}, expect=400)
            changed = await api.post("/vending/zones/VZ-05/change", OFFICER, {**change, "spots": night["spots"]})
            assert changed["zone"]["hours"] == "6 pm to midnight" and changed["zone"]["decisions"][0]["text"].startswith("Hours extended")
            decisions = await api.get("/vending/decisions", COMMISSIONER)
            assert decisions["total"] == 5 and decisions["items"][0]["refNo"] in changed["message"]

            # ---- the lottery ------------------------------------------------------------------------------------
            detail = await api.get("/vending/zones/VZ-02", OFFICER)
            assert detail["drawNeeded"] and [k["count"] for k in detail["keptPlan"]] == [2, 1, 0] and detail["lastDraw"] is None
            await api.post("/vending/zones/VZ-02/draw", INSPECTOR, expect=403)
            await api.post("/vending/zones/VZ-01/draw", OFFICER, expect=409)  # free to vend: no draw
            drawn = await api.post("/vending/zones/VZ-02/draw", OFFICER)
            winners = drawn["draw"]["winners"]
            assert len(winners) == 8 and all(w["covNo"] for w in winners) and drawn["draw"]["entrants"] == 46
            assert sum(1 for w in winners if w["kept"] == "WOMEN") == 2 and "38 stay on the waiting list" in drawn["message"]
            assert len({w["spot"] for w in winners}) == 8
            await api.post("/vending/zones/VZ-02/draw", OFFICER, expect=409)
            after = await api.get("/vending/zones/VZ-02", OFFICER)
            assert after["free"] == 0 and after["waiting"] == 38 and after["lastDraw"]["seed"] == drawn["draw"]["seed"]
            queue = await api.get("/vending/vendors", OFFICER, status="WAITING", zone="VZ-02", limit=100)
            assert [v["waitingRank"] for v in queue["items"]] == list(range(1, 39))
            await api.post(f"/vending/vendors/{queue['items'][0]['surveyNo']}/certify", OFFICER, expect=409)

            # ---- a certificate of vending, and anyone checking its code ---------------------------------------------
            card = await api.get(f"/vending/vendors/{winners[0]['covNo']}", OFFICER)
            assert card["status"] == "CERTIFIED" and card["zone"]["code"] == "VZ-02" and card["validTo"] > now.isoformat() and "••" in (card["mobile"] or "••")
            r = await client.get(f"{T}/public/licences/{winners[0]['covNo']}", params={"tenant": "GWMC"})
            public = r.json()
            assert public["found"] and public["state"] == "IN_FORCE" and public["vending"] and "mobile" not in public
            assert (await api.get("/vending/vendors", OFFICER, search=winners[0]["covNo"]))["total"] == 1

            # ---- food trucks and the night market ------------------------------------------------------------------
            units = await api.get("/vending/units", INSPECTOR)
            assert units["total"] == 4 and {u["gasState"] for u in units["items"]} >= {"OK", "DUE"}
            due = next(u for u in units["items"] if u["gasState"] == "DUE")
            await api.post(f"/vending/units/{due['licenceNo']}/gas-check", INSPECTOR, {"ok": False}, expect=400)
            checked = await api.post(f"/vending/units/{due['licenceNo']}/gas-check", INSPECTOR, {"ok": True})
            assert checked["unit"]["gasState"] == "OK" and checked["unit"]["gasCheckedOn"] == now.isoformat()
            await api.post(f"/vending/units/{due['licenceNo']}/gas-check", COMMISSIONER, {"ok": True}, expect=403)

            # ---- in the street: a fine, a seizure, a warning -------------------------------------------------------------
            fines = (await api.get("/vending/fines", INSPECTOR))["fines"]
            cov = winners[1]["covNo"]
            await api.post("/vending/actions", INSPECTOR, {"kind": "FINE", "vendor": cov, "place": "Main Bazaar", "fineCode": "NOPE"}, expect=400)
            await api.post("/vending/actions", INSPECTOR, {"kind": "FINE", "place": "Main Bazaar", "fineCode": fines[0]["code"]}, expect=400)
            fine = await api.post("/vending/actions", INSPECTOR, {"kind": "FINE", "vendor": cov, "zoneId": bazaar["id"], "place": "Main Bazaar, near spot 3",
                                                                  "fineCode": "BEYOND_SPOT"})
            assert fine["action"]["status"] == "DUE" and fine["action"]["amount"] == 250 and "appeal within 30 days" in fine["message"]
            await api.post("/vending/actions", INSPECTOR, {"kind": "SEIZURE", "vendorName": "Unknown seller", "place": "Hospital gate", "reason": "No-vending zone"},
                           expect=400)
            seized = await api.post("/vending/actions", INSPECTOR, {"kind": "SEIZURE", "vendorName": "Unknown seller", "place": "Hospital gate",
                                                                    "reason": "Vending in a no-vending zone", "items": ["Basket of bananas"], "perishable": True})
            assert seized["action"]["returnBy"] == now.isoformat() and seized["action"]["vendorStatus"] == "Not counted in the survey"
            warned = await api.post("/vending/actions", OFFICER, {"kind": "WARNING", "vendor": cov, "place": "Main Bazaar", "reason": "After hours"})
            assert warned["action"]["status"] == "DONE"
            assert {a["refNo"] for a in (await api.get(f"/vending/vendors/{cov}", OFFICER))["actions"]} >= {fine["action"]["refNo"], warned["action"]["refNo"]}

            # the fine is paid at the counter; the goods go back
            key = uuid.uuid4().hex
            await api.post(f"/vending/actions/{fine['action']['refNo']}/pay", INSPECTOR, {"mode": "CASH", "idempotencyKey": key}, expect=403)
            paid = await api.post(f"/vending/actions/{fine['action']['refNo']}/pay", OFFICER, {"mode": "CASH", "idempotencyKey": key})
            assert paid["action"]["status"] == "PAID" and paid["receiptNo"].startswith("TLR/") and "day-end close" in paid["message"]
            again = await api.post(f"/vending/actions/{fine['action']['refNo']}/pay", OFFICER, {"mode": "CASH", "idempotencyKey": key})
            assert again["receiptNo"] == paid["receiptNo"]
            await api.post(f"/vending/actions/{fine['action']['refNo']}/pay", OFFICER, {"mode": "CASH", "idempotencyKey": uuid.uuid4().hex}, expect=409)
            today_counter = await api.get("/counter/today", OFFICER)
            assert any(x["receiptNo"] == paid["receiptNo"] and x["amount"] == 250 for x in today_counter["items"])
            back = await api.post(f"/vending/actions/{seized['action']['refNo']}/return", INSPECTOR)
            assert back["action"]["status"] == "RETURNED"
            await api.post(f"/vending/actions/{seized['action']['refNo']}/return", INSPECTOR, expect=409)
            assert (await api.get("/vending/actions", OFFICER, show="fines"))["total"] >= 2
            run = await api.post("/postings/run", ACCOUNTS, base="/api/v1/fin")
            assert not [p for p in run["problems"] if "Trade Licences" in p], run
            assert (await api.get("/postings/exceptions", ACCOUNTS, base="/api/v1/fin", module="TRL"))["total"] == 0, "vending fines have their account"

            # ---- moving vendors out of the junction ----------------------------------------------------------------
            moves = await api.get("/vending/relocations", OFFICER)
            m = moves["items"][0]
            left = [v for v in m["vendors"] if not v["movedOn"]]
            assert moves["total"] == 1 and len(m["vendors"]) == 6 and len(left) == 2
            await api.post(f"/vending/relocations/{m['id']}/moved", INSPECTOR, {"vendorId": left[0]["vendorId"]}, expect=403)
            moved = await api.post(f"/vending/relocations/{m['id']}/moved", OFFICER, {"vendorId": left[0]["vendorId"]})
            assert moved["left"] == 1
            await api.post(f"/vending/relocations/{m['id']}/moved", OFFICER, {"vendorId": left[0]["vendorId"]}, expect=409)
            card = await api.get(f"/vending/vendors/{left[0]['covNo']}", OFFICER)
            assert card["zone"]["code"] == "VZ-01" and card["covNo"] == left[0]["covNo"], "the certificate keeps its number"
            assert (await api.get("/vending/disputes", OFFICER))["total"] == 3
            assert (await api.get("/vending/members", OFFICER))["total"] == 20

            # ---- one city never sees another's ----------------------------------------------------------------------
            assert (await api.get("/vending/zones", ADMIN, tenant="GHMC"))["total"] == 0
            assert (await api.get("/vending/vendors", ADMIN, tenant="GHMC"))["total"] == 0


def test_street_vending_end_to_end():
    asyncio.run(scenario())
