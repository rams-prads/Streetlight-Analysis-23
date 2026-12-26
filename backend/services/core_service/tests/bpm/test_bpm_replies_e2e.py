"""One shortfall that stops the clock and appeals (SRS BPM-FR-011); permits on the owner's word, objections and Town Planning when the word was false (BPM-FR-010)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, BLOCK, CITIZEN, COMMISSIONER, HOUSE, PLANNER, act, applied, change, days_ago, paper, rows, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmShortfall
from app.db.session import AsyncSessionLocal
from app.db.tpl_models import TplCase
from app.db.tpl_seed import off


async def deemed():
    from app.api.v1.bpm import grant_deemed
    async with AsyncSessionLocal() as db:
        await grant_deemed(db, "GWMC")


def test_the_clock_stops_once(run):
    async def steps(api):
        no = (await applied(api, BLOCK))["appNo"]
        await api.post(f"/applications/{no}/shortfall", CITIZEN, {"items": ["Anything"]}, 403, base=B)
        asked = await api.post(f"/applications/{no}/shortfall", PLANNER, {"items": ["Sale deed of the second plot", "Soil test report"]}, base=B)
        assert asked["shortfall"]["state"] == "OPEN" and asked["paused"] and [i["text"] for i in asked["shortfall"]["items"]] == ["Sale deed of the second plot", "Soil test report"]
        await api.post(f"/applications/{no}/shortfall", PLANNER, {"items": ["One more thing"]}, 409, base=B)          # one letter only
        await act(api, no, "APPROVE", expect=409)
        # paid 25 days ago, asked 12 days ago: only 13 days were the city's, so silence has not approved it
        await days_ago(no, 25, "fee_paid_at", "created_at")
        f = (await rows(BpmShortfall, BpmShortfall.app_no == no))[0]
        await change(BpmShortfall, BpmShortfall.id == f.id, raised_at=f.raised_at - datetime.timedelta(days=12), reply_by=f.reply_by - datetime.timedelta(days=12))  # noqa: F405
        await deemed()
        got = await api.get(f"/applications/{no}", CITIZEN, base=B)
        assert got["status"] == "SCRUTINY" and got["daysLeft"] in (7, 8), got["daysLeft"]
        await api.post(f"/applications/{no}/shortfall/reply", CITIZEN, {"items": [{"answer": "Attached"}]}, 400, base=B)
        await api.post(f"/applications/{no}/shortfall/reply", CITIZEN, {"items": [{"answer": "Attached", "files": ["0" * 32 + ".png"]}, {"answer": "Attached"}]}, 400, base=B)
        back = await api.post(f"/applications/{no}/shortfall/reply", CITIZEN, {"items": [{"answer": "Attached", "files": [await paper(api, no)]}, {"answer": "Not needed: rock at 1 m"}]}, base=B)
        assert back["shortfall"]["state"] == "REPLIED" and not back["paused"] and back["daysLeft"] in (7, 8)
        await days_ago(no, 9, "fee_paid_at")                                                                       # 22 of the city's own days
        await deemed()
        got = await api.get(f"/applications/{no}", CITIZEN, base=B)
        assert got["status"] == "APPROVED" and got["deemed"]
        # too late to ask on another one
        old = (await applied(api, BLOCK, projectName="Eleven days"))["appNo"]
        await days_ago(old, 11, "fee_paid_at", "created_at")
        await api.post(f"/applications/{old}/shortfall", PLANNER, {"items": ["Soil test report"]}, 409, base=B)
    run(steps)


def test_an_appeal_is_decided_by_someone_else(run):
    async def steps(api):
        no = (await applied(api, BLOCK, projectName="Refused"))["appNo"]
        await act(api, no, "REJECT", COMMISSIONER, remark="The road is narrower than shown")
        grounds = {"grounds": "The road was measured at its narrowest bend; the plot faces the wide part."}
        mine = await api.post(f"/applications/{no}/appeal", CITIZEN, grounds, 201, base=B)
        assert mine["appeal"]["state"] == "FILED" and (await api.get("/applications", PLANNER, base=B, view="appeals", search=no))["total"] == 1
        await api.post(f"/applications/{no}/appeal", CITIZEN, grounds, 409, base=B)
        await api.post(f"/applications/{no}/appeal/decide", PLANNER, {"allow": True, "decision": "Agreed"}, 403, base=B)
        await api.post(f"/applications/{no}/appeal/decide", COMMISSIONER, {"allow": True, "decision": "Agreed"}, 403, base=B)  # their own decision
        # decided by the planner, appealed to the Commissioner
        no = (await applied(api, BLOCK, projectName="Refused again"))["appNo"]
        await act(api, no, "REJECT", remark="The road is narrower than shown")
        await api.post(f"/applications/{no}/appeal", CITIZEN, grounds, 201, base=B)
        ok = await api.post(f"/applications/{no}/appeal/decide", COMMISSIONER, {"allow": True, "decision": "Measured again: 18 m"}, base=B)
        assert ok["status"] == "SCRUTINY" and ok["appeal"]["state"] == "ALLOWED"
        assert (await api.get("/money/refunds", COMMISSIONER, base=B, search=no))["items"][0]["state"] == "DROPPED"      # the fees stay with a live application
        # too late to appeal
        no = (await applied(api, BLOCK, projectName="Too late"))["appNo"]
        await act(api, no, "REJECT", remark="No proof of ownership")
        a = (await rows(BpmApplication, BpmApplication.app_no == no))[0]
        await change(BpmApplication, BpmApplication.app_no == no, events_json=a.events_json.replace(str(utcnow().date()), str(utcnow().date() - datetime.timedelta(days=31))))  # noqa: F405
        await api.post(f"/applications/{no}/appeal", CITIZEN, grounds, 409, base=B)
    run(steps)


def test_a_false_word_goes_to_town_planning(run):
    async def steps(api):
        lng, lat = off(35, 2500, 2500)
        a = await applied(api, HOUSE, projectName="On my word")
        no = a["appNo"]
        assert a["status"] == "APPROVED" and a["seal"]
        public = await api.get("/public/permits", CITIZEN, base=B, tenant="GWMC", search=a["permitNo"])
        assert public["total"] == 1 and "applicantName" not in public["items"][0] and "applicantMobile" not in public["items"][0]
        r = await api.c.get(f"{B}/public/permits", params={"tenant": "GWMC"})                                              # no sign-in
        assert r.status_code == 200 and r.json()["total"] >= 1
        said = {"name": "S. Rajeshwari", "mobile": "9000000188", "text": "The trench is less than a metre from my wall."}
        r = await api.c.post(f"{B}/public/permits/{no}/objections", params={"tenant": "GWMC"}, json=said)
        assert r.status_code == 201, r.text
        assert (await api.c.post(f"{B}/public/permits/{no}/objections", params={"tenant": "GWMC"}, json=said)).status_code == 409
        await act(api, no, "POSTCHECK", expect=409)                                                                       # answer the objection first
        first = r.json()["objectionNo"]
        kept = await api.post("/objections/answer", PLANNER, {"upheld": False, "answer": "Measured on site: 1.6 m"}, base=B, no=first)
        assert kept["status"] == "APPROVED"
        await api.post("/objections/answer", PLANNER, {"upheld": True, "answer": "Changed my mind"}, 409, base=B, no=first)
        assert (await act(api, no, "POSTCHECK"))["postCheckedAt"]

        # another house, on the map: the word was false, so the permit goes and Town Planning gets the building
        b = await applied(api, HOUSE, projectName="False word", lat=lat, lng=lng, nearWaterBody=False)
        if b["route"] != "INSTANT":
            raise AssertionError(b["planning"])
        await act(api, b["appNo"], "POSTCHECK", falseWord=True, expect=409)                                              # say what was false
        gone = await act(api, b["appNo"], "POSTCHECK", falseWord=True, remark="The plot is 90 sq m, not 200")
        assert gone["status"] == "REVOKED"
        case = (await rows(TplCase, TplCase.source == "BPM", TplCase.source_no == b["appNo"]))[0]
        assert case.kind == "ILLEGAL" and any(case.case_no in e["remark"] for e in gone["events"])
        assert (await api.get(f"/verify/{b['verifyCode']}", CITIZEN, base=B))["valid"] is False
        assert (await api.get("/public/permits", CITIZEN, base=B, tenant="GWMC", search=b["permitNo"]))["total"] == 0
    run(steps)
