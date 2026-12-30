"""Expiry, fuel, safety gear and tools (SRS INV-FR-011, 012, 014, 016)."""
from inv_kit import COMMISSIONER, CREW, KEEPER, OFFICER, WATER, adds_up, change, d, day, nightly, rows, run, today  # noqa: F401, I001  (first: it chooses the test database)
import datetime

from app.db.inv_care_models import InvFuelFill, InvGearIssue, InvToolLoan
from app.db.inv_models import InvMessage, InvStock


def test_expiry(run):  # noqa: F811
    async def steps(api):
        await api.stock(("MASK", 100, "4800.00", {"expiresOn": day(20), "lotNo": "OLD", "bin": "D1"}), ("MASK", 200, "9600.00", {"expiresOn": day(200), "lotNo": "NEW", "bin": "D1"}),
                        ("CHLORTAB", 40, "1920.00", {"expiresOn": day(3), "lotNo": "C1", "bin": "D1"}))
        soon = await api.get("/expiry", KEEPER)
        assert [x["lotNo"] for x in soon["items"]] == ["C1", "OLD"] and soon["counts"]["all"] == 3 and soon["items"][0]["overValue"] is None  # a storekeeper sees no money
        assert d((await api.get("/expiry", OFFICER))["items"][0]["overValue"]) == d("1920.00")  # nothing of it was ever used
        assert (await nightly())["expiry"]["warned"] == 2 and (await nightly())["expiry"]["warned"] == 0
        # the earliest to expire is given first
        no = await api.ask(("MASK", 120))
        await api.approve(no)
        await api.give(no, (1, 120))
        lots = {x["lotNo"]: d(x["quantity"]) for x in (await api.get("/stock", KEEPER, item="MASK"))["items"]}
        assert lots == {"NEW": 180}
        # past its last day: kept for a request, but locked away and never given
        no = await api.ask(("CHLORTAB", 30))
        await api.approve(no)
        await change(InvStock, InvStock.lot_no == "C1", expires_on=today() - datetime.timedelta(days=1))
        assert await api.free("CHLORTAB") == 0
        assert (await nightly())["expiry"]["locked"] == 1 and (await nightly())["expiry"]["locked"] == 0
        await api.give(no, (1, 1), expect=409)
        past = await api.get("/expiry", KEEPER, view="past")
        assert past["total"] == 1 and past["items"][0]["canWork"]
        home = await api.get("/home", KEEPER)
        assert any(x["page"] == "expiry" and x["count"] == 1 for x in home["queues"])
        await api.post(f"/stock/{past['items'][0]['id']}/unlock", OFFICER, {"quantity": "1", "reason": "Looks fine to me"}, 400)
        c = (await api.post("/corrections", KEEPER, {"stockId": past["items"][0]["id"], "kind": "EXPIRED", "quantity": "40", "reason": "Not used in time"}))["correctionNo"]
        assert not any(x["page"] == "expiry" for x in (await api.get("/home", KEEPER))["queues"])
        await api.post(f"/corrections/{c}/decide", OFFICER, {"approve": True})
        assert (await api.get("/expiry", KEEPER, view="past"))["total"] == 0
        await adds_up()
    run(steps)


