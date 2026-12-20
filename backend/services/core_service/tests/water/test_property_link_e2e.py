"""
End-to-end test of the Property Tax -> Water link (app/api/v1/water/property_link.py): a citizen who has a property under their
Property Tax account finds the water connection on that property already listed, and can open it, pay and send readings without
typing a consumer number or mobile. Anyone else still cannot.

Run from backend/services/core_service:
    python -m pytest tests/water/test_property_link_e2e.py -q
"""
import asyncio
import datetime
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="wtr-link-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/link.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "water-storage")
os.environ["PTX_STORAGE_DIR"] = os.path.join(_TMP, "ptx-storage")
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.main import app  # noqa: E402

W = "/api/v1/water"
CITIZEN = ("citizen@gmail.com", "Citizen@123")        # has property GWMC-P-00000001 in Property Tax
OTHER_CITIZEN = ("anitha@citizen.in", "Demo@123")      # has a property with no water connection
OFFICER = ("water.officer@gwmc.gov.in", "Water@123")
ADMIN = ("admin@urban.gov.in", "Admin@123")
CONSUMER = "GWMC-W-0000001"                            # K. Venkateshwarlu, H.No 2-4-123, Postal Colony - the citizen's property


class Api:
    def __init__(self, client: httpx.AsyncClient):
        self.c = client
        self.tokens = {}

    async def login(self, who) -> None:
        r = await self.c.post("/api/v1/auth/signin", json={"userName": who[0], "password": who[1]})
        assert r.status_code == 200, r.text
        self.tokens[who[0]] = r.json()["accessToken"]

    def h(self, who):
        return {"X-Tenant-ID": "GWMC", "X-Sub-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[who[0]]}"}

    async def get(self, path, who, expect=200, **params):
        r = await self.c.get(W + path, headers=self.h(who), params=params)
        assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, body, who, expect=(200, 201)):
        r = await self.c.post(W + path, headers=self.h(who), json=body)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"POST {path} -> {r.status_code}: {r.text}"
        return r.json()


async def scenario():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in (CITIZEN, OTHER_CITIZEN, OFFICER, ADMIN):
                await api.login(who)

            # ---- the citizen's property and its water connection are listed with no consumer number typed ----
            mine = await api.get("/citizen/my-connections", CITIZEN)
            assert mine["enabled"] is True
            assert [p["upin"] for p in mine["properties"]] == ["GWMC-P-00000001"]
            assert [c["consumerNo"] for c in mine["connections"]] == [CONSUMER]
            assert mine["connections"][0]["upin"] == "GWMC-P-00000001"
            assert mine["properties"][0]["consumerNos"] == [CONSUMER]

            # ---- they open it, and its bills, with no mobile at all: the property vouches for them ----------
            account = await api.get("/citizen/lookup", CITIZEN, consumerNo=CONSUMER)
            assert account["consumerNo"] == CONSUMER and account["bills"]
            bill = await api.get(f"/citizen/bill/{account['bills'][0]['billNo']}", CITIZEN, consumerNo=CONSUMER)
            assert bill["billNo"] == account["bills"][0]["billNo"]

            # ---- a property with no connection is listed too, with what the apply form needs -----------------
            other = await api.get("/citizen/my-connections", OTHER_CITIZEN)
            assert other["connections"] == []
            prop = other["properties"][0]
            assert prop["consumerNos"] == [] and prop["wardId"] and prop["address"] and prop["contactMobile"]

            # ---- a citizen whose property is not on this connection is still refused ---------------------------
            await api.get("/citizen/lookup", OTHER_CITIZEN, expect=404, consumerNo=CONSUMER)
            await api.get("/citizen/lookup", OTHER_CITIZEN, expect=404, consumerNo=CONSUMER, mobile="9999999999")
            await api.post("/citizen/self-reading", {"consumerNo": CONSUMER, "readingValue": 1, "photoRef": "x"}, OTHER_CITIZEN, expect=404)
            # ... and the old way still works for anyone who knows the registered mobile
            await api.get("/citizen/lookup", OTHER_CITIZEN, consumerNo=CONSUMER, mobile="9000000101")

            # ---- the one-time job that puts UPINs on connections is safe to run again, and staff only ----------
            await api.post("/integration/property-links/run", {}, OFFICER, expect=403)
            again = await api.post("/integration/property-links/run", {}, ADMIN)
            assert again["linked"] == 0 and again["alreadyLinked"] >= 5

            # ---- the city can switch the link off: nothing is listed, and a mobile is needed again -------------
            await api.post("/admin/settings", {
                "key": "integrationLinks", "effectiveFrom": datetime.date.today().isoformat(), "reason": "Switch the property link off to test it",
                "value": {"PTX-CITIZEN": {"module": "Property Tax", "direction": "To Module 2", "enabled": False}},
            }, ADMIN)
            off = await api.get("/citizen/my-connections", CITIZEN)
            assert off == {"enabled": False, "properties": [], "connections": []}
            await api.get("/citizen/lookup", CITIZEN, expect=404, consumerNo=CONSUMER)
            await api.get("/citizen/lookup", CITIZEN, consumerNo=CONSUMER, mobile="9000000101")


def test_property_link_end_to_end():
    asyncio.run(scenario())
