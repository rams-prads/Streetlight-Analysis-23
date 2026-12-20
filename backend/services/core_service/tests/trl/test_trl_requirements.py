"""
What an application must satisfy before a licence is issued (the setting "requirements"), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The rules are data. They are tested on their own first (conditions, the kind of business against its PAN), then through the
trader's quote and application and the desk's view: papers, registrations with the reason for each, property tax, the land use
of the premises, fire and pollution rules from the city's own list, and what a licence keeps of the business. When this file
runs after the other TRL tests in one process they share a database, so every rule it relies on is set here first.
"""
import asyncio
import copy
import json
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="trl-req-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.api.v1.trl.common import DEFAULT_SETTINGS  # noqa: E402
from app.api.v1.trl.requirements import business_problem, documents_missing, matches  # noqa: E402
from app.core.fin_calc import gstin_check_digit  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.trl_models import TrlSetting  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"
PASSWORDS = {OFFICER: DEMO_PASSWORD, CITIZEN: "Citizen@123"}
HOME = "GWMC-P-00000001"  # the trader's own home: residential only, 1,380 sq ft, no property tax unpaid
OWING = "GWMC-P-00000002"  # a property with property tax from earlier unpaid
RULES = DEFAULT_SETTINGS["requirements"]


def gstin(state: str, pan: str) -> str:
    first = f"{state}{pan}1Z"
    return first + gstin_check_digit(first)


def ctx(**over):
    base = {"kind": "NEW", "class_code": "A", "category_code": "kirana", "risk": "LOW", "general": True, "tenure": "OWN", "constitution": "INDIVIDUAL",
            "area": 200.0, "units": 0, "storeys": 2, "residential_only": True, "home_based": False, "pollution": None, "building_approved": False}
    base.update(over)
    return base


def test_conditions_and_business_rules():
    # a rule applies only when every condition holds
    assert matches({"kinds": ["NEW"], "classes": ["A"], "residentialOnly": True, "homeBased": False}, ctx())
    assert not matches({"kinds": ["NEW"], "classes": ["B"]}, ctx())
    assert not matches({"kinds": ["PART_AREA"]}, ctx())
    assert matches({"minStoreys": 2}, ctx()) and not matches({"minStoreys": 3}, ctx())
    assert matches({"minAreaSqft": 200}, ctx()) and not matches({"minAreaSqft": 201}, ctx())
    assert matches({"constitutionsNot": ["INDIVIDUAL"]}, ctx(constitution="LLP")) and not matches({"constitutionsNot": ["INDIVIDUAL"]}, ctx())
    # a condition about what is not yet known never applies, and one the program does not understand never applies either
    assert not matches({"minStoreys": 1}, ctx(storeys=None)) and not matches({"residentialOnly": True}, ctx(residential_only=None))
    assert not matches({"constitutionsNot": ["INDIVIDUAL"]}, ctx(constitution=None)) and not matches({"phaseOfMoon": "full"}, ctx())
    assert matches({"noBuildingApproval": True}, ctx()) and not matches({"noBuildingApproval": True}, ctx(building_approved=True))
    assert matches({"pollution": ["ORANGE"]}, ctx(pollution="ORANGE")) and not matches({"pollution": ["ORANGE"]}, ctx())

    # the kind of business, its PAN and its GST number must agree
    assert business_problem(RULES, None, None, None)[0].startswith("Choose what kind")
    assert business_problem(RULES, "INDIVIDUAL", None, None) == ("", None)
    assert business_problem(RULES, "INDIVIDUAL", " abcpk1234f ", None) == ("", "ABCPK1234F")
    assert "fourth letter is F" in business_problem(RULES, "INDIVIDUAL", "ABCFK1234F", None)[0]
    assert business_problem(RULES, "PARTNERSHIP", "ABCFK1234F", None)[1] == "ABCFK1234F"
    assert business_problem(RULES, "COMPANY", "ABCCK1234F", None)[1] == "ABCCK1234F" and business_problem(RULES, "TRUST", "ABCAK1234F", None)[1]
    assert business_problem(RULES, "OTHER", "ABCGK1234F", None)[1] == "ABCGK1234F", "another kind of body can hold any PAN"
    assert business_problem(RULES, "INDIVIDUAL", "ABC1234567", None)[0].startswith("A PAN has 10")
    g = gstin("36", "ABCPK1234F")
    assert business_problem(RULES, "INDIVIDUAL", None, g) == ("", "ABCPK1234F"), "the PAN is read from the GST number"
    assert "different PAN" in business_problem(RULES, "INDIVIDUAL", "ABCPK9999F", g)[0]
    assert business_problem(RULES, "COMPANY", None, g)[0].startswith("This PAN is for another kind")

    # the papers still to attach are told by the code each attachment carries
    need = [{"code": "PHOTO_ID", "name": "Photo ID"}, {"code": "SITE_PHOTO", "name": "Photograph"}]
    assert documents_missing(need, [{"code": "PHOTO_ID"}, {"name": "no code"}]) == ["Photograph"] and documents_missing(need, []) == ["Photo ID", "Photograph"]


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    def headers(self, user):
        return {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}

    async def get(self, path, user, expect=200, **params):
        r = await self.c.get(T + path, headers=self.headers(user), params=params)
        assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, user, body, expect=(200, 201)):
        r = await self.c.post(T + path, headers=self.headers(user), json=body)
        assert r.status_code in (expect if isinstance(expect, tuple) else (expect,)), f"POST {path} -> {r.status_code}: {r.text}"
        return r.json()


