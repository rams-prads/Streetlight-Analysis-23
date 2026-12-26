"""The report and the ward analysis: figures that add up, and gaps counted against the city's own norms (SRS TPL-FR-006, 022)."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, PLANNER, change, d, rows, today
from app.core.uch_calc import add_months, month_start
from app.db.gis_models import GisFeature
from app.db.models import Ward
from app.db.session import AsyncSessionLocal
from app.db.tpl_models import TplCase
from app.db.tpl_seed import off

LAST_MONTH = add_months(month_start(today()), -1)


def test_the_report_adds_up(run):
    async def steps(api):
        empty = await api.get("/report", COMMISSIONER)
        assert len(empty["months"]) == 1 and empty["totals"]["received"] == 0 and empty["totals"]["days"] is None and d(empty["totals"]["money"]) == 0
        nos = [(await api.open("CERTIFICATE", number=f"GWMC-P-0000000{n}", purpose="BUILD"))["caseNo"] for n in (1, 2, 4)]
        await api.pay_online(nos[0])
        await api.pay_online(nos[1])
        await api.act(nos[0], "ISSUE", PLANNER)
        # it came last month and was signed today; another came last month and is late
        ten = today() - datetime.timedelta(days=10)
        await change(TplCase, TplCase.case_no == nos[0], opened_on=ten)
        await change(TplCase, TplCase.case_no == nos[1], opened_on=LAST_MONTH, due_on=today() - datetime.timedelta(days=1))
        wide = await api.get("/report", COMMISSIONER, fromMonth=LAST_MONTH.isoformat())
        kind = next(k for k in wide["kinds"] if k["kind"] == "CERTIFICATE")
        assert (kind["received"], kind["finished"], kind["given"], kind["notGiven"], kind["days"]) == (3, 1, 1, 0, 10)
        assert (kind["open"], kind["late"], kind["withApplicant"]) == (2, 1, 1) and sum(s["count"] for s in kind["steps"]) == 2 and [s["count"] for s in kind["steps"] if s["late"]] == [1]
        assert len(wide["months"]) == 2 and sum(m["received"] for m in wide["months"]) == 3 and wide["months"][1]["finished"] == 1
        taken = d(wide["totals"]["money"])
        assert taken > 0 and taken == sum(d(x["amount"]) for x in wide["money"]) == sum(d(w["money"]) for w in wide["wards"]) == sum(d(k["money"]) for k in wide["kinds"])
        assert sum(w["received"] for w in wide["wards"]) == 3 and sum(w["open"] for w in wide["wards"]) == 2
        # an earlier month alone does not know today's money
        before = await api.get("/report", COMMISSIONER, fromMonth=LAST_MONTH.isoformat(), toMonth=LAST_MONTH.isoformat())
        assert d(before["totals"]["money"]) == 0 and before["totals"]["finished"] == 0
        # a payment that comes back leaves the report
        cheque = await api.pay(nos[2], mode="CHEQUE", reference="220011", bank="SBI", instrumentDate=today().isoformat())
        assert d((await api.get("/report", COMMISSIONER))["totals"]["money"]) > taken
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        assert d((await api.get("/report", COMMISSIONER))["totals"]["money"]) == taken
        # what is not a building application is counted beside it, never in it
        await api.open("ILLEGAL", PLANNER, number="GWMC-P-00000001", what="BEYOND", says="A third floor is going up on a two floor house.")
        now = await api.get("/report", COMMISSIONER)
        assert next(k for k in now["enforcement"]["kinds"] if k["kind"] == "ILLEGAL")["received"] == 1 and sum(m["found"] for m in now["months"]) == 1 and sum(w["violations"] for w in now["wards"]) == 1
        assert {"approved", "plots", "held"} <= set(now["layouts"]) and {"issuedSqm", "usedSqm", "leftSqm"} <= set(now["tdr"]) and "received" in now["adverts"]
        await api.get("/report", COMMISSIONER, 400, fromMonth="2026-05-01", toMonth="2026-04-01")
        await api.get("/report", COMMISSIONER, 400, fromMonth="2020-01-01", toMonth="2026-04-01")
        for who in (CITIZEN,):
            await api.get("/report", who, 403)
            await api.get("/wards", who, 403)
    run(steps)


def test_wards_against_the_norms(run):
    async def steps(api):
        ward = next(w for w in await rows(Ward, Ward.tenant_id == "GWMC") if w.ward_number == 22)

        async def look():
            page = await api.get("/wards", COMMISSIONER)
            w = next(x for x in page["wards"] if x["wardNumber"] == 22)
            return page, w, {a["code"]: a for a in w["amenities"]}

        page, w, has = await look()
        # no census count yet: homes on the tax roll, times people in a home
        assert not w["counted"] and w["people"] == round(w["homes"] * 4.3) and w["areaHa"] > 0 and w["geometry"]
        assert has["SCHOOL"]["have"] == 1 and has["SCHOOL"]["need"] == 0 and has["SCHOOL"]["short"] == 0
        people = {"perHome": 4.3, "wards": {"22": 13000}, "source": "Census 2011"}
        await api.put("/settings/people", COMMISSIONER, {"value": people, "reason": "The census count of ward 22"})
        page, w, has = await look()
        assert w["counted"] and w["people"] == 13000 and w["perHa"] == round(13000 / (w["areaHa"])) or abs(w["perHa"] - 13000 / w["areaHa"]) < 2
        assert (has["SCHOOL"]["need"], has["SCHOOL"]["short"]) == (3, 2) and (has["HOSPITAL"]["need"], has["HOSPITAL"]["have"], has["HOSPITAL"]["short"]) == (1, 0, 1)
        assert has["HOSPITAL"]["reachedPercent"] == 0 and page["peopleSource"] == "Census 2011" and page["totals"]["short"] == sum(x["short"] for x in page["wards"])
        # a clinic marked on the City Map fills the gap, and the homes near it are within its walk
        lng, lat = off(22, 10, 10)
        async with AsyncSessionLocal() as db:
            db.add(GisFeature(tenant_id="GWMC", layer="PLACE", feature_key="clinic", name="Ward clinic", kind="HOSPITAL", geometry={"type": "Point", "coordinates": [lng, lat]}, min_lng=lng, max_lng=lng, min_lat=lat, max_lat=lat, source="IMPORT"))
            await db.commit()
        page, w, has = await look()
        assert has["HOSPITAL"]["short"] == 0 and has["HOSPITAL"]["reachedPercent"] == 100 and any(p["name"] == "Ward clinic" and p["wardNumber"] == 22 for p in page["places"])
        assert w["wardId"] == ward.id and w["farUsed"] and w["farUsed"] > 0
    run(steps)
