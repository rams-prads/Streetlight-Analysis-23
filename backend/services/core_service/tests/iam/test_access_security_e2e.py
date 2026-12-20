"""End-to-end test of sign-up, tenant isolation and the administration console guard against a fresh SQLite database.

Covers the holes closed in December 2026 (docs/SECURITY.md):
1. sign-up makes citizens only, in a real city, with a password of 8+ characters;
2. X-Tenant-ID cannot reach a city the user does not belong to (a platform administrator can);
3. no token is refused, and a token signed with the old key from the source code is refused;
4. the Level 0 console (IAM, backups, ULB set-up of another city) is refused to a city officer;
5. a browser page on another site is not allowed to call the API with a token (CORS).

Run from backend/services/core_service:
    python -m pytest tests/iam -q
"""
import datetime
import os
import tempfile
import uuid

_TMP = tempfile.mkdtemp(prefix="iam-access-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/access.db"
os.environ["PTX_STORAGE_DIR"] = os.path.join(_TMP, "ptx-storage")
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "water-storage")
os.environ["ENVIRONMENT"] = "development"
os.environ.setdefault("JWT_DEV_SECRET_FILE", os.path.join(_TMP, "dev-jwt-secret"))

import httpx  # noqa: E402
from jose import jwt  # noqa: E402

from app.main import app  # noqa: E402

ADMIN = ("admin@urban.gov.in", "Admin@123")
OFFICER = ("officer@gwmc.gov.in", "Officer@123")
OLD_CODE_KEY = "urban-secret-key-super-secure-jwt-signing-2026"


async def signin(client, who) -> str:
    r = await client.post("/api/v1/auth/signin", json={"userName": who[0], "password": who[1]})
    assert r.status_code == 200, r.text
    return r.json()["accessToken"]


def h(token, tenant="GWMC"):
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant}


async def scenario():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=120) as client:
            admin = await signin(client, ADMIN)
            officer = await signin(client, OFFICER)

            # ---- 1. sign-up: citizens only, in a real city, with a real password ---------------------------------
            base = {"fullName": "New Person", "password": "Citizen#2026"}
            tag = uuid.uuid4().hex[:8]
            r = await client.post("/api/v1/auth/signup", json={**base, "username": f"boss{tag}", "email": f"boss{tag}@citizens.in",
                                                               "role": "super_admin"})
            assert r.status_code == 403, r.text
            r = await client.post("/api/v1/auth/signup", json={**base, "username": f"state{tag}", "email": f"state{tag}@citizens.in",
                                                               "tenantId": "TG"})
            assert r.status_code == 400, r.text
            r = await client.post("/api/v1/auth/signup", json={**base, "username": f"short{tag}", "email": f"short{tag}@citizens.in",
                                                               "password": "abc"})
            assert r.status_code == 400, r.text
            r = await client.post("/api/v1/auth/signup", json={**base, "username": f"citizen{tag}", "email": f"citizen{tag}@citizens.in",
                                                               "tenantId": "GWMC"})
            assert r.status_code == 201, r.text
            assert r.json()["user"]["role"] == "citizen" and r.json()["user"]["tenantId"] == "GWMC"
            citizen = r.json()["accessToken"]

            # ---- 2. a user stays in their own city; the platform administrator may go anywhere ----------------------
            assert (await client.get("/api/v1/tenants/current", headers=h(citizen, "GWMC"))).status_code == 200
            assert (await client.get("/api/v1/tenants/current", headers=h(citizen, "GHMC"))).status_code == 403
            assert (await client.get("/api/v1/tenants/current", headers=h(officer, "GHMC"))).status_code == 403
            assert (await client.get("/api/v1/tenants/current", headers=h(officer, "ghmc"))).status_code == 403  # case does not matter
            # the code also names folders on disk, so anything that is not a plain code is refused, even for the admin
            assert (await client.get("/api/v1/tenants/current", headers=h(admin, "../GWMC"))).status_code == 400
            assert (await client.get("/api/v1/tenants/current", headers=h(admin, "GHMC"))).status_code == 200
            listed = (await client.get("/api/v1/tenants", headers=h(officer))).json()
            assert {t["tenantId"] for t in listed} == {"GWMC"}
            assert {"GWMC", "GHMC"} <= {t["tenantId"] for t in (await client.get("/api/v1/tenants", headers=h(admin))).json()}

            # ---- 3. no token, or a token signed with the old key from the source code, is refused ------------------
            assert (await client.get("/api/v1/tenants/current", headers={"X-Tenant-ID": "GWMC"})).status_code == 401
            forged = jwt.encode({"sub": "x", "preferred_username": "x", "realm_access": {"roles": ["super_admin"]}, "tenant_id": "GWMC",
                                 "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)},
                                OLD_CODE_KEY, algorithm="HS256")
            assert (await client.get("/api/v1/tenants/current", headers=h(forged))).status_code == 401

            # ---- 4. the administration console is for the platform administrator ------------------------------------
            assert (await client.get("/api/v1/iam/users", headers=h(officer))).status_code == 403
            assert (await client.post(f"/api/v1/iam/users/{uuid.uuid4()}/reset-password", headers=h(officer),
                                      json={"newPassword": "Taken#over1"})).status_code == 403
            assert (await client.get("/api/v1/fleet/backup-dr/stats", headers=h(officer))).status_code == 403
            assert (await client.get("/api/v1/fleet/backup-dr/stats")).status_code == 401
            assert (await client.get("/api/v1/security/stats", headers=h(citizen))).status_code == 403
            assert (await client.get("/api/v1/iam/users", headers=h(admin))).status_code == 200
            # a revenue officer may add zones in their own city only
            zone = {"code": f"Z{tag[:4].upper()}", "name": "Test zone"}
            assert (await client.post("/api/v1/ulbs/GHMC/zones", headers=h(officer), json=zone)).status_code == 403

            # ---- 5. only the console's own origins may call with a token --------------------------------------------
            pre = await client.options("/api/v1/tenants/current", headers={
                "Origin": "https://evil.example", "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,x-tenant-id"})
            assert pre.headers.get("access-control-allow-origin") != "https://evil.example"
            pre = await client.options("/api/v1/tenants/current", headers={
                "Origin": "http://localhost:4200", "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,x-tenant-id"})
            assert pre.headers.get("access-control-allow-origin") == "http://localhost:4200"


def test_access_security_end_to_end():
    import asyncio
    asyncio.run(scenario())
