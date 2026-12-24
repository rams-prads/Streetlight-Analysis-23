"""Fees from the counter to the books: cash and a cheque that comes back, one person asks and another approves, the day's close, and Finance to the paisa."""
from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, books_agree, d, key, today


def test_the_money(run):
    async def steps(api):
        found = (await api.get("/find", PLANNER, search="GWMC-P-"))["items"]
        nos = [(await api.open("CERTIFICATE", number=found[i]["number"], purpose="SALE"))["caseNo"] for i in range(4)]
        assert {x["refNo"] for x in (await api.get("/counter", CASHIER))["items"]} >= set(nos)
        due = await api.get(f"/due/{nos[0]}", CASHIER)
        assert due["payable"] and sum(d(p["amount"]) for p in due["parts"]) == d(due["due"]) == 500 and due["parts"][0]["text"] and due["parts"][0]["textTe"]

        # only the whole amount, and the same click twice is one payment
        await api.pay(nos[0], amount=200, expect=400)
        await api.pay(nos[0], user=INSPECTOR, amount=500, expect=403)
        body = {"refNo": nos[0], "amount": "500", "mode": "CASH", "idempotencyKey": key()}
        first, again = await api.post("/payments", CASHIER, body), await api.post("/payments", CASHIER, body)
        assert first["receiptNo"] == again["receiptNo"]
        await api.pay(nos[0], amount=500, expect=(400, 409))
        paper = await api.get(f"/receipts/{first['receiptNo']}", CASHIER)
        assert sum(d(p["amount"]) for p in paper["parts"]) == 500

        # a cheque that the bank sends back is owed again with its charge, and the certificate waits
        cheque = await api.pay(nos[1], mode="CHEQUE", reference="004512", bank="SBI", instrumentDate=today().isoformat())
        assert (await api.case(nos[1]))["waitsFor"] != "PERSON"
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        assert await api.due(nos[1]) > 500 and (await api.case(nos[1]))["waitsFor"] == "PERSON"
        await api.act(nos[1], "ISSUE", PLANNER, expect=(400, 409))
        await api.pay_online(nos[1])

        # a wrong receipt: asked for by one person, approved by another
        wrong = await api.pay(nos[2])
        asked = await api.post("/adjustments", CASHIER, {"kind": "CANCEL", "receiptNo": wrong["receiptNo"], "reason": "Taken for the wrong person"})
        await api.post(f"/adjustments/{asked['adjustmentNo']}/decide", CASHIER, {"approve": True}, 403)
        await api.post(f"/adjustments/{asked['adjustmentNo']}/decide", COMMISSIONER, {"approve": True})
        assert await api.due(nos[2]) == 500 and (await api.get(f"/receipts/{wrong['receiptNo']}", CASHIER))["status"] == "CANCELLED"
        off = await api.post("/adjustments", CASHIER, {"kind": "WRITE_OFF", "refNo": nos[3], "amount": "500", "reason": "The Council let this one off"})
        await api.post(f"/adjustments/{off['adjustmentNo']}/decide", COMMISSIONER, {"approve": True})
        assert await api.due(nos[3]) == 0 and (await api.case(nos[3]))["waitsFor"] != "PERSON"

        # an application given up owes nothing
        gone = (await api.open("CERTIFICATE", number=found[4]["number"], purpose="SALE"))["caseNo"]
        await api.act(gone, "WITHDRAW", CITIZEN, reason="I no longer need it")
        assert await api.due(gone) == 0

        # the day: the cash that should be in hand, and somebody else counts it
        mine = (await api.get("/day-closes/mine", CASHIER))[0]
        assert (d(mine["cash"]), d(mine["other"])) == (500, 500)
        close = await api.post("/day-closes", CASHIER, {"closeDate": today().isoformat(), "declaredCash": "490"})
        await api.post(f"/day-closes/{close['id']}/check", PLANNER, {"receivedCash": "490"}, 400)  # ten rupees short, and no reason given
        checked = await api.post(f"/day-closes/{close['id']}/check", PLANNER, {"receivedCash": "490", "remark": "Ten rupees to be made good"})
        assert d(checked["variance"]) == -10
        await books_agree(api)
    run(steps)
