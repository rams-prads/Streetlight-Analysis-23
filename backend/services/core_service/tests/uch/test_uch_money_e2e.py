"""
End-to-end tests of collecting, correcting and recovering user charges (SRS UCH-FR-008, 011, 013, 014 and 020), one test per process, against a fresh database.

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_money_e2e.py -q
"""
import datetime

from uch_kit import (ACCOUNTS, CASHIER, CITIZEN, COMMISSIONER, F, G, NODAL, OFFICER, SWEEPER, add_months, books_agree, change, d, key, month_start, rows, run, today)  # noqa: F401


async def billed(api, name, months_ago=0, **more):
    no = await api.shop(name, months_ago=months_ago, **more)
    for back in range(months_ago, -1, -1):
        await api.post("/bills/run", OFFICER, {"period": add_months(month_start(today()), -back).isoformat()})
    return no


async def overdue(no, days):
    from app.db.uch_models import UchBill, UchUser
    u = (await rows(UchUser, UchUser.user_no == no))[0]
    await change(UchBill, UchBill.user_id == u.id, due_date=today() - datetime.timedelta(days=days))


def test_paying_in_every_way(run):  # UCH-FR-008, UCH-FR-020
    async def steps(api):
        await api.post("/users/refresh", OFFICER)
        no = await billed(api, "Balaji Kirana", ward=14)
        assert await api.due("USER", no) == 250
        assert no in [x["refNo"] for x in (await api.get("/counter", CASHIER, search="Balaji Kir"))["items"]]
        # the same press sent twice gives one receipt
        body = {"refType": "USER", "refNo": no, "amount": "100.00", "mode": "CASH", "idempotencyKey": key()}
        a, b = await api.post("/payments", CASHIER, body), await api.post("/payments", CASHIER, body)
        assert a["receiptNo"] == b["receiptNo"] and await api.due("USER", no) == 150
        # at the door: cash, UPI with its reference, and no cheques
        await api.pay("USER", no, 50, SWEEPER, "CHEQUE", expect=400)
        await api.pay("USER", no, 50, SWEEPER, "UPI", expect=400)
        await api.pay("USER", no, 50, SWEEPER, "UPI", reference="UPI-77")
        await api.pay("USER", no, 50, SWEEPER, "UPI", reference="UPI-77", expect=409)
        other = await billed(api, "Other ward stores", ward=22)
        await api.pay("USER", other, 50, SWEEPER, expect=403)
        # more than is owed is kept for the next bill
        await api.pay("USER", no, 180)
        assert d((await api.get(f"/due/USER/{no}", CASHIER))["advance"]) == 80
        # a citizen pays for anyone, sees only a masked name, and one order gives one receipt
        seen = await api.get(f"/due/USER/{other}", CITIZEN)
        assert "•" in seen["name"] and d(seen["due"]) == 250
        order = await api.post("/payments/online", CITIZEN, {"refType": "USER", "refNo": other, "amount": "250"})
        one = await api.post(f"/payments/online/{order['orderId']}/pay", CITIZEN, {"success": True})
        two = await api.post(f"/payments/online/{order['orderId']}/pay", CITIZEN, {"success": True})
        assert one["receiptNo"] == two["receiptNo"] and await api.due("USER", other) == 0
        r = await api.get(f"/receipts/{a['receiptNo']}", CASHIER)
        assert (await api.get("/public/verify", CITIZEN, no=r["receiptNo"], code=r["verificationCode"]))["genuine"]
        assert not (await api.get("/public/verify", CITIZEN, no=r["receiptNo"], code="WRONG"))["genuine"]

        # a cheque that comes back: owed again, with the charge
        no = await billed(api, "Cheque Stores")
        c = await api.pay("USER", no, 250, mode="CHEQUE", reference="000123", bank="Sample Bank", instrumentDate=today().isoformat())
        await api.post(f"/receipts/{c['receiptNo']}/returned", CASHIER, {"reason": "Funds insufficient"})
        assert await api.due("USER", no) == 450
        await api.post(f"/receipts/{c['receiptNo']}/returned", CASHIER, {"reason": "Funds insufficient"}, expect=400)

        # the day is closed by the collector and checked by somebody else
        mine = await api.get("/day-closes/mine", SWEEPER)
        assert mine[0]["receipts"] == 1 and d(mine[0]["other"]) == 50
        await api.post("/day-closes", SWEEPER, {"closeDate": today().isoformat(), "declaredCash": "0"})
        cash = (await api.get("/day-closes/mine", CASHIER))[0]
        x = await api.post("/day-closes", CASHIER, {"closeDate": today().isoformat(), "declaredCash": str(cash["cash"])})
        await api.post(f"/day-closes/{x['id']}/check", CASHIER, {"receivedCash": str(cash["cash"])}, expect=400)
        await api.post(f"/day-closes/{x['id']}/check", OFFICER, {"receivedCash": str(d(cash["cash"]) - 10)}, expect=400)  # short, and no word why
        await api.post(f"/day-closes/{x['id']}/check", OFFICER, {"receivedCash": str(cash["cash"])})
        # Finance banks it and the books agree
        await books_agree(api)
        waiting = (await api.get("/fin/banking/closes", CASHIER, module="UCH", limit=100, base=F))["items"]
        ready = next(c for c in waiting if c["id"] == x["id"])
        bank = next(b["id"] for b in (await api.get("/fin/bank-accounts", CASHIER, limit=100, base=F))["items"] if b["accountCode"] == "4502101")
        slip = await api.post("/fin/banking/deposits", CASHIER, {"module": "UCH", "closeIds": [x["id"]], "bankAccountId": bank, "depositDate": today().isoformat(), "challanNo": "CH-UCH-1", "depositedCash": ready["cash"], "depositedCheques": ready["cheques"]}, base=F)
        done = await api.post(f"/fin/banking/deposits/UCH/{slip['id']}/confirm", ACCOUNTS, {"creditDate": today().isoformat(), "creditedAmount": slip["total"]}, base=F)
        assert done["status"] == "CONFIRMED" and done["voucherNo"]
        assert next(r for r in (await api.get("/receipts", CASHIER, search=a["receiptNo"]))["items"])["moneyRealisedOn"] == today().isoformat()
        await books_agree(api)
    run(steps)


