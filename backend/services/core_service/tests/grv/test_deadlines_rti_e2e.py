"""
End-to-end tests of deadlines and Right to Information (Module 3, SRS GRV-FR-015 and 020 to 024), one test per process, against a
fresh database. The app starts once; each test makes its own complaints and applications through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_deadlines_rti_e2e.py -q
"""
import datetime

from test_closure_e2e import file, fix, run, step  # noqa: F401  (run is the fixture that starts the app)
from test_grv_e2e import CITIZEN, COMMISSIONER, EE, G, HEALTH, NODAL, SANITARY, backdate


def hours_ago(hours):
    """A moment that many hours ago (negative: still to come), as the database keeps it."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=hours)


async def put(api, path, body, user, expect=200):
    r = await api.c.put(G + path, headers=api.h(user), json=body)
    assert r.status_code == expect, f"PUT {path} as {user} -> {r.status_code}: {r.text}"
    return r.json()


async def inbox(api, no, template):
    told = await api.get("/notifications", NODAL, search=no, limit=100)
    return [n for n in told["items"] if n["template"] == template]


def test_reminder_before_the_time_limit(run):  # GRV-FR-015
    async def steps(api):
        no = await file(api, "Garbage heap at the corner of the vegetable market.")  # 24 hours to fix
        await api.post("/jobs/run", {}, NODAL)
        assert not await inbox(api, no, "DUE_SOON")  # most of the time is still left
        await backdate(no, created_at=hours_ago(19), sla_due_at=hours_ago(-5))  # 5 of 24 hours left: under a quarter
        assert (await api.post("/jobs/run", {}, NODAL))["reminded"] >= 1
        assert [n["recipient"] for n in await inbox(api, no, "DUE_SOON")] == [SANITARY]
        await api.post("/jobs/run", {}, NODAL)
        assert len(await inbox(api, no, "DUE_SOON")) == 1  # reminded once
        # the rule is the city's to change, and does not take the place of moving a late complaint up
        await put(api, "/settings/reminder", {"value": {"sharePercent": 25}}, NODAL, expect=400)
        await backdate(no, created_at=hours_ago(30), sla_due_at=hours_ago(6))
        await api.post("/jobs/run", {}, NODAL)
        assert (await api.get(f"/tickets/{no}", NODAL))["escalationLevel"] >= 1
    run(steps)


def test_services_guarantee_law(run):  # GRV-FR-015
    async def steps(api):
        old = await file(api, "Garbage not lifted from the lane behind the school.")
        assert (await api.get(f"/tickets/{old}", NODAL))["guarantee"] is None  # no law, nothing to track
        assert (await api.get("/guarantee/summary", NODAL))["law"]["inForce"] is False

        # ---- the grievance cell names the law and what it covers ----
        law = {"inForce": True, "law": "", "fromDate": ""}
        await put(api, "/settings/guarantee", {"value": law}, NODAL, expect=400)
        await put(api, "/settings/guarantee", {"value": {**law, "law": "Test Services Act"}}, NODAL, expect=400)
        await put(api, "/settings/guarantee", {"value": {**law, "law": "Test Services Act", "fromDate": "1 April"}}, NODAL, expect=400)
        start = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        await put(api, "/settings/guarantee", {"value": {"inForce": True, "law": "Test Services Act", "fromDate": start}}, NODAL)
        terms = {"days": 3, "penaltyPerDay": "250.50", "penaltyMax": "1000"}
        await put(api, "/guarantee/services/GARBAGE", terms, HEALTH, expect=403)
        await put(api, "/guarantee/services/NOTHING", terms, NODAL, expect=404)
        await put(api, "/guarantee/services/GARBAGE", {**terms, "penaltyMax": "100"}, NODAL, expect=400)
        await put(api, "/guarantee/services/GARBAGE", {**terms, "penaltyPerDay": "1.234"}, NODAL, expect=422)
        saved = await put(api, "/guarantee/services/GARBAGE", terms, NODAL)
        assert saved["covered"] and saved["penaltyPerDay"] == 250.5
        listed = await api.get("/guarantee/services", NODAL, covered=True)
        assert [s["categoryCode"] for s in listed["items"]] == ["GARBAGE"]
        assert (await api.get("/guarantee/services", NODAL, search="garbage"))["total"] == 1
        await api.get("/guarantee/cases", CITIZEN, expect=403)

        # ---- a complaint past the law's limit: the days and the penalty are counted while it is open ----
        no = await file(api, "Garbage dumped in front of the primary health centre.")
        seen = (await api.get(f"/tickets/{no}", CITIZEN))["guarantee"]
        assert seen["law"] == "Test Services Act" and not seen["late"] and "penalty" not in seen
        await backdate(no, created_at=hours_ago(24 * 5 - 12))  # four and a half days ago: one and a half past the limit of three
        assert (await api.post("/jobs/run", {}, NODAL))["pastLaw"] >= 1
        case = (await api.get("/guarantee/cases", NODAL, search=no))["items"][0]
        assert (case["status"], case["daysLate"], case["penalty"]) == ("RUNNING", 2, 501.0)
        await api.post("/jobs/run", {}, NODAL)
        assert (await api.get("/guarantee/cases", NODAL, search=no))["total"] == 1
        assert [n["recipient"] for n in await inbox(api, no, "PAST_LAW")] == [SANITARY]
        assert not step(await api.get(f"/tickets/{no}", CITIZEN), "PAST_LAW")  # between staff
        await api.post(f"/guarantee/cases/{case['id']}/decide", {"decision": "IMPOSED"}, NODAL, expect=409)  # still open

        # ---- fixed: the count stops, and someone else decides ----
        await fix(api, no)
        case = (await api.get("/guarantee/cases", NODAL, search=no, view="to_decide"))["items"][0]
        assert case["canDecide"] and case["finishedAt"] and case["officerName"]
        url = f"/guarantee/cases/{case['id']}/decide"
        await api.post(url, {"decision": "IMPOSED"}, HEALTH, expect=403)
        await api.post(url, {"decision": "IMPOSED", "amount": "600"}, COMMISSIONER, expect=400)  # more than the law's amount
        await api.post(url, {"decision": "IMPOSED", "amount": "100"}, COMMISSIONER, expect=400)  # less, without a reason
        await api.post(url, {"decision": "WAIVED", "reason": "no"}, COMMISSIONER, expect=400)
        done = await api.post(url, {"decision": "IMPOSED", "amount": "250.50", "reason": "The vehicle was in repair for a day", "orderRef": "C/118/2026"},
                              COMMISSIONER)
        assert done["status"] == "IMPOSED" and done["decidedAmount"] == 250.5 and not done["canDecide"]
        await api.post(url, {"decision": "WAIVED", "reason": "Changed my mind about it"}, COMMISSIONER, expect=409)
        assert [n["recipient"] for n in await inbox(api, no, "LAW_PENALTY")] == [SANITARY]
        assert (await api.get("/guarantee/summary", NODAL))["imposedAmount"] == 250.5

        # ---- late when it is fixed, before the timed work saw it; and the most a penalty can reach ----
        late = await file(api, "Garbage heap beside the ration shop since last week.")
        await backdate(late, created_at=hours_ago(24 * 20))
        await fix(api, late)
        case = (await api.get("/guarantee/cases", NODAL, search=late))["items"][0]
        # 17 days and a few seconds past the limit: the part of a day counts; the penalty stops at the law's most
        assert (case["status"], case["daysLate"], case["penalty"]) == ("TO_DECIDE", 18, 1000.0)
        # reopened: the law's clock starts again for the new round, and the first round stays to be decided
        await api.post(f"/tickets/{late}/reopen", {"reason": "It is back again the next morning"}, CITIZEN)
        again = (await api.get(f"/tickets/{late}", CITIZEN))["guarantee"]
        assert not again["late"]
        # joined to another complaint: nothing to decide on this one
        twin = await file(api, "Garbage heap beside the ration shop, second report.")
        await backdate(twin, created_at=hours_ago(24 * 6))
        await api.post("/jobs/run", {}, NODAL)
        await api.act(twin, NODAL, action="MERGE", intoTicketNo=late)
        assert (await api.get("/guarantee/cases", NODAL, search=twin))["items"][0]["status"] == "WITHDRAWN"
        # an officer sees their own department's only
        assert (await api.get("/guarantee/cases", HEALTH))["total"] >= 2
        assert (await api.get("/guarantee/cases", EE))["total"] == 0
        assert (await api.get("/dashboard/work", COMMISSIONER))["guarantee"]["count"] >= 1
        await put(api, "/settings/guarantee", {"value": {"inForce": False, "law": "Test Services Act", "fromDate": start}}, NODAL)
    run(steps)
