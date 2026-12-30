"""Asking, deciding, keeping aside, giving, using and bringing back; Water's complaint beside it (SRS INV-FR-004, 008; interface I-14)."""
from inv_kit import ACCOUNTS, COMMISSIONER, CREW, KEEPER, OFFICER, W, WATER, adds_up, change, d, day, key, nightly, rows, run, today  # noqa: F401, I001  (first: it chooses the test database)
import asyncio

from app.db.inv_models import InvHold, InvRequest
import datetime


async def _complaint(api):
    out = await api.post("/complaints", WATER, {"complaintType": "LEAK", "source": "COUNTER", "description": "Pipe burst beside the temple", "address": "Hunter Road", "complainantName": "K. Latha", "complainantMobile": "9000000111", "latitude": 17.998, "longitude": 79.563,
                                                "wardId": (await api.get("/options"))["wards"][0]["id"]}, base=W)
    return out["complaintNo"]


def test_from_a_complaint_to_the_books(run):  # noqa: F811
    async def steps(api):
        await api.stock(("PIPE160", 40, "18600.00", {"bin": "A1"}), ("COUP110", 9, "864.00"), ("CLAMP110", 5, "3700.00"))
        await api.stock(("PIPE160", 25, "11625.00"), store="WGL")
        c = await _complaint(api)
        tap = key()
        body = {"jobType": "WATER_COMPLAINT", "jobRef": c, "clientKey": tap, "note": "Two breaks"}
        no = await api.ask(("PIPE160", 12), ("COUP110", 4), user=CREW, **body)
        assert await api.ask(("PIPE160", 12), ("COUP110", 4), user=CREW, **body) == no  # the same tap twice
        # the crew sees its own; the storekeeper cannot decide; the crew's officer can
        assert (await api.get("/requests", CREW, view="mine"))["total"] == 1
        await api.post(f"/requests/{no}/decide", KEEPER, {"approve": True}, 403)
        await api.post(f"/requests/{no}/decide", OFFICER, {"approve": True}, 403)  # not this department's officer
        await api.post(f"/requests/{no}/decide", WATER, {"approve": True, "lines": [{"lineNo": 1, "quantity": "13"}]}, 400)
        assert (await api.approve(no, WATER))["state"] == "READY"
        r = await api.get(f"/requests/{no}", KEEPER)
        assert r["may"]["give"] and [h["store"] for h in r["lines"][0]["held"]] == ["CEN"] and r["steps"][3]["state"] == "now"
        assert await api.free("PIPE160", "CEN") == 28 and d((await api.get("/items/PIPE160"))["held"]) == 65
        # given by the storekeeper in two trips
        first = await api.give(no, (1, 8), (2, 4))
        assert (await api.get(f"/requests/{no}", CREW))["state"] == "READY"
        assert "still to be given" in (await api.post(f"/requests/{no}/give", KEEPER, {"store": "CEN", "givenTo": "M. Suresh", "lines": [{"lineNo": 1, "quantity": "5"}]}, 400))["detail"]
        second = await api.give(no, (1, 4))
        r = await api.get(f"/requests/{no}", WATER)
        assert r["state"] == "GIVEN" and d(r["cost"]) == d("5580.00") + d("384.00") and not await rows(InvHold, InvHold.request_no == no)
        # the complaint's own list has it, and cannot be edited there
        job = await api.call("GET", f"/complaints/{c}", WATER, base=W)
        assert sorted((m["item"], m["quantity"], m["slipNo"]) for m in job["materials"]) == sorted([("Coupling, 110 mm", "4", first), ("HDPE pipe, 160 mm", "8", first), ("HDPE pipe, 160 mm", "4", second)]), job["materials"]
        line = next(m for m in job["materials"] if m["quantity"] == "8")
        assert "came from the stores" in (await api.call("DELETE", f"/complaints/{c}/materials/{line['id']}", WATER, expect=400, base=W))["detail"]
        # used and brought back; what is left is listed at the job
        slip = await api.get(f"/slips/{first}", CREW)
        pipe = next(x for x in slip["lines"] if x["item"] == "PIPE160")
        await api.post(f"/slips/{first}/used", CREW, {"lines": [{"lineId": pipe["id"], "quantity": "5"}]})
        await api.post(f"/slips/{first}/return", CREW, {"lines": [{"lineId": pipe["id"], "quantity": "2"}]}, 403)
        await api.post(f"/slips/{first}/return", KEEPER, {"lines": [{"lineId": pipe["id"], "quantity": "4"}]}, 400)
        await api.post(f"/slips/{first}/return", KEEPER, {"lines": [{"lineId": pipe["id"], "quantity": "2"}]})
        at = next(x for x in (await api.get("/at-jobs", KEEPER, search="PIPE160"))["items"] if x["jobRef"] == c)
        assert (d(at["given"]), d(at["used"]), d(at["returned"]), d(at["out"])) == (12, 5, 2, 5)
        job = await api.call("GET", f"/complaints/{c}", WATER, base=W)
        assert sorted(m["quantity"] for m in job["materials"]) == ["4", "4", "6"]
        # a damaged one comes back but is not given out again
        await api.post(f"/slips/{first}/return", KEEPER, {"lines": [{"lineId": pipe["id"], "quantity": "1", "damaged": True}]})
        assert d((await api.get("/items/PIPE160"))["held"]) == 56 and await api.free("PIPE160") == 55
        assert (await api.get(f"/jobs/WATER_COMPLAINT/{c}", CREW))["requests"][0]["requestNo"] == no
        await adds_up()
    run(steps)


