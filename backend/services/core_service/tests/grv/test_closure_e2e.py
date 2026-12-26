"""
End-to-end tests of closing a complaint properly (Module 3, SRS GRV-FR-012, 016, 017, 018 and 019), one test per process,
against a fresh database. The app starts once; each test files its own complaints through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_closure_e2e.py -q
"""
import asyncio
import datetime

import httpx
import pytest

# sets the throwaway database and storage before the app is imported
from test_grv_e2e import (  # noqa: E402
    AE_ROADS, ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, PNG, SANITARY, WARD14, Api, app, backdate,
)

LAT, LNG = WARD14


@pytest.fixture(scope="module")
def run():
    """Runs a test's steps against one started app: run(steps) where steps is an async function taking the API client."""
    with asyncio.Runner() as runner:
        async def start():
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120)
            api = Api(client)
            for u in (NODAL, CALL, HEALTH, SANITARY, EE, AE_ROADS, COMMISSIONER, CSC, CITIZEN, ANITHA):
                await api.login(u)
            return lifespan, client, api

        async def stop(lifespan, client):
            await client.aclose()
            await lifespan.__aexit__(None, None, None)

        lifespan, client, api = runner.run(start())
        yield lambda steps: runner.run(steps(api))
        runner.run(stop(lifespan, client))


async def file(api, text, user=CITIZEN, **extra):
    """A new complaint in ward 14, by default the citizen's own garbage complaint with its place on the map."""
    body = {"categoryCode": "GARBAGE", "description": text, "latitude": LAT, "longitude": LNG, **extra}
    return (await api.post("/tickets", {k: v for k, v in body.items() if v is not None}, user))["ticketNo"]


async def photo(api, user):
    r = await api.c.post(G + "/uploads", headers=api.h(user), files={"file": ("p.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    return r.json()["ref"]


AT = {"latitude": LAT, "longitude": LNG}


async def fix(api, no, worker=SANITARY, remark="Heap cleared and the spot limed"):
    """Works a complaint through to fixed, with both photos taken at the place."""
    ref = await photo(api, worker)
    await api.act(no, worker, action="START", photoRef=ref, **AT)
    await api.act(no, worker, action="RESOLVE", remark=remark, photoRef=ref, **AT)


def step(ticket, action):
    return [e for e in ticket["timeline"] if e["action"] == action]


def test_reassigning_needs_a_reason(run):  # GRV-FR-012
    async def steps(api):
        no = await file(api, "Garbage heap behind the bus shelter, three days now.")
        assert (await api.get(f"/tickets/{no}", HEALTH))["assignedTo"] == SANITARY  # the first hand-over is automatic
        refused = await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=HEALTH)
        assert "why" in refused["detail"].lower()
        await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=HEALTH, remark="  no ")
        await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=SANITARY, remark="He already has this one")
        await api.act(no, SANITARY, expect=403, action="ASSIGN", assignTo=HEALTH, remark="Too much on my list today")
        await api.act(no, HEALTH, action="ASSIGN", assignTo=HEALTH, remark="Mallesh is on leave today")
        seen = await api.get(f"/tickets/{no}", NODAL)
        assert seen["assignedTo"] == HEALTH and step(seen, "REASSIGNED")[0]["remark"].endswith("Mallesh is on leave today")
        told = await api.get("/notifications", NODAL, search=no, limit=100)
        assert SANITARY in [n["recipient"] for n in told["items"] if n["template"] == "REASSIGNED"]  # the one who had it hears
        # the citizen sees that it changed hands, not the reason
        public = step(await api.get(f"/tickets/{no}", CITIZEN), "REASSIGNED")
        assert public and public[0]["remark"] is None
        # sending it to another department and closing it without action need a reason too
        await api.act(no, HEALTH, expect=400, action="TRANSFER", departmentCode="ENGINEERING")
        await api.act(no, NODAL, expect=400, action="REJECT")
    run(steps)


