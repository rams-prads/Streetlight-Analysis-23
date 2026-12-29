"""
End-to-end test of Module 5 (Trade Licences), phase 2 (apply, decide, issue), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The new rules are tested on their own first; then the app is started in-process and the licensing desk, the trader's portal,
payment, the certificate, the public check and the Finance posting are driven through the HTTP API with real sign-ins.
When this file runs after the phase 1 test in one process, both share that test's database, so nothing here depends on
what phase 1 changed.
"""
import asyncio
import datetime
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="trl-p2-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.module_kit import today  # noqa: E402
from app.core.trl_calc import (  # noqa: E402
    FeeError, due_date, licence_year_of, registration_needed, temporary_days, temporary_fee, udyam_problem, year_end, year_label,
)
from app.db.trl_seed import DEMO_PASSWORD, _rules  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
REVENUE = "officer@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
ACCOUNTS = "accounts.officer@gwmc.gov.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", REVENUE: "Officer@123", ADMIN: "Admin@123",
             CITIZEN: "Citizen@123", ACCOUNTS: "Finance@123"}


def test_phase2_rules():
    rules = _rules(True)
    d = datetime.date
    # a week's kite stall pays for a week, with no smallest fee
    assert temporary_days(d(2027, 1, 10), d(2027, 1, 16)) == 7
    stall = temporary_fee(rules, 7)
    assert (stall["basis"], stall["total"], stall["raisedToMinimum"]) == ("TEMPORARY", Decimal("350"), False)
    with pytest.raises(FeeError, match="at least one day"):
        temporary_fee(rules, 0)
    assert due_date(d(2026, 11, 20), 15) == d(2026, 12, 5)
    # a hostel needs a Fire NOC above 25 beds; a need with no size applies to every size
    assert not registration_needed({"aboveUnits": 25}, units=25) and registration_needed({"aboveUnits": 25}, units=26)
    assert registration_needed({}, area=10) and not registration_needed({"aboveArea": 10000}, area=9000)
    assert udyam_problem("UDYAM-TS-09-0031872") == "" and "looks like" in udyam_problem("UDYAM-123") and "Give" in udyam_problem("")


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    def headers(self, user, tenant="GWMC"):
        return {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, expect=(200, 201), body=None, tenant="GWMC", base=T, **params):
        r = await self.c.request(method, base + path, headers=self.headers(user, tenant), json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, tenant="GWMC", **params):
        return await self.call("GET", path, user, expect, tenant=tenant, **params)

    async def post(self, path, user, body=None, expect=(200, 201), base=T):
        return await self.call("POST", path, user, expect, body=body or {}, base=base)


PAPER = []  # the one uploaded file the tests attach as every paper the city asks for
PAPER_CODES = {"PHOTO_ID": "Photo ID", "SITE_PHOTO": "Photograph of the premises", "SITE_PLAN": "Site plan", "RENT_AGREEMENT": "Rent agreement",
               "OWNER_NOC": "Owner's consent", "CONSTITUTION_PROOF": "Deed or certificate"}


def papers(*codes):
    """The file attached as each paper asked for; every paper when none is named."""
    return [{"name": PAPER_CODES[c], "ref": PAPER[0], "code": c} for c in (codes or PAPER_CODES)]


