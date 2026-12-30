"""The report: each figure against work done in the test (SRS INV-FR-017)."""
from inv_kit import ACCOUNTANT, COMMISSIONER, CREW, KEEPER, OFFICER, adds_up, change, d, day, run, today  # noqa: F401, I001  (first: it chooses the test database)
import datetime
from decimal import Decimal

from app.api.v1.inv.report import days_without
from app.core.inv_calc import add_months
from app.db.inv_models import InvMove, InvRequest


def test_days_with_none_left():
    on = lambda n: datetime.date(2026, 6, n)  # noqa: E731
    steps = [(on(1), Decimal(10)), (on(5), Decimal(-10)), (on(9), Decimal(4)), (on(20), Decimal(-4))]
    assert days_without(steps, on(1), on(30)) == 4 + 11  # the 5th to the 8th, and the 20th to the 30th
    assert days_without(steps, on(7), on(22)) == 2 + 3
    assert days_without(steps, on(10), on(19)) == 0
    assert days_without(steps[:2], on(10), on(12)) == 3  # it ran out before these days began
    assert days_without(steps[:1], on(1), on(30)) == 0
    assert days_without([(on(20), Decimal(3))], on(1), on(30)) == 0  # not kept before it first came


def test_the_figures(run):  # noqa: F811
    async def steps(api):
        empty = await api.get("/report", OFFICER)
        assert d(empty["value"]["now"]) == 0 and empty["requests"]["inTimePercent"] is None and empty["buying"]["gemPercent"] is None and empty["checks"]["agreePercent"] is None and empty["wrong"] == []
        await api.stock(("BROOM", 50, "4750.00"), ("PIPE160", 12, "5580.00"))
        # two requests met, one of them late; one refused, one still waiting beyond its day
        first, second, third, fourth = [await api.ask(("BROOM", n)) for n in (10, 5, 2, 3)]
        for no in (first, second, fourth):
            await api.approve(no)
        await api.post(f"/requests/{third}/decide", COMMISSIONER, {"approve": False, "note": "Asked for twice"})
        await api.give(first, (1, 10))
        await api.give(second, (1, 5))
        await change(InvRequest, InvRequest.request_no.in_([second, fourth]), needed_by=today() - datetime.timedelta(days=1))
        no = await api.ask(("PIPE160", 12))
        await api.approve(no)
        await api.give(no, (1, 12))
        r = await api.get("/report", OFFICER)
        q = r["requests"]
        assert (q["asked"], q["given"], q["inTime"], q["late"], q["waiting"], q["refused"]) == (5, 3, 2, 2, 1, 1) and q["inTimePercent"] == 50 and q["days"] == 0 and q["fullPercent"] == 100
        assert [(x["code"], x["asked"]) for x in q["departments"]] == [("WATER", 5)]
        assert d(r["value"]["now"]) == d("4750") - 1425 and d(r["value"]["given"]) == 1425 + 5580
        assert [(x["code"], d(x["value"])) for x in r["value"]["byDepartment"]] == [("WATER", 1425 + 5580)] and [x["code"] for x in r["value"]["byStore"]] == ["CEN"]
        pipe = next(x for x in r["out"]["items"] if x["code"] == "PIPE160")
        assert pipe["outNow"] and pipe["days"] == 1 and r["out"]["ranOut"] == 1
        assert r["out"]["now"] == (await api.get("/home", OFFICER))["counts"]["out"]
        assert r["slow"]["count"] == 0 == (await api.get("/items", OFFICER, standing="IDLE"))["total"]  # what has just come is not slow
        # the brooms came long ago and none has been given since
        long_ago = today() - datetime.timedelta(days=400)
        await change(InvMove, moved_on=long_ago)
        r = await api.get("/report", OFFICER)
        assert r["slow"]["count"] == 1 == (await api.get("/items", OFFICER, standing="IDLE"))["total"] and r["slow"]["items"][0]["lastGiven"] == long_ago.isoformat() and d(r["slow"]["value"]) == 3325
        assert d(r["value"]["atStart"]) == 3325 and d(r["value"]["given"]) == 0 and d(r["months"][0]["worth"]) == 3325
    run(steps)


def test_who_sees_it_and_for_which_months(run):  # noqa: F811
    async def steps(api):
        for who in (COMMISSIONER, ACCOUNTANT):
            await api.get("/report", who)
        for who in (KEEPER, CREW):
            await api.get("/report", who, expect=403)
        month = today().replace(day=1)
        r = await api.get("/report", OFFICER, fromMonth=add_months(month, -2).isoformat(), toMonth=month.isoformat())
        assert len(r["months"]) == 3 and r["to"] == today().isoformat()
        old = await api.get("/report", OFFICER, fromMonth=add_months(month, -5).isoformat(), toMonth=add_months(month, -4).isoformat())
        assert len(old["months"]) == 2 and old["to"] == (add_months(month, -3) - datetime.timedelta(days=1)).isoformat() and old["requests"]["asked"] == 0
        for a, b in ((0, -1), (1, 1), (-24, 0)):
            await api.get("/report", OFFICER, 400, fromMonth=add_months(month, a).isoformat(), toMonth=add_months(month, b).isoformat())
    run(steps)
