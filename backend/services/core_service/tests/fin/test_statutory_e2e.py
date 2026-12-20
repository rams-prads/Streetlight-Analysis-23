"""
End-to-end test of Finance phase 5 (statutory and assets), against a fresh SQLite database: grant money is recognised only as it
is spent, a payroll run balances before it can be passed and is paid through payment orders, the asset register follows the
books through capitalisation, depreciation and disposal, loans and investments keep their schedules, stock is valued at the
weighted average, GST comes from invoices and the ledger, and the statements still agree afterwards.

Run from backend/services/core_service:
    python -m pytest tests/fin -q
"""
import asyncio
import datetime
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-stat-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.fin_calc import average_issue, gst_split, loan_schedule, monthly_depreciation, set_off  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.core.ptx_calc import financial_year_start  # noqa: E402
from app.db.fin_seed import DEMO_PASSWORD  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as WATER_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", DEMO_PASSWORD), "officer": ("accounts.officer@gwmc.gov.in", DEMO_PASSWORD),
    "auditor": ("internal.auditor@gwmc.gov.in", DEMO_PASSWORD), "engineering": ("engineering.dept@gwmc.gov.in", DEMO_PASSWORD),
    "commissioner": ("commissioner@gwmc.gov.in", WATER_PASSWORD),
}


