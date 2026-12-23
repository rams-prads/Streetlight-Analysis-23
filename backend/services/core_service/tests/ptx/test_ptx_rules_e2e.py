"""
Valuation methods, revision limits and trial run, concessions with an end date, rainwater certificates, deeds that change the owner by
themselves, message language, growth and assessments-added reports, and the cut-over check (SRS PTX-FR-003, 006, 012, 015, 016, 022, 032, 037).
"""
import asyncio
import copy
import datetime
from decimal import Decimal

import httpx
import pytest

# sets the throwaway database before the app is imported
from test_ptx_e2e import (  # noqa: E402
    ADMIN, CITIZEN, COMMISSIONER, INSPECTOR, OFFICER, Api, advance, app, finalise_after_window, find, hear_show_cause, upin_of,
)
from app.api.v1.ptx import concessions as concessions_module
from app.core.ptx_calc import applied_reliefs, compute_annual_tax, validate_rules
from app.db.ptx_seed import RULES

FLOOR = {"floorNo": 0, "usageCode": "RESIDENTIAL", "constructionCode": "RCC", "builtupSqft": 1000}
BASE = dict(property_type="BUILT", site_area_sqyd=200, construction_year=2020, ward_number=14, locality_code=None, as_of=datetime.date(2026, 10, 1), floors=[FLOOR])


def test_three_methods_and_location_factors():
    arv = compute_annual_tax(rules=RULES, **BASE)
    assert arv["annualTax"] == Decimal("3304.80") and arv["sheet"]["valueName"] == "ARV"
    values = RULES["monthlyRentalValuePerSqft"]
    unit_area = {**RULES, "method": "UNIT_AREA", "unitAreaValuePerSqft": {z: {u: {c: float(r) * 12 for c, r in cs.items()} for u, cs in us.items()} for z, us in values.items()},
                 "taxRatePercentOfAnnualValue": RULES["taxRatePercentOfArv"]}
    del unit_area["monthlyRentalValuePerSqft"], unit_area["taxRatePercentOfArv"]
    validate_rules(unit_area)
    assert compute_annual_tax(rules=unit_area, **BASE)["annualTax"] == arv["annualTax"]
    with pytest.raises(ValueError, match="capitalValuePerSqft"):
        validate_rules({**RULES, "method": "CAPITAL_VALUE"})
    wide = {**RULES, "locationMethod": "ROAD_WIDTH", "roadWidthBands": [{"fromFt": 0, "toFt": 30, "percent": 90}, {"fromFt": 30, "toFt": None, "percent": 120}],
            "cornerPlotFactorPercent": 110}
    validate_rules(wide)
    corner = compute_annual_tax(rules=wide, location={"widthFt": 40, "corner": True}, **BASE)
    assert corner["components"]["PROPERTY_TAX"] == Decimal("4039.20") and "corner plot" in corner["sheet"]["locationText"]
    assert compute_annual_tax(rules=wide, location={"widthFt": 20}, **BASE)["components"]["PROPERTY_TAX"] == Decimal("2754.00")
    with pytest.raises(ValueError, match="start where"):
        validate_rules({**wide, "roadWidthBands": [{"fromFt": 0, "toFt": 30, "percent": 90}, {"fromFt": 40, "toFt": None, "percent": 120}]})


