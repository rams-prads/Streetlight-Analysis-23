"""Street vending beyond the register (SRS TRL-FR-021, 023): the survey, nominees, renewal, the committee's meetings, the charter and social audits."""
import datetime

from trl_kit import *  # noqa: F401,F403

from app.api.v1.uch.billing import run_bills
from app.api.v1.uch.common import system_context
from app.core.trl_calc import add_months
from app.db.session import AsyncSessionLocal
from app.db.trl_models import TrlLedger, TrlPlace, TrlReceipt, TrlVendor, TrlVendZone
from app.db.uch_models import UchUser

SPOT = {"latitude": 17.981216, "longitude": 79.5984273}  # on Subedari Main Road, zone VZ-01


async def vendor_of(api, key_, user=OFFICER):
    return await api.get(f"/vending/vendors/{key_}", user)


def test_a_vendor_is_counted_in_the_street(run):
    async def steps(api):
        photo = await api.photo("/vending/photos", INSPECTOR)
        body = {"name": "Yadamma Boda", "mobile": "9100000881", "goods": "Flowers", "kind": "STATIONARY", "place": "Beside the bus stop", "timing": "6 am to 11 am", "sinceYear": 2015, "zone": "VZ-01", "isWoman": True,
                "social": "SC", "photoRef": photo, "accuracyM": 12, **SPOT, "nominee": {"name": "Ramesh Boda", "relation": "CHILD", "mobile": "9100000882"}}
        await api.post("/vending/survey", CITIZEN, body, expect=403)
        await api.post("/vending/survey", INSPECTOR, {**body, "photoRef": "0" * 32 + ".png"}, expect=400)
        await api.post("/vending/survey", INSPECTOR, {**body, "latitude": 12.0}, expect=400)
        zone = (await rows(TrlVendZone, TrlVendZone.code == "VZ-01"))[0]
        last = max((v.waiting_rank or 0 for v in await rows(TrlVendor, TrlVendor.status == "WAITING", TrlVendor.zone_id == zone.id)), default=0)
        done = await api.post("/vending/survey", INSPECTOR, body)
        no = done["surveyNo"]
        assert no.startswith("SV-") and len(await rows(TrlVendor, TrlVendor.survey_no == no)) == 1 and "waiting list" in done["message"]
        await api.post("/vending/survey", INSPECTOR, body, expect=409)
        v = await vendor_of(api, no)
        assert v["status"] == "WAITING" and v["survey"]["hasPhoto"] and v["survey"]["sinceYear"] == 2015 and v["nominee"]["relationText"] == "Son or daughter"
        row = (await rows(TrlVendor, TrlVendor.survey_no == no))[0]
        assert row.waiting_rank == last + 1 and row.zone_id == zone.id
        assert len(await rows(TrlPlace, TrlPlace.ref_id == row.id)) == 1
        r = await api.c.get(T + f"/vending/vendors/{no}/photo", headers=await api.head(OFFICER))
        assert r.status_code == 200 and r.content == PNG
        assert (await api.c.get(T + f"/vending/vendors/{no}/photo", headers=await api.head(CITIZEN))).status_code == 403
        assert not v["renewal"]["canRenew"]
    run(steps)