def test_fuel(run):  # noqa: F811
    async def steps(api):
        await api.stock(("DIESEL", 500, "48000.00"))
        car = {"regNo": "ts 03 ua 1001", "name": "Tipper of Hanamkonda", "kind": "TIPPER", "department": "SANITATION", "fuel": "DIESEL", "normal": "4", "tankLitres": "150", "cardNo": "FC-11", "driver": "B. Raju", "monthLimit": "400"}
        assert "not a fuel" in (await api.post("/vehicles", OFFICER, {**car, "fuel": "BLEACH"}, 400))["detail"]
        await api.post("/vehicles", KEEPER, car, 403)
        reg = (await api.post("/vehicles", OFFICER, car))["regNo"]
        await api.post("/vehicles", OFFICER, car, 409)
        go = lambda body, expect=201, who=KEEPER: api.post(f"/vehicles/{reg}/fuel", who, body, expect)  # noqa: E731
        pump = {"how": "CARD", "slipNo": "B1", "pump": "IOC, Hunter Road", "amount": "9600"}
        assert (await go({**pump, "filledOn": day(-20), "litres": "100", "reading": "10000"}))["odd"] == []
        assert (await go({**pump, "filledOn": day(-10), "litres": "50", "reading": "10200", "fullTank": False}))["odd"] == []
        out = await go({**pump, "filledOn": day(-9), "litres": "50", "reading": "10400"})
        assert out["odd"] == []  # 400 km on 100 litres: as it should be
        await go({**pump, "filledOn": day(-8), "litres": "20", "reading": "10300"}, 400)  # the meter does not run back
        await go({**pump, "filledOn": day(-11), "litres": "20", "reading": "10500"}, 400)
        # a coupon is good for one fill
        cup = {"how": "COUPON", "couponNo": "c-77", "amount": "9000", "filledOn": day(-4)}
        out = await go({**cup, "litres": "100", "reading": "10600"})
        assert out["state"] == "ODD" and "100% more fuel" in out["odd"][0]
        assert "already" in (await go({**cup, "litres": "10", "reading": "10650"}, 409))["detail"]
        bad = out["fillNo"]
        # out of the store: at its cost, charged to the vehicle, and only today
        await go({"how": "STORE", "store": "CEN", "filledOn": day(-1), "litres": "60", "reading": "10840"}, 400)
        out = await go({"how": "STORE", "store": "CEN", "filledOn": day(), "litres": "60", "reading": "10840"})
        assert out["odd"] == [] and await api.free("DIESEL") == 440
        x = (await rows(InvFuelFill, InvFuelFill.fill_no == out["fillNo"]))[0]
        assert (x.amount, x.per_litre) == (d("5760.00"), d("4.00"))
        await adds_up()
        # typed wrong: taken back at the cost it left at, and entered again
        await api.post(f"/fuel/{bad}/undo", OFFICER, {"reason": "Typed twice over"}, 400)
        await api.post(f"/fuel/{out['fillNo']}/undo", OFFICER, {"reason": "Wrong litres typed"})
        assert await api.free("DIESEL") == 500 and d((await api.get("/items/DIESEL"))["value"]) == d("48000.00")
        await adds_up()
        # looked into by somebody else than the one who recorded it
        q = await api.get("/fuel", OFFICER, view="odd")
        assert q["total"] == 1 and q["items"][0]["fillNo"] == bad
        await api.post(f"/fuel/{bad}/look", KEEPER, {"outcome": "REPAIR", "note": "Tank leaks"}, 403)
        await api.post(f"/fuel/{bad}/look", OFFICER, {"outcome": "REPAIR", "note": "Fuel pipe leaks, sent to the workshop"})
        await api.post(f"/fuel/{bad}/look", OFFICER, {"outcome": "REPAIR", "note": "Asked a second time"}, 409)
        out = await go({**pump, "filledOn": day(), "litres": "160", "reading": "11240"})
        assert any("tank holds" in t for t in out["odd"])
        v = await api.get(f"/vehicles/{reg}", KEEPER)
        assert v["fills"][0]["amount"] is None and (await api.get(f"/vehicles/{reg}", OFFICER))["fills"][0]["amount"]
        assert (await api.get("/vehicles", OFFICER, search="hanamkonda"))["total"] == 1
        await api.put(f"/vehicles/{reg}", OFFICER, {**car, "meter": "HOURS"}, 400)
        await api.put(f"/vehicles/{reg}", OFFICER, {**car, "isActive": False})
        await go({**pump, "filledOn": day(), "litres": "10", "reading": "11300"}, 400)
    run(steps)


