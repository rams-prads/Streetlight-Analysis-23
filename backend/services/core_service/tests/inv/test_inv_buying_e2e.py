"""Buying up to the approval: reorder levels, the yearly plan, rate contracts, the route for each value, offers, minutes, and purchases split to stay under a limit (SRS INV-FR-003, 005)."""
from inv_buy_kit import *  # noqa: F403
from inv_buy_kit import MEMBERS, Buy
from inv_kit import *  # noqa: F403


def test_the_route_follows_the_value_to_the_rupee(run):
    async def scenario(api):
        b = Buy(api)
        v = await b.vendors()
        no = await b.start(("PIPE110", 100))
        x = await b.see(no)
        assert x["route"]["code"] == "DIRECT" and d(x["estValue"]) == 14000 and [m["where"] for m in x["missing"]] == ["offers"]
        await b.send(no, expect=400)
        await b.start(("PIPE110", 5), ("PIPE110", 6), expect=400)                        # the same item twice
        await api.post("/purchases", KEEPER, {}, expect=(403, 422))

        # exactly fifty thousand is still a direct purchase, and an officer may approve it
        q = await b.offer(no, v[0], 500)
        await b.offer(no, v[0], 400, expect=409)                                          # one offer from each
        await b.choose(no, q)
        x = await b.see(no)
        assert (x["route"]["code"], x["needs"], d(x["value"])) == ("DIRECT", "OFFICER", 50000)

        # one rupee more needs the purchase committee, three offers and the Commissioner
        await api.call("DELETE", f"/purchases/{no}/quotes/{q}", OFFICER)
        q = await b.offer(no, v[0], "500.01")
        await b.choose(no, q)
        x = await b.see(no)
        assert (x["route"]["code"], x["needs"], d(x["value"])) == ("COMMITTEE", "COMMISSIONER", 50001)
        assert [m["where"] for m in x["missing"]] == ["offers", "minutes"]
        cheap = await b.offer(no, "Sri Sai Traders", 480)
        await b.offer(no, "Laxmi Pipes", 450, accepted=False, refusal="Not to the standard asked for")
        x = await b.see(no)
        assert "there are 2" in x["missing"][0]["text"] and [q["accepted"] for q in x["quotes"]] == [True, True, False]
        await b.offer(no, v[1], 520)
        assert (await b.choose(no, q, expect=400))["detail"].startswith("This is not the lowest")
        await b.choose(no, q, reason="The lowest cannot deliver before the rains")
        text = "The committee compared four offers and recommends the one that can deliver in ten days."
        await api.post(f"/purchases/{no}/minutes", OFFICER, {"metOn": day(), "text": text, "members": MEMBERS[:2]}, 400)
        await api.post(f"/purchases/{no}/minutes", OFFICER, {"metOn": day(), "text": text, "members": MEMBERS})
        assert (await b.see(no))["missing"] == [] and cheap
        await b.send(no)
        await b.offer(no, v[2], 100, expect=409)                                          # it is with the approver now

        # nobody approves their own; the Commissioner sends it back, then approves
        await b.decide(no, OFFICER, expect=403)
        assert (await api.get("/purchases", COMMISSIONER, view="decide"))["counts"]["decide"] == 1
        await b.decide(no, approve=False, sendBack=True, note="Attach the delivery promise")
        assert (await b.see(no))["state"] == "DRAFT"
        await b.send(no)
        await b.decide(no)
        assert (await b.see(no))["can"]["order"]
    run(scenario)


def test_gem_contracts_and_a_route_chosen_by_hand(run):
    async def scenario(api):
        b = Buy(api)
        v = await b.vendors()
        # on GeM the lowest of three makers, not of three sellers
        no = await b.start(("PAPERA4", 300), onGem=True)                                  # about 79,500
        for seller, maker, rate in (("Seller One", "JK", 230), ("Seller Two", "JK", 231), ("Seller Three", "TNPL", 235)):
            await b.offer(no, seller, rate, gst=12, maker=maker)
        x = await b.see(no)
        assert x["route"]["code"] == "GEM_L1" and "3 makers and there are 2" in x["missing"][0]["text"], x["missing"]
        first = x["quotes"][0]
        assert first["lowest"] and d(first["total"]) == d("77280.00")                     # 300 x 230 + 12%
        await api.put(f"/purchases/{no}/route", OFFICER, {"route": "GEM_L1", "fewQuotesReason": "Only two makers list this paper"})
        await b.choose(no, first["id"])
        assert (await b.see(no))["missing"] == []

        # another route than the rules propose needs a reason, and then the Commissioner
        no = await b.start(("SEAL40", 4))
        await api.put(f"/purchases/{no}/route", OFFICER, {"route": "SINGLE"}, 400)
        await api.put(f"/purchases/{no}/route", OFFICER, {"route": "CONTRACT", "reason": "It is quicker this way"}, 400)
        await api.put(f"/purchases/{no}/route", OFFICER, {"route": "SINGLE", "reason": "Only the maker of the pump supplies it"})
        x = await b.see(no)
        assert (x["route"]["code"], x["route"]["proposed"], x["needs"]) == ("SINGLE", "DIRECT", "COMMISSIONER")
        await api.post(f"/purchases/{no}/cancel", OFFICER, {"reason": "The pump was replaced"})
        await b.offer(no, v[0], 100, expect=409)

        # a rate contract makes the offer by itself, whatever the value
        body = {"contractNo": "RC-7", "vendorId": v[0]["id"], "validFrom": day(-10), "validTo": day(200), "deliveryDays": 7, "lines": [{"item": "BLEACH", "rate": "40", "gstPercent": 18}]}
        await api.post("/contracts", OFFICER, body)
        no = await b.start(("BLEACH", 2000))
        x = await b.see(no)
        assert (x["route"]["code"], x["quotes"][0]["byContract"], x["quotes"][0]["chosen"], d(x["value"]), x["missing"]) == ("CONTRACT", True, True, 94400, [])
        await api.call("DELETE", f"/purchases/{no}/quotes/{x['quotes'][0]['id']}", OFFICER, expect=400)
        # something else on the list, and the contract no longer covers it
        await api.put(f"/purchases/{no}", OFFICER, {"title": "Bleach and alum", "reason": "For the rains", "store": "CEN", "neededBy": day(20), "lines": [{"item": "BLEACH", "quantity": "2000"}, {"item": "ALUM", "quantity": "10"}]})
        x = await b.see(no)
        assert x["route"]["code"] == "COMMITTEE" and x["quotes"] == [] and x["value"] is None
    run(scenario)