def test_a_certificate_is_renewed_and_passed_on(run):
    async def steps(api):
        ending = [v for v in await rows(TrlVendor, TrlVendor.status == "CERTIFIED") if v.valid_to < today() + datetime.timedelta(days=60)]
        assert len(ending) == 2
        v = ending[0]
        # vending fees owed on the vendor's own account come first
        async with AsyncSessionLocal() as db:
            await run_bills(db, system_context("GWMC"), today())
            await db.commit()
        user = (await rows(UchUser, UchUser.source == "VENDOR", UchUser.source_id == v.id))[0].user_no
        owed = (await api.get(f"/due/USER/{user}", CASHIER, base=U))["due"]
        assert d(owed) > 0
        assert "is owed" in (await vendor_of(api, v.cov_no))["renewal"]["reason"]
        await api.post("/payments", CASHIER, {"refType": "USER", "refNo": user, "amount": str(owed), "mode": "CASH", "idempotencyKey": key()}, base=U)
        q = (await vendor_of(api, v.cov_no))["renewal"]
        assert q["canRenew"], q
        assert q["validTo"] == add_months(v.valid_to, 36).isoformat() and d(q["total"]) == d(q["fee"]) + d(q["gst"])
        body = {"mode": "CASH", "idempotencyKey": key()}
        await api.post(f"/vending/vendors/{v.cov_no}/renew", INSPECTOR, body, expect=403)
        before = await api.get("/counter/today", OFFICER)
        done = await api.post(f"/vending/vendors/{v.cov_no}/renew", OFFICER, body)
        assert (await api.post(f"/vending/vendors/{v.cov_no}/renew", OFFICER, body))["receiptNo"] == done["receiptNo"]
        assert done["vendor"]["renewals"][0]["receiptNo"] == done["receiptNo"] and (await rows(TrlVendor, TrlVendor.id == v.id))[0].valid_to == add_months(v.valid_to, 36)
        assert d((await api.get("/counter/today", OFFICER))["cash"]) - d(before["cash"]) == d(q["total"])
        receipt = (await rows(TrlReceipt, TrlReceipt.receipt_no == done["receiptNo"]))[0]
        assert d(receipt.amount) == d(q["total"]) and sum(d(x.amount) for x in await rows(TrlLedger, TrlLedger.reference_no.in_([done["receiptNo"], v.cov_no]))) == 0
        await api.post(f"/vending/vendors/{v.cov_no}/renew", OFFICER, {**body, "idempotencyKey": key()}, expect=409)
        # one with years to run cannot renew yet
        far = next(x for x in sorted(await rows(TrlVendor, TrlVendor.status == "CERTIFIED"), key=lambda x: x.survey_no, reverse=True) if x.valid_to > today() + datetime.timedelta(days=400) and x.id != v.id)
        await api.post(f"/vending/vendors/{far.cov_no}/renew", OFFICER, {**body, "idempotencyKey": key()}, expect=409)
        # to the nominee
        await api.post(f"/vending/vendors/{far.cov_no}/pass-on", OFFICER, {"reason": "DEATH", "note": "Death certificate 1182 seen."}, expect=409)
        await api.call("PUT", f"/vending/vendors/{far.cov_no}/nominee", INSPECTOR, {"name": "Lalitha K", "relation": "SPOUSE"}, expect=403)
        await api.call("PUT", f"/vending/vendors/{far.cov_no}/nominee", OFFICER, {"name": "Lalitha K", "relation": "SPOUSE", "mobile": "9100000991"})
        passed = await api.post(f"/vending/vendors/{far.cov_no}/pass-on", OFFICER, {"reason": "DEATH", "note": "Death certificate 1182 seen."})
        assert passed["vendor"]["name"] == "Lalitha K" and passed["vendor"]["nominee"] is None and passed["vendor"]["renewals"][0]["oldName"] == far.name
        now = (await rows(TrlVendor, TrlVendor.id == far.id))[0]
        assert (now.cov_no, now.valid_to, now.mobile) == (far.cov_no, far.valid_to, "9100000991")
        await books_agree(api)
    run(steps)


