"""
Finance phase 6: audit queries and sampling, publication of accounts and Finance Commission conditions, the Financial Health
Index, the credit rating pack, and a municipal bond from proposal through escrow to interest paid. Run on its own database.
"""
import asyncio
import datetime
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-over-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.fin_calc import accrued_share, bond_schedule, draw_sample, health_band, health_index, indicator_score, waterfall  # noqa: E402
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


def test_oversight_rules():
    assert indicator_score(65, 40, 90) == 50 and indicator_score(10, 40, 90) == 0 and indicator_score(95, 40, 90) == 100
    assert indicator_score(100, 120, 80) == 50, "where less is better the target is below the floor"
    assert indicator_score(None, 0, 1) is None
    assert health_index([{"score": 100, "weight": 1}, {"score": 0, "weight": 3}, {"score": None, "weight": 50}]) == 25
    assert health_index([{"score": None, "weight": 1}]) is None and health_band(70) == "GOOD" and health_band(39) == "WEAK"
    rows = [{"id": str(i), "amount": i * 100} for i in range(1, 21)]
    first = draw_sample(rows, 1900, 4, "seed")
    assert first == draw_sample(list(reversed(rows)), 1900, 4, "seed"), "the same seed repeats the draw"
    assert sum(1 for x in first if x["why"] == "VALUE") == 2 and len(first) == 6
    schedule = bond_schedule("1000000", "8", datetime.date(2026, 1, 1), 3, 6, 4)
    assert len(schedule) == 6 and sum(r["principal"] for r in schedule) == Decimal("1000000.00")
    assert [r["principal"] > 0 for r in schedule] == [False, False, True, True, True, True]
    assert schedule[0]["interest"] == Decimal("39671.23") and schedule[-1]["interest"] < schedule[0]["interest"]
    assert accrued_share(900, datetime.date(2026, 1, 1), datetime.date(2026, 4, 1), datetime.date(2026, 1, 31)) == Decimal("300.00")
    assert accrued_share(900, datetime.date(2026, 1, 1), datetime.date(2026, 4, 1), datetime.date(2026, 5, 1)) == Decimal("900.00")
    r = waterfall(100, [("interest", 60), ("sinking", 50), ("reserve", 10)])
    assert r["given"] == {"interest": 60, "sinking": 40, "reserve": 0} and r["released"] == 0 and r["shortfall"] == 20
    assert waterfall(100, [("interest", -5), ("sinking", 30)])["released"] == 70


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

    async def public(self, path, expect=200, **params):
        r = await self.c.get("/api/v1/fin" + path, params=params)
        assert r.status_code == expect, f"{path} -> {r.status_code}: {r.text}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in PEOPLE:
                await api.login(who)
            now = today()
            start = financial_year_start(now)
            last_first = (now.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)  # the first of last month
            mark = uuid.uuid4().hex[:6]

            heads = {}
            for skip in (0, 100):
                heads.update({h["code"]: h["id"] for h in (await api.get("/heads", "officer", limit=100, skip=skip))["items"]})
            funds = {f["code"]: f["id"] for f in (await api.get("/funds", "officer", limit=100))["items"]}
            functions = {f["code"]: f["id"] for f in (await api.get("/functions", "officer", limit=100))["items"]}
            banks = {b["accountCode"]: b["id"] for b in (await api.get("/bank-accounts", "officer", limit=100))["items"]}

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

            for path in ("/audit/samples", "/publications", "/ratings", "/bonds", "/insights"):
                await api.get(path, "engineering", expect=403)
            for path in ("/audit/paras", "/publications", "/ratings", "/bonds"):
                assert (await api.get(path, "auditor", search="zzzz-none"))["total"] == 0
                other = await api.get(path, "officer", expect=(200, 403), tenant="NOWHERE")
                assert not isinstance(other, dict) or not other.get("items")

            # ---- audit -------------------------------------------------------------------------------------------
            own = (await api.get("/audit/paras", "engineering", limit=100))["items"]
            assert own and all(p["assignedTo"] == "engineering.dept@gwmc.gov.in" for p in own), "a department sees only its own"
            internal = (await api.get("/audit/paras", "auditor", source="INTERNAL", limit=1))["items"][0]
            await api.get(f"/audit/paras/{internal['id']}", "engineering", expect=404)
            posted = await voucher([line("2201001", 2500000), line("4502101", 0, 2500000)], "PAYMENT")
            query = {"source": "STATUTORY", "auditYear": "2025-26", "title": f"Test objection {mark}", "details": "Objection for the test.",
                     "category": "PAYMENT", "amount": 1000, "raisedOn": now.isoformat()}
            await api.post("/audit/paras", "accountant", query, expect=403)
            await api.post("/audit/paras", "officer", query, expect=400)  # no para number
            await api.post("/audit/paras", "officer", {**query, "reference": "1.1", "voucherNumbers": "NO-SUCH"}, expect=400)
            await api.post("/audit/paras", "officer", {**query, "source": "INTERNAL"}, expect=403)
            para = await api.post("/audit/paras", "officer", {**query, "reference": "1.1", "voucherNumbers": posted["voucherNo"]})
            assert para["vouchers"][0]["number"] == posted["voucherNo"] and para["status"] == "OPEN"
            answered = await api.post(f"/audit/paras/{para['id']}/replies", "officer", {"text": "The papers are attached."})
            assert answered["status"] == "REPLIED" and not answered["can"]["close"]
            closing = {"text": "Closed by audit.", "reference": "Letter 7", "recovered": 5000}
            await api.post(f"/audit/paras/{para['id']}/close", "officer", closing, expect=403)
            await api.post(f"/audit/paras/{para['id']}/close", "auditor", closing, expect=400)
            done = await api.post(f"/audit/paras/{para['id']}/close", "auditor", {**closing, "recovered": 500})
            assert done["status"] == "CLOSED" and done["recovered"] == 500
            await api.post(f"/audit/paras/{para['id']}/replies", "officer", {"text": "Too late now."}, expect=409)
            assert (await api.post(f"/audit/paras/{para['id']}/reopen", "auditor", {"reason": "More found"}))["status"] == "OPEN"

            draw = {"from": start.isoformat(), "to": now.isoformat(), "above": 2000000, "randomCount": 3}
            await api.post("/audit/samples", "officer", draw, expect=403)
            sample = await api.post("/audit/samples", "auditor", draw)
            assert any(i["voucher"]["number"] == posted["voucherNo"] and i["why"] == "VALUE" for i in sample["items"])
            assert sum(1 for i in sample["items"] if i["why"] == "DRAWN") == 3
            item = next(i for i in sample["items"] if i["voucher"]["number"] == posted["voucherNo"])
            await api.post(f"/audit/sample-items/{item['id']}", "auditor", {"inOrder": False, "remark": "short"}, expect=400)
            checked = await api.post(f"/audit/sample-items/{item['id']}", "auditor",
                                     {"inOrder": False, "remark": "No sanction is on the file."})
            raised = next(i for i in checked["items"] if i["id"] == item["id"])["para"]
            assert raised and checked["queries"] == 1
            await api.post(f"/audit/sample-items/{item['id']}", "auditor", {"inOrder": True}, expect=409)
            assert (await api.get("/audit/paras", "auditor", search=raised))["items"][0]["amount"] == 2500000
            assert raised in await api.get("/audit/paras/export", "auditor")

            # ---- publication and Finance Commission ---------------------------------------------------------------
            current = (await api.get("/years", "officer", search=f"{start.year}-"))["items"][0]
            await api.post("/publications", "officer", {"yearId": current["id"], "kind": "PROVISIONAL"}, expect=400)
            previous_code = f"{start.year - 1}-{start.year % 100:02d}"
            earlier = (await api.get("/publications", "officer", search=previous_code))["items"][0]
            assert earlier["elsewhere"] and (await api.public("/public/accounts", tenant="GWMC"))["total"] == 2
            await api.post(f"/publications/{earlier['id']}/withdraw", "officer", {"reason": "Replaced"}, expect=403)
            await api.post(f"/publications/{earlier['id']}/withdraw", "commissioner", {"reason": "Replaced"})
            checklist = await api.get("/fc-checklist", "officer")
            state = {i["code"]: i["status"] for i in checklist["items"]}
            assert state["PROVISIONAL"] == "NOT_MET" and state["AUDITED"] == "MET" and state["PT_FLOOR"] == "MET"

            found = (await api.get("/years", "officer", search=f"{start.year - 1}-"))["items"]
            old = found[0] if found else await api.post("/years", "officer", {"startYear": start.year - 1})
            # the Finance tests share a database: an earlier one may have closed that year, or months this one writes in
            closed_year = (await api.get(f"/closing/years/{old['id']}", "officer")).get("close") or {}
            if closed_year.get("status") == "CLOSED":
                await api.post(f"/closing/year-closes/{closed_year['id']}/reopen", "commissioner", {"reason": "Test again"})
            for year, from_day in ((current, last_first.isoformat()), (old, "")):
                for period in reversed(await api.get(f"/years/{year['id']}/periods", "officer")):
                    if period["status"] == "CLOSED" and period["endDate"] >= from_day:
                        await api.post(f"/periods/{period['id']}/reopen", "commissioner", {"reason": "Test of the bond"})
            await voucher([line("4502101", 90000), line("1808001", 0, 90000)], "RECEIPT", when=datetime.date(start.year - 1, 6, 10))
            await api.post("/publications/elsewhere", "officer", {
                "yearCode": previous_code, "kind": "PROVISIONAL", "publishedOn": now.isoformat(),
                "externalUrl": "https://example.org/x"}, expect=400)  # the books of that year are here
            audited = {"yearId": old["id"], "kind": "AUDITED", "auditor": "State Audit", "opinion": "UNQUALIFIED",
                       "auditedOn": now.isoformat()}
            await api.post("/publications", "officer", audited, expect=400)  # not closed
            made = await api.post("/publications", "officer", {"yearId": old["id"], "kind": "PROVISIONAL"})
            assert made["status"] == "PREPARED" and len(made["statements"]) == 4
            await api.public(f"/public/accounts/{made['id']}", expect=404, tenant="GWMC")
            await api.post(f"/publications/{made['id']}/publish", "officer", expect=403)
            await api.post(f"/publications/{made['id']}/national", "officer", {"reference": "N1", "submittedOn": now.isoformat()}, expect=(409, 422))
            published = await api.post(f"/publications/{made['id']}/publish", "commissioner")
            assert published["status"] == "PUBLISHED"
            open_page = await api.public(f"/public/accounts/{made['id']}", tenant="GWMC")
            assert len(open_page["statements"]) == 4 and "preparedBy" not in open_page
            assert "Balance sheet".upper() in await api.public(f"/public/accounts/{made['id']}/export", tenant="GWMC")
            await api.public(f"/public/accounts/{made['id']}", expect=404, tenant="NOWHERE")
            await api.post(f"/publications/{made['id']}/national", "officer", {"reference": "CF-77", "submittedOn": now.isoformat()})
            state = {i["code"]: i["status"] for i in (await api.get("/fc-checklist", "officer"))["items"]}
            assert state["PROVISIONAL"] == "MET" and state["NATIONAL"] == "MET"
            await api.post("/fc-checklist/checks", "officer", {"yearCode": current["code"], "code": "AUDITED", "met": True,
                                                              "evidence": "By hand"}, expect=400)
            changed = await api.post("/fc-checklist/checks", "officer", {"yearCode": current["code"], "code": "PT_FLOOR", "met": False,
                                                                        "evidence": "Notification lapsed"})
            assert next(i for i in changed["items"] if i["code"] == "PT_FLOOR")["status"] == "NOT_MET"

            periods = await api.get(f"/years/{old['id']}/periods", "officer")
            for period in periods[:-1]:
                if period["status"] == "OPEN":
                    await api.post(f"/periods/{period['id']}/close", "officer", {"reason": "Month end"})
            asked = await api.post(f"/closing/years/{old['id']}/close", "officer", {"note": "Test close"})
            await api.post(f"/closing/year-closes/{asked['close']['id']}/approve", "commissioner", {})
            final = await api.post("/publications", "officer", audited)
            assert final["opinion"] == "UNQUALIFIED" and final["warning"] is None
            await api.post("/publications", "officer", audited, expect=409)
            await api.post(f"/publications/{final['id']}/publish", "commissioner")

            # ---- municipal bond -----------------------------------------------------------------------------------
            bond = {"name": f"Test bond {mark}", "purpose": "Works for the test of the register.", "green": True, "amount": 1000000,
                    "couponRate": 12, "tenorYears": 1, "couponMonths": 1, "redemptionInstalments": 1, "functionId": functions["PWR"],
                    "liabilityHeadId": heads["3302001"], "interestHeadId": heads["2402001"], "proceedsBankId": banks["4502201"],
                    "escrowBankId": banks["4502202"], "interestBankId": banks["4502203"], "reserveBankId": banks["4502204"],
                    "sinkingBankId": banks["4502205"], "operatingBankId": banks["4502101"], "reserveRequired": 20000,
                    "pledgedModules": "PTX,WTR", "trustee": "Test Trustee"}
            await api.post("/bonds", "auditor", bond, expect=403)
            await api.post("/bonds", "accountant", {**bond, "reserveBankId": banks["4502202"]}, expect=400)
            await api.post("/bonds", "accountant", {**bond, "pledgedModules": "XYZ"}, expect=400)
            await api.post("/bonds", "accountant", bond, expect=409)  # the sample bond keeps its money in those accounts
            for number, key in enumerate(("escrowBankId", "interestBankId", "reserveBankId", "sinkingBankId"), start=1):
                head = await api.post("/heads", "officer", {"code": f"45099{number}{mark[:2]}", "name": f"Test escrow {number} {mark}",
                                                            "headType": "ASSET", "parentCode": "4500000", "kind": "BANK"})
                account = await api.post("/bank-accounts", "officer", {
                    "accountHeadId": head["id"], "fundId": funds["GEN"], "bankName": "Test Bank",
                    "accountNumber": f"9{number}{int(mark, 16)}", "ifsc": "SBIN0001234"})
                bond[key] = account["id"]
            made = await api.post("/bonds", "accountant", bond)
            assert made["status"] == "PROPOSED" and not made["can"]["issue"] and made["incentivePercent"] == 10
            issue = {"issueDate": last_first.isoformat()}
            approval = {"kind": "COUNCIL", "reference": "CR 1", "approvedOn": last_first.isoformat()}
            await api.post(f"/bonds/{made['id']}/approvals", "accountant", approval, expect=403)
            await api.post(f"/bonds/{made['id']}/approvals", "officer", approval)
            await api.post(f"/bonds/{made['id']}/issue", "officer", issue, expect=409)
            await api.post(f"/bonds/{made['id']}/approvals", "officer", {**approval, "kind": "STATE", "reference": "GO 2"})
            waiting = await api.post(f"/bonds/{made['id']}/issue", "officer", issue)
            assert waiting["status"] == "WAITING" and waiting["outstanding"] == 0
            await api.get(f"/bonds/{made['id']}/escrow", "officer", expect=409, on=now.isoformat())
            issued_voucher = waiting["voucher"]["id"]
            await approve(issued_voucher)
            live = await api.get(f"/bonds/{made['id']}", "officer")
            assert live["status"] == "OUTSTANDING" and live["outstanding"] == 1000000
            assert len(live["schedule"]) == 12 and round(sum(s["principal"] for s in live["schedule"]), 2) == 1000000

            spent = await voucher([line("2305002", 200000, 0, "PWR"), line("4502201", 0, 200000, "PWR")], "PAYMENT")
            await voucher([line("2305002", 900000, 0, "PWR"), line("4502101", 0, 900000, "PWR")], "PAYMENT")
            free = (await api.get(f"/bonds/{made['id']}/spending", "accountant", search=mark, limit=100))["items"]
            ids = {x["amount"]: x["id"] for x in free}
            used = await api.post(f"/bonds/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[200000]], "project": "Pumps"})
            assert (used["used"], used["unused"]) == (200000, 800000)
            await api.post(f"/bonds/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[200000]], "project": "Again"}, expect=409)
            await api.post(f"/bonds/{made['id']}/uses", "accountant", {"voucherLineIds": [ids[900000]], "project": "Too much"}, expect=400)
            await reverse_refused(spent["id"])
            assert "Pumps" in await api.get(f"/bonds/{made['id']}/export", "auditor", kind="use")

            ahead = await api.get(f"/bonds/{made['id']}/escrow", "officer", on=now.isoformat())
            assert ahead["collected"] > 0 and ahead["routed"] == ahead["collected"]
            total = sum(ahead["given"].values()) + ahead["released"]
            assert round(total, 2) == round(ahead["balances"]["escrow"] + ahead["routed"], 2), ahead
            assert ahead["given"]["interest"] > 0, "the coupon already due is put by first"
            passed = await api.post(f"/bonds/{made['id']}/escrow", "accountant", {"on": now.isoformat()})
            await api.post(f"/bonds/{made['id']}/escrow", "accountant", {"on": now.isoformat()}, expect=409)
            await approve_number(passed["number"])
            await api.post(f"/bonds/{made['id']}/escrow", "accountant", {"on": now.isoformat()}, expect=400)
            after = await api.get(f"/bonds/{made['id']}", "officer")
            assert after["escrow"]["balances"]["escrow"] == 0
            assert after["escrow"]["balances"]["interest"] == ahead["balances"]["interest"] + ahead["given"]["interest"]
            await reverse_refused(issued_voucher)

            coupons = (await api.get("/payables", "accountant", kind="BONDINT", search=after["bondNo"], limit=100))["items"]
            assert coupons and coupons[0]["amount"] == after["schedule"][0]["interest"]
            order = await api.post("/payments", "accountant", {
                "bankAccountId": banks["4502101"], "mode": "E_PAYMENT", "narration": "Coupon",
                "items": [{"kind": "BONDINT", "refId": coupons[0]["refId"]}]})
            await api.post(f"/payments/{order['id']}/approve", "officer", {})
            await api.post(f"/payments/{order['id']}/result", "accountant",
                           {"itemIds": [i["id"] for i in order["items"]], "paid": True, "paidOn": now.isoformat(), "utr": f"B{mark}"})
            paid = await api.get(f"/bonds/{made['id']}", "officer")
            assert paid["schedule"][0]["interestStatus"] == "PAID" and paid["interestPaid"] == coupons[0]["amount"]

            covered = await api.post(f"/bonds/{made['id']}/covenants", "accountant", {
                "kind": "DISCLOSURE", "title": f"Quarterly report {mark}", "dueOn": now.isoformat(), "repeatMonths": 3})
            entry = covered["covenants"][0]
            after_done = await api.post(f"/covenants/{entry['id']}/done", "accountant", {"doneOn": now.isoformat(), "reference": "Filed"})
            assert len(after_done["covenants"]) == 2 and any(not c["doneOn"] for c in after_done["covenants"])
            await api.post(f"/covenants/{entry['id']}/done", "accountant", {"doneOn": now.isoformat(), "reference": "Filed"}, expect=409)
            claim = {"claimedOn": now.isoformat(), "reference": "Claim 1"}
            claimed = await api.post(f"/bonds/{made['id']}/incentive", "officer", claim)
            assert claimed["incentive"]["amount"] == 100000
            await api.post(f"/bonds/{made['id']}/incentive", "officer", claim, expect=409)
            got = await api.post(f"/bonds/{made['id']}/incentive/receipt", "accountant", {
                "receivedOn": now.isoformat(), "bankAccountId": banks["4502101"], "incomeHeadId": heads["1601002"]})
            assert got["incentive"]["state"] == "waiting"
            await approve(got["incentive"]["voucher"]["id"])

            # ---- health, dashboard and rating -----------------------------------------------------------------------
            view = await api.get("/insights", "commissioner")
            assert view["health"]["score"] is not None and len(view["health"]["indicators"]) == 8 and view["health"]["trend"]
            assert view["debt"]["bonds"] >= 1000000 and view["happiness"] is None and len(view["bills"]["buckets"]) == 4
            await api.put("/insights/indicators", "accountant", {"indicators": [{"code": "DSCR", "weight": 0, "floor": 1, "target": 2}]}, expect=403)
            await api.put("/insights/indicators", "officer", {"indicators": [{"code": "NOPE", "weight": 1, "floor": 1, "target": 2}]}, expect=400)
            changed = await api.put("/insights/indicators", "officer", {"indicators": [{"code": "DSCR", "weight": 0, "floor": 1, "target": 2}]})
            assert next(i for i in changed["indicators"] if i["code"] == "DSCR")["weight"] == 0
            assert "Financial Health Index" in await api.get("/insights/export", "auditor")

            pack = await api.get("/rating/pack", "auditor")
            sections = {s["key"]: s for s in pack["sections"]}
            assert len(sections) == 9 and sections["debt"]["rows"] and len(sections["accounts"]["rows"]) == 2
            assert sections["accounts"]["rows"][0][-1] == "Audited"
            assert "BORROWINGS" in await api.get("/rating/pack/export", "auditor")
            asked = {"agency": f"Agency {mark}", "kind": "SURVEILLANCE", "requestedOn": now.isoformat()}
            await api.post("/ratings", "accountant", asked, expect=403)
            exercise = await api.post("/ratings", "officer", asked)
            result = {"rating": "A+", "outlook": "Stable", "ratedOn": now.isoformat()}
            await api.post(f"/ratings/{exercise['id']}/result", "officer", result, expect=409)
            await api.get(f"/ratings/{exercise['id']}/pack/export", "auditor", expect=404)
            await api.post(f"/ratings/{exercise['id']}/pack", "officer")
            with_query = await api.post(f"/ratings/{exercise['id']}/queries", "officer", {"askedOn": now.isoformat(), "question": "How much is owed?"})
            q = with_query["list"][0]["id"]
            await api.post(f"/rating-queries/{q}/answer", "officer", {"answer": "As in the pack."})
            await api.post(f"/rating-queries/{q}/answer", "officer", {"answer": "As in the pack."}, expect=409)
            assert (await api.post(f"/ratings/{exercise['id']}/result", "officer", result))["status"] == "RATED"
            assert "Pack sent to" in await api.get(f"/ratings/{exercise['id']}/pack/export", "auditor")

            # ---- the books still agree ---------------------------------------------------------------------------
            assert (await api.get("/books/trial-balance", "officer", limit=1))["summary"]["balanced"]
            assert (await api.get("/statements/balance-sheet", "auditor"))["check"]["ok"]
            assert (await api.get("/statements/cash-flow", "auditor"))["check"]["ok"]
            assert (await api.get("/statements/receipts-payments", "auditor"))["check"]["ok"]
            waiting = (await api.get("/dashboard", "auditor"))["closing"]
            assert "auditRepliesToReview" in waiting


def test_oversight_end_to_end():
    asyncio.run(scenario())
