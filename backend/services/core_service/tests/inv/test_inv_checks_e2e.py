"""Counting the stores, and disposal (SRS INV-FR-013, 015)."""
from inv_kit import ACCOUNTANT, COMMISSIONER, F, KEEPER, OFFICER, WATER, adds_up, change, d, day, nightly, rows, run, today  # noqa: F401, I001  (first: it chooses the test database)
import datetime

from app.db.fin_models import FinVoucher, FinVoucherLine
from app.db.inv_care_models import InvCount
from app.db.inv_models import InvStock

BOARD = [{"name": "S. Rao", "post": "Commissioner"}, {"name": "P. Devi", "post": "Accounts Officer"}, {"name": "K. Reddy", "post": "Municipal Engineer"}]


def test_a_blind_count(run):  # noqa: F811
    async def steps(api):
        await api.stock(("BROOM", 50, "4750.00", {"bin": "C1"}), ("PHENYL", 20, "5700.00", {"expiresOn": day(300), "lotNo": "P1"}), ("LED70", 10, "31500.00", {"bin": "B1"}))
        yearly = {"kind": "YEARLY", "store": "CEN", "dueOn": day(5)}
        assert "does not keep this store" in (await api.post("/counts", OFFICER, {**yearly, "counter": KEEPER}, 400))["detail"]
        await api.post("/counts", KEEPER, {**yearly, "counter": ACCOUNTANT}, 403)
        no = (await api.post("/counts", OFFICER, {**yearly, "counter": ACCOUNTANT}))["countNo"]
        await api.post("/counts", OFFICER, {**yearly, "counter": ACCOUNTANT}, 409)
        c = await api.get(f"/counts/{no}", ACCOUNTANT)
        assert c["may"]["count"] and len(c["items"]) == 3 and all(x["recorded"] is None and x["difference"] is None for x in c["items"])
        by = {x["item"]: x["id"] for x in c["items"]}
        put = lambda item, n, who=ACCOUNTANT, expect=200, **more: api.post(f"/counts/{no}/count", who, {"lineId": by[item], "counted": str(n), **more}, expect)  # noqa: E731
        await put("BROOM", 1, KEEPER, 403)
        await put("BROOM", 47)
        # stock that moves while the count goes on makes no difference: each line is held against that moment
        req = await api.ask(("BROOM", 10), ("LED70", 4))
        await api.approve(req)
        await api.give(req, (1, 10), (2, 4))
        await put("LED70", 6)
        await api.post(f"/counts/{no}/hand-in", ACCOUNTANT, expect=400)
        await put("PHENYL", 19)
        await api.post(f"/counts/{no}/found", ACCOUNTANT, {"item": "BROOM", "bin": "C1", "counted": "1"}, 409)
        await api.post(f"/counts/{no}/found", ACCOUNTANT, {"item": "VEST", "bin": "B2", "counted": "4"})
        assert (await api.get(f"/counts/{no}", OFFICER))["items"][0]["recorded"] is None  # not even the officer, until it is handed in
        assert (await api.post(f"/counts/{no}/hand-in", ACCOUNTANT))["differences"] == 3
        c = await api.get(f"/counts/{no}", OFFICER)
        off = {x["item"]: d(x["difference"]) for x in c["items"] if d(x["difference"])}
        assert off == {"BROOM": -3, "PHENYL": -1, "VEST": 4}
        # counted again: one of them was a mistake
        await api.post(f"/counts/{no}/again", OFFICER, {"lineIds": [by["PHENYL"]]})
        await put("PHENYL", 20)
        assert (await api.post(f"/counts/{no}/hand-in", ACCOUNTANT))["differences"] == 2
        c = await api.get(f"/counts/{no}", OFFICER)
        say = [{"lineId": x["id"], "reason": "Handles broke, not reported" if x["item"] == "BROOM" else "Old gift, never entered"} for x in c["items"] if d(x["difference"])]
        await api.post(f"/counts/{no}/settle", OFFICER, {"lines": say[:1]}, 400)
        await api.post(f"/counts/{no}/settle", OFFICER, {"lines": say})
        asked = {x["item"]: x["correctionNo"] for x in (await api.get("/corrections", COMMISSIONER, state="ASKED"))["items"]}
        await api.post(f"/corrections/{asked['BROOM']}/decide", OFFICER, {"approve": True}, 403)  # who explained it does not approve it
        await api.post(f"/corrections/{asked['BROOM']}/decide", COMMISSIONER, {"approve": False, "note": "Show me the broken ones"})
        assert (await api.get(f"/counts/{no}", OFFICER))["state"] == "COUNTED"
        await api.post(f"/counts/{no}/settle", OFFICER, {"lines": [{"lineId": by["BROOM"], "reason": "Broken handles shown on 12 May"}]})
        for x in (await api.get("/corrections", COMMISSIONER, state="ASKED"))["items"]:
            await api.post(f"/corrections/{x['correctionNo']}/decide", COMMISSIONER, {"approve": True})
        c = await api.get(f"/counts/{no}", OFFICER)
        assert c["state"] == "DONE" and d((await api.get("/items/BROOM"))["held"]) == 37 and d((await api.get("/items/VEST"))["held"]) == 4
        await adds_up()
    run(steps)