def test_statutory_rules():
    assert monthly_depreciation("1200000", 0, 10, 0, 3) == Decimal("30000.00")
    assert monthly_depreciation("1200000", 5, 10, "1139000", 3) == Decimal("1000.00"), "never below what is kept"
    assert monthly_depreciation("1200000", 0, 0, 0, 3) == 0, "land is not depreciated"
    rows = loan_schedule("1000000", "12", datetime.date(2026, 1, 1), 3, 1, datetime.date(2026, 2, 1))
    assert sum(r["principal"] for r in rows) == Decimal("1000000.00") and rows[0]["interest"] == Decimal("10191.78")
    assert rows[1]["interest"] < rows[0]["interest"]
    assert average_issue("10", "100", "4") == Decimal("40.00") and average_issue("10", "100", "10") == Decimal("100.00")
    assert gst_split("1000", "18", False) == {"cgst": 90, "sgst": 90, "igst": 0}
    assert gst_split("1000", "18", True) == {"cgst": 0, "sgst": 0, "igst": 180}
    r = set_off({"IGST": 50, "CGST": 100, "SGST": 100}, {"IGST": 120, "CGST": 80, "SGST": 10})
    assert r["used"] == {"IGST": {"IGST": 50, "CGST": 70}, "CGST": {"CGST": 30}, "SGST": {"SGST": 10}}
    assert r["payable"] == {"IGST": 0, "CGST": 0, "SGST": 90} and r["carried"]["CGST"] == 50, "central credit never pays state tax"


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
            last_end = now.replace(day=1) - datetime.timedelta(days=1)
            mark = uuid.uuid4().hex[:6]

            heads = {}
            for skip in (0, 100):
                heads.update({h["code"]: h["id"] for h in (await api.get("/heads", "officer", limit=100, skip=skip))["items"]})
            funds = {f["code"]: f["id"] for f in (await api.get("/funds", "officer", limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/functions", "officer", limit=100))["items"]}
            banks = {b["accountCode"]: b["id"] for b in (await api.get("/bank-accounts", "officer", limit=100))["items"]}

            async def balance(code):
                s = (await api.get("/books/ledger", "officer", headId=heads[code], limit=1))["summary"]["closing"]
                return round(s["amount"] * (1 if s["side"] == "Dr" else -1), 2)

            def line(code, debit=0, credit=0, function="GAD"):
                return {"accountHeadId": heads[code], "functionId": functions[function], "debit": debit, "credit": credit}

            async def approve(voucher_id, who="commissioner"):
                return await api.post(f"/vouchers/{voucher_id}/approve", who, {})

            async def approve_number(number, who="commissioner"):
                found = (await api.get("/vouchers", "officer", search=number, limit=5))["items"]
                assert len(found) == 1, number
                return await approve(found[0]["id"], who)

            async def voucher(lines, kind="JOURNAL", fund="GEN", when=now):
                made = await api.post("/vouchers", "accountant", {"voucherType": kind, "fundId": funds[fund], "voucherDate": when.isoformat(),
                                                                  "narration": f"Test spending {mark}", "lines": lines, "submit": True})
                return await approve(made["id"])

            async def reverse_refused(voucher_id):
                await api.post(f"/vouchers/{voucher_id}/reverse", "accountant", {"reversalDate": now.isoformat(), "reason": "Test only"}, expect=409)

            for path in ("/grants", "/payroll/runs", "/assets", "/loans", "/stock/items", "/gst/invoices"):
                await api.get(path, "engineering", expect=403)
                assert (await api.get(path, "auditor", search="zzzz-none"))["total"] == 0
                other = await api.get(path, "officer", expect=(200, 403), tenant="NOWHERE")
                assert not isinstance(other, dict) or not other.get("items")

            # ---- grants ------------------------------------------------------------------------------------------
            grant = {"name": f"Test grant {mark}", "source": "STATE", "nature": "REVENUE", "sanctionRef": "GO 1",
                     "sanctionDate": start.isoformat(), "amount": 100000, "bankAccountId": banks["4504001"],
                     "unspentHeadId": heads["3202001"], "usedHeadId": heads["1601001"]}
            await api.post("/grants", "auditor", grant, expect=403)
            await api.post("/grants", "accountant", {**grant, "usedHeadId": heads["3105001"]}, expect=400)
            made = await api.post("/grants", "accountant", grant)
            await api.post(f"/grants/{made['id']}/releases", "accountant",
                           {"releaseDate": now.isoformat(), "amount": 150000, "reference": "R1"}, expect=400)
            released = await api.post(f"/grants/{made['id']}/releases", "accountant",
                                      {"releaseDate": now.isoformat(), "amount": 60000, "reference": "R1"})
            assert released["released"] == 0 and released["releaseWaiting"] == 60000
            await approve(released["releases"][0]["voucher"]["id"])
            spent = await voucher([line("2305002", 25000, 0, "PWR"), line("4504001", 0, 25000, "PWR")], "PAYMENT", "GRT")
            await voucher([line("2305002", 90000, 0, "PWR"), line("4504001", 0, 90000, "PWR")], "PAYMENT", "GRT")
            free = (await api.get(f"/grants/{made['id']}/spending", "accountant", search=mark, limit=100))["items"]
            ids = {x["amount"]: x["id"] for x in free}
            await api.post(f"/grants/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[90000]], "project": "Too much"}, expect=400)
            used = await api.post(f"/grants/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[25000]], "project": "Road repairs"})
            assert used["useWaiting"] == 25000
            await api.post(f"/grants/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[25000]], "project": "Again"}, expect=409)
            await reverse_refused(spent["id"])
            income = await balance("1601001")
            await approve(used["uses"][0]["voucher"]["id"])
            assert await balance("1601001") == income - 25000, "income only as it is spent"
            state = await api.get(f"/grants/{made['id']}", "officer")
            assert (state["released"], state["used"], state["unspent"]) == (60000, 25000, 35000)
            await reverse_refused(released["releases"][0]["voucher"]["id"])
            cert = await api.post(f"/grants/{made['id']}/certificates", "accountant", {"from": start.isoformat(), "to": now.isoformat()})
            row = cert["certificates"][0]
            assert row["figures"]["unspent"] == 35000 and row["figures"]["utilised"] == 25000
            await api.post(f"/grant-certificates/{row['id']}/approve", "accountant", {}, expect=403)
            done = await api.post(f"/grant-certificates/{row['id']}/approve", "officer", {})
            assert done["certificates"][0]["status"] == "APPROVED"
            assert "Road repairs" in await api.get(f"/grant-certificates/{row['id']}/export", "auditor")

            # ---- payroll -----------------------------------------------------------------------------------------
            def run_file(net=8000, extra=""):
                return ("type,function,account,amount,employeeNo,name,bankAccount,ifsc\n"
                        "EARNING,GAD,2101001,10000,,,,\nEMPLOYER,GAD,2102001,1000,,,,\nDEDUCTION,GAD,PF,2000,,,,\n"
                        f"DEDUCTION,GAD,LEAVE,1000,,,,\nNET,GAD,,{net},T-{mark},Test Employee,123456789012,SBIN0001234\n" + extra)

            payload = {"month": now.strftime("%Y-%m"), "fundId": funds["GEN"], "reference": f"HR-{mark}", "csv": run_file()}
            check = await api.post("/payroll/check", "accountant", payload)
            assert check["net"] == 8000 and all(b["short"] == 0 for b in check["budget"])
            await api.post("/payroll/runs", "accountant", {**payload, "csv": run_file(7000)}, expect=400)
            await api.post("/payroll/runs", "accountant", {**payload, "csv": run_file(extra="DEDUCTION,GAD,NOPE,1,,,,")}, expect=400)
            run = await api.post("/payroll/runs", "accountant", payload)
            await api.post("/payroll/runs", "accountant", payload, expect=409)
            await api.post(f"/payroll/runs/{run['id']}/pass", "accountant", {}, expect=403)
            payable = await balance("3501101")
            passed = await api.post(f"/payroll/runs/{run['id']}/pass", "officer", {})
            assert passed["status"] == "PASSED" and passed["voucher"]["state"] == "posted"
            assert await balance("3501101") == payable - 8000
            salary = (await api.get("/payables", "accountant", kind="SALARY", search=f"T-{mark}"))["items"]
            dues = (await api.get("/payables", "accountant", kind="PAYDED", search=run["runNo"]))["items"]
            assert len(salary) == 1 and salary[0]["accountNumber"].endswith("9012") and [d["amount"] for d in dues] == [2000], dues
            order = await api.post("/payments", "accountant", {
                "bankAccountId": banks["4502101"], "mode": "E_PAYMENT", "narration": "Salary and provident fund",
                "items": [{"kind": "SALARY", "refId": salary[0]["refId"]}, {"kind": "PAYDED", "refId": dues[0]["refId"]}]})
            await reverse_refused(passed["voucher"]["id"])
            await api.post(f"/payments/{order['id']}/approve", "officer", {})
            await api.post(f"/payments/{order['id']}/result", "accountant",
                           {"itemIds": [i["id"] for i in order["items"]], "paid": True, "paidOn": now.isoformat(), "utr": f"UTR{mark}"})
            back = await api.get(f"/payroll/runs/{run['id']}", "officer")
            assert back["people"][0]["payment"]["status"] == "PAID" and back["dues"][0]["payment"]["utr"] == f"UTR{mark}"
            assert await balance("3501101") == payable

            # ---- fixed assets ------------------------------------------------------------------------------------
            classes = {c["code"]: c["id"] for c in (await api.get("/asset-classes", "officer", limit=100))["items"]}
            await voucher([line("4120001", 120000, 0, "PWR"), line("4502101", 0, 120000, "PWR")], "PAYMENT")
            spending = (await api.get("/asset-spending", "accountant", classId=classes["PLANT"], search=mark))["items"]
            assert [x["amount"] for x in spending] == [120000]
            asset = {"name": f"Test pump {mark}", "classId": classes["PLANT"], "fundId": funds["GEN"], "functionId": functions["PWR"],
                     "acquiredOn": start.isoformat(), "inUseFrom": start.isoformat(), "source": "SPENDING",
                     "voucherLineIds": [spending[0]["id"]]}
            added = await api.post("/assets", "accountant", asset)
            assert added["status"] == "WAITING" and added["value"] == 0
            await api.post("/assets", "accountant", asset, expect=409)
            await approve(added["events"][0]["voucher"]["id"])
            added = await api.get(f"/assets/{added['id']}", "officer")
            assert added["status"] == "IN_USE" and added["cost"] == 120000
            if last_end > start:
                month = last_end.strftime("%Y-%m")
                await api.post("/depreciation", "accountant", {"month": now.strftime("%Y-%m")}, expect=400)
                preview = await api.get("/depreciation/preview", "officer", month=month)
                assert preview["amount"] > 0
                result = await api.post("/depreciation", "accountant", {"month": month})
                await api.post("/depreciation", "accountant", {"month": month}, expect=409)
                for number in result["numbers"]:
                    await approve_number(number)
                await api.post("/depreciation", "accountant", {"month": month}, expect=(400, 409))
                added = await api.get(f"/assets/{added['id']}", "officer")
                assert added["depreciation"] > 0 and added["depreciatedTo"] == month
            sold = added["value"] + 5000
            gone = await api.post(f"/assets/{added['id']}/dispose", "accountant", {
                "disposalDate": now.isoformat(), "proceeds": sold, "moneyHeadId": heads["4502101"], "reason": "Sold at auction"})
            await api.post(f"/assets/{added['id']}/revalue", "accountant", {"newValue": 10, "reason": "Not now please"}, expect=409)
            await approve(gone["events"][-1]["voucher"]["id"])
            gone = await api.get(f"/assets/{added['id']}", "officer")
            assert gone["status"] == "DISPOSED" and gone["cost"] == 0 and gone["depreciation"] == 0
            assert await balance("1808003") == -5000
            checked = {r["code"]: r for r in (await api.get("/assets-control", "officer"))["rows"]}
            assert checked["4104001"]["difference"] == 0 and checked["4180003"]["difference"] == 0, checked

            # ---- loans and investments ---------------------------------------------------------------------------
            loan = await api.post("/loans", "accountant", {
                "lender": f"Test Lender {mark}", "sanctionRef": "L-1", "fundId": funds["GEN"], "functionId": functions["ACC"],
                "loanHeadId": heads["3301001"], "interestHeadId": heads["2401001"], "principal": 120000, "rate": 10,
                "drawnOn": now.isoformat(), "instalments": 12, "everyMonths": 1, "firstDue": (now + datetime.timedelta(days=15)).isoformat(),
                "bankAccountId": banks["4502101"]})
            assert round(sum(d["principal"] for d in loan["schedule"]), 2) == 120000 and loan["outstanding"] == 0
            assert not (await api.get("/payables", "accountant", kind="LOANPRIN", search=loan["loanNo"]))["items"], "not before it is in the books"
            await approve(loan["voucher"]["id"])
            due = (await api.get("/payables", "accountant", kind="LOANPRIN", search=loan["loanNo"]))["items"]
            interest = (await api.get("/payables", "accountant", kind="LOANINT", search=loan["loanNo"]))["items"]
            assert due and due[0]["amount"] == 10000 and interest
            order = await api.post("/payments", "accountant", {
                "bankAccountId": banks["4502101"], "mode": "E_PAYMENT", "narration": "First loan instalment",
                "items": [{"kind": "LOANPRIN", "refId": due[0]["refId"]}, {"kind": "LOANINT", "refId": interest[0]["refId"]}]})
            await api.post(f"/payments/{order['id']}/approve", "officer", {})
            await api.post(f"/payments/{order['id']}/result", "accountant",
                           {"itemIds": [i["id"] for i in order["items"]], "paid": True, "paidOn": now.isoformat(), "utr": f"LUTR{mark}"})
            loan = await api.get(f"/loans/{loan['id']}", "officer")
            assert loan["outstanding"] == 110000 and loan["repaid"] == 10000
            await reverse_refused(loan["voucher"]["id"])
            if last_end > start:
                accrued = await api.post("/treasury/accrue", "accountant", {"on": last_end.isoformat()})
                await api.post("/treasury/accrue", "accountant", {"on": last_end.isoformat()}, expect=409)
                before = await balance("4606001")
                for number in accrued["numbers"]:
                    await approve_number(number)
                assert await balance("4606001") == before, "the accrual undoes itself on the 1st"
            await api.post("/treasury/accrue", "accountant", {"on": now.isoformat()}, expect=400)
            invested = await api.post("/investments", "accountant", {
                "institution": f"Bank {mark}", "reference": "FD-1", "functionId": functions["ACC"], "headId": heads["4201001"],
                "incomeHeadId": heads["1710101"], "amount": 50000, "rate": 7, "investedOn": now.isoformat(),
                "maturesOn": (now + datetime.timedelta(days=90)).isoformat(), "bankAccountId": banks["4502101"]})
            await approve(invested["voucher"]["id"])
            await api.post(f"/investments/{invested['id']}/receipts", "accountant",
                           {"receivedOn": now.isoformat(), "principal": 60000, "bankAccountId": banks["4502101"]}, expect=400)
            got = await api.post(f"/investments/{invested['id']}/receipts", "accountant",
                                 {"receivedOn": now.isoformat(), "principal": 50000, "interest": 400, "bankAccountId": banks["4502101"]})
            await approve(got["receipts"][0]["voucher"]["id"])
            assert (await api.get(f"/investments/{invested['id']}", "officer"))["held"] == 0

            # ---- stock -------------------------------------------------------------------------------------------
            checked = await api.get("/stock/control", "officer")
            assert checked["agrees"], checked
            code = f"T{mark}".upper()
            await api.post("/stock/items", "accountant", {"code": code, "name": "Test item", "unit": "nos",
                                                          "stockHeadId": heads["4301001"], "expenseHeadId": heads["2308001"]})

            def moves(*rows):
                return {"csv": "date,item,type,quantity,value,reference,function\n" + "\n".join(rows)}

            await voucher([line("4301001", 300, 0, "PWR"), line("3501001", 0, 300, "PWR")])
            await api.post("/stock/moves", "accountant", moves(f"{now},{code},RECEIPT,10,100,G1,", f"{now},{code},ISSUE,50,,I0,PWR"), expect=400)
            await api.post("/stock/moves", "accountant", moves(f"{now},{code},RECEIPT,10,100,G1,", f"{now},{code},RECEIPT,10,200,G2,",
                                                              f"{now},{code},ISSUE,5,,I1,PWR", f"{now},{code},COUNT,14,,C1,PWR"))
            await api.post("/stock/moves", "accountant", moves(f"{now},{code},ISSUE,1,,I1,PWR"), expect=400)
            item = (await api.get("/stock/items", "officer", search=code))["items"][0]
            assert item["quantity"] == 14 and item["value"] == 210 and item["average"] == 15 and item["unposted"] == 90, item
            assert (await api.get("/stock/control", "officer"))["agrees"], "unposted issues explain the difference"
            posted = await api.post("/stock/post", "accountant", {"on": now.isoformat()})
            await approve(posted["voucherId"])
            assert (await api.get("/stock/control", "officer"))["agrees"]
            assert (await api.get("/stock/items", "officer", search=code))["items"][0]["unposted"] == 0

            # ---- GST ---------------------------------------------------------------------------------------------
            setup = await api.get("/gst/setup", "officer")
            await api.put("/gst/setup", "officer", {"gstin": "36AAALG1234G1ZA" if setup["gstin"][-1] != "A" else "36AAALG1234G1ZB",
                          "legalName": "Test", "cgstHeadId": setup["cgstHeadId"], "sgstHeadId": setup["sgstHeadId"],
                          "igstHeadId": setup["igstHeadId"], "receivableHeadId": setup["receivableHeadId"],
                          "creditHeadId": setup["creditHeadId"]}, expect=400)
            services = {x["code"]: x["id"] for x in (await api.get("/gst/services", "officer", limit=100))["items"]}
            bill_to = {"serviceId": services["RENT"], "invoiceDate": now.isoformat(), "recipientName": f"Tenant {mark}",
                       "description": "Rent of a shop", "taxable": 1000}
            invoice = await api.post("/gst/invoices", "accountant", bill_to)
            assert (invoice["cgst"], invoice["sgst"], invoice["igst"], invoice["total"], invoice["status"]) == (90, 90, 0, 1180, "WAITING")
            away = await api.post("/gst/invoices", "accountant", {**bill_to, "placeOfSupply": "27"})
            assert away["igst"] == 180 and away["cgst"] == 0
            await api.post(f"/gst/invoices/{invoice['id']}/receipts", "accountant",
                           {"receivedOn": now.isoformat(), "amount": 100, "moneyHeadId": heads["4501001"]}, expect=400)
            await approve(invoice["voucher"]["id"])
            got = await api.post(f"/gst/invoices/{invoice['id']}/receipts", "accountant",
                                 {"receivedOn": now.isoformat(), "amount": 1180, "moneyHeadId": heads["4501001"]})
            await approve(got["receipts"][0]["voucher"]["id"])
            assert (await api.get(f"/gst/invoices/{invoice['id']}", "officer"))["outstanding"] == 0
            await reverse_refused(invoice["voucher"]["id"])
            this = await api.get("/gst/summary", "officer", month=now.strftime("%Y-%m"))
            assert this["output"]["CGST"] >= 90 and this["agrees"] and not this["canFile"], "the month has not ended"
            month = last_end.strftime("%Y-%m")
            if last_end >= start:
                summary = await api.get("/gst/summary", "officer", month=month)
                assert summary["agrees"] and summary["canFile"], summary
                await api.post("/gst/filings", "accountant", {"month": month, "acknowledgement": "ACK-1"}, expect=403)
                filed = await api.post("/gst/filings", "officer", {"month": month, "acknowledgement": "ACK-1"})
                await api.post("/gst/filings", "officer", {"month": month, "acknowledgement": "ACK-2"}, expect=409)
                due = (await api.get("/payables", "accountant", kind="GSTTAX", search=month, limit=100))["items"]
                payable = sum(filed["payable"].values())
                if not filed["filing"]["voucher"]:
                    assert round(sum(d["amount"] for d in due), 2) == round(payable, 2) and due
                after = await api.get("/gst/summary", "officer", month=now.strftime("%Y-%m"))
                carried = {t: after["broughtForward"][t] + after["credit"][t] for t in ("IGST", "CGST", "SGST")}
                assert all(carried[t] >= filed["carried"][t] for t in carried), "unused credit moves to the next month"
                for kind in ("outward", "summary", "tds"):
                    assert "GSTIN" in await api.get(f"/gst/returns/{kind}/export", "auditor", month=month)
            assert "taxable" in await api.get("/gst/returns/annual/export", "auditor", year=start.year)
            credits = (await api.get("/gst/credits", "officer", search="Orugallu"))["items"]
            assert len(credits) == 1 and credits[0]["tax"] == 5400 and credits[0]["matchedOn"] is None
            found = await api.post("/gst/credits/match", "accountant", {"csv": "gstin,invoiceNo,taxable,tax\n"
                                   f"{credits[0]['gstin']},{credits[0]['invoiceNo']},30000,5400\n36AAAAA0000A1Z5,X-1,10,2"})
            assert found["matched"] == 1 and found["unmatchedCount"] == 1
            tds = (await api.get("/gst/tds", "officer", month=now.strftime("%Y-%m")))["items"]
            assert tds and not tds[0]["canCertify"]
            await api.post("/gst/tds/certificates", "officer", {"month": now.strftime("%Y-%m"), "vendorId": tds[0]["vendorId"]}, expect=400)

            # ---- the books still agree ---------------------------------------------------------------------------
            assert (await api.get("/books/trial-balance", "officer", limit=1))["summary"]["balanced"]
            assert (await api.get("/statements/balance-sheet", "auditor"))["check"]["ok"]
            assert (await api.get("/statements/cash-flow", "auditor"))["check"]["ok"]
            assert (await api.get("/statements/receipts-payments", "auditor"))["check"]["ok"]
            dashboard = await api.get("/dashboard", "officer")
            assert "payrollToPass" in dashboard["closing"]


def test_statutory_end_to_end():
    asyncio.run(scenario())
