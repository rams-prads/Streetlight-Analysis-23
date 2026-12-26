"""
End to end: a year closed office by office with what they owe each other eliminated (FIN-FR-024), its accounts published, and the
file for the national platform checked, sent, returned and accepted (FIN-FR-027).
"""
import datetime

from fin_kit import run  # first: it points the app at the test database
from sqlalchemy import delete

from app.api.v1.fin.common import set_setting
from app.api.v1.fin.national import MAJOR_HEADS, major_head
from app.db.fin_models import FinPublication
from app.db.fin_office_models import FinNationalFiling
from app.db.session import AsyncSessionLocal


def test_major_heads():
    assert major_head("1100101", "INCOME", {}) == "110" and major_head("4180001", "ASSET", {}) is None
    assert major_head("4180001", "ASSET", {"418": "411"}) == "411" and major_head("4180001", "ASSET", {"418": "411", "4180001": "470"}) == "470"
    assert major_head("4180001", "ASSET", {"418": "360"}) is None, "an asset never goes under a liability"
    assert all(major_head(code + "0001", kind, {}) == code for code, kind in (("110", "INCOME"), ("272", "EXPENSE"), ("360", "LIABILITY"), ("480", "ASSET")))
    assert len(MAJOR_HEADS) == 43


async def scenario(api, k):
    year = k.start.year - 1
    old = (await api.get("/years", search=f"{year}-"))["items"]
    old = old[0] if old else await api.post("/years", "officer", {"startYear": year})
    async with AsyncSessionLocal() as db:  # the demo offices began this year; here they began the year before
        set_setting(db, "GWMC", "codes.rules", {"functionary": "OPTIONAL", "ward": "OPTIONAL", "officesFrom": datetime.date(year, 4, 1).isoformat()}, "test", "Test")
        await db.commit()
    when = datetime.date(year, 6, 10)
    await k.voucher([k.line("4502101", 90000), k.line("1808001", 0, 60000, ward=14), k.line("1808001", 0, 30000, ward=48)], "RECEIPT", when=when)
    await k.voucher([k.line("2305002", 25000, 0, "PWR", 14), k.line("4502101", 0, 25000, "PWR")], "PAYMENT", when=when)
    zones = {o["code"]: o for o in (await api.get("/offices"))["items"]}

    state = await api.get(f"/closing/years/{old['id']}")
    checks = {c["key"]: c for c in state["checks"]}
    assert checks["OFFICES"]["ok"] and not checks["STAFF"]["ok"], checks
    figures = {o["name"]: o for o in state["offices"]}
    two = figures[zones["ZONE-2"]["name"]]
    assert (two["income"], two["expense"], two["withOthers"]) == (60000, 25000, 35000)
    assert figures["Head office"]["withOthers"] == -65000 and sum(o["withOthers"] for o in state["offices"]) == 0

    for period in (await api.get(f"/years/{old['id']}/periods"))[:-1]:
        if period["status"] == "OPEN":
            await api.post(f"/periods/{period['id']}/close", "officer", {"reason": "Month end"})
    asked = await api.post(f"/closing/years/{old['id']}/close", "officer", {"note": "Close by office"})
    await api.post(f"/closing/year-closes/{asked['close']['id']}/approve", "commissioner", {})
    closed = await api.get(f"/closing/years/{old['id']}")
    assert {o["name"]: o["withOthers"] for o in closed["offices"]} == {o["name"]: o["withOthers"] for o in state["offices"]}, "kept as they stood"
    entry = next(v for v in (await api.get("/vouchers", type="CLOSING", limit=20))["items"] if v["voucherDate"].startswith(str(year + 1)))
    lines = (await api.get(f"/vouchers/{entry['id']}"))["lines"]
    for office in {x["officeName"] for x in lines}:
        own = [x for x in lines if x["officeName"] == office]
        assert round(sum(x["debit"] - x["credit"] for x in own), 2) == 0, "each office's result moves inside its own accounts"
    assert sum(x["credit"] - x["debit"] for x in lines if x["accountKind"] == "MUNICIPAL_FUND" and x["officeName"] == zones["ZONE-2"]["name"]) == 35000
    whole = await api.get("/offices/consolidation", kind="balance-sheet", yearId=old["id"])
    assert whole["ok"] and whole["eliminated"] == 65000

    # ---- the national platform
    now_file = await api.get("/national-preview", "auditor")
    kinds = now_file["file"]["totals"]
    assert now_file["file"]["problems"] == [] and kinds["ASSET"] == kinds["LIABILITY"] and not now_file["can"]["send"]
    known = {p["yearCode"]: p["id"] for p in (await api.get("/publications", limit=50))["items"]}
    async with AsyncSessionLocal() as db:  # a reference recorded before filings were kept: sent, and still to be answered
        old_one = await db.get(FinPublication, known[min(known)])
        await db.execute(delete(FinNationalFiling).where(FinNationalFiling.publication_id == old_one.id))
        old_one.national_ref, old_one.national_on = "OLD-1", old_one.published_on
        await db.commit()
    view = await api.get(f"/publications/{known[min(known)]}/national")
    assert view["state"] == "SENT" and view["filings"][0]["reference"] == "OLD-1" and view["can"]["answer"] and not view["can"]["send"]
    kept = await api.post(f"/publications/{known[min(known)]}/national/answer", "officer", {"accepted": True, "answeredOn": k.now.isoformat()})
    assert kept["state"] == "ACCEPTED" and len(kept["filings"]) == 1 and kept["filings"][0]["id"]
    earlier = (await api.get("/publications", search=f"{year}-"))["items"][0]
    await api.post(f"/publications/{earlier['id']}/withdraw", "commissioner", {"reason": "Replaced"})
    made = await api.post("/publications", "officer", {"yearId": old["id"], "kind": "PROVISIONAL"})
    path = f"/publications/{made['id']}/national"
    view = await api.get(path, "auditor")
    assert not view["can"]["send"] and "not published" in view["file"]["problems"][0]
    await api.post(f"/publications/{made['id']}/publish", "commissioner")
    view = await api.get(path)
    assert view["file"]["problems"] == [] and view["can"]["send"], view["file"]["problems"]
    rows = {r["code"]: r["current"] for r in view["file"]["rows"]}
    assert rows["180"] == 90000 and rows["230"] == 25000 and rows["310"] == 65000 and rows["450"] == 65000

    setup = await api.get("/national-setup")
    assert setup["unplaced"] == []
    good = {"cityCode": setup["cityCode"], "map": {m["account"]: m["national"] for m in setup["map"]}}
    await api.put("/national-setup", "auditor", good, expect=403)
    await api.put("/national-setup", "officer", {**good, "map": {"418": "350"}}, expect=400)
    await api.put("/national-setup", "officer", {**good, "map": {"999": "350"}}, expect=400)
    await api.put("/national-setup", "officer", {**good, "map": {**good["map"], "1808001": "150"}})
    moved = {r["code"]: r["current"] for r in (await api.get(path))["file"]["rows"]}
    assert moved["150"] == 90000 and "180" not in moved
    assert "TS-GWMC-DEMO" in await api.get(path + "/export", "auditor")

    today = k.now.isoformat()
    await api.post(path, "auditor", {"reference": "N-1", "submittedOn": today}, expect=403)
    await api.post(path + "/answer", "officer", {"accepted": True, "answeredOn": today}, expect=409)
    sent = await api.post(path, "officer", {"reference": "N-1", "submittedOn": today})
    assert sent["nationalRef"] == "N-1"
    await api.post(path, "officer", {"reference": "N-2", "submittedOn": today}, expect=409)
    await api.post(path + "/answer", "officer", {"accepted": False, "answeredOn": today}, expect=400)  # no reason
    returned = await api.post(path + "/answer", "officer", {"accepted": False, "answeredOn": today, "reason": "Head 150 is not used here"})
    assert returned["state"] == "RETURNED" and returned["can"]["send"]
    met = {i["code"]: i["status"] for i in (await api.get("/fc-checklist"))["items"]}
    assert met["NATIONAL"] == "NOT_MET", "returned accounts do not count"
    await api.put("/national-setup", "officer", good)
    await api.post(path, "officer", {"reference": "N-2", "submittedOn": today})
    final = await api.post(path + "/answer", "officer", {"accepted": True, "answeredOn": today})
    assert final["state"] == "ACCEPTED" and not final["can"]["send"] and len(final["filings"]) == 2
    assert {i["code"]: i["status"] for i in (await api.get("/fc-checklist"))["items"]}["NATIONAL"] == "MET"
    first = final["filings"][-1]
    assert ",150," in await api.get(f"/national-filings/{first['id']}/export"), "kept as it was sent"
    await api.get(f"/national-filings/{first['id']}/export", "officer", expect=(403, 404), tenant="NOWHERE")


def test_close_by_office_end_to_end():
    run(scenario)
