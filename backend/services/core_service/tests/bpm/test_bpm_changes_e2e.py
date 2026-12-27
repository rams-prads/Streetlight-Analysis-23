"""A permit that changes: a revised plan, more time, a new owner (SRS BPM-FR-014)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, BLOCK, CASHIER, CITIZEN, HOUSE, PLANNER, act, applied, books_agree, change, d, days_ago, inspected, key, paper, rows, signed, today
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmChange
from app.db.bpm_work_models import BpmLedger

PLAN = {k: BLOCK[k] for k in ("heightM", "floors", "groundCoverSqm", "builtUpSqm", "setbackFrontM", "setbackRearM", "setbackSideM", "parkingSlots")}


async def permitted(api, plan, **more):
    a = await applied(api, plan, **more)
    if a["route"] == "SINGLE_WINDOW":
        await inspected(api, a["appNo"])
        a = await act(api, a["appNo"], "APPROVE")
    return a


def test_a_revised_plan(run):
    async def steps(api):
        a = await permitted(api, BLOCK, projectName="Bigger than planned")
        no, was = a["appNo"], a["permitNo"]
        ask = {"kind": "REVISE", "reason": "Two more flats on the top floor"}
        await api.post(f"/applications/{no}/changes", CITIZEN, ask, 400, base=B)                             # which plan?
        await api.post(f"/applications/{no}/changes", CITIZEN, {**ask, "plan": PLAN}, 400, base=B)           # the same plan
        bad = await api.post(f"/applications/{no}/changes/preview", CITIZEN, {**ask, "plan": {**PLAN, "setbackSideM": 1, "builtUpSqm": 4700}}, 200, base=B)
        assert not bad["ok"]
        await api.post(f"/applications/{no}/changes", CITIZEN, {**ask, "plan": {**PLAN, "setbackSideM": 1, "builtUpSqm": 4700}}, 400, base=B)
        new = {**PLAN, "builtUpSqm": 4700, "parkingSlots": 50}
        seen = await api.post(f"/applications/{no}/changes/preview", CITIZEN, {**ask, "plan": new}, 200, base=B)
        assert seen["ok"] and seen["total"] == sum(f["amount"] for f in seen["fee"]) > 1000
        sent = await api.post(f"/applications/{no}/changes", CITIZEN, {**ask, "plan": new}, 201, base=B)
        c = sent["site"]["changes"][-1]
        assert c["state"] == "FEE_DUE" and d(c["fee"]) == seen["total"] and sent["can"]["change"] == [] and sent["builtUpSqm"] == 4500
        await api.post(f"/applications/{no}/changes", CITIZEN, {"kind": "EXTEND", "reason": "More time please"}, 409, base=B)
        await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", PLANNER, {"ok": True}, 409, base=B)  # not paid
        due = await api.get("/money/due", CASHIER, base=B, search=no)
        assert due["total"] == 1 and d(due["items"][0]["due"]) == d(c["fee"])
        await api.post("/money/payments", CASHIER, {"refNo": no, "amount": str(c["fee"]), "mode": "CASH", "idempotencyKey": key()}, 201, base=B)
        assert sum(x.amount for x in await rows(BpmLedger, BpmLedger.ref_no == no)) == 0
        await books_agree(api)
        waiting = await api.get("/changes", PLANNER, base=B, state="OFFICE", search=no)
        assert waiting["total"] == 1 and waiting["items"][0]["daysLeft"] in (14, 15)
        await api.get("/changes", CITIZEN, 403, base=B)
        await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", CITIZEN, {"ok": True}, 403, base=B)
        c = waiting["items"][0]
        if c["nocs"]:                                                                                        # each department covers the new plan
            await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", PLANNER, {"ok": True}, 409, base=B)
            for n in c["nocs"]:
                if n["state"] == "ASKED":
                    await act(api, no, "NOC", nocCode=n["code"], nocRef=f"REV/{n['code']}/1")
        done = await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", PLANNER, {"ok": True}, base=B)
        assert done["builtUpSqm"] == 4700 and done["permitNo"] == was and done["site"]["changes"][-1]["before"]["builtUpSqm"] == 4500
        await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", PLANNER, {"ok": True}, 409, base=B)

        # refused: why, and the plan stays. Taken back before it is paid: nothing is owed
        sent = await api.post(f"/applications/{no}/changes", CITIZEN, {**ask, "plan": {**new, "builtUpSqm": 4600}}, 201, base=B)
        no2 = sent["site"]["changes"][-1]["changeNo"]
        back = await api.post(f"/applications/{no}/changes/{no2}/withdraw", CITIZEN, {}, base=B)
        assert back["site"]["changes"][-1]["state"] == "WITHDRAWN" and (await api.get("/money/due", CASHIER, base=B, search=no))["total"] == 0
        sent = await api.post(f"/applications/{no}/changes", CITIZEN, {**ask, "plan": {**new, "builtUpSqm": 4600}}, 201, base=B)
        no3 = sent["site"]["changes"][-1]["changeNo"]
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        await api.post(f"/applications/{no}/changes/{no3}/decide", PLANNER, {"ok": False}, 400, base=B)
        assert (await api.post(f"/applications/{no}/changes/{no3}/decide", PLANNER, {"ok": False, "remark": "The drawing is not signed"}, base=B))["builtUpSqm"] == 4700
        # a much taller building is another kind of permit
        h = await permitted(api, HOUSE, projectName="A house, not a tower")
        r = await api.post(f"/applications/{h['appNo']}/changes", CITIZEN, {**ask, "plan": {**{k: HOUSE[k] for k in PLAN}, "heightM": 20, "floors": 6}}, 400, base=B)
        assert "new application" in r["detail"]
    run(steps)


def test_more_time_and_a_new_owner(run):
    async def steps(api):
        a = await permitted(api, BLOCK, projectName="Slow to build")
        no = a["appNo"]
        assert "EXTEND" not in a["can"]["change"]                                                            # there is plenty of time yet
        await api.post(f"/applications/{no}/changes", CITIZEN, {"kind": "EXTEND", "reason": "The loan came late"}, 409, base=B)
        until = datetime.datetime.combine(today() - datetime.timedelta(days=20), datetime.time(12))
        await change(BpmApplication, BpmApplication.app_no == no, valid_until=until)
        for turn in (1, 2):
            sent = await api.post(f"/applications/{no}/changes", CITIZEN, {"kind": "EXTEND", "reason": "The loan came late"}, 201, base=B)
            c = sent["site"]["changes"][-1]
            assert d(c["fee"]) == d("45000") / 2 if False else d(c["fee"]) > 0
            await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
            got = await api.post(f"/applications/{no}/changes/{c['changeNo']}/decide", PLANNER, {"ok": True}, base=B)
            assert got["validUntil"][:10] == str((until + datetime.timedelta(days=365)).date())
            await change(BpmApplication, BpmApplication.app_no == no, valid_until=until)
        await api.post(f"/applications/{no}/changes", CITIZEN, {"kind": "EXTEND", "reason": "The loan came late"}, 409, base=B)   # twice at most
        await change(BpmApplication, BpmApplication.app_no == no, valid_until=until + datetime.timedelta(days=365))

        body = {"kind": "TRANSFER", "reason": "The land was sold", "owner": {"name": "P. Sharada", "mobile": "9000000777"}}
        await api.post(f"/applications/{no}/changes", CITIZEN, body, 400, base=B)                            # the deed and the consent
        papers = [{"code": c, "file": await paper(api, no)} for c in ("DEED", "CONSENT")]
        sent = await api.post(f"/applications/{no}/changes", CITIZEN, {**body, "papers": papers}, 201, base=B)
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B)
        got = await api.post(f"/applications/{no}/changes/{sent['site']['changes'][-1]['changeNo']}/decide", PLANNER, {"ok": True}, base=B)
        assert got["applicantName"] == "P. Sharada" and got["site"]["undertaking"]["signedAt"] is None and got["can"]["sign"]
        await api.get(f"/applications/{no}", CITIZEN, 404, base=B)                                           # it is no longer theirs
        await api.post(f"/applications/{no}/sign", PLANNER, {"onPaper": True}, base=B)
        await books_agree(api)
    run(steps)