def test_regular_counts_start_by_themselves(run):  # noqa: F811
    async def steps(api):
        await api.stock(("TAPE", 30, "420.00"), store="WGL")
        assert (await nightly())["counts"] == 0  # stock that has just come is not due yet
        await change(InvStock, since=today() - datetime.timedelta(days=400))
        made = (await nightly())["counts"]
        assert made >= 1 and (await nightly())["counts"] == 0
        mine = (await api.get("/counts", KEEPER, store="WGL"))["items"]
        assert len(mine) == 1 and mine[0]["kind"] == "CYCLE" and mine[0]["mayCount"]
        assert any(x["page"] == "counts" for x in (await api.get("/home", KEEPER))["queues"])
        c = await api.get(f"/counts/{mine[0]['countNo']}", KEEPER)
        for x in c["items"]:
            await api.post(f"/counts/{c['countNo']}/count", KEEPER, {"lineId": x["id"], "counted": "30"})
        assert (await api.post(f"/counts/{c['countNo']}/hand-in", KEEPER))["state"] == "DONE"
        assert (await nightly())["counts"] == 0  # counted: not due again
        other = (await api.post("/counts", OFFICER, {"kind": "YEARLY", "store": "CEN", "dueOn": day(3), "counter": ACCOUNTANT}))["countNo"]
        await api.post(f"/counts/{other}/stop", OFFICER, {"reason": "The store is being painted"})
        assert [x.state for x in await rows(InvCount, InvCount.count_no == other)] == ["STOPPED"]
        spot = (await api.post("/counts", OFFICER, {"kind": "SPOT", "store": "WGL", "dueOn": day(), "items": ["TAPE"]}))["countNo"]
        x = (await api.get(f"/counts/{spot}", OFFICER))["items"][0]
        await api.post(f"/counts/{spot}/count", OFFICER, {"lineId": x["id"], "counted": "29"})
        await api.post(f"/counts/{spot}/hand-in", OFFICER)
        await api.post(f"/counts/{spot}/settle", OFFICER, {"lines": [{"lineId": x["id"], "reason": "One roll used up"}]})
        await api.get("/counts", WATER, 403)
    run(steps)


def test_disposal(run):  # noqa: F811
    async def steps(api):
        await api.stock(("TYRE", 10, "98000.00"), ("LED35", 20, "30000.00", {"bin": "B1"}), ("CUTTER", 1, "3400.00", {"bin": "T1"}))
        at = {x["item"]: x["id"] for x in (await api.get("/stock", OFFICER, limit=100))["items"] if x["item"] in ("TYRE", "LED35", "CUTTER") and x["store"] == "CEN"}
        tool = (await api.post("/tools", OFFICER, {"stockId": at["CUTTER"], "howMany": 1}))["tools"][0]
        assert (await api.get("/disposals/choices", OFFICER, kind="TOOL"))["total"] >= 1 and (await api.get("/disposals/choices", OFFICER, search="tyre"))["items"][0]["stockId"] == at["TYRE"]
        asset = (await api.get("/disposals/choices", OFFICER, kind="ASSET"))["items"][0]
        base = {"title": "Worn tyres, a cutter and an old asset", "why": "WORN_OUT", "reason": "No longer safe to use on the road", "way": "AUCTION"}
        await api.post("/disposals", OFFICER, {**base, "lines": [{"stockId": at["LED35"], "quantity": "5"}]}, 400)  # electrical waste is not auctioned
        await api.post("/disposals", KEEPER, {**base, "lines": [{"stockId": at["TYRE"], "quantity": "5"}]}, 403)
        no = (await api.post("/disposals", OFFICER, {**base, "papers": [await api.photo(OFFICER)], "lines": [{"stockId": at["TYRE"], "quantity": "6", "reserve": "3000"}, {"toolNo": tool, "reserve": "200"}, {"assetId": asset["assetId"], "reserve": "0"}]}))["disposalNo"]
        # set apart at once, and no longer free for anything else
        assert await api.free("TYRE") == 4
        apart = (await api.get("/stock", OFFICER, item="TYRE", state="APART"))["items"][0]
        assert "waits for a decision" in (await api.post(f"/stock/{apart['id']}/unlock", OFFICER, {"quantity": "1", "reason": "One is still good"}, 400))["detail"]
        await api.post("/corrections", OFFICER, {"stockId": apart["id"], "kind": "DAMAGED", "quantity": "1", "reason": "Cut in the wall"}, 400)
        await api.post(f"/tools/{tool}/lend", OFFICER, {"worker": "T-1"}, 409)
        await api.post("/disposals", OFFICER, {**base, "lines": [{"assetId": asset["assetId"]}]}, 409)
        # the board
        yes = {"approve": True, "metOn": day(), "members": BOARD, "lines": [{"lineNo": 1, "reserve": "4000"}]}
        await api.post(f"/disposals/{no}/decide", OFFICER, yes, 403)
        assert "3 members" in (await api.post(f"/disposals/{no}/decide", COMMISSIONER, {**yes, "members": BOARD[:2]}, 400))["detail"]
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, yes)
        sale = {"saleRef": "MSTC/24/118", "soldOn": day(), "buyer": "Sri Balaji Traders", "lines": [{"lineNo": 1, "amount": "3900"}, {"lineNo": 2, "amount": "250"}, {"lineNo": 3, "amount": "1500"}]}
        assert "may not go below" in (await api.post(f"/disposals/{no}/sold", OFFICER, sale, 400))["detail"]
        await api.post(f"/disposals/{no}/left", OFFICER, {"leftOn": day()}, 409)
        sale["lines"][0]["amount"] = "4100"
        await api.post(f"/disposals/{no}/sold", OFFICER, sale)
        await api.post(f"/disposals/{no}/stop", OFFICER, {"reason": "Changed our mind"}, 409)
        assert "before it is paid" in (await api.post(f"/disposals/{no}/left", OFFICER, {"leftOn": day()}, 400))["detail"]
        await api.post(f"/disposals/{no}/left", OFFICER, {"leftOn": day(), "paidRef": "RC-551", "paidOn": day(), "vehicleNo": "TS03X1"})
        x = await api.get(f"/disposals/{no}", OFFICER)
        assert x["state"] == "DONE" and d(x["amount"]) == 5850 and x["voucher"] and x["items"][2]["voucher"] and d(x["items"][0]["cost"]) == d("58800.00")
        assert d((await api.get("/items/TYRE"))["held"]) == 4 and (await api.get(f"/tools/{tool}", OFFICER))["state"] == "GONE"
        await adds_up()
        # Finance: the money for the stock, and the asset off the register with its own voucher
        v = (await rows(FinVoucher, FinVoucher.reference == no))[0]
        assert v.status == "SUBMITTED" and sorted((ln.debit, ln.credit) for ln in await rows(FinVoucherLine, FinVoucherLine.voucher_id == v.id)) == [(0, 4350), (4350, 0)]
        assert asset["assetId"] not in [a.get("assetId") for a in (await api.get("/disposals/choices", OFFICER, kind="ASSET", limit=100))["items"]]
        assert (await api.call("GET", f"/assets/{asset['assetId']}", ACCOUNTANT, base=F))["events"][-1]["kind"] == "DISPOSED"
    run(steps)


