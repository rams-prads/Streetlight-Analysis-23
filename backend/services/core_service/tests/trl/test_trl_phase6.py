"""
End-to-end test of Module 5 (Trade Licences), phase 6 (oversight), against a fresh SQLite database.

Run from backend/services/core_service:
    python -m pytest tests/trl -q

The Commissioner's city view and the reports by ward, trade and road width are checked against the register they are drawn
from: every table adds up to the same city, the licensed share follows its rule, a renewal moves it, the CSV carries the same
rows, and one city never sees another's. When this file runs after the other TRL tests in one process, all share that
database, so the checks compare one screen with another rather than with fixed numbers.
"""
import asyncio
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="trl-p6-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ.setdefault("TRL_STORAGE_DIR", os.path.join(_TMP, "trl-storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T = "/api/v1/trl"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
COMMISSIONER = "commissioner@gwmc.gov.in"
ADMIN = "admin@urban.gov.in"
CITIZEN = "citizen@gmail.com"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: "Water@123", ADMIN: "Admin@123", CITIZEN: "Citizen@123"}
COUNTS = ("inForce", "notRenewed", "suspended", "likely", "newThisYear")


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}

    async def login(self, user):
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
        assert r.status_code == 200, r.text
        self.tokens[user] = r.json()["accessToken"]

    async def raw(self, method, path, user, body=None, tenant="GWMC", **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}
        return await self.c.request(method, T + path, headers=headers, json=body, params=params)

    async def get(self, path, user, expect=200, tenant="GWMC", **params):
        r = await self.raw("GET", path, user, tenant=tenant, **params)
        assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text}"
        return r.json()

    async def post(self, path, user, body=None, expect=(200, 201)):
        r = await self.raw("POST", path, user, body=body or {})
        assert r.status_code in expect, f"POST {path} -> {r.status_code}: {r.text}"
        return r.json()


def added(rows, key):
    return sum(r[key] for r in rows)


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for user in PASSWORDS:
                await api.login(user)

            # ---- who may see it ---------------------------------------------------------------------------------
            assert {"reports.view", "home.city"} <= set((await api.get("/access", COMMISSIONER))["permissions"])
            officer = set((await api.get("/access", OFFICER))["permissions"])
            assert "reports.view" in officer and "home.city" not in officer, "the officer keeps the renewal season as home"
            await api.get("/reports/city", INSPECTOR, expect=403)
            await api.get("/reports/wards", CITIZEN, expect=403)

            # ---- the city, against the register -----------------------------------------------------------------
            reg = await api.get("/establishments/summary", COMMISSIONER)
            city = await api.get("/reports/city", COMMISSIONER)
            t = city["total"]
            assert t["inForce"] == reg["inForce"] and t["notRenewed"] == reg["notRenewed"]
            assert abs(t["fees"] - reg["paidThisYear"]) < 1, "fees this year are the register's"
            assert t["likely"] > 0, "places two or more records agree on count against the share"
            assert t["known"] == t["inForce"] + t["notRenewed"] + t["suspended"] + t["likely"]
            assert t["share"] == round(t["inForce"] * 100 / t["known"])
            shares = [w["share"] for w in city["wards"] if w["share"] is not None]
            assert shares == sorted(shares), "lowest share first"
            assert city["lowest"]["wardId"] == city["wards"][0]["wardId"] and city["wardCount"] == 5
            assert city["belowGood"] == sum(1 for w in city["wards"] if w["share"] < city["goodShare"])
            assert "2 or more" in city["note"]

            # ---- by ward -----------------------------------------------------------------------------------------
            wards = await api.get("/reports/wards", COMMISSIONER, limit=100)
            assert wards["total"] == 5 and all(added(wards["items"], k) == t[k] for k in COUNTS)
            two = await api.get("/reports/wards", COMMISSIONER, limit=2, skip=2)
            assert [w["wardId"] for w in two["items"]] == [w["wardId"] for w in wards["items"][2:4]] and two["total"] == 5
            low = city["lowest"]
            found = await api.get("/reports/wards", COMMISSIONER, search=low["name"][:5])
            assert any(w["wardId"] == low["wardId"] for w in found["items"])
            assert (await api.get("/reports/wards", COMMISSIONER, search=f"ward {low['number']}"))["items"][0]["wardId"] == low["wardId"]
            one = await api.get(f"/reports/wards/{low['wardId']}", COMMISSIONER)
            assert one["inForce"] == low["inForce"] and one["share"] == low["share"] and one["inspector"]
            assert one["inspectionsDue"] >= one["inspectionsOverdue"] >= 0
            await api.get(f"/reports/wards/{uuid.uuid4()}", COMMISSIONER, expect=404)

            # ---- by trade and by road width ------------------------------------------------------------------------
            classes = await api.get("/reports/trades", OFFICER, by="class")
            assert all(added(classes["items"], k) == t[k] for k in ("inForce", "notRenewed", "newThisYear"))
            trades = await api.get("/reports/trades", OFFICER, by="trade", limit=100)
            assert trades["total"] > classes["total"] and added(trades["items"], "inForce") == t["inForce"]
            hostel = await api.get("/reports/trades", OFFICER, by="trade", search="hostel")
            assert hostel["total"] >= 1 and all("hostel" in r["name"].lower() or "hostel" in r["className"].lower() for r in hostel["items"])
            await api.get("/reports/trades", OFFICER, expect=400, by="colour")
            roads = await api.get("/reports/roads", OFFICER)
            assert [r["name"] for r in roads["items"]] == ["Road up to 20 ft", "Road 21 to 30 ft", "Road over 30 ft"]
            assert added(roads["items"], "inForce") == t["inForce"] and added(roads["items"], "likely") == 0
            assert all(r["averageFee"] > 0 for r in roads["items"] if r["inForce"])

            # ---- a renewal moves the share ---------------------------------------------------------------------------
            due = (await api.get("/renewals", OFFICER, limit=1))["items"][0]
            await api.post(f"/establishments/{due['licenceNo']}/renew", OFFICER, {"mode": "CASH", "idempotencyKey": uuid.uuid4().hex})
            after = (await api.get("/reports/city", COMMISSIONER))["total"]
            assert after["inForce"] == t["inForce"] + 1 and after["notRenewed"] == t["notRenewed"] - 1 and after["fees"] > t["fees"]

            # ---- the download ------------------------------------------------------------------------------------------
            r = await api.raw("GET", "/reports/export", COMMISSIONER, by="ward")
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
            lines = r.text.lstrip("﻿").strip().splitlines()
            head = next(i for i, line in enumerate(lines) if line.startswith("Ward,"))
            assert "Licensed share %" in lines[head] and len(lines) - head - 1 == 5
            for by in ("class", "trade", "road"):
                assert (await api.raw("GET", "/reports/export", OFFICER, by=by)).status_code == 200
            assert (await api.raw("GET", "/reports/export", OFFICER, by="colour")).status_code == 400
            assert (await api.raw("GET", "/reports/export", INSPECTOR, by="ward")).status_code == 403

            # ---- one city never sees another's --------------------------------------------------------------------------
            other = await api.get("/reports/city", ADMIN, tenant="GHMC")
            assert other["total"]["known"] == 0 and other["lowest"] is None and other["wards"] == []


def test_oversight_end_to_end():
    asyncio.run(scenario())
