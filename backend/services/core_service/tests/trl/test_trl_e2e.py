"""
End-to-end test of Module 5 (Trade Licences), phase 1 (register and fees), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The fee rules are tested on their own first; then the app is started in-process (lifespan runs the core and module seeds)
and the register, the fee schedules and the calculator are driven through the HTTP API with real sign-ins for each role.
"""
import asyncio
import datetime
import os
import tempfile
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="trl-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["TRL_STORAGE_DIR"] = os.path.join(_TMP, "trl-storage")
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.core.module_kit import today  # noqa: E402
from app.core.trl_calc import (  # noqa: E402
    FeeError, band_labels, concession_applies, late_percent, licence_year_of, scale_labels, validate_rules, work_out, year_label,
)
from app.db.trl_seed import DEMO_PASSWORD, _rules  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
REVENUE = "officer@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, REVENUE: "Officer@123", COMMISSIONER: "Water@123", ADMIN: "Admin@123"}
# the sample register's 2,117 trades, and the demo citizen's kirana and bakery
REGISTER = 2119
BASES = {"A": "AREA_ROAD", "B": "AREA_ROAD", "C": "AREA_ROAD", "D": "AREA_ROAD", "E": "AREA_SCALE", "H": "PER_UNIT", "S": "PER_UNIT"}


