"""
End-to-end tests of who is billed, at what rate, and the bills (SRS UCH-FR-001 to 007, 015 and 021), one test per process, against a fresh database.

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_accounts_e2e.py -q
"""
import datetime

from uch_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, OFFICER, SWEEPER, WATER_OFFICER, W, add_months, books_agree, change, d, month_end, month_start, rows, run, today  # noqa: F401


def test_accounts_open_by_themselves(run):  # UCH-FR-001, UCH-FR-015
    async def steps(api):
        await api.post("/users/refresh", CASHIER, expect=403)
        first = await api.post("/users/refresh", OFFICER)
        assert first["opened"] > 1000
        again = await api.post("/users/refresh", OFFICER)
        assert (again["opened"], again["changed"], again["closed"]) == (0, 0, 0)
        page = await api.get("/users", OFFICER, limit=20)
        assert set(page["counts"]) == {"PROPERTY", "TRADE", "VENDOR"} and page["total"] == sum(page["counts"].values()) and len(page["items"]) == 20
        homes = await api.get("/users", OFFICER, source="PROPERTY", category="HOUSEHOLD", limit=100)
        assert homes["items"] and all(u["upin"] and u["categoryBy"] != "OFFICER" for u in homes["items"])
        # field staff see their own ward
        mine = await api.get("/users", SWEEPER, limit=100)
        assert mine["items"] and {u["wardNumber"] for u in mine["items"]} == {14}
        # a trade that closes in Trade Licences closes here, and what it owes stays
        from app.db.trl_models import TrlEstablishment
        from app.db.uch_models import UchUser
        trade = (await rows(UchUser, UchUser.source == "TRADE"))[0]
        old = (await rows(TrlEstablishment, TrlEstablishment.id == trade.source_id))[0]
        await change(TrlEstablishment, TrlEstablishment.id == trade.source_id, status="CLOSED")
        assert (await api.post("/users/refresh", OFFICER))["closed"] == 1
        assert (await api.get(f"/users/{trade.user_no}", OFFICER))["status"] == "CLOSED"
        await change(TrlEstablishment, TrlEstablishment.id == trade.source_id, status=old.status)
        assert (await api.post("/users/refresh", OFFICER))["openedAgain"] == 1
        # an officer's choice is kept when the registers are read again
        no = homes["items"][0]["userNo"]
        await api.put(f"/users/{no}", OFFICER, {"areaSqft": "2500", "reason": "Measured on the spot"})
        await api.post("/users/refresh", OFFICER)
        u = await api.get(f"/users/{no}", OFFICER)
        assert d(u["areaSqft"]) == 2500 and u["categoryBy"] == "OFFICER" and d(u["month"]["amount"]) == 120
        # rooms declared in Property Tax and a licence that says otherwise
        found = await api.get("/mismatches", OFFICER)
        assert found["total"] >= 1 and found["items"][0]["declared"] and found["items"][0]["found"]
        await api.post(f"/mismatches/{found['items'][0]['id']}/settle", OFFICER, {"outcome": "Inspected: six rooms in use", "rooms": 6})
        assert (await api.get("/mismatches", OFFICER, state="OPEN"))["total"] == found["counts"].get("OPEN", found["total"]) - 1
    run(steps)


