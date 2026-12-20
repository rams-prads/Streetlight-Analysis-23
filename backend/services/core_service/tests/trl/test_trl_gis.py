"""
End-to-end test of trades on the City Map (GIS phase G1, docs/TRL_GIS_PLAN.md), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl/test_trl_gis.py -q

The map must tell the same story as the Reports page: ward by ward, the trades on the map and their states add up to the
licensed-share report, and the shaded wards carry the report's share. Each record stands where the one rule puts it (a pin, else
its property plot, else a sample or ward-centre position marked approximate); a pin moves it, and forgetting the pin moves it back.
Only staff with the Trade Licences module see the trade layers; a trader sees only their own licences.
"""
import asyncio
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="trl-gis-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core import geo  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.trl_models import TrlEstablishment, TrlRegistration  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

G, T = "/api/v1/gis", "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
COLLECTOR = "bill.collector@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", COLLECTOR: "Ptax@123", CITIZEN: "Citizen@123"}
SET_SOURCES = {"INSPECTOR_GPS", "OFFICER_PIN", "APPLICANT_PIN"}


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

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect, **params)

    async def layer(self, layer_id, user, expect=200):
        return (await self.get(f"{G}/layers/{layer_id}", user, expect))


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- who sees the trade layers ----------------------------------------------------------------------
            cfg = await api.get(f"{G}/config", COMMISSIONER)
            assert "TRL" in cfg["modules"]
            views = {v["id"]: v["layers"] for v in cfg["views"]}
            assert {"trl-trades", "trl-ward-share", "trl-suspects"} <= set(views["licences"])
            ids = {x["id"] for x in (await api.get(f"{G}/layers", OFFICER))["layers"]}
            assert {"trl-trades", "trl-suspects", "trl-applications", "trl-ward-share", "wards"} <= ids
            assert not any(i.startswith(("ptx-", "wtr-", "my-")) for i in ids), "the licensing officer works in Trade Licences only"
            ids = {x["id"] for x in (await api.get(f"{G}/layers", COLLECTOR))["layers"]}
            assert not any(i.startswith("trl-") for i in ids)
            await api.layer("trl-trades", COLLECTOR, expect=403)
            await api.get(f"{T}/map/place", COLLECTOR, 403, kind="ESTABLISHMENT", ref="x")

            # ---- the map adds up to the Reports page, ward by ward --------------------------------------------------
            trades = (await api.layer("trl-trades", COMMISSIONER))["features"]
            suspects = (await api.layer("trl-suspects", COMMISSIONER))["features"]
            report = await api.get(f"{T}/reports/wards", COMMISSIONER, limit=100)
            assert report["items"], "the sample register has wards with trades"
            for row in report["items"]:
                mine = [f["properties"] for f in trades if f["properties"]["wardId"] == row["wardId"]]
                assert sum(1 for t in mine if t["status"] == "IN_FORCE") == row["inForce"], row["name"]
                assert sum(1 for t in mine if t["status"] == "NOT_RENEWED") == row["notRenewed"], row["name"]
                assert sum(1 for t in mine if t["status"] == "SUSPENDED") == row["suspended"], row["name"]
                likely = [f for f in suspects if f["properties"]["wardId"] == row["wardId"] and f["properties"]["level"] == "LIKELY"]
                assert len(likely) == row["likely"], row["name"]
            assert {t["properties"]["state"] for t in trades} <= {"IN_FORCE", "RENEW_DUE", "NOT_RENEWED", "SUSPENDED"}
            shaded = {f["properties"]["wardId"]: f["properties"] for f in (await api.layer("trl-ward-share", COMMISSIONER))["features"]}
            for row in report["items"]:
                if row["wardId"] in shaded:
                    assert shaded[row["wardId"]]["share"] == row["share"] and shaded[row["wardId"]]["known"] == row["known"]
            ward = report["items"][0]
            card = await api.get(f"{G}/wards/{ward['wardId']}/summary", COMMISSIONER)
            assert card["trade"]["share"] == ward["share"] and card["trade"]["inForce"] == ward["inForce"]
            assert card["trade"]["likely"] == ward["likely"]

            # ---- every trade stands somewhere, and says how sure that is -------------------------------------------
            assert all(f["geometry"]["type"] == "Point" for f in trades)
            on_plot = [f for f in trades if not f["properties"]["approximate"]]
            assert on_plot, "trades linked to a Property Tax property stand on its plot"
            p = await api.get(f"{T}/map/place", OFFICER, kind="ESTABLISHMENT", ref=on_plot[0]["properties"]["licenceNo"])
            assert p["place"]["source"] == "PARCEL" and p["upin"] and p["canMove"]
            sample = next(f for f in trades if f["properties"]["approximate"])
            lic = sample["properties"]["licenceNo"]
            p = await api.get(f"{T}/map/place", OFFICER, kind="ESTABLISHMENT", ref=lic)
            assert p["place"]["source"] in ("SAMPLE", "WARD_CENTRE") and p["place"]["approximate"] and p["ward"]["bbox"]
            assert not p["canForget"]

            # ---- one click: the trades there ------------------------------------------------------------------------
            x, y = sample["geometry"]["coordinates"]
            here = await api.get(f"{G}/identify", COMMISSIONER, lat=y, lng=x)
            assert lic in [t["licenceNo"] for t in here["trades"]]
            here = await api.get(f"{G}/identify", COLLECTOR, lat=y, lng=x)
            assert here["trades"] == [], "no Trade Licences module, no trades"

            # ---- search finds a licence by its number, its name and its GST number ----------------------------------
            found = await api.get(f"{G}/search", COMMISSIONER, search=lic)
            hit = next(i for i in found["items"] if i["kind"] == "licence")
            assert hit["ref"] == lic and hit["lng"] == x and hit["lat"] == y
            async with AsyncSessionLocal() as db:
                gst = (await db.execute(select(TrlRegistration.number, TrlEstablishment.licence_no)
                                        .join(TrlEstablishment, TrlEstablishment.id == TrlRegistration.establishment_id)
                                        .where(TrlRegistration.kind == "GST", TrlEstablishment.status.in_(["IN_FORCE", "NOT_RENEWED"]))
                                        .limit(1))).first()
            if gst:
                found = await api.get(f"{G}/search", COMMISSIONER, search=gst[0])
                assert gst[1] in [i["ref"] for i in found["items"] if i["kind"] == "licence"]
            assert not [i for i in (await api.get(f"{G}/search", COLLECTOR, search=lic))["items"] if i["kind"] == "licence"]

            # ---- the inspector moves the pin to where the trade really stands, and can take it back ----------------------
            ward_box = p["ward"]["bbox"]
            cx, cy = (ward_box[0] + ward_box[2]) / 2, (ward_box[1] + ward_box[3]) / 2
            moved = await api.call("PUT", f"{T}/map/place", INSPECTOR, body={"kind": "ESTABLISHMENT", "ref": lic, "lat": cy, "lng": cx,
                                                                            "how": "GPS", "accuracyM": 8})
            # no property plot to go back to, so the pin is moved again rather than taken back
            assert moved["place"]["source"] == "INSPECTOR_GPS" and not moved["place"]["approximate"] and not moved["canForget"]
            assert moved["place"]["setAt"].endswith("Z")
            assert moved["place"]["accuracyM"] == 8 and moved["place"]["setBy"]
            again = next(f for f in (await api.layer("trl-trades", OFFICER))["features"] if f["properties"]["licenceNo"] == lic)
            assert geo.distance_m(tuple(again["geometry"]["coordinates"]), (cx, cy)) < 1 and not again["properties"]["approximate"]
            await api.call("PUT", f"{T}/map/place", INSPECTOR, 400, body={"kind": "ESTABLISHMENT", "ref": lic, "lat": cy + 1, "lng": cx})
            await api.call("PUT", f"{T}/map/place", COMMISSIONER, 403, body={"kind": "ESTABLISHMENT", "ref": lic, "lat": cy, "lng": cx})
            await api.call("PUT", f"{T}/map/place", OFFICER, 404, body={"kind": "ESTABLISHMENT", "ref": "TL-NONE", "lat": cy, "lng": cx})
            back = await api.call("DELETE", f"{T}/map/place", OFFICER, kind="ESTABLISHMENT", ref=lic)
            assert back["place"]["source"] not in SET_SOURCES and back["place"]["approximate"]
            # a trade on a property plot can be taken back to it
            plot_lic = on_plot[0]["properties"]["licenceNo"]
            pinned = await api.call("PUT", f"{T}/map/place", OFFICER, body={"kind": "ESTABLISHMENT", "ref": plot_lic, "lat": cy, "lng": cx})
            assert pinned["place"]["source"] == "OFFICER_PIN" and pinned["canForget"]
            home = await api.call("DELETE", f"{T}/map/place", OFFICER, kind="ESTABLISHMENT", ref=plot_lic)
            assert home["place"]["source"] == "PARCEL" and not home["canForget"]

            # an application and a place that may be trading are placed by the same rule
            apps = (await api.layer("trl-applications", OFFICER))["features"]
            assert apps and all(f["properties"]["status"] in ("WITH_DESK", "RETURNED", "PAYMENT_DUE") for f in apps)
            a = await api.get(f"{T}/map/place", OFFICER, kind="APPLICATION", ref=apps[0]["properties"]["applicationNo"])
            assert a["place"] and [a["place"]["lng"], a["place"]["lat"]] == apps[0]["geometry"]["coordinates"]
            s = await api.get(f"{T}/map/place", INSPECTOR, kind="SUSPECT", ref=suspects[0]["properties"]["refNo"])
            assert [s["place"]["lng"], s["place"]["lat"]] == suspects[0]["geometry"]["coordinates"]

            # ---- a trader sees their own licences, and nothing of anyone else's --------------------------------------
            ids = {x["id"] for x in (await api.get(f"{G}/layers", CITIZEN))["layers"]}
            assert "my-licences" in ids and not any(i.startswith("trl-") for i in ids)
            await api.layer("trl-trades", CITIZEN, expect=403)
            mine = (await api.layer("my-licences", CITIZEN))["features"]
            assert mine, "the demo trader holds a kirana and a bakery licence"
            x, y = mine[0]["geometry"]["coordinates"]
            here = await api.get(f"{G}/identify", CITIZEN, lat=y, lng=x)
            assert here["own"] and mine[0]["properties"]["licenceNo"] in [t["licenceNo"] for t in here["trades"]]
            assert not [i for i in (await api.get(f"{G}/search", CITIZEN, search=lic))["items"] if i["kind"] == "licence"]
            await api.get(f"{T}/map/place", CITIZEN, 403, kind="ESTABLISHMENT", ref=lic)


def test_trades_on_the_city_map():
    asyncio.run(scenario())