def test_photos_before_and_after_at_the_place(run):  # GRV-FR-016
    async def steps(api):
        no = await file(api, "Garbage dumped beside the community hall gate.")
        before, after = await photo(api, SANITARY), await photo(api, SANITARY)
        at = {"latitude": LAT + 0.0003, "longitude": LNG}  # about 33 m away
        far = {"latitude": LAT + 0.0045, "longitude": LNG}  # about 500 m away
        start = await api.get(f"/tickets/{no}", SANITARY)
        assert start["proof"]["needsBefore"] and start["can"]["start"] and not start["can"]["resolve"]
        # nothing can be marked fixed before there is a photo from before the work
        await api.act(no, SANITARY, expect=400, action="RESOLVE", remark="Heap cleared", photoRef=after, **at)
        await api.act(no, SANITARY, expect=400, action="START", photoRef=before)  # no location
        away = await api.act(no, SANITARY, expect=400, action="START", photoRef=before, **far)
        assert "500 m" in away["detail"] or "501 m" in away["detail"], away
        old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2)).isoformat()
        assert "older" in (await api.act(no, SANITARY, expect=400, action="START", photoRef=before, photoTakenAt=old, **at))["detail"]
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        await api.act(no, SANITARY, action="START", photoRef=before, photoTakenAt=now, **at)
        assert (await api.get(f"/tickets/{no}", SANITARY))["can"]["resolve"]
        # closing from outside the radius is blocked, for the officer too
        await api.act(no, SANITARY, expect=400, action="RESOLVE", remark="Heap cleared", photoRef=after, **far)
        await api.act(no, HEALTH, expect=400, action="RESOLVE", remark="Heap cleared", photoRef=after, **far)
        assert (await api.get(f"/tickets/{no}", SANITARY))["status"] == "IN_PROGRESS"
        await api.act(no, SANITARY, action="RESOLVE", remark="Heap cleared", photoRef=after, photoTakenAt=now, **at)
        done = await api.get(f"/tickets/{no}", NODAL)
        assert [(e["stage"], e["photoRef"]) for e in done["evidence"]] == [("BEFORE", before), ("AFTER", after)]
        assert all(30 < e["distanceM"] < 37 and e["takenAt"] and e["addedByName"] == "G. Mallesh" for e in done["evidence"])
        public = (await api.get(f"/tickets/{no}", CITIZEN))["evidence"]
        assert len(public) == 2 and "latitude" not in public[0] and "addedByName" not in public[0]

        # the citizen pinned the wrong spot: the officer corrects it, the field person cannot
        lost = await file(api, "Garbage lying near the old cinema hall road.", latitude=LAT + 0.0045)
        await api.act(lost, SANITARY, expect=400, action="START", photoRef=before, **at)
        await api.act(lost, SANITARY, expect=403, action="SET_PLACE", remark="It is by the hall", **at)
        await api.act(lost, HEALTH, expect=400, action="SET_PLACE", **at)  # why?
        await api.act(lost, HEALTH, action="SET_PLACE", remark="Citizen says it is by the hall gate", **at)
        await api.act(lost, SANITARY, action="START", photoRef=before, **at)
        assert not step(await api.get(f"/tickets/{lost}", CITIZEN), "PLACE_CORRECTED")

        # only a ward was given: the photo after must be taken where the photo before was
        ward = (await api.get(f"/tickets/{no}", NODAL))["wardId"]
        phoned = await file(api, "Garbage not lifted from the corner for two days.", CSC, channel="WALK_IN", complainantName="K. Uma",
                            mobile="9000099011", wardId=ward, latitude=None, longitude=None)
        await api.act(phoned, SANITARY, action="START", photoRef=before, **at)
        await api.act(phoned, SANITARY, expect=400, action="RESOLVE", remark="Corner cleared", photoRef=after, **far)
        await api.act(phoned, SANITARY, action="RESOLVE", remark="Corner cleared", photoRef=after, **at)

        # a wrong tax bill is settled at a desk: the result is attached, with no place to stand at
        await api.put("/settings/handoff.modules", {"value": {"WTR": True, "PTX": False, "UCH": True, "TPL": True}}, NODAL)  # worked on in this module here
        bill = await file(api, "Property tax bill shows double the real area.", categoryCode="TAX_BILL")
        await api.act(bill, NODAL, action="START")
        await api.act(bill, NODAL, action="RESOLVE", remark="Bill corrected", photoRef=await photo(api, NODAL))
        assert (await api.get(f"/tickets/{bill}", NODAL))["status"] == "RESOLVED"
        # the list of desk kinds and the distance are the grievance cell's to change
        keys = {s["key"]: s["value"] for s in await api.get("/settings", NODAL)}
        assert keys["evidence"] == {"radiusM": 100} and "TAX_BILL" in keys["evidence.officeKinds"]
        await api.put("/settings/evidence", {"value": {"radiusM": 1000}}, NODAL)
        wide = await file(api, "Garbage bags left at the school wall since Monday.")
        await api.act(wide, SANITARY, action="START", photoRef=before, **far)
        await api.put("/settings/evidence", {"value": {"radiusM": 100}}, NODAL)
    run(steps)


