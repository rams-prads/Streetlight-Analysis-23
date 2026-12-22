"""
End-to-end tests of deadlines and Right to Information (Module 3, SRS GRV-FR-015 and 020 to 024), one test per process, against a
fresh database. The app starts once; each test makes its own complaints and applications through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_deadlines_rti_e2e.py -q
"""
import datetime

from test_closure_e2e import file, fix, run, step  # noqa: F401  (run is the fixture that starts the app)
from test_grv_e2e import ANITHA, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, SANITARY, backdate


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


APPELLATE = "addl.commissioner@gwmc.gov.in"
R = "/rti/applications"


async def ask(api, user=CSC, expect=201, **extra):
    """An RTI application taken at the counter, by default for the health unit with its fee in cash."""
    body = {"channel": "WALK_IN", "applicantName": "S. Farooq", "address": "Ward 14, Subedari, Hanamkonda", "mobile": "9000011103",
            "subject": "Garbage contract in ward 14", "information": "The garbage collection contract for ward 14 and the bills paid under it.",
            "unitCode": "HEALTH", "feeMode": "CASH", **extra}
    return await api.post(R, {k: v for k, v in body.items() if v is not None}, user, expect=expect)


async def act_rti(api, no, user, expect=200, **body):
    return await api.post(f"{R}/{no}/actions", body, user, expect=expect)


def day(n):
    """The date that many days ago, in India."""
    return (datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).date() - datetime.timedelta(days=n)).isoformat()


def days_between(start, end):
    a, b = (datetime.datetime.fromisoformat(x) for x in (start, end))
    return round((b - a).total_seconds() / 86400, 2)


async def move_back(model, days, *fields, **where):
    """Moves dates of rows of an RTI table back, as if time had passed."""
    from sqlalchemy import select
    from app.db import grv_models
    from app.db.session import AsyncSessionLocal
    M = getattr(grv_models, model)
    async with AsyncSessionLocal() as s:
        for row in (await s.execute(select(M).where(*[getattr(M, k) == v for k, v in where.items()]))).scalars().all():
            for f in fields:
                if getattr(row, f) is not None:
                    setattr(row, f, getattr(row, f) - datetime.timedelta(days=days))
        await s.commit()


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


def test_rti_state_portal_and_receipt_dates(run):  # GRV-FR-020
    async def steps(api):
        # ---- from the state's portal, with its own number and the fee paid there ----
        portal = {"channel": "STATE_PORTAL", "feeMode": "ONLINE"}
        await ask(api, **portal, expect=400)  # its number is needed
        await ask(api, **{**portal, "feeMode": "CASH"}, portalRegistrationNo="TSRTI/2026/00417", expect=400)
        a = await ask(api, **portal, portalRegistrationNo="tsrti/2026/00417", receivedOn=day(4))
        assert (a["channel"], a["portalRegistrationNo"], a["feeStatus"], a["feeMode"]) == ("STATE_PORTAL", "TSRTI/2026/00417", "PAID", "ONLINE")
        assert a["receivedAt"][:10] == day(4) and days_between(a["receivedAt"], a["dueAt"]) == 30  # counted from the day it came
        await ask(api, **portal, portalRegistrationNo="TSRTI/2026/00417", expect=409)  # not twice
        found = await api.get(R, NODAL, search="TSRTI/2026/00417", view="all")
        assert [x["rtiNo"] for x in found["items"]] == [a["rtiNo"]]
        exempt = await ask(api, channel="STATE_PORTAL", feeMode=None, isBpl=True, bplCardNo="WAP-1", portalRegistrationNo="TSRTI/2026/00418")
        assert exempt["feeStatus"] == "EXEMPT"

        # ---- the other time limits, and dates that cannot be right ----
        urgent = await ask(api, lifeLiberty=True)
        assert days_between(urgent["receivedAt"], urgent["dueAt"]) == 2
        await ask(api, channel="POST", feeMode="POSTAL_ORDER", feeReference="IPO 1", receivedOn=day(-1), expect=400)
        await ask(api, channel="POST", feeMode="POSTAL_ORDER", feeReference="IPO 1", receivedOn=day(90), expect=400)
        await ask(api, feeMode="ONLINE", feeReference="X", expect=400)  # nobody pays online at a counter
        posted = await ask(api, channel="POST", feeMode="POSTAL_ORDER", feeReference="IPO 1", receivedOn=day(7))
        assert posted["receivedAt"][:10] == day(7)
        # a citizen cannot say their own application came earlier
        own = await api.post(R, {"applicantName": "K. Anitha", "address": "H.No 5-9-21, Nakkalagutta, Hanamkonda", "mobile": "9100000103",
                                 "subject": "Fogging in ward 14", "information": "The dates mosquito fogging was done in ward 14 this year.",
                                 "receivedOn": day(20)}, ANITHA)
        assert own["feeStatus"] == "DUE" and own["receivedAt"] is None
    run(steps)


