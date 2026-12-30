"""From the order to the supplier's bill: part deliveries, late and rejected goods, and a bill Finance passes only when order, goods and invoice agree (SRS INV-FR-006, 007)."""
from inv_buy_kit import *  # noqa: F403
from inv_buy_kit import Buy
from inv_kit import *  # noqa: F403


def test_an_order_in_parts_is_paid_for_as_it_is_accepted(run):
    async def scenario(api):
        from app.db.fin_models import FinCommitment
        from app.db.inv_buy_models import InvOrder, InvOrderDue
        b = Buy(api)
        v = (await b.vendors())[0]
        ask = await api.ask(("PIPE160", 60))
        await api.approve(ask)
        no = await b.start(("PIPE160", 100))
        await b.choose(no, await b.offer(no, v, "333.33", gst=18))
        await b.order(no, expect=409)                                                     # not approved yet
        await b.send(no)
        await b.decide(no)
        two = [{"lineNo": 1, "dueOn": day(5), "quantity": "60"}, {"lineNo": 1, "dueOn": day(20), "quantity": "30"}]
        assert "do not add up" in (await b.api.post(f"/purchases/{no}/order", OFFICER, {"due": two}, 400))["detail"]
        two[1]["quantity"] = "40"
        po = await b.order(no, due=two)
        await b.order(no, expect=409)
        o = await api.get(f"/orders/{po}")
        assert d(o["amount"]) == d("39332.94") and o["dueOn"] == day(5) and o["commitmentNo"]
        c = (await rows(FinCommitment, FinCommitment.number == o["commitmentNo"]))[0]
        assert (c.reference, c.status, d(c.amount)) == (po, "OPEN", d("39332.94"))

        # ten weeks late: the penalty runs from the day each part was due, up to the most
        await change(InvOrderDue, InvOrderDue.quantity == 60, due_on=today() - __import__("datetime").timedelta(days=15))
        await change(InvOrder, InvOrder.order_no == po, ordered_on=today() - __import__("datetime").timedelta(days=30))
        assert (await api.get("/orders", view="late"))["counts"]["late"] == 1
        assert (await nightly())["orders"]["late"] == 1 and (await nightly())["orders"]["late"] == 0

        # counted by the keeper: 5 more than the challan's order would allow later, 2 broken now
        grn = await b.came(po, (1, 62), challan="CH-1")
        await b.came(po, (1, 5), challan="ch-1", expect=409)                              # the same challan again
        assert await api.free("PIPE160") == 0                                             # not stock until inspected
        o = await api.get(f"/orders/{po}")                                                # the supplier has delivered it: late no more
        assert (o["lateDays"], o["dueOn"], (await api.get("/orders", view="late"))["counts"]["late"]) == (0, day(20), 0)
        await b.accept(grn, user=KEEPER, expect=403)
        await b.accept(grn, 63, expect=400)
        await b.accept(grn, 60, reason="", expect=400)
        await b.accept(grn, 60)
        r = await api.get(f"/receipts/{grn}")
        assert (d(r["value"]), d(r["lines"][0]["rejected"]), r["lateDays"], r["state"]) == (d("23599.76"), 2, 15, "INSPECTED")
        assert r["toBill"] and (await api.get("/receipts", view="bill"))["total"] == 1
        assert d(r["penalty"]) == d("354.00")                                             # 3 weeks begun, at half a percent
        assert (await api.get(f"/requests/{ask}"))["state"] == "READY"                     # those who waited are served first
        assert (await api.get(f"/orders/{po}"))["state"] == "PART"
        await api.post(f"/receipts/{grn}/sent-back", KEEPER, {"on": day()})
        await api.post(f"/receipts/{grn}/sent-back", KEEPER, {"on": day()}, 409)
        await adds_up()

        # Finance: goods in the stores, not yet in the books; the control still agrees
        control = await b.fin("GET", "/stock/control", ACCOUNTS)
        assert control["agrees"] and sum(x["notBilled"] for x in control["rows"]) == 23599.76, control
        goods = await b.fin("GET", "/bills/goods", ACCOUNTANT, commitmentId=c.id)
        assert goods["order"] == po and [g["receiptNo"] for g in goods["receipts"]] == [grn]
        for amount, receipts, said in (("23599.76", [], "Choose the goods received note"), ("23599.76", ["GRN-2001-00009"], "no goods received note"), ("23600.76", [grn], "₹1.00 more than the goods accepted"),
                                       ("20000", [grn], "less than the goods accepted")):
            got = await b.fin("POST", "/bills", ACCOUNTANT, await b.bill_for(po, amount, receipts), 400)
            assert said in got["detail"], got
        bill = await b.bill_for(po, "23599.76", [grn])
        seen = await b.fin("POST", "/bills/preview", ACCOUNTANT, {**bill, "lines": [{**bill["lines"][0], "amount": "24000"}]})
        assert d(seen["goods"]["difference"]) == d("400.24") and seen["goods"]["problem"]
        seen = await b.fin("POST", "/bills/preview", ACCOUNTANT, bill)
        assert 354.0 in [x["amount"] for x in seen["deductions"]] and not seen["changed"], seen
        await b.pass_bill(bill)
        assert "already on bill" in (await b.fin("POST", "/bills", ACCOUNTANT, await b.bill_for(po, "23599.76", [grn]), 409))["detail"]
        assert (await b.fin("GET", "/stock/control", ACCOUNTS))["agrees"]

        # the rest comes in time: parts add up to the order to the paisa, and what was set aside is let go once all is paid
        last = await b.came(po, (1, 45))
        x = (await api.get(f"/receipts/{last}"))["lines"][0]
        assert d(x["extra"]) == 5
        await b.accept(last, 41, expect=400)
        await b.accept(last)
        r = await api.get(f"/receipts/{last}")
        assert d(r["value"]) == d("39332.94") - d("23599.76") and d(r["penalty"]) == 0
        assert (await api.get(f"/orders/{po}"))["state"] == "DONE"
        await b.came(po, (1, 1), expect=409)
        await nightly()
        assert (await rows(FinCommitment, FinCommitment.id == c.id))[0].status == "OPEN"
        await b.pass_bill(await b.bill_for(po, r["value"], [last]))
        await nightly()
        assert (await rows(FinCommitment, FinCommitment.id == c.id))[0].status == "CLOSED"
        assert (await b.fin("GET", "/stock/control", ACCOUNTS))["agrees"]
        await adds_up()
    run(scenario)


