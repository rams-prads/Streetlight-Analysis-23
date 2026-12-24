"""The office side of Town Planning: what each person may do, the home page, settings with dates, and who did what."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, change, today
from app.db.tpl_models import TplCase


def test_the_office(run):
    async def steps(api):
        # what each person may do
        o = await api.get("/options", PLANNER)
        assert "cases.work" in o["can"] and "rules.approve" not in o["can"] and len(o["wards"]) > 1 and o["collect"]
        head, field, citizen = [await api.get("/options", u) for u in (COMMISSIONER, INSPECTOR, CITIZEN)]
        assert "settings.manage" in head["can"] and "visits.do" in field["can"] and set(citizen["can"]) == {"check.use", "portal.use"}
        assert next(k for k in citizen["kinds"] if k["kind"] == "CERTIFICATE")["open"]
        await api.get("/home", CITIZEN, expect=403)
        await api.get("/activity", CASHIER, expect=403)

        # a certificate asked for, paid, and late on the home page
        found = (await api.get("/find", PLANNER, search="GWMC-P-"))["items"]
        no = (await api.open("CERTIFICATE", number=found[0]["number"], purpose="SALE"))["caseNo"]
        assert all(q["kind"] != "CERTIFICATE" for q in (await api.get("/home", PLANNER))["queues"])  # it waits for the applicant
        await api.pay_online(no)
        await change(TplCase, TplCase.case_no == no, due_on=today() - datetime.timedelta(days=3))
        h = await api.get("/home", PLANNER)
        q = next(q for q in h["queues"] if q["kind"] == "CERTIFICATE")
        assert (q["page"], q["view"], q["count"], q["late"]) == ("applications", "mine", 1, 1) and h["late"] == 1
        assert h["lateFirst"][0]["caseNo"] == no and h["lateFirst"][0]["daysLate"] == 3 and h["marks"][0]["late"] and h["received"]["receipts"] == 1

        # settings: only the Commissioner, only from today, only in the shape they had, and older ones are kept
        s = next(x for x in (await api.get("/settings", PLANNER, search="certificate"))["items"] if x["key"] == "certificate")
        assert s["isDefault"] and s["value"]["fee"] == 500
        new = {"value": {**s["value"], "fee": 750}, "reason": "Council resolution 14"}
        await api.put("/settings/certificate", PLANNER, new, expect=403)
        await api.put("/settings/certificate", COMMISSIONER, {**new, "effectiveFrom": "2020-01-01"}, expect=400)
        await api.put("/settings/certificate", COMMISSIONER, {**new, "value": {"fee": "a lot"}}, expect=400)
        lrs = next(x for x in (await api.get("/settings", PLANNER, search="LRS"))["items"] if x["key"] == "lrs")["value"]
        await api.put("/settings/lrs", COMMISSIONER, {"value": {**lrs, "soldBefore": "last year"}, "reason": "A wrong day"}, expect=400)
        await api.put("/settings/certificate", COMMISSIONER, {**new, "value": s["value"]}, expect=400)
        await api.put("/settings/certificate", COMMISSIONER, new)
        s = (await api.get("/settings", PLANNER, search="certificate"))["items"]
        assert next(x for x in s if x["key"] == "certificate")["versions"][0]["reason"] == "Council resolution 14"
        assert (await api.open("CERTIFICATE", number=found[0]["number"], purpose="SALE"))["due"] in (750, "750.00")

        # who did what, in words
        log = (await api.get("/activity", COMMISSIONER))["items"]
        texts = " | ".join(x["text"] for x in log)
        assert "Changed the setting “Land-use certificate”: Council resolution 14" in texts and f"Opened land-use certificate {no}" in texts and "Took ₹500" in texts, texts
        money = (await api.get("/activity", COMMISSIONER, area="MONEY"))["items"]
        assert money and all(x["area"] == "MONEY" for x in money)
        await api.act(no, "ISSUE", PLANNER)
        found = (await api.get("/activity", COMMISSIONER, search="sign and issue"))["items"]
        assert [x["no"] for x in found] == [no] and found[0]["page"] == "case"
        await api.get("/activity", COMMISSIONER, expect=400, since="2026-12-20", until="2026-12-01")
        sent = await api.get("/messages", COMMISSIONER, search=no)
        assert {"Application received", "Receipt", "Certificate ready"} <= {m["kindText"] for m in sent["items"]} and sent["counts"]["NO_NUMBER"] == 0
    run(steps)