def test_a_rate_is_proposed_and_approved(run):  # UCH-FR-003, UCH-FR-004
    async def steps(api):
        nxt = add_months(month_start(today()), 1)
        rate = {"categoryCode": "OFFICE", "basis": "SLAB", "slabBy": "AREA", "slabs": [{"upTo": 1000, "amount": "240.00"}, {"upTo": None, "amount": "600.00"}], "resolutionNo": "CR/2026/41", "effectiveFrom": nxt.isoformat()}
        effect = await api.post("/rates/preview", OFFICER, rate)
        assert effect["payMore"] > 0 and effect["payLess"] == 0 and d(effect["monthAfter"]) > d(effect["monthBefore"])
        await api.post("/rates", OFFICER, {**rate, "slabs": rate["slabs"][:1]}, expect=400)
        await api.post("/rates", OFFICER, {**rate, "effectiveFrom": add_months(nxt, -3).isoformat()}, expect=400)
        await api.post("/rates", COMMISSIONER, rate, expect=403)
        no = (await api.post("/rates", OFFICER, rate))["id"]
        await api.post("/rates", OFFICER, rate, expect=409)
        await api.post(f"/rates/{no}/decide", OFFICER, {"approve": True}, expect=403)
        await api.post(f"/rates/{no}/decide", COMMISSIONER, {"approve": False}, expect=400)  # why
        await api.post(f"/rates/{no}/decide", COMMISSIONER, {"approve": True})
        listed = await api.get("/rates", OFFICER, category="OFFICE", limit=10)
        assert {r["status"] for r in listed["items"]} == {"APPROVED"} and listed["total"] == 2
        # a new kind of user has no rate until one is approved
        await api.put("/categories/CAMP", OFFICER, {"code": "CAMP", "nameEn": "Workers' camp", "nameTe": "శిబిరం", "grp": "INSTITUTION"})
        no = await api.shop("Metro camp", categoryCode="CAMP")
        assert (await api.get(f"/users/{no}", OFFICER))["month"]["missing"]
        await api.post(f"/users/{no}/close", OFFICER, {"closedOn": today().isoformat(), "reason": "Opened by mistake"})
    run(steps)


def test_bills_with_missed_days_concession_and_late_fee(run):  # UCH-FR-004, 005, 006, 007, 012
    async def steps(api):
        await api.post("/users/refresh", OFFICER)
        last = add_months(month_start(today()), -1)
        shop = await api.shop("Sri Krishna Stores", months_ago=1)
        late = await api.shop("Half-month Stores", startOn=(last + datetime.timedelta(days=15)).isoformat())
        yearly = await api.shop("Yearly Stores", months_ago=0, cycle="YEARLY")
        days = month_end(last).day
        await api.post("/missed-days", INSPECTOR, {"userNo": shop, "fromDate": last.isoformat(), "toDate": (last + datetime.timedelta(days=4)).isoformat(), "reason": "Vehicle under repair"})
        bad = await api.post("/missed-days/file", INSPECTOR, {"text": f"date,who,reason\n{last},{late},Lane closed\n{last},ward 999,No"})
        assert bad["added"] == 0 and bad["problems"][0]["line"] == 3
        good = await api.post("/missed-days/file", INSPECTOR, {"text": f"date,who,reason\n{last},{shop},Said twice\n{last},{late},Lane closed"})
        assert good["added"] == 2 and (await api.get("/missed-days", OFFICER, search=shop))["total"] == 5  # a day counts once
        # a household below the poverty line pays half
        from app.db.uch_models import UchBill, UchUser
        home = (await api.get("/users", OFFICER, category="HOUSEHOLD", limit=100))["items"][-1]["userNo"]
        await change(UchUser, UchUser.user_no == home, start_on=last)
        ask = {"userNo": home, "code": "BPL", "proofNo": "RC-1", "validFrom": last.isoformat(), "validTo": month_end(add_months(last, 6)).isoformat()}
        await api.post("/concessions", CASHIER, {**ask, "userNo": shop}, expect=400)
        given = (await api.post("/concessions", CASHIER, ask))["concessionNo"]
        await api.post("/concessions", CASHIER, ask, expect=409)
        await api.post(f"/concessions/{given}/decide", CASHIER, {"approve": True}, expect=403)
        await api.post(f"/concessions/{given}/decide", OFFICER, {"approve": True})

        ward22 = (await api.wards())[22]
        seen = await api.post("/bills/run", OFFICER, {"period": last.isoformat(), "wardId": ward22, "preview": True})
        assert (await api.get("/bills", OFFICER, search=shop))["total"] == 0 and seen["bills"] > 0
        await api.post("/bills/run", CASHIER, {"period": last.isoformat()}, expect=403)
        done = await api.post("/bills/run", OFFICER, {"period": last.isoformat()})
        assert done["bills"] >= 3 and d(done["rebates"]) > 0 and d(done["concessions"]) > 0
        await api.post("/bills/run", OFFICER, {"period": last.isoformat()}, expect=(201, 409))
        b = (await api.get("/bills", OFFICER, search=shop))["items"]
        rebate = (d(250) * 5 / days).quantize(d("0.01"), rounding="ROUND_HALF_UP")
        assert len(b) == 1 and (d(b[0]["gross"]), d(b[0]["rebate"]), d(b[0]["current"])) == (250, rebate, 250 - rebate) and b[0]["missedDays"] == 5
        part = (await api.get("/bills", OFFICER, search=late))["items"][0]
        assert d(part["gross"]) == (d(250) * (days - 15) / days).quantize(d("0.01"), rounding="ROUND_HALF_UP") and d(part["rebate"]) == 0
        h = (await api.get("/bills", OFFICER, search=home))["items"][0]
        assert d(h["concession"]) == d(h["gross"]) / 2 and h["dueDate"] == (today() + datetime.timedelta(days=20)).isoformat()

        # the next month: what was not paid becomes arrears, with a late fee once its last day has gone
        await change(UchBill, UchBill.bill_no == b[0]["billNo"], due_date=today() - datetime.timedelta(days=1))
        await api.post("/bills/run", OFFICER, {"period": today().isoformat()})
        new = (await api.get("/bills", OFFICER, search=shop))["items"][0]
        owed = d(b[0]["current"])
        fee = (owed / 100).quantize(d("0.01"), rounding="ROUND_HALF_UP")
        assert (d(new["arrears"]), d(new["penalty"]), d(new["current"]), d(new["total"])) == (owed, fee, 250, owed + fee + 250) and new["isLatest"]
        assert d((await api.get("/bills", OFFICER, search=late))["items"][0]["penalty"]) == 0  # its last day has not come
        y = (await api.get("/bills", OFFICER, search=yearly))["items"][0]
        assert y["periodTo"][5:] == "03-31" and d(y["gross"]) % 250 == 0
        assert (await api.get("/bills", OFFICER, state="UNPAID", limit=1))["counts"]["UNPAID"] > 0
        s = (await api.get(f"/users/{shop}/statement", OFFICER))["rows"]
        assert d(s[-1]["balance"]) == d(new["total"])

        # one bill for the property, here and in Water
        full = await api.get(f"/bills/{h['billNo']}", OFFICER)
        assert full["together"] and d(full["together"]["userCharges"][0]["due"]) > 0
        await books_agree(api)
    run(steps)