def test_who_decides_and_what_waits(run):  # noqa: F811
    async def steps(api):
        # above the officer's limit it is the Commissioner's; nobody decides on their own
        big = await api.ask(("VALVE100", 5), user=CREW)  # 27,000
        assert (await api.get(f"/requests/{big}", CREW))["needs"] == "COMMISSIONER"
        assert "Commissioner" in (await api.post(f"/requests/{big}/decide", WATER, {"approve": True}, 403))["detail"]
        assert (await api.approve(big))["state"] == "WAITING"
        mine = await api.ask(("COUP110", 1))
        assert "someone else" in (await api.post(f"/requests/{mine}/decide", WATER, {"approve": True}, 403))["detail"]
        assert "Say why" in str(await api.post(f"/requests/{mine}/decide", COMMISSIONER, {"approve": False}, 422))
        await api.post(f"/requests/{mine}/decide", COMMISSIONER, {"approve": False, "note": "Use what is on the vehicle"})
        assert (await api.get(f"/requests/{mine}", WATER))["steps"][1]["name"] == "Refused"
        await api.ask(("COUP110", 1), user=CREW, department="LIGHTING", expect=403)
        await api.ask(("COUP110", 1), ("coup110", 2), expect=400)
        await api.ask(("COUP110", 1), neededBy=day(-1), expect=400)
        # two wait for the same thing: the urgent one gets it first when stock comes in
        a, b = await api.ask(("METER15", 6), user=CREW), await api.ask(("METER15", 6), user=CREW, urgent=True)
        for no in (a, b):
            assert (await api.approve(no, WATER))["state"] == "WAITING"
        await api.stock(("METER15", 8, "8960.00"), store="KZP")
        assert [(await api.get(f"/requests/{no}", OFFICER))["state"] for no in (a, b)] == ["PART", "READY"]
        # the storekeeper of other stores does not see what is kept aside in Kazipet
        assert (await api.get("/requests", KEEPER, item="METER15"))["total"] == 0 and (await api.get("/requests", OFFICER, item="METER15", view="give"))["total"] == 2
        # someone else asks for what is kept aside: they have to wait
        c = await api.ask(("METER15", 1), user=CREW)
        assert (await api.approve(c, WATER))["state"] == "WAITING"
        assert "kept aside for others" in (await api.post(f"/requests/{c}/give", OFFICER, {"store": "KZP", "givenTo": "Anyone", "lines": [{"lineNo": 1, "quantity": "1"}]}, 409))["detail"]
        # called off: the next in line gets it
        await api.post(f"/requests/{b}/cancel", CREW, {"reason": "Another crew did it"})
        assert [(await api.get(f"/requests/{no}", OFFICER))["state"] for no in (a, b, c)] == ["READY", "CANCELLED", "READY"]
        await adds_up()
    run(steps)


