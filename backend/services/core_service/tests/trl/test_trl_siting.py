"""
End-to-end test of road width and land use when applying (GIS phase G3, docs/TRL_GIS_PLAN.md).

Run from backend/services/core_service:
    python -m pytest tests/trl/test_trl_siting.py -q

The plot's road and land use come from the city's layers. A typed width in another fee band sends the application to the desk
with the reason; the width an officer measures is the one the fee follows, and a difference is listed for Town Planning. An
approximate layer never refuses anyone; a surveyed one the administrator loads comes first and may.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

T, G = "/api/v1/trl", "/api/v1/gis"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
PASSWORDS: dict = {}
PAPERS = {"PHOTO_ID": "Photo ID", "SITE_PHOTO": "Photograph of the premises", "SITE_PLAN": "Site plan", "RENT_AGREEMENT": "Rent agreement",
          "OWNER_NOC": "Owner's consent", "CONSTITUTION_PROOF": "Deed or certificate"}


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    def headers(self, user):
        return {"X-Tenant-ID": "GWMC", "X-Sub-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, expect=(200, 201), body=None, **params):
        r = await self.c.request(method, path, headers=self.headers(user), json=body, params=params)
        wanted = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in wanted, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect, **params)

    async def load(self, kind, features, user=ADMIN, expect=200):
        return await self.call("POST", f"{G}/import", user, expect, body={
            "kind": kind, "reason": "Town Planning's file", "featureCollection": {"type": "FeatureCollection", "features": features}})


def feature(geometry_type, coordinates, **properties):
    return {"type": "Feature", "properties": properties, "geometry": {"type": geometry_type, "coordinates": coordinates}}


async def scenario():
    # imported here: this runs in its own process, with its own database
    import json

    from app.api.v1.trl.common import DEFAULT_SETTINGS
    from app.core import geo
    from app.core.module_kit import today
    from app.db.ptx_models import PtxProperty
    from app.db.session import AsyncSessionLocal
    from app.db.trl_models import TrlSetting
    from app.db.trl_seed import DEMO_PASSWORD
    from app.main import app
    from sqlalchemy import select

    PASSWORDS.update({OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", ADMIN: "Admin@123", CITIZEN: "Citizen@123"})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- the demo layers, marked approximate ------------------------------------------------------------------
            cfg = await api.get(f"{G}/config", OFFICER)
            assert {"city-roads", "city-landuse", "city-places"} <= set(next(v for v in cfg["views"] if v["id"] == "siting")["layers"])
            for layer in ("city-roads", "city-landuse", "city-places"):
                features = (await api.get(f"{G}/layers/{layer}", OFFICER))["features"]
                assert features and all(f["properties"]["approximate"] for f in features), layer

            # ---- the property chosen on the form comes with its road and land use -----------------------------------------
            home = (await api.get(f"{T}/portal/properties", CITIZEN))["items"][0]
            site = (await api.get(f"{T}/portal/property", CITIZEN, number=home["upin"]))["site"]
            road, width = site["road"], site["road"]["widthFt"]
            assert road["approximate"] and width and site["landUse"]["approximate"]
            # a plot away from the trading streets, which the sample master plan keeps residential
            quiet = None
            for n in range(1, 26):
                found = await api.get(f"{T}/portal/property", CITIZEN, (200, 404), number=f"GWMC-P-{n:08d}")
                if ((found.get("site") or {}).get("landUse") or {}).get("code") == "RESIDENTIAL":
                    quiet = found["upin"]
                    break
            assert quiet, "some plots stand away from the trading streets"
            trades = {t["code"]: t for t in (await api.get(f"{T}/portal/trades", CITIZEN, limit=100))["items"]}
            other_width = 12.0 if width > 20 else 60.0

            async def quote(code, w, area=600):
                return await api.get(f"{T}/portal/quote", CITIZEN, categoryId=trades[code]["id"], area=area, width=w, propertyNumber=home["upin"],
                                     tenure="OWN")

            same = await quote("tiffin", width)
            assert same["instant"] and not any("map shows" in r for r in same["deskReasons"])
            differs = await quote("tiffin", other_width)
            assert not differs["instant"] and any("The map shows" in r for r in differs["deskReasons"]), differs

            # ---- applying: the desk checks, and the measured width decides the fee --------------------------------------
            up = await client.post(f"{T}/portal/uploads", headers=api.headers(CITIZEN), files={"file": ("p.pdf", b"%PDF-1.4 p", "application/pdf")})
            assert up.status_code == 201, up.text
            body = {"kind": "NEW", "mobile": "9100000702", "declarations": ["1", "2", "3", "4"], "constitution": "INDIVIDUAL",
                    "registrations": [{"kind": "FOOD_SAFETY", "number": "23626012000998", "validTo": f"{today().year + 3}-05-31"}],
                    "documents": [{"name": n, "ref": up.json()["ref"], "code": c} for c, n in PAPERS.items()],
                    "categoryId": trades["tiffin"]["id"], "tradeName": "Road Test Tiffins", "propertyNumber": home["upin"], "tenure": "OWN",
                    "areaSqft": 600, "roadWidthFt": other_width}
            made = (await api.call("POST", f"{T}/portal/applications", CITIZEN, body=body))["application"]
            assert made["status"] == "WITH_DESK"
            sheet = await api.get(f"{T}/applications/{made['applicationNo']}", OFFICER)
            checks = {c["what"]: c for c in sheet["checks"]}
            assert checks["Road width"]["state"] == "wait" and "measured" in checks["Road width"]["text"]
            assert "on the master plan, approximately" in checks["Land use"]["text"]
            path = f"{T}/applications/{made['applicationNo']}/road-width"
            await api.call("POST", path, COMMISSIONER, 403, body={"widthFt": width})
            await api.call("POST", path, CITIZEN, 403, body={"widthFt": width})
            done = await api.call("POST", path, INSPECTOR, body={"widthFt": width})
            after = done["application"]
            assert after["roadWidthFt"] == width and after["fee"] != made["fee"] and "measured at the place" in done["message"]
            assert after["fee"] == same["fee"], "the fee is the one for the measured width"
            assert {c["what"]: c for c in after["checks"]}["Road width"]["state"] == "ok"
            gaps = await api.get(f"{T}/reports/road-widths", COMMISSIONER)
            mine = next(x for x in gaps["items"] if x["ref"] == made["applicationNo"])
            assert (mine["givenFt"], mine["mapFt"], mine["measuredFt"], mine["differsFrom"]) == (other_width, width, width, "given")
            assert (await api.get(f"{T}/reports/road-widths", COMMISSIONER, search="zzz"))["total"] == 0
            r = await client.get(f"{T}/reports/road-widths/export", headers=api.headers(OFFICER))
            assert r.status_code == 200 and made["applicationNo"] in r.text
            r = await client.get(f"{T}/reports/road-widths", headers=api.headers(INSPECTOR))
            assert r.status_code == 403

            # ---- a visit to a trade charged by its road -------------------------------------------------------------------
            visits = (await api.get(f"{T}/inspections", INSPECTOR, view="all", inspector="me", limit=100))["items"]
            for v in (v for v in visits if v["kind"] == "ROUTINE" and v.get("licenceNo")):
                detail = await api.get(f"{T}/inspections/{v['id']}", INSPECTOR)
                if detail["asksRoadWidth"]:
                    break
            assert detail["asksRoadWidth"]
            measured = detail["roadWidthFt"] + 8
            report = await api.call("POST", f"{T}/inspections/{v['id']}/report", INSPECTOR, body={
                "answers": [{"question": q, "ok": True} for q in detail["questions"]], "roadWidthFt": measured})
            assert "next renewal is charged on it" in report["message"]
            record = await api.get(f"{T}/establishments/{v['licenceNo']}", OFFICER)
            assert record["roadWidthFt"] == measured
            assert v["licenceNo"] in [x["ref"] for x in (await api.get(f"{T}/reports/road-widths", OFFICER, limit=100))["items"]]

            # ---- the administrator loads the city's own files, which come first ---------------------------------------------
            async with AsyncSessionLocal() as db:
                prop = await db.scalar(select(PtxProperty).where(PtxProperty.upin == home["upin"]))
                x, y = prop.longitude, prop.latitude
            dx, dy = 40 / geo.m_per_deg_lng(y), 5 / geo.M_PER_DEG_LAT
            line = [[x - dx, y + dy], [x + dx, y + dy]]
            await api.load("ROAD", [feature("LineString", line, name="Surveyed Road", width_ft=18)], user=OFFICER, expect=403)
            loaded = await api.load("ROAD", [
                feature("LineString", line, name="Surveyed Road", width_ft=18, notified="no"),
                feature("LineString", [[x + 5 * dx, y], [x + 6 * dx, y]], highway="residential", name="Lane from OpenStreetMap"),
                feature("Point", [x, y], name="Not a road"),
            ])
            assert (loaded["created"], loaded["invalidCount"]) == (2, 1)
            roads = {f["properties"]["name"]: f["properties"] for f in (await api.get(f"{G}/layers/city-roads", OFFICER))["features"]}
            assert roads["Surveyed Road"]["widthFt"] == 18 and not roads["Surveyed Road"]["approximate"] and roads["Surveyed Road"]["band"] == "NARROW"
            assert roads["Lane from OpenStreetMap"]["widthFt"] == 30 and roads["Lane from OpenStreetMap"]["approximate"]
            again = await api.load("ROAD", [feature("LineString", line, name="Surveyed Road", width_ft=18)])
            assert (again["created"], again["replaced"]) == (1, 0) or (again["created"], again["replaced"]) == (0, 1)
            site = (await api.get(f"{T}/portal/property", CITIZEN, number=home["upin"]))["site"]
            assert site["road"]["name"] == "Surveyed Road" and site["road"]["widthFt"] == 18 and not site["road"]["approximate"]

            # ---- an approximate master plan only sends to the desk; a surveyed one refuses --------------------------------
            industry = next(c for c, t in sorted(trades.items()) if (t.get("classCode") or (t.get("tradeClass") or {}).get("code")) == "E")
            area_q = dict(categoryId=trades[industry]["id"], area=600, width=18, propertyNumber=quiet, tenure="RENT")
            async with AsyncSessionLocal() as db:
                other = await db.scalar(select(PtxProperty).where(PtxProperty.upin == quiet))
                qx, qy = other.longitude, other.latitude
            q = await api.get(f"{T}/portal/quote", CITIZEN, **area_q)
            assert not any("keeps this land residential" in b for b in q["blocks"])
            assert any("only approximate" in r for r in q["deskReasons"]), q["deskReasons"]
            sx, sy = 30 / geo.m_per_deg_lng(qy), 30 / geo.M_PER_DEG_LAT
            ring = [[qx - sx, qy - sy], [qx + sx, qy - sy], [qx + sx, qy + sy], [qx - sx, qy + sy], [qx - sx, qy - sy]]
            loaded = await api.load("LANDUSE", [feature("Polygon", [ring], name="Colony", landuse="residential"),
                                                feature("Polygon", [ring], name="Odd", landuse="quarry")])
            assert (loaded["created"], loaded["unmatchedCount"]) == (1, 1)
            q = await api.get(f"{T}/portal/quote", CITIZEN, **area_q)
            assert any("keeps this land residential" in b for b in q["blocks"]), q

            # ---- a distance rule, once the city sets one ------------------------------------------------------------------
            await api.load("PLACE", [feature("Point", [x + dx / 4, y], name="Primary School", amenity="school")])
            rules = json.loads(json.dumps(DEFAULT_SETTINGS["requirements"]))
            rules["rules"].append({"id": "NEAR_SCHOOL", "when": {"kinds": ["NEW"], "categories": ["tiffin"], "nearPlace": {"kinds": ["SCHOOL"], "withinM": 100}},
                                   "then": {"desk": "A school stands within 100 m."}, "why": "test", "source": "test"})
            async with AsyncSessionLocal() as db:
                db.add(TrlSetting(tenant_id="GWMC", key="requirements", value_json=json.dumps(rules), effective_from=today(), created_by="test"))
                await db.commit()
            q = await quote("tiffin", 18)
            assert "A school stands within 100 m." in q["deskReasons"], q["deskReasons"]

            status = {k["kind"]: k for k in (await api.get(f"{G}/shapes/status", ADMIN))["kinds"]}
            assert status["ROAD"]["surveyed"] >= 1 and status["ROAD"]["approximate"] >= 1 and status["LANDUSE"]["surveyed"] == 1


def test_trl_siting_end_to_end():
    """In its own process and database: this journey loads city files and changes rules, which other tests do without."""
    tmp = tempfile.mkdtemp(prefix="trl-siting-")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp}/trl.db", "WATER_STORAGE_DIR": os.path.join(tmp, "storage"),
           "TRL_STORAGE_DIR": os.path.join(tmp, "trl-storage"), "ENVIRONMENT": "development", "PYTHONPATH": str(root)}
    done = subprocess.run([sys.executable, __file__], cwd=root, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-6000:]


if __name__ == "__main__":
    asyncio.run(scenario())