def test_large_generators_and_industry(run):  # UCH-FR-002, UCH-FR-021
    async def steps(api):
        no = await api.shop("Kakatiya Function Hall", categoryCode="INDUSTRY", areaSqft="60000", kgPerDay="250")
        found = await api.get("/bulk", INSPECTOR, state="FOUND", search="Kakatiya Function")
        assert found["total"] == 1 and found["items"][0]["waste"]["foundWhy"] and found["items"][0]["waste"]["registerBy"]
        await api.put(f"/users/{no}/waste", INSPECTOR, {"dailyKg": "250", "processing": "PART", "segregates": True, "method": "Compost"}, expect=422)
        await api.put(f"/users/{no}/waste", INSPECTOR, {"dailyKg": "250", "processing": "NONE", "segregates": True, "isHazardous": True}, expect=422)
        reg = {"dailyKg": "250", "processing": "PART", "processedKg": "100", "segregates": True, "method": "Compost", "wasteKind": "Food waste", "isHazardous": True, "authorisationNo": "TSPCB/12", "authorisedTo": (today() + datetime.timedelta(days=90)).isoformat(), "operator": "Sample Hazardous Waste Ltd"}
        await api.put(f"/users/{no}/waste", CASHIER, reg, expect=403)
        await api.put(f"/users/{no}/waste", INSPECTOR, reg)
        await api.post("/bills/run", OFFICER, {"period": today().isoformat()})
        b = (await api.get("/bills", OFFICER, search=no))["items"][0]
        assert d(b["gross"]) == 150 * 20 and "150 kg a day" in b["working"]  # what it composts itself is not collected
        await api.post(f"/users/{no}/waste/check", INSPECTOR, {"complies": False, "note": "Wet and dry waste mixed"})
        assert (await api.get("/bulk", OFFICER, state="FAILING"))["total"] == 1 and (await api.get("/bulk", OFFICER, hazardous="true"))["total"] == 1
    run(steps)