def test_the_citizen_confirms_and_says_how_happy(run):  # GRV-FR-017
    async def steps(api):
        before = await api.get("/dashboard", NODAL, days=30)
        ends = {}
        for level in ("HAPPY", "NEUTRAL", "UNHAPPY"):
            no = await file(api, f"Garbage at the corner shop, to be answered {level.lower()}.")
            await api.post(f"/tickets/{no}/feedback", {"level": level}, CITIZEN, expect=400)  # nothing to confirm yet
            await fix(api, no)
            mine = await api.get(f"/tickets/{no}", CITIZEN)
            assert mine["canRate"] and mine["can"]["rate"] and mine["can"]["reopen"]
            await api.post(f"/tickets/{no}/feedback", {"level": "ECSTATIC"}, CITIZEN, expect=422)
            await api.post(f"/tickets/{no}/feedback", {"rating": 5}, CITIZEN, expect=422)  # stars are gone
            await api.post(f"/tickets/{no}/feedback", {"level": level, "comment": "As I said"}, CITIZEN)
            ends[level] = await api.get(f"/tickets/{no}", NODAL)
            assert ends[level]["happiness"] == level and ends[level]["closeReason"] == "RATED"
            assert step(ends[level], "RATED")[0]["remark"] == f"{level.capitalize()}: As I said"
        # an unhappy citizen's complaint always goes for a quality check
        assert ends["UNHAPPY"]["auditStatus"] == "DUE"

        # the call centre records the answer of someone who phoned in; another citizen cannot
        no = await file(api, "Garbage by the milk booth, caller will confirm by phone.", CALL, channel="CALL_CENTRE",
                        complainantName="B. Swapna", mobile="9000099012")
        await fix(api, no)
        await api.post(f"/tickets/{no}/feedback", {"level": "HAPPY"}, ANITHA, expect=404)
        await api.post(f"/tickets/{no}/feedback", {"level": "HAPPY"}, CALL)

        # no answer within the window: closed without feedback
        quiet = await file(api, "Garbage near the lane end, nobody will answer this one.")
        await fix(api, quiet)
        await api.post("/jobs/run", {}, NODAL)
        assert (await api.get(f"/tickets/{quiet}", CITIZEN))["status"] == "RESOLVED"  # still within the window
        await backdate(quiet, resolved_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(days=8))
        await api.post("/jobs/run", {}, NODAL)
        shut = await api.get(f"/tickets/{quiet}", CITIZEN)
        assert (shut["status"], shut["closeReason"], shut["happiness"]) == ("CLOSED", "NO_RESPONSE", None)
        assert step(shut, "CLOSED")[0]["remark"].startswith("Closed without feedback")

        after = await api.get("/dashboard", NODAL, days=30)
        gained = {r["level"]: r["count"] - b["count"] for r, b in zip(after["ratings"], before["ratings"])}
        assert gained == {"HAPPY": 2, "NEUTRAL": 1, "UNHAPPY": 1}
        f = after["figures"]
        assert f["noFeedback"] == before["figures"]["noFeedback"] + 1 and "avgRating" not in f
        assert f["happyPct"] == round(100 * after["ratings"][0]["count"] / f["ratedCount"])
    run(steps)