def test_one_need_split_in_two_is_noticed(run):
    async def scenario(api):
        b = Buy(api)
        v = await b.vendors()
        one = await b.start(("CABLE4", 200))                                              # 33,600
        assert (await b.see(one))["split"] is None
        two = await b.start(("CABLE4", 180), ("TAPE", 10))                                # 30,380: together above the limit
        x = await b.see(two)
        assert x["route"]["code"] == "DIRECT" and [s["purchaseNo"] for s in x["split"]["with"]] == [one] and x["split"]["route"] == "Purchase committee"
        assert x["needs"] == "COMMISSIONER" and "split" in [m["where"] for m in x["missing"]]
        await b.choose(two, await b.offer(two, v[0], 150, 12, gst=18))
        assert "separate purchase" in (await b.send(two, expect=400))["detail"]
        await api.put(f"/purchases/{two}/route", OFFICER, {"route": "DIRECT", "splitReason": "A second fault, found after the first purchase"})
        await b.send(two)
        await b.decide(two, OFFICER, expect=403)
        assert (await b.see(two, COMMISSIONER))["split"]["with"]

        # a purchase called off, or long ago, does not count
        from app.db.inv_buy_models import InvPurchase
        await api.post(f"/purchases/{one}/cancel", OFFICER, {"reason": "Bought with the other"})
        await change(InvPurchase, InvPurchase.purchase_no == two, asked_at=utcnow() - __import__("datetime").timedelta(days=100))
        assert (await b.see(await b.start(("CABLE4", 200))))["split"] is None
    run(scenario)


def test_levels_from_real_use_and_the_years_plan(run):
    async def scenario(api):
        b = Buy(api)
        await api.stock(("GLOVES", 400, 27200))
        no = await api.ask(("GLOVES", 180))
        await api.approve(no)
        await api.give(no, (1, 180))
        found = (await api.get("/levels", view="all", search="GLOVES"))["items"][0]
        assert (d(found["now"]["reorder"]), d(found["now"]["max"])) == (250, 1000) and found["new"] and d(found["aMonth"]) > 0, found
        await api.post("/levels", OFFICER, {"levels": [{"item": "GLOVES", "minQty": "50", "reorderQty": "20", "maxQty": "500"}]}, 422)
        await api.post("/levels", KEEPER, {"levels": [{"item": "GLOVES", "minQty": "50", "reorderQty": "300", "maxQty": "500"}]}, 403)
        await api.post("/levels", OFFICER, {"levels": [{"item": "GLOVES", "minQty": "50", "reorderQty": "300", "maxQty": "500"}]})
        want = next(i for i in (await api.get("/to-buy", limit=100))["items"] if i["code"] == "GLOVES")
        assert d(want["suggested"]) == 280, want                                           # up to the most: 500 less the 220 there

        # what a purchase has on the way is not bought twice, and those who wait know of it
        ask = await api.ask(("GLOVES", 300))
        await api.approve(ask)
        no = await b.start(("GLOVES", 280))
        assert [r["requestNo"] for r in (await b.see(no))["requests"]] == [ask]
        left = next(i for i in (await api.get("/to-buy", limit=100))["items"] if i["code"] == "GLOVES")
        assert (d(left["waiting"]), d(left["beingBought"]), d(left["suggested"])) == (80, 280, 300), left  # 500 less the 280 being bought, and the 80 still owed
        await b.decide(no, approve=False, note="Not yet", expect=409)                     # not sent yet
        await api.post(f"/purchases/{no}/cancel", OFFICER, {"reason": "Wait for the plan"})
        assert (await b.see(no))["requests"] == []

        year = (await api.get("/plans"))["years"][-1]
        year = year if isinstance(year, str) else year["year"]
        await api.post("/plans", OFFICER, {"year": year, "growthPercent": "10"})
        plan = await api.get(f"/plans/{year}", search="GLOVES")
        assert plan["items"], plan
        await api.put(f"/plans/{year}/lines", OFFICER, {"department": "WATER", "item": "GLOVES", "quantity": "800"})
        await api.post(f"/plans/{year}/decide", COMMISSIONER, {"approve": True}, 409)
        await api.post(f"/plans/{year}/send", OFFICER)
        await api.post(f"/plans/{year}/decide", OFFICER, {"approve": True}, 403)
        await api.post(f"/plans/{year}/decide", COMMISSIONER, {"approve": True})
        assert (await api.get(f"/plans/{year}"))["state"] == "APPROVED"
        await adds_up()
    run(scenario)
