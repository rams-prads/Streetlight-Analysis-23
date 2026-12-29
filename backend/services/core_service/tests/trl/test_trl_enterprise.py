"""Small enterprises and startups, the look-up of their numbers, and the state's single window (SRS TRL-FR-020)."""
from trl_kit import *  # noqa: F401,F403

from app.db.trl_models import TrlApplication, TrlEstablishment, TrlInspection, TrlReceipt
from app.db.trl_more_models import TrlEnterprise

UDYAM = "UDYAM-TS-31-0077001"


async def lookup(api, no, found, note=None, expect=200):
    row = next(x for x in (await api.get("/enterprises", OFFICER, search=no))["items"] if no in (x["applicationNo"], x["licenceNo"]))
    return await api.post(f"/enterprises/{row['id']}/check", OFFICER, {"found": found, "note": note}, expect)


def test_a_micro_enterprise_on_its_own_word(run):
    async def steps(api):
        press = await api.trade("press")
        body = dict(areaSqft=1500, propertyNumber="GWMC-P-00000007", registrations=[{"kind": "POLLUTION", "number": "CTO-2026-9001", "validTo": f"{today().year + 2}-05-31"}])
        q = await api.get("/portal/quote", CITIZEN, categoryId=press, area=1500, width=30, propertyNumber="GWMC-P-00000007", tenure="RENT")
        micro = await api.get("/portal/quote", CITIZEN, categoryId=press, area=1500, width=30, propertyNumber="GWMC-P-00000007", tenure="RENT", enterprise="INDUSTRY", scale="MICRO", proved=True)
        assert not q["instant"] and micro["instant"] and micro["fee"] < q["fee"] and micro["lets"]["noVisitYears"] == 2
        ent = {"kind": "INDUSTRY", "scale": "MICRO"}
        await api.apply("press", expect=400, enterprise={"kind": "INDUSTRY"}, udyamNo=UDYAM, **body)
        await api.apply("press", expect=400, enterprise=ent, udyamNo="UDYAM-1", **body)
        await api.apply("press", expect=400, enterprise={"kind": "INDUSTRY", "scale": "LARGE"}, udyamNo=UDYAM, **body)
        await api.apply("kirana", expect=400, enterprise={"kind": "STARTUP", "startupNo": "12"})
        # with no number it is let off nothing; with one it is licensed on its own word
        plain = await api.apply("press", enterprise=ent, tradeName="Press without a number", **body)
        assert plain["status"] == "WITH_DESK" and plain["fee"] == q["fee"]
        made = await api.apply("press", enterprise=ent, udyamNo=UDYAM, tradeName="Own word press", **body)
        assert made["status"] == "PAYMENT_DUE" and made["fee"] == micro["fee"] and made["enterprise"]["selfCertified"]
        no = (await api.pay(made["applicationNo"]))["licenceNo"]
        est = (await rows(TrlEstablishment, TrlEstablishment.licence_no == no))[0]
        assert est.is_msme and not [v for v in await rows(TrlInspection, TrlInspection.establishment_id == est.id, TrlInspection.status == "DUE") if v.due_on.year <= today().year + 1], "no routine visit in the free years"
        # not in the register: the concession and the free years end, and a visit is set
        await lookup(api, no, False, expect=400)
        await api.post(f"/enterprises/{(await rows(TrlEnterprise, TrlEnterprise.establishment_id == est.id))[0].id}/check", INSPECTOR, {"found": True}, expect=403)
        said = await lookup(api, no, False, "The site says this number does not exist.")
        assert said["enterprise"]["checkState"] == "NOT_FOUND" and said["enterprise"]["noVisitsUntil"] is None
        assert not (await rows(TrlEstablishment, TrlEstablishment.licence_no == no))[0].is_msme
        due = await rows(TrlInspection, TrlInspection.establishment_id == est.id, TrlInspection.status == "DUE")
        assert len(due) == 1
        record = await api.get(f"/establishments/{no}", OFFICER)
        assert record["enterprise"]["checkText"] == "Not found in the register"
    run(steps)