def test_reopening_goes_to_a_higher_level(run):  # GRV-FR-018
    async def steps(api):
        ago = lambda days: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(days=days)
        no = await file(api, "Garbage pile by the ration shop, comes back every time.")
        await api.post(f"/tickets/{no}/reopen", {"reason": "It is still there"}, CITIZEN, expect=400)  # still open
        await fix(api, no)
        await api.post(f"/tickets/{no}/reopen", {"reason": "no"}, CITIZEN, expect=422)
        await api.post(f"/tickets/{no}/reopen", {"reason": "Half the pile is still there"}, CITIZEN)
        # the field person closed it, so it goes to the department's officer
        one = await api.get(f"/tickets/{no}", NODAL)
        assert (one["status"], one["assignedTo"], one["escalatedTo"], one["reopenCount"]) == ("REOPENED", HEALTH, None, 1)
        assert one["resolvedAt"] is None and one["hoursLeft"] > 0 and not one["reopenedOften"]
        assert step(one, "MOVED_UP")[0]["internal"] and not step(await api.get(f"/tickets/{no}", CITIZEN), "MOVED_UP")

        # the officer hands it back to the field person, who closes it again: this time it still goes higher than before
        await api.act(no, HEALTH, action="ASSIGN", assignTo=SANITARY, remark="Clear all of it this time")
        await fix(api, no)
        await api.post(f"/tickets/{no}/reopen", {"reason": "The pile is back again"}, CITIZEN)
        two = await api.get(f"/tickets/{no}", NODAL)
        assert (two["assignedTo"], two["escalatedTo"], two["reopenedOften"]) == (NODAL, None, True)
        # a third time: the Commissioner oversees it, the grievance cell still does the work
        await fix(api, no, NODAL)
        await api.post(f"/tickets/{no}/reopen", {"reason": "Not cleared at all"}, CITIZEN)
        three = await api.get(f"/tickets/{no}", COMMISSIONER)
        assert (three["assignedTo"], three["escalatedTo"], three["escalationLevel"]) == (NODAL, COMMISSIONER, 3)
        # each round keeps its own photos, and needs its own
        assert {e["round"] for e in three["evidence"]} == {0, 1, 2}
        assert (await api.get(f"/tickets/{no}", NODAL))["proof"]["needsBefore"]

        # flagged: in the list, on the home page, and in a message to the grievance cell
        listed = await api.get("/tickets", NODAL, reopened="true", limit=100)
        assert no in [t["ticketNo"] for t in listed["items"]] and all(t["reopenCount"] >= 2 for t in listed["items"])
        assert (await api.get("/dashboard/work", NODAL))["reopened"]["count"] >= 1
        flags = (await api.get("/notifications", NODAL, search=no, limit=100))["items"]
        assert any(n["template"] == "REOPEN_FLAG" and "reopened 2 times" in n["messageEn"] for n in flags), flags

        # a late reopened complaint moves up from where it is, never back down
        late = await file(api, "Garbage by the pump house, reopened once and then late.")
        await fix(api, late)
        await api.post(f"/tickets/{late}/reopen", {"reason": "They cleared the wrong side"}, CITIZEN)
        await fix(api, late, HEALTH)
        await api.post(f"/tickets/{late}/reopen", {"reason": "Wrong side again"}, CITIZEN)
        await backdate(late, sla_due_at=ago(30))
        await api.post("/jobs/run", {}, NODAL)
        up = await api.get(f"/tickets/{late}", NODAL)
        assert (up["assignedTo"], up["escalatedTo"]) == (NODAL, COMMISSIONER)

        # turned down: the citizen can ask again, and it goes above the person who turned it down
        no2 = await file(api, "Garbage on the state highway side, near the toll.")
        await api.act(no2, NODAL, action="REJECT", remark="The highway authority clears that stretch")
        assert (await api.get(f"/tickets/{no2}", CITIZEN))["canReopen"]
        await api.post(f"/tickets/{no2}/reopen", {"reason": "It is on our street, not the highway"}, CITIZEN)
        again = await api.get(f"/tickets/{no2}", NODAL)
        assert (again["status"], again["assignedTo"], again["escalatedTo"]) == ("REOPENED", NODAL, COMMISSIONER)

        # outside the window it cannot be reopened
        old = await file(api, "Garbage near the old well, fixed two weeks ago.")
        await fix(api, old)
        await backdate(old, resolved_at=ago(8))
        assert not (await api.get(f"/tickets/{old}", CITIZEN))["can"]["reopen"]
        assert "within 7 days" in (await api.post(f"/tickets/{old}/reopen", {"reason": "It is dirty again"}, CITIZEN, expect=400))["detail"]
    run(steps)