def test_orders_that_change_on_the_way(run):
    async def scenario(api):
        from app.db.fin_models import FinCommitment
        b = Buy(api)
        v = await b.vendors()
        po = await b.ordered(v[1], ("HYPO", 20, 690), ("PHENYL", 10, 285))
        # more time, so that no penalty runs
        await api.post(f"/orders/{po}/extend", OFFICER, {"dueOn": day(5), "reason": "Shorter than before"}, 400)
        await api.post(f"/orders/{po}/extend", OFFICER, {"dueOn": day(25), "reason": "The road was flooded"})
        o = await api.get(f"/orders/{po}")
        assert o["dueOn"] == day(25) and o["lines"][0]["due"][0]["firstOn"] == day(10)
        await api.post(f"/orders/{po}/remind", OFFICER)
        await api.post(f"/orders/{po}/remind", OFFICER, expect=409)                       # once a day
        await api.post(f"/orders/{po}/close", OFFICER, {"reason": "Not needed any more"}, 409)  # nothing has come

        # what spoils needs its last day; what has run out is never accepted
        wrong = await b.came(po, (1, 20), (2, 4))
        await api.post(f"/receipts/{wrong}/cancel", KEEPER, {"reason": "Counted on the wrong order"})
        grn = await b.came(po, (1, 20), (2, 4))
        assert "last day" in (await b.accept(grn, expect=400))["detail"]
        assert "ran out" in (await b.accept(grn, line={"expiresOn": day(-1)}, expect=400))["detail"]
        await b.accept(grn, line={"expiresOn": day(50), "lotNo": "L7"}, how="TESTED", expect=422)
        await b.accept(grn, line={"expiresOn": day(50), "lotNo": "L7"}, how="TESTED", labName="State laboratory", labReport="R-88")
        assert await api.free("HYPO") == 20

        # the rest will not come: what came is still paid for, and the money left is let go
        await api.post(f"/orders/{po}/cancel", OFFICER, {"reason": "Not needed any more"}, 409)
        await api.post(f"/orders/{po}/close", OFFICER, {"reason": "The firm cannot supply the rest"})
        value = (await api.get(f"/receipts/{grn}"))["value"]
        assert (await api.get("/receipts", view="bill"))["counts"]["bill"] >= 1
        await b.pass_bill(await b.bill_for(po, value, [grn]))
        await nightly()
        number = (await api.get(f"/orders/{po}"))["commitmentNo"]
        assert (await rows(FinCommitment, FinCommitment.number == number))[0].status == "CLOSED"

        # cancelled before anything came: the money is free at once and another offer can be taken
        po = await b.ordered(v[2], ("LED35", 10, 1700))
        await api.post(f"/orders/{po}/cancel", KEEPER, {"reason": "The firm withdrew"}, 403)
        await api.post(f"/orders/{po}/cancel", OFFICER, {"reason": "The firm withdrew"})
        o = await api.get(f"/orders/{po}")
        assert (await rows(FinCommitment, FinCommitment.number == o["commitmentNo"]))[0].status == "CLOSED"
        assert (await b.see(o["purchaseNo"]))["state"] == "DRAFT"
        x = await api.get("/items/LED35")
        assert d(x["onOrder"]) == 0

        # a bill for other supplies is none of the stores' business unless the city says so
        await adds_up()
    run(scenario)


