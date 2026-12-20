"""
End-to-end test of unlicensed and expired trades on the City Map (GIS phase G2, docs/TRL_GIS_PLAN.md).

Run from backend/services/core_service:
    python -m pytest tests/trl/test_trl_gaps.py -q

The gap layers must add up to the Reports page. A drive picked on the map takes exactly what is there: it can be previewed,
added to the month's drive, trimmed and sent, and a drive already sent gets the extra visits at once. The inspector reports on
a licence not renewed, renewing it calls the visit off, and "near me" lists what is within reach, nearest first.
"""
import asyncio
import datetime
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

G, T = "/api/v1/gis", "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
COLLECTOR = "bill.collector@gwmc.gov.in"
PASSWORDS: dict = {}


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

    async def features(self, layer_id, user=COMMISSIONER):
        return (await self.get(f"{G}/layers/{layer_id}", user))["features"]

    async def pick(self, expect=200, user=OFFICER, **area):
        body = {"dryRun": area.pop("dry", True), **area}
        return await self.call("POST", f"{T}/drives/from-map", user, expect, body=body)


async def scenario():
    # imported here: this runs in its own process, with its own database
    from sqlalchemy import select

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

            # ---- who may plan a drive and ask what is near ------------------------------------------------------
            for user, plan, near in ((OFFICER, True, True), (INSPECTOR, False, True), (COMMISSIONER, False, True), (COLLECTOR, False, False)):
                cfg = await api.get(f"{G}/config", user)
                assert (cfg["canPlanDrive"], cfg["canNearMe"]) == (plan, near), user
            views = {v["id"]: v["layers"] for v in (await api.get(f"{G}/config", COMMISSIONER))["views"]}
            assert {"trl-lost-fees", "trl-lapsed", "trl-suspects"} <= set(views["gaps"])

            # ---- the gap layers add up to the Reports page --------------------------------------------------------
            report = (await api.get(f"{T}/reports/wards", COMMISSIONER, limit=100))["items"]
            lapsed = await api.features("trl-lapsed")
            owed = {f["properties"]["wardId"]: f["properties"] for f in await api.features("trl-lost-fees")}
            for row in report:
                assert sum(1 for f in lapsed if f["properties"]["wardId"] == row["wardId"]) == row["notRenewed"], row["name"]
                if row["wardId"] in owed:
                    assert owed[row["wardId"]]["owed"] == row["owed"] and owed[row["wardId"]]["notRenewed"] == row["notRenewed"]
            worst = max(owed.values(), key=lambda w: w["owed"])
            assert worst["owed"] > 0 and worst["band"] == "HIGH"

            # ---- a ward picked for a drive: preview ----------------------------------------------------------------
            ward = max(report, key=lambda r: r["notRenewed"])
            suspects = await api.features("trl-suspects")
            await api.pick(400)
            await api.pick(400, wardIds=[ward["wardId"]], ring=[[0, 0], [0, 1], [1, 1]])
            await api.pick(403, user=INSPECTOR, wardIds=[ward["wardId"]])
            await api.pick(403, user=COMMISSIONER, wardIds=[ward["wardId"]])
            seen = await api.pick(wardIds=[ward["wardId"]])
            assert seen["foundLapsed"] == ward["notRenewed"] and seen["driveStatus"] == "PLANNING" and not seen["added"]
            in_ward = [f["properties"] for f in suspects if f["properties"]["wardId"] == ward["wardId"]]
            assert seen["foundPlaces"] + seen["already"] == len(in_ward)
            assert seen["places"] + seen["lapsed"] == min(seen["max"], seen["foundPlaces"] + seen["foundLapsed"])
            assert seen["left"] == seen["foundPlaces"] + seen["foundLapsed"] - seen["places"] - seen["lapsed"]
            assert sum(b["visits"] for b in seen["byInspector"]) == seen["places"] + seen["lapsed"] and seen["owed"] > 0
            assert (await api.get(f"{T}/drives/current", OFFICER))["lapsed"] == 0, "a preview changes nothing"

            # a drawn area takes in what stands inside it
            at = lapsed[0]["geometry"]["coordinates"]
            ring = [[at[0] - 0.002, at[1] - 0.002], [at[0] + 0.002, at[1] - 0.002], [at[0] + 0.002, at[1] + 0.002], [at[0] - 0.002, at[1] + 0.002]]
            area = {"type": "Polygon", "coordinates": [ring + [ring[0]]]}
            drawn = await api.pick(ring=ring)
            assert drawn["foundLapsed"] == sum(1 for f in lapsed if geo.contains(area, *f["geometry"]["coordinates"])) >= 1

            # ---- added to the month's drive, trimmed, sent -----------------------------------------------------------
            added = await api.pick(wardIds=[ward["wardId"]], dry=False)
            assert added["added"] and added["lapsed"] >= 2 and "added to" in added["message"]
            drive = await api.get(f"{T}/drives/current", OFFICER)
            assert (drive["status"], drive["places"], drive["lapsed"]) == ("PLANNING", added["places"], added["lapsed"])
            listed = await api.get(f"{T}/drives/current/lapsed", OFFICER, limit=100)
            assert listed["total"] == added["lapsed"]
            out = listed["items"][0]["licenceNo"]
            assert (await api.get(f"{T}/drives/current/lapsed", OFFICER, search=out))["total"] == 1
            await api.call("DELETE", f"{T}/drives/current/lapsed/{out}", INSPECTOR, 403)
            await api.call("DELETE", f"{T}/drives/current/lapsed/{out}", OFFICER)
            again = await api.pick(wardIds=[ward["wardId"]])
            assert again["foundLapsed"] == ward["notRenewed"] - added["lapsed"] + 1, "only the one taken out is on offer again"

            sent = await api.call("POST", f"{T}/drives/current/send", OFFICER)
            assert sent["status"] == "SENT" and sent["lapsed"] == added["lapsed"] - 1 and "not renewed" in sent["message"]
            await api.call("DELETE", f"{T}/drives/current/lapsed/{out}", OFFICER, 409)

            # ---- the inspector reports on a licence not renewed -------------------------------------------------------
            visits = (await api.get(f"{T}/inspections", OFFICER, view="all", kind="DRIVE", limit=100))["items"]
            mine = [v for v in visits if v["kind"] == "DRIVE_LAPSED"]
            assert mine
            visit = mine[0]
            if visit["inspector"] != INSPECTOR:
                await api.call("POST", f"{T}/inspections/{visit['id']}/assign", OFFICER, body={"inspector": INSPECTOR, "dueOn": visit["dueOn"]})
            detail = await api.get(f"{T}/inspections/{visit['id']}", INSPECTOR)
            assert detail["questions"] == [] and detail["licenceStatus"] == "NOT_RENEWED"
            report_path = f"{T}/inspections/{visit['id']}/report"
            await api.call("POST", report_path, INSPECTOR, 400, body={})
            await api.call("POST", report_path, INSPECTOR, 400, body={"result": "NOT_FOUND"})
            done = await api.call("POST", report_path, INSPECTOR, body={"result": "TRADING"})
            assert done["inspection"]["resultText"] == "Still trading without renewing" and done["inspection"]["findings"] == 1
            record = await api.get(f"{T}/establishments/{visit['licenceNo']}", OFFICER)
            assert any("still trading without renewing" in e["text"] for e in record["events"])

            # ---- a drive already sent gets the extra visits at once ----------------------------------------------------
            other = max((r for r in report if r["wardId"] != ward["wardId"]), key=lambda r: r["notRenewed"])
            extra = await api.pick(wardIds=[other["wardId"]], dry=False)
            assert extra["driveStatus"] == "SENT" and "phones" in extra["message"] and extra["lapsed"] > 0
            now = await api.get(f"{T}/drives/current", OFFICER)
            assert now["lapsed"] == sent["lapsed"] + extra["lapsed"] and now["places"] == sent["places"] + extra["places"]

            # ---- renewing the licence calls the visit off -------------------------------------------------------------
            visits = (await api.get(f"{T}/inspections", OFFICER, view="all", kind="DRIVE", limit=100))["items"]
            target = next(v for v in visits if v["kind"] == "DRIVE_LAPSED" and v["status"] == "DUE")
            await api.call("POST", f"{T}/establishments/{target['licenceNo']}/renew", OFFICER,
                           body={"mode": "UPI", "idempotencyKey": f"gaps-{target['licenceNo']}"})
            assert (await api.get(f"{T}/inspections/{target['id']}", OFFICER))["status"] == "CANCELLED"

            # ---- near me ----------------------------------------------------------------------------------------------
            still = next(f for f in await api.features("trl-lapsed") if f["properties"]["licenceNo"] != target["licenceNo"])
            x, y = still["geometry"]["coordinates"]
            lic = still["properties"]["licenceNo"]
            near = await api.get(f"{T}/map/near", INSPECTOR, lat=y, lng=x, limit=100)
            gaps = [i["distanceM"] for i in near["items"]]
            assert gaps == sorted(gaps) and all(d <= near["radiusM"] for d in gaps) and near["total"] >= 1
            week_end = str(today() + datetime.timedelta(days=6))
            routine = {v["id"] for v in (await api.get(f"{T}/inspections", OFFICER, view="later", kind="ROUTINE", limit=100))["items"]}
            assert all(i["visitId"] not in routine or i["dueOn"] <= week_end for i in near["items"]), "no routine visit months away"
            found = await api.get(f"{T}/map/near", INSPECTOR, lat=y, lng=x, search=lic)
            assert found["total"] == 1 and found["items"][0]["ref"] == lic and found["items"][0]["distanceM"] <= 1
            assert (await api.get(f"{T}/map/near", INSPECTOR, lat=0, lng=0))["total"] == 0
            await api.get(f"{T}/map/near", COLLECTOR, 403, lat=y, lng=x)

            # ---- one click on a place that may be unlicensed -------------------------------------------------------------
            s = (await api.features("trl-suspects"))[0]
            sx, sy = s["geometry"]["coordinates"]
            here = await api.get(f"{G}/identify", OFFICER, lat=sy, lng=sx)
            assert s["properties"]["refNo"] in [x["refNo"] for x in here["suspects"]]
            assert (await api.get(f"{G}/identify", COLLECTOR, lat=sy, lng=sx))["suspects"] == []


def test_trl_gaps_end_to_end():
    """In its own process and database: this journey sends the month's drive and renews a licence, which other tests count on."""
    tmp = tempfile.mkdtemp(prefix="trl-gaps-")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp}/trl.db", "WATER_STORAGE_DIR": os.path.join(tmp, "storage"),
           "TRL_STORAGE_DIR": os.path.join(tmp, "trl-storage"), "ENVIRONMENT": "development", "PYTHONPATH": str(root)}
    done = subprocess.run([sys.executable, __file__], cwd=root, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-6000:]


if __name__ == "__main__":
    asyncio.run(scenario())
