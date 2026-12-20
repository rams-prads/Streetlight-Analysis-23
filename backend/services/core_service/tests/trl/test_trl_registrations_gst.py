"""
The business's GST number on a trade licence, against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

A trader may give the business's GST number when applying. It is optional; a number of the wrong shape, with the wrong check
character or from another state is refused; a good one is kept as one of the trade's registrations, checked on the desk
(with any other licence carrying the same number), found by the register's search and shown on the trade's record.
"""
import asyncio
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="trl-gst-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.fin_calc import gstin_check_digit  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"
PASSWORDS = {OFFICER: DEMO_PASSWORD, CITIZEN: "Citizen@123"}


def gstin(state: str, pan: str) -> str:
    first = f"{state}{pan}1Z"
    return first + gstin_check_digit(first)


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def call(self, method, path, user, expect, body=None, **params):
        headers = {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}
        r = await self.c.request(method, T + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect, **params)

    async def post(self, path, user, body, expect=(200, 201)):
        return await self.call("POST", path, user, expect, body=body)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- the seeded register carries GST numbers for the larger trades ---------------------------------------
            wholesale = (await api.get("/establishments", OFFICER, classCode="C", limit=1))["items"][0]
            record = await api.get(f"/establishments/{wholesale['licenceNo']}", OFFICER)
            number = record["gstin"]
            assert number and len(number) == 15 and number[-1] == gstin_check_digit(number[:14])
            assert any(g["kind"] == "GST" and g["number"] == number and g["validTo"] is None for g in record["registrations"])
            state = number[:2]
            found = await api.get("/establishments", OFFICER, search=number.lower())
            assert [x["licenceNo"] for x in found["items"]] == [wholesale["licenceNo"]], "the GST number finds the business"

            # ---- applying with a GST number --------------------------------------------------------------------------
            home = (await api.get("/portal/properties", CITIZEN))["items"][0]
            trades = {t["code"]: t for t in (await api.get("/portal/trades", CITIZEN, limit=100))["items"]}
            r = await client.post(f"{T}/portal/uploads", headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {api.tokens[CITIZEN]}"},
                                  files={"file": ("paper.pdf", b"%PDF-1.4 paper", "application/pdf")})
            ref = r.json()["ref"]
            papers = [{"name": n, "ref": ref, "code": c} for c, n in (("PHOTO_ID", "Photo ID"), ("SITE_PHOTO", "Photograph of the premises"),
                                                                      ("SITE_PLAN", "Site plan"))]
            body = {"kind": "NEW", "mobile": "9100000702", "declarations": ["1", "2", "3", "4"], "registrations": [], "documents": papers,
                    "constitution": "INDIVIDUAL",
                    "categoryId": trades["meat"]["id"], "tradeName": "Venkateswara Mutton Shop", "propertyNumber": home["upin"], "tenure": "OWN",
                    "areaSqft": 160, "roadWidthFt": 24}
            mine = gstin(state, "ABCPV4321K")
            for bad in ("36ABCDE1234", mine[:14] + ("A" if mine[14] != "A" else "B"), gstin("27" if state != "27" else "29", "ABCPV4321K")):
                await api.post("/portal/applications", CITIZEN, {**body, "gstin": bad}, expect=400)
            r = await client.post(f"{T}/portal/applications", headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {api.tokens[CITIZEN]}"},
                                  json={**body, "gstin": gstin("27" if state != "27" else "29", "ABCPV4321K")})
            assert "another state" in r.json()["detail"]

            # spaces and small letters are fine; the number is kept as the certificate prints it
            spaced = f"{mine[:2]} {mine[2:12].lower()} {mine[12:]}"
            made = (await api.post("/portal/applications", CITIZEN, {**body, "gstin": spaced}))["application"]
            sheet = await api.get(f"/applications/{made['applicationNo']}", OFFICER)
            assert {r["kind"]: r["number"] for r in sheet["registrations"]}["GST"] == mine
            check = {c["what"]: c for c in sheet["checks"]}["GST registration"]
            assert check["state"] == "ok" and "ABCPV4321K" in check["text"]

            # the same number as a licence already in force: the desk sees both, as one business may trade in several places
            kind_of = {"P": "INDIVIDUAL", "F": "PARTNERSHIP", "C": "COMPANY"}[number[5]]  # the fourth letter of the PAN inside the number
            deed = [{"name": "Deed", "ref": ref, "code": "CONSTITUTION_PROOF"}]
            again = (await api.post("/portal/applications", CITIZEN, {**body, "tradeName": "Venkateswara Meat Mart", "gstin": number,
                                                                    "constitution": kind_of, "documents": papers + (deed if kind_of != "INDIVIDUAL" else [])}))["application"]
            check = {c["what"]: c for c in (await api.get(f"/applications/{again['applicationNo']}", OFFICER))["checks"]}["GST registration"]
            assert check["state"] == "info" and any(wholesale["licenceNo"] in i for i in check["items"])

            # without one: nothing is asked and nothing is checked
            plain = (await api.post("/portal/applications", CITIZEN, {**body, "tradeName": "Venkateswara Fresh Meat"}))["application"]
            checks = {c["what"] for c in (await api.get(f"/applications/{plain['applicationNo']}", OFFICER))["checks"]}
            assert "GST registration" not in checks

            # ---- the trader's own licences carry one number, and the trader can change it ----------------------------
            mine_now = (await api.get("/portal/licences", CITIZEN))["items"]
            numbers = [x["gstin"] for x in mine_now if x["gstin"]]
            assert len(numbers) >= 2 and len(set(numbers)) == 1, "one business, one number across its places (a licence issued since has none)"
            kirana = next(x for x in mine_now if "Kirana" in x["name"])
            await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", OFFICER, {"gstin": mine}, expect=403)
            await api.post(f"/portal/licences/{wholesale['licenceNo']}/gst", CITIZEN, {"gstin": mine}, expect=404)
            await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": "36ABCDE1234"}, expect=400)
            other = gstin("27" if state != "27" else "29", "ABCPV4321K")
            await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": other}, expect=400)
            same = await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": kirana["gstin"]})
            assert "already" in same["message"]
            changed = await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": spaced})
            assert changed["gstin"] == mine and kirana["gstin"] != mine
            assert (await api.get(f"/establishments/{kirana['licenceNo']}", OFFICER))["business"]["pan"] == mine[2:12], "the PAN moves with the GST number"
            firm_number = gstin(state, "ABCFV4321K")
            r = await client.post(f"{T}/portal/licences/{kirana['licenceNo']}/gst", headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {api.tokens[CITIZEN]}"},
                                  json={"gstin": firm_number})
            assert r.status_code == 400 and "another kind of business" in r.json()["detail"], "a firm's number does not fit a sole proprietor"
            assert (await api.get(f"/establishments/{kirana['licenceNo']}", OFFICER))["gstin"] == mine, "the licensing section sees it at once"
            assert {x["licenceNo"]: x["gstin"] for x in (await api.get("/portal/licences", CITIZEN))["items"]}[kirana["licenceNo"]] == mine
            cleared = await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": None})
            assert cleared["gstin"] is None and (await api.get(f"/establishments/{kirana['licenceNo']}", OFFICER))["gstin"] is None
            again = await api.post(f"/portal/licences/{kirana['licenceNo']}/gst", CITIZEN, {"gstin": mine})
            assert again["gstin"] == mine and "now the GST number" in again["message"]

            # the desk's own applications: a large new one carries a number already
            tray = (await api.get("/applications", OFFICER, limit=100))["items"]
            fuel = next(x for x in tray if x["title"] == "Bharat Fuel Station")
            assert "GST registration" in {c["what"] for c in (await api.get(f"/applications/{fuel['applicationNo']}", OFFICER))["checks"]}


def test_gst_number_on_a_licence():
    asyncio.run(scenario())
