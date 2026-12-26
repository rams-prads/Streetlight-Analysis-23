"""
End to end: what the city owes its staff (FIN-FR-015). Payroll lines keep the functionary and office Payroll gave, a valuation
brings the liability to its figure through an approved voucher, and a claim is approved by a second person against what is set
aside, paid by a payment order, and confirmed.
"""
from fin_kit import last_month_end, run


async def scenario(api, k):
    schemes = {s["code"]: s for s in (await api.get("/staff-liabilities/schemes"))["items"]}
    leave = schemes["LEAVE"]
    assert leave["held"] == 1260000 and leave["promised"] == 386400 and leave["free"] == 873600, leave
    for path in ("schemes", "valuations", "claims"):
        await api.get(f"/staff-liabilities/{path}", "engineering", expect=403)
        assert not (await api.get(f"/staff-liabilities/{path}", "officer", expect=(200, 403), tenant="NOWHERE") or {}).get("items")
        assert (await api.get(f"/staff-liabilities/{path}", search="zzzz-none"))["total"] == 0
    twin = {"code": "LEAVE2", "name": "Leave again", "liabilityHeadId": k.heads["3601002"], "expenseHeadId": k.heads["2103001"]}
    await api.post("/staff-liabilities/schemes", "accountant", twin, expect=403)
    await api.post("/staff-liabilities/schemes", "officer", twin, expect=409)  # that account holds another scheme

    # ---- payroll with functionary and office
    def run_file(functionary="ZCO", office="ZONE-1"):
        return ("type,function,account,amount,employeeNo,name,bankAccount,ifsc,functionary,office\n"
                f"EARNING,GAD,2101001,6000,,,,,{functionary},{office}\nEARNING,GAD,2101001,4000,,,,,,\nEMPLOYER,GAD,2103001,1000,,,,,,\n"
                f"DEDUCTION,GAD,PF,2000,,,,,,\nDEDUCTION,GAD,LEAVE,1000,,,,,,\nNET,GAD,,8000,T-{k.mark},Test Employee,123456789012,SBIN0001234,,\n")

    payload = {"month": k.now.strftime("%Y-%m"), "fundId": k.funds["GEN"], "reference": f"HR-{k.mark}", "csv": run_file()}
    await api.post("/payroll/runs", "accountant", {**payload, "csv": run_file("NOBODY")}, expect=400)
    await api.post("/payroll/runs", "accountant", {**payload, "csv": run_file(office="NOWHERE")}, expect=400)
    loaded = await api.post("/payroll/runs", "accountant", payload)
    assert loaded["lines"][0]["functionaryName"] == "Zonal commissioners" and loaded["lines"][0]["officeName"]
    await api.get(f"/payroll/runs/{loaded['id']}/confirmation", expect=409)  # not in the books yet
    at_zone = await k.balance("2101001", "ZONE-1")
    passed = await api.post(f"/payroll/runs/{loaded['id']}/pass", "officer", {})
    entry = await api.get(f"/vouchers/{passed['voucher']['id']}")
    pay = {(x["functionaryName"], x["officeName"]): x["debit"] for x in entry["lines"] if x["accountCode"] == "2101001"}
    assert pay == {("Zonal commissioners", loaded["lines"][0]["officeName"]): 6000, (None, "Head office"): 4000}
    assert await k.balance("2101001", "ZONE-1") == at_zone + 6000
    assert "NOT_PAID" in await api.get(f"/payroll/runs/{loaded['id']}/confirmation")
    leave = next(s for s in (await api.get("/staff-liabilities/schemes"))["items"] if s["code"] == "LEAVE")
    assert leave["held"] == 1261000, "what payroll sets aside goes into the same liability"

    # ---- a valuation moves the books to its figure, up or down
    value = {"schemeId": leave["id"], "fundId": k.funds["GEN"], "functionId": k.functions["GAD"], "asOn": k.now.isoformat(), "amount": 1300000,
             "basis": "PAYROLL", "reference": f"Register {k.mark}"}
    await api.post("/staff-liabilities/valuations", "auditor", value, expect=403)
    await api.post("/staff-liabilities/valuations", "accountant", {**value, "asOn": "2099-01-01"}, expect=400)
    if last_month_end() > k.start:
        await api.post("/staff-liabilities/valuations", "accountant", {**value, "asOn": k.start.isoformat()}, expect=409)  # valued later already
    made = await api.post("/staff-liabilities/valuations", "accountant", value)
    assert made["change"] == 39000 and made["state"] == "waiting"
    await api.post("/staff-liabilities/valuations", "accountant", value, expect=409)  # one is waiting
    spent = await k.balance("2103001")
    await k.approve(made["voucher"]["id"])
    assert await k.balance("3601002") == -1300000 and await k.balance("2103001") == spent + 39000
    down = await api.post("/staff-liabilities/valuations", "accountant", {**value, "amount": 1290000, "reference": f"Register {k.mark} b"})
    await k.approve(down["voucher"]["id"])
    assert await k.balance("3601002") == -1290000 and await k.balance("2103001") == spent + 29000

    # ---- a claim
    claim = {"schemeId": leave["id"], "fundId": k.funds["GEN"], "functionId": k.functions["GAD"], "employeeNo": f"T-{k.mark}", "name": "Test Retiree",
             "reason": "Leave encashed on retirement", "orderRef": f"HR/{k.mark}", "amount": 1000000, "accountNumber": "123456789012", "ifsc": "SBIN0001234"}
    await api.post("/staff-liabilities/claims", "accountant", {**claim, "ifsc": "SBIN1001234"}, expect=400)
    big = await api.post("/staff-liabilities/claims", "accountant", claim)
    await api.post("/staff-liabilities/claims", "accountant", claim, expect=409)
    await api.post(f"/staff-liabilities/claims/{big['id']}/approve", "accountant", {}, expect=403)
    await api.post(f"/staff-liabilities/claims/{big['id']}/approve", "commissioner", {}, expect=409)  # more than is set aside
    refused = await api.post(f"/staff-liabilities/claims/{big['id']}/refuse", "commissioner", {"reason": "Wrong amount entered"})
    assert refused["status"] == "REFUSED"
    before = (await api.get("/dashboard", "commissioner"))["closing"]["staffClaimsToApprove"]
    small = await api.post("/staff-liabilities/claims", "accountant", {**claim, "amount": 250000.5})
    assert (await api.get("/dashboard", "commissioner"))["closing"]["staffClaimsToApprove"] == before + 1
    assert (await api.get(f"/staff-liabilities/claims/{small['id']}", "commissioner"))["claimNo"] == small["claimNo"]
    await api.get("/staff-liabilities/claims/nothing", "commissioner", expect=404)
    seen = (await api.get("/staff-liabilities/claims", "auditor", search=small["claimNo"]))["items"][0]["account"]
    assert small["account"] == "123456789012" and seen.endswith("9012") and "12345678" not in seen, "masked for those who do not pay"
    done = await api.post(f"/staff-liabilities/claims/{small['id']}/approve", "commissioner", {})
    assert done["stage"] == "APPROVED"
    await api.post(f"/vouchers/{made['voucher']['id']}/reverse", "accountant", {"reversalDate": k.now.isoformat(), "reason": "Test only"})
    waiting = (await api.get("/payables", "accountant", kind="STAFFDUE", search="Test Retiree"))["items"]
    assert len(waiting) == 1 and waiting[0]["amount"] == 250000.5
    order = await api.post("/payments", "accountant", {"bankAccountId": k.banks["4502101"], "mode": "E_PAYMENT", "narration": "Leave encashed",
                                                       "items": [{"kind": "STAFFDUE", "refId": waiting[0]["refId"]}]})
    await api.post("/payments", "accountant", {"bankAccountId": k.banks["4502101"], "mode": "E_PAYMENT", "narration": "Leave encashed",
                                               "items": [{"kind": "STAFFDUE", "refId": waiting[0]["refId"]}]}, expect=(400, 409))
    await api.post(f"/payments/{order['id']}/approve", "commissioner", {})
    await api.post(f"/payments/{order['id']}/result", "accountant",
                   {"itemIds": [order["items"][0]["id"]], "paid": True, "paidOn": k.now.isoformat(), "utr": f"UTR{k.mark}"})
    assert await k.balance("3601002") == -1290000 + 250000.5
    paid = (await api.get("/staff-liabilities/claims", search="Test Retiree", status="APPROVED"))["items"][0]
    assert paid["stage"] == "PAID" and paid["payment"]["utr"] == f"UTR{k.mark}"


def test_staff_liabilities_end_to_end():
    run(scenario)
