"""
End-to-end test of the City Map API (app/api/v1/gis): each user sees exactly the layers their modules and roles allow, inside
their own area; a citizen sees only their own places; one click joins Property Tax and Water; surveyed shapes replace the
approximate outlines and are never overwritten by them.

Run from backend/services/core_service:
    python -m pytest tests/gis/test_gis_e2e.py -q
"""
import asyncio
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="gis-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/gis.db"
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "water-storage")
os.environ["PTX_STORAGE_DIR"] = os.path.join(_TMP, "ptx-storage")
os.environ["ENVIRONMENT"] = "development"
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"  # no cache: a developer's running Redis must not leak shapes from another database

import httpx  # noqa: E402

from app.main import app  # noqa: E402

G = "/api/v1/gis"
ADMIN = ("admin@urban.gov.in", "Admin@123")
COMMISSIONER = ("commissioner@gwmc.gov.in", "Water@123")   # whole city, Property Tax and Water
COLLECTOR = ("bill.collector@gwmc.gov.in", "Ptax@123")      # Property Tax only, Ward 35
READER = ("meter.reader@gwmc.gov.in", "Water@123")          # Water only, Ward 14
CITIZEN = ("citizen@gmail.com", "Citizen@123")              # owns GWMC-P-00000001, with water connection GWMC-W-0000001
OTHER_CITIZEN = ("anitha@citizen.in", "Demo@123")
MY_UPIN, MY_CONSUMER = "GWMC-P-00000001", "GWMC-W-0000001"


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

    async def get(self, path, who, expect=200, base=G, **params):
        r = await self.c.get(base + path, headers=self.h(who), params=params)
        assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, body, who, expect=200):
        r = await self.c.post(G + path, headers=self.h(who), json=body)
        assert r.status_code == expect, f"POST {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def layer_ids(self, who):
        return {layer["id"] for layer in (await self.get("/layers", who))["layers"]}

    async def features(self, layer, who):
        return (await self.get(f"/layers/{layer}", who))["features"]


def square(lng, lat, d=0.002):
    return {"type": "Polygon", "coordinates": [[[lng - d, lat - d], [lng + d, lat - d], [lng + d, lat + d], [lng - d, lat + d], [lng - d, lat - d]]]}


