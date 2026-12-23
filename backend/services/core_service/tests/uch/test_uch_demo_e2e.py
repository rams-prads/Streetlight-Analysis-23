"""
The demonstration city with its four months of user charges: every list opens and is searched, the home page and report add up, and Finance agrees (SRS UCH-FR-022).

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_demo_e2e.py -q
"""
import datetime
import os

os.environ["UCH_DEMO"] = "1"

from uch_kit import ACCOUNTS, ATTENDANT, CASHIER, CITIZEN, COMMISSIONER, CONTRACTOR, F, INSPECTOR, OFFICER, SWEEPER, add_months, books_agree, d, month_start, rows, run, today  # noqa: E402,F401

LISTS = ["users", "bulk", "mismatches", "vending", "missed-days", "bills", "receipts", "day-closes", "adjustments", "rates", "overdue", "notices", "cases", "concessions", "disputes", "fines", "fines/repeat", "pickups", "spaces", "bookings",
         "parking/places", "parking/rates", "parking/tickets", "parking/passes", "parking/actions", "parking/returns", "parking/lease-months", "events", "committees", "orders", "activity", "messages"]

from app.db.uch_models import UchLedger, UchReceipt  # noqa: E402


def test_every_list_opens(run):
    async def steps(api):
        empty = []
        for path in LISTS:
            page = await api.get(f"/{path}", OFFICER, limit=5)
            assert set(page) >= {"items", "total"} and len(page["items"]) <= 5, path
            if not page["total"]:
                empty.append(path)
            assert (await api.get(f"/{path}", OFFICER, search="zzz-nothing-like-this"))["total"] == 0, path
            if page["total"] > 1:
                assert (await api.get(f"/{path}", OFFICER, skip=1, limit=1))["items"][0] == page["items"][1], path
        assert empty == ["cases"], empty
    run(steps)


def test_home_report_and_books(run):  # UCH-FR-022
    async def steps(api):
        home = await api.get("/home", OFFICER)
        late = {q["page"] for q in home["queues"]}
        assert late >= {"bookings", "concessions", "disputes"} and all(q["count"] > 0 and q["late"] <= q["count"] for q in home["queues"])
        assert {"rates", "changes"} <= {q["page"] for q in (await api.get("/home", COMMISSIONER))["queues"]}
        assert "pickups" in {q["page"] for q in (await api.get("/home", INSPECTOR))["queues"]}
        for who in (INSPECTOR, SWEEPER, ATTENDANT):
            await api.get("/options", who)
        first = add_months(month_start(today()), -3)
        report = await api.get("/report", COMMISSIONER, fromMonth=first.isoformat(), toMonth=today().isoformat())
        assert sum(d(m["received"]) for m in report["months"]) == d(report["money"]["received"]) > 0 and 0 < report["homes"]["percent"] <= 100
        assert sum(d(w["billed"]) for w in report["wards"]) == d(report["money"]["billed"])
        mine = await api.get("/mine/home", CITIZEN)
        assert mine["accounts"] and any(w["refType"] == "BOOKING" for w in mine["waiting"])
        await api.get("/parking/returns", CONTRACTOR)
        await books_agree(api)
        # a second start adds nothing
        from app.db.session import AsyncSessionLocal
        from app.db.uch_seed import seed_uch_data
        before = (await api.get("/users", OFFICER, limit=1))["total"], (await api.get("/bills", OFFICER, limit=1))["total"]
        async with AsyncSessionLocal() as db:
            await seed_uch_data(db)
        assert before == ((await api.get("/users", OFFICER, limit=1))["total"], (await api.get("/bills", OFFICER, limit=1))["total"])
    run(steps)


