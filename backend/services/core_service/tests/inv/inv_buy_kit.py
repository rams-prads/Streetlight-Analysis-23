"""Steps the buying tests share: suppliers, a purchase taken to its order, goods counted and inspected, and the supplier's bill in Finance."""
from inv_kit import *  # noqa: F403
from inv_kit import ACCOUNTANT, ACCOUNTS, COMMISSIONER, F, KEEPER, OFFICER, day, key

MEMBERS = [{"name": "S. Padma", "post": "Stores officer"}, {"name": "K. Rao", "post": "Engineer"}, {"name": "V. Devi", "post": "Accounts officer"}]


class Buy:
    def __init__(self, api):
        self.api = api

    async def vendors(self):
        """The suppliers Finance has verified, by name."""
        rows = [v for v in (await self.api.get("/suppliers", limit=100))["items"] if v["verified"]]
        assert len(rows) >= 3, rows
        return rows

    async def start(self, *lines, expect=201, **more):
        body = {"title": "Pipes for the zone", "reason": "Stock is running out", "store": "CEN", "neededBy": day(30), "lines": [{"item": i, "quantity": str(n)} for i, n in lines], **more}
        return (await self.api.post("/purchases", OFFICER, body, expect)).get("purchaseNo")

    async def see(self, no, user=OFFICER):
        return await self.api.get(f"/purchases/{no}", user)

    async def offer(self, no, vendor, *rates, gst=0, expect=201, **more):
        who = {"vendorId": vendor["id"]} if isinstance(vendor, dict) else {"vendorName": vendor}
        body = {**who, "quotedOn": day(), "deliveryDays": 10, "lines": [{"lineNo": n, "rate": str(r), "gstPercent": gst} for n, r in enumerate(rates, 1)], **more}
        return (await self.api.post(f"/purchases/{no}/quotes", OFFICER, body, expect)).get("id")

    async def choose(self, no, quote, expect=200, **more):
        return await self.api.post(f"/purchases/{no}/choose", OFFICER, {"quoteId": quote, **more}, expect)

    async def send(self, no, expect=200):
        return await self.api.post(f"/purchases/{no}/send", OFFICER, expect=expect)

    async def decide(self, no, user=COMMISSIONER, expect=200, approve=True, **more):
        return await self.api.post(f"/purchases/{no}/decide", user, {"approve": approve, **more}, expect)

    async def order(self, no, expect=201, **more):
        return (await self.api.post(f"/purchases/{no}/order", OFFICER, more, expect)).get("orderNo")

    async def ordered(self, vendor, *lines, gst=0, **more):
        """(item, quantity, rate) bought directly from one supplier, up to the order."""
        no = await self.start(*[(i, n) for i, n, _ in lines])
        await self.choose(no, await self.offer(no, vendor, *[r for _, _, r in lines], gst=gst))
        await self.send(no)
        await self.decide(no)
        return await self.order(no, **more)

    async def came(self, order, *lines, user=KEEPER, expect=201, challan=None, on=None):
        """(line, counted, more)"""
        rows = [{"lineNo": n, "challanQty": str(q), "counted": str(q), **(more[0] if more else {})} for n, q, *more in lines]
        return (await self.api.post(f"/orders/{order}/receipts", user, {"challanNo": challan or key()[:8], "challanOn": on or day(), "cameOn": on or day(), "lines": rows}, expect)).get("receiptNo")

    async def accept(self, receipt, *accepted, user=OFFICER, expect=200, reason="Cracked", **more):
        """All of it, unless quantities are given line by line."""
        rows = (await self.api.get(f"/receipts/{receipt}", OFFICER))["lines"]
        take = accepted or [float(x["counted"]) - float(x["extra"]) for x in rows]
        extra = more.pop("line", {})
        return await self.api.post(f"/receipts/{receipt}/inspect", user, {"lines": [{"lineId": x["id"], "accepted": str(n), "reason": reason, **extra} for x, n in zip(rows, take)], **more}, expect)

    # ---- the supplier's bill in Finance ----
    async def fin(self, method, path, user, body=None, expect=(200, 201), **params):
        return await self.api.call(method, path, user, body, expect, F, **params)

    async def bill_for(self, order, amount, receipts, **more):
        """The bill as the accountant types it: against the order, naming the goods received."""
        from app.db.fin_models import FinCommitment
        from inv_kit import rows
        c = (await rows(FinCommitment, FinCommitment.number == (await self.api.get(f"/orders/{order}"))["commitmentNo"]))[0]
        return {"billType": "SUPPLY", "vendorId": c.vendor_id, "commitmentId": c.id, "fundId": c.fund_id, "gstAmount": 0, "lines": [{"accountHeadId": c.account_head_id, "functionId": c.function_id, "amount": str(amount)}],
                "invoiceNo": key()[:10], "invoiceDate": day(), "receivedDate": day(), "narration": "Pipes supplied to the store", "grnRef": ", ".join(receipts), **more}

    async def pass_bill(self, bill):
        saved = await self.fin("POST", "/bills", ACCOUNTANT, {**bill, "submit": True})
        return await self.fin("POST", f"/bills/{saved['id']}/pass", ACCOUNTS, {"confirmed": saved["checklist"]})
