"""
End-to-end test of the Fire NOC module (app/api/v1/fnc/) against a fresh database.

Run from backend/services/core_service:
    python -m pytest tests/fnc -q

Covers: applicability and issuing authority by height (FNC-N02), exact fees, the fire tower check from 24 m, an application
linked to its property (UPIN), payment, inspection, the deficiency notice and re-inspection (FNC-N08), the second-officer check
before issue, the property check other modules call (TRL-T16), the public QR check, the City Map layers (FNC-N15), the module
catalogue's 17 processes, and that the fire cell's actions and other cities stay closed to others.
"""
import asyncio
import datetime
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="fnc-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fnc.db"
os.environ["PTX_STORAGE_DIR"] = os.path.join(_TMP, "ptx-storage")
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "water-storage")
os.environ["FNC_STORAGE_DIR"] = os.path.join(_TMP, "fnc-storage")
os.environ["ENVIRONMENT"] = "development"
os.environ.setdefault("JWT_DEV_SECRET_FILE", os.path.join(_TMP, "dev-jwt-secret"))

import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.models import ComponentModel  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.main import app  # noqa: E402

P = "/api/v1/fnc"
OFFICER = ("fire.officer@gwmc.gov.in", "Fire@123")
COMMISSIONER = ("commissioner@gwmc.gov.in", "Water@123")
CITIZEN = ("citizen@gmail.com", "Citizen@123")


class Api:
    def __init__(self, client: httpx.AsyncClient):
        self.c = client
        self.tokens = {}

    async def login(self, who) -> None:
        r = await self.c.post("/api/v1/auth/signin", json={"userName": who[0], "password": who[1]})
        assert r.status_code == 200, r.text
        self.tokens[who[0]] = r.json()["accessToken"]

    def h(self, who, tenant="GWMC"):
        return {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[who[0]]}"}

    async def get(self, path, who, expect=200, base=P, **params):
        r = await self.c.get(base + path, headers=self.h(who), params=params)
        assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, body, who, expect=200):
        r = await self.c.post(P + path, headers=self.h(who), json=body)
        assert r.status_code == expect, f"POST {path} -> {r.status_code}: {r.text}"
        return r.json()


def soon(days=2):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days)).isoformat()