def test_rti_third_party_notice(run):  # GRV-FR-021
    async def steps(api):
        await api.login(APPELLATE)
        party = {"name": "Sri Sai Sanitation Services", "address": "H.No 1-2-3, Naimnagar, Hanamkonda", "mobile": "9000022201",
                 "information": "Your contract with the corporation and the bills paid to you."}
        a = await ask(api)
        no = a["rtiNo"]
        await api.post(f"{R}/{no}/third-parties", party, NODAL, expect=403)  # the PIO's to send
        d = await api.post(f"{R}/{no}/third-parties", party, HEALTH)
        t = d["thirdParties"][0]
        assert t["waiting"] and not t["noticeLate"] and days_between(t["noticeAt"], t["respondBy"]) == 10
        assert days_between(d["receivedAt"], d["dueAt"]) == 45  # Section 11(3): 40, and 5 more as the counter's assistant PIO took it
        await api.post(f"{R}/{no}/third-parties", party, HEALTH, expect=409)  # once each
        assert [n["recipient"] for n in await inbox(api, no, "RTI_THIRD_PARTY")] == ["9000022201"]

        # ---- no information of theirs goes out before they answer or their time is up ----
        give = {"action": "REPLY", "decision": "GRANTED", "remark": "The contract and the bills are attached."}
        await act_rti(api, no, HEALTH, expect=409, **give)
        answer = f"{R}/{no}/third-parties/{t['id']}/answer"
        await api.post(answer, {"response": "OBJECTS"}, HEALTH, expect=400)  # why?
        await api.post(answer, {"response": "OBJECTS", "text": "Our rates are a trade secret.", "receivedOn": day(3)}, HEALTH, expect=400)
        d = await api.post(answer, {"response": "OBJECTS", "text": "Our rates are a trade secret."}, NODAL)
        assert d["thirdParties"][0]["response"] == "OBJECTS"
        await api.post(answer, {"response": "AGREES"}, HEALTH, expect=409)
        d = await act_rti(api, no, HEALTH, **give)
        assert d["thirdParties"][0]["outcome"] == "GIVEN"
        told = await inbox(api, no, "RTI_THIRD_PARTY_DECIDED")
        assert len(told) == 1 and "may appeal" in told[0]["messageEn"]

        # ---- a late notice is marked; silence lets the PIO decide; part given ----
        b = (await ask(api, receivedOn=day(8)))["rtiNo"]
        d = await api.post(f"{R}/{b}/third-parties", party, HEALTH)
        assert d["thirdParties"][0]["noticeLate"]
        d = await api.post(f"{R}/{b}/third-parties", {**party, "name": "K. Ramesh", "mobile": None}, HEALTH)
        assert days_between(d["receivedAt"], d["dueAt"]) == 45  # not added twice
        first, second = d["thirdParties"]
        part = {"action": "REPLY", "decision": "PARTLY", "remark": "The contract is attached; the personal details are not given.", "grounds": ["8(1)(j)"]}
        await act_rti(api, b, HEALTH, expect=409, **part, thirdPartiesGiven=[first["id"]])
        await act_rti(api, b, HEALTH, expect=400, **part, thirdPartiesGiven=["nobody"])
        await move_back("GrvRtiThirdParty", 11, "notice_at", "respond_by", name=party["name"])
        await api.post("/jobs/run", {}, NODAL)
        await api.post("/jobs/run", {}, NODAL)
        assert [n["recipient"] for n in await inbox(api, b, "RTI_THIRD_PARTY_SILENT")] == [HEALTH]
        d = await act_rti(api, b, HEALTH, **part, thirdPartiesGiven=[first["id"]])
        assert {x["name"]: x["outcome"] for x in d["thirdParties"]} == {party["name"]: "GIVEN", "K. Ramesh": "WITHHELD"}
        # an appeal orders the rest to be given: the one who was protected is told
        filed = await api.post(f"{R}/{b}/appeals", {"level": 1, "grounds": "The details are of a public contract."}, CSC)
        await api.post(f"/rti/appeals/{filed['openAppealNo']}/actions", {"action": "DECIDE", "decision": "ALLOWED", "remark": "Give all the details within 15 days."}, APPELLATE, expect=200)
        d = await act_rti(api, b, HEALTH, **give)
        assert {x["outcome"] for x in d["thirdParties"]} == {"GIVEN"}

        # ---- 48 hours stay 48 hours, and the applicant never sees the third party ----
        c = (await ask(api, lifeLiberty=True))["rtiNo"]
        d = await api.post(f"{R}/{c}/third-parties", party, HEALTH)
        assert days_between(d["receivedAt"], d["dueAt"]) == 2
        own = await api.post(R, {"applicantName": "K. Anitha", "address": "H.No 5-9-21, Nakkalagutta, Hanamkonda", "mobile": "9100000103",
                                 "subject": "Garbage bills in ward 14", "information": "The garbage bills paid for ward 14 in 2026.", }, ANITHA)
        await api.post(f"{R}/{own['rtiNo']}/pay", {"kind": "APPLICATION", "mode": "ONLINE"}, ANITHA)
        await act_rti(api, own["rtiNo"], NODAL, expect=(200, 409), action="ROUTE", unitCode="HEALTH")
        d = await api.post(f"{R}/{own['rtiNo']}/third-parties", party, HEALTH)
        assert days_between(d["receivedAt"], d["dueAt"]) == 40
        seen = await api.get(f"{R}/{own['rtiNo']}", ANITHA)
        assert "thirdParties" not in seen and party["name"] not in str(seen) and "Section 11" in str(seen["timeline"])
    run(steps)