def test_the_budget_holds_and_home_tells_who_is_waited_for(run):
    async def scenario(api):
        b = Buy(api)
        v = await b.vendors()
        # more than the budget: only the Commissioner, with the reason, and Finance has to allow it
        no = await b.start(("DEWATER", 200))
        x = await b.see(no)
        assert d(x["budget"]["short"]) > 0 and x["route"]["code"] == "OPEN", x["budget"]
        await api.post(f"/purchases/{no}/cancel", OFFICER, {"reason": "Far too many"})

        po = await b.ordered(v[0], ("MCB32", 10, 390))
        home = await api.get("/home", KEEPER)
        assert "Deliveries to expect" in [q["text"] for q in home["queues"]], home["queues"]
        grn = await b.came(po, (1, 10))
        assert "Goods to inspect" in [q["text"] for q in (await api.get("/home"))["queues"]]
        for code, kind in ((grn, "RECEIPT"), (po, "ORDER")):
            assert (await api.get("/scan", KEEPER, code=code))["kind"] == kind
        await b.accept(grn, 0, reason="All of them are the wrong rating")
        assert (await api.get(f"/orders/{po}"))["state"] == "OPEN" and await api.free("MCB32") == 0
        page = await api.get("/items/MCB32")
        assert page["buying"]["coming"][0]["orderNo"] == po and page["buying"]["prices"] == []
        log = await api.get("/activity", area="BUYING")
        assert log["total"] >= 5 and all(e["text"] and "_" not in e["text"] for e in log["items"]), log["items"][:2]
        seen = await api.get(f"/orders/{po}", KEEPER)                                    # a keeper counts goods, not money
        assert seen["amount"] is None and seen["history"] and "₹" not in str(seen)
        for r in seen["receipts"]:
            assert "₹" not in str(await api.get(f"/receipts/{r['receiptNo']}", KEEPER))
        await api.get("/orders", CITIZEN, 403)
        await adds_up()
    run(scenario)