def test_a_number_not_found_raises_the_fee_before_it_is_paid(run):
    async def steps(api):
        a = await api.apply("press", enterprise={"kind": "INDUSTRY", "scale": "SMALL"}, udyamNo="UDYAM-TS-31-0077002", areaSqft=1500, propertyNumber="GWMC-P-00000013", tradeName="Small press",
                            registrations=[{"kind": "POLLUTION", "number": "CTO-2026-9002", "validTo": f"{today().year + 2}-05-31"}])
        assert a["status"] == "WITH_DESK"
        sheet = await api.get(f"/applications/{a['applicationNo']}", OFFICER)
        assert {c["what"]: c["state"] for c in sheet["checks"]}["Udyam registration"] == "wait"
        said = await lookup(api, a["applicationNo"], False, "No such number on the site.")
        assert "fee is now" in said["message"]
        after = await api.get(f"/applications/{a['applicationNo']}", OFFICER)
        assert after["fee"] > a["fee"] and {c["what"]: c["state"] for c in after["checks"]}["Udyam registration"] == "bad"
        assert (await api.get("/enterprises", OFFICER, state="NOT_FOUND"))["total"] >= 1
        await api.get("/enterprises", CITIZEN, expect=403)
    run(steps)


def test_the_state_single_window(run):
    async def steps(api):
        row = {"windowRef": "SW-TEST-1", "tradeCode": "press", "tradeName": "Window press", "applicant": "Kakatiya Prints", "mobile": "9100000777", "propertyNumber": "GWMC-P-00000026", "areaSqft": 2000,
               "roadWidthFt": 40, "kind": "INDUSTRY", "scale": "SMALL", "udyamNo": "UDYAM-TS-31-0077003"}
        rowsent = [row, {**row, "windowRef": "SW-TEST-2", "tradeCode": "nothing"}, {**row, "windowRef": "SW-TEST-3", "mobile": "12"}, {**row, "windowRef": "SW-TEST-4", "propertyNumber": "NOPE-1"}]
        await api.post("/single-window/load", INSPECTOR, {"rows": rowsent}, expect=403)
        first = await api.post("/single-window/load", OFFICER, {"rows": rowsent})
        assert len(first["opened"]) == 1 and [p["row"] for p in first["problems"]] == [2, 3, 4] and all(p["why"] for p in first["problems"])
        again = await api.post("/single-window/load", OFFICER, {"rows": [row]})
        assert again["opened"] == [] and again["known"] == 1, "a row is never opened twice"
        no = first["opened"][0]["applicationNo"]
        assert (await api.get("/single-window", OFFICER, search="SW-TEST-1"))["items"][0]["status"] == "WITH_DESK"
        sheet = await api.get(f"/applications/{no}", OFFICER)
        assert sheet["window"]["ref"] == "SW-TEST-1" and sheet["channel"] == "SINGLE_WINDOW"
        # the applicant finds it with the mobile, nobody else does
        await api.get(f"/portal/applications/{no}", CITIZEN, expect=404)
        await api.post("/portal/applications/claim", CITIZEN, {"applicationNo": no, "mobile": "9100000778"}, expect=404)
        await api.post("/portal/applications/claim", CITIZEN, {"applicationNo": no, "mobile": "9100000777"})
        assert (await api.get(f"/portal/applications/{no}", CITIZEN))["applicationNo"] == no
        await api.post("/portal/applications/claim", OTHER, {"applicationNo": no, "mobile": "9100000777"}, expect=404)
        # paid at the counter
        pay = {"mode": "CASH", "idempotencyKey": key()}
        await api.post(f"/applications/{no}/pay-at-counter", OFFICER, pay, expect=409)
        await api.approve(no)
        await api.post(f"/applications/{no}/pay-at-counter", CASHIER, pay, expect=403)
        before = await api.get("/counter/today", OFFICER)
        paid = await api.post(f"/applications/{no}/pay-at-counter", OFFICER, pay)
        assert paid["licenceNo"] and (await api.post(f"/applications/{no}/pay-at-counter", OFFICER, pay))["receiptNo"] == paid["receiptNo"]
        after = await api.get("/counter/today", OFFICER)
        assert d(after["cash"]) - d(before["cash"]) == d(paid["amount"]) and len(await rows(TrlReceipt, TrlReceipt.receipt_no == paid["receiptNo"])) == 1
        # the state is told once of each change
        out = await api.post("/single-window/status", OFFICER)
        mine = next(r for r in out["rows"] if r["windowRef"] == "SW-TEST-1")
        assert mine["status"] == "ISSUED" and mine["licenceNo"] == paid["licenceNo"]
        await api.post("/single-window/status", OFFICER, expect=409)
        assert (await rows(TrlApplication, TrlApplication.application_no == no))[0].channel == "SINGLE_WINDOW"
        await books_agree(api)
    run(steps)