def test_rti_information_from_a_department(run):  # GRV-FR-022
    async def steps(api):
        no = (await ask(api, applicantName="Zubeda Begum"))["rtiNo"]
        ask_ee = {"departmentCode": "ENGINEERING", "question": "The drain cleaning bills for ward 14 in 2026, with dates."}
        url = f"{R}/{no}/inputs"
        await api.post(url, ask_ee, NODAL, expect=403)  # the PIO asks
        await api.post(url, {**ask_ee, "departmentCode": "NOTHING"}, HEALTH, expect=404)
        await api.post(url, {**ask_ee, "departmentCode": "SANITATION"}, HEALTH, expect=400)  # that is the PIO themself
        await api.post(url, {**ask_ee, "dueOn": day(1)}, HEALTH, expect=400)
        await api.post(url, {**ask_ee, "dueOn": day(-60)}, HEALTH, expect=400)  # after the reply is due
        choices = await api.get("/rti/input-departments", HEALTH)
        assert "ENGINEERING" in [c["code"] for c in choices] and "SANITATION" not in [c["code"] for c in choices]
        d = await api.post(url, ask_ee, HEALTH)
        q = d["inputs"][0]
        assert q["status"] == "ASKED" and days_between(q["askedAt"], q["dueAt"]) == 7 and not q["canAnswer"]
        await api.post(url, ask_ee, HEALTH, expect=409)  # one open question to a department at a time
        assert [n["recipient"] for n in await inbox(api, no, "RTI_INPUT_ASKED")] == [EE]

        # ---- the department sees the question, never who applied, and cannot see other departments' ----
        mine = await api.get("/rti/inputs", EE, search=no)
        assert mine["total"] == 1 and mine["items"][0]["canAnswer"] and "Zubeda" not in str(mine)
        assert (await api.get("/dashboard/work", EE))["rtiInputs"]["count"] >= 1
        await api.get("/rti/inputs", CITIZEN, expect=403)
        await api.get(f"{R}/{no}", EE, expect=404)
        assert (await api.get("/rti/inputs", HEALTH, search=no))["total"] == 0
        assert (await api.get("/rti/inputs", NODAL, search=no))["total"] == 1  # the RTI cell follows them all

        # ---- reminded, then late ----
        await move_back("GrvRtiInput", 6.5, "asked_at", "due_at", id=q["id"])
        await api.post("/jobs/run", {}, NODAL)
        assert len(await inbox(api, no, "RTI_INPUT_DUE")) == 1
        await move_back("GrvRtiInput", 1, "asked_at", "due_at", id=q["id"])
        await api.post("/jobs/run", {}, NODAL)
        await api.post("/jobs/run", {}, NODAL)
        assert sorted(n["recipient"] for n in await inbox(api, no, "RTI_INPUT_LATE")) == sorted([EE, HEALTH])
        assert (await api.get("/rti/inputs", EE, view="late", search=no))["total"] == 1

        # ---- answered with a document, which the PIO sends on in the reply ----
        doc = await api.c.post(G + "/uploads", headers=api.h(EE), files={"file": ("bills.pdf", b"%PDF-1.4 bills", "application/pdf")})
        assert doc.status_code == 201, doc.text
        papers = [{"ref": doc.json()["ref"], "name": "Drain cleaning bills.pdf"}]
        answer = f"/rti/inputs/{q['id']}/answer"
        await api.post(answer, {"answer": "Bills attached."}, NODAL, expect=403)
        done = await api.post(answer, {"answer": "Four bills, attached.", "documents": papers}, EE)
        assert done["status"] == "ANSWERED" and done["answeredLate"]
        await api.post(answer, {"answer": "Again."}, EE, expect=409)
        assert [n["recipient"] for n in await inbox(api, no, "RTI_INPUT_ANSWERED")] == [HEALTH]
        await api.post(url, {"departmentCode": "REVENUE", "question": "Any tax set off against these bills."}, HEALTH)
        d = await act_rti(api, no, HEALTH, action="REPLY", decision="GRANTED", remark="The bills are attached.", documents=papers)
        assert d["documents"][0]["name"] == "Drain cleaning bills.pdf"
        assert [x["status"] for x in d["inputs"]] == ["ANSWERED", "CLOSED"]  # nobody still waits on the other one
        # the applicant's own view has nothing of what went on between offices
        own = await api.post(R, {"applicantName": "K. Anitha", "address": "H.No 5-9-21, Nakkalagutta, Hanamkonda", "mobile": "9100000103", "isBpl": True, "bplCardNo": "W-1",
                                 "subject": "Garbage bills again", "information": "The garbage bills paid for ward 14 in 2025."}, ANITHA)
        if own["unitCode"] != "HEALTH":
            await act_rti(api, own["rtiNo"], NODAL, action="ROUTE", unitCode="HEALTH")
        await api.post(f"{R}/{own['rtiNo']}/inputs", ask_ee, HEALTH)
        seen = await api.get(f"{R}/{own['rtiNo']}", ANITHA)
        assert "inputs" not in seen and ask_ee["question"] not in str(seen)
    run(steps)