def test_safety_gear(run):  # noqa: F811
    async def steps(api):
        await api.stock(("GLOVES", 20, "1240.00", {"bin": "B2"}), ("BOOTS", 5, "2100.00"), ("VEST", 3, "435.00"))
        who = {"workerNo": "w-101", "name": "P. Lakshmi", "kind": "WATER", "department": "WATER", "mobile": "9000000101", "sizes": "Boots 6", "joinedOn": day(-100)}
        await api.post("/workers", KEEPER, who, 403)
        await api.post("/workers", OFFICER, {**who, "kind": "PILOT"}, 400)
        await api.post("/workers", OFFICER, who)
        await api.post("/workers", OFFICER, who, 409)
        csv = "number,name,department,work,joined,ward\nW-102,K. Ravi,Sanitation,Sanitation worker,2024-01-01,22\nW-103,S. Anil,Nowhere,,2024-01-01,"
        assert "Row 3" in (await api.post("/workers/file", OFFICER, {"csv": csv}, 400))["detail"]
        assert (await api.get("/workers", OFFICER))["total"] == 1  # all or nothing
        await api.post("/workers/file", OFFICER, {"csv": csv.replace("Nowhere", "Water")})
        # a department's officer sees the department's own
        assert {x["workerNo"] for x in (await api.get("/workers", WATER))["items"]} == {"W-101", "W-103"}
        await api.get("/workers/W-102", WATER, 404)
        w = await api.get("/workers/W-101", KEEPER)
        due = {x["item"]: d(x["due"]) for x in w["gear"]}
        assert due["GLOVES"] == 2 and due["BOOTS"] == 1 and (await api.get("/workers", KEEPER, view="due"))["total"] == 2
        give = lambda lines, expect=201, **more: api.post("/workers/W-101/gear", KEEPER, {"store": "CEN", "lines": [{"item": i, "quantity": str(n)} for i, n in lines], **more}, expect)  # noqa: E731
        await give([("BLEACH", 1)], 400)
        await give([("GLOVES", 2), ("BOOTS", 1)], clientKey="one")
        await give([("GLOVES", 2), ("BOOTS", 1)], clientKey="one")  # sent twice by a slow phone: given once
        assert await api.free("GLOVES") == 18
        w = await api.get("/workers/W-101", OFFICER)
        line = next(x for x in w["gear"] if x["item"] == "GLOVES")
        assert d(line["due"]) == 0 and line["nextOn"] > day(115) and len(w["given"]) == 2 and w["given"][0]["value"]
        # before it is due only with a reason, which the register keeps
        assert "due again on" in (await give([("GLOVES", 1)], 400))["detail"]
        await give([("GLOVES", 1)], earlyBecause="Torn on barbed wire")
        early = await api.get("/gear", OFFICER, view="early")
        assert early["total"] == 1 and early["items"][0]["earlyBecause"].startswith("Torn")
        # due again once its months are over
        await change(InvGearIssue, due_again_on=today())
        assert d(next(x for x in (await api.get("/workers/W-101", OFFICER))["gear"] if x["item"] == "GLOVES")["due"]) == 2
        need = {x["item"]: x for x in (await api.get("/gear/needed", OFFICER, days=30))["items"]}
        assert d(need["GLOVES"]["needed"]) == 4 and d(need["GLOVES"]["short"]) == 0 and d(need["HELMET"]["short"]) == 1
        await adds_up()
        await api.put("/workers/W-101", OFFICER, {**who, "leftOn": day(-1)})
        await give([("GLOVES", 1)], 400)
        assert (await api.get("/workers", OFFICER, view="left"))["total"] == 1
        assert "gear" in (await api.get("/activity", OFFICER, search="GER"))["items"][0]["text"]
    run(steps)