def test_reliefs_combine_by_rule():
    a, b, c = ({"code": x, "percent": p} for x, p in (("A", 50), ("B", 30), ("C", 5)))
    assert applied_reliefs([c, a, b], {"combine": "HIGHEST"}) == [(a, Decimal("50"))]
    assert applied_reliefs([a, b, c], {"combine": "ADD", "maxPercent": 60}) == [(a, Decimal("50")), (b, Decimal("10"))]
    assert applied_reliefs([{"code": "Full", "percent": 100}, b], {"combine": "ADD", "maxPercent": 60}) == [({"code": "Full", "percent": 100}, Decimal("100"))]


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for who in (ADMIN, OFFICER, INSPECTOR, COMMISSIONER, CITIZEN):
                await api.login(who)
            today = datetime.date.today()
            wards = {w["wardNumber"]: w for w in (await api.get("/me", OFFICER))["wards"]}

            # ---- a scheme benefit with an end date: granted, reminded, renewed, run out (PTX-FR-015) ----
            home = await upin_of(api, "OLD-22-1005")
            before = await api.get(f"/properties/{home}", OFFICER)
            tax = before["assessment"]["annualTax"]
            grant = {"upin": home, "kind": "SCHEME", "name": "Handloom weavers", "percent": 20, "validFrom": today.isoformat(),
                     "validTo": (today + datetime.timedelta(days=20)).isoformat(), "documentRef": "weaver-card"}
            await api.post("/concessions", grant, OFFICER, expect=422)                                       # a scheme needs its application number
            grant["schemeRef"] = "GSC-2026-118"
            await api.post("/concessions", grant, INSPECTOR, expect=403)
            given = await api.post("/concessions", grant, OFFICER)
            await api.post("/concessions", grant, OFFICER, expect=409)
            after = await api.get(f"/properties/{home}", OFFICER)
            assert given["assessmentNo"] == after["assessment"]["assessmentNo"] and abs(after["assessment"]["annualTax"] - tax * 0.8) < 0.05, after["assessment"]
            assert after["concessions"][0]["daysLeft"] == 20
            smaller = await api.post("/concessions", {**grant, "kind": "CONCESSION", "name": "Early digital payer", "percent": 5, "validTo": None}, OFFICER)
            assert (await api.get(f"/properties/{home}", OFFICER))["assessment"]["annualTax"] == after["assessment"]["annualTax"]                # only the highest counts
            assert (await api.get("/concessions", OFFICER, ending="true", search=home))["total"] == 1
            assert (await api.post("/jobs/daily", None, ADMIN))["concessions"] == {"reminded": 1, "ended": 0}
            assert (await api.post("/jobs/daily", None, ADMIN))["concessions"]["reminded"] == 0             # once for each reminder
            renewed = await api.post(f"/concessions/{given['concessionNo']}/renew", {"validTo": (today + datetime.timedelta(days=40)).isoformat(), "documentRef": "card-2"}, OFFICER)
            assert renewed["daysLeft"] == 40
            real_today = concessions_module.today
            concessions_module.today = lambda: today + datetime.timedelta(days=300)
            try:
                ran = await api.post("/jobs/daily", None, ADMIN)
            finally:
                concessions_module.today = real_today
            assert ran["concessions"]["ended"] == 1
            assert (await api.get("/concessions", OFFICER, search=given["concessionNo"]))["items"][0]["status"] == "EXPIRED"
            await api.post(f"/concessions/{smaller['concessionNo']}/end", {"reason": "Given by mistake"}, OFFICER)
            await api.post(f"/concessions/{smaller['concessionNo']}/end", {"reason": "Given by mistake"}, OFFICER, expect=400)

            # ---- an exemption approved through an application carries its last date ----
            ex = await upin_of(api, "OLD-35-1008")
            filed = await api.post("/cases", {"appType": "EXEMPTION", "upin": ex, "consent": True, "documents": ["certificate"],
                                              "property": {"exemptionCode": (await api.get("/admin/codes", OFFICER, list="EXEMPTION"))[0]["code"],
                                                           "exemptionValidTo": (today + datetime.timedelta(days=365)).isoformat()}}, OFFICER)
            await advance(api, filed["applicationNo"], OFFICER, "Certificate checked")
            await advance(api, filed["applicationNo"], OFFICER, "Exemption approved")
            await finalise_after_window(api, filed["applicationNo"], OFFICER)
            listed = (await api.get(f"/properties/{ex}", OFFICER))["concessions"]
            assert listed[0]["kind"] == "EXEMPTION" and listed[0]["validTo"], listed

            # ---- rainwater harvesting: rebate with a certificate; a penalty only after a hearing (PTX-FR-037) ----
            roof = await upin_of(api, "OLD-48-1013")
            plain = (await api.get(f"/properties/{roof}", OFFICER))["assessment"]
            await api.post("/rainwater", {"upin": roof, "status": "CERTIFIED"}, OFFICER, expect=422)
            wet = await api.post("/rainwater", {"upin": roof, "status": "CERTIFIED", "certificateNo": "RWH/77"}, OFFICER)
            lower = (await api.get(f"/properties/{roof}", OFFICER))["assessment"]
            assert wet["assessmentNo"] == lower["assessmentNo"] and abs(lower["annualTax"] - plain["annualTax"] * 0.95) < 0.05
            dry = await api.post("/rainwater", {"upin": roof, "status": "MISSING", "note": "Structure was filled in"}, OFFICER)
            back = (await api.get(f"/properties/{roof}", OFFICER))["assessment"]
            assert back["annualTax"] == plain["annualTax"] and dry["showCauseNo"]                           # rebate gone, no penalty yet
            done = await hear_show_cause(api, dry["showCauseNo"])
            charged = (await api.get(f"/properties/{roof}", OFFICER))["assessment"]
            assert done["finalAmount"] > 0 and charged["components"]["RAINWATER_PENALTY"] == done["finalAmount"]
            await api.post("/rainwater", {"upin": roof, "status": "CERTIFIED", "certificateNo": "RWH/90"}, OFFICER)
            assert (await api.get(f"/properties/{roof}", OFFICER))["assessment"]["annualTax"] == lower["annualTax"]
            assert (await api.get("/rainwater", OFFICER, status="CERTIFIED"))["total"] == 1

            # ---- a deed that matches in full changes the owner by itself; anything less waits for a person (PTX-FR-016) ----
            links = {x["link"]: x["enabled"] for x in await api.get("/integration/links", OFFICER)}
            for link in ("REGISTRATION", "STATE_PLATFORM"):
                if not links[link]:
                    await api.post(f"/integration/links/{link}/toggle", {"enabled": True, "reason": "Testing the link"}, ADMIN)
            sold = await upin_of(api, "OLD-48-1012")
            owner = (await api.get(f"/properties/{sold}", OFFICER))["owners"][0]["fullName"]
            deed = {"deedNo": "9001/2026", "registrationOffice": "SRO Kazipet", "deedDate": today.isoformat(), "deedType": "SALE", "upin": sold, "sellers": [owner],
                    "buyers": [{"fullName": "P. Meena", "mobileNumber": "9100000951"}]}
            partly = await api.post("/integration/registration/deeds", {"deeds": [deed]}, ADMIN)
            assert "fee" in partly["results"][0]["message"] and partly["results"][0]["status"] == "CASE_OPENED", partly
            waiting = await api.get(f"/cases/{partly['results'][0]['applicationNo']}", OFFICER)
            assert waiting["status"] == "IN_PROGRESS"
            await api.post(f"/cases/{waiting['applicationNo']}/actions", {"action": "REJECT", "remark": "Sent again with the fee"}, OFFICER)
            full = await api.post("/integration/registration/deeds", {"deeds": [{**deed, "deedNo": "9002/2026", "mutationFeePaid": 1000, "feeReceiptNo": "SRO-R-55"}]}, ADMIN)
            assert "approved by itself" in full["results"][0]["message"], full
            now = await api.get(f"/properties/{sold}", OFFICER)
            assert [o["fullName"] for o in now["owners"]] == ["P. Meena"] and now["dues"]["totalDue"] == 0
            assert (await api.get(f"/cases/{full['results'][0]['applicationNo']}", OFFICER))["status"] == "COMPLETED"
            for kind, field in (("receipts", "receiptNo"), ("mutations", "newOwners"), ("demand", "demandNo")):
                sent = await api.get(f"/integration/state/changes/{kind}", ADMIN, since=today.replace(year=today.year - 1).isoformat())
                assert sent["total"] > 0 and field in sent["records"][0]
            await api.get("/integration/state/changes/other", ADMIN, since=today.isoformat(), expect=404)

            # ---- messages in the language a person asked for (PTX-FR-022) ----
            assert {x["code"] for x in await api.get("/languages", CITIZEN)} == {"EN", "TE"}
            await api.post("/contact-preference", {"number": sold, "mobile": "9100000999", "language": "TE"}, CITIZEN, expect=404)
            await api.post("/contact-preference", {"number": sold, "mobile": "9100000951", "language": "HI"}, CITIZEN, expect=400)
            await api.post("/contact-preference", {"number": sold, "mobile": "9100000951", "language": "TE", "channel": "WHATSAPP"}, CITIZEN)
            assert (await api.get("/citizen/account", CITIZEN, number=sold, mobile="9100000951"))["contactPreference"] == {"language": "TE", "channel": "WHATSAPP"}
            told = await api.post("/rainwater", {"upin": sold, "status": "CERTIFIED", "certificateNo": "RWH/91"}, OFFICER)
            note = (await api.get("/admin/notifications", ADMIN, search=told["assessmentNo"]))["items"][0]
            assert note["language"] == "TE" and note["channel"] == "WHATSAPP", note

            # ---- a general revision: tried out first, then run within its limits (PTX-FR-012) ----
            rules = copy.deepcopy(next(t for t in await api.get("/rate-tables", OFFICER) if t["inForce"])["rules"])
            rules["monthlyRentalValuePerSqft"] = {z: {u: {c: r * 2 for c, r in cs.items()} for u, cs in us.items()} for z, us in rules["monthlyRentalValuePerSqft"].items()}
            rules["revisionLimits"] = {"maxIncreasePercent": 25, "maxDecreasePercent": 10}
            table = await api.post("/rate-tables", {"effectiveFrom": today.isoformat(), "rules": rules, "reason": "Rates doubled, with a limit"}, OFFICER)
            old = (await api.get(f"/properties/{home}", OFFICER))["assessment"]
            trial = await api.post("/revision/preview", {"rateTableId": table["id"], "wardIds": [wards[22]["wardId"]]}, OFFICER)
            assert trial["limited"] >= 1 and trial["now"] < trial["after"] <= trial["now"] * 1.26, trial
            assert (await api.get(f"/properties/{home}", OFFICER))["assessment"]["assessmentNo"] == old["assessmentNo"]                         # nothing changed
            approval = find((await api.get("/approvals", COMMISSIONER, status="PENDING"))["items"], refNo=f"Rate table v{table['version']}")
            await api.post(f"/approvals/{approval['id']}/decide", {"decision": "APPROVE", "remark": "Council resolution"}, COMMISSIONER)
            await api.post("/revision/run", {"rateTableId": table["id"], "wardIds": [wards[22]["wardId"]]}, OFFICER)
            revised = (await api.get(f"/properties/{home}", OFFICER))["assessment"]
            assert revised["kind"] == "GENERAL_REVISION" and revised["annualTax"] == round(old["annualTax"] * 1.25 + 1e-9, 2), (old["annualTax"], revised["annualTax"])
            # a later change under the same rates and use keeps the limit
            await api.post("/concessions", {**grant, "name": "Weavers again", "validTo": None}, OFFICER)
            kept = (await api.get(f"/properties/{home}", OFFICER))["assessment"]["annualTax"]
            assert abs(kept - revised["annualTax"] * 0.8) < 0.05, (kept, revised["annualTax"])

            # ---- loading earlier years, then the ward totals before cut-over (PTX-FR-003) ----
            record = {"oldAssessmentNo": "CO-1", "ownerName": "K. Raju", "ownerMobile": "9100000961", "address": "1-1-1, Ward 56", "wardNumber": 56, "siteAreaSqyd": 100,
                      "constructionYear": 2000, "builtupSqft": 900, "openingArrears": 500,
                      "yearly": [{"financialYear": "2022-23", "demand": 1000, "collection": 1000}, {"financialYear": "2023-24", "demand": 1200, "collection": 700}]}
            wrong = await api.post("/migration/properties", {"records": [{**record, "openingArrears": 900}], "arrearsAsOf": today.isoformat()}, ADMIN)
            assert "add up" in wrong["exceptions"][0]["reason"]
            loaded = await api.post("/migration/properties", {"records": [record], "arrearsAsOf": today.isoformat()}, ADMIN)
            years = (await api.get(f"/properties/{loaded['created'][0]['upin']}", OFFICER))["earlierYears"]
            assert [y["financialYear"] for y in years] == ["2023-24", "2022-23"] and years[0]["balance"] == 500
            rows = [{"wardNumber": 56, "assessments": 1, "annualDemand": 1000, "arrears": 500, "collection": 1700}]
            await api.post("/migration/cutover-checks", {"source": "CDMA portal", "asOf": today.isoformat(), "rows": [{**rows[0], "wardNumber": 9999}]}, ADMIN, expect=400)
            check = await api.post("/migration/cutover-checks", {"source": "CDMA portal", "asOf": today.isoformat(), "rows": rows}, ADMIN)
            mine = find(check["rows"], wardNumber=56)
            assert "collection" not in mine["differs"] and "assessments" in mine["differs"] and check["differences"] >= 1
            exact = [{"wardNumber": r["wardNumber"], **r["loaded"]} for r in check["rows"]]
            clean = await api.post("/migration/cutover-checks", {"source": "CDMA portal", "asOf": today.isoformat(), "rows": exact}, ADMIN)
            assert clean["differences"] == 0
            await api.post(f"/migration/cutover-checks/{check['checkNo']}/sign", {"note": "Seen it"}, OFFICER, expect=400)          # differences need explaining
            await api.post(f"/migration/cutover-checks/{clean['checkNo']}/sign", {"note": "All wards agree"}, ADMIN, expect=400)    # not the preparer
            assert (await api.post(f"/migration/cutover-checks/{clean['checkNo']}/sign", {"note": "All wards agree"}, OFFICER))["status"] == "SIGNED_OFF"
            listed = await api.get("/migration/cutover-checks", OFFICER)
            assert listed["total"] == 2 and find(listed["items"], checkNo=clean["checkNo"])["status"] == "SIGNED_OFF"
            assert (await api.get(f"/migration/cutover-checks/{check['checkNo']}", OFFICER))["canSign"]

            # ---- growth and new assessments (PTX-FR-032) ----
            await api.post("/admin/settings", {"key": "growth", "value": {"stateGrowthPercentByYear": {"2022-23": 14, "2023-24": 10}}, "effectiveFrom": today.isoformat(),
                                               "reason": "State figures"}, ADMIN)
            growth = await api.get("/reports/growth", OFFICER)
            first, second = growth["rows"][0], growth["rows"][1]
            assert first["financialYear"] == "2022-23" and second["growthPercent"] == -30.0 and second["stateGrowthPercent"] == 12.0 and second["result"] == "NOT_MET", growth["rows"]
            assert growth["rows"][-1]["partial"] and growth["rows"][-1]["result"] is None
            on_record = {r["financialYear"][:4] for r in growth["rows"]}
            assert all(r["growthPercent"] is None for r in growth["rows"] if str(int(r["financialYear"][:4]) - 1) not in on_record), growth["rows"]
            added = await api.get("/reports/assessments-added", OFFICER)
            assert added["added"] == sum(w["added"] for w in added["wards"]) == sum(s["added"] for s in added["sources"]) > 0
            assert (await api.get("/gis/setbacks", OFFICER))["points"] == []


def test_rules_concessions_deeds_and_reports():
    asyncio.run(scenario())
