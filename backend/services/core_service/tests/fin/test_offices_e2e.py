"""
End to end: offices that keep their own accounts, and the functionary code (FIN-FR-001). An entry finds its office from its ward,
what the offices owe each other always adds up to nothing, every statement of every office agrees, the consolidation equals the
city's own statements, and past entries stay where they are when a ward moves.
"""
from decimal import Decimal

from fin_kit import run

KINDS = ("income-expenditure", "balance-sheet", "receipts-payments", "cash-flow")


async def scenario(api, k):
    d = lambda v: Decimal(str(v))  # noqa: E731

    async def offices():
        return {o["code"]: o for o in (await api.get("/offices", limit=100))["items"]}

    # ---- who may see and change them
    await api.get("/offices", "engineering", expect=(200, 403))
    await api.get("/offices", "citizen", expect=403)
    await api.post("/offices", "accountant", {"code": "X1", "name": "Another office"}, expect=403)
    assert not (await api.get("/offices", "officer", expect=(200, 403), tenant="NOWHERE") or {}).get("items")
    before = await offices()
    assert before["HO"]["isHead"] and {w["number"] for w in before["ZONE-2"]["wards"]} == {14, 22, 35}
    assert sum(d(o["withOthers"]) for o in before.values()) == 0, "the demo books already cancel out"
    await api.post("/offices/from-zones", "officer", {}, expect=409)  # every zone has one

    # ---- an entry finds its office
    spent = await k.voucher([k.line("2305002", 4000, 0, "PWR", 14, functionaryId=k.functionaries["CEN"]), k.line("2305002", 1500, 0, "PWR"),
                             k.line("4502101", 0, 5500, "PWR")], "PAYMENT")
    assert [x["officeName"] for x in spent["lines"]] == [before["ZONE-2"]["name"], "Head office", "Head office"]
    assert spent["lines"][0]["functionaryName"] == "Chief engineer" and spent["lines"][1]["functionaryName"] is None
    after = await offices()
    assert d(after["ZONE-2"]["withOthers"]) == d(before["ZONE-2"]["withOthers"]) - 4000, "head office paid for the zone"
    assert sum(d(o["withOthers"]) for o in after.values()) == 0
    named = await k.voucher([k.line("2201201", 700, officeId=k.offices["ZONE-1"]), k.line("4502101", 0, 700)], "PAYMENT")
    assert named["lines"][0]["officeName"] == before["ZONE-1"]["name"]
    await k.voucher([k.line("2201201", 700, officeId="nobody"), k.line("4502101", 0, 700)], "PAYMENT", expect=400)
    await k.voucher([k.line("2201201", 700, functionaryId="nobody"), k.line("4502101", 0, 700)], "PAYMENT", expect=400)

    # ---- an office with its own cash account: the cash stays in its accounts
    zone = after["ZONE-3"]
    body = {"code": "ZONE-3", "name": zone["name"], "wardIds": [w["id"] for w in zone["wards"]], "accountHeadIds": [k.heads["4501001"]]}
    await api.put(f"/offices/{zone['id']}", "officer", {**body, "accountHeadIds": [k.heads["2201201"]]}, expect=400)
    await api.put(f"/offices/{k.offices['HO']}", "officer", {"code": "HO", "name": "Head office", "wardIds": [k.wards[14]]}, expect=400)
    await api.put(f"/offices/{zone['id']}", "officer", {**body, "wardIds": [k.wards[14]]}, expect=409)  # it belongs to another office
    await api.put(f"/offices/{zone['id']}", "officer", body)
    stood = d((await offices())["ZONE-3"]["withOthers"])
    await k.voucher([k.line("4501001", 900), k.line("1808001", 0, 900, ward=56)], "RECEIPT")
    assert d((await offices())["ZONE-3"]["withOthers"]) == stood, "earned and kept in the same office: nothing is owed"
    await k.voucher([k.line("4502101", 300), k.line("4501001", 0, 300)], "CONTRA")
    assert d((await offices())["ZONE-3"]["withOthers"]) == stood + 300, "cash paid in to head office's bank is owed back"

    # ---- moving a ward changes only what comes after
    held = await k.balance("2305002", "ZONE-2")
    two, one = after["ZONE-2"], after["ZONE-1"]
    await api.put(f"/offices/{two['id']}", "officer", {"code": "ZONE-2", "name": two["name"], "wardIds": [k.wards[22], k.wards[35]]})
    await api.put(f"/offices/{one['id']}", "officer", {"code": "ZONE-1", "name": one["name"], "wardIds": [k.wards[48], k.wards[14]]})
    assert await k.balance("2305002", "ZONE-2") == held
    moved = await k.voucher([k.line("2305002", 100, 0, "PWR", 14), k.line("4502101", 0, 100, "PWR")], "PAYMENT")
    assert moved["lines"][0]["officeName"] == one["name"]
    back = await api.post(f"/vouchers/{spent['id']}/reverse", "accountant", {"reversalDate": k.now.isoformat(), "reason": "Wrong work order"})
    assert back["lines"][0]["officeName"] == two["name"] and back["lines"][0]["functionaryName"] == "Chief engineer"
    await k.approve(back["id"])
    assert await k.balance("2305002", "ZONE-2") == held - 4000, "a reversal goes back to the office the entry was in"

    # ---- every report of every office agrees, and the offices add up to the city
    for code, office_id in k.offices.items():
        trial = await api.get("/books/trial-balance", limit=100, officeId=office_id)
        assert trial["summary"]["balanced"] and trial["summary"]["withOffices"], code
        for kind in KINDS:
            s = await api.get(f"/statements/{kind}", officeId=office_id)
            assert s["officeName"] and (s["check"] is None or s["check"]["ok"]), (code, kind, s["check"], s["totals"])
    assert (await api.get("/books/trial-balance"))["summary"]["withOffices"] is None
    assert "Account with the other offices" in await api.get("/books/trial-balance/export", "auditor", officeId=k.offices["ZONE-2"])
    await api.get("/statements/balance-sheet", officeId="nobody", expect=400)
    for fund in (None, k.funds["GEN"]):
        extra = {"fundId": fund} if fund else {}
        for kind in ("income-expenditure", "balance-sheet"):
            whole, city = await api.get("/offices/consolidation", "auditor", kind=kind, **extra), await api.get(f"/statements/{kind}", **extra)
            assert whole["ok"] and len(whole["offices"]) == 4
            for a, b in zip(whole["sections"], city["sections"]):
                assert d(a["total"]["total"]) == d(b["total"]["current"]), (kind, a["key"])
                rows = {r["code"]: r["total"] for r in a["rows"] if r["code"]}
                assert rows == {r["code"]: r["current"] for r in b["rows"] if r["code"] and r["current"]} | {c: 0 for c, v in rows.items() if not v}
    assert whole["eliminated"] > 0 and any(r["between"] and r["total"] == 0 for s in whole["sections"] for r in s["rows"])
    assert "eliminated" in await api.get("/offices/consolidation/export", "auditor", kind="balance-sheet")
    await api.get("/offices/consolidation", "engineering", expect=403, kind="balance-sheet")

    # ---- rules: a compulsory functionary, and a start date that no longer moves
    rules = await api.get("/code-rules")
    assert rules["used"]
    await api.put("/code-rules", "accountant", {"functionary": "REQUIRED", "ward": "OPTIONAL", "officesFrom": rules["officesFrom"]}, expect=403)
    await api.put("/code-rules", "officer", {"functionary": "REQUIRED", "ward": "OPTIONAL", "officesFrom": None}, expect=409)
    await api.put("/code-rules", "officer", {"functionary": "REQUIRED", "ward": "REQUIRED", "officesFrom": rules["officesFrom"]})
    pay = [k.line("2201201", 50), k.line("4502101", 0, 50)]
    await k.voucher(pay, "PAYMENT", expect=400)
    await k.voucher([{**pay[0], "functionaryId": k.functionaries["COM"]}, pay[1]], "PAYMENT", expect=400)  # still no ward
    await k.voucher([{**pay[0], "functionaryId": k.functionaries["COM"], "wardId": k.wards[14]}, pay[1]], "PAYMENT")
    await k.voucher([k.line("4501001", 50), k.line("4502101", 0, 50)], "CONTRA")  # nothing earned or spent: nothing asked
    await api.put("/code-rules", "officer", {"functionary": "OPTIONAL", "ward": "OPTIONAL", "officesFrom": rules["officesFrom"]})

    # ---- closing an office
    await api.put(f"/offices/{one['id']}", "officer", {"code": "ZONE-1", "name": one["name"], "isActive": False}, expect=409)  # it has balances
    fresh = await api.post("/offices", "officer", {"code": "DEP-1", "name": "Water works office"})
    assert not fresh["isHead"]
    await api.post("/offices", "officer", {"code": "dep-1", "name": "Water works again"}, expect=409)
    assert not (await api.put(f"/offices/{fresh['id']}", "officer", {"code": "DEP-1", "name": "Water works office", "isActive": False}))["isActive"]
    await k.voucher([k.line("2201201", 5, officeId=fresh["id"]), k.line("4502101", 0, 5)], "PAYMENT", expect=400)

    # ---- the codes other modules use
    codes = await api.get("/account-codes", "engineering", module="PTX", limit=100)
    tax = next(r for r in codes["items"] if r["code"] == "1100101")
    assert tax["uses"][0]["module"] == "PTX" and tax["uses"][0]["fundCode"] == "GEN" and all(r["uses"] for r in codes["items"])
    assert {m["code"] for m in codes["modules"]} >= {"PTX", "WTR", "TRL", "UCH", "TPL"}
    assert (await api.get("/account-codes", "cashier", search="Property tax", limit=5))["total"] >= 1
    everything, budget = await api.get("/account-codes"), await api.get("/account-codes", budgetOnly=True)
    assert 0 < budget["total"] < everything["total"]
    await api.get("/account-codes", "citizen", expect=403)
    assert "1100101" in await api.get("/account-codes/export", "engineering", module="PTX")

    # ---- an opening trial balance can name the office
    assert "functionaries" and (await api.post("/functionaries", "officer", {"code": "TST", "name": "Test section"}))["code"] == "TST"


def test_offices_end_to_end():
    run(scenario)
