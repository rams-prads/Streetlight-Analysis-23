"""
The demonstration city with its six months of stores work: every list opens and is searched, nothing is out by a paisa, and a second start adds nothing (SRS INV-FR-017).

Run from backend/services/core_service:
    python -m pytest tests/inv/test_inv_demo_e2e.py -q
"""
import os

os.environ["INV_DEMO"] = "1"

from inv_kit import ACCOUNTANT, COMMISSIONER, CREW, KEEPER, OFFICER, WATER, adds_up, d, run  # noqa: E402,F401

from app.core.inv_calc import amount  # noqa: E402

LISTS = ["items", "stock", "moves", "stores", "requests", "slips", "at-jobs", "transfers", "corrections", "activity", "messages", "to-buy", "levels", "contracts", "suppliers", "purchases", "orders", "receipts", "vehicles", "fuel", "workers", "gear", "gear/needed", "tools", "counts", "disposals", "expiry"]


def test_amounts_read_as_people_write_them():
    assert [amount(12, "bag"), amount(1, "bag"), amount("2.5", "m"), amount(3, "box"), amount(4, "no."), amount(0, "tin"), amount(2, "ltr")] == [
        "12 bags", "1 bag", "2.5 m", "3 boxes", "4 no.", "0 tins", "2 ltr"]


def test_every_list_opens(run):
    async def steps(api):
        for path in LISTS:
            page = await api.get(f"/{path}", OFFICER, limit=5)
            assert set(page) >= {"items", "total"} and page["total"] > 0 and len(page["items"]) <= 5, path
            assert (await api.get(f"/{path}", OFFICER, search="zzz-nothing-like-this"))["total"] == 0, path
            if page["total"] > 1:
                assert (await api.get(f"/{path}", OFFICER, skip=1, limit=1))["items"][0] == page["items"][1], path
    run(steps)


def test_home_levels_and_books(run):
    async def steps(api):
        home = await api.get("/home", OFFICER)
        assert home["queues"] and all(q["count"] > 0 for q in home["queues"]) and home["counts"]["out"] > 0 and d(home["value"]) > 0
        assert "value" not in await api.get("/home", KEEPER) 
        await api.get("/home", CREW, expect=403)  # a crew asks from its own module's job, and follows its own requests
        for who in (COMMISSIONER, WATER, ACCOUNTANT):
            await api.get("/options", who)
        # what is kept aside for requests is told apart from what is locked or on the way
        items = (await api.get("/items", OFFICER, limit=100))["items"]
        assert any(d(x["kept"]) > 0 for x in items) and any(d(x["held"]) > d(x["free"]) + d(x["kept"]) for x in items)
        assert all(d(x["held"]) >= d(x["free"]) + d(x["kept"]) >= 0 for x in items)
        await adds_up()
        from app.db.inv_seed import seed_inv_data
        from app.db.session import AsyncSessionLocal
        before = [(await api.get(f"/{p}", OFFICER, limit=1))["total"] for p in LISTS]
        async with AsyncSessionLocal() as db:
            await seed_inv_data(db)
        assert before == [(await api.get(f"/{p}", OFFICER, limit=1))["total"] for p in LISTS]
    run(steps)


def test_the_report_of_six_months(run):
    async def steps(api):
        r, home = await api.get("/report", OFFICER), await api.get("/home", OFFICER)
        assert r["wrong"] == [] and r["finance"]["differences"] == [] and len(r["months"]) >= 3
        # the same figures as Home, and every breakdown adds up to its total
        assert d(r["value"]["now"]) == d(home["value"]) == d(r["months"][-1]["worth"]) and r["out"]["now"] == home["counts"]["out"]
        for part in ("byKind", "byStore"):
            assert sum(d(x["value"]) for x in r["value"][part]) == d(r["value"]["now"]), part
        assert sum(d(x["value"]) for x in r["value"]["byDepartment"]) == d(r["value"]["given"]) == sum(d(m["given"]) for m in r["months"]) > 0
        assert sum(d(x["value"]) for x in r["buying"]["routes"]) == d(r["buying"]["value"]) > d(r["buying"]["gemValue"]) > 0
        q = r["requests"]
        assert q["asked"] == sum(x["asked"] for x in q["departments"]) >= q["given"] > 0 and 0 <= q["inTimePercent"] <= 100
        assert r["slow"]["count"] == (await api.get("/items", OFFICER, standing="IDLE"))["total"]
        assert r["fuel"]["vehicles"] and d(r["fuel"]["extraLitres"]) > 0 and r["fuel"]["toLookInto"] > 0
        assert r["disposal"]["count"] and d(r["disposal"]["earned"]) > 0 and r["checks"]["lines"] > 0
    run(steps)