def test_random_sample_is_checked_and_scored(run):  # GRV-FR-019
    async def steps(api):
        from app.api.v1.grv.quality import draw_last_month, month_start
        from app.db.grv_models import GrvAuditDraw
        from app.db.session import AsyncSessionLocal
        from sqlalchemy import delete, select

        # nine complaints closed last month in ward 14, all the sanitary inspector's work; one with an unhappy citizen
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        last_month = month_start(now, 1) + datetime.timedelta(days=10)
        closed = []
        for i in range(9):
            no = await file(api, f"Garbage heap number {i} on the sampling round, ward fourteen.")
            await fix(api, no)
            await api.post(f"/tickets/{no}/feedback", {"level": "UNHAPPY" if i == 0 else "HAPPY"}, CITIZEN)
            await backdate(no, closed_at=last_month)
            closed.append(no)
        assert (await api.get(f"/tickets/{closed[1]}", NODAL))["auditStatus"] is None  # fixing alone calls for no check
        await api.put("/settings/audit", {"value": {"samplePercent": 40, "sampleMinimum": 2}}, NODAL)
        async with AsyncSessionLocal() as s:  # the demo data drew last month's already; this test draws its own
            await s.execute(delete(GrvAuditDraw))
            await s.commit()
        ran = await api.post("/jobs/run", {}, NODAL)
        assert ran["sampled"] >= 4  # 40% of at least nine, rounded up
        assert (await api.post("/jobs/run", {}, NODAL))["sampled"] == 0  # once a month only
        async with AsyncSessionLocal() as s:
            assert await draw_last_month(s, "GWMC", "test") == 0
            draw = (await s.execute(select(GrvAuditDraw))).scalar_one()
            assert draw.month == last_month.strftime("%Y-%m") and draw.population >= 9
        due = [t["ticketNo"] for t in (await api.get("/tickets", NODAL, audit="DUE", limit=100))["items"]]
        assert closed[0] in due  # the unhappy one is checked whether picked or not

        # make the picks known, so the scores can be worked out by hand: four of ours, the unhappy one not among them
        import json
        async with AsyncSessionLocal() as s:
            from app.db.grv_models import GrvTicket
            ids = {t.ticket_no: t.id for t in (await s.execute(select(GrvTicket).where(GrvTicket.ticket_no.in_(closed)))).scalars()}
            draw = (await s.execute(select(GrvAuditDraw))).scalar_one()
            draw.picked_json = json.dumps([ids[n] for n in closed[1:5]])
            await s.commit()
        for no in closed:
            await backdate(no, audit_status="DUE" if no in closed[:5] else None)

        async def scores(by, key=None, user=NODAL, **q):
            rows = (await api.get("/quality/scores", user, by=by, limit=100, **q))["items"]
            return next((r for r in rows if r["key"] == key), None) if key else rows

        ward = (await api.get(f"/tickets/{closed[0]}", NODAL))["wardId"]
        was = {"officer": await scores("officer", SANITARY), "ward": await scores("ward", ward), "category": await scores("category", "GARBAGE")}

        # the checker can see the number to ring, only while the check is due; the field team never can
        asked = await api.get(f"/tickets/{closed[1]}", NODAL)
        assert "checkMobile" in asked and "checkMobile" not in await api.get(f"/tickets/{closed[1]}", SANITARY)
        await api.post(f"/tickets/{closed[1]}/audit", {"method": "CALL", "result": "PASSED", "remark": "Clean"}, SANITARY, expect=403)
        await api.post(f"/tickets/{closed[1]}/audit", {"method": "VISIT", "result": "NO_ANSWER"}, NODAL, expect=400)
        await api.post(f"/tickets/{closed[1]}/audit", {"method": "CALL", "result": "PASSED"}, NODAL, expect=400)  # what was found?
        await api.post(f"/tickets/{closed[1]}/audit", {"method": "CALL", "result": "NO_ANSWER"}, NODAL)
        assert (await api.get(f"/tickets/{closed[1]}", NODAL))["auditStatus"] == "DUE"  # tried again later
        await api.post(f"/tickets/{closed[1]}/audit", {"method": "CALL", "result": "PASSED", "remark": "Caller says it is clean"}, NODAL)
        assert "checkMobile" not in await api.get(f"/tickets/{closed[1]}", NODAL)
        for no in closed[2:4]:
            await api.post(f"/tickets/{no}/audit", {"method": "VISIT", "result": "PASSED", "remark": "Seen clean"}, COMMISSIONER)
        await api.post(f"/tickets/{closed[4]}/audit", {"method": "VISIT", "result": "FAILED", "remark": "Heap still there"}, COMMISSIONER)
        await api.post(f"/tickets/{closed[0]}/audit", {"method": "CALL", "result": "FAILED", "remark": "Citizen says never cleared"}, NODAL)
        failed = await api.get(f"/tickets/{closed[4]}", NODAL)
        assert (failed["status"], failed["auditStatus"], failed["assignedTo"]) == ("REOPENED", "FAILED", HEALTH)

        # the random sample is scored: 3 of 4 good; the unhappy citizen's check is counted apart
        for by, key in (("officer", SANITARY), ("ward", ward), ("category", "GARBAGE")):
            r, w = await scores(by, key), was[by] or {}
            gain = {k: r[k] - w.get(k, 0) for k in ("sampleChecked", "samplePassed", "otherChecked", "otherPassed", "reopened")}
            assert gain == {"sampleChecked": 4, "samplePassed": 3, "otherChecked": 1, "otherPassed": 0, "reopened": 2}, (by, gain)
            assert r["score"] == round(100 * r["samplePassed"] / r["sampleChecked"])
        officer = await scores("officer", SANITARY)
        assert officer["flagged"] and officer["nameEn"] == "G. Mallesh"  # three or more of theirs came back in this file's tests
        summary = await api.get("/quality/summary", NODAL)
        assert (summary["latest"]["picked"], summary["latest"]["checked"]) == (4, 4) and summary["noAnswer"] >= 1

        # work that failed is checked again once fixed, and that check is not part of the sample
        await fix(api, closed[4], HEALTH)
        assert (await api.get(f"/tickets/{closed[4]}", NODAL))["auditStatus"] == "DUE"
        await api.post(f"/tickets/{closed[4]}/audit", {"method": "VISIT", "result": "PASSED", "remark": "Now clean"}, NODAL)
        health = await scores("officer", HEALTH)
        assert health["otherPassed"] >= 1

        # search, paging, and who may look
        assert [r["key"] for r in await scores("officer", search="mallesh")] == [SANITARY]
        first = await api.get("/quality/scores", NODAL, by="category", limit=1)
        assert len(first["items"]) == 1 and first["total"] >= 1
        ee = await scores("category", user=EE)
        assert all(r["key"] != "GARBAGE" for r in ee)  # an officer sees their own departments only
        await api.get("/quality/scores", SANITARY, expect=403, by="officer")
        await api.get("/quality/scores", CITIZEN, expect=403, by="officer")
        await api.put("/settings/audit", {"value": {"samplePercent": 10, "sampleMinimum": 5}}, NODAL)
    run(steps)