def test_recycler_refusal_and_destroying(run):  # noqa: F811
    async def steps(api):
        led = next(x for x in (await api.get("/stock", OFFICER, item="LED35"))["items"] if x["store"] == "CEN")
        body = {"title": "Failed LED lights", "why": "SCRAP", "reason": "Drivers burnt, beyond repair", "way": "RECYCLER", "lines": [{"stockId": led["id"], "quantity": "8", "reserve": "400"}]}
        no = (await api.post("/disposals", OFFICER, body))["disposalNo"]
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, {"approve": False, "note": "Try the warranty first"})
        assert await api.free("LED35", "CEN") == 20  # everything is back
        no = (await api.post("/disposals", OFFICER, body))["disposalNo"]
        yes = {"approve": True, "metOn": day(), "members": BOARD}
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, {**yes, "way": "AUCTION"}, 400)
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, yes)
        # nobody offers that much: the board meets again
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, {**yes, "lines": [{"lineNo": 1, "reserve": "300"}], "note": "No offer at the first value"})
        sale = {"saleRef": "WO-7", "soldOn": day(), "buyer": "Green Earth Recyclers", "lines": [{"lineNo": 1, "amount": "300"}]}
        await api.post(f"/disposals/{no}/sold", OFFICER, sale, 400)
        await api.post(f"/disposals/{no}/sold", OFFICER, {**sale, "buyerPermit": "TSPCB/EW/19", "permitUntil": day(-1)}, 400)
        await api.post(f"/disposals/{no}/sold", OFFICER, {**sale, "buyerPermit": "TSPCB/EW/19", "permitUntil": day(90)})
        gone = {"leftOn": day(), "paidRef": "RC-9", "paidOn": day()}
        await api.post(f"/disposals/{no}/left", OFFICER, gone, 400)
        await api.post(f"/disposals/{no}/left", OFFICER, {**gone, "certificateNo": "FORM-6/88"})
        # destroyed: no money, but a certificate
        led = next(x for x in (await api.get("/stock", OFFICER, item="LED35"))["items"] if x["store"] == "CEN")
        no = (await api.post("/disposals", OFFICER, {**body, "way": "DESTROY", "lines": [{"stockId": led["id"], "quantity": "2"}]}))["disposalNo"]
        await api.post(f"/disposals/{no}/decide", COMMISSIONER, yes)
        await api.post(f"/disposals/{no}/sold", OFFICER, sale, 409)
        await api.post(f"/disposals/{no}/left", OFFICER, {"leftOn": day(), "certificateNo": "CD-2"})
        assert d((await api.get("/items/LED35"))["held"]) == 10 and (await api.get("/disposals", OFFICER, view="done"))["total"] == 3
        await adds_up()
        await api.get("/disposals", KEEPER, 403)
    run(steps)
