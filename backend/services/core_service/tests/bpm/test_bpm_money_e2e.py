"""Fees, receipts, refunds and labour cess of building permits, all the way into the city's books and out to the welfare board (SRS BPM-FR-009, I-10)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, BLOCK, CASHIER, CITIZEN, COMMISSIONER, F, HALL, PLANNER, ACCOUNTS, act, applied, books_agree, d, key, pay_out, rows, today
from app.db.bpm_work_models import BpmCessRemit, BpmLedger


def lines(a):
    return {x["code"]: d(x["amount"]) for x in a["feeLines"]}


def test_from_the_counter_to_the_books(run):
    async def steps(api):
        a = await applied(api, {**HALL, "nearWaterBody": False}, user=PLANNER, pay=False)
        no, fees = a["appNo"], lines(a)
        assert fees["PERMIT"] == 180000 and fees["DEVELOPMENT"] == 135000 and fees["BETTERMENT"] == 90000 and fees["IMPACT"] == 225000 and fees["LABOUR_CESS"] == 900000 and sum(fees.values()) == d(a["fee"])
        due = await api.get("/money/due", CASHIER, base=B, search=no)
        assert due["total"] == 1 and d(due["items"][0]["due"]) == d(a["fee"])
        body = {"refNo": no, "amount": str(a["fee"]), "mode": "CASH", "idempotencyKey": key()}
        await api.post("/money/payments", CITIZEN, body, 403, base=B)
        await api.post("/money/payments", CASHIER, {**body, "amount": "10"}, 400, base=B)                   # paid in full or not at all
        await api.post("/money/payments", CASHIER, {**body, "mode": "UPI"}, 400, base=B)                    # which payment?
        first = await api.post("/money/payments", CASHIER, body, 201, base=B)
        again = await api.post("/money/payments", CASHIER, body, 201, base=B)                               # pressed twice
        assert first["receiptNo"] == again["receiptNo"] and sum(d(p["amount"]) for p in first["parts"]) == d(a["fee"])
        assert sum(x.amount for x in await rows(BpmLedger, BpmLedger.ref_no == no)) == 0
        got = await api.get(f"/applications/{no}", PLANNER, base=B)
        assert got["status"] == "SCRUTINY" and got["money"]["receipts"][0]["receiptNo"] == first["receiptNo"]
        await api.get(f"/money/receipts/{first['receiptNo']}", CITIZEN, 404, base=B)                        # somebody else's
        mine = await applied(api, BLOCK, projectName="Paid from home")
        assert (await api.get(f"/money/receipts/{mine['receiptNo']}", CITIZEN, base=B))["channel"] == "PORTAL"

        # the cashier's day: counted by one, checked by another
        await api.post("/money/day-closes", CASHIER, {"closeDate": str(today()), "declaredCash": "1"}, 400, base=B)
        day = await api.post("/money/day-closes", CASHIER, {"closeDate": str(today()), "declaredCash": str(a["fee"])}, 201, base=B)
        late = await applied(api, BLOCK, user=PLANNER, pay=False, projectName="Too late today")
        await api.post("/money/payments", CASHIER, {"refNo": late["appNo"], "amount": str(late["fee"]), "mode": "CASH", "idempotencyKey": key()}, 409, base=B)
        await api.post(f"/money/day-closes/{day['id']}/check", CASHIER, {"receivedCash": str(a["fee"])}, 403, base=B)
        assert (await api.post(f"/money/day-closes/{day['id']}/check", PLANNER, {"receivedCash": str(a["fee"])}, base=B))["status"] == "VERIFIED"
        await books_agree(api)

        # refused: what paid for work that will not happen goes back, and someone else approves it
        await act(api, no, "REJECT", remark="The sale deed belongs to another plot")
        ask = (await api.get("/money/refunds", COMMISSIONER, base=B, search=no))["items"][0]
        assert d(ask["amount"]) == sum(v for k, v in fees.items() if k not in ("PERMIT", "SCRUTINY")) and ask["canDecide"]
        await api.post(f"/money/refunds/{ask['refundNo']}/decide", PLANNER, {"approve": True, "note": "Agreed"}, 403, base=B)
        await api.post(f"/money/refunds/{ask['refundNo']}/decide", COMMISSIONER, {"approve": True, "note": "Agreed"}, 409, base=B)  # there is still time to appeal
        assert (await api.get(f"/applications/{no}", PLANNER, base=B))["can"]["accept"]
        assert (await api.post(f"/applications/{no}/accept", PLANNER, {}, base=B))["can"]["appeal"] is False    # the owner said so at the counter
        done = await api.post(f"/money/refunds/{ask['refundNo']}/decide", COMMISSIONER, {"approve": True, "note": "Agreed"}, base=B)
        assert done["state"] == "APPROVED"
        await api.post(f"/money/refunds/{ask['refundNo']}/decide", COMMISSIONER, {"approve": True, "note": "Agreed"}, 409, base=B)
        await books_agree(api)
        parts = await rows(BpmLedger, BpmLedger.ref_no == no, BpmLedger.txn_type == "REFUND")
        assert sum(p.amount for p in parts) == d(ask["amount"])
        await pay_out(api, "REFUND", parts[0].id, payeeName="K. Venkateshwarlu", accountNumber="123456789012", ifsc="SBIN0000001")
    run(steps)


def test_labour_cess_reaches_the_welfare_board(run):
    async def steps(api):
        a = await applied(api, BLOCK, projectName="Pays cess")
        before = await api.get("/cess", PLANNER, base=B)
        assert d(before["waiting"]["amount"]) >= lines(a)["LABOUR_CESS"] == 900000 and before["waiting"]["sendBy"]
        await api.get("/cess", CITIZEN, 403, base=B)
        sent = await api.post("/cess", PLANNER, {"upto": str(today())}, 201, base=B)
        assert d(sent["amount"]) == d(before["waiting"]["amount"])
        await api.post("/cess", PLANNER, {"upto": str(today())}, 409, base=B)                               # nothing is sent twice
        assert d((await api.get("/cess", PLANNER, base=B))["waiting"]["amount"]) == 0
        await books_agree(api)
        remit = (await rows(BpmCessRemit, BpmCessRemit.remit_no == sent["remitNo"]))[0]
        await pay_out(api, "LABCESS", remit.id)
        row = next(r for r in (await api.get("/cess", PLANNER, base=B))["items"] if r["remitNo"] == sent["remitNo"])
        assert row["state"] == "PAID" and row["utr"]
        await books_agree(api)
        # refused afterwards: the cess is no longer the city's to give back
        await act(api, a["appNo"], "REJECT", remark="Built on a drain")
        r = (await api.get("/money/refunds", COMMISSIONER, base=B, search=a["appNo"]))["items"][0]
        assert "Labour welfare cess" not in [p["en"] for p in r["parts"]]
    run(steps)
