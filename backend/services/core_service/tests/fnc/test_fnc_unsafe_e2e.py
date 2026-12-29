"""Action on an unsafe building in its legal order, and what an auditor finds (SRS FNC-FR-009, 011)."""
import datetime

from fnc_kit import *  # noqa: F403
from app.db.fnc_safety_models import FncAudit, FncCase  # noqa: E402

WORDS = "Clear both staircases and put the alarm panel right."
ORDER = "The building is to be emptied, closed and sealed until this is put right."


def test_a_case_goes_step_by_step_to_the_seal_and_back(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.issued(lat=18.0501)
        no = (await f.building(a["appNo"]))["buildingNo"]
        await f.post(f"/buildings/{no}/cases", CITIZEN, 403, ground="DANGER", text="Both staircases are blocked.")
        await f.post(f"/buildings/{no}/cases", expect=400, ground="NO_NOC", text="Both staircases are blocked.")  # it has one in force
        await f.post(f"/buildings/{no}/cases", expect=400, ground="OVERDUE", text="Both staircases are blocked.")
        c = await f.post(f"/buildings/{no}/cases", ground="OTHER", text="Both staircases are blocked with goods.")
        case = c["caseNo"]
        await f.post(f"/buildings/{no}/cases", expect=409, ground="OTHER", text="Both staircases are blocked with goods.")
        assert c["next"]["code"] == "FIRST" and c["can"]["notice"] and not c["can"]["seal"]
        await f.post(f"/cases/{case}/order", COMMISSIONER, 409, text=ORDER)                               # no notice given yet

        told = {"text": WORDS, "servedHow": "HAND", "servedOn": str(today())}
        await f.post(f"/cases/{case}/notices", expect=400, **{**told, "servedHow": "PASTED"})             # pasted needs its photo
        one = await f.post(f"/cases/{case}/notices", **told)
        assert one["next"]["code"] == "FINAL" and one["next"]["locked"]
        await f.post(f"/cases/{case}/notices", expect=409, **told)                                         # its 15 days have not run out
        mine = await f.get(f"/cases/{case}", CITIZEN)
        assert mine["can"]["answer"] and not mine["can"]["notice"]
        await f.get(f"/cases/{case}", CASHIER, 404)
        heard = await f.post(f"/cases/{case}/answer", CITIZEN, answer="One staircase is clear, the other by Friday.")
        assert heard["notices"][0]["answer"] and not heard["can"]["answer"]
        await f.post(f"/cases/{case}/answer", CITIZEN, 409, answer="One staircase is clear, the other by Friday.")
        code = one["notices"][0]["checkCode"]
        shown = (await api.c.get(f"{N}/public/notice/{code}")).json()
        assert shown and "ownerMobile" not in str(shown)

        async def later(days):
            await change(FncNotice, FncNotice.case_no == case, until=today() - datetime.timedelta(days=1), served_on=today() - datetime.timedelta(days=days))
            await change(FncCase, FncCase.case_no == case, opened_at=now() - datetime.timedelta(days=days + 1))
        await later(16)
        two = await f.post(f"/cases/{case}/notices", **told)
        assert two["next"]["code"] == "ORDER" and two["next"]["locked"]
        await f.post(f"/cases/{case}/order", COMMISSIONER, 409, text=ORDER)
        await later(24)
        assert (await f.get(f"/cases/{case}"))["needsChief"]
        await f.post(f"/cases/{case}/order", FIRE, 403, text=ORDER)
        await f.post(f"/cases/{case}/seal", expect=409, photo="x")
        await f.post(f"/cases/{case}/cuts", expect=409, code="POWER", letterNo="F/1", sentOn=str(today()))
        ordered = await f.post(f"/cases/{case}/order", COMMISSIONER, text=ORDER)
        assert ordered["orderNo"] and ordered["state"] == "ORDERED"

        # the NOC is withdrawn with the order, so nothing that rests on it goes on
        noc = await f.get(f"/applications/{a['appNo']}")
        assert noc["status"] == "WITHDRAWN"
        seen = (await api.c.get(f"{N}/verify/{a['verifyCode']}")).json()
        assert seen["valid"] is False and seen["withdrawn"]
        there = await f.there(no, lat=18.0501)
        sealed = await f.post(f"/cases/{case}/seal", spot=there["spot"], photo=there["photos"][0])
        assert sealed["state"] == "SEALED"
        cut = await f.post(f"/cases/{case}/cuts", code="POWER", letterNo="F/1", sentOn=str(today()), doneOn=str(today()))
        assert cut["cuts"][0]["doneOn"] == str(today())
        court = await f.post(f"/cases/{case}/court", court="First class magistrate, Hanamkonda", caseNo="CC 12/2026", filedOn=str(today()))
        assert court["court"]["caseNo"] == "CC 12/2026"

        listed = lambda: api.c.get(f"{N}/public/unsafe", params={"tenant": "GWMC", "search": "Test Residency"})  # noqa: E731
        assert (await listed()).json()["total"] == 0                                                        # only the Commissioner puts it there
        await f.post(f"/cases/{case}/publish", FIRE, 403, on=True)
        await f.post(f"/cases/{case}/publish", COMMISSIONER, on=True)
        row = (await listed()).json()["items"][0]
        assert row["name"] == HOTEL["buildingName"] and "ownerName" not in row and "ownerMobile" not in row

        await f.post(f"/cases/{case}/close", FIRE, 403, text="Everything is in place again.")
        done = await f.post(f"/cases/{case}/close", COMMISSIONER, text="Everything is in place again.")
        assert done["state"] == "CLOSED"
        assert (await f.get(f"/applications/{a['appNo']}"))["status"] == "ISSUED" and (await listed()).json()["total"] == 0
        assert (await f.building(a["appNo"]))["state"] == "OK"
    run(scenario)


def test_danger_to_life_does_not_wait_for_notices(run):
    async def scenario(api):
        f = Fire(api)
        b = await f.post("/buildings", name="Test Fireworks Shed", address="Old market lane", lat=18.0601, lng=79.5301, occupancy="STORAGE", heightM=5, floors=1, builtUpSqm=300, occupants=10, hazardous="Fireworks", ownerName="G. Raju", ownerMobile="9000000105")
        assert b["noc"] == "NONE"
        c = await f.post(f"/buildings/{b['buildingNo']}/cases", ground="DANGER", text="Fireworks stored beside a tea stall.", danger=True)
        done = await f.post(f"/cases/{c['caseNo']}/order", COMMISSIONER, text=ORDER)
        assert done["state"] == "ORDERED" and not done["notices"]
    run(scenario)


def test_an_audit_counts_once_the_office_accepts_it(run):
    async def scenario(api):
        f = Fire(api)
        big = {"occupancy": "HOSPITAL", "occupants": 700, "heightM": 14, "floors": 4, "builtUpSqm": 6000, "lat": 18.0701, "buildingName": "Test Hospital"}
        a = await f.issued(**big)
        b = await f.building(a["appNo"])
        no = b["buildingNo"]
        assert b["auditDue"]
        panel = (await f.get("/auditors"))["items"]
        ended = next(x for x in panel if datetime.date.fromisoformat(str(x["validTo"])) < today())
        good = next(x for x in panel if datetime.date.fromisoformat(str(x["validTo"])) > today())
        await f.post(f"/buildings/{no}/audits", expect=400, licenceNo=ended["licenceNo"])
        x = await f.post(f"/buildings/{no}/audits", licenceNo=good["licenceNo"])
        await f.post(f"/buildings/{no}/audits", expect=409, licenceNo=good["licenceNo"])
        assert x["state"] == "ASKED"
        audit = x["auditNo"]
        paper = await f.photo(no)
        sent = {"visitedOn": str(today()), "summary": "Every floor seen, pumps and alarms tried.", "missing": [{"code": "DRILL", "note": "None this year"}], "papers": [paper]}
        await f.post(f"/audits/{audit}/report", CITIZEN, 403, **sent)
        await f.post(f"/audits/{audit}/report", expect=400, **{**sent, "missing": [{"code": "NOPE"}]})
        await f.post(f"/audits/{audit}/report", expect=400, **{**sent, "visitedOn": str(today() + datetime.timedelta(days=2))})
        await f.post(f"/audits/{audit}/report", **sent)
        assert (await f.building(a["appNo"]))["openFindings"] == 0
        await f.post(f"/audits/{audit}/decide", accept=False, note="Give the pump pressure as well.")
        await f.post(f"/audits/{audit}/report", **sent)
        done = await f.post(f"/audits/{audit}/decide", accept=True)
        assert done["state"] == "ACCEPTED"
        b = await f.building(a["appNo"])
        assert b["openFindings"] == 1 and b["auditedOn"] == str(today())
        assert (await f.get("/findings", search=no))["items"][0]["source"] == "AUDIT"
        # the city's own list of agencies
        await f.post("/auditors", CITIZEN, 403, licenceNo="TS/FSA/0999", name="New Audits", person="A. Person", validTo=str(today()))
        await f.post("/auditors", expect=400, licenceNo=good["licenceNo"], name=good["name"], person=good["person"], validTo=str(good["validTo"]), active=False)
        await f.post("/auditors", licenceNo="TS/FSA/0999", name="New Audits", person="A. Person", validTo=str(today()))
        assert (await f.get("/auditors", search="0999"))["total"] == 1
        assert len(await rows(FncAudit, FncAudit.audit_no == audit)) == 1
    run(scenario)
