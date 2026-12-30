"""Transfers between stores, shortages on the way, and corrections somebody else has to approve (SRS INV-FR-009, 013, 014)."""
from inv_kit import COMMISSIONER, CREW, KEEPER, OFFICER, WATER, adds_up, change, d, day, nightly, run, today  # noqa: F401, I001  (first: it chooses the test database)
import datetime

from app.db.inv_models import InvTransfer


def test_sent_short_and_settled(run):  # noqa: F811
    async def steps(api):
        await api.stock(("CHLORTAB", 200, "9600.00", {"expiresOn": day(100), "lotNo": "L1", "bin": "D1"}), ("BROOM", 50, "4750.00"))
        body = {"fromStore": "CEN", "toStore": "WGL", "reason": "Zone store is low", "carriedBy": "K. Yadagiri", "vehicleNo": "ts03ab1234", "lines": [{"item": "CHLORTAB", "quantity": "80"}, {"item": "BROOM", "quantity": "20"}]}
        assert "only 200" in (await api.post("/transfers", OFFICER, {**body, "lines": [{"item": "CHLORTAB", "quantity": "201"}]}, 409))["detail"]
        await api.post("/transfers", OFFICER, {**body, "toStore": "CEN"}, 400)
        no = (await api.post("/transfers", OFFICER, body))["transferNo"]
        item = await api.get("/items/CHLORTAB")
        assert (d(item["held"]), d(item["onTheWay"]), d(item["free"]), d(item["value"])) == (200, 80, 120, d("9600.00"))
        await adds_up()
        t = await api.get(f"/transfers/{no}", OFFICER)
        assert not t["may"]["receive"] and "someone else" in (await api.post(f"/transfers/{no}/arrived", OFFICER, {"lines": [{"lineId": t["lines"][0]["id"], "quantity": "1"}]}, 403))["detail"]
        by = {x["item"]: x["id"] for x in t["lines"]}
        await api.post(f"/transfers/{no}/arrived", KEEPER, {"lines": [{"lineId": by["CHLORTAB"], "quantity": "81"}]}, 400)
        out = await api.post(f"/transfers/{no}/arrived", KEEPER, {"lines": [{"lineId": by["CHLORTAB"], "quantity": "74", "bin": "D1", "note": "One bag torn"}, {"lineId": by["BROOM"], "quantity": "20"}]})
        assert out["state"] == "SHORT" and await api.free("CHLORTAB", "WGL") == 74
        # the shortage: asked by the storekeeper, decided by somebody else
        await api.post(f"/transfers/{no}/lost", KEEPER, {"lineId": by["CHLORTAB"], "quantity": "7", "reason": "Bag tore on the road"}, 400)
        c = (await api.post(f"/transfers/{no}/lost", KEEPER, {"lineId": by["CHLORTAB"], "quantity": "6", "reason": "Bag tore on the road"}))["correctionNo"]
        await api.post(f"/transfers/{no}/lost", KEEPER, {"lineId": by["CHLORTAB"], "quantity": "1", "reason": "Asked twice over"}, 400)
        await api.post(f"/transfers/{no}/arrived", KEEPER, {"lines": [{"lineId": by["CHLORTAB"], "quantity": "1"}]}, 400)
        await api.post(f"/corrections/{c}/decide", KEEPER, {"approve": True}, 403)
        await api.post(f"/corrections/{c}/decide", OFFICER, {"approve": True})
        item = await api.get("/items/CHLORTAB")
        assert (d(item["held"]), d(item["value"]), d(item["onTheWay"])) == (194, d("9312.00"), 0)
        assert (await api.get(f"/transfers/{no}", KEEPER))["state"] == "RECEIVED"
        await adds_up()
        # called back before it arrived
        no = (await api.post("/transfers", OFFICER, {**body, "lines": [{"item": "CHLORTAB", "quantity": "10"}]}))["transferNo"]
        await change(InvTransfer, InvTransfer.transfer_no == no, due_on=today() - datetime.timedelta(days=1))
        assert (await api.get("/transfers", OFFICER, view="late"))["total"] == 1 and (await nightly())["lateTransfers"] == 1 and (await nightly())["lateTransfers"] == 0
        await api.post(f"/transfers/{no}/cancel", OFFICER, {"reason": "Vehicle broke down"})
        assert await api.free("CHLORTAB", "CEN") == 120
        await adds_up()
    run(steps)


def test_writing_off(run):  # noqa: F811
    async def steps(api):
        await api.stock(("LED70", 10, "31500.00", {"bin": "B1"}))
        no = await api.ask(("LED70", 9), user=CREW)
        await api.approve(no)
        lot = (await api.get("/stock", KEEPER, item="LED70"))["items"][0]
        body = {"stockId": lot["id"], "kind": "DAMAGED", "quantity": "2", "reason": "Glass broken in the fall"}
        assert "not past" in (await api.post("/corrections", KEEPER, {**body, "kind": "EXPIRED"}, 400))["detail"]
        c = (await api.post("/corrections", KEEPER, {**body, "papers": [await api.photo(KEEPER)]}))["correctionNo"]
        # set apart at once: the request has less than it was promised
        assert (await api.get(f"/requests/{no}", OFFICER))["state"] == "PART"
        row = (await api.get("/corrections", OFFICER, state="ASKED"))["items"][0]
        assert row["needs"] == "COMMISSIONER" and not row["mayDecide"] and row["papers"]
        await api.post(f"/corrections/{c}/decide", OFFICER, {"approve": True}, 403)
        apart = (await api.get("/stock", KEEPER, item="LED70", state="APART"))["items"][0]
        assert "waits for a decision" in (await api.post(f"/stock/{apart['id']}/unlock", OFFICER, {"quantity": "2", "reason": "Looks fine to me"}, 400))["detail"]
        # refused: it goes back, and the request is whole again
        await api.post(f"/corrections/{c}/decide", COMMISSIONER, {"approve": False, "note": "Only the cover is broken"})
        assert (await api.get(f"/requests/{no}", OFFICER))["state"] == "READY"
        lot = (await api.get("/stock", KEEPER, item="LED70", state="GOOD"))["items"][0]
        c = (await api.post("/corrections", KEEPER, {**body, "stockId": lot["id"], "quantity": "1"}))["correctionNo"]
        await api.post(f"/corrections/{c}/decide", OFFICER, {"approve": True})  # 3,150: within the officer's limit
        item = await api.get("/items/LED70")
        assert (d(item["held"]), d(item["value"])) == (9, d("28350.00"))
        assert (await api.get(f"/requests/{no}", OFFICER))["state"] == "READY"
        await adds_up()
        assert WATER
    run(steps)