def test_rti_commission_hearing_and_penalty(run):  # GRV-FR-023
    async def steps(api):
        await api.login(APPELLATE)
        # ---- no reply in time, a first appeal dismissed, then the Commission ----
        no = (await ask(api, subject="Garbage vehicles in ward 14"))["rtiNo"]
        await act_rti(api, no, HEALTH, action="REPLY", decision="REFUSED", remark="The information is not given.", grounds=["8(1)(j)"])
        first = await api.post(f"{R}/{no}/appeals", {"level": 1, "grounds": "Nothing personal was asked for."}, CSC)
        await api.post(f"/rti/appeals/{first['openAppealNo']}/actions", {"action": "DECIDE", "decision": "DISMISSED", "remark": "The reply stands as given."}, APPELLATE)
        order = {"officerUsername": HEALTH, "amount": "2500.50", "days": 12, "orderRef": "SIC/2026/88", "orderDate": day(0), "reason": "The reply was given late and without a reason."}
        await api.post(f"/rti/appeals/{first['openAppealNo']}/penalties", order, NODAL, expect=404)  # only the Commission's to impose
        second = (await api.post(f"{R}/{no}/appeals", {"level": 2, "grounds": "The refusal has no basis in law."}, CSC))["openAppealNo"]

        # ---- the hearing: the PIO and the RTI cell are reminded once ----
        when = (datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))) + datetime.timedelta(days=2)).replace(tzinfo=None, microsecond=0)
        await api.post(f"/rti/appeals/{second}/actions", {"action": "SIC_UPDATE", "sicStatus": "Hearing listed", "hearingAt": when.isoformat()}, NODAL)
        await api.post("/jobs/run", {}, NODAL)
        await api.post("/jobs/run", {}, NODAL)
        assert sorted(n["recipient"] for n in await inbox(api, no, "RTI_HEARING_SOON")) == sorted([HEALTH, NODAL])

        # ---- the order: recorded as the Commission wrote it, within what the Act allows ----
        url = f"/rti/appeals/{second}/penalties"
        await api.get(f"/rti/appeals/{second}/officers", HEALTH, expect=403)
        who = await api.get(f"/rti/appeals/{second}/officers", NODAL)
        assert [o["username"] for o in who["officers"]] == [HEALTH] and (who["perDay"], who["maximum"]) == (250, 25000)
        await api.post(url, order, HEALTH, expect=403)
        for wrong in ({"amount": "25000.01", "days": None}, {"days": 10}, {"amount": "0"}, {"orderDate": day(-1)}, {"orderDate": day(5)}, {"officerUsername": EE}):
            await api.post(url, {**order, **wrong}, NODAL, expect=400)
        await api.post(url, {**order, "amount": "10.005"}, NODAL, expect=422)
        d = await api.post(url, {**order, "disciplinary": True}, NODAL)
        p = d["penalties"][0]
        assert (p["amount"], p["status"], p["disciplinary"], p["canUpdate"]) == (2500.5, "IMPOSED", True, True)
        await api.post(url, order, NODAL, expect=409)
        assert [n["recipient"] for n in await inbox(api, no, "RTI_PENALTY")] == [HEALTH]

        # ---- the officer sees their own; other officers and the applicant's counter do not ----
        assert (await api.get("/rti/penalties", HEALTH, search="SIC/2026/88"))["total"] == 1
        assert (await api.get("/rti/penalties", EE))["total"] == 0
        assert (await api.get(f"{R}/{no}", CSC))["penalties"] == []
        await api.get("/rti/penalties", CITIZEN, expect=403)

        # ---- stayed by a court, then recovered ----
        change = f"/rti/penalties/{p['id']}/status"
        await api.post(change, {"status": "RECOVERED", "on": day(0), "reference": "Challan 77"}, HEALTH, expect=403)
        await api.post(change, {"status": "RECOVERED", "on": day(3), "reference": "Challan 77"}, NODAL, expect=400)  # before the order
        await api.post(change, {"status": "STAYED", "on": day(0), "reference": "WP 1123/2026"}, NODAL)
        assert (await api.get("/rti/penalties", NODAL, view="stayed", search=no))["total"] == 1
        done = await api.post(change, {"status": "RECOVERED", "on": day(0), "reference": "Challan 77"}, NODAL)
        assert (done["status"], done["statusRef"], done["canUpdate"]) == ("RECOVERED", "Challan 77", False)
        await api.post(change, {"status": "SET_ASIDE", "on": day(0), "reference": "WP 1123/2026"}, NODAL, expect=409)
    run(steps)


