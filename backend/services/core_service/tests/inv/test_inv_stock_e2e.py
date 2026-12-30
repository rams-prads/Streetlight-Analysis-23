"""Items, stores, shelves, the opening stock, what stock is worth, and Finance beside it (SRS INV-FR-001, 002, 010)."""
from inv_kit import ACCOUNTANT, ACCOUNTS, CITIZEN, COMMISSIONER, CREW, F, KEEPER, OFFICER, WATER, adds_up, d, day, nightly, rows, run, set_value  # noqa: F401, I001  (first: it chooses the test database)
from decimal import Decimal

from app.core.inv_calc import abc, fifo, late_penalty, levels, route_for, share
from app.api.v1.inv.settings import DEFAULT_SETTINGS
from app.db.inv_models import InvItem, InvMove

ITEM = {"code": "ROPE12", "name": "Nylon rope, 12 mm", "unit": "m", "category": "CONSUMABLE", "need": "D", "minQty": "20", "reorderQty": "50", "maxQty": "200", "leadDays": 5, "rate": "18", "gstPercent": "12"}


def test_arithmetic():
    assert share("100.00", 3, 1) == d("33.33") and share("66.67", 2, 2) == d("66.67")
    assert fifo([(10, "100.00"), (5, "75.00")], 12) == [(d(10), d("100.00")), (d(2), d("30.00"))]
    assert levels(Decimal(2), 10, 15, 60) == {"min": d(30), "reorder": d(50), "max": d(170)}
    assert abc({"x": 70, "y": 20, "z": 10, "none": 0}) == {"x": "A", "y": "B", "z": "C", "none": "C"}
    import datetime
    due = datetime.date(2026, 12, 1)
    assert late_penalty(100000, due, due, "0.5", 10) == 0
    assert late_penalty(100000, due, due + datetime.timedelta(days=1), "0.5", 10) == d("500.00")
    assert late_penalty(100000, due, due + datetime.timedelta(days=400), "0.5", 10) == d("10000.00")


def test_buying_route_on_each_limit():
    """The limits of the General Financial Rules, exactly on them and one paisa over."""
    rules = DEFAULT_SETTINGS["buying"]["rules"]
    code = lambda value, gem, contract=False: route_for(rules, value, gem, contract)["code"]  # noqa: E731
    assert [code(v, False) for v in ("50000", "50000.01", "500000", "500000.01", "4999999.99", "5000000")] == ["DIRECT", "COMMITTEE", "COMMITTEE", "LIMITED", "LIMITED", "OPEN"]
    assert [code(v, True) for v in ("50000", "50000.01", "1000000", "1000000.01")] == ["GEM_DIRECT", "GEM_L1", "GEM_L1", "GEM_BID"]
    assert code("9000000", False, True) == "CONTRACT"