async def scenario():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in (ADMIN, COMMISSIONER, COLLECTOR, READER, CITIZEN, OTHER_CITIZEN):
                await api.login(who)

            # ---- the city's whole picture for the Commissioner: both modules, approximate outlines, its own extent ---------
            cfg = await api.get("/config", COMMISSIONER)
            assert cfg["audience"] == "staff" and {"PTX", "WTR"} <= set(cfg["modules"]) and cfg["hasApproximateOutlines"]
            assert cfg["extent"] and [b["id"] for b in cfg["basemaps"]] == ["light", "dark", "streets", "satellite"] and cfg["cityName"]
            views = {v["id"]: v["layers"] for v in cfg["views"]}
            assert {"tax", "water", "issues", "everything"} <= set(views) and "ptx-parcels" in views["tax"]
            ids = await api.layer_ids(COMMISSIONER)
            assert {"wards", "ptx-parcels", "ptx-properties", "wtr-connections", "wtr-complaints"} <= ids
            assert not any(i.startswith("my-") for i in ids)
            wards = await api.features("wards", COMMISSIONER)
            ward_id = {f["properties"]["wardNumber"]: f["properties"]["wardId"] for f in wards}
            assert all(f["properties"]["approximate"] for f in wards)
            parcels = await api.features("ptx-parcels", COMMISSIONER)
            assert parcels and all(f["geometry"]["type"] == "Polygon" for f in parcels)

            # ---- the module's own map endpoints still answer, from the same shared queries ---------------------------------
            await api.get("/gis/layers", COMMISSIONER, base="/api/v1/ptx")
            await api.get("/gis/layers", COMMISSIONER, base="/api/v1/water")

            # ---- a Property Tax bill collector: no Water layers at all, and only Ward 35 --------------------------------
            ids = await api.layer_ids(COLLECTOR)
            assert "ptx-properties" in ids and not any(i.startswith("wtr-") for i in ids)
            await api.get("/layers/wtr-connections", COLLECTOR, expect=403)
            props = await api.features("ptx-properties", COLLECTOR)
            assert props and {f["properties"]["wardNumber"] for f in props} == {35}

            # ---- a meter reader: Water only, Ward 14 -----------------------------------------------------------------------
            ids = await api.layer_ids(READER)
            assert "wtr-connections" in ids and not any(i.startswith("ptx-") for i in ids)
            await api.get("/layers/ptx-parcels", READER, expect=403)
            conns = await api.features("wtr-connections", READER)
            assert conns and {f["properties"]["wardId"] for f in conns} == {ward_id[14]}
            await api.get("/layers/no-such-layer", READER, expect=404)

            # ---- one click joins the modules: the property, its tax, and the water connection on it ------------------------
            mine = next(f for f in await api.features("ptx-properties", COMMISSIONER) if f["properties"]["upin"] == MY_UPIN)
            lng, lat = mine["geometry"]["coordinates"]
            here = await api.get("/identify", COMMISSIONER, lat=lat, lng=lng)
            assert here["property"]["upin"] == MY_UPIN and "netPayable" in here["property"]["dues"]
            assert MY_CONSUMER in [c["consumerNo"] for c in here["connections"]]
            assert here["ward"] and here["ward"]["wardNumber"] == 14
            # the ward at a glance: tax and water for the Commissioner, Water only for the meter reader, just the name for a citizen
            summary = await api.get(f"/wards/{ward_id[14]}/summary", COMMISSIONER)
            assert summary["tax"]["properties"] > 0 and summary["water"]["connections"] > 0 and summary["bbox"]
            assert summary["tax"]["paid"] + summary["tax"]["due"] + summary["tax"]["arrears"] == summary["tax"]["properties"]
            only_water = await api.get(f"/wards/{ward_id[14]}/summary", READER)
            assert only_water["tax"] is None and only_water["water"]["connections"] > 0
            outside = await api.get(f"/wards/{ward_id[35]}/summary", READER)
            assert outside["water"] is None  # Ward 35 is not the meter reader's area
            await api.get("/wards/no-such-ward/summary", COMMISSIONER, expect=404)
            # the meter reader clicking the same place sees the water side only
            here = await api.get("/identify", READER, lat=lat, lng=lng)
            assert here["property"] is None and MY_CONSUMER in [c["consumerNo"] for c in here["connections"]]

            # ---- search: properties, connections and wards, paged ----------------------------------------------------------
            first = await api.get("/search", COMMISSIONER, search="GWMC", limit=2, skip=0)
            second = await api.get("/search", COMMISSIONER, search="GWMC", limit=2, skip=2)
            assert first["total"] > 4 and len(first["items"]) == 2 and len(second["items"]) == 2
            assert {i["ref"] for i in first["items"]}.isdisjoint({i["ref"] for i in second["items"]})
            kinds = {i["kind"] for i in (await api.get("/search", COMMISSIONER, search="GWMC", limit=100))["items"]}
            assert {"property", "connection"} <= kinds
            assert all("due" in i and "status" in i for i in first["items"] if i["kind"] in ("property", "connection"))

            # ---- a citizen: public boundaries and their own places, nothing of anyone else's ---------------------------------
            cfg = await api.get("/config", CITIZEN)
            assert cfg["audience"] == "citizen" and cfg["focus"] and cfg["views"] == []
            citizen_ward = await api.get(f"/wards/{ward_id[14]}/summary", CITIZEN)
            assert citizen_ward["wardNumber"] == 14 and citizen_ward["tax"] is None and citizen_ward["water"] is None
            ids = await api.layer_ids(CITIZEN)
            assert ids == {"zones", "wards", "localities", "my-properties", "my-connections", "my-complaints", "my-licences", "uch-spaces", "uch-parking", "tpl-areas", "tpl-widening", "tpl-layouts"}
            for layer in ("ptx-parcels", "ptx-properties", "wtr-connections", "wtr-complaints"):
                await api.get(f"/layers/{layer}", CITIZEN, expect=403)
            assert [f["properties"]["upin"] for f in await api.features("my-properties", CITIZEN)] == [MY_UPIN]
            assert [f["properties"]["consumerNo"] for f in await api.features("my-connections", CITIZEN)] == [MY_CONSUMER]
            places = await api.get("/citizen/places", CITIZEN)
            assert [pl["upin"] for pl in places["properties"]] == [MY_UPIN]
            assert places["properties"][0]["connections"][0]["consumerNo"] == MY_CONSUMER
            here = await api.get("/identify", CITIZEN, lat=lat, lng=lng)
            assert here["own"] and here["property"]["upin"] == MY_UPIN
            # someone else's property: only the ward is named
            other = next(f for f in await api.features("ptx-properties", COMMISSIONER) if f["properties"]["upin"] != MY_UPIN)
            olng, olat = other["geometry"]["coordinates"]
            if abs(olng - lng) + abs(olat - lat) > 0.001:
                here = await api.get("/identify", CITIZEN, lat=olat, lng=olng)
                assert here["property"] is None and here["connections"] == [] and not here["own"]
            found = await api.get("/search", CITIZEN, search="GWMC-P")
            assert {i["ref"] for i in found["items"] if i["kind"] == "property"} == {MY_UPIN}
            # another citizen sees their own property, not this one
            assert MY_UPIN not in [f["properties"]["upin"] for f in await api.features("my-properties", OTHER_CITIZEN)]
            await api.get("/citizen/places", COMMISSIONER, expect=403)

            # ---- surveyed shapes replace approximate outlines, and the start-up redraw leaves them alone -----------------------
            centre = [f for f in wards if f["properties"]["wardNumber"] == 14][0]
            box = centre["geometry"]["coordinates"][0]
            cx, cy = sum(c[0] for c in box) / len(box), sum(c[1] for c in box) / len(box)
            body = {"kind": "WARD", "reason": "Ward 14 boundary from the GIS cell", "featureCollection": {"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {"ward_no": "14"}, "geometry": square(cx, cy)},
                {"type": "Feature", "properties": {"wardNumber": 999}, "geometry": square(cx, cy)},
                {"type": "Feature", "properties": {"wardNumber": 22}, "geometry": {"type": "Point", "coordinates": [cx, cy]}},
            ]}}
            await api.post("/import", body, COMMISSIONER, expect=403)
            await api.get("/shapes/status", COMMISSIONER, expect=403)
            before = {k["kind"]: k for k in (await api.get("/shapes/status", ADMIN))["kinds"]}
            assert before["WARD"]["surveyed"] == 0 and before["WARD"]["approximate"] == before["WARD"]["records"] == 5
            assert (await api.get("/config", ADMIN))["canManageShapes"] and not (await api.get("/config", COMMISSIONER))["canManageShapes"]
            result = await api.post("/import", body, ADMIN)
            assert result["replaced"] == 1 and result["unmatched"] == ["999"] and result["invalidCount"] == 1
            after = {k["kind"]: k for k in (await api.get("/shapes/status", ADMIN))["kinds"]}
            assert after["WARD"]["surveyed"] == 1 and after["WARD"]["approximate"] == 4 and after["WARD"]["lastLoadedBy"] == ADMIN[0]

            from app.db.gis_seed import seed_gis_data
            from app.db.session import AsyncSessionLocal
            async with AsyncSessionLocal() as session:
                await seed_gis_data(session)
            ward14 = next(f for f in await api.features("wards", COMMISSIONER) if f["properties"]["wardNumber"] == 14)
            assert ward14["properties"]["approximate"] is False and ward14["geometry"] == square(cx, cy)


def test_city_map_end_to_end():
    asyncio.run(scenario())