async def set_rules(**changes):
    """The city's rules as shipped, with these changes, from today."""
    value = copy.deepcopy(RULES)
    value.update(changes)
    async with AsyncSessionLocal() as db:
        db.add(TrlSetting(tenant_id="GWMC", key="requirements", value_json=json.dumps(value), effective_from=today(), created_by="test"))
        await db.commit()


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)
            await set_rules()  # other tests may have changed the rules; start from the shipped ones
            r = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN), files={"file": ("paper.pdf", b"%PDF-1.4 paper", "application/pdf")})
            ref = r.json()["ref"]

            def papers(*codes):
                names = {"PHOTO_ID": "Photo ID", "SITE_PHOTO": "Photograph of the premises", "SITE_PLAN": "Site plan", "RENT_AGREEMENT": "Rent agreement",
                         "OWNER_NOC": "Owner's consent", "CONSTITUTION_PROOF": "Deed or certificate"}
                return [{"name": names[c], "ref": ref, "code": c} for c in codes]

            trades = {t["code"]: t for t in (await api.get("/portal/trades", CITIZEN, limit=100))["items"]}
            setup = await api.get("/portal/setup", CITIZEN)
            assert [c["code"] for c in setup["constitutions"]][:2] == ["INDIVIDUAL", "PARTNERSHIP"] and len(setup["declarations"]) == 4

            def body(trade, **over):
                b = {"kind": "NEW", "mobile": "9100000703", "declarations": ["1", "2", "3", "4"], "registrations": [], "constitution": "INDIVIDUAL",
                     "categoryId": trades[trade]["id"], "tradeName": "Test Trader", "propertyNumber": HOME, "tenure": "OWN", "areaSqft": 200,
                     "roadWidthFt": 24, "documents": papers("PHOTO_ID", "SITE_PHOTO")}
                b.update(over)
                return b

            def quote(trade, **over):
                q = {"categoryId": trades[trade]["id"], "area": 200, "width": 24, "propertyNumber": HOME, "tenure": "OWN", "constitution": "INDIVIDUAL"}
                q.update(over)
                return api.get("/portal/quote", CITIZEN, **q)

            # ---- what the trader is told while filling in the form -----------------------------------------------------------
            q = await quote("kirana")
            assert [d["code"] for d in q["documents"]] == ["PHOTO_ID", "SITE_PHOTO"] and not q["blocks"]
            assert not q["instant"] and any("converted" in d for d in q["deskReasons"]), "a shop in a home goes to the desk"
            assert q["decideDays"] == RULES["deskDecideDays"] == 7, "and has the desk's time, not none"
            conv = {n["kind"]: n for n in q["needs"]}
            assert {"CONVERSION", "PARKING"} <= set(conv) and "Master Plan" in " ".join(conv["CONVERSION"]["sources"])
            assert conv["CONVERSION"]["why"] and conv["CONVERSION"]["name"] == "Conversion charges receipt"
            rented = await quote("kirana", tenure="RENT")
            assert [d["code"] for d in rented["documents"]] == ["PHOTO_ID", "SITE_PHOTO", "RENT_AGREEMENT", "OWNER_NOC"]
            firm = await quote("kirana", constitution="PARTNERSHIP")
            assert "CONSTITUTION_PROOF" in {d["code"] for d in firm["documents"]}
            assert "CONSTITUTION_PROOF" not in {d["code"] for d in q["documents"]}
            inspected = await quote("meat")
            assert "SITE_PLAN" in {d["code"] for d in inspected["documents"]}, "a trade that needs an inspection brings the site plan"
            assert "SITE_PLAN" not in {d["code"] for d in q["documents"]}
            # a home-based trade that uses no more than half of what is built is not converted
            small = await quote("tiffin", area=300)
            assert small["instant"] and [n["kind"] for n in small["needs"]] == ["FOOD_SAFETY"] and not small["deskReasons"]
            big = await quote("tiffin", area=800)
            assert not big["instant"] and {"CONVERSION", "PARKING"} <= {n["kind"] for n in big["needs"]}
            # industry cannot be run from a home at all
            mill = await quote("mill", area=900)
            assert mill["blocks"] and "residential" in mill["blocks"][0]
            # nothing about the property is known until it is chosen
            bare = await api.get("/portal/quote", CITIZEN, categoryId=trades["kirana"]["id"], area=200, width=24)
            assert bare["instant"] and not bare["blocks"] and [d["code"] for d in bare["documents"]] == ["PHOTO_ID", "SITE_PHOTO"]
            temp = await api.get("/portal/quote", CITIZEN, kind="TEMPORARY", tempFrom=today().isoformat(), tempTo=today().isoformat())
            assert [d["code"] for d in temp["documents"]] == ["PHOTO_ID"]

            # ---- the application keeps to the same rules -----------------------------------------------------------------------
            await api.post("/portal/applications", CITIZEN, body("mill", areaSqft=900), expect=400)
            r = await client.post(f"{T}/portal/applications", headers=api.headers(CITIZEN), json=body("mill", areaSqft=900))
            assert "residential" in r.json()["detail"]
            await api.post("/portal/applications", CITIZEN, body("tiffin", areaSqft=300, documents=papers("PHOTO_ID")), expect=400)
            r = await client.post(f"{T}/portal/applications", headers=api.headers(CITIZEN), json=body("tiffin", areaSqft=300, documents=papers("PHOTO_ID")))
            assert "Attach Photograph of the premises" in r.json()["detail"]
            await api.post("/portal/applications", CITIZEN, body("tiffin", areaSqft=300, constitution=None), expect=400)
            await api.post("/portal/applications", CITIZEN, body("tiffin", areaSqft=300, constitution="LLP", pan="ABCPK1234F"), expect=400)
            await api.post("/portal/applications", CITIZEN, body("tiffin", areaSqft=300, registrations=[{"kind": "FOOD_SAFETY", "number": "1234"}]), expect=400)
            r = await client.post(f"{T}/portal/applications", headers=api.headers(CITIZEN),
                                  json=body("tiffin", areaSqft=300, registrations=[{"kind": "FOOD_SAFETY", "number": "1234"}]))
            assert "14 digits" in r.json()["detail"]

            # a shop in a home goes to the desk, whatever its trade, with the conversion and parking receipts still to come
            shop = (await api.post("/portal/applications", CITIZEN, body("kirana", tradeName="Home Shop", pan="ABCPK1234F")))["application"]
            assert shop["clock"]["daysLeft"] == 7
            assert shop["status"] == "WITH_DESK" and shop["business"] == {"constitution": "INDIVIDUAL", "name": "Individual or sole proprietor", "pan": "ABCPK1234F"}
            checks = {c["what"]: c for c in (await api.get(f"/applications/{shop['applicationNo']}", OFFICER))["checks"]}
            assert checks["Why the desk decides"]["state"] == "wait" and "converted" in checks["Why the desk decides"]["text"]
            assert checks["Conversion charges receipt"]["state"] == "bad" and "Needed" in checks["Conversion charges receipt"]["text"]
            assert checks["Parking charges receipt"]["state"] == "bad"
            assert checks["Photo ID of the applicant"]["state"] == "ok" and checks["Photograph of the premises"]["state"] == "ok"
            assert checks["Business"]["state"] == "ok" and "ABCPK1234F" in checks["Business"]["text"]
            given = (await api.post("/portal/applications", CITIZEN, body("kirana", tradeName="Home Shop Two", registrations=[
                {"kind": "CONVERSION", "number": "CN-2026-000771"}, {"kind": "PARKING", "number": "PK-2026-000412"}])))["application"]
            checks = {c["what"]: c for c in (await api.get(f"/applications/{given['applicationNo']}", OFFICER))["checks"]}
            assert checks["Conversion charges receipt"]["state"] == "ok" and checks["Parking charges receipt"]["state"] == "ok"
            assert "Business" in checks and checks["Business"]["state"] == "info", "no PAN given"

            # an instant licence keeps the business, and the trade's record shows it
            gst = gstin("36", "ABCPK7777F")
            done = (await api.post("/portal/applications", CITIZEN, body("tiffin", areaSqft=300, tradeName="Home Tiffins", gstin=gst, constitution="INDIVIDUAL",
                                                                       registrations=[{"kind": "FOOD_SAFETY", "number": "23626012000777"}])))["application"]
            assert done["status"] == "PAYMENT_DUE" and done["business"]["pan"] == "ABCPK7777F", "the PAN is read from the GST number"
            paid = await api.post(f"/portal/applications/{done['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": uuid.uuid4().hex})
            record = await api.get(f"/establishments/{paid['licenceNo']}", OFFICER)
            assert record["business"] == {"constitution": "INDIVIDUAL", "name": "Individual or sole proprietor", "pan": "ABCPK7777F"} and record["gstin"] == gst
            seeded = await api.get("/establishments/TL-102118", OFFICER)
            assert seeded["business"]["constitution"] == "INDIVIDUAL" and seeded["business"]["pan"] == seeded["gstin"][2:12], "the demo data agrees with itself"

            # ---- property tax from earlier stops the application, or sends it to the desk, as the city says ----------------------------------
            owing_quote = await quote("kirana", propertyNumber=OWING, tenure="RENT")
            assert owing_quote["blocks"] and "Ask the owner" in owing_quote["blocks"][0] and "₹" not in owing_quote["blocks"][0], "the owner's amount is not shown"
            r = await client.post(f"{T}/portal/applications", headers=api.headers(CITIZEN),
                                  json=body("kirana", propertyNumber=OWING, tenure="RENT", documents=papers("PHOTO_ID", "SITE_PHOTO", "RENT_AGREEMENT", "OWNER_NOC")))
            assert r.status_code == 400 and "Property tax" in r.json()["detail"]
            await set_rules(propertyTax="DESK")
            assert not (await quote("kirana", propertyNumber=OWING, tenure="RENT"))["blocks"]
            assert any("Property tax" in d for d in (await quote("kirana", propertyNumber=OWING, tenure="RENT"))["deskReasons"])
            await set_rules(propertyTax="OFF")
            assert not (await quote("kirana", propertyNumber=OWING, tenure="RENT"))["blocks"]
            await set_rules()

            # ---- the city's own list: fire by storeys, the pollution board's colours -----------------------------------------------------
            await set_rules(rules=[r for r in RULES["rules"] if r["id"] != "FIRE_STOREYS"] +
                            [{"id": "FIRE_LOW", "when": {"kinds": ["NEW"], "classes": ["A"], "minStoreys": 1}, "then": {"registration": "FIRE_NOC"},
                              "why": "Any building of 1 storey or more, in this test", "source": "The test"}])
            fire = await quote("kirana")
            need = next(n for n in fire["needs"] if n["kind"] == "FIRE_NOC")
            assert need["why"] == ["Any building of 1 storey or more, in this test"] and need["sources"] == ["The test"]
            await set_rules(pollution={"byClass": {"A": "RED"}, "byCategory": {"tiffin": "ORANGE", "tea": "WHITE"}})
            assert "red category" in (await quote("kirana"))["blocks"][0]
            assert "POLLUTION" in {n["kind"] for n in (await quote("tiffin", area=300))["needs"]}
            assert "POLL_UNDERTAKING" in {n["kind"] for n in (await quote("tea", area=100))["needs"]}
            await set_rules()
            assert not (await quote("kirana"))["blocks"], "the shipped rules ask for nothing of the kind"


def test_requirements_end_to_end():
    asyncio.run(scenario())