def test_two_people_take_the_last(run):  # noqa: F811
    """The last five, promised to nobody and asked for twice at the same moment: one gets them, the other waits. Nothing goes below nothing."""
    async def steps(api):
        await api.stock(("SEAL40", 5, "6250.00"))
        a, b = await api.ask(("SEAL40", 5), user=CREW), await api.ask(("SEAL40", 5), user=CREW)
        await asyncio.gather(api.approve(a, WATER), api.approve(b, WATER))
        states = sorted([(await api.get(f"/requests/{no}", OFFICER))["state"] for no in (a, b)])
        assert states == ["READY", "WAITING"], states
        ready = a if (await api.get(f"/requests/{a}", OFFICER))["state"] == "READY" else b
        out = await asyncio.gather(*[api.c.post(f"/api/v1/inv/requests/{ready}/give", headers=await api.head(KEEPER), json={"store": "CEN", "givenTo": "M. Suresh", "lines": [{"lineNo": 1, "quantity": "5"}]}) for _ in range(2)])
        assert sorted(r.status_code for r in out)[0] == 201 and sorted(r.status_code for r in out)[1] in (400, 409), [r.text for r in out]
        assert d((await api.get("/items/SEAL40"))["held"]) == 0
        await adds_up()
    run(steps)


def test_kept_aside_then_expired(run):  # noqa: F811
    """What was kept aside passes its last day: it is not given out, and the request looks for other stock by itself."""
    from app.db.inv_models import InvStock
    async def steps(api):  # noqa: E306
        await api.stock(("PHENYL", 4, "1140.00", {"expiresOn": day(3), "lotNo": "OLD"}), ("PHENYL", 6, "1710.00", {"expiresOn": day(200), "lotNo": "NEW"}))
        no = await api.ask(("PHENYL", 6), user=CREW, neededBy=day(5))
        assert (await api.approve(no, WATER))["state"] == "READY"
        await change(InvStock, InvStock.lot_no == "OLD", expires_on=today() - datetime.timedelta(days=1))
        assert (await nightly())["promises"] == 1
        slip = await api.give(no, (1, 6))
        assert [x["lotNo"] for x in (await api.get(f"/slips/{slip}"))["lines"]] == ["NEW"]
        # first to expire, first out
        await api.stock(("PHENYL", 5, "1425.00", {"expiresOn": day(90), "lotNo": "B"}), ("PHENYL", 5, "1425.00", {"expiresOn": day(40), "lotNo": "A"}))
        no = await api.ask(("PHENYL", 7), user=CREW)
        await api.approve(no, WATER)
        slip = await api.give(no, (1, 7))
        assert {x["lotNo"]: d(x["quantity"]) for x in (await api.get(f"/slips/{slip}"))["lines"]} == {"A": 5, "B": 2}
        await adds_up()
    run(steps)


def test_lists(run):  # noqa: F811
    async def steps(api):
        got = await api.get("/requests", OFFICER, view="all", limit=2)
        assert len(got["items"]) == 2 and got["total"] == got["counts"]["all"] >= 8
        assert (await api.get("/requests", WATER, view="decide"))["total"] == 0
        await change(InvRequest, InvRequest.state == "WAITING", needed_by=today() - datetime.timedelta(days=2))
        assert any(x["late"] for x in (await api.get("/requests", OFFICER, view="buy"))["items"])
        assert (await api.get("/slips", KEEPER, view="today"))["total"] >= 5 and (await api.get("/slips", KEEPER, search="HDPE", view="out"))["total"] >= 1
        assert (await api.get("/moves", KEEPER, item="PIPE160"))["total"] == 6
        assert (await api.get("/scan", KEEPER, code=got["items"][0]["requestNo"]))["kind"] == "REQUEST"
        queue = {q["view"] for q in (await api.get("/home", KEEPER))["queues"] if q["page"] == "requests"}
        assert queue <= {"give", "open", "decide"}
        await api.get("/home", CREW, 403)
        assert (await api.get("/messages", OFFICER, search="kept aside"))["total"] >= 3
    run(steps)
