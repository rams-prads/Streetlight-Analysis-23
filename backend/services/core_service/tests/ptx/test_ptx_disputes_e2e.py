"""
Show-cause notices, hearings, disputed amounts, stays, setback follow-up and road-widening surrenders (SRS PTX-FR-008, 013, 014, 026, 027).
"""
import asyncio
import datetime

import httpx

# sets the throwaway database before the app is imported
from test_ptx_e2e import (  # noqa: E402
    ADMIN, CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, OFFICER, Api, advance, app, finalise_after_window, find, hear_show_cause, serve, show_cause_clock, upin_of,
)


def in_days(n):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=n)).isoformat()


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for who in (ADMIN, OFFICER, INSPECTOR, CASHIER, COMMISSIONER, CITIZEN):
                await api.login(who)
            wards = {w["wardNumber"]: w for w in (await api.get("/me", OFFICER))["wards"]}
            today = datetime.date.today()

            # ---- a self-assessment that declares too little: notice, reply online, hearing, reduced penalty (PTX-FR-008) ----
            home = {"floorNo": 0, "usageCode": "RESIDENTIAL", "constructionCode": "RCC", "builtupSqft": 900}
            filed = await api.post("/cases", {
                "appType": "SELF_ASSESSMENT", "consent": True, "channel": "PORTAL", "mobileNumber": "9100000801", "applicantName": "K. Suresh",
                "property": {"wardId": wards[14]["wardId"], "doorNo": "2-7-801", "address": "2-7-801, Naimnagar", "siteAreaSqyd": 200, "constructionYear": today.year},
                "floors": [home], "owners": [{"fullName": "K. Suresh", "mobileNumber": "9100000801"}], "documents": ["sale-deed"]}, CITIZEN)
            no = filed["applicationNo"]
            declared = filed["proposedAnnualTax"]
            assert (await api.get(f"/cases/{no}", OFFICER))["declared"]["annualTax"] == declared
            await advance(api, no, INSPECTOR, "Documents verified")
            await advance(api, no, INSPECTOR, "Measured: two floors, not one", floors=[home, {**home, "floorNo": 1}])
            approved = await advance(api, no, OFFICER, "Approved with the measured area")
            view = await api.get(f"/cases/{no}", OFFICER)
            sc = view["showCauses"][0]
            assert sc["purpose"] == "UNDER_DECLARATION" and sc["status"] == "DRAFT", sc
            gap = view["proposedAnnualTax"] - declared
            assert abs(sc["proposedAmount"] - gap * 0.25) < 0.02, (sc["proposedAmount"], gap)
            await api.post(f"/show-causes/{sc['caseNo']}/issue", {"grounds": sc["grounds"]}, INSPECTOR, expect=403)
            await api.post(f"/show-causes/{sc['caseNo']}/hearing", {"at": in_days(9), "place": "Main office"}, OFFICER, expect=400)          # not sent yet
            sent = await api.post(f"/show-causes/{sc['caseNo']}/issue", {"grounds": sc["grounds"], "replyDays": 10}, OFFICER)
            assert sent["status"] == "ISSUED" and "served" in sent["statusText"] and sent["replyUntil"] is None
            sheet = await api.get("/field/sheet", INSPECTOR, wardId=wards[14]["wardId"])
            assert find(sheet["noticesToServe"], noticeNo=sent["noticeNo"])["noticeType"] == "SHOW_CAUSE"
            await api.post(f"/notices/{sent['noticeNo']}/service", {"served": False, "reason": "House locked"}, INSPECTOR)
            assert "could not be served" in (await api.get(f"/show-causes/{sc['caseNo']}", OFFICER))["statusText"]
            again = await api.post(f"/show-causes/{sc['caseNo']}/issue", {"grounds": sc["grounds"], "replyDays": 10}, OFFICER)
            assert again["noticeNo"] != sent["noticeNo"]
            await serve(api, again["noticeNo"])
            mine = await api.get("/citizen/account", CITIZEN, number=approved["upin"], mobile="9100000801")
            assert mine["showCauses"][0]["actions"] == ["REPLY"] and mine["showCauses"][0]["replyUntil"]
            # the owner's home page says a notice is waiting
            await api.post("/citizen/my-properties", {"number": approved["upin"], "mobileNumber": "9100000801"}, CITIZEN)
            home = next(p for p in await api.get("/citizen/my-properties", CITIZEN) if p["upin"] == approved["upin"])
            assert [n["caseNo"] for n in home["toAnswer"]] == [sc["caseNo"]] and home["toAnswer"][0]["replyUntil"]
            reply = {"text": "The first floor was finished only last month.", "documents": ["photo-1"]}
            await api.post(f"/citizen/show-causes/{sc['caseNo']}/reply", {**reply, "mobileNumber": "9999999999"}, CITIZEN, expect=404)
            answered = await api.post(f"/citizen/show-causes/{sc['caseNo']}/reply", {**reply, "mobileNumber": "9100000801"}, CITIZEN)
            assert answered["status"] == "REPLIED" and "issuedBy" not in answered
            await api.post(f"/citizen/show-causes/{sc['caseNo']}/reply", {**reply, "mobileNumber": "9100000801"}, CITIZEN, expect=400)
            await api.post(f"/show-causes/{sc['caseNo']}/hearing", {"at": in_days(1), "place": "Main office"}, OFFICER, expect=400)          # too soon
            await api.post(f"/show-causes/{sc['caseNo']}/hearing", {"at": in_days(5), "place": "Main office"}, OFFICER)
            await api.post(f"/show-causes/{sc['caseNo']}/heard", {"attended": True, "note": "Heard"}, OFFICER, expect=400)                    # not yet held
            with show_cause_clock(6):
                await api.post(f"/show-causes/{sc['caseNo']}/heard", {"attended": True, "note": "The owner showed the completion bill."}, OFFICER)
                decision = {"outcome": "REDUCED", "orderText": "Late completion partly accepted.", "amount": 100}
                await api.post(f"/show-causes/{sc['caseNo']}/decide", decision, OFFICER, expect=400)                                          # the sender does not decide
                await api.post(f"/show-causes/{sc['caseNo']}/decide", {**decision, "amount": 99999}, COMMISSIONER, expect=400)
                done = await api.post(f"/show-causes/{sc['caseNo']}/decide", decision, COMMISSIONER)
            assert done["outcome"] == "REDUCED" and done["finalAmount"] == 100 and done["orderNo"], done
            entries = await api.get(f"/properties/{approved['upin']}/ledger", OFFICER)
            penalty = find(entries, component="UNDER_DECLARATION_PENALTY")
            assert penalty["amount"] == 100 and penalty["bucket"] == "FEE"
            assert [e["action"] for e in done["timeline"]][:2] == ["DRAFTED", "ISSUED"]
            await finalise_after_window(api, no, OFFICER)
            # a self-assessment within the allowed difference draws no notice
            assert (await api.get("/show-causes/summary", OFFICER))["decided"] == 1

            # ---- earlier years: an order can drop the case, or charge from a later date (PTX-FR-013) ----
            under = await upin_of(api, "OLD-14-1002")
            two = today.replace(year=today.year - 2, day=1)
            body = {"appType": "BACK_ASSESSMENT", "upin": under, "consent": True, "effectiveFrom": two.isoformat(),
                    "reason": "Built-up area on site is larger than on record",
                    "floors": [{"floorNo": 0, "usageCode": "RESIDENTIAL", "constructionCode": "TILED", "builtupSqft": 1100}]}
            for outcome in ("DROPPED", "REDUCED"):
                back = await api.post("/cases", body, OFFICER)
                await advance(api, back["applicationNo"], OFFICER, "Records checked")
                await advance(api, back["applicationNo"], OFFICER, "Remeasured on site")
                case_no = (await api.get(f"/cases/{back['applicationNo']}", OFFICER))["showCauses"][0]["caseNo"]
                later = {"effectiveFrom": today.replace(year=today.year - 1, day=1).isoformat()} if outcome == "REDUCED" else {}
                ordered = await hear_show_cause(api, case_no, outcome, **later)
                after = await api.get(f"/cases/{back['applicationNo']}", OFFICER)
                if outcome == "DROPPED":
                    assert after["status"] == "REJECTED" and ordered["finalAmount"] == 0, after["status"]
                else:
                    assert after["effectiveFrom"] > two.isoformat() and 0 < ordered["finalAmount"] < ordered["proposedAmount"], (after["effectiveFrom"], ordered)
                    await advance(api, back["applicationNo"], COMMISSIONER, "Approved from the later date")
                    assert (await finalise_after_window(api, back["applicationNo"], OFFICER))["status"] == "COMPLETED"

            # ---- a petition holds the increase out of recovery until it is decided (PTX-FR-026) ----
            before = await api.get(f"/properties/{under}", OFFICER)
            assert before["dispute"] is None
            grounds = "The verandah was measured as a room; the correct area is 700 sq ft."
            pet = await api.post(f"/cases/{back['applicationNo']}/petitions", {"level": "REVISION_PETITION", "grounds": grounds}, OFFICER)
            held = (await api.get(f"/properties/{under}", OFFICER))["dispute"]
            assert held["held"] > 0 and held["recoverable"] < before["dues"]["totalDue"], held
            dispute = find((await api.get("/disputes", OFFICER, search=pet["petitionNo"]))["items"], kind="REVISION_PETITION")
            assert dispute["status"] == "OPEN" and dispute["heldAmount"] == held["held"]
            row = find((await api.get("/arrears/ageing", OFFICER, search=under))["defaulters"]["items"], upin=under)
            assert row["disputed"] > 0 and abs(row["totalDue"] - row["disputed"] - row["recoverable"]) < 0.01, row
            await api.post(f"/disputes/{dispute['disputeNo']}/close", {"outcome": "REJECTED", "orderNo": "X1", "note": "Closing by hand"}, OFFICER, expect=400)
            await api.post(f"/petitions/{pet['petitionNo']}/decide", {"outcome": "REJECT", "remark": "Measured again: the area is right"}, COMMISSIONER)
            assert (await api.get(f"/disputes/{dispute['disputeNo']}", OFFICER))["outcome"] == "REJECTED"
            assert (await api.get(f"/properties/{under}", OFFICER))["dispute"] is None

            # ---- recovery: a stay stops it; a warrant needs a show-cause notice decided against the owner (PTX-FR-027) ----
            await api.post("/recovery/run", None, OFFICER)
            rec = (await api.get("/recovery", OFFICER))["items"][0]
            court = {"upin": rec["upin"], "authority": "High Court for the State of Telangana", "externalNo": "WP 1123/2026",
                     "subject": "Challenge to the half-yearly demand", "heldAmount": 1000, "nextHearingOn": (today + datetime.timedelta(days=2)).isoformat()}
            await api.post("/disputes", {**court, "heldAmount": 99999999}, OFFICER, expect=400)
            await api.post("/disputes", court, INSPECTOR, expect=403)
            case = await api.post("/disputes", court, OFFICER)
            await api.post("/disputes", court, OFFICER, expect=400)                                                                          # the same case twice
            await api.post(f"/disputes/{case['disputeNo']}/events", {"kind": "STAY", "note": "Stay granted"}, OFFICER, expect=422)            # needs the order number
            stayed = await api.post(f"/disputes/{case['disputeNo']}/events", {"kind": "STAY", "note": "Interim stay of recovery", "orderNo": "IA 2/2026"}, OFFICER)
            assert stayed["stayActive"] and stayed["recoverable"] == 0
            assert (await api.get("/disputes", OFFICER, stayed="true"))["total"] == 1
            ageing = await api.get("/arrears/ageing", OFFICER)
            assert (await api.get("/disputes/summary", OFFICER))["held"] == ageing["disputed"] == stayed["totalDue"]                              # both pages hold the same sum
            blocked = await client.post(f"/api/v1/ptx/recovery/{rec['caseNo']}/advance", headers=api.h(OFFICER), json={"remark": "Next step"})
            assert blocked.status_code == 400 and "stayed" in blocked.text
            assert not (await api.post("/notices", {"noticeType": "RECOVERY", "upins": [rec["upin"]]}, OFFICER))["issued"]
            jobs = await api.post("/jobs/daily", None, ADMIN)
            assert jobs["disputeReminders"] == 1, jobs
            await api.post(f"/disputes/{case['disputeNo']}/events", {"kind": "STAY_LIFTED", "note": "Stay vacated"}, OFFICER)
            while True:
                rec = find((await api.get("/recovery", OFFICER))["items"], caseNo=rec["caseNo"])
                assert rec["disputed"] == 1000 and rec["recoverable"] == round(rec["currentDue"] - 1000, 2), rec
                if rec["needsShowCause"]:
                    break
                await api.post(f"/recovery/{rec['caseNo']}/advance", {"remark": "Notice served, still unpaid"}, OFFICER)
            assert rec["nextStage"] == "DISTRAINT_WARRANT"
            await api.post(f"/recovery/{rec['caseNo']}/advance", {"remark": "Issue the warrant"}, OFFICER, expect=400)
            warn = await api.post("/show-causes", {"purpose": "RECOVERY", "caseNo": rec["caseNo"]}, OFFICER)
            assert warn["stage"] == "DISTRAINT_WARRANT" and warn["proposedAmount"] == rec["recoverable"]
            assert (await api.post("/show-causes", {"purpose": "RECOVERY", "caseNo": rec["caseNo"]}, OFFICER))["caseNo"] == warn["caseNo"]    # never two at once
            await api.post(f"/recovery/{rec['caseNo']}/advance", {"remark": "Issue the warrant"}, OFFICER, expect=400)
            await hear_show_cause(api, warn["caseNo"])
            moved = await api.post(f"/recovery/{rec['caseNo']}/advance", {"remark": "No payment after the hearing"}, OFFICER)
            assert moved["stage"] == "DISTRAINT_WARRANT"
            # the owner absent and silent: decided only after the time to answer is over
            seal = await api.post("/show-causes", {"purpose": "RECOVERY", "caseNo": rec["caseNo"]}, OFFICER)
            seal = await api.post(f"/show-causes/{seal['caseNo']}/issue", {"grounds": seal["grounds"]}, OFFICER)
            await serve(api, seal["noticeNo"])
            await api.post(f"/show-causes/{seal['caseNo']}/hearing", {"at": in_days(5), "place": "Main office"}, OFFICER)
            with show_cause_clock(6):
                absent = await api.post(f"/show-causes/{seal['caseNo']}/heard", {"attended": False, "note": "The owner did not come."}, OFFICER)
                assert "DECIDE" not in absent["actions"]
                await api.post(f"/show-causes/{seal['caseNo']}/decide", {"outcome": "DROPPED", "orderText": "Instalments agreed."}, COMMISSIONER, expect=400)
            with show_cause_clock(20):
                await api.post(f"/show-causes/{seal['caseNo']}/decide", {"outcome": "DROPPED", "orderText": "The owner is paying in instalments."}, COMMISSIONER)
            refused = await client.post(f"/api/v1/ptx/recovery/{rec['caseNo']}/advance", headers=api.h(OFFICER), json={"remark": "Attach the property"})
            assert refused.status_code == 400 and "dropped" in refused.text
            # the court settles it with corrected details: a new assessment, bills revised
            settled = await api.post(f"/disputes/{case['disputeNo']}/close", {
                "outcome": "PARTLY_ALLOWED", "orderNo": "WP 1123/2026 dt 1", "note": "Construction year corrected", "effectiveFrom": today.isoformat(),
                "property": {"constructionYear": today.year - 30}}, OFFICER)
            assert settled["status"] == "CLOSED" and settled["result"]["assessmentNo"], settled
            assert (await api.get(f"/properties/{rec['upin']}", OFFICER))["assessment"]["kind"] == "COURT_ORDER"

            # ---- setback: notice, penalty, referral to Town Planning, regularised; then land given up for a road (PTX-FR-014) ----
            short = await upin_of(api, "OLD-35-1008")
            await api.post(f"/properties/{short}/planning-referral", {"note": "Side setback short"}, OFFICER, expect=400)
            re = await api.post("/cases", {"appType": "REASSESSMENT", "upin": short, "consent": True, "reason": "Setback checked on site",
                                           "property": {"approvedSetbackFt": 10, "measuredSetbackFt": 6}}, OFFICER)
            for remark in ("Documents verified", "Measured on site", "Approved"):
                await advance(api, re["applicationNo"], OFFICER, remark)
            await finalise_after_window(api, re["applicationNo"], OFFICER)
            before = await api.get(f"/properties/{short}", OFFICER)
            pending = find(before["openShowCauses"], purpose="SETBACK_PENALTY")
            await api.post("/show-causes", {"purpose": "SETBACK_PENALTY", "upin": short}, OFFICER)                                           # the same draft comes back
            assert (await api.get("/show-causes", OFFICER, search=short))["total"] == 1
            order = await hear_show_cause(api, pending["caseNo"])
            assert "does not make the building regular" in order["effect"] and order["appliesFrom"]
            charged = await api.get(f"/properties/{short}", OFFICER)
            assert charged["assessment"]["annualTax"] == round(before["assessment"]["annualTax"] + order["finalAmount"], 2)
            ref = await api.post(f"/properties/{short}/planning-referral", {"note": "Short by 4 ft on the east side"}, OFFICER)
            await api.post(f"/properties/{short}/planning-referral", {"note": "Again please"}, OFFICER, expect=409)
            await api.post(f"/planning-referrals/{ref['referralNo']}/answer", {"answer": "NO_DEVIATION", "referenceNo": "TP/9", "note": "Measured again"}, OFFICER, expect=400)
            answer = await api.post(f"/planning-referrals/{ref['referralNo']}/answer", {"answer": "REGULARISED", "referenceNo": "TP/2026/88", "note": "Regularised on payment"}, OFFICER)
            assert answer["assessmentNo"]
            regular = await api.get(f"/properties/{short}", OFFICER)
            assert "SETBACK_PENALTY" not in regular["assessment"]["components"] and regular["assessment"]["annualTax"] == before["assessment"]["annualTax"]
            assert (await api.get("/planning-referrals", OFFICER, status="ANSWERED"))["total"] == 1

            site = regular["siteAreaSqyd"]
            give = {"upin": short, "roadName": "Hunter Road", "areaSqyd": 12.5, "surrenderedOn": today.isoformat(), "compensation": "TDR", "documents": ["gift-deed"]}
            await api.post("/surrenders", give, OFFICER, expect=400)                                                                         # needs the certificate number
            await api.post("/surrenders", {**give, "areaSqyd": site, "referenceNo": "TDR/12"}, OFFICER, expect=400)
            await api.post("/surrenders", {**give, "referenceNo": "TDR/12"}, INSPECTOR, expect=403)
            gone = await api.post("/surrenders", {**give, "referenceNo": "TDR/12"}, OFFICER)
            assert gone["siteAfterSqyd"] == site - 12.5 and gone["assessmentNo"] is None                                                     # a building is taxed by its floors
            assert (await api.get(f"/properties/{short}", OFFICER))["siteAreaSqyd"] == site - 12.5
            assert (await api.get("/surrenders", OFFICER, search="Hunter"))["total"] == 1
            assert (await api.get("/disputes/summary", OFFICER))["open"] == 0
            await api.get("/show-causes", CITIZEN, expect=403)


def test_show_cause_disputes_and_setbacks():
    asyncio.run(scenario())