def test_tools(run):  # noqa: F811
    async def steps(api):
        await api.stock(("DRILL", 3, "20400.00", {"bin": "T1"}), ("BROOM", 5, "475.00"))
        await api.post("/workers", OFFICER, {"workerNo": "T-1", "name": "M. Kiran", "department": "WATER", "mobile": "9000000201", "joinedOn": day(-10)})
        at = lambda item, **w: api.get("/stock", KEEPER, item=item, **w)  # noqa: E731
        drill, broom = (await at("DRILL"))["items"][0]["id"], (await at("BROOM"))["items"][0]["id"]
        await api.post("/tools", KEEPER, {"stockId": broom, "howMany": 1}, 400)
        await api.post("/tools", KEEPER, {"stockId": drill, "howMany": 4}, 400)
        a, b = (await api.post("/tools", KEEPER, {"stockId": drill, "howMany": 2, "serials": ["SN-9"]}))["tools"]
        x = await api.get("/items/DRILL")
        assert (x["standing"], d(x["numbered"])) == ("OK", 2)  # three are there, though only one is loose
        assert await api.free("DRILL") == 1  # numbered ones are not given out on a request
        no = await api.ask(("DRILL", 2))
        await api.approve(no)
        await api.give(no, (1, 2), expect=409)
        assert (await api.get("/scan", KEEPER, code=a))["kind"] == "TOOL"
        # lent, late, reminded once a week, brought back broken
        loan = await api.post(f"/tools/{a}/lend", KEEPER, {"worker": "T-1", "jobRef": "WRK-9"})
        assert loan["dueOn"] == day(7)
        await api.post(f"/tools/{a}/lend", KEEPER, {"worker": "T-1"}, 409)
        assert "still has 1 tool" in (await api.put("/workers/T-1", OFFICER, {"workerNo": "T-1", "name": "M. Kiran", "department": "WATER", "joinedOn": day(-10), "leftOn": day()}, 400))["detail"]
        await change(InvToolLoan, due_on=today() - datetime.timedelta(days=2))
        assert (await nightly())["tools"] == 1 and (await nightly())["tools"] == 0
        assert (await rows(InvMessage, InvMessage.ref_no == a))[0].recipient == "9000000201"
        late = await api.get("/tools", KEEPER, view="late")
        assert late["total"] == 1 and late["items"][0]["late"] == 2 and late["items"][0]["price"] is None
        await api.post(f"/tools/{a}/return", KEEPER, {"damaged": True}, 422)
        await api.post(f"/tools/{a}/return", KEEPER, {"damaged": True, "note": "Chuck is cracked"})
        await api.post(f"/tools/{a}/repaired", KEEPER, {"reason": "New chuck fitted"})
        # lost: somebody else agrees, the stock is written off and the worker owes the price
        await api.post(f"/tools/{b}/lend", KEEPER, {"worker": "T-1"})
        c = (await api.post(f"/tools/{b}/lost", KEEPER, {"reason": "Stolen from the site"}))["correctionNo"]
        await api.post(f"/corrections/{c}/decide", KEEPER, {"approve": True}, 403)
        await api.post(f"/corrections/{c}/decide", COMMISSIONER, {"approve": False, "note": "Ask at the site again"})
        assert (await api.get(f"/tools/{b}", KEEPER))["state"] == "OUT"
        c = (await api.post(f"/tools/{b}/lost", KEEPER, {"reason": "Not found after asking"}))["correctionNo"]
        await api.post(f"/tools/{b}/return", KEEPER, {}, 409)
        await api.post(f"/corrections/{c}/decide", COMMISSIONER, {"approve": True})
        t = await api.get(f"/tools/{b}", OFFICER)
        assert t["state"] == "GONE" and d(t["owed"]) == 6800 and d((await api.get("/items/DRILL"))["held"]) == 2
        await adds_up()
        ln = t["loanNo"]
        await api.post(f"/loans/{ln}/recovered", OFFICER, {"how": "WAIVED", "reference": "Police report"}, 403)
        # the Commissioner may let it go, and that is all: the money is taken by the stores
        may = (await api.get(f"/tools/{b}", COMMISSIONER))["may"]
        assert may["recovered"] and may["waive"] and not may["receive"] and t["may"]["receive"] and not t["may"]["waive"]
        await api.post(f"/loans/{ln}/recovered", COMMISSIONER, {"how": "PAY", "reference": "Salary of January"}, 403)
        await api.post(f"/loans/{ln}/recovered", COMMISSIONER, {"how": "WAIVED", "reference": "Stolen, police report 41"})
        await api.post(f"/loans/{ln}/recovered", OFFICER, {"how": "PAY", "reference": "Salary of January"}, 409)
        # back among the loose stock: the waiting request gets it
        await api.post(f"/tools/{a}/unnumber", KEEPER, {"reason": "Needed as ordinary stock"})
        await api.give(no, (1, 2))
        assert (await api.get("/tools", KEEPER))["total"] == 0 and (await api.get("/tools", KEEPER, view="gone"))["total"] == 2
        await adds_up()
        await api.get("/tools", CREW, 403)
    run(steps)