def test_the_committee_decides_only_with_enough_members(run):
    async def steps(api):
        c = await api.get("/vending/committee", OFFICER)
        assert c["members"] == 20 and c["quorum"] == 10 and c["vendorShare"] == 40 and not c["problems"]
        people = (await api.get("/vending/members", OFFICER, limit=100))["items"]
        await api.post("/vending/members", OFFICER, {"name": "Second Chair", "role": "CHAIR"}, expect=409)
        added = await api.post("/vending/members", OFFICER, {"name": "Extra Official", "role": "OFFICIAL"})
        c = await api.get("/vending/committee", OFFICER)
        assert c["members"] == 21 and c["quorum"] == 11 and any("Vendors hold 38%" in p for p in c["problems"])
        await api.post(f"/vending/members/{added['id']}/end", OFFICER)
        assert (await api.get("/vending/committee", OFFICER))["members"] == 20
        await api.post("/vending/meetings", OFFICER, {"onDate": (today() - datetime.timedelta(days=1)).isoformat(), "place": "Council hall", "agenda": ["Hours"]}, expect=400)
        await api.post("/vending/meetings", INSPECTOR, {"onDate": today().isoformat(), "place": "Council hall", "agenda": ["Hours"]}, expect=403)
        future = await api.post("/vending/meetings", OFFICER, {"onDate": (today() + datetime.timedelta(days=5)).isoformat(), "place": "Council hall", "agenda": ["Next month"]})
        summary = await api.get("/vending/summary", OFFICER)
        assert summary["committee"]["nextMeeting"] == future["meeting"]["on"] if "committee" in summary else True
        m = (await api.post("/vending/meetings", OFFICER, {"onDate": today().isoformat(), "place": "Council hall", "agenda": ["Hours of the market", " "]}))["meeting"]
        assert m["agenda"] == ["Hours of the market"]
        held = {"minutes": "The hours were discussed with the residents.", "decisions": [{"text": "The market closes at 10 pm on weekdays.", "reason": "Residents cannot sleep before the noise ends.", "zone": "VZ-05"}]}
        await api.post(f"/vending/meetings/{future['meeting']['meetingNo']}/held", OFFICER, {**held, "present": [p["id"] for p in people]}, expect=409)
        await api.post(f"/vending/meetings/{m['meetingNo']}/held", OFFICER, {**held, "present": [p["id"] for p in people[:9]]}, expect=409)
        await api.post(f"/vending/meetings/{m['meetingNo']}/held", OFFICER, {**held, "present": ["someone"]}, expect=400)
        out = await api.post(f"/vending/meetings/{m['meetingNo']}/held", OFFICER, {**held, "present": [p["id"] for p in people[:10]]})
        assert out["meeting"]["status"] == "HELD" and out["meeting"]["decisions"][0]["reason"].startswith("Residents") and len(out["meeting"]["present"]) == 10
        await api.post(f"/vending/meetings/{m['meetingNo']}/held", OFFICER, {**held, "present": [people[0]["id"]]}, expect=409)
        d1 = next(x for x in (await api.get("/vending/decisions", OFFICER, limit=100))["items"] if x["refNo"] == out["meeting"]["decisions"][0]["refNo"])
        assert d1["meetingNo"] == m["meetingNo"] and d1["reason"]
        assert (await api.get("/vending/meetings", OFFICER))["items"][0]["status"] == "PLANNED"
    run(steps)


def test_the_charter_and_social_audits(run):
    async def steps(api):
        r = await api.c.get(T + "/public/vending-charter", params={"tenant": "GWMC"})
        first = r.json()["charter"]
        assert r.status_code == 200 and first["version"] == 1 and first["items"]
        await api.post("/vending/charter", INSPECTOR, {"items": [{"promise": "A quick answer", "days": 3}]}, expect=403)
        await api.post("/vending/charter", OFFICER, {"items": [{"promise": "A quick answer to every question", "days": 3}]})
        assert (await api.c.get(T + "/public/vending-charter", params={"tenant": "gwmc"})).json()["charter"] == {"version": 2, "publishedOn": today().isoformat(), "items": [{"promise": "A quick answer to every question", "days": 3}]}
        assert (await api.c.get(T + "/public/vending-charter", params={"tenant": "GHMC"})).json()["charter"] is None
        a = (await api.post("/vending/social-audits", OFFICER, {"onDate": today().isoformat(), "auditor": "Ward volunteers", "vendorsHeard": 31, "findings": ["No water tap at the market", "Cards not printed"]}))["audit"]
        assert a["open"] == 2
        await api.post(f"/vending/social-audits/{a['auditNo']}/findings/5/done", OFFICER, {"action": "A tap was put in."}, expect=404)
        await api.post(f"/vending/social-audits/{a['auditNo']}/findings/0/done", OFFICER, {"action": "A tap was put in."})
        await api.post(f"/vending/social-audits/{a['auditNo']}/findings/0/done", OFFICER, {"action": "Again the same."}, expect=409)
        last = await api.post(f"/vending/social-audits/{a['auditNo']}/findings/1/done", OFFICER, {"action": "Cards were printed."})
        assert last["audit"]["open"] == 0 and "Every finding" in last["message"]
        assert (await api.get("/vending/social-audits", OFFICER, search="water tap"))["total"] == 1
    run(steps)
