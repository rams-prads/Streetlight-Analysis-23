"""
End-to-end test of vending zones and spots on the City Map (GIS phase G4, docs/TRL_GIS_PLAN.md).

Run from backend/services/core_service:
    python -m pytest tests/trl/test_trl_vend_map.py -q

The map's spots must agree with the zones: each zone's vacant spots are the ones its register has free. A sample outline never
suggests a fine; a drawn one does. Spots lie inside their zone. A vendor away from their own zone is said to be, and a lottery
leaves no spot vacant that it filled.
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
COLLECTOR = "bill.collector@gwmc.gov.in"
PASSWORDS: dict = {}
LAYERS = ("trl-vend-zones", "trl-vend-spots", "trl-vend-units", "trl-vend-actions")


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def call(self, method, path, user, expect=200, body=None, **params):
        headers = {"X-Tenant-ID": "GWMC", "X-Sub-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}
        r = await self.c.request(method, path, headers=headers, json=body, params=params)
        assert r.status_code == expect, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user=OFFICER, expect=200, **params):
        return await self.call("GET", path, user, expect, **params)

    async def features(self, layer_id, user=OFFICER):
        return (await self.get(f"{G}/layers/{layer_id}", user))["features"]

    async def here(self, point, vendor=None, user=INSPECTOR):
        return await self.get(f"{T}/vending/here", user, lng=point[0], lat=point[1], **({"vendor": vendor} if vendor else {}))


async def scenario():
    # imported here: this runs in its own process, with its own database
    from app.core import geo
    from app.db.trl_seed import DEMO_PASSWORD
    from app.main import app

    PASSWORDS.update({OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", COLLECTOR: "Ptax@123"})

    def square(centre, metres):
        dx, dy = metres / geo.m_per_deg_lng(centre[1]), metres / geo.M_PER_DEG_LAT
        x, y = centre
        return [[x - dx, y - dy], [x + dx, y - dy], [x + dx, y + dy], [x - dx, y + dy]]

    def east(point, metres):
        return [point[0] + metres / geo.m_per_deg_lng(point[1]), point[1]]

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- who sees and who draws ------------------------------------------------------------------------------
            for user, draws, asks in ((OFFICER, True, True), (INSPECTOR, False, True), (COMMISSIONER, False, False), (COLLECTOR, False, False)):
                cfg = await api.get(f"{G}/config", user)
                assert (cfg["canMapVending"], cfg["canVendingHere"]) == (draws, asks), user
            views = {v["id"]: v["layers"] for v in (await api.get(f"{G}/config", COMMISSIONER))["views"]}
            assert {"trl-vend-zones", "trl-vend-spots", "trl-vend-units"} <= set(views["vending"])
            assert not {x["id"] for x in (await api.get(f"{G}/layers", COLLECTOR))["layers"]} & set(LAYERS)
            await api.get(f"{G}/layers/trl-vend-zones", COLLECTOR, 403)

            # ---- the map agrees with the zones ---------------------------------------------------------------------------
            register = {z["code"]: z for z in (await api.get(f"{T}/vending/zones", limit=100))["items"]}
            outlines = {f["properties"]["code"]: f for f in await api.features("trl-vend-zones")}
            assert set(outlines) == set(register) and all(f["properties"]["approximate"] for f in outlines.values())
            spots = await api.features("trl-vend-spots")
            for code, z in register.items():
                mine = [s for s in spots if s["properties"]["zone"] == code]
                if z["kind"] == "NONE":
                    assert not mine
                    continue
                assert len(mine) == z["spots"], code
                assert sum(1 for s in mine if s["properties"]["state"] == "VACANT") == z["free"], code
                assert all(geo.contains(outlines[code]["geometry"], *s["geometry"]["coordinates"]) for s in mine), code
            listed = {z["code"]: z for z in (await api.get(f"{T}/vending/map/zones", limit=100))["items"]}
            assert all(z["shape"]["approximate"] and z["placed"] == z["spots"] for z in listed.values())

            none_zone = next(c for c, z in sorted(register.items()) if z["kind"] == "NONE")
            restricted = next(c for c, z in sorted(register.items()) if z["kind"] == "RESTRICTED" and z["free"] and z["waiting"] > z["free"])
            gate = list(geo.centroid(outlines[none_zone]["geometry"]))
            street = list(geo.centroid(outlines[restricted]["geometry"]))

            # ---- a sample outline never suggests a fine; the committee's own drawing does --------------------------------
            found = await api.here(gate)
            assert found["zone"]["kind"] == "NONE" and found["zone"]["inside"] and found["fineCode"] is None
            assert any("approximate" in n for n in found["notes"])
            shape = f"{T}/vending/map/zones/{none_zone}/shape"
            await api.call("PUT", shape, INSPECTOR, 403, body={"ring": square(gate, 40)})
            await api.call("PUT", shape, OFFICER, 400, body={"ring": square([gate[0] + 1, gate[1]], 40)})
            await api.call("PUT", shape, OFFICER, 422, body={"ring": square(gate, 40)[:2]})
            await api.call("PUT", shape, OFFICER, body={"ring": square(gate, 40)})
            found = await api.here(gate)
            assert found["zone"]["code"] == none_zone and not found["zone"]["approximate"] and found["fineCode"] == "NO_VENDING_ZONE"

            # ---- a zone drawn, its spots laid out and one moved ------------------------------------------------------------
            n = register[restricted]["spots"]
            await api.call("PUT", f"{T}/vending/map/zones/{restricted}/shape", OFFICER, body={"ring": square(street, 120)})
            line = [east(street, -110), east(street, 110)]
            spots_path = f"{T}/vending/map/zones/{restricted}/spots"
            await api.call("PUT", spots_path, OFFICER, 400, body={"line": [east(street, -110), east(street, 600)]})
            await api.call("PUT", spots_path, OFFICER, 400, body={"line": [street, east(street, 10)]})
            await api.call("PUT", f"{T}/vending/map/zones/{none_zone}/spots", OFFICER, 400, body={"line": line})
            await api.call("PUT", spots_path, OFFICER, body={"line": line})
            mine = sorted((s for s in await api.features("trl-vend-spots") if s["properties"]["zone"] == restricted),
                          key=lambda s: s["properties"]["spot"])
            assert [s["properties"]["spot"] for s in mine] == list(range(1, n + 1)) and not mine[0]["properties"]["approximate"]
            xs = [s["geometry"]["coordinates"][0] for s in mine]
            assert xs == sorted(xs), "laid out from the first end of the line to the other"
            moved = east(street, 50)
            await api.call("PUT", f"{spots_path}/1", OFFICER, body={"latitude": moved[1], "longitude": moved[0]})
            first = next(s for s in await api.features("trl-vend-spots") if s["id"] == f"vend-spot:{restricted}:1")
            assert geo.distance_m(tuple(first["geometry"]["coordinates"]), tuple(moved)) < 1
            await api.call("PUT", f"{spots_path}/1", OFFICER, 400, body={"latitude": moved[1], "longitude": moved[0] + 0.01})
            await api.call("PUT", f"{spots_path}/{n + 1}", OFFICER, 400, body={"latitude": moved[1], "longitude": moved[0]})

            # ---- a vendor in their own zone, and away from it ----------------------------------------------------------------
            vendor = (await api.get(f"{T}/vending/vendors", zone=restricted, status="CERTIFIED", limit=1))["items"][0]
            own = next(s for s in await api.features("trl-vend-spots")
                       if s["properties"]["zone"] == restricted and str(s["properties"]["spot"]) == vendor["spotNo"])
            found = await api.here(own["geometry"]["coordinates"], vendor["covNo"])
            assert found["vendor"]["inOwnZone"] and found["vendor"]["fromSpotM"] <= 1
            found = await api.here(gate, vendor["covNo"])
            assert found["vendor"]["inOwnZone"] is False and found["vendor"]["fromZoneM"] > 15
            assert any("away" in note for note in found["notes"])
            await api.get(f"{T}/vending/here", INSPECTOR, 404, lng=gate[0], lat=gate[1], vendor="CV-NONE")

            body = {"kind": "WARNING", "vendor": vendor["covNo"], "place": "At the gate", "reason": "Vending at the gate",
                    "latitude": gate[1], "longitude": gate[0], "accuracyM": 8}
            done = await api.call("POST", f"{T}/vending/actions", INSPECTOR, 201, body=body)
            assert "outside their zone" in done["message"] and abs(done["action"]["lat"] - gate[1]) < 1e-6
            assert done["action"]["refNo"] in [f["properties"]["refNo"] for f in await api.features("trl-vend-actions")]
            await api.call("POST", f"{T}/vending/actions", INSPECTOR, 400, body={**body, "latitude": 0, "longitude": 0})
            plain = await api.call("POST", f"{T}/vending/actions", INSPECTOR, 201, body={k: v for k, v in body.items() if k not in ("latitude", "longitude", "accuracyM")})
            assert plain["action"]["lat"] is None

            # ---- one click, the search, and a food truck's place ------------------------------------------------------------
            click = await api.get(f"{G}/identify", lng=own["geometry"]["coordinates"][0], lat=own["geometry"]["coordinates"][1])
            assert click["vending"]["code"] == restricted and click["vending"]["spot"]["holder"] == own["properties"]["holder"]
            assert (await api.get(f"{G}/identify", COLLECTOR, lng=gate[0], lat=gate[1]))["vending"] is None
            found = await api.get(f"{G}/search", search=restricted)
            assert [i["kind"] for i in found["items"] if i["ref"] == restricted] == ["vendzone"]
            unit = (await api.get(f"{T}/vending/units", limit=1))["items"][0]
            await api.call("PUT", f"{T}/vending/map/units/{unit['licenceNo']}", OFFICER, body={"latitude": street[1], "longitude": street[0]})
            at = next(f for f in await api.features("trl-vend-units") if f["properties"]["licenceNo"] == unit["licenceNo"])
            assert not at["properties"]["approximate"] and geo.distance_m(tuple(at["geometry"]["coordinates"]), tuple(street)) < 1

            # ---- the city's survey file --------------------------------------------------------------------------------------
            other = next(c for c, z in sorted(register.items()) if z["kind"] == "FREE")
            centre = list(geo.centroid(outlines[other]["geometry"]))
            ring = square(centre, 80)
            features = [
                {"type": "Feature", "properties": {"code": other}, "geometry": {"type": "Polygon", "coordinates": [ring + [ring[0]]]}},
                {"type": "Feature", "properties": {"code": other, "spot": 1}, "geometry": {"type": "Point", "coordinates": centre}},
                {"type": "Feature", "properties": {"code": "VZ-99"}, "geometry": {"type": "Point", "coordinates": centre}},
            ]
            loaded = await api.call("POST", f"{T}/vending/map/import", OFFICER, body={"features": features})
            assert (loaded["outlines"], loaded["spots"], len(loaded["skipped"])) == (1, 1, 1)
            listed = {z["code"]: z for z in (await api.get(f"{T}/vending/map/zones", limit=100))["items"]}
            assert listed[other]["shape"]["source"] == "IMPORTED" and not listed[other]["shape"]["approximate"]
            await api.call("POST", f"{T}/vending/map/import", OFFICER, 400, body={"features": features[2:]})
            await api.call("POST", f"{T}/vending/map/import", INSPECTOR, 403, body={"features": features})

            # ---- a lottery fills only vacant spots ----------------------------------------------------------------------------
            before = {s["properties"]["spot"] for s in await api.features("trl-vend-spots")
                      if s["properties"]["zone"] == restricted and s["properties"]["state"] == "VACANT"}
            assert len(before) == register[restricted]["free"]
            await api.call("POST", f"{T}/vending/zones/{restricted}/draw", OFFICER)
            after = {s["properties"]["spot"] for s in await api.features("trl-vend-spots")
                     if s["properties"]["zone"] == restricted and s["properties"]["state"] == "VACANT"}
            assert not after and before


def test_trl_vend_map_end_to_end():
    """In its own process and database: this journey redraws zones and holds a lottery, which other tests count on."""
    tmp = tempfile.mkdtemp(prefix="trl-vend-")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp}/trl.db", "WATER_STORAGE_DIR": os.path.join(tmp, "storage"),
           "TRL_STORAGE_DIR": os.path.join(tmp, "trl-storage"), "ENVIRONMENT": "development", "PYTHONPATH": str(root)}
    done = subprocess.run([sys.executable, __file__], cwd=root, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-6000:]


if __name__ == "__main__":
    asyncio.run(scenario())
