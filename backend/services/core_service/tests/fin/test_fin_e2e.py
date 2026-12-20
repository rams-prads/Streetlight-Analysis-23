"""
End-to-end test of Module 4 (Finance & Accounting), phase 1 (the books), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/fin -q

The app is started in-process (lifespan runs the core and module seeds), then the rules of the books are driven through the
HTTP API with real sign-ins for each finance role.
"""
import asyncio
import datetime
import os
import tempfile
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.core.fin_calc import VoucherError, check_lines, months_of_year, voucher_number  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.main import app  # noqa: E402

F = "/api/v1/fin"
ACCOUNTANT = "accountant@gwmc.gov.in"
OFFICER = "accounts.officer@gwmc.gov.in"
AUDITOR = "internal.auditor@gwmc.gov.in"
CASHIER = "cashier@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
PASSWORDS = {ACCOUNTANT: "Finance@123", OFFICER: "Finance@123", AUDITOR: "Finance@123", CASHIER: "Water@123",
             COMMISSIONER: "Water@123", ADMIN: "Admin@123"}


def test_voucher_rules():
    line = lambda dr=0, cr=0, kind="": {"debit": dr, "credit": cr, "kind": kind}  # noqa: E731
    assert check_lines("JOURNAL", [line(dr="10.50"), line(cr="10.50")]) == Decimal("10.50")
    for kind, lines, words in [
        ("JOURNAL", [line(dr=10)], "at least two lines"),
        ("JOURNAL", [line(dr=10), line(cr=9)], "differ"),
        ("JOURNAL", [line(dr=10, cr=10), line(cr=0)], "not both"),
        ("JOURNAL", [line(dr=-5), line(cr=-5)], "negative"),
        ("RECEIPT", [line(dr=10), line(cr=10, kind="BANK")], "receipt voucher"),
        ("PAYMENT", [line(dr=10, kind="BANK"), line(cr=10)], "payment voucher"),
        ("CONTRA", [line(dr=10, kind="BANK"), line(cr=10)], "contra"),
    ]:
        with pytest.raises(VoucherError, match=words):
            check_lines(kind, lines)
    months = months_of_year(2026)
    assert [months[0][0], months[8][0], months[9][0], months[11][0]] == ["2026-04", "2026-12", "2027-01", "2027-03"]
    assert months[10][2] == datetime.date(2027, 2, 28)
    assert voucher_number("PAYMENT", "GEN", "2026-27", 7) == "PV/GEN/2026-27/000007"


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def call(self, method, path, user, expect=(200, 201), body=None, tenant="GWMC", **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}
        r = await self.c.request(method, F + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text

    async def get(self, path, user, expect=200, tenant="GWMC", **params):
        return await self.call("GET", path, user, expect, tenant=tenant, **params)

    async def post(self, path, user, body=None, expect=(200, 201), tenant="GWMC"):
        return await self.call("POST", path, user, expect, body=body or {}, tenant=tenant)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)
            now = today()

            # ---- access and seed sanity ---------------------------------------------------------------------
            access = await api.get("/access", ACCOUNTANT)
            assert access["chartSource"] == "SAMPLE" and access["hasChart"]
            assert "voucher.prepare" in access["permissions"] and "voucher.approve" not in access["permissions"]
            funds = {f["code"]: f["id"] for f in (await api.get("/funds", ACCOUNTANT, limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/functions", ACCOUNTANT, limit=100))["items"]}
            # every posting account, page by page: the sample chart has more than one page of them
            heads, skip = {}, 0
            while True:
                chunk = await api.get("/heads", ACCOUNTANT, limit=100, skip=skip, postingOnly=True)
                heads.update({h["code"]: h["id"] for h in chunk["items"]})
                skip += 100
                if skip >= chunk["total"]:
                    break
            for code in ("4501001", "4502101", "2201201", "2301001", "3101001"):
                assert code in heads, code
            trial = await api.get("/books/trial-balance", ACCOUNTANT, limit=100)
            assert trial["summary"]["balanced"] and trial["summary"]["closingDebit"] > 0
            fund_row = next(r for r in trial["items"] if r["code"] == "3101001")
            assert fund_row["opening"]["amount"] > 0 and fund_row["credit"] == 0, "opening balances are the opening, not the year's entries"

            def voucher(kind, rows, when=None, fund="GEN", submit=True, narration="Test voucher for the books"):
                return {"voucherType": kind, "fundId": funds[fund], "voucherDate": (when or now).isoformat(), "narration": narration,
                        "submit": submit, "lines": [{"accountHeadId": heads[c], "functionId": functions["GAD"], "debit": dr, "credit": cr}
                                                    for c, dr, cr in rows]}

            # ---- the rules a voucher must keep --------------------------------------------------------------
            await api.post("/vouchers", ACCOUNTANT, voucher("JOURNAL", [("2201201", 100, 0), ("4502101", 0, 90)]), expect=400)
            await api.post("/vouchers", ACCOUNTANT, voucher("PAYMENT", [("2201201", 100, 0), ("3101001", 0, 100)]), expect=400)
            await api.post("/vouchers", ACCOUNTANT, voucher("JOURNAL", [("2201201", 100, 0), ("4502101", 0, 100)],
                                                            when=now + datetime.timedelta(days=2)), expect=400)
            await api.post("/vouchers", AUDITOR, voucher("JOURNAL", [("2201201", 100, 0), ("4502101", 0, 100)]), expect=403)

            before = (await api.get("/books/ledger", ACCOUNTANT, headId=heads["2201201"]))["summary"]
            made = await api.post("/vouchers", ACCOUNTANT, voucher("PAYMENT", [("2201201", "1234.56", 0), ("4502101", 0, "1234.56")]))
            assert made["status"] == "SUBMITTED" and made["voucherNo"] is None and made["total"] == 1234.56
            untouched = (await api.get("/books/ledger", ACCOUNTANT, headId=heads["2201201"]))["summary"]
            assert untouched["closing"] == before["closing"], "a voucher waiting for approval is not yet in the books"

            await api.post(f"/vouchers/{made['id']}/approve", ACCOUNTANT, expect=403)
            posted = await api.post(f"/vouchers/{made['id']}/approve", OFFICER)
            assert posted["status"] == "POSTED" and posted["voucherNo"].startswith("PV/GEN/")
            await api.post(f"/vouchers/{made['id']}/approve", COMMISSIONER, expect=409)
            await api.post(f"/vouchers/{made['id']}/discard", ACCOUNTANT, expect=409)
            await api.call("PUT", f"/vouchers/{made['id']}", ACCOUNTANT, 409,
                           body=voucher("PAYMENT", [("2201201", 5, 0), ("4502101", 0, 5)]))
            after = (await api.get("/books/ledger", ACCOUNTANT, headId=heads["2201201"]))["summary"]
            assert round(after["debit"] - before["debit"], 2) == 1234.56

            # the preparer never approves, not even an officer or the platform administrator
            for person in (OFFICER, ADMIN):
                own = await api.post("/vouchers", person, voucher("JOURNAL", [("2201201", 50, 0), ("3501001", 0, 50)]))
                refused = await api.post(f"/vouchers/{own['id']}/approve", person, expect=403)
                assert "prepared" in refused["detail"]
                taken_back = await api.post(f"/vouchers/{own['id']}/recall", person)
                assert taken_back["status"] == "DRAFT"
                await api.post(f"/vouchers/{own['id']}/discard", person)

            # above the officer's limit only the commissioner may approve
            large = await api.post("/vouchers", ACCOUNTANT, voucher("PAYMENT", [("2301001", 2500000, 0), ("4502101", 0, 2500000)]))
            refused = await api.post(f"/vouchers/{large['id']}/approve", OFFICER, expect=403)
            assert "limit" in refused["detail"]
            rejected = await api.post(f"/vouchers/{large['id']}/reject", COMMISSIONER, {"reason": "Attach the demand notice"})
            assert rejected["status"] == "REJECTED"
            resent = await api.post(f"/vouchers/{large['id']}/submit", ACCOUNTANT)
            assert resent["status"] == "SUBMITTED"
            assert (await api.post(f"/vouchers/{large['id']}/approve", COMMISSIONER))["status"] == "POSTED"

            # ---- a mistake is reversed, never edited --------------------------------------------------------
            reversal = await api.post(f"/vouchers/{made['id']}/reverse", ACCOUNTANT,
                                      {"reversalDate": now.isoformat(), "reason": "Entered against the wrong account"})
            assert reversal["status"] == "SUBMITTED" and reversal["isReversal"]
            await api.post(f"/vouchers/{made['id']}/reverse", ACCOUNTANT,
                           {"reversalDate": now.isoformat(), "reason": "Entered twice by mistake"}, expect=409)
            await api.post(f"/vouchers/{reversal['id']}/approve", OFFICER)
            original = await api.get(f"/vouchers/{made['id']}", ACCOUNTANT)
            assert original["isReversed"] and original["reversedBy"]["id"] == reversal["id"] and not original["can"]["reverse"]
            netted = (await api.get("/books/ledger", ACCOUNTANT, headId=heads["2201201"]))["summary"]
            assert netted["closing"] == before["closing"]

            # ---- ledger: running balance survives paging; trial balance agrees ------------------------------
            bank = await api.get("/books/ledger", ACCOUNTANT, headId=heads["4502101"], limit=5)
            last = await api.get("/books/ledger", ACCOUNTANT, headId=heads["4502101"], limit=5, skip=bank["total"] - 1)
            assert last["items"][-1]["balance"] == bank["summary"]["closing"]
            assert bank["summary"]["opening"]["amount"] > 0 and all(r["voucherType"] != "OPENING" for r in bank["items"])
            trial = await api.get("/books/trial-balance", OFFICER, limit=5)
            assert trial["summary"]["balanced"] and trial["summary"]["closingDebit"] == trial["summary"]["closingCredit"]
            assert len(trial["items"]) == 5 and trial["total"] > 5
            narrowed = await api.get("/books/trial-balance", OFFICER, search="4502101")
            assert narrowed["total"] == 1 and narrowed["summary"]["closingDebit"] == trial["summary"]["closingDebit"]
            assert narrowed["items"][0]["closing"] == bank["summary"]["closing"]
            assert "SAMPLE CHART" in await api.get("/books/trial-balance/export", OFFICER)
            assert "SAMPLE CHART" in await api.get("/books/ledger/export", OFFICER, headId=heads["4502101"])

            # ---- who sees what ------------------------------------------------------------------------------
            held = await api.get("/books/cash-accounts", CASHIER)
            assert {i["kind"] for i in held["items"]} >= {"CASH", "BANK"}
            await api.get("/books/ledger", CASHIER, headId=heads["4501001"])
            await api.get("/books/ledger", CASHIER, 403, headId=heads["2201201"])
            await api.get("/books/trial-balance", CASHIER, 403)
            await api.get("/vouchers", CASHIER, 403)
            # another city is refused outright (it used to answer with an empty list)
            await api.get("/vouchers", ACCOUNTANT, 403, tenant="GHMC")
            await api.get(f"/vouchers/{made['id']}", ACCOUNTANT, 403, tenant="GHMC")
            dashboard = await api.get("/dashboard", OFFICER)
            assert dashboard["setup"]["openingPosted"] and dashboard["work"]["toApprove"] >= 2 and dashboard["money"]["held"] > 0

            # ---- months close in order, and a closed month takes nothing ------------------------------------
            years = await api.get("/years", OFFICER)
            periods = await api.get(f"/years/{years['items'][0]['id']}/periods", OFFICER)
            closed = [p for p in periods if p["status"] == "CLOSED"]
            if closed:
                shut = datetime.date.fromisoformat(closed[-1]["startDate"])
                refused = await api.post("/vouchers", ACCOUNTANT, voucher("JOURNAL", [("2201201", 5, 0), ("3501001", 0, 5)], when=shut), expect=409)
                assert "closed" in refused["detail"]
                await api.post(f"/periods/{closed[-1]['id']}/reopen", OFFICER, {"reason": "Late bill arrived"}, expect=403)
                await api.post(f"/periods/{closed[0]['id']}/reopen", COMMISSIONER, {"reason": "Late bill arrived"},
                               expect=409 if len(closed) > 1 else 200)
            ended = [p for p in periods if p["status"] == "OPEN" and datetime.date.fromisoformat(p["endDate"]) < now]
            if len(ended) > 1:
                await api.post(f"/periods/{ended[1]['id']}/close", OFFICER, {"reason": "Month end"}, expect=409)
            if ended:
                assert (await api.post(f"/periods/{ended[0]['id']}/close", OFFICER, {"reason": "Month end"},
                                       expect=(200, 409)))
            running = next(p for p in periods if p["startDate"] <= now.isoformat() <= p["endDate"])
            await api.post(f"/periods/{running['id']}/close", OFFICER, {"reason": "Too early"}, expect=(400, 409))

            # ---- masters ------------------------------------------------------------------------------------
            await api.post("/heads", ACCOUNTANT, {"code": "2201202", "name": "Postage", "headType": "EXPENSE"}, expect=403)
            new = await api.post("/heads", OFFICER, {"code": "2201202", "name": "Postage", "headType": "EXPENSE", "parentCode": "2200000"})
            assert new["isPosting"]
            await api.post("/heads", OFFICER, {"code": "2201202", "name": "Postage", "headType": "EXPENSE"}, expect=409)
            await api.post("/heads", OFFICER, {"code": "2201203", "name": "Courier", "headType": "INCOME", "parentCode": "2200000"}, expect=400)
            await api.call("PUT", f"/heads/{heads['4502101']}", OFFICER, 409,
                           body={"name": "Municipal fund bank account", "parentCode": "4500000", "isPosting": True, "kind": "BANK",
                                 "isActive": False})
            bad = await api.post("/heads/import", OFFICER, {"csv": "code,name,type\n9,Ok name,ASSET\n10,Bad,THING\n", "reason": "Trying a file"},
                                 expect=400)
            assert "Row 3" in bad["detail"]
            assert (await api.get("/heads", OFFICER, search="Ok name"))["total"] == 0, "a file with one bad row loads nothing"
            loaded = await api.post("/heads/import", OFFICER, {"csv": "code,name,type,parentCode\n2201204,Advertising,EXPENSE,2200000\n",
                                                                "reason": "Adding one account"})
            assert loaded["created"] == 1
            await api.post("/funds", OFFICER, {"code": "SBM", "name": "Swachh Bharat fund"})
            await api.post("/years", OFFICER, {"startYear": int(years["items"][0]["code"][:4])}, expect=409)

            # ---- opening balances arrive as one voucher for approval ----------------------------------------
            sbm = next(f for f in (await api.get("/funds", OFFICER, search="SBM"))["items"])
            body = {"fundId": sbm["id"], "yearId": years["items"][0]["id"], "functionId": functions["SWM"]}
            uneven = await api.post("/opening-balances", OFFICER, {**body, "csv": "code,debit,credit\n4504001,1000,0\n3101001,0,900\n"},
                                    expect=(400, 409))
            assert "differ" in uneven["detail"] or "closed" in uneven["detail"]
            if not closed:
                opening = await api.post("/opening-balances", OFFICER, {**body, "csv": "code,debit,credit\n4504001,1000,0\n3101001,0,1000\n"})
                assert opening["voucherType"] == "OPENING" and opening["status"] == "SUBMITTED"
                await api.post("/opening-balances", OFFICER, {**body, "csv": "code,debit,credit\n4504001,1,0\n3101001,0,1\n"}, expect=409)

            # ---- the roles matrix knows the module ----------------------------------------------------------
            r = await client.get("/api/v1/iam/permissions/FIN/matrix",
                                 headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {api.tokens[ADMIN]}"})
            assert r.status_code == 200, r.text
            assert any(p["key"] == "voucher.approve" and p["label"] for p in r.json()["permissions"])


def test_books_end_to_end():
    asyncio.run(scenario())
