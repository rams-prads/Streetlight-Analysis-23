"""
End-to-end test of Finance phase 4 (banking and closing): bank statements are proved and matched, only certain matches are made
by themselves, what only the bank knew enters through a voucher, a reconciliation needs two people and then holds; accruals undo
themselves; a year closes with provisions, moves its result to the municipal fund, carries open orders and can be reopened; and
the four statements agree with the ledger.

Run from backend/services/core_service:
    python -m pytest tests/fin -q
"""
import asyncio
import datetime
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-close-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.fin_calc import auto_match, bank_date, reconciliation  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.core.ptx_calc import financial_year_start  # noqa: E402
from app.db.fin_models import FinCommitment, FinVendor  # noqa: E402
from app.db.fin_seed import DEMO_PASSWORD  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as WATER_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", DEMO_PASSWORD), "officer": ("accounts.officer@gwmc.gov.in", DEMO_PASSWORD),
    "auditor": ("internal.auditor@gwmc.gov.in", DEMO_PASSWORD), "engineering": ("engineering.dept@gwmc.gov.in", DEMO_PASSWORD),
    "commissioner": ("commissioner@gwmc.gov.in", WATER_PASSWORD),
}


def test_matching_rules():
    day = datetime.date(2026, 11, 10)
    assert bank_date("10-11-2026") == day == bank_date("2026-11-10") == bank_date("10 Nov 2026")

    def item(key, amount, offset=0, reference="", description=""):
        return {"id": key, "amount": Decimal(amount), "date": day + datetime.timedelta(days=offset), "reference": reference,
                "description": description}

    # one reference, several lines adding to the one entry
    found = auto_match([item("s1", "-60", reference="UTR-00012345"), item("s2", "-40", 9, reference="utr 00012345")],
                       [item("b1", "-100", reference="UTR00012345")], 3)
    assert found == [(["s1", "s2"], ["b1"], "REFERENCE")]
    # the same amount near enough, with one partner each; two candidates are left to a person
    assert auto_match([item("s1", "500", 2)], [item("b1", "500")], 3) == [(["s1"], ["b1"], "AMOUNT_DATE")]
    assert auto_match([item("s1", "500", 2)], [item("b1", "500"), item("b2", "500", 1)], 3) == []
    assert auto_match([item("s1", "500", 5)], [item("b1", "500")], 3) == []
    assert auto_match([item("s1", "-500")], [item("b1", "500")], 3) == [], "money out never pairs with money in"
    # a reference whose amounts differ is not matched
    assert auto_match([item("s1", "-90", reference="UTR99999")], [item("b1", "-100", reference="UTR99999")], 3) == []
    r = reconciliation("1000", "900", ["50", "-10"], ["20", "-80"])
    assert (r["depositsNotCredited"], r["paymentsNotPresented"], r["expected"], r["unexplained"]) == (20, 80, 1000, 0)


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, who):
        user, password = PEOPLE[who]
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": password})
        assert r.status_code == 200, f"{who}: {r.text}"
        self.tokens[who] = r.json()["accessToken"]

    async def call(self, method, path, who, expect=(200, 201), body=None, tenant="GWMC", **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[who]}"}
        r = await self.c.request(method, "/api/v1/fin" + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text

    async def get(self, path, who, expect=200, tenant="GWMC", **params):
        return await self.call("GET", path, who, expect, tenant=tenant, **params)

    async def post(self, path, who, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, who, expect, body=body or {}, **params)

    async def put(self, path, who, body, expect=200):
        return await self.call("PUT", path, who, expect, body=body)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in PEOPLE:
                await api.login(who)
            now = today()
            start = financial_year_start(now)
            mark = uuid.uuid4().hex[:6]

            heads = {}
            for skip in (0, 100):
                heads.update({h["code"]: h["id"] for h in (await api.get("/heads", "officer", limit=100, skip=skip))["items"]})
            funds = {f["code"]: f["id"] for f in (await api.get("/funds", "officer", limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/functions", "officer", limit=100))["items"]}

            def line(code, debit=0, credit=0, function="ACC"):
                return {"accountHeadId": heads[code], "functionId": functions[function], "debit": debit, "credit": credit}

            async def balance(code, **params):
                s = (await api.get("/books/ledger", "officer", headId=heads[code], limit=1, **params))["summary"]["closing"]
                return round(s["amount"] * (1 if s["side"] == "Dr" else -1), 2)

            async def voucher(lines, when, kind="JOURNAL", fund="GEN", narration="Test entry", approver="commissioner"):
                made = await api.post("/vouchers", "accountant", {"voucherType": kind, "fundId": funds[fund], "voucherDate": when.isoformat(),
                                                                  "narration": f"{narration} {mark}", "lines": lines, "submit": True})
                return await api.post(f"/vouchers/{made['id']}/approve", approver, {})

            # ---- bank reconciliation -----------------------------------------------------------------------------
            accounts = (await api.get("/recon/accounts", "officer", limit=100))["items"]
            bank = next(a for a in accounts if a["accountCode"] == "4502101")
            untouched = next(a for a in accounts if a["accountCode"] == "4502102")
            await api.get("/recon/accounts", "engineering", expect=403)
            other = await api.get("/recon/accounts", "officer", expect=(200, 403), tenant="NOWHERE")
            assert not isinstance(other, dict) or not other.get("items")
            await api.get("/recon/position", "officer", expect=400, bankAccountId=untouched["id"], asOf=now.isoformat())

            if bank["statementsTo"]:  # the demo statements exist from the month after the books began
                end = datetime.date.fromisoformat(bank["statementsTo"])
                position = await api.get("/recon/position", "officer", bankAccountId=bank["id"], asOf=end.isoformat())
                assert position["unexplained"] == 0, position
                worklist = await api.get("/recon/lines", "officer", bankAccountId=bank["id"], search="CHARGES")
                assert worklist["total"] == 1 and worklist["items"][0]["amount"] == -590
                charges = worklist["items"][0]
                # only the bank knew the charges: a voucher, approved by someone else, answers to the line
                await api.post(f"/recon/lines/{charges['id']}/voucher", "officer",
                               {"headId": heads["4311001"], "functionId": functions["ACC"], "narration": "Not allowed"}, expect=400)
                made = await api.post(f"/recon/lines/{charges['id']}/voucher", "accountant",
                                      {"headId": heads["2407001"], "functionId": functions["ACC"], "narration": "Bank charges"})
                await api.post(f"/recon/lines/{charges['id']}/voucher", "accountant",
                               {"headId": heads["2407001"], "functionId": functions["ACC"], "narration": "Bank charges again"}, expect=409)
                await api.post(f"/vouchers/{made['voucherId']}/approve", "officer", {})
                assert (await api.get("/recon/lines", "officer", bankAccountId=bank["id"], search="CHARGES"))["total"] == 0
                matches = await api.get("/recon/matches", "officer", bankAccountId=bank["id"], search="CHG-DEMO")
                assert matches["total"] == 1 and matches["items"][0]["rule"] == "ENTRY" and not matches["items"][0]["locked"]

                # by hand: sides must be equal; undoing and matching again
                group = matches["items"][0]
                await api.post(f"/recon/matches/{group['groupId']}/undo", "accountant")
                interest = (await api.get("/recon/lines", "officer", bankAccountId=bank["id"], search="INTEREST"))["items"][0]
                await api.post("/recon/match", "accountant", {"bankAccountId": bank["id"], "statementLineIds": [interest["id"]],
                                                              "entryIds": [group["entries"][0]["id"]]}, expect=400)
                await api.post("/recon/match", "accountant", {"bankAccountId": bank["id"], "statementLineIds": [group["lines"][0]["id"]],
                                                              "entryIds": [group["entries"][0]["id"]]})

                # the position holds with whatever is matched, and a reconciliation needs a second person
                position = await api.get("/recon/position", "officer", bankAccountId=bank["id"], asOf=end.isoformat())
                assert position["unexplained"] == 0
                row = await api.post("/recon/reconciliations", "officer", {"bankAccountId": bank["id"], "asOf": end.isoformat()})
                await api.post(f"/recon/reconciliations/{row['id']}/approve", "officer", {}, expect=403)
                approved = await api.post(f"/recon/reconciliations/{row['id']}/approve", "commissioner", {})
                assert approved["status"] == "APPROVED"
                locked = (await api.get("/recon/matches", "officer", bankAccountId=bank["id"], search="CHG-DEMO"))["items"][0]
                assert locked["locked"]
                await api.post(f"/recon/matches/{locked['groupId']}/undo", "accountant", expect=409)
                statement = (await api.get("/recon/statements", "officer", bankAccountId=bank["id"], limit=1))["items"][0]
                await api.call("DELETE", f"/recon/statements/{statement['id']}", "accountant", expect=409)
                export = await api.get(f"/recon/reconciliations/{row['id']}/export", "auditor")
                assert "Balance on the statement" in export

            # loading statements for another account: proved before anything is saved, and each follows the last
            wsf = {"bankAccountId": untouched["id"], "from": start.isoformat(), "to": now.isoformat(), "openingBalance": 100,
                   "closingBalance": 150, "csv": f"date,description,reference,withdrawal,deposit\n{start.isoformat()},Test credit,,,60"}
            await api.post("/recon/statements", "accountant", wsf, expect=400)
            loaded = await api.post("/recon/statements", "accountant", {**wsf, "closingBalance": 160})
            await api.post("/recon/statements", "accountant", {**wsf, "closingBalance": 160}, expect=400)
            await api.call("DELETE", f"/recon/statements/{loaded['id']}", "accountant")

            # ---- accruals ----------------------------------------------------------------------------------------
            # (needs a month of this year that has ended; the demo books keep the latest ones open)
            when = now.replace(day=1) - datetime.timedelta(days=1)
            if when >= start:
                accrual = {"voucherDate": when.isoformat(), "fundId": funds["GEN"], "narration": f"Wages earned {mark}",
                           "lines": [line("2101001", 5000), line("3501201", 0, 5000)]}
                await api.post("/closing/accruals", "accountant", {**accrual, "voucherDate": now.isoformat()}, expect=400)
                await api.post("/closing/accruals", "officer",
                               {**accrual, "lines": [line("4311001", 5000), line("3501201", 0, 5000)]}, expect=400)
                await api.post("/closing/accruals", "accountant",
                               {**accrual, "lines": [line("2101001", 5000), line("4501001", 0, 5000)]}, expect=400)
                before = await balance("3501201")
                made = await api.post("/closing/accruals", "accountant", accrual)
                await api.post(f"/vouchers/{made['voucherId']}/approve", "officer", {})
                listed = (await api.get("/closing/accruals", "officer", search=mark))["items"][0]
                assert listed["status"] == "POSTED" and listed["reversal"], listed
                assert listed["reverseOn"] == now.replace(day=1).isoformat()
                assert await balance("3501201") == before, "the accrual and its reversal cancel out"

            # ---- closing rules and month checks ------------------------------------------------------------------
            await api.put("/closing/setup", "accountant", {"requireReconciliation": True, "billCutoff": "04-30", "reason": "Test rule"}, expect=403)
            rules = (await api.get("/closing/setup", "officer"))
            await api.put("/closing/setup", "officer", {"requireReconciliation": False, "billCutoff": "02-30", "reason": "Test rule"}, expect=400)
            current = (await api.get("/years", "officer", search=str(start.year)))["items"][0]
            months = await api.get(f"/years/{current['id']}/periods", "officer")
            checks = await api.get(f"/closing/months/{months[-1]['id']}", "officer")
            assert not checks["canClose"] and any(c["key"] == "YEAR_END" for c in checks["checks"])

            # ---- the year before: results, provisions, close, reopen ---------------------------------------------
            # make room: the months of this year that are closed are opened again, so a reversal can be dated 1 April
            for period in reversed([p for p in months if p["status"] == "CLOSED"]):
                await api.post(f"/periods/{period['id']}/reopen", "commissioner", {"reason": "Test of the earlier year"})
            old_start = datetime.date(start.year - 1, 4, 1)
            old_end = datetime.date(start.year, 3, 31)
            found = (await api.get("/years", "officer", search=f"{start.year - 1}-"))["items"]
            old = next((y for y in found if y["startDate"] == old_start.isoformat()), None) or \
                await api.post("/years", "officer", {"startYear": start.year - 1})
            await voucher([line("4502101", 90000), line("1808001", 0, 90000)], datetime.date(start.year - 1, 6, 10), "RECEIPT")
            await voucher([line("2201001", 30000), line("4502101", 0, 30000)], datetime.date(start.year - 1, 7, 12), "PAYMENT")
            await voucher([line("2722001", 7000), line("4102001", 0, 7000)], datetime.date(start.year - 1, 8, 1))

            view = await api.get(f"/closing/years/{old['id']}", "officer")
            assert not view["canPrepare"] and any(c["key"] == "MONTHS" and not c["ok"] for c in view["checks"])
            general = next(f for f in view["figures"] if f["fundCode"] == "GEN")
            assert general["surplus"] == 53000, general

            # a bill of that year that arrived after it ended needs a provision
            async with AsyncSessionLocal() as db:
                vendor = await db.scalar(select(FinVendor).where(FinVendor.tenant_id == "GWMC", FinVendor.name.ilike("%Srinivas%")))
                order = FinCommitment(tenant_id="GWMC", number=f"T-{mark}", kind="SANCTION", reference="Old sanction", vendor_id=vendor.id,
                                      year_id=old["id"], fund_id=funds["GEN"], account_head_id=heads["2205101"], function_id=functions["ACC"],
                                      amount=Decimal("10000"), order_date=datetime.date(start.year, 1, 5), description="Carried order",
                                      created_by="test")
                db.add(order)
                await db.commit()
                vendor_id, order_id = vendor.id, order.id
            bill = await api.post("/bills", "accountant", {
                "billType": "LEGAL", "vendorId": vendor_id, "fundId": funds["GEN"], "invoiceNo": f"OLD-{mark}",
                "invoiceDate": datetime.date(start.year, 3, 20).isoformat(), "receivedDate": datetime.date(start.year, 4, 10).isoformat(),
                "narration": f"Fees of last March {mark}",
                "lines": [{"accountHeadId": heads["2205101"], "functionId": functions["ACC"], "amount": 8000}]})
            candidates = await api.get(f"/closing/years/{old['id']}/provisions", "officer", search=mark)
            assert [c["id"] for c in candidates["items"]] == [bill["id"]]
            made = await api.post(f"/closing/years/{old['id']}/provisions", "accountant", {"billIds": [bill["id"]]})
            assert made["made"] == 1
            await api.post(f"/closing/years/{old['id']}/provisions", "accountant", {"billIds": [bill["id"]]}, expect=409)
            waiting = (await api.get("/closing/accruals", "officer", kind="PROVISION", search=bill["billNo"]))["items"][0]
            await api.post(f"/vouchers/{waiting['voucherId']}/approve", "officer", {})
            done = (await api.get("/closing/accruals", "officer", kind="PROVISION", search=bill["billNo"]))["items"][0]
            assert done["reverseOn"] == start.isoformat() and done["reversal"]

            periods = await api.get(f"/years/{old['id']}/periods", "officer")
            await api.post(f"/periods/{periods[-1]['id']}/close", "officer", {"reason": "Not like this"}, expect=409)
            for period in periods[:-1]:
                if period["status"] == "OPEN":
                    await api.post(f"/periods/{period['id']}/close", "officer", {"reason": "Month end"})

            view = await api.get(f"/closing/years/{old['id']}", "officer")
            assert view["canPrepare"], [c for c in view["checks"] if not c["ok"]]
            assert next(f for f in view["figures"] if f["fundCode"] == "GEN")["surplus"] == 45000
            await api.post(f"/closing/years/{old['id']}/close", "accountant", {}, expect=403)
            asked = await api.post(f"/closing/years/{old['id']}/close", "officer", {"note": "Test close"})
            close_id = asked["close"]["id"]
            await api.post(f"/closing/year-closes/{close_id}/approve", "officer", {}, expect=403)
            municipal_before = await balance("3101001", to=old_end.isoformat(), **{"from": old_start.isoformat()})
            closed = await api.post(f"/closing/year-closes/{close_id}/approve", "commissioner", {})
            assert closed["closed"] and closed["carriedOrders"] >= 1
            assert await balance("3101001", to=old_end.isoformat(), **{"from": old_start.isoformat()}) == municipal_before - 45000
            assert await balance("1808001", to=old_end.isoformat(), **{"from": old_start.isoformat()}) == 0
            trial = await api.get("/books/trial-balance", "officer", asOf=old_end.isoformat(), search="1808001")
            assert trial["items"][0]["closing"]["amount"] == 0 and trial["summary"]["balanced"]
            before_close = await api.get("/books/trial-balance", "officer", asOf=old_end.isoformat(), search="1808001", includeClosing=False)
            assert before_close["items"][0]["closing"] == {"amount": 90000.0, "side": "Cr"}
            async with AsyncSessionLocal() as db:
                assert (await db.scalar(select(FinCommitment.year_id).where(FinCommitment.id == order_id))) == current["id"]

            await api.post(f"/periods/{periods[-1]['id']}/reopen", "commissioner", {"reason": "Not like this"}, expect=409)
            closing_voucher = (await api.get("/vouchers", "officer", type="CLOSING", limit=1))["items"][0]
            await api.post(f"/vouchers/{closing_voucher['id']}/reverse", "officer",
                           {"reversalDate": old_end.isoformat(), "reason": "Not like this"}, expect=409)

            # ---- statements --------------------------------------------------------------------------------------
            await api.get("/statements/balance-sheet", "engineering", expect=403)
            for year_id in (old["id"], current["id"]):
                sheet = await api.get("/statements/balance-sheet", "auditor", yearId=year_id)
                assert sheet["check"]["ok"], sheet["totals"]
                income = await api.get("/statements/income-expenditure", "auditor", yearId=year_id)
                money = await api.get("/statements/receipts-payments", "auditor", yearId=year_id)
                assert money["check"]["ok"]
                flow = await api.get("/statements/cash-flow", "auditor", yearId=year_id)
                assert flow["check"]["ok"], flow
                assert flow["sections"][0]["rows"][0]["current"] == income["totals"][0]["current"]
                assert money["totals"][0]["current"] == flow["totals"][-1]["current"]
            past = await api.get("/statements/income-expenditure", "auditor", yearId=old["id"], fundId=funds["GEN"])
            assert past["closed"] and past["totals"][0]["current"] == 45000, past["totals"]
            flow = await api.get("/statements/cash-flow", "auditor", yearId=old["id"], fundId=funds["GEN"])
            assert flow["sections"][0]["rows"][1]["current"] == 7000, "depreciation moved no money"
            sheet = await api.get("/statements/balance-sheet", "auditor", yearId=old["id"], fundId=funds["GEN"])
            assert not any(r["name"].startswith("Surplus") and r["current"] for r in sheet["sections"][0]["rows"]), "moved to the municipal fund"
            csv = await api.get("/statements/balance-sheet/export", "auditor", yearId=old["id"])
            assert "Total assets" in csv
            await api.put("/statements/notes", "accountant", {"yearId": old["id"], "text": "x"}, expect=403)
            await api.put("/statements/notes", "officer", {"yearId": old["id"], "text": f"Note {mark}"})
            assert mark in (await api.get("/statements/cash-flow", "auditor", yearId=old["id"]))["notes"]
            await api.put("/statements/setup", "officer", {"investing": ["1808001"]}, expect=400)

            # ---- reopening ---------------------------------------------------------------------------------------
            await api.post(f"/closing/year-closes/{close_id}/reopen", "officer", {"reason": "Audit entry"}, expect=403)
            reopened = await api.post(f"/closing/year-closes/{close_id}/reopen", "commissioner", {"reason": "Audit entry"})
            assert not reopened["closed"] and reopened["close"]["status"] == "REOPENED"
            assert await balance("1808001", to=old_end.isoformat(), **{"from": old_start.isoformat()}) == -90000
            async with AsyncSessionLocal() as db:
                assert (await db.scalar(select(FinCommitment.year_id).where(FinCommitment.id == order_id))) == old["id"]
            assert rules["billCutoff"] == "04-30"


def test_banking_and_closing_end_to_end():
    asyncio.run(scenario())
