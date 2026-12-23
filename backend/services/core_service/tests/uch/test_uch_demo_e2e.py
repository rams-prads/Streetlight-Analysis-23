"""
The demonstration city with its four months of user charges: every list opens and is searched, the home page and report add up, and Finance agrees (SRS UCH-FR-022).

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_demo_e2e.py -q
"""
import os

os.environ["UCH_DEMO"] = "1"

from uch_kit import ACCOUNTS, ATTENDANT, CITIZEN, COMMISSIONER, CONTRACTOR, F, INSPECTOR, OFFICER, SWEEPER, add_months, books_agree, d, month_start, run, today  # noqa: E402,F401

LISTS = ["users", "bulk", "mismatches", "vending", "missed-days", "bills", "receipts", "day-closes", "adjustments", "rates", "overdue", "notices", "cases", "concessions", "disputes", "fines", "fines/repeat", "pickups", "spaces", "bookings",
         "parking/places", "parking/rates", "parking/tickets", "parking/passes", "parking/actions", "parking/returns", "parking/lease-months", "events", "committees", "orders"]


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