def test_the_figures_on_each_page_are_the_ledger_s(run):  # UCH-FR-022, 008, 006
    async def steps(api):
        day, valid = today(), await rows(UchReceipt, UchReceipt.status == "VALID")
        home = await api.get("/home", OFFICER)
        # thirty days with none left out, each the receipts of that day
        assert [x["day"] for x in home["daily"]] == [(day - datetime.timedelta(days=29 - i)).isoformat() for i in range(30)]
        for x in home["daily"]:
            mine = [r.amount for r in valid if r.receipt_date.isoformat() == x["day"]]
            assert d(x["received"]) == sum(map(d, mine), d(0)) and x["receipts"] == len(mine), x
        assert d(home["today"]["received"]) == d(home["daily"][-1]["received"]) and d(home["month"]["received"]) == sum(d(r.amount) for r in valid if r.receipt_date >= month_start(day))
        late = await api.get("/overdue", OFFICER, limit=100)
        assert (home["overdue"]["accounts"], d(home["overdue"]["amount"])) == (late["total"], d(late["owedInAll"])) and home["overdue"]["longestDays"] == max(x["daysLate"] for x in late["items"])
        assert home["coming"] and all(day.isoformat() <= x["endsAt"][:10] and x["startsAt"][:10] <= (day + datetime.timedelta(days=14)).isoformat() for x in home["coming"])
        # a bill that still holds money from an earlier one is late, so Bills and Overdue speak of the same people
        bills = await api.get("/bills", OFFICER, state="LATE", limit=100)
        assert bills["total"] == bills["counts"]["LATE"] == late["total"] > 0 and all(x["isLatest"] for x in bills["items"])
        # a contractor counts their own bays, so the city says nothing about how full those are
        assert {(p["runBy"], p["taken"] is None) for p in home["places"]} == {("CITY", False), ("CONTRACTOR", True)}
        assert "daily" not in await api.get("/home", ATTENDANT)

        # the report opens on the first month that has bills
        report = await api.get("/report", COMMISSIONER)
        assert d(report["months"][0]["billed"]) > 0 and report["months"][-1]["month"][:7] == day.isoformat()[:7]
        for m in report["months"]:
            assert m["percent"] == (int(round(float(d(m["received"]) / d(m["billed"]) * 100))) if d(m["billed"]) else None) or abs(float(m["percent"]) - float(d(m["received"]) / d(m["billed"]) * 100)) <= 1, m

        # accounts by how they stand: every one is in one group, and what is owed is the ledger's
        every = {k: await api.get("/users", OFFICER, standing=k, limit=100) for k in ("OWES", "CLEAR", "CLOSED", "ALL")}
        sums = every["ALL"]["standings"]
        assert {k: v["total"] for k, v in every.items()} == sums and sums["OWES"] + sums["CLEAR"] + sums["CLOSED"] == sums["ALL"]
        assert all(d(u["due"]) > 0 for u in every["OWES"]["items"]) and all(d(u["due"]) <= 0 for u in every["CLEAR"]["items"])
        balance = {}
        for e in await rows(UchLedger, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT"):
            balance[e.ref_no] = balance.get(e.ref_no, d(0)) + d(e.amount)
        assert d(every["OWES"]["owedInAll"]) == sum(v for v in balance.values() if v > 0)

        # one account's year is its own bills and payments
        one = next(u for u in every["OWES"]["items"] if d(u["due"]) > 0)["userNo"]
        year = await api.get(f"/users/{one}/statement", OFFICER)
        assert len(year["months"]) == 12 and sum(d(m["billed"]) - d(m["paid"]) for m in year["months"]) == balance[one]

        # a collector's day
        desk = await api.get("/desk", CASHIER)
        taken = [r for r in valid if r.collected_by == CASHIER and r.receipt_date == day]
        assert (desk["receipts"], d(desk["received"])) == (len(taken), sum((d(r.amount) for r in taken), d(0))) == (sum(m["count"] for m in desk["modes"]), sum((d(m["amount"]) for m in desk["modes"]), d(0)))
        assert len(desk["last"]) <= 5 and all(r["collectedBy"] == CASHIER for r in desk["last"])
        assert [x["daysLate"] for x in desk["late"]] == sorted((x["daysLate"] for x in desk["late"]), reverse=True)
        await api.get("/desk", CITIZEN, expect=403)

        # a citizen's page: bays free now are those of the city's own places
        facts = (await api.get("/mine/home", CITIZEN))["facts"]
        assert facts["freeBays"] == sum(p["bays"] - p["taken"] for p in home["places"] if p["runBy"] == "CITY") and facts["spaces"] == (await api.get("/spaces", CITIZEN))["total"]
    run(steps)
