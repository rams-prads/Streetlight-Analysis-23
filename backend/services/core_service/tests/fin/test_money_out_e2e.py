"""
End-to-end test of Finance phase 3 (money out), against a fresh SQLite database: payees are verified by a second person,
spending is held to the budget, bills deduct and recover what the rules say, payments need two people and only what the bank
paid reaches the books, and undoing a bill or a payment puts everything back.

Run from backend/services/core_service:
    python -m pytest tests/fin -q
"""
import asyncio
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-out-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.fin_calc import budget_available, deduction_amount, gstin_check_digit, gstin_problem  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.db.fin_seed import DEMO_PASSWORD  # noqa: E402
from app.db.ptx_models import PtxLedger, PtxProperty  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as WATER_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", DEMO_PASSWORD), "officer": ("accounts.officer@gwmc.gov.in", DEMO_PASSWORD),
    "auditor": ("internal.auditor@gwmc.gov.in", DEMO_PASSWORD), "engineering": ("engineering.dept@gwmc.gov.in", DEMO_PASSWORD),
    "commissioner": ("commissioner@gwmc.gov.in", WATER_PASSWORD),
}


def test_money_out_rules():
    assert deduction_amount("2", "100000", "100000", "30000") == Decimal("2000.00")
    assert deduction_amount("2", "30000", "30000", "30000") == 0, "only above the threshold"
    assert deduction_amount("2", "100000", "4800000", "250000") == Decimal("2000.00"), "the contract value qualifies"
    first = "36AAHFS1234K1Z"
    good = first + gstin_check_digit(first)
    assert gstin_problem(good, "AAHFS1234K") == ""
    assert "different PAN" in gstin_problem(good, "ABCPW4321L")
    wrong = first + ("A" if good[-1] != "A" else "B")
    assert "last character" in gstin_problem(wrong)
    assert budget_available("100", "20", "50", "30", "10") == Decimal("30.00")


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


