"""
End-to-end test of planned and proven site visits (GIS phase G5, docs/TRL_GIS_PLAN.md).

Run from backend/services/core_service:
    python -m pytest tests/trl/test_trl_visits.py -q

The day plan holds the inspector's own visits, overdue ones first, in nearest-next order. A report says where it was sent
from: at the shop, away from it (only with a reason), the first position of a shop that had a rough one, or none. A precise
on-site position becomes the shop's; a shop moves later only when the inspector says so. The supervisor sees each report
against its shop.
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
STEP = 0.003  # about 330 m of latitude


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

    async def call(self, method, path, user, expect=200, body=None, **params):
        r = await self.c.request(method, path, headers=self.headers(user), json=body, params=params)
        assert r.status_code == expect, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect, **params)

    async def place(self, licence_no):
        return (await self.get(f"{T}/map/place", OFFICER, kind="ESTABLISHMENT", ref=licence_no))["place"]

    async def pin(self, licence_no, lat, lng):
        await self.call("PUT", f"{T}/map/place", OFFICER, body={"kind": "ESTABLISHMENT", "ref": licence_no, "lat": lat, "lng": lng})

    async def where(self, visit_id, lat, lng, accuracy, user=INSPECTOR, expect=200):
        return await self.call("POST", f"{T}/inspections/{visit_id}/where", user, expect,
                               body={"latitude": lat, "longitude": lng, "accuracyM": accuracy})

    async def report(self, visit_id, expect=200, **extra):
        detail = await self.get(f"{T}/inspections/{visit_id}", INSPECTOR)
        body = {"answers": [{"question": q, "ok": True} for q in detail["questions"]], **extra}
        return await self.call("POST", f"{T}/inspections/{visit_id}/report", INSPECTOR, expect, body=body)


async def scenario():
    # imported here: this runs in its own process, with its own database
    from app.core import geo
    from app.core.module_kit import today
    from app.db.trl_seed import DEMO_PASSWORD
    from app.main import app

    PASSWORDS.update({OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", COLLECTOR: "Ptax@123"})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- who plans a day and who watches the visits ------------------------------------------------------
            for user, plan, watch in ((INSPECTOR, True, False), (OFFICER, False, True), (COMMISSIONER, False, True), (COLLECTOR, False, False)):
                cfg = await api.get(f"{G}/config", user)
                assert (cfg["canDayPlan"], cfg["canWatchVisits"]) == (plan, watch), user

            # ---- the day plan ---------------------------------------------------------------------------------------
            mine = (await api.get(f"{T}/inspections", INSPECTOR, view="all", inspector="me", limit=100))["items"]
            overdue = [v for v in mine if v["dueOn"] < str(today())]
            plan = await api.get(f"{T}/inspections/day-plan", INSPECTOR)
            stops = plan["stops"]
            assert 0 < len(stops) <= plan["perDay"] == 12 and [s["order"] for s in stops] == list(range(1, len(stops) + 1))
            assert {s["visitId"] for s in stops} <= {v["id"] for v in mine}
            assert {v["id"] for v in overdue[:12]} <= {s["visitId"] for s in stops}, "overdue visits keep their place"
            assert plan["totalM"] == sum(s["legM"] for s in stops) and stops[0]["legM"] == 0 and not plan["fromMe"]
            at = [(s["lng"], s["lat"]) for s in stops]
            for i in range(1, len(stops)):
                step = geo.distance_m(at[i - 1], at[i])
                assert step <= min(geo.distance_m(at[i - 1], p) for p in at[i:]) + 1, "each stop is the nearest one left"
            assert f"{stops[0]['lat']:.6f}" in stops[0]["directions"]
            third = stops[min(2, len(stops) - 1)]
            here = await api.get(f"{T}/inspections/day-plan", INSPECTOR, lat=third["lat"], lng=third["lng"])
            assert here["fromMe"] and here["stops"][0]["legM"] <= 1
            assert len((await api.get(f"{T}/inspections/day-plan", INSPECTOR, limit=3))["stops"]) == 3
            theirs = await api.get(f"{T}/inspections/day-plan", OFFICER, inspector=INSPECTOR)
            assert [s["visitId"] for s in theirs["stops"]] == [s["visitId"] for s in stops]
            await api.get(f"{T}/inspections/day-plan", COMMISSIONER, 403)
            await api.get(f"{T}/inspections/day-plan", COLLECTOR, 403)

            # ---- visits to a shop on an exact position, and to one on a rough position ---------------------------------
            routine = [v for v in mine if v["kind"] == "ROUTINE" and v.get("licenceNo")]
            exact, rough = [], []
            for v in routine:
                p = await api.place(v["licenceNo"])
                (rough if p["approximate"] else exact).append((v, p))
                if len(rough) >= 5:
                    break
            assert len(rough) >= 5
            # an officer pins two shops, so they have an exact position to be compared with
            away_v, near_v = rough[0], rough[1]
            for v, p in (away_v, near_v):
                await api.pin(v["licenceNo"], p["lat"], p["lng"])

            # away from the shop: only with a reason
            v, p = away_v
            await api.where(v["id"], p["lat"], p["lng"], 10, user=OFFICER, expect=403)
            at_shop = await api.where(v["id"], p["lat"], p["lng"], 10)
            assert at_shop["status"] == "ON_SITE" and not at_shop["needsReason"] and at_shop["willLearn"] and at_shop["radiusM"] == 75
            far = await api.where(v["id"], p["lat"] + STEP, p["lng"], 100)
            assert far["status"] == "AWAY" and far["needsReason"] and far["canMove"] and not far["accuracyOk"] and 300 < far["distanceM"] < 360
            sent_from = {"latitude": p["lat"] + STEP, "longitude": p["lng"]}
            await api.report(v["id"], 400, **sent_from, accuracyM=10)
            await api.report(v["id"], 400, **sent_from, accuracyM=100, awayReason="Met the owner at the godown.", moveShop=True)
            done = await api.report(v["id"], **sent_from, accuracyM=10, awayReason="Met the owner at the godown.")
            proof = done["inspection"]["proof"]
            assert proof["status"] == "AWAY" and proof["reason"] == "Met the owner at the godown." and not proof["placed"]
            assert "from away" in done["message"] and (await api.place(v["licenceNo"]))["source"] == "OFFICER_PIN"
            record = await api.get(f"{T}/establishments/{v['licenceNo']}", OFFICER)
            assert any("from the shop: Met the owner" in e["text"] for e in record["events"])
            listed = (await api.get(f"{T}/inspections", OFFICER, view="done", search=v["licenceNo"]))["items"][0]
            assert listed["proofStatus"] == "AWAY" and listed["awayM"] == proof["distanceM"]

            # at the shop, precisely: the position becomes the shop's, and photos keep their time and place
            v, p = near_v
            up = await client.post(f"{T}/inspections/uploads", headers=api.headers(INSPECTOR), files={"file": ("a.jpg", b"\xff\xd8\xff a", "image/jpeg")})
            assert up.status_code == 201, up.text
            done = await api.report(v["id"], latitude=p["lat"], longitude=p["lng"], accuracyM=8,
                                    photos=[{"name": "Front", "ref": up.json()["ref"], "takenAt": "2026-12-10T05:30:00Z",
                                             "latitude": p["lat"], "longitude": p["lng"]}])
            assert done["inspection"]["proof"]["status"] == "ON_SITE" and done["inspection"]["proof"]["placed"]
            photo = done["inspection"]["photos"][0]
            assert photo["takenAt"].startswith("2026-12-10T05:30") and photo["lat"] == p["lat"]
            assert (await api.place(v["licenceNo"]))["source"] == "INSPECTOR_GPS"

            # a later visit that disagrees asks; the shop moves only on a yes
            record = await api.get(f"{T}/establishments/{v['licenceNo']}", OFFICER)
            nxt = record["nextInspection"]["id"]
            moved_to = {"latitude": p["lat"] + STEP, "longitude": p["lng"]}
            done = await api.report(nxt, **moved_to, accuracyM=8, awayReason="The shop has moved down the road.", moveShop=True)
            assert done["inspection"]["proof"]["status"] == "AWAY" and done["inspection"]["proof"]["placed"]
            assert abs((await api.place(v["licenceNo"]))["lat"] - moved_to["latitude"]) < 1e-6

            # a shop with only a rough position: a rough phone changes nothing, a precise one sets it
            v, p = rough[2]
            first = await api.where(v["id"], p["lat"], p["lng"], 200)
            assert first["status"] == "FIRST_FIX" and not first["needsReason"] and not first["willLearn"] and first["shopApproximate"]
            done = await api.report(v["id"], latitude=p["lat"], longitude=p["lng"], accuracyM=200)
            assert done["inspection"]["proof"]["status"] == "FIRST_FIX" and not done["inspection"]["proof"]["placed"]
            assert (await api.place(v["licenceNo"]))["approximate"]
            v, p = rough[3]
            done = await api.report(v["id"], latitude=p["lat"], longitude=p["lng"], accuracyM=9)
            assert done["inspection"]["proof"]["placed"] and (await api.place(v["licenceNo"]))["source"] == "INSPECTOR_GPS"

            # sent with no position: kept, and shown as such
            v, _ = rough[4]
            done = await api.report(v["id"])
            assert done["inspection"]["proof"]["status"] == "NO_POSITION"

            # ---- the supervisor's map -----------------------------------------------------------------------------------
            day = await api.get(f"{T}/inspections/visits-map", COMMISSIONER)
            assert (day["made"], day["away"], day["onSite"], day["firstFix"], day["noPosition"]) == (6, 2, 1, 2, 1)
            assert [x["status"] for x in day["items"][:2]] == ["AWAY", "AWAY"]
            assert all(x["lat"] and x["lng"] and x["shopLat"] and x["shopLng"] for x in day["items"][:2])
            found = await api.get(f"{T}/inspections/visits-map", OFFICER, search=away_v[0]["licenceNo"])
            assert found["total"] == 1 and found["items"][0]["reason"] == "Met the owner at the godown."
            two = await api.get(f"{T}/inspections/visits-map", OFFICER, limit=2, skip=2)
            assert len(two["items"]) == 2 and two["total"] == 6
            assert (await api.get(f"{T}/inspections/visits-map", OFFICER, inspector="nobody@gwmc.gov.in"))["made"] == 0
            assert (await api.get(f"{T}/inspections/visits-map", OFFICER, date="2001-01-01"))["made"] == 0
            await api.get(f"{T}/inspections/visits-map", INSPECTOR, 403)
            await api.get(f"{T}/inspections/visits-map", COLLECTOR, 403)
            assert (await api.get(f"{T}/inspections/day-plan", INSPECTOR))["doneToday"] == 6


def test_trl_visits_end_to_end():
    """In its own process and database: this journey reports visits, which other tests count on being due."""
    tmp = tempfile.mkdtemp(prefix="trl-visits-")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp}/trl.db", "WATER_STORAGE_DIR": os.path.join(tmp, "storage"),
           "TRL_STORAGE_DIR": os.path.join(tmp, "trl-storage"), "ENVIRONMENT": "development", "PYTHONPATH": str(root)}
    done = subprocess.run([sys.executable, __file__], cwd=root, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-6000:]


if __name__ == "__main__":
    asyncio.run(scenario())