def test_items_and_stores(run):  # noqa: F811
    async def steps(api):
        opts = await api.get("/options", OFFICER)
        assert {"items.manage", "stock.give"} <= set(opts["can"]) and len(opts["stores"]) == 4 and "settings.manage" not in opts["can"]
        await api.get("/options", CITIZEN, 403)
        # the list, its search and its paging
        first = await api.get("/items", limit=5)
        assert first["total"] == len(first["items"]) + 55 and first["counts"]["out"] == 60, first["counts"]
        assert [x["code"] for x in (await api.get("/items", search="బ్లీచింగ్"))["items"]] == ["BLEACH"]
        # an item: added, refused twice, changed, its code kept
        await api.post("/items", KEEPER, ITEM, 403)
        await api.post("/items", OFFICER, ITEM)
        assert "already" in (await api.post("/items", OFFICER, ITEM, 409))["detail"]
        await api.post("/items", OFFICER, {**ITEM, "code": "ACIDX", "hazardous": True}, 422)
        assert "keeps its code" in (await api.put("/items/ROPE12", OFFICER, {**ITEM, "code": "ROPE13"}, 400))["detail"]
        await api.put("/items/ROPE12", OFFICER, {**ITEM, "name": "Nylon rope, 12 mm, blue"})
        # from a file: all or nothing
        head = "Code,Name,Unit,Kind,Hazardous,Care,Least,Reorder,Most,Price\n"
        bad = await api.post("/items/file", OFFICER, {"csv": head + "NAIL2,Nails 2 inch,kg,Construction material,,,5,10,50,82\nROPE12,Rope,m,Consumables,,,,,,\nX9,Thing,kg,Magic,,,,,,"}, 400)
        assert "Row 3" in bad["detail"] and "Row 4" in bad["detail"] and "Nothing was added" in bad["detail"]
        await api.get("/items/NAIL2", OFFICER, 404)
        assert (await api.post("/items/file", OFFICER, {"csv": head + "NAIL2,Nails 2 inch,kg,Construction material,,,5,10,50,82"}))["added"] == 1
        # a store and its shelves
        store = {"code": "HNK", "name": "Hanamkonda ward store", "kind": "WARD", "wardId": opts["wards"][0]["id"], "keepers": [KEEPER], "latitude": 18.0, "longitude": 79.57}
        await api.post("/stores", OFFICER, {**store, "keepers": ["nobody@x.in"]}, 400)
        await api.post("/stores", OFFICER, store)
        await api.post("/stores/HNK/bins", KEEPER, {"code": "R1", "name": "Rack 1"})
        await api.post("/stores/HNK/bins", KEEPER, {"code": "r1", "name": "Another"}, 409)  # it must not take the first one's name
        await api.put("/stores/HNK/bins/R1", KEEPER, {"code": "R1", "name": "Rack one"})
        got = await api.get("/stores/HNK", KEEPER)
        assert got["bins"][0]["code"] == "R1" and got["keeperNames"] == ["B. Ramesh (Storekeeper)"] and "value" not in got
        assert "value" in (await api.get("/stores/HNK", OFFICER))
        # labels: an item's and a shelf's web address, and a typed code
        assert (await api.get("/scan", KEEPER, code="https://city.example/s/i/PIPE110"))["code"] == "PIPE110"
        assert (await api.get("/scan", KEEPER, code="https://city.example/s/b/HNK/R1")) == {"kind": "SHELF", "code": "R1", "store": "HNK", "name": "Rack one, Hanamkonda ward store"}
        assert (await api.get("/scan", KEEPER, code="pipe110"))["kind"] == "ITEM"
        await api.get("/scan", KEEPER, 404, code="NOTHING")
    run(steps)


def test_opening_and_shelves(run):  # noqa: F811
    async def steps(api):
        # Finance already shows cement: Stores starts from the same quantity and exactly its value
        before = next(x for x in (await api.call("GET", "/stock/items", ACCOUNTANT, base=F))["items"] if x["code"] == "CEMENT")
        held = d(before["quantity"])
        assert held > 0
        assert "Finance already shows" in (await api.post("/opening", OFFICER, {"store": "CEN", "lines": [{"item": "CEMENT", "quantity": "5", "value": "100", "expiresOn": day(60)}]}, 400))["detail"]
        out = await api.stock(("CEMENT", held, "1", {"expiresOn": day(60), "lotNo": "C1", "bin": "Y1"}), ("PIPE160", 100, "46500.00", {"bin": "A1"}))
        assert out["voucher"] and out["fromFinance"] == ["Cement, 50 kg bag"]
        cement = await api.get("/items/CEMENT")
        assert d(cement["held"]) == held and d(cement["value"]) == d(before["value"])
        assert "last day" in (await api.post("/opening", OFFICER, {"store": "CEN", "lines": [{"item": "HYPO", "quantity": "5", "value": "100"}]}, 400))["detail"]
        # Finance no longer takes a typed file for what Stores keeps
        r = await api.call("POST", "/stock/moves", ACCOUNTANT, {"csv": f"date,item,type,quantity,value,reference,function\n{day()},CEMENT,ISSUE,1,,X-1,"}, 400, base=F)
        assert "kept in Stores" in r["detail"]
        # between shelves, set apart and put back: nothing changes in worth
        lot = next(x for x in (await api.get("/stock", KEEPER, item="PIPE160"))["items"])
        await api.post(f"/stock/{lot['id']}/shelf", KEEPER, {"quantity": "30", "toBin": "Y1"})
        await api.post(f"/stock/{lot['id']}/lock", KEEPER, {"quantity": "20", "reason": "Cracked ends"})
        pipe = await api.get("/items/PIPE160")
        assert (d(pipe["held"]), d(pipe["free"]), d(pipe["value"])) == (100, 80, d("46500.00"))
        apart = (await api.get("/stock", KEEPER, item="PIPE160", state="APART"))["items"][0]
        await api.post(f"/stock/{apart['id']}/unlock", KEEPER, {"quantity": "20", "reason": "Ends cut, sound"}, 403)
        await api.post(f"/stock/{apart['id']}/unlock", OFFICER, {"quantity": "20", "reason": "Ends cut, sound"})
        assert await api.free("PIPE160") == 100
        await adds_up()
        # the unit cannot change under recorded stock, and a store with stock cannot close
        full = {**{k: pipe[k] for k in ("code", "name", "category", "need", "minQty", "reorderQty", "maxQty", "leadDays", "rate", "gstPercent")}, "unit": "feet"}
        assert "unit stays" in (await api.put("/items/PIPE160", OFFICER, full, 400))["detail"]
    run(steps)