def test_reminders_notices_and_a_case(run):  # UCH-FR-011, UCH-FR-020
    async def steps(api):
        no = await billed(api, "Never Pays Stores", months_ago=1)
        assert no not in [x["userNo"] for x in (await api.get("/overdue", OFFICER, search=no))["items"]]
        for days, step in ((8, "REMINDER"), (31, "NOTICE"), (61, "FINAL")):
            await overdue(no, days)
            row = (await api.get("/overdue", OFFICER, search=no))["items"][0]
            assert row["ready"] and row["nextStep"] == step, row
            await api.post("/cases", OFFICER, {"refType": "USER", "refNo": no, "grounds": "Has not paid for months"}, expect=400)  # too early
            assert (await api.post("/notices", OFFICER, {"userNos": [no]}))["sent"] == 1
            await api.post("/notices", OFFICER, {"userNos": [no]}, expect=400)  # there is time to answer
            from app.db.uch_models import UchNotice
            await change(UchNotice, UchNotice.step == step, answer_by=today() - datetime.timedelta(days=1))
        sent = await api.get("/notices", OFFICER, search=no)
        assert sent["total"] == 3 and (await api.get(f"/notices/{sent['items'][0]['noticeNo']}", OFFICER))["name"] == "Never Pays Stores"
        assert (await api.get("/overdue", OFFICER, group="CASE"))["total"] == 1
        case = (await api.post("/cases", OFFICER, {"refType": "USER", "refNo": no, "grounds": "Has not paid for months"}))["caseNo"]
        await api.post(f"/cases/{case}/step", OFFICER, {"courtRef": "OS 12/2026", "nextDate": (today() + datetime.timedelta(days=20)).isoformat(), "note": "Filed in the small causes court"})
        await api.post(f"/cases/{case}/close", OFFICER, {"outcome": "RECOVERED", "note": "Paid in court"}, expect=400)  # nothing was paid
        before = await api.due("USER", no)
        await api.post(f"/cases/{case}/close", OFFICER, {"outcome": "REDUCED", "allowed": "100", "note": "The court took off a part"})
        assert await api.due("USER", no) == before - 100
        c = await api.get(f"/cases/{case}", OFFICER)
        assert c["state"] == "CLOSED" and d(c["allowed"]) == 100 and len(c["history"]) == 3
        await books_agree(api)
    run(steps)