def _apply_body(**over):
    body = {"kind": "NEW", "mobile": "9100000701", "declarations": ["1", "2", "3", "4"], "registrations": [], "constitution": "INDIVIDUAL",
            "documents": papers()}
    body.update(over)
    return body


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)
            now = today()
            year = licence_year_of(now)
            r = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN), files={"file": ("paper.pdf", b"%PDF-1.4 paper", "application/pdf")})
            assert r.status_code == 201, r.text
            PAPER.append(r.json()["ref"])

            # ---- who may do what ----------------------------------------------------------------------------
            assert (await api.get("/access", CITIZEN))["permissions"] == ["portal.use"]
            await api.get("/applications", CITIZEN, expect=403)
            await api.get("/portal/setup", OFFICER, expect=403)
            await api.get("/applications", REVENUE, expect=403)

            # ---- the desk: fewest days left first ---------------------------------------------------------------
            summary = await api.get("/applications/summary", OFFICER)
            # five new licences wait on the desk (phase 3 adds changes to a licence beside them)
            assert summary["withDesk"] >= 5 and summary["late"] >= 1 and summary["paymentDue"] >= 1 and summary["returned"] >= 1
            everything = (await api.get("/applications", OFFICER, status="WITH_DESK", limit=100))["items"]
            assert [r["clock"]["daysLeft"] for r in everything] == sorted(r["clock"]["daysLeft"] for r in everything)
            tray = [r for r in everything if r["kind"] in ("NEW", "PART_AREA", "TEMPORARY")]
            assert len(tray) == 5
            fuel = next(r for r in tray if r["title"] == "Bharat Fuel Station")
            assert fuel["title"] == "Bharat Fuel Station" and fuel["clock"]["state"] == "late" and fuel["clock"]["daysLeft"] == -2
            assert fuel["kindText"] == "New licence, fuel station" and fuel["fee"] == 26000
            await api.get("/applications", OFFICER, expect=400, status="LOST")
            await api.get("/applications", OFFICER, expect=422, limit=101)
            assert (await api.get("/applications", OFFICER, search="annapurna"))["total"] == 1

            sheet = await api.get(f"/applications/{fuel['applicationNo']}", OFFICER)
            checks = {c["what"]: c for c in sheet["checks"]}
            assert checks["Fire NOC"]["state"] == "wait" and checks["Petroleum storage licence"]["state"] == "ok"
            assert checks["Inspection"]["state"] == "ok" and "Property" in checks
            assert sheet["working"]["total"] == 26000 and len(sheet["documents"]) == 5 and sheet["notes"][0]["by"] == "System"
            assert "•" in (sheet["mobile"] or "•"), "the desk sees a masked mobile"
            doc = sheet["documents"][0]
            r = await client.get(f"{T}/applications/{fuel['applicationNo']}/documents/{doc['ref']}", headers=api.headers(OFFICER))
            assert r.status_code == 200 and r.content.startswith(b"%PDF")
            r = await client.get(f"{T}/applications/{fuel['applicationNo']}/documents/{uuid.uuid4().hex}.pdf", headers=api.headers(OFFICER))
            assert r.status_code == 404, "only the application's own documents open"

            mill = next(x for x in tray if x["title"] == "Deccan Agro Foods")
            mill_sheet = await api.get(f"/applications/{mill['applicationNo']}", OFFICER)
            mill_checks = {c["what"]: c for c in mill_sheet["checks"]}
            assert mill_checks["Fire NOC"]["state"] == "bad", "a Fire NOC is needed above 10,000 sq ft and was not given"
            assert mill_checks["Udyam registration"]["state"] == "wait", "the officer looks the number up"
            assert mill_sheet["working"]["concessionPercent"] == 50
            assert mill_sheet["fee"] == 33000 and mill_sheet["channel"] == "SINGLE_WINDOW"

            hostel = next(x for x in tray if x["title"] == "Annapurna Ladies Hostel")
            # the hostel rents a Property Tax property; the trader's own tests below use it as a place someone else owns
            rented_upin = (await api.get(f"/applications/{hostel['applicationNo']}", OFFICER))["propertyUpin"]
            assert rented_upin
            assert {c["what"]: c for c in sheet["checks"]}["Property"]["state"] == "wait", "a fuel station on open land has no property record yet"
            atm = next(x for x in tray if x["title"] == "City Co-operative Bank ATM")
            kite = next(x for x in tray if x["kind"] == "TEMPORARY")
            assert atm["fee"] == 500 and atm["kindText"] == "Part of a building", "60 sq ft is raised to the smallest fee"
            assert kite["fee"] == 350 and kite["line"].endswith("7 days")

            # notes: the inspector records a visit; the commissioner reads only
            noted = await api.post(f"/applications/{atm['applicationNo']}/notes", INSPECTOR, {"text": "Visited. One machine, owner's consent seen."})
            assert noted["notes"][-1]["kind"] == "INSPECTION" and noted["notes"][-1]["by"] == "K. Naresh, Licensing inspector"
            await api.post(f"/applications/{atm['applicationNo']}/notes", COMMISSIONER, {"text": "Seen."}, expect=403)
            assert (await api.get(f"/applications/{atm['applicationNo']}", COMMISSIONER))["applicationNo"] == atm["applicationNo"]

            # decisions: return and reject need a reason; only the licensing officer decides
            await api.post(f"/applications/{hostel['applicationNo']}/decide", INSPECTOR, {"decision": "APPROVE"}, expect=403)
            await api.post(f"/applications/{mill['applicationNo']}/decide", OFFICER, {"decision": "RETURN", "note": "No"}, expect=400)
            await api.post(f"/applications/{mill['applicationNo']}/decide", OFFICER, {"decision": "REJECT", "conditions": ["x"], "note": "Not allowed here."},
                           expect=400)
            done = await api.post(f"/applications/{hostel['applicationNo']}/decide", OFFICER, {
                "decision": "APPROVE", "note": "Fit to license.",
                "conditions": ["Refill the fire extinguisher on the second floor by 22 Dec", "Put an exit sign on the terrace stair"]})
            assert done["application"]["status"] == "PAYMENT_DUE" and "2 conditions" in done["message"]
            assert done["application"]["notes"][-1]["kind"] == "DECISION" and done["application"]["notes"][-1]["text"].startswith("Approved. Fit")
            await api.post(f"/applications/{hostel['applicationNo']}/decide", OFFICER, {"decision": "APPROVE"}, expect=409)
            returned = await api.post(f"/applications/{mill['applicationNo']}/decide", OFFICER,
                                      {"decision": "RETURN", "note": "Send the Fire NOC number once the Fire department issues it."})
            assert returned["application"]["status"] == "RETURNED"
            kite_ok = await api.post(f"/applications/{kite['applicationNo']}/decide", OFFICER, {"decision": "APPROVE"})
            assert kite_ok["application"]["status"] == "PAYMENT_DUE" and "temporary licence" in kite_ok["message"]

            # ---- the trader's side -------------------------------------------------------------------------------
            setup = await api.get("/portal/setup", CITIZEN)
            assert setup["name"] == "K. Venkateshwarlu" and len(setup["declarations"]) == 4 and len(setup["roadBands"]) == 3 and setup["wards"]
            mine = (await api.get("/portal/properties", CITIZEN))["items"]
            assert mine and all(p["yours"] for p in mine)
            home = mine[0]
            licences = (await api.get("/portal/licences", CITIZEN))["items"]
            held_count = len(licences)
            assert {x["name"]: x["status"] for x in licences}["Sri Venkateswara Kirana and General Stores"] == "IN_FORCE"
            apps = (await api.get("/portal/applications", CITIZEN))["items"]
            stay = next(a for a in apps if a["title"] == "Venkateshwara Homestay")
            assert stay["status"] == "RETURNED"
            stay_view = await api.get(f"/portal/applications/{stay['applicationNo']}", CITIZEN)
            assert any(n["kind"] == "DECISION" and "police registration" in n["text"] for n in stay_view["notes"])
            assert stay_view["checks"] == [] and all(n["kind"] != "STAFF" for n in stay_view["notes"]), "the trader does not see the desk's working"
            await api.get(f"/portal/applications/{fuel['applicationNo']}", CITIZEN, expect=404)

            # a place the trader rents: the owner's name is shortened and their dues are not shown
            other = await api.get("/portal/property", CITIZEN, number=rented_upin)
            assert not other["yours"] and other["totalDue"] is None and all(len(o.split()[-1]) <= 2 for o in other["owners"] if len(o.split()) > 1)
            await api.get("/portal/property", CITIZEN, number="NOPE-0000", expect=404)

            trades = {t["code"]: t for t in (await api.get("/portal/trades", CITIZEN, limit=100))["items"]}
            assert [n["kind"] for n in trades["tiffin"]["needs"]] == ["FOOD_SAFETY"] and trades["tiffin"]["isGeneral"]
            assert (await api.get("/portal/trades", CITIZEN, search="hostel"))["total"] >= 1
            q = await api.get("/portal/quote", CITIZEN, categoryId=trades["kirana"]["id"], area=180, width=24)
            assert q["fee"] == 500 and q["instant"] and q["working"]["raisedToMinimum"] and q["validTo"] == year_end(year).isoformat()
            q = await api.get("/portal/quote", CITIZEN, categoryId=trades["fuel"]["id"], area=5200, width=60)
            assert not q["instant"] and q["decideDays"] == 15 and {n["kind"] for n in q["needs"]} == {"FIRE_NOC", "PETROLEUM", "POLLUTION"}
            q = await api.get("/portal/quote", CITIZEN, categoryId=trades["hostel"]["id"], units=20)
            assert [n["kind"] for n in q["needs"]] == ["POLICE"], "no Fire NOC at 20 beds"
            first_kite = (now + datetime.timedelta(days=5)).isoformat()
            q = await api.get("/portal/quote", CITIZEN, kind="TEMPORARY", tempFrom=first_kite, tempTo=(now + datetime.timedelta(days=9)).isoformat())
            assert q["fee"] == 250 and q["decideDays"] == 3

            # applying: a general trade on the trader's own property needs its food safety registration to be issued at once
            tiffin = _apply_body(categoryId=trades["tiffin"]["id"], tradeName="Venkateswara Tiffins", propertyNumber=home["upin"], tenure="OWN",
                                 areaSqft=420, roadWidthFt=24)
            await api.post("/portal/applications", CITIZEN, tiffin, expect=400)
            tiffin["registrations"] = [{"kind": "FOOD_SAFETY", "number": "23626012000999", "validTo": f"{year + 4}-05-31"}]
            await api.post("/portal/applications", CITIZEN, {**tiffin, "declarations": ["1"]}, expect=400)
            await api.post("/portal/applications", CITIZEN, {**tiffin, "propertyNumber": rented_upin}, expect=400)
            await api.post("/portal/applications", CITIZEN, {**tiffin, "propertyNumber": rented_upin, "tenure": "RENT", "documents": papers("PHOTO_ID", "SITE_PHOTO")}, expect=400)
            await api.post("/portal/applications", CITIZEN, {**tiffin, "areaSqft": 10_000_00}, expect=400)
            await api.post("/portal/applications", OFFICER, tiffin, expect=403)
            made = await api.post("/portal/applications", CITIZEN, tiffin)
            t_app = made["application"]
            assert t_app["status"] == "PAYMENT_DUE" and t_app["fee"] == 945 and "issued at once" in made["message"]
            assert t_app["working"]["rate"] == 2.25 and t_app["applicant"] == "K. Venkateshwarlu"

            # a trade that needs an inspection goes to the desk, with a document attached
            r = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN),
                                  files={"file": ("consent.pdf", b"%PDF-1.4 consent", "application/pdf")})
            assert r.status_code == 201, r.text
            ref = r.json()["ref"]
            r = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN), files={"file": ("x.exe", b"MZ", "application/octet-stream")})
            assert r.status_code == 400
            meat = await api.post("/portal/applications", CITIZEN, _apply_body(
                categoryId=trades["meat"]["id"], tradeName="Venkateswara Chicken Centre", propertyNumber="GWMC-P-00000003", tenure="RENT",
                areaSqft=150, roadWidthFt=30, note="Small shop, cold room inside."))
            m_app = meat["application"]
            assert m_app["status"] == "WITH_DESK" and m_app["clock"]["daysLeft"] == 15 and m_app["fee"] == 600
            desk_view = await api.get(f"/applications/{m_app['applicationNo']}", OFFICER)
            assert {c["what"]: c["state"] for c in desk_view["checks"]}["Food safety registration"] == "bad"
            await api.post(f"/portal/applications/{m_app['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": "k" * 10}, expect=409)

            # a temporary stall
            stall = await api.post("/portal/applications", CITIZEN, _apply_body(
                kind="TEMPORARY", tradeName="Venkateswara Diwali Stall", activity="Lamps and sweets", wardId=setup["wards"][0]["id"],
                placeNote="Open ground beside the temple", tempFrom=first_kite, tempTo=(now + datetime.timedelta(days=7)).isoformat()))
            assert stall["application"]["status"] == "WITH_DESK" and stall["application"]["fee"] == 150
            await api.post("/portal/applications", CITIZEN, _apply_body(kind="TEMPORARY", tradeName="Too long", activity="Toys",
                                                                        wardId=setup["wards"][0]["id"], placeNote="Ground", tempFrom=first_kite,
                                                                        tempTo=(now + datetime.timedelta(days=90)).isoformat()), expect=400)

            # paying issues the licence at once; paying again with the same key gives the same receipt
            before = await api.get("/establishments/summary", OFFICER)
            key = uuid.uuid4().hex
            paid = await api.post(f"/portal/applications/{t_app['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": key})
            assert paid["licenceNo"].startswith("TL-") and paid["receiptNo"].startswith(f"TLR/{year_label(year)}/") and paid["amount"] == 945
            again = await api.post(f"/portal/applications/{t_app['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": key})
            assert again["receiptNo"] == paid["receiptNo"]
            await api.post(f"/portal/applications/{t_app['applicationNo']}/pay", CITIZEN, {"mode": "CARD", "idempotencyKey": uuid.uuid4().hex}, expect=409)
            cert = paid["certificate"]
            assert cert["licenceNo"] == paid["licenceNo"] and cert["licensee"] == "K. Venkateshwarlu" and cert["how"] == "issued on self-certification"
            assert cert["validTo"] == year_end(year).isoformat() and cert["sample"] and cert["city"] and cert["feePaid"] == 945
            after = await api.get("/establishments/summary", OFFICER)
            assert after["total"] == before["total"] + 1 and after["newThisYear"] == before["newThisYear"] + 1
            # receipts run on from the register's own numbers for the year
            seeded = (await api.get("/establishments", OFFICER, limit=100, renewal="ON_TIME"))["items"]
            highest = max(int(x["thisYear"]["receiptNo"].rsplit("/", 1)[1]) for x in seeded if x["thisYear"] and x["thisYear"]["receiptNo"])
            assert int(paid["receiptNo"].rsplit("/", 1)[1]) > highest

            record = await api.get(f"/establishments/{paid['licenceNo']}", OFFICER)
            assert record["application"]["applicationNo"] == t_app["applicationNo"] and record["years"][0]["outcome"] == "NEW"
            assert [r["kind"] for r in record["registrations"]] == ["FOOD_SAFETY"] and record["registrations"][0]["state"] == "IN_FORCE"
            assert (await api.get(f"/establishments/{paid['licenceNo']}/certificate", OFFICER))["licenceNo"] == paid["licenceNo"]
            not_renewed = (await api.get("/establishments", OFFICER, status="NOT_RENEWED", limit=1))["items"][0]
            await api.get(f"/establishments/{not_renewed['licenceNo']}/certificate", OFFICER, expect=409)
            assert len((await api.get("/portal/licences", CITIZEN))["items"]) == held_count + 1
            assert (await api.get(f"/portal/licences/{paid['licenceNo']}/certificate", CITIZEN))["tradeName"] == "Venkateswara Tiffins"
            await api.get(f"/portal/licences/{not_renewed['licenceNo']}/certificate", CITIZEN, expect=404)

            # answering a returned application sends it back to the desk; once approved and paid, the licence is issued
            await api.post(f"/portal/applications/{t_app['applicationNo']}/resend", CITIZEN, {"note": "Again"}, expect=409)
            back = await api.post(f"/portal/applications/{stay['applicationNo']}/resend", CITIZEN, {"note": "Registered: PS-2026-0331."})
            assert back["application"]["status"] == "WITH_DESK" and back["application"]["clock"]["daysLeft"] == 7
            await api.post(f"/applications/{stay['applicationNo']}/decide", OFFICER, {"decision": "APPROVE", "note": "Police registration seen."})
            stay_paid = await api.post(f"/portal/applications/{stay['applicationNo']}/pay", CITIZEN, {"mode": "NETBANKING", "idempotencyKey": uuid.uuid4().hex})
            assert stay_paid["certificate"]["how"] == "issued after inspection" and stay_paid["amount"] == 900

            # ---- anyone can check a licence: no sign-in, nothing personal -----------------------------------------
            r = await client.get(f"{T}/public/licences/{paid['licenceNo'].lower()}", params={"tenant": "gwmc"})
            assert r.status_code == 200, r.text
            seen = r.json()
            assert seen["found"] and seen["state"] == "IN_FORCE" and seen["tradeName"] == "Venkateswara Tiffins"
            assert not {"licensee", "owner", "mobile", "feePaid"} & set(seen), "the public check shows nothing personal"
            r = await client.get(f"{T}/public/licences/{not_renewed['licenceNo']}", params={"tenant": "GWMC"})
            assert r.json()["state"] == "NOT_RENEWED"
            assert (await client.get(f"{T}/public/licences/TL-1", params={"tenant": "GWMC"})).json() == {"found": False, "city": seen["city"]}
            assert (await client.get(f"{T}/public/licences/{paid['licenceNo']}", params={"tenant": "GHMC"})).json()["found"] is False

            # claiming a licence the trader already holds needs the mobile on it
            await api.post("/portal/licences/claim", CITIZEN, {"licenceNo": "TL-100001", "mobile": "9999999999"}, expect=404)
            from app.db.session import AsyncSessionLocal
            from app.db.trl_models import TrlEstablishment
            async with AsyncSessionLocal() as db:
                held = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.licence_no == "TL-100002"))
            claimed = await api.post("/portal/licences/claim", CITIZEN, {"licenceNo": "tl-100002", "mobile": held.owner_mobile})
            assert claimed["licenceNo"] == "TL-100002" and len((await api.get("/portal/licences", CITIZEN))["items"]) == held_count + 3

            # ---- the money reaches Finance (I-09) ---------------------------------------------------------------
            run = await api.post("/postings/run", ACCOUNTS, base="/api/v1/fin")
            assert run["entries"] >= 4 and run["vouchers"] >= 1 and not [p for p in run["problems"] if "Trade Licences" in p], run
            stuck = await api.call("GET", "/postings/exceptions", ACCOUNTS, base="/api/v1/fin", module="TRL")
            assert stuck["total"] == 0, "every trade licence entry has an account"
            again = await api.post("/postings/run", ACCOUNTS, base="/api/v1/fin")
            assert again["entries"] == 0, "posting twice adds nothing"

            # ---- one city never sees another's applications ---------------------------------------------------------
            assert (await api.get("/applications", ADMIN, tenant="GHMC"))["total"] == 0
            await api.get(f"/applications/{fuel['applicationNo']}", ADMIN, expect=404, tenant="GHMC")


def test_apply_decide_issue_end_to_end():
    asyncio.run(scenario())