def test_average_cost_and_finance(run):  # noqa: F811
    """Three awkward prices, issues in between: Stores and Finance agree to the paisa, and the last of it takes what is left."""
    async def steps(api):
        await api.stock(("ALUM", 3, "100.00"))
        no = await api.ask(("ALUM", 3), user=WATER)
        await api.post(f"/requests/{no}/decide", WATER, {"approve": True}, 403)  # one's own
        await api.approve(no)
        one, two = await api.give(no, (1, 1)), await api.give(no, (1, 2))
        costs = [d((await api.get(f"/slips/{s}"))["cost"]) for s in (one, two)]
        assert costs == [d("33.33"), d("66.67")], costs
        item = (await rows(InvItem, InvItem.code == "ALUM"))[0]
        assert (item.held_qty, item.held_value) == (0, 0)
        assert all(m.fin_move_id for m in await rows(InvMove, InvMove.item_id == item.id))
        # nightly voucher for what was used: once, for the accounts officer to approve
        out = await nightly()
        assert out["voucher"] and (await nightly())["voucher"] is None
        await adds_up()
    run(steps)


def test_first_in_first_out(run):  # noqa: F811
    async def steps(api):
        await api.stock(("TMT12", 10, "600.00"))
        await set_value("valuation", method="FIFO")
        await api.stock(("TMT12", 10, "900.00"), store="CEN")
        no = await api.ask(("TMT12", 15), department="WATER")
        await api.approve(no)
        slip = await api.give(no, (1, 15))
        x = await api.get(f"/slips/{slip}")
        assert d(x["cost"]) == d("1050.00")  # 600 and half of 900
        assert d((await api.get("/items/TMT12"))["value"]) == d("450.00")
        # five come back at what they were given at, 70 each
        await api.post(f"/slips/{slip}/return", KEEPER, {"lines": [{"lineId": x["lines"][0]["id"], "quantity": "5"}]})
        assert d((await api.get("/items/TMT12"))["value"]) == d("800.00")
        await adds_up()
        await set_value("valuation", method="AVERAGE")
        assert (await api.put("/settings/valuation", COMMISSIONER, {"value": {"method": "LIFO"}, "reason": "Trying it"}, 400))["detail"]
        await api.put("/settings/valuation", OFFICER, {"value": {"method": "FIFO"}, "reason": "Trying it"}, 403)
    run(steps)


def test_roles(run):  # noqa: F811
    async def steps(api):
        await api.get("/stock", CREW, 403)
        assert "value" not in (await api.get("/items/PIPE160", WATER))
        assert "value" in (await api.get("/items/PIPE160", ACCOUNTS))
        assert "stores" not in await api.get("/items/PIPE160", CREW)
        await api.get("/activity", KEEPER, 403)
        log = await api.get("/activity", OFFICER, search="opening")
        assert log["total"] >= 3 and all("opening" in x["text"].lower() for x in log["items"])
        home = await api.get("/home", KEEPER)
        assert "value" not in home and home["counts"]["out"] > 0
        assert "value" in await api.get("/home", OFFICER)
    run(steps)