def test_a_dispute_through_the_grievance_desk(run):  # UCH-FR-013
    async def steps(api):
        no = await billed(api, "Disputed Stores")
        body = {"description": f"The waste charge on {no} is wrong, the shop was shut.", "categoryCode": "CHARGES", "subcategoryCode": "WASTE", "wardId": (await api.wards())[22]}
        t = (await api.post("/tickets", CITIZEN, body, base=G))["ticketNo"]
        ref = (await api.get(f"/tickets/{t}", NODAL, base=G))["handoff"]["ref"]
        x = await api.get(f"/disputes/{ref}", OFFICER)
        assert x["refNo"] == no and x["ticketNos"] == [t] and d(x["amount"]) == 250 and x["channel"] == "DESK"
        # held out of notices meanwhile
        await overdue(no, 40)
        assert (await api.get("/overdue", OFFICER, search=no))["total"] == 0
        await api.post(f"/disputes/{ref}/start", OFFICER)
        await api.post(f"/disputes/{ref}/decide", OFFICER, {"outcome": "REDUCED", "answer": "Shut for ten days, checked"}, expect=400)
        await api.post(f"/disputes/{ref}/decide", OFFICER, {"outcome": "REDUCED", "allowed": "80", "answer": "Shut for ten days, checked with the inspector"})
        assert await api.due("USER", no) == 170
        mine = await api.get(f"/tickets/{t}", CITIZEN, base=G)
        assert mine["status"] == "RESOLVED" and "appeal" in mine["resolutionRemark"].lower()
        case = (await api.post(f"/disputes/{ref}/appeal", OFFICER, {"reason": "Wants all of it taken off"}))["caseNo"]
        await api.post(f"/cases/{case}/close", OFFICER, {"outcome": "RECOVERED", "note": "The decision stands"})
        # at the counter, and not a matter for this office
        two = (await api.post("/disputes", OFFICER, {"workCode": "PAYMENT", "refType": "USER", "refNo": no, "grounds": "Paid last week by UPI"}))["disputeNo"]
        await api.post(f"/disputes/{two}/return", OFFICER, {"reason": "Not ours at all"}, expect=400)
        from app.db.uch_models import UchDispute
        await change(UchDispute, UchDispute.dispute_no == two, due_at=datetime.datetime(2026, 1, 1))
        await api.post("/jobs/daily", OFFICER)
        assert (await api.get(f"/disputes/{two}", OFFICER))["level"] == 1 and (await api.get("/disputes", OFFICER, state="LATE"))["total"] == 1
        await api.post(f"/disputes/{two}/decide", OFFICER, {"outcome": "CORRECT", "answer": "The payment went to another account"})
        await books_agree(api)
    run(steps)


def test_write_off_refund_and_cancelled_receipt(run):  # UCH-FR-014
    async def steps(api):
        no = await billed(api, "Shut Stores")
        ask = {"kind": "WRITE_OFF", "refType": "USER", "refNo": no, "amount": "250", "reason": "The shop shut and nobody can be found"}
        await api.post("/adjustments", CASHIER, {**ask, "amount": "900"}, expect=400)
        a = (await api.post("/adjustments", CASHIER, ask))["adjustmentNo"]
        await api.post("/adjustments", CASHIER, ask, expect=409)
        await api.post(f"/adjustments/{a}/decide", OFFICER, {"approve": True}, expect=403)
        await api.post(f"/adjustments/{a}/decide", COMMISSIONER, {"approve": True})
        assert await api.due("USER", no) == 0
        no = await billed(api, "Paid Twice Stores")
        r = await api.pay("USER", no, 250)
        await api.pay("USER", no, 250)
        a = (await api.post("/adjustments", CASHIER, {"kind": "REFUND", "refType": "USER", "refNo": no, "amount": "150", "reason": "Paid twice by mistake"}))["adjustmentNo"]
        await api.post(f"/adjustments/{a}/decide", COMMISSIONER, {"approve": True})
        assert d((await api.get(f"/due/USER/{no}", CASHIER))["advance"]) == 100
        a = (await api.post("/adjustments", CASHIER, {"kind": "CANCEL", "receiptNo": r["receiptNo"], "reason": "Entered on the wrong account"}))["adjustmentNo"]
        await api.post(f"/adjustments/{a}/decide", COMMISSIONER, {"approve": True})
        assert await api.due("USER", no) == 150 and (await api.get(f"/receipts/{r['receiptNo']}", CASHIER))["status"] == "CANCELLED"
        await books_agree(api)
    run(steps)