async def scenario():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=120) as client:
            api = Api(client)
            for who in (OFFICER, COMMISSIONER, CITIZEN):
                await api.login(who)

            # ---- FNC-N02: who needs a NOC, and who issues it, by height -------------------------------------------------
            async def rule(occ, h):
                return await api.get("/applicability", CITIZEN, occupancy=occ, heightM=h)
            assert (await rule("RESIDENTIAL_HIGHRISE", 20))["nocRequired"] is False
            assert (await rule("RESIDENTIAL_HIGHRISE", 24))["nocRequired"] is True
            assert (await rule("HOSPITAL", 6))["nocRequired"] is True
            assert (await rule("COMMERCIAL", 15))["nocRequired"] is False
            assert (await rule("COMMERCIAL", 16))["nocRequired"] is True
            assert (await rule("COMMERCIAL", 16))["issuingAuthority"].startswith("Director General")
            assert (await rule("COMMERCIAL", 12))["issuingAuthority"] == "Regional Fire Officer"
            assert (await rule("COMMERCIAL", 6))["issuingAuthority"] == "District Fire Officer"
            await api.get("/applicability", CITIZEN, expect=422, occupancy="NOT_A_KIND", heightM=5)

            # ---- exact fees, and the fire tower from 24 m ------------------------------------------------------------------
            base = {"buildingName": "Test Towers", "address": "Test road, Hanamkonda", "occupancy": "RESIDENTIAL_HIGHRISE",
                    "heightM": 30, "floors": 10, "builtUpSqm": 5000, "occupants": 400, "applicantName": "Test Builders",
                    "lat": 18.0101, "lng": 79.5555}
            pre = await api.post("/preview", {**base, "kind": "FINAL"}, CITIZEN)
            assert float(pre["fee"]) == 5000.0  # 10% of Rs 10 x 5,000 sq m
            assert "FIRE_TOWER" in {c["code"] for c in pre["checklist"]} and pre["nocRequired"] is True
            low = await api.post("/preview", {**base, "kind": "FINAL", "heightM": 12}, CITIZEN)
            assert "FIRE_TOWER" not in {c["code"] for c in low["checklist"]}

            # ---- an application on a property, paid ------------------------------------------------------------------------
            upin = f"TEST-{uuid.uuid4().hex[:8].upper()}"
            app_ = await api.post("/applications", {**base, "kind": "PROVISIONAL", "propertyUpin": upin.lower()}, CITIZEN)
            no = app_["appNo"]
            assert app_["propertyUpin"] == upin and app_["status"] == "FEE_DUE" and float(app_["fee"]) == 50000.0
            assert app_["issuingAuthority"].startswith("Director General")
            await api.post(f"/applications/{no}/actions", {"action": "SCHEDULE", "inspectionAt": soon()}, CITIZEN, expect=403)
            paid = await api.post(f"/applications/{no}/pay", {}, CITIZEN)
            assert paid["status"] == "SCRUTINY"

            # ---- another city cannot be reached by changing the header -----------------------------------------------------
            r = await client.get(P + "/applications", headers=api.h(OFFICER, "GHMC"))
            assert r.status_code == 403, r.text

            # ---- inspection finds measures missing: a deficiency notice with a deadline, then a re-inspection -------------
            act = lambda body, who, expect=200: api.post(f"/applications/{no}/actions", body, who, expect)  # noqa: E731
            booked = await act({"action": "SCHEDULE", "inspectionAt": soon()}, OFFICER)
            assert booked["status"] == "INSPECTION"
            codes = [c["code"] for c in booked["checklist"]]
            assert "FIRE_TOWER" in codes  # 30 m: the fire tower and command room are checked too
            async def there():
                """The inspector stands at the building and takes a photo."""
                r = await client.post(f"{P}/applications/{no}/files", headers=api.h(OFFICER), files={"file": ("site.png", b"photo", "image/png")})
                assert r.status_code == 201, r.text
                return {"spot": {"lat": base["lat"], "lng": base["lng"], "accuracyM": 9}, "photos": [r.json()["ref"]]}
            failed = await act({"action": "INSPECT", **await there(), "checklist": {c: c != "FIRE_TOWER" for c in codes}}, OFFICER)
            assert failed["deficiencyDueAt"] and failed["can"]["reinspect"] and not failed["can"]["issue"]
            assert "DEFICIENCY_NOTICE" in {e["action"] for e in failed["events"]}
            await act({"action": "ISSUE"}, COMMISSIONER, expect=409)
            again = await act({"action": "REINSPECT", "inspectionAt": soon(5)}, OFFICER)
            assert again["inspectedAt"] is None and again["can"]["inspect"]
            passed = await act({"action": "INSPECT", **await there(), "checklist": {c: True for c in codes}}, OFFICER)
            assert passed["deficiencyDueAt"] is None

            # ---- the officer who inspected does not issue; a second officer does --------------------------------------------
            await act({"action": "ISSUE"}, COMMISSIONER, expect=409)  # a provisional NOC is judged on the fire plan, which is not given yet
            tower = {"heightM": 30, "floors": 10, "floorSqm": 250, "exits": 2, "staircases": 2, "stairWidthM": 1.25, "travelM": 24, "refugeAreas": 1, "fireLifts": 1, "hydrants": True, "alarms": True}
            plan = {"site": {"roadWidthM": 12, "gateWidthM": 6, "drivewayM": 6, "turningRadiusM": 9}, "blocks": [{**tower, "name": "A", "builtUpSqm": 2500}, {**tower, "name": "B", "builtUpSqm": 2500}]}
            passed = await api.post(f"/applications/{no}/plan", plan, CITIZEN)
            assert passed["planOk"] and {r["code"] for r in passed["planChecks"]} >= {"EXITS", "TRAVEL", "STAIRS", "REFUGE", "FIRE_LIFT", "HYDRANT", "ALARM", "TURNING"}
            assert "SPRINKLERS" not in {r["code"] for r in passed["planChecks"]}  # homes need them from 45 m
            passed = await api.get(f"/applications/{no}", OFFICER)
            assert passed["issueNeedsAnotherOfficer"] is True and passed["can"]["issue"] is False
            await act({"action": "ISSUE"}, OFFICER, expect=409)
            issued = await act({"action": "ISSUE", "remark": "Approved"}, COMMISSIONER)
            assert issued["status"] == "ISSUED" and issued["certificateNo"] and issued["verifyCode"]

            # ---- other modules check the property's NOC; anyone checks the QR -----------------------------------------------
            check = await api.get(f"/register/property/{upin}", COMMISSIONER)
            assert check["valid"] is True and check["noc"]["certificateNo"] == issued["certificateNo"]
            assert (await api.get("/register/property/NO-SUCH-UPIN", COMMISSIONER))["valid"] is False
            public = await client.get(f"{P}/verify/{issued['verifyCode']}")
            assert public.status_code == 200 and public.json()["valid"] is True
            found = await api.get("/applications", COMMISSIONER, search=upin)
            assert [a["appNo"] for a in found["items"]] == [no]

            # ---- FNC-N15: the City Map shows the building and the hydrants to the fire cell, not to citizens -----------------
            feats = (await api.get("/layers/fnc-buildings", COMMISSIONER, base="/api/v1/gis"))["features"]
            assert no in {f["properties"]["appNo"] for f in feats}
            assert (await api.get("/layers/fnc-hydrants", COMMISSIONER, base="/api/v1/gis"))["count"] >= 1
            await api.get("/layers/fnc-buildings", CITIZEN, base="/api/v1/gis", expect=403)

            # ---- dashboard and catalogue ------------------------------------------------------------------------------------
            dash = await api.get("/dashboard", OFFICER)
            assert isinstance(dash["figures"]["feesCollected"], (int, float)) and "deficient" in dash["figures"]
            await api.get("/dashboard", CITIZEN, expect=403)
            async with AsyncSessionLocal() as db:
                comps = (await db.execute(select(ComponentModel.code).where(ComponentModel.parent_module_code == "FNC"))).scalars().all()
            assert {f"FNC-N{i:02d}" for i in range(1, 18)} <= set(comps)


def test_fire_noc_end_to_end():
    asyncio.run(scenario())