def test_fee_rules():
    rules = validate_rules(_rules(True), BASES)
    assert band_labels(rules) == ["Road up to 20 ft", "Road 21 to 30 ft", "Road over 30 ft"]
    assert scale_labels(rules) == ["Small, up to 5,000 sq ft", "Medium, up to 15,000 sq ft", "Large, over 15,000 sq ft"]

    # the road in front sets the band: up to and including its upper width
    assert [work_out(rules, "AREA_ROAD", "A", area=1000, width=w)["step"] for w in (12, 20, 20.5, 30, 31, 80)] == [0, 0, 1, 1, 2, 2]
    # 180 sq ft x Rs 1.50 = Rs 270, raised to the smallest fee
    kirana = work_out(rules, "AREA_ROAD", "A", area=180, width=24)
    assert kirana["worksOut"] == Decimal("270") and kirana["raisedToMinimum"] and kirana["total"] == Decimal("500")
    assert work_out(rules, "AREA_ROAD", "B", area=420, width=34)["total"] == Decimal("1260")
    assert work_out(rules, "PER_UNIT", "H", units=42)["total"] == Decimal("6300")
    # industry by size, not road: 12,000 sq ft is medium scale, and an MSME pays half in its first years
    mill = work_out(rules, "AREA_SCALE", "E", area=12000, width=0, concession=True)
    assert (mill["stepLabel"], mill["fee"], mill["concession"], mill["total"]) == ("Medium scale", Decimal("66000"), Decimal("33000"), Decimal("33000"))
    # a concession never takes a fee below the smallest fee
    small = work_out(rules, "AREA_ROAD", "A", area=300, width=40, concession=True)
    assert (small["fee"], small["total"], small["concession"]) == (Decimal("600"), Decimal("500"), Decimal("100"))
    assert concession_applies(rules, True, 2024, 2026) and not concession_applies(rules, True, 2023, 2026)
    assert not concession_applies(rules, False, 2026, 2026)
    for kwargs, words in [({"area": 0, "width": 20}, "area"), ({"area": 100, "width": 0}, "width"), ({}, "beds or rooms")]:
        with pytest.raises(FeeError, match=words):
            work_out(rules, "PER_UNIT" if not kwargs else "AREA_ROAD", "H" if not kwargs else "A", **kwargs)

    # late fees: on time before the year starts, 25% from 1 April, 50% from 1 July
    d = datetime.date
    assert [late_percent(rules, 2026, x) for x in (d(2026, 3, 31), d(2026, 4, 1), d(2026, 6, 30), d(2026, 7, 1), d(2027, 2, 1))] == [0, 25, 25, 50, 50]
    assert licence_year_of(d(2027, 3, 31)) == 2026 and licence_year_of(d(2027, 4, 1)) == 2027 and year_label(2026) == "2026-27"

    bad = _rules(True)
    for change, words in [
        (lambda r: r["rates"].pop("H"), "Class H needs 1 rate"),
        (lambda r: r["rates"].__setitem__("A", [1, 2]), "Class A needs 3 rates"),
        (lambda r: r["rates"].__setitem__("A", [1, 0, 2]), "more than zero"),
        (lambda r: r.__setitem__("roadBands", [{"upTo": 30}, {"upTo": 20}, {"upTo": None}]), "end above"),
        (lambda r: r.__setitem__("roadBands", [{"upTo": 20}, {"upTo": 30}]), "no upper limit"),
        (lambda r: r.__setitem__("scales", [{"name": "", "upTo": None}]), "name"),
        (lambda r: r.__setitem__("lateSteps", [{"from": "07-01", "percent": 50}, {"from": "04-01", "percent": 25}]), "date order"),
        (lambda r: r.__setitem__("lateSteps", [{"from": "04-01", "percent": 50}, {"from": "07-01", "percent": 25}]), "cannot be smaller"),
        (lambda r: r.__setitem__("lateSteps", [{"from": "13-01", "percent": 25}]), "month-day"),
        (lambda r: r.__setitem__("msmePercent", 120), "MSME concession"),
    ]:
        rules_in = _rules(True)
        change(rules_in)
        with pytest.raises(FeeError, match=words):
            validate_rules(rules_in, BASES)
    assert bad == _rules(True)


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def call(self, method, path, user, expect=(200, 201), body=None, tenant="GWMC", **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}
        r = await self.c.request(method, T + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, tenant="GWMC", **params):
        return await self.call("GET", path, user, expect, tenant=tenant, **params)

    async def post(self, path, user, body=None, expect=(200, 201)):
        return await self.call("POST", path, user, expect, body=body or {})

    async def put(self, path, user, body, expect=200):
        return await self.call("PUT", path, user, expect, body=body)

    async def delete(self, path, user, expect=200):
        return await self.call("DELETE", path, user, expect)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)
            now = today()
            year = licence_year_of(now)

            # ---- who may do what ----------------------------------------------------------------------------
            officer = await api.get("/access", OFFICER)
            assert officer["permissions"] == ["applications.decide", "applications.note", "applications.view", "cases.raise", "cases.view",
                                              "counter.collect", "enterprise.manage", "enterprise.view", "fees.manage", "fees.view", "inspections.assign",
                                              "inspections.view", "map.edit", "map.view", "options.view", "publish.manage", "publish.view", "register.view", "renewals.notify", "renewals.view", "reports.view", "unlicensed.manage",
                                              "unlicensed.view", "vending.enforce", "vending.manage", "vending.view",
                                              "visits.supervise"]
            assert officer["yearLabel"] == year_label(year) and officer["feeSource"] == "SAMPLE"
            assert (await api.get("/access", INSPECTOR))["permissions"] == ["applications.note", "applications.view", "cases.view", "fees.view",
                                                                            "inspections.report", "inspections.view", "map.edit", "map.view",
                                                                            "register.view", "renewals.view", "unlicensed.view", "vending.enforce",
                                                                            "vending.view"]
            assert (await api.get("/access", COMMISSIONER))["permissions"] == ["applications.view", "cases.decide", "cases.view", "enterprise.view", "fees.view",
                                                                               "home.city", "inspections.view", "map.view", "options.manage", "options.view",
                                                                               "publish.view", "register.view",
                                                                               "renewals.view", "reports.view", "unlicensed.view", "vending.view",
                                                                               "visits.supervise"]
            assert (await api.get("/access", REVENUE))["permissions"] == ["fees.view", "map.view", "publish.view", "register.view"]

            # ---- the sample register --------------------------------------------------------------------------
            s = await api.get("/establishments/summary", OFFICER)
            assert s["total"] == REGISTER and s["inForce"] + s["notRenewed"] == REGISTER and s["closed"] == 0
            assert s["newThisYear"] == 271 and s["notRenewed"] >= 214
            assert s["renewedOnTime"] + s["renewedLate"] + s["newThisYear"] == s["inForce"] and s["paidThisYear"] > 0

            await api.get("/establishments", OFFICER, expect=422, limit=101)
            first = await api.get("/establishments", OFFICER, limit=5)
            assert first["total"] == REGISTER and [r["licenceNo"] for r in first["items"]] == [f"TL-{100001 + i}" for i in range(5)]
            assert first["items"][0]["firstYear"] == 2016, "licence numbers run oldest first"
            one = await api.get("/establishments", OFFICER, search="tl-100003")
            assert one["total"] == 1 and one["items"][0]["licenceNo"] == "TL-100003"

            unpaid = await api.get("/establishments", OFFICER, status="NOT_RENEWED", limit=20)
            assert unpaid["total"] == s["notRenewed"]
            owed = [r["owes"] for r in unpaid["items"]]
            assert all(o and o > 0 for o in owed) and owed == sorted(owed, reverse=True), "largest debts first"
            assert all(r["thisYear"]["outcome"] == "NOT_RENEWED" and r["thisYear"]["paid"] == 0 for r in unpaid["items"])
            late = await api.get("/establishments", OFFICER, renewal="LATE", limit=100)
            assert late["total"] == s["renewedLate"] and all(r["thisYear"]["lateFee"] > 0 for r in late["items"])

            wards = (await api.get("/wards", OFFICER))["items"]
            assert wards
            by_ward = [(await api.get("/establishments", OFFICER, wardId=w["id"], limit=1))["total"] for w in wards]
            assert sum(by_ward) == REGISTER and all(by_ward)
            hostels = await api.get("/establishments", OFFICER, classCode="h", limit=100)
            assert hostels["total"] > 0 and {r["classCode"] for r in hostels["items"]} == {"H"}

            # ---- one trade's record ---------------------------------------------------------------------------
            rec = await api.get("/establishments/tl-100001", OFFICER)
            assert rec["licenceNo"] == "TL-100001" and rec["firstYear"] == 2016
            assert [y["year"] for y in rec["years"]] == list(range(year, 2015, -1)), "one licence year each year, newest first"
            assert rec["years"][-1]["outcome"] == "NEW" and all(y["working"] for y in rec["years"])
            assert rec["fee"]["working"]["total"] > 0
            # rates were revised from 1 April 2023: the years before were charged on the older schedule
            schedules = {x["year"]: x for x in rec["years"]}
            assert schedules[2022]["working"]["rate"] != schedules[2023]["working"]["rate"] or rec["tradeClass"]["basis"] == "PER_UNIT"
            if rec["ownerMobile"]:
                assert "•" in rec["ownerMobile"], "mobile numbers are masked"
            await api.get("/establishments/TL-999999", OFFICER, expect=404)

            # a trade that sits in a Property Tax demo property shows the property and what is due on it
            textiles = await api.get("/establishments", OFFICER, search="Sri Venkateswara Textiles")
            assert textiles["total"] >= 1
            linked = next(r for r in textiles["items"] if r["owner"] == "Gopal Gupta")
            linked_rec = await api.get(f"/establishments/{linked['licenceNo']}", OFFICER)
            assert linked_rec["property"] and linked_rec["property"]["upin"] == linked_rec["propertyUpin"]
            assert "totalDue" in linked_rec["property"] and isinstance(linked_rec["water"], list)
            at_property = await api.get("/establishments", OFFICER, upin=linked_rec["propertyUpin"])
            assert [r["licenceNo"] for r in at_property["items"]] == [linked["licenceNo"]]

            # ---- classes, trades and schedules -----------------------------------------------------------------
            classes = (await api.get("/classes", OFFICER))["items"]
            assert [c["code"] for c in classes] == ["A", "B", "C", "D", "E", "H", "S"] and all(c["trades"] > 0 for c in classes)
            cats = {c["code"]: c for c in (await api.get("/categories", OFFICER, limit=100))["items"]}
            assert len(cats) == 29 and cats["atm"]["name"] == "ATM, kiosk or telecom tower" and cats["fuel"]["risk"] == "HIGH" and not cats["fuel"]["isGeneral"] and cats["fuel"]["decideDays"] == 15
            assert cats["kirana"]["isGeneral"] and cats["kirana"]["licences"] > 0
            assert (await api.get("/categories", OFFICER, search="hostel"))["total"] == 1
            high = (await api.get("/categories", OFFICER, risk="HIGH", limit=100))["items"]
            assert high and all(c["risk"] == "HIGH" for c in high)
            assert len(high) == sum(1 for c in cats.values() if c["risk"] == "HIGH")
            await api.get("/categories", OFFICER, risk="SEVERE", expect=422)

            listed = (await api.get("/schedules", OFFICER))["items"]
            assert [x["state"] for x in listed] == ["IN_FORCE", "ENDED"]
            assert listed[1]["endsOn"] == "2023-03-31" and listed[0]["endsOn"] is None
            current = await api.get("/schedules/current", INSPECTOR)
            assert current["effectiveFrom"] == "2023-04-01" and current["bandLabels"][1] == "Road 21 to 30 ft" and current["next"] is None
            assert (await api.get("/schedules/current", OFFICER, on="2020-06-01"))["effectiveFrom"] == "2016-04-01"

            # ---- the calculator --------------------------------------------------------------------------------
            k = await api.get("/fees/work-out", INSPECTOR, categoryId=cats["kirana"]["id"], area=180, width=24)
            assert k["working"]["total"] == 500 and k["working"]["raisedToMinimum"] and k["yearLabel"] == year_label(year)
            h = await api.get("/fees/work-out", INSPECTOR, categoryId=cats["hostel"]["id"], units=42)
            assert h["working"]["total"] == 6300
            m = await api.get("/fees/work-out", INSPECTOR, categoryId=cats["mill"]["id"], area=12000, msme=True)
            assert m["working"]["total"] == 33000 and m["working"]["concession"] == 33000
            old = await api.get("/fees/work-out", INSPECTOR, categoryId=cats["kirana"]["id"], area=800, width=40, on="2021-05-01")
            assert old["working"]["total"] == 1280, "the 2016 rates applied before the 2023 revision"
            await api.get("/fees/work-out", INSPECTOR, expect=400, categoryId=cats["kirana"]["id"], area=180)

            # ---- a new schedule from a date: only ahead of time, only by the licensing officer ------------------
            rates = current["rules"]
            raised = {**rates, "rates": {c: [round(r * 1.1, 2) for r in v] for c, v in rates["rates"].items()}, "minimumFee": 550}
            ahead = (now + datetime.timedelta(days=30)).isoformat()
            body = {"effectiveFrom": ahead, "reference": "Council resolution 214", "rules": raised}
            await api.post("/schedules", INSPECTOR, body, expect=403)
            await api.post("/schedules", OFFICER, {**body, "effectiveFrom": (now - datetime.timedelta(days=1)).isoformat()}, expect=400)
            await api.post("/schedules", OFFICER, {**body, "rules": {**raised, "rates": {**raised["rates"], "H": []}}}, expect=400)
            made = await api.post("/schedules", OFFICER, body)
            assert made["state"] == "UPCOMING" and made["source"] == "NOTIFIED" and made["createdBy"] == OFFICER
            await api.post("/schedules", OFFICER, body, expect=409)
            assert (await api.get("/schedules/current", OFFICER))["next"]["id"] == made["id"]
            later = await api.get("/fees/work-out", OFFICER, categoryId=cats["kirana"]["id"], area=180, width=24, on=ahead)
            assert later["working"]["total"] == 550 and later["schedule"]["reference"] == "Council resolution 214"
            changed = await api.put(f"/schedules/{made['id']}", OFFICER, {**body, "reference": "Council resolution 214 (corrected)"})
            assert changed["reference"].endswith("(corrected)")
            await api.put(f"/schedules/{current['id']}", OFFICER, body, expect=409)
            await api.delete(f"/schedules/{current['id']}", OFFICER, expect=409)
            await api.delete(f"/schedules/{made['id']}", OFFICER)
            assert len((await api.get("/schedules", OFFICER))["items"]) == 2

            # ---- classes and trades are data the city sets ----------------------------------------------------
            await api.post("/classes", OFFICER, {"code": "T", "name": "Tower and kiosk", "basis": "PER_UNIT"}, expect=400)
            await api.post("/classes", INSPECTOR, {"code": "T", "name": "Tower and kiosk", "basis": "PER_UNIT", "unit": "kiosk"}, expect=403)
            tower = await api.post("/classes", OFFICER, {"code": "t", "name": "Towers and kiosks", "basis": "PER_UNIT", "unit": "Kiosk"})
            assert tower["code"] == "T" and tower["unit"] == "kiosk"
            await api.post("/classes", OFFICER, {"code": "T", "name": "Again", "basis": "AREA_ROAD"}, expect=409)
            # a new class has no rates until a schedule gives it some
            await api.post("/schedules", OFFICER, body, expect=400)
            atm = await api.post("/categories", OFFICER, {"code": "kiosk", "name": "Kiosk", "classCode": "T"})
            assert atm["isGeneral"] and atm["decideDays"] == 0
            await api.get("/fees/work-out", OFFICER, expect=400, categoryId=atm["id"], units=1)
            await api.post("/categories", OFFICER, {"code": "tower", "name": "Mobile tower", "classCode": "T", "isGeneral": False}, expect=400)
            await api.put(f"/classes/{tower['id']}", OFFICER, {"name": "Towers and kiosks", "unit": "kiosk", "isActive": False}, expect=409)
            await api.put(f"/categories/{atm['id']}", OFFICER, {"name": "Kiosk", "classCode": "T", "isActive": False})
            off = await api.put(f"/classes/{tower['id']}", OFFICER, {"name": "Towers and kiosks", "unit": "kiosk", "isActive": False})
            assert not off["isActive"]
            await api.post("/categories", OFFICER, {"code": "kiosk2", "name": "Kiosk", "classCode": "T"}, expect=400)
            # with the class out of use, schedules need only the classes in use again
            assert (await api.post("/schedules", OFFICER, body))["state"] == "UPCOMING"
            # an administrator may change the rules too; a revenue officer may only read
            await api.put(f"/categories/{cats['tea']['id']}", REVENUE, {"name": "Tea stall", "classCode": "B"}, expect=403)
            tea = await api.put(f"/categories/{cats['tea']['id']}", ADMIN, {"name": "Tea stall and juice centre", "classCode": "B", "risk": "LOW"})
            assert tea["className"] == "Food and lodging"

            # ---- one city never sees another's register --------------------------------------------------------
            other = await api.get("/establishments/summary", ADMIN, tenant="GHMC")
            assert other["total"] == 0
            await api.get("/establishments/TL-100001", ADMIN, expect=404, tenant="GHMC")
            assert (await api.get("/classes", ADMIN, tenant="GHMC"))["total"] == 0

            # ---- the roles matrix knows the module ----------------------------------------------------------
            r = await client.get("/api/v1/iam/permissions/TRL/matrix",
                                 headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {api.tokens[ADMIN]}"})
            assert r.status_code == 200, r.text
            assert any(p["key"] == "fees.manage" and p["label"] for p in r.json()["permissions"])


def test_register_end_to_end():
    asyncio.run(scenario())
