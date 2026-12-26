"""The sample months: every story runs to its end, dates go forwards, the cashier's days are closed and Finance agrees with what is owed."""
import datetime
import logging
import os

os.environ["TPL_DEMO"] = os.environ["UCH_DEMO"] = "1"
from tpl_kit import *  # noqa: E402,F401,F403
from tpl_kit import CITIZEN, COMMISSIONER, PLANNER, books_agree, d, rows, today  # noqa: E402
from app.db.tpl_land_models import TplHandoff  # noqa: E402
from app.db.tpl_models import TplCase, TplVisit  # noqa: E402
from app.db.tpl_money_models import TplDayClose, TplReceipt  # noqa: E402

stopped = []


class _Listen(logging.Handler):
    def emit(self, record):
        stopped.append(record.getMessage())


logging.getLogger("app.db.tpl_demo_work").addHandler(_Listen(logging.WARNING))


def test_the_sample_months(run):
    async def steps(api):
        assert not stopped, stopped
        cases = await rows(TplCase)
        states = {(c.kind, c.state) for c in cases}
        assert states >= {("LAYOUT", "DONE"), ("LAYOUT", "WORKS"), ("LAYOUT", "HEAD"), ("LAYOUT", "OFFICE"), ("LAND_USE", "DONE"), ("LAND_USE", "NOTICE"), ("LAND_USE", "COUNCIL"), ("PLOTS", "DONE"), ("PLOTS", "OFFICE"), ("LRS", "CHARGES"),
                          ("LRS", "DONE"), ("HOARDING", "LIVE"), ("HOARDING", "EXPIRED"), ("HOARDING", "CHARGES"), ("BANNER", "OFFICE"), ("TOWER", "DONE"), ("TOWER", "CHARGES"), ("CERTIFICATE", "ISSUED"),
                          ("ILLEGAL", "DONE"), ("ILLEGAL", "ORDER"), ("ILLEGAL", "COURT"), ("ILLEGAL", "NOTICES"), ("ILLEGAL", "FOUND"), ("ENCROACH", "COST"), ("ENCROACH", "DONE"), ("ENCROACH", "READY"), ("ENCROACH", "VENDING"),
                          ("ADVERT_OUT", "COST"), ("ADVERT_OUT", "NOTICES"), ("BRS", "DONE"), ("BRS", "CHARGES"), ("BRS", "OFFICE")}, states
        assert all(c.opened_on <= (c.closed_on or today()) <= today() for c in cases) and min(c.opened_on for c in cases) < today()
        numbers = [c.case_no for c in sorted(cases, key=lambda c: (c.created_at, c.case_no)) if c.kind == "LRS"]
        assert numbers == sorted(numbers), "numbers follow the days"
        assert not [h.result for h in await rows(TplHandoff) if h.state == "SENT"]
        old = [r for r in await rows(TplReceipt, TplReceipt.receipt_date < today()) if r.channel != "PORTAL"]
        assert old and all(r.day_close_id for r in old) and all(d.status == "VERIFIED" for d in await rows(TplDayClose))
        assert await rows(TplVisit, TplVisit.state == "PLANNED")
        for user in (PLANNER, COMMISSIONER, CITIZEN):
            page = await api.get("/cases", user, limit=100)
            for c in page["items"]:
                await api.get(f"/cases/{c['caseNo']}", user)
        streets = (await api.get("/streets", PLANNER))["items"]
        assert {s["state"] for s in streets} == {"NAMED", "PROPOSED", "REFUSED"} and max(s["doors"] for s in streets) > 0
        assert {s["state"] for s in (await api.get("/sites", PLANNER))["items"]} == {"FREE", "ASKED", "TAKEN", "CLOSED"}
        works = (await api.get("/road-works", PLANNER))["items"]
        assert {w["state"] for w in works} == {"DRAFT", "NOTIFIED", "TAKING", "DONE"} and all(w["plots"] >= 2 for w in works), [(w["name"], w["state"], w["plots"]) for w in works]
        assert {d_["state"] for d_ in (await api.get("/drives", PLANNER))["items"]} == {"PLANNED", "DONE"} and (await api.get("/goods", PLANNER))["counts"]["KEPT"] == 2
        rights = await api.get("/tdrs", PLANNER)
        assert rights["counts"]["ACTIVE"] >= 3 and rights["counts"]["PROPOSED"] == 1 and (await api.get("/tdrs", CITIZEN))["total"] == 1
        land = await api.get("/my-land", CITIZEN)
        assert [k["state"] for k in land] == ["TOLD"] and land[0]["canObject"] and any(a["code"] == "CHOOSE" for a in land[0]["actions"])
        # the report agrees with the receipts, and the wards have something to say
        since = min(r.receipt_date for r in await rows(TplReceipt)).replace(day=1).isoformat()
        told = await api.get("/report", COMMISSIONER, fromMonth=since)
        assert d(told["totals"]["money"]) == sum((r.amount for r in await rows(TplReceipt, TplReceipt.status == "VALID")), d(0)) == sum(d(w["money"]) for w in told["wards"])
        assert told["tdr"]["issuedSqm"] > 0 and told["layouts"]["held"] > 0 and told["adverts"]["live"] == 3 and told["enforcement"]["notices"] > 0 and told["roads"]["done"] >= 1
        analysis = await api.get("/wards", COMMISSIONER)
        assert analysis["totals"]["short"] > 0 and all(w["counted"] and w["perHa"] for w in analysis["wards"]) and {p["code"] for p in analysis["places"]} == {"SCHOOL", "HOSPITAL", "PARK", "MARKET"}
        for layer in ("tpl-layouts", "tpl-violations", "tpl-hoardings", "tpl-cases"):
            assert (await api.get(f"/layers/{layer}", PLANNER, base="/api/v1/gis"))["features"], layer
        assert any(q["page"] == "tdrs" for q in (await api.get("/home", COMMISSIONER))["queues"])
        if min(r.receipt_date for r in await rows(TplReceipt)) >= datetime.date((today() - datetime.timedelta(days=90)).year, 4, 1):  # the sample books begin with the financial year
            await books_agree(api)
    run(steps)