def test_rti_returns(run):  # GRV-FR-024
    async def steps(api):
        await api.login(APPELLATE)

        async def long_ago(no, days):
            """Puts an application, with all that happened to it, that many days back."""
            app = await api.get(f"{R}/{no}", NODAL)
            await move_back("GrvRtiApplication", days, "created_at", "received_at", "due_at", "fee_paid_at", "replied_at", rti_no=no)
            await move_back("GrvRtiEvent", days, "at", application_id=app["id"])
            await move_back("GrvRtiAppeal", days, "filed_at", "due_at", "decided_at", application_id=app["id"])

        # ---- one quarter, more than a year ago: part given then appealed, refused, transferred, and one still open ----
        part = (await ask(api, isBpl=True, bplCardNo="W-9", feeMode=None))["rtiNo"]
        await act_rti(api, part, HEALTH, action="REPLY", decision="PARTLY", remark="The rest is personal information.", grounds=["8(1)(j)"])
        ap = (await api.post(f"{R}/{part}/appeals", {"level": 1, "grounds": "None of it is personal."}, CSC))["openAppealNo"]
        await api.post(f"/rti/appeals/{ap}/actions", {"action": "DECIDE", "decision": "ALLOWED", "remark": "Give the rest within 15 days."}, APPELLATE)
        await act_rti(api, part, HEALTH, action="REPLY", decision="GRANTED", remark="The rest of it is attached.")  # not a second decision
        refused = (await ask(api, lifeLiberty=True))["rtiNo"]
        await act_rti(api, refused, HEALTH, action="REPLY", decision="REFUSED", remark="It would endanger a witness.", grounds=["8(1)(g)", "8(1)(j)"])
        sent = (await ask(api))["rtiNo"]
        await act_rti(api, sent, NODAL, action="TRANSFER_OUT", transferTo="Telangana Pollution Control Board")
        waits = (await ask(api))["rtiNo"]
        for no in (part, refused, sent, waits):
            await long_ago(no, 400)

        listed = await api.get("/rti/returns", NODAL, limit=100)
        then = day(400)
        quarter = next(p for p in listed["items"] if p["kind"] == "QUARTER" and p["from"] <= then <= p["to"])
        year = next(p for p in listed["items"] if p["kind"] == "YEAR" and p["from"] <= then <= p["to"])
        after = [p for p in listed["items"] if p["kind"] == "QUARTER" and p["from"] > quarter["to"]][-1]
        assert quarter["status"] == "TO_FILE" and quarter["late"]
        assert listed["items"][0]["status"] == "RUNNING"
        assert (await api.get("/rti/returns", NODAL, search=quarter["label"]))["total"] == 1
        await api.get("/rti/returns", HEALTH, expect=403)

        r = await api.get(f"/rti/returns/{quarter['period']}", COMMISSIONER)
        f = r["figures"]
        want = {"opening": 0, "received": 4, "transferred": 1, "granted": 0, "partly": 1, "refused": 1, "closing": 1, "late": 0, "bpl": 1, "lifeLiberty": 1}
        assert {k: f["applications"][k] for k in want} == want
        assert f["grounds"] == [{"code": "8(1)(j)", "count": 2}, {"code": "8(1)(g)", "count": 1}]
        assert (f["appeals"]["first"]["received"], f["appeals"]["first"]["allowed"], f["appeals"]["second"]["received"]) == (1, 1, 0)
        assert f["charges"]["application"] == 30  # three at Rs 10; the fourth paid nothing
        assert [u["code"] for u in f["units"]] == ["HEALTH"] and not r["canFile"]
        nxt = (await api.get(f"/rti/returns/{after['period']}", NODAL))["figures"]["applications"]
        assert (nxt["opening"], nxt["received"], nxt["closing"]) == (1, 0, 1)  # carried forward

        # ---- the cell is told, files it once, and the figures stay as they were sent ----
        await api.post("/jobs/run", {}, NODAL)
        assert (await api.get("/dashboard/work", NODAL))["rtiReturns"]["late"] >= 1
        url = f"/rti/returns/{quarter['period']}/file"
        body = {"on": day(0), "reference": "GWMC/RTI/2026/41"}
        await api.post(url, body, COMMISSIONER, expect=403)
        await api.post(url, {**body, "on": day(-1)}, NODAL, expect=400)
        await api.post(url, {**body, "on": then}, NODAL, expect=400)  # before the quarter ended
        await api.post(f"/rti/returns/{listed['items'][0]['period']}/file", body, NODAL, expect=409)  # still running
        await api.post("/rti/returns/1999-00/file", body, NODAL, expect=404)
        done = await api.post(url, body, NODAL)
        assert (done["status"], done["reference"], done["canFile"]) == ("FILED", "GWMC/RTI/2026/41", False)
        await api.post(url, body, NODAL, expect=409)
        await act_rti(api, waits, HEALTH, action="REPLY", decision="GRANTED", remark="Given at last, a year late.")
        late = await api.get(f"{R}/{waits}", NODAL)
        await move_back("GrvRtiEvent", 400, "at", application_id=late["id"], action="REPLIED")
        kept = (await api.get(f"/rti/returns/{quarter['period']}", NODAL))["figures"]
        assert kept == f
        live = (await api.get(f"/rti/returns/{year['period']}", NODAL))["figures"]["applications"]
        assert (live["received"], live["granted"], live["closing"]) == (4, 1, 0)  # not filed yet, so it follows the register
        assert (await api.get("/rti/returns", NODAL, view="filed"))["total"] == 1
    run(steps)
