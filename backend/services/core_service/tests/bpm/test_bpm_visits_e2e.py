"""Being at the site, and the certificate of each stage (SRS BPM-FR-008, BPM-FR-012)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import AGENCY, B, BLOCK, CITIZEN, COMMISSIONER, ENGINEER, INSPECTOR, PITS, PLANNER, STRUCTURAL, act, applied, at_site, change, mortgaged, on, paper, rows
from app.db.bpm_site_models import BpmStageNotice, BpmVisit
from app.db.tpl_seed import off

LNG, LAT = off(22, 4000, 1500)  # empty ground
PLACED = {**BLOCK, "lat": LAT, "lng": LNG}


async def codes(api):
    return {c["code"]: True for c in (await api.get("/setup", PLANNER, base=B))["checklist"]}


def test_a_visit_is_made_at_the_plot(run):
    async def steps(api):
        a = await applied(api, {**PLACED, "projectName": "Seen on the ground"})
        no, ok = a["appNo"], await codes(api)
        listed = await api.get("/visits", PLANNER, base=B, kind="SITE", search=no)
        assert listed["total"] == 1 and listed["items"][0]["daysLeft"] in (6, 7) and listed["map"][0]["appNo"] == no
        await api.get("/visits", CITIZEN, 403, base=B)
        await act(api, no, "SCHEDULE", inspectionAt=on(2))
        here = await at_site(api, a)
        await act(api, no, "INSPECT", expect=400, checklist=ok)                                              # where?
        await act(api, no, "INSPECT", expect=400, checklist=ok, spot=here["spot"])                           # a photo?
        await act(api, no, "INSPECT", expect=400, checklist=ok, spot=here["spot"], photos=["nothing"])
        site = {"boundaryOk": True, "roadWidthM": 18, "structures": "An old shed", "trees": 2}
        seen = await act(api, no, "INSPECT", checklist=ok, site=site, **here)
        v = seen["site"]["visits"][-1]
        assert v["awayM"] <= 25 and v["facts"]["trees"] == 2 and not seen["site"]["far"]
        assert (await api.get("/visits", PLANNER, base=B, kind="SITE", search=no))["total"] == 0
        assert (await act(api, no, "APPROVE"))["permitNo"]

        # from the office desk, 3 km away: a reason is needed, and then only the Commissioner approves
        b = await applied(api, {**PLACED, "projectName": "Seen from the office"})
        far = {**await at_site(api, b, east_m=3000)}
        await act(api, b["appNo"], "SCHEDULE", inspectionAt=on(2))
        await act(api, b["appNo"], "INSPECT", expect=400, checklist=ok, **far)
        got = await act(api, b["appNo"], "INSPECT", checklist=ok, remark="The phone lost its signal at the plot", **far)
        assert got["site"]["far"] and not got["can"]["approve"]
        r = await act(api, b["appNo"], "APPROVE", expect=409)
        assert "Commissioner" in r["detail"], r
        assert (await act(api, b["appNo"], "APPROVE", COMMISSIONER))["permitNo"]

        # a phone that is unsure gets 50 m of slack, not more
        c = await applied(api, {**PLACED, "projectName": "Bad signal"})
        await act(api, c["appNo"], "SCHEDULE", inspectionAt=on(2))
        near = await at_site(api, c, east_m=140)
        near["spot"]["accuracyM"] = 5000
        assert not (await act(api, c["appNo"], "INSPECT", checklist=ok, **near))["site"]["far"]
        out = await at_site(api, c, east_m=170)
        out["spot"]["accuracyM"] = 5000
        assert (await act(api, c["appNo"], "INSPECT", checklist=ok, remark="Fence in the way", **out))["site"]["far"]
        # the road was narrower than the plan says: what it breaks is written down
        narrow = await act(api, c["appNo"], "INSPECT", checklist=ok, site={**site, "roadWidthM": 5, "trees": 0}, **await at_site(api, c))
        assert narrow["site"]["visits"][-1]["facts"]["breaks"] and not narrow["site"]["far"]
    run(steps)


def test_each_stage_has_its_certificate(run):
    async def steps(api):
        a = await applied(api, {**PLACED, "heightM": 14, "floors": 4, "builtUpSqm": 1900, "groundCoverSqm": 500, "projectName": "Low risk"})
        no, ok = a["appNo"], await codes(api)
        if a["route"] == "SINGLE_WINDOW":
            await act(api, no, "SCHEDULE", inspectionAt=on(2))
            await act(api, no, "INSPECT", checklist=ok, **await at_site(api, a))
            await act(api, no, "APPROVE")
            await mortgaged(api, no, 190)
        await act(api, no, "COMMENCE", CITIZEN, 400, licenceNo=AGENCY, **await at_site(api, a, CITIZEN))       # an inspector cannot sign for the works
        started = await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER, **await at_site(api, a, CITIZEN))
        assert started["site"]["stageNotices"][0]["certificateNo"] and started["can"]["stageNotice"]
        here = await at_site(api, a, CITIZEN)
        body = {"measuredSqm": 500, "licenceNo": STRUCTURAL, **here}
        await api.post(f"/applications/{no}/stage-notice", CITIZEN, {**body, "spot": None}, 400, base=B)
        await api.post(f"/applications/{no}/stage-notice", CITIZEN, {**body, "licenceNo": "TS/ENG/0231"}, 400, base=B)   # ran out
        risky = await api.post(f"/applications/{no}/stage-notice", CITIZEN, {**body, "measuredSqm": 560}, 201, base=B)   # 12% over: somebody has to look
        n = next(n for n in risky["site"]["stageNotices"] if n["state"] == "WAITING")
        assert n["risk"] == "HIGH" and n["why"] and n["daysLeft"] in (6, 7) and not risky["can"]["stageNotice"]
        await api.post(f"/applications/{no}/stage-notice", CITIZEN, body, 409, base=B)
        await api.post(f"/applications/{no}/stage-notice/assign", CITIZEN, {"licenceNo": AGENCY}, 403, base=B)
        await api.post(f"/applications/{no}/stage-notice/assign", PLANNER, {"licenceNo": ENGINEER}, 400, base=B)
        await act(api, no, "STAGE", expect=409, measuredSqm=500, agency=True, **await at_site(api, a))           # it was not given to one
        await api.post(f"/applications/{no}/stage-notice/assign", PLANNER, {"licenceNo": AGENCY}, base=B)
        assert (await api.get("/visits", PLANNER, base=B, kind="STAGE", search=no))["items"][0]["with"] == "Kakatiya Building Inspection"
        done = await act(api, no, "STAGE", measuredSqm=500, agency=True, **await at_site(api, a))
        n = done["site"]["stageNotices"][-1]
        assert n["state"] == "DONE" and n["certificateNo"] and n["doneBy"] == "Kakatiya Building Inspection"
        assert (await rows(BpmVisit, BpmVisit.app_no == no, BpmVisit.party == "THIRD"))[0].away_m <= 25
        # the next one is chosen by lot or by nothing: whichever it is, it says why
        second = await api.post(f"/applications/{no}/stage-notice", CITIZEN, {**body, "measuredSqm": 1900}, 201, base=B)
        n = second["site"]["stageNotices"][-1]
        assert (n["risk"] == "LOW" and n["state"] == "DONE" and n["certificateNo"]) or (n["risk"] == "HIGH" and n["why"])
        # late ones come first
        await change(BpmStageNotice, BpmStageNotice.app_no == no, BpmStageNotice.stage != "START", state="WAITING", due_at=datetime.datetime(2026, 1, 1))
        assert (await api.get("/visits", PLANNER, base=B, kind="LATE"))["items"][0]["appNo"] == no
    run(steps)


def test_the_inspector_records_and_decides_nothing(run):
    async def steps(api):
        a = await applied(api, {**PLACED, "projectName": "Looked at by the inspector"})
        no, ok = a["appNo"], await codes(api)
        me = await api.get("/setup", INSPECTOR, base=B)
        assert me["staff"] and me["field"] and not me["chief"]
        booked = await act(api, no, "SCHEDULE", INSPECTOR, inspectionAt=on(2))
        assert booked["status"] == "INSPECTION"
        assert (await api.get("/visits", INSPECTOR, base=B, kind="SITE", search=no))["total"] == 1
        can = (await api.get(f"/applications/{no}", INSPECTOR, base=B))["can"]
        assert {k for k, v in can.items() if v} == {"schedule", "inspect"}, can
        seen = await act(api, no, "INSPECT", INSPECTOR, checklist=ok, site={"boundaryOk": True, "roadWidthM": 18, "trees": 0}, **await at_site(api, a, INSPECTOR))
        assert seen["site"]["visits"][-1]["person"].startswith("G. Rajender") and not any(seen["can"][k] for k in ("approve", "reject", "revoke", "pay"))
        # neither the office's decisions nor the owner's steps
        for action in ("APPROVE", "REJECT", "REVOKE", "POSTCHECK", "OC", "COMMENCE"):
            await act(api, no, action, INSPECTOR, 403, remark="Not mine to decide")
        for path, body in (("pay", {}), ("sign", {"onPaper": True}), ("rain", {"parts": PITS, "firstFlush": True, "engineerLicence": ENGINEER}), ("stage-notice/assign", {"licenceNo": AGENCY})):
            await api.post(f"/applications/{no}/{path}", INSPECTOR, body, 403, base=B)
        for path in ("/dashboard", "/trees", "/cess"):
            await api.get(path, INSPECTOR, 403, base=B)
        assert (await act(api, no, "APPROVE"))["permitNo"]

        # a standing building: seen by the inspector, certified where it stands
        r = await api.post("/rain", CITIZEN, {"ownerName": "P. Sarala", "ownerMobile": "9000000777", "address": "Kazipet main road", "roofSqm": 150, "lat": LAT, "lng": LNG, "parts": PITS, "firstFlush": True, "engineerLicence": ENGINEER}, 201, base=B)
        assert r["can"]["inspect"] is False
        sent = await api.c.post(f"{B}/rain/{r['rainNo']}/files", headers=await api._head(INSPECTOR), files={"file": ("pit.png", b"\x89PNG\r\n\x1a\n", "image/png")})
        assert sent.status_code == 201, sent.text
        body = {"parts": PITS, "firstFlush": True, "works": True, "spot": {"lat": LAT, "lng": LNG, "accuracyM": 8}}
        await api.post(f"/rain/{r['rainNo']}/inspect", INSPECTOR, body, 400, base=B)  # no photo
        assert (await api.post(f"/rain/{r['rainNo']}/inspect", INSPECTOR, {**body, "photos": [sent.json()["ref"]]}, base=B))["certificateNo"]

        # their own house is inspected by somebody else
        mine = await applied(api, {**PLACED, "projectName": "The inspector's own block"}, INSPECTOR)
        await act(api, mine["appNo"], "SCHEDULE", inspectionAt=on(2))
        got = (await api.get(f"/applications/{mine['appNo']}", INSPECTOR, base=B))["can"]
        assert not got["inspect"] and got["change"] == []
        await act(api, mine["appNo"], "INSPECT", INSPECTOR, 403, checklist=ok, **await at_site(api, mine, INSPECTOR))
    run(steps)
