"""
End-to-end test of Finance phase 2 (money in), against a fresh SQLite database: money taken in Property Tax and Water posts
itself into the books, agrees with the modules to the paisa, is banked and realised, and whatever cannot be mapped waits in
suspense until it is.

Run from backend/services/core_service:
    python -m pytest tests/fin -q
"""
import asyncio
import datetime
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="fin-money-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.api.v1.fin.nightly import seconds_until_next_run  # noqa: E402
from app.core.fin_calc import contra_code, entry_legs, money_mode  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.main import app  # noqa: E402

PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", "Finance@123"), "officer": ("accounts.officer@gwmc.gov.in", "Finance@123"),
    "auditor": ("internal.auditor@gwmc.gov.in", "Finance@123"), "cashier": ("cashier@gwmc.gov.in", "Water@123"),
    "ptx_cashier": ("ptx.cashier@gwmc.gov.in", "Ptax@123"), "revenue": ("revenue.officer@gwmc.gov.in", "Ptax@123"),
    "csc": ("csc.operator@gwmc.gov.in", "Water@123"), "fieldstaff": ("water.fieldstaff@gwmc.gov.in", "Water@123"),
}


def test_posting_rules():
    entry = {"bucket": "CURRENT", "txn_type": "DEMAND", "component": "PROPERTY_TAX", "account_head": "AH-1", "amount": "100"}
    assert entry_legs(entry) == [("BUCKET:CURRENT", 100), ("AH-1", -100)]
    paid = {**entry, "txn_type": "PAYMENT", "amount": "-40", "payment_mode": "UPI"}
    assert entry_legs(paid) == [("BUCKET:CURRENT", -40), ("MODE:ONLINE", 40)]
    assert entry_legs({**entry, "txn_type": "ROLLOVER", "amount": "-60"}) == [("BUCKET:CURRENT", -60)]
    assert contra_code("FEE", "DEPOSIT", "AH-WTR-3401", None) == "DEPOSIT_CLEARING"
    assert contra_code("PAYMENT", "ARREAR", "AH-1", "CHEQUE", banked=True) == "BANKED"
    assert contra_code("REFUND", "REFUND", "AH-1", None) == "REFUNDS_PAYABLE"
    assert contra_code("MYSTERY", "X", "AH-1", None) == "UNKNOWN:MYSTERY"
    assert [money_mode(m) for m in ("CASH", "DD", "BBPS")] == ["CASH", "CHEQUE", "ONLINE"]
    # 00:30 city time: from 20:00 UTC (01:30 IST) the next run is 23 hours away
    assert seconds_until_next_run(datetime.datetime(2026, 12, 3, 20, 0)) == 23 * 3600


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
        r = await self.c.request(method, "/api/v1" + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, who, expect=200, tenant="GWMC", **params):
        return await self.call("GET", path, who, expect, tenant=tenant, **params)

    async def post(self, path, who, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, who, expect, body=body or {}, **params)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in PEOPLE:
                await api.login(who)
            now = today().isoformat()
            key = lambda: uuid.uuid4().hex  # noqa: E731

            heads = {h["code"]: h["id"] for h in (await api.get("/fin/heads", "officer", limit=100))["items"]}
            heads.update({h["code"]: h["id"] for h in (await api.get("/fin/heads", "officer", limit=100, skip=100))["items"]})
            funds = {f["code"]: f["id"] for f in (await api.get("/fin/funds", "officer", limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/fin/functions", "officer", limit=100))["items"]}
            banks = {b["accountCode"]: b["id"] for b in (await api.get("/fin/bank-accounts", "cashier", limit=100))["items"]}
            assert set(banks) >= {"4502101", "4502102"}

            async def balance(code):
                s = (await api.get("/fin/books/ledger", "officer", headId=heads[code], limit=1))["summary"]["closing"]
                return round(s["amount"] * (1 if s["side"] == "Dr" else -1), 2)

            async def agrees(label):
                check = await api.get("/fin/postings/control", "officer")
                assert check["agrees"], f"{label}: " + str([r for r in check["rows"] if not r["agrees"]])
                return check

            # ---- the history posted at start-up agrees with the modules -------------------------------------
            setup = await api.get("/fin/postings/setup", "accountant")
            assert setup["beginDate"] and setup["beginFixed"] and all(m["linked"] and m["unmapped"] == 0 for m in setup["modules"])
            first = await api.post("/fin/postings/run", "accountant")
            assert first["problems"] == [], first
            again = await api.post("/fin/postings/run", "officer")
            assert again["entries"] == 0 and again["vouchers"] == 0, "running again adds nothing"
            check = await agrees("after start-up")
            assert check["suspense"] == 0 and {r["accountCode"] for r in check["rows"]} >= {"4311001", "4313001"}
            await api.post("/fin/postings/run", "auditor", expect=403)
            await api.get("/fin/postings/setup", "officer", 403, tenant="GHMC")  # another city is refused outright

            # ---- an automatic voucher can be traced, and is corrected only in the module --------------------
            auto = (await api.get("/fin/vouchers", "officer", source="PTX", limit=100))["items"]
            assert auto
            detail = await api.get(f"/fin/vouchers/{auto[0]['id']}", "officer")
            assert detail["sourceEntries"] > 0 and not detail["can"]["edit"] and not detail["can"]["reverse"]
            behind = await api.get(f"/fin/vouchers/{auto[0]['id']}/sources", "officer", limit=1)
            assert behind["total"] == detail["sourceEntries"] and behind["items"][0]["module"] == "PTX"
            await api.post(f"/fin/vouchers/{auto[0]['id']}/reverse", "officer", {"reversalDate": now, "reason": "Trying to undo it"}, expect=409)

            # ---- money taken at the counter posts itself ----------------------------------------------------
            due = (await api.get("/ptx/properties", "ptx_cashier", paymentStatus="ARREARS", limit=100))["items"][0]["upin"]
            till, hand = await balance("4501001"), await balance("4501002")
            cash = await api.post("/ptx/payments", "ptx_cashier", {"upin": due, "amount": 300, "paymentMode": "CASH", "idempotencyKey": key()})
            cheque = await api.post("/ptx/payments", "ptx_cashier", {
                "upin": due, "amount": 150, "paymentMode": "CHEQUE", "instrumentNo": "000777", "instrumentBank": "SBI", "instrumentDate": now,
                "idempotencyKey": key()})
            run = await api.post("/fin/postings/run", "accountant")
            assert run["entries"] >= 2 and run["problems"] == []
            assert await balance("4501001") == round(till + 300, 2) and await balance("4501002") == round(hand + 150, 2)
            await agrees("after counter payments")

            # ---- the day is closed, counted, banked and confirmed ------------------------------------------
            close = await api.post("/ptx/day-close", "ptx_cashier", {"closeDate": now, "declaredCash": 300})
            await api.post(f"/ptx/day-close/{close['id']}/verify", "revenue", {"receivedCash": close["systemCash"]})
            waiting = await api.get("/fin/banking/closes", "cashier", module="PTX", limit=100)
            mine = next(c for c in waiting["items"] if c["id"] == close["id"])
            assert mine["cheques"] == 150 and mine["cash"] == close["systemCash"]
            body = {"module": "PTX", "closeIds": [close["id"]], "bankAccountId": banks["4502101"], "depositDate": now, "challanNo": "CH-" + key()[:8],
                    "depositedCash": mine["cash"], "depositedCheques": mine["cheques"]}
            await api.post("/fin/banking/deposits", "auditor", body, expect=403)
            await api.post("/fin/banking/deposits", "cashier", {**body, "depositedCash": mine["cash"] - 10}, expect=400)  # short, no remark
            deposit = await api.post("/fin/banking/deposits", "cashier", body)
            await api.post("/fin/banking/deposits", "cashier", {**body, "challanNo": "CH-" + key()[:8]}, expect=409)
            own = await api.post("/fin/banking/deposits", "cashier", body, expect=409)
            assert "already" in own["detail"]
            bank_before, till_before, hand_before = await balance("4502101"), await balance("4501001"), await balance("4501002")
            await api.post(f"/fin/banking/deposits/PTX/{deposit['id']}/confirm", "cashier",
                           {"creditDate": now, "creditedAmount": deposit["total"]}, expect=403)
            done = await api.post(f"/fin/banking/deposits/PTX/{deposit['id']}/confirm", "officer",
                                  {"creditDate": now, "creditedAmount": deposit["total"]})
            assert done["status"] == "CONFIRMED" and done["voucherNo"], done
            assert await balance("4502101") == round(bank_before + deposit["total"], 2)
            assert await balance("4501001") == round(till_before - mine["cash"], 2)
            assert await balance("4501002") == round(hand_before - 150, 2)
            realised = await api.get(f"/ptx/receipts/{cash['receiptNo']}", "ptx_cashier")
            assert realised["moneyRealisedOn"] == now

            # ---- an account that is closed leaves entries in suspense until they are mapped again -----------
            spare = await api.post("/fin/heads", "officer", {"code": "1404099", "name": "Returned cheques (spare)", "headType": "INCOME",
                                                             "parentCode": "1400000"})
            await api.call("PUT", "/fin/postings/map", "officer", body={"module": "PTX", "sourceCode": "AH-PTX-1304", "accountHeadId": spare["id"]})
            closed = {"name": spare["name"], "parentCode": "1400000", "isPosting": True, "kind": "", "isActive": False}
            await api.call("PUT", f"/fin/heads/{spare['id']}", "officer", body=closed)
            await api.call("PUT", "/fin/postings/map", "officer", 400,
                           body={"module": "PTX", "sourceCode": "MODE:CASH", "accountHeadId": heads["1404003"]})
            bank_before, hand_before = await balance("4502101"), await balance("4501002")
            await api.post(f"/ptx/receipts/{cheque['receiptNo']}/cheque-return", "ptx_cashier", {"reason": "Insufficient funds"})
            run = await api.post("/fin/postings/run", "accountant")
            assert run["suspenseEntries"] >= 1, run
            assert await balance("4502101") == round(bank_before - 150, 2), "a banked cheque that bounces comes back out of the bank"
            assert await balance("4501002") == hand_before
            assert (await api.get(f"/ptx/receipts/{cheque['receiptNo']}", "ptx_cashier"))["moneyRealisedOn"] is None
            exceptions = await api.get("/fin/postings/exceptions", "officer", module="PTX")
            assert exceptions["total"] >= 1 and exceptions["items"][0]["suspense"][0]["sourceCode"] == "AH-PTX-1304"
            assert (await agrees("with entries in suspense"))["suspense"] != 0
            assert (await api.post("/fin/postings/exceptions/clear", "officer"))["cleared"] == 0
            await api.call("PUT", f"/fin/heads/{spare['id']}", "officer", body={**closed, "isActive": True})
            cleared = await api.post("/fin/postings/exceptions/clear", "officer")
            assert cleared["cleared"] >= 1 and cleared["vouchers"]
            assert (await agrees("after clearing suspense"))["suspense"] == 0

            # ---- online money waits with the gateway until a settlement is approved -------------------------
            intent = await api.post("/ptx/payments/online/initiate", "csc", {"upin": due, "amount": 200})
            await api.post("/ptx/payments/online/stub-gateway", "csc", {"orderId": intent["orderId"], "outcome": "SUCCESS"})
            await api.post("/fin/postings/run", "accountant")
            online = await api.get("/fin/banking/online", "cashier", module="PTX", limit=100)
            assert online["totalAmount"] >= 200
            settle = {"module": "PTX", "upto": now, "bankAccountId": banks["4502101"], "settlementDate": now, "bankReference": "UTR" + key()[:10],
                      "amount": online["totalAmount"]}
            await api.post("/fin/banking/settlements", "cashier", {**settle, "amount": online["totalAmount"] + 1}, expect=400)
            made = await api.post("/fin/banking/settlements", "cashier", settle)
            assert (await api.get("/fin/banking/online", "cashier", module="PTX"))["total"] == 0, "held by the settlement waiting for approval"
            bank_before, gateway_before = await balance("4502101"), await balance("4501003")
            await api.post(f"/fin/vouchers/{made['voucherId']}/approve", "officer")
            assert await balance("4502101") == round(bank_before + online["totalAmount"], 2)
            assert await balance("4501003") == round(gateway_before - online["totalAmount"], 2)
            first_online = online["items"][0]["receiptNo"]
            assert (await api.get(f"/ptx/receipts/{first_online}", "ptx_cashier"))["moneyRealisedOn"] == now

            # ---- Water: counter money, day close and a bank deposit prepared in Finance ----------------------
            connections = (await api.get("/water/connections", "cashier", paymentStatus="ARREARS", limit=100))["items"]
            consumer = connections[0]["consumerNo"]
            await api.post("/water/payments", "fieldstaff", {"consumerNo": consumer, "amount": 50, "paymentMode": "CASH", "channel": "FIELD",
                                                             "idempotencyKey": key()})
            wclose = await api.post("/water/day-close", "fieldstaff", {"closeDate": now, "declaredCash": 50})
            await api.post(f"/water/day-close/{wclose['id']}/verify", "cashier", {"receivedCash": wclose["systemCash"]})
            await api.post("/fin/postings/run", "accountant")
            wdeposit = await api.post("/fin/banking/deposits", "accountant", {
                "module": "WTR", "closeIds": [wclose["id"]], "bankAccountId": banks["4502102"], "depositDate": now, "challanNo": "WCH-" + key()[:8],
                "depositedCash": wclose["systemCash"]})
            confirmed = await api.post(f"/fin/banking/deposits/WTR/{wdeposit['id']}/confirm", "officer",
                                       {"creditDate": now, "creditedAmount": wdeposit["total"]})
            assert confirmed["voucherNo"] and (await api.get("/fin/banking/deposits", "officer", module="WTR"))["total"] == 1
            assert (await agrees("after water deposit"))["suspense"] == 0

            # ---- refundable deposits -------------------------------------------------------------------------
            water_held = await api.get("/fin/deposits/water", "cashier", limit=5)
            rows = (await api.get("/fin/postings/control", "officer"))["rows"]
            in_books = -sum(r["books"] for r in rows if r["accountCode"] == "3401001")
            assert water_held["totalHeld"] == round(in_books, 2), "Water's deposit register and the books agree"
            before = await balance("3401002")
            body = {"kind": "EARNEST", "partyName": "Sri Balaji Constructions", "purpose": "Earnest money for road work tender", "amount": 25000,
                    "receivedOn": now, "fundId": funds["GEN"], "functionId": functions["PWR"], "moneyHeadId": heads["4502101"],
                    "liabilityHeadId": heads["3401002"]}
            offered = await api.get("/fin/heads", "accountant", kind="DEPOSIT", notModuleHeld=True)
            assert [h["code"] for h in offered["items"]] == ["3401002", "3401003"], "Accounts where Water, bookings and tree planting hold deposits are not offered"
            await api.post("/fin/deposits", "accountant", {**body, "liabilityHeadId": heads["3401001"]}, expect=400)
            deposit = await api.post("/fin/deposits", "accountant", body)
            assert deposit["status"] == "AWAITING" and deposit["held"] == 0
            await api.post(f"/fin/vouchers/{deposit['receiptVoucherId']}/approve", "officer")
            deposit = await api.get(f"/fin/deposits/{deposit['id']}", "officer")
            assert deposit["status"] == "HELD" and deposit["held"] == 25000 and await balance("3401002") == round(before - 25000, 2)
            release = {"entryDate": now, "reason": "Tender closed, returned", "functionId": functions["PWR"]}
            part = await api.post(f"/fin/deposits/{deposit['id']}/entries", "accountant",
                                  {**release, "kind": "REFUND", "amount": 20000, "accountHeadId": heads["4502101"]})
            assert part["waiting"] == 20000
            await api.post(f"/fin/deposits/{deposit['id']}/entries", "accountant",
                           {**release, "kind": "REFUND", "amount": 6000, "accountHeadId": heads["4502101"]}, expect=400)
            await api.post(f"/fin/vouchers/{part['entries'][0]['voucherId']}/approve", "officer")
            rest = await api.post(f"/fin/deposits/{deposit['id']}/entries", "accountant",
                                  {**release, "kind": "FORFEIT", "amount": 5000, "accountHeadId": heads["1404003"]})
            await api.post(f"/fin/vouchers/{rest['entries'][-1]['voucherId']}/approve", "officer")
            closed_deposit = await api.get(f"/fin/deposits/{deposit['id']}", "officer")
            assert closed_deposit["status"] == "CLOSED" and closed_deposit["held"] == 0
            assert (await api.get("/fin/deposits", "officer", status="CLOSED"))["total"] == 1
            assert await balance("3401002") == before
            trial = await api.get("/fin/books/trial-balance", "officer", limit=1)
            assert trial["summary"]["balanced"]
            await agrees("at the end")


def test_money_in_end_to_end():
    asyncio.run(scenario())