async def add_refund(amount) -> str:
    """The ledger row Property Tax writes when a refund of excess payment is approved. Returns the property's number."""
    async with AsyncSessionLocal() as db:
        prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == "GWMC").limit(1))
        db.add(PtxLedger(tenant_id="GWMC", property_id=prop.id, ward_id=prop.ward_id, entry_date=today(), txn_type="REFUND", component="REFUND",
                         bucket="ADVANCE", account_head="AH-PTX-3403", amount=Decimal(amount), narration="Excess payment refunded",
                         created_by="test"))
        await db.commit()
        return prop.upin


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in PEOPLE:
                await api.login(who)
            now = today().isoformat()
            mark = uuid.uuid4().hex[:6]

            heads = {}
            for skip in (0, 100):
                heads.update({h["code"]: h["id"] for h in (await api.get("/heads", "officer", limit=100, skip=skip))["items"]})
            funds = {f["code"]: f["id"] for f in (await api.get("/funds", "officer", limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/functions", "officer", limit=100))["items"]}

            async def balance(code):
                s = (await api.get("/books/ledger", "officer", headId=heads[code], limit=1))["summary"]["closing"]
                return round(s["amount"] * (1 if s["side"] == "Dr" else -1), 2)

            async def payee(name):
                found = (await api.get("/vendors", "officer", search=name))["items"]
                assert len(found) == 1, name
                return found[0]

            balaji, advocate, anitha = await payee("Balaji"), await payee("Srinivas"), await payee("Anitha")
            rules = {r["code"]: r["id"] for r in (await api.get("/deduction-rules", "officer"))["items"]}

            # ---- payees ------------------------------------------------------------------------------------------
            new = {"kind": "SUPPLIER", "name": f"Test Supplies {mark}", "bankName": "Some Bank", "accountNumber": "123456789", "ifsc": "SBIN0001234"}
            await api.post("/vendors", "accountant", {**new, "pan": "WRONG"}, expect=400)
            await api.post("/vendors", "accountant", {**new, "gstin": "36AAHFS1234K1Z0", "pan": "AAHFS1234K"}, expect=(400, 409))
            await api.post("/vendors", "accountant", {**new, "ifsc": None}, expect=400)
            await api.post("/vendors", "accountant", {**new, "tdsRuleId": rules["TDS-194C"]}, expect=400)  # no PAN
            await api.post("/vendors", "accountant", {**new, "pan": "AAHFS1234K"}, expect=409)  # one record per PAN
            await api.post("/vendors", "auditor", new, expect=403)
            made = await api.post("/vendors", "officer", new)
            assert made["status"] == "PENDING" and not made["can"]["verify"]
            await api.post(f"/vendors/{made['id']}/verify", "officer", expect=403)  # their own entry
            await api.post(f"/vendors/{made['id']}/verify", "accountant", expect=403)
            assert (await api.post(f"/vendors/{made['id']}/verify", "commissioner"))["status"] == "ACTIVE"
            changed = await api.put(f"/vendors/{made['id']}", "accountant", {**new, "accountNumber": "999999999"})
            assert changed["status"] == "PENDING", "a changed bank account is verified again"
            await api.get("/vendors", "officer", 403, tenant="GHMC")  # another city is refused outright

            # ---- budget in force and where a line stands -----------------------------------------------------------
            year = (await api.get("/budgets", "officer"))["items"][-1]
            budgets = (await api.get("/budgets", "officer", yearId=year["yearId"]))["items"]
            assert [b["status"] for b in budgets] == ["APPROVED"]

            async def line(code, function):
                rows = (await api.get("/budget/position", "officer", search=code, fundId=funds["GEN"], limit=100))["items"]
                return next((r for r in rows if r["accountCode"] == code and r["functionId"] == functions[function]), None)

            drain = await line("4103001", "PWR")
            assert drain["budget"] == 15000000 and drain["actual"] == 1180000 and drain["committed"] == 3620000
            assert drain["available"] == 15000000 - 1180000 - 3620000

            works = next(c for c in (await api.get("/commitments", "officer", search="WO/PWR/18"))["items"])
            assert works["remaining"] == 3620000
            order = {"kind": "WORK_ORDER", "reference": f"WO-{mark}", "vendorId": balaji["id"], "fundId": funds["GEN"],
                     "accountHeadId": heads["2305002"], "functionId": functions["PWR"], "amount": 90000000, "orderDate": now,
                     "description": "Far more than the line has"}
            refused = await api.post("/commitments", "accountant", order, expect=400)
            assert "Not enough budget" in refused["detail"]

            # money moves between lines only when someone else approves
            move = {"fundId": funds["GEN"], "fromHeadId": heads["2201001"], "fromFunctionId": functions["GAD"], "toHeadId": heads["2201201"],
                    "toFunctionId": functions["GAD"], "amount": 40000, "reason": "Internet charges revised"}
            await api.post("/reappropriations", "officer", {**move, "amount": 99999999}, expect=400)
            asked = await api.post("/reappropriations", "officer", move)
            await api.post(f"/reappropriations/{asked['id']}/approve", "officer", expect=403)
            before = await line("2201201", "GAD")
            await api.post(f"/reappropriations/{asked['id']}/approve", "commissioner")
            after = await line("2201201", "GAD")
            assert after["moved"] == before["moved"] + 40000 and after["available"] == before["available"] + 40000

            revised = await api.post("/budgets", "accountant", {"yearId": year["yearId"]})
            assert revised["kind"] == "REVISED" and revised["status"] == "DRAFT"
            kept = (await api.get(f"/budgets/{revised['id']}/lines", "accountant", search="2201201"))["items"][0]
            assert kept["amount"] == 180000 + 40000, "the revision starts from the figures in force"
            await api.post("/budgets", "accountant", {"yearId": year["yearId"]}, expect=409)
            await api.post(f"/budgets/{revised['id']}/lines", "accountant",
                           {"fundId": funds["GEN"], "accountHeadId": heads["2201201"], "functionId": functions["GAD"], "amount": 300000})
            loaded = await api.post(f"/budgets/{revised['id']}/import", "accountant", {"csv": "fund,code,function,amount\nGEN,2202101,REV,500000\n"})
            assert loaded["loaded"] == 1
            await api.post(f"/budgets/{revised['id']}/import", "accountant", {"csv": "fund,code,function,amount\nGEN,9999999,REV,1\n"}, expect=400)
            await api.post(f"/budgets/{revised['id']}/submit", "accountant")
            await api.post(f"/budgets/{revised['id']}/council", "commissioner", {"reference": "C-1", "date": now}, expect=409)  # committee first
            await api.post(f"/budgets/{revised['id']}/committee", "accountant", {"reference": "SC-9", "date": now}, expect=403)
            await api.post(f"/budgets/{revised['id']}/committee", "officer", {"reference": "SC-9", "date": now})
            await api.post(f"/budgets/{revised['id']}/council", "commissioner", {"reference": "C-7", "date": now})
            assert sorted(b["status"] for b in (await api.get("/budgets", "officer", yearId=year["yearId"]))["items"]) == ["APPROVED", "SUPERSEDED"]
            assert (await line("2201201", "GAD"))["budget"] == 300000 and (await line("2201201", "GAD"))["moved"] == 0

            # ---- a works bill: deductions, advance recovery, budget, pre-audit -------------------------------------
            bill = {"billType": "WORKS", "vendorId": balaji["id"], "commitmentId": works["id"], "fundId": funds["GEN"], "gstAmount": 18000,
                    "lines": [{"accountHeadId": heads["4103001"], "functionId": functions["PWR"], "amount": 118000}]}
            figures = await api.post("/bills/preview", "accountant", bill)
            by_code = {d["code"]: d["amount"] for d in figures["deductions"]}
            assert by_code == {"TDS-194C": 2000, "GST-TDS": 2000, "CESS": 1000, "RETENTION": 5900}, by_code
            assert figures["recoveries"][0]["suggested"] == 23600 and figures["net"] == 118000 - 10900 - 23600
            await api.post("/bills/preview", "accountant", {**bill, "commitmentId": None}, expect=400)
            over = {**bill, "lines": [{**bill["lines"][0], "amount": 3700000}]}
            assert "is left" in (await api.post("/bills/preview", "accountant", over, expect=400))["detail"]

            entry = {**bill, "invoiceNo": f"INV-{mark}", "invoiceDate": now, "receivedDate": now, "narration": "Second running bill of the drain"}
            kept_back = [{"ruleId": d["ruleId"], "amount": 0 if d["code"] == "CESS" else d["amount"]} for d in figures["deductions"]]
            await api.post("/bills", "accountant", {**entry, "deductions": kept_back}, expect=400)  # changed without saying why
            one = await api.post("/bills/preview", "accountant", {**bill, "deductions": [{"ruleId": rules["CESS"], "amount": 0}],
                                                                  "recoveries": []})
            assert {d["code"]: d["amount"] for d in one["deductions"]} == {**by_code, "CESS": 0}, "unmentioned figures stay as worked out"
            assert one["recoveries"][0]["amount"] == 23600 and one["changed"]
            saved = await api.post("/bills", "accountant", {**entry, "submit": True})
            assert saved["status"] == "SUBMITTED" and saved["net"] == figures["net"]
            await api.post("/bills", "accountant", entry, expect=409)  # the same invoice twice
            await api.post(f"/bills/{saved['id']}/pass", "accountant", {"confirmed": saved["checklist"]}, expect=403)
            short = await api.post(f"/bills/{saved['id']}/pass", "officer", {"confirmed": saved["checklist"][:1]}, expect=400)
            assert "pre-audit" in short["detail"]
            owed, tax, retained, advance = [await balance(c) for c in ("3501001", "3502001", "3401003", "4604001")]
            passed = await api.post(f"/bills/{saved['id']}/pass", "officer", {"confirmed": saved["checklist"]})
            assert passed["status"] == "PASSED" and passed["paymentStatus"] == "TO_PAY" and passed["voucher"]["number"].startswith("JV/")
            assert await balance("3501001") == round(owed - figures["net"], 2)
            assert await balance("3502001") == round(tax - 2000, 2) and await balance("3401003") == round(retained - 5900, 2)
            assert await balance("4604001") == round(advance - 23600, 2)
            held = (await api.get("/deposits", "officer", search=passed["billNo"]))["items"]
            assert len(held) == 1 and held[0]["kind"] == "RETENTION" and held[0]["status"] == "HELD" and held[0]["held"] == 5900
            assert (await line("4103001", "PWR"))["actual"] == 1180000 + 118000

            # ---- a department sees only its own bills -------------------------------------------------------------
            assert (await api.get("/bills", "engineering"))["total"] == 0
            await api.get(f"/bills/{saved['id']}", "engineering", expect=404)
            await api.get("/payments", "engineering", expect=403)
            for path in ("/access", "/dashboard", "/funds", "/functions", "/wards", "/heads", "/vendors", "/deduction-rules", "/commitments", "/bills/setup"):
                await api.get(path, "engineering")
            own = await api.post("/bills", "engineering", {
                "billType": "OTHER", "vendorId": advocate["id"], "fundId": funds["GEN"], "invoiceNo": f"ENG-{mark}", "invoiceDate": now,
                "receivedDate": now, "narration": "Survey charges sent by the department",
                "lines": [{"accountHeadId": heads["2305002"], "functionId": functions["PWR"], "amount": 12000}], "submit": True})
            assert own["status"] == "SUBMITTED" and (await api.get("/bills", "engineering"))["total"] == 1
            await api.post(f"/bills/{own['id']}/pass", "engineering", {"confirmed": own["checklist"]}, expect=403)
            await api.post(f"/bills/{own['id']}/return", "officer", {"reason": "Attach the survey report"})

            # ---- spending beyond the budget --------------------------------------------------------------------
            legal = {"billType": "LEGAL", "vendorId": advocate["id"], "fundId": funds["GEN"], "invoiceNo": f"LEG-{mark}", "invoiceDate": now,
                     "receivedDate": now, "narration": "Fees far beyond the legal budget",
                     "lines": [{"accountHeadId": heads["2205101"], "functionId": functions["ACC"], "amount": 700000}], "submit": True}
            assert "Not enough budget" in (await api.post("/bills", "accountant", legal, expect=400))["detail"]
            setup = await api.get("/bills/setup", "officer")
            keep = {"overspend": "ESCALATE", "creditorHeadId": setup["creditorHead"]["id"], "checklist": setup["checklist"], "reason": "Test escalation"}
            await api.put("/bills/setup", "accountant", keep, expect=403)
            await api.put("/bills/setup", "officer", keep)
            await api.post("/bills", "accountant", legal, expect=400)  # needs the reason
            beyond = await api.post("/bills", "accountant", {**legal, "overBudgetReason": "Court deadline"})
            seen = await api.get(f"/bills/{beyond['id']}", "officer")
            assert seen["overBudget"] and not seen["can"]["pass"]
            await api.post(f"/bills/{beyond['id']}/pass", "officer", {"confirmed": seen["checklist"]}, expect=403)
            assert (await api.post(f"/bills/{beyond['id']}/return", "officer", {"reason": "Move budget first"}))["status"] == "RETURNED"
            await api.post(f"/bills/{beyond['id']}/discard", "accountant")
            await api.put("/bills/setup", "officer", {**keep, "overspend": "BLOCK", "reason": "Back to refusing"})

            # ---- payment orders: two people, and only what the bank paid reaches the books -------------------------
            # a fund may hold several accounts (a bond's escrow accounts, for one): its first by account code is the operating one
            banks = {b["fundCode"]: b for b in reversed((await api.get("/payments/banks", "accountant"))["items"])}
            waiting = await api.get("/payables", "accountant", kind="BILL", limit=100)
            assert any(x["refId"] == saved["id"] for x in waiting["items"])
            deductions = (await api.get("/payables", "accountant", kind="DEDUCTION", search=passed["billNo"]))["items"]
            income_tax = next(x for x in deductions if x["reference"].startswith("TDS-194C"))
            assert not any(x["reference"].startswith("RETENTION") for x in deductions), "retention is held, not remitted"
            order = {"bankAccountId": banks["GEN"]["id"], "mode": "E_PAYMENT", "narration": "Running bill and tax",
                     "items": [{"kind": "BILL", "refId": saved["id"]},
                               {"kind": "DEDUCTION", "refId": income_tax["refId"], "payeeName": "Income Tax Department"}]}
            await api.post("/payments", "auditor", order, expect=403)
            await api.post("/payments", "accountant", {**order, "bankAccountId": banks["WSF"]["id"]}, expect=400)  # other fund
            payment = await api.post("/payments", "accountant", order)
            assert payment["status"] == "PREPARED" and payment["total"] == round(figures["net"] + 2000, 2)
            await api.post("/payments", "accountant", order, expect=409)  # already on an order
            await api.post(f"/payments/{payment['id']}/approve", "accountant", expect=403)
            await api.get(f"/payments/{payment['id']}/file", "accountant", expect=409)
            blocked = await api.post(f"/vouchers/{passed['voucher']['id']}/reverse", "accountant", {"reversalDate": now, "reason": "Wrong bill"}, expect=409)
            assert "payment order" in blocked["detail"]
            ordered = next(b for b in (await api.get("/payments/banks", "accountant"))["items"] if b["fundCode"] == "GEN")
            assert ordered["ordered"] >= payment["total"]
            owed, bank_before = await balance("3501001"), await balance("4502101")
            approved = await api.post(f"/payments/{payment['id']}/approve", "officer")
            assert approved["status"] == "APPROVED" and await balance("4502101") == bank_before, "approving does not move the books"
            sheet = await api.get(f"/payments/{payment['id']}/file", "officer")
            assert "Not digitally signed" in sheet and "200000100001" in sheet
            items = {i["kind"]: i for i in approved["items"]}
            result = {"itemIds": [items["BILL"]["id"]], "paid": True, "paidOn": now}
            await api.post(f"/payments/{payment['id']}/result", "accountant", result, expect=400)  # no UTR
            done = await api.post(f"/payments/{payment['id']}/result", "accountant", {**result, "utr": f"UTR{mark}"})
            assert done["postedVoucherNo"].startswith("PV/") and done["status"] == "APPROVED"
            assert await balance("4502101") == round(bank_before - figures["net"], 2) and await balance("3501001") == round(owed + figures["net"], 2)
            await api.post(f"/payments/{payment['id']}/result", "accountant", {**result, "utr": "AGAIN"}, expect=409)
            await api.post(f"/payments/{payment['id']}/cancel", "accountant", {"reason": "Too late now"}, expect=409)
            failed = await api.post(f"/payments/{payment['id']}/result", "accountant",
                                    {"itemIds": [items["DEDUCTION"]["id"]], "paid": False, "paidOn": now, "failureReason": "Challan rejected"})
            assert failed["status"] == "COMPLETED" and failed["postedVoucherNo"] is None
            again = (await api.get("/payables", "accountant", kind="DEDUCTION", search=passed["billNo"]))["items"]
            assert any(x["refId"] == income_tax["refId"] for x in again), "a failed item waits again"
            assert (await api.get(f"/bills/{saved['id']}", "officer"))["paymentStatus"] == "PAID"

            # a payment the bank sent back: reversing its voucher puts the bill back on the list
            paid_voucher = (await api.get(f"/payments/{payment['id']}", "officer"))["items"]
            paid_voucher = next(i["voucherId"] for i in paid_voucher if i["status"] == "PAID")
            undo = await api.post(f"/vouchers/{paid_voucher}/reverse", "accountant", {"reversalDate": now, "reason": "Returned by the bank"})
            await api.post(f"/vouchers/{undo['id']}/approve", "officer")
            assert (await api.get(f"/bills/{saved['id']}", "officer"))["paymentStatus"] == "TO_PAY"
            assert await balance("4502101") == bank_before

            # ---- reversing a passed bill puts the books, the advance and the retention back -------------------------
            before_advance = await balance("4604001")
            undo = await api.post(f"/vouchers/{passed['voucher']['id']}/reverse", "accountant", {"reversalDate": now, "reason": "Measured wrongly"})
            assert not any(x["refId"] == saved["id"] for x in (await api.get("/payables", "accountant", kind="BILL", limit=100))["items"])
            await api.post(f"/vouchers/{undo['id']}/approve", "officer")
            assert (await api.get(f"/bills/{saved['id']}", "officer"))["status"] == "CANCELLED"
            assert await balance("4604001") == round(before_advance + 23600, 2)
            assert (await api.get("/deposits", "officer", search=passed["billNo"]))["items"][0]["status"] == "CANCELLED"
            assert (await line("4103001", "PWR"))["actual"] == 1180000

            # a payment cannot be larger than what the bank account has free
            big = {"kind": "SUPPLIER", "vendorId": balaji["id"], "fundId": funds["GEN"], "functionId": functions["PWR"],
                   "headId": heads["4604001"], "amount": 900000000, "purpose": "More than the bank holds"}
            huge = await api.post("/advances", "accountant", big)
            assert not (await api.get(f"/advances/{huge['id']}", "officer"))["can"]["approve"], "above the officer's limit"
            await api.post(f"/advances/{huge['id']}/approve", "officer", expect=403)
            await api.post(f"/advances/{huge['id']}/approve", "commissioner")
            refused = await api.post("/payments", "accountant", {**order, "items": [{"kind": "ADVANCE", "refId": huge["id"]}]}, expect=400)
            assert "free in this account" in refused["detail"]

            # ---- advances and imprest ----------------------------------------------------------------------------
            staff = {"kind": "STAFF", "vendorId": balaji["id"], "fundId": funds["GEN"], "functionId": functions["GAD"], "headId": heads["4601001"],
                     "amount": 15000, "purpose": "Tour advance"}
            await api.post("/advances", "accountant", staff, expect=400)  # not an employee
            await api.post("/advances", "accountant", {**staff, "kind": "IMPREST", "vendorId": anitha["id"], "headId": heads["4601002"]}, expect=409)
            tour = await api.post("/advances", "officer", {**staff, "vendorId": anitha["id"]})
            await api.post(f"/advances/{tour['id']}/approve", "officer", expect=403)
            await api.post(f"/advances/{tour['id']}/approve", "commissioner")
            sent = await api.post("/payments", "accountant", {**order, "narration": "Tour advance", "items": [{"kind": "ADVANCE", "refId": tour["id"]}]})
            sent = await api.post(f"/payments/{sent['id']}/approve", "officer")
            await api.post(f"/payments/{sent['id']}/result", "accountant",
                           {"itemIds": [sent["items"][0]["id"]], "paid": True, "paidOn": now, "utr": f"ADV{mark}"})
            tour = await api.get(f"/advances/{tour['id']}", "officer")
            assert tour["state"] == "OUTSTANDING" and tour["outstanding"] == 15000
            money = {"amount": 99999, "receivedOn": now, "moneyHeadId": heads["4501001"]}
            await api.post(f"/advances/{tour['id']}/returns", "accountant", money, expect=400)
            tour = await api.post(f"/advances/{tour['id']}/returns", "accountant", {**money, "amount": 5000})
            assert tour["waiting"] == 5000 and tour["outstanding"] == 15000
            await api.post(f"/vouchers/{tour['recoveries'][0]['voucherId']}/approve", "officer")
            tour = await api.get(f"/advances/{tour['id']}", "officer")
            assert tour["outstanding"] == 10000 and tour["waiting"] == 0

            # ---- the registers and the books ----------------------------------------------------------------------
            register = await api.get("/deductions", "officer", limit=100)
            assert register["total"] >= 4 and {"HELD", "TO_REMIT"} <= {r["state"] for r in register["items"]}
            assert "PAN" in await api.get("/deductions/export", "officer")
            assert "SAMPLE" in await api.get("/budget/position/export", "officer")
            # ---- a refund approved in Property Tax is owed by the books until Finance pays it ----------------------
            number = await add_refund(1234)
            await api.post("/postings/run", "accountant")
            refunds = (await api.get("/payables", "accountant", kind="REFUND", search=number))["items"]
            assert len(refunds) == 1 and refunds[0]["amount"] == 1234 and refunds[0]["needsPayee"]
            refund = {"kind": "REFUND", "refId": refunds[0]["refId"]}
            await api.post("/payments", "accountant", {**order, "items": [refund]}, expect=400)  # who is it for
            owed = await balance("3508001")
            sent = await api.post("/payments", "accountant", {**order, "narration": "Refund of excess tax", "items": [
                {**refund, "payeeName": "Property owner", "accountNumber": "123456789012", "ifsc": "SBIN0001234"}]})
            sent = await api.post(f"/payments/{sent['id']}/approve", "officer")
            await api.post(f"/payments/{sent['id']}/result", "accountant",
                           {"itemIds": [sent["items"][0]["id"]], "paid": True, "paidOn": now, "utr": f"REF{mark}"})
            assert await balance("3508001") == round(owed + 1234, 2)
            assert not (await api.get("/payables", "accountant", kind="REFUND", search=number))["items"]
            home = await api.get("/dashboard", "officer")
            assert "billsToPass" in home["outgoing"] and "paymentsToApprove" in home["outgoing"]
            trial = await api.get("/books/trial-balance", "officer", limit=1)
            assert trial["summary"]["balanced"]
            check = await api.get("/postings/control", "officer")
            assert check["agrees"], "money out does not disturb the module balances: " + str([r for r in check["rows"] if not r["agrees"]])


def test_money_out_end_to_end():
    asyncio.run(scenario())
