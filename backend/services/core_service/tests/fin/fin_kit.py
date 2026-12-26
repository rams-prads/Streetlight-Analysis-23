"""What the newer Finance tests share: the app on a fresh database, sign-ins, code tables and vouchers in one line."""
import asyncio
import datetime
import inspect
import os
import re
import tempfile
import uuid
from types import SimpleNamespace

_TMP = tempfile.mkdtemp(prefix="fin-kit-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

import app.db.seed as seed  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.core.ptx_calc import financial_year_start  # noqa: E402
from app.db.fin_seed import DEMO_PASSWORD  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as WATER_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

CITIZEN = "citizen@gmail.com"
_near = inspect.getsource(seed).split(f'username="{CITIZEN}"')[1]
PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", DEMO_PASSWORD), "officer": ("accounts.officer@gwmc.gov.in", DEMO_PASSWORD),
    "auditor": ("internal.auditor@gwmc.gov.in", DEMO_PASSWORD), "engineering": ("engineering.dept@gwmc.gov.in", DEMO_PASSWORD),
    "commissioner": ("commissioner@gwmc.gov.in", WATER_PASSWORD), "cashier": ("cashier@gwmc.gov.in", WATER_PASSWORD),
    "citizen": (CITIZEN, re.search(r'hash_password\("([^"]+)"\)', _near).group(1)),
}


class Api:
    def __init__(self, client):
        self.c, self.tokens = client, {}

    async def login(self, who):
        user, password = PEOPLE[who]
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": password})
        assert r.status_code == 200, f"{who}: {r.text}"
        self.tokens[who] = r.json()["accessToken"]

    async def call(self, method, path, who, expect=(200, 201), body=None, tenant="GWMC", **params):
        headers = {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[who]}"}
        r = await self.c.request(method, "/api/v1/fin" + path, headers=headers, json=body, params=params)
        expected = expect if isinstance(expect, tuple) else (expect,)
        assert r.status_code in expected, f"{method} {path} -> {r.status_code}: {r.text}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text

    async def get(self, path, who="officer", expect=200, **params):
        return await self.call("GET", path, who, expect, **params)

    async def post(self, path, who, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, who, expect, body=body or {}, **params)

    async def put(self, path, who, body, expect=200):
        return await self.call("PUT", path, who, expect, body=body)


async def _books(api):
    """Code tables by code, and short ways to enter vouchers and read balances."""
    k = SimpleNamespace(api=api, now=today(), start=financial_year_start(today()), mark=uuid.uuid4().hex[:6], heads={})
    for skip in (0, 100, 200):
        k.heads.update({h["code"]: h["id"] for h in (await api.get("/heads", limit=100, skip=skip))["items"]})
    for name in ("funds", "functions", "functionaries", "offices"):
        setattr(k, name, {r["code"]: r["id"] for r in (await api.get(f"/{name}", limit=100))["items"]})
    k.banks = {b["accountCode"]: b["id"] for b in (await api.get("/bank-accounts", limit=100))["items"]}
    k.wards = {w["number"]: w["id"] for w in (await api.get("/wards", limit=100))["items"]}

    def line(code, debit=0, credit=0, function="GAD", ward=None, **codes):
        return {"accountHeadId": k.heads[code], "functionId": k.functions[function], "debit": debit, "credit": credit, "wardId": k.wards.get(ward), **codes}

    async def balance(code, office=None):
        params = {"officeId": k.offices[office]} if office else {}
        s = (await api.get("/books/ledger", headId=k.heads[code], limit=1, **params))["summary"]["closing"]
        return round(s["amount"] * (1 if s["side"] == "Dr" else -1), 2)

    async def approve(voucher_id, who="commissioner", expect=(200, 201)):
        return await api.post(f"/vouchers/{voucher_id}/approve", who, {}, expect=expect)

    async def voucher(lines, kind="JOURNAL", fund="GEN", when=None, expect=(200, 201)):
        made = await api.post("/vouchers", "accountant", {
            "voucherType": kind, "fundId": k.funds[fund], "voucherDate": (when or k.now).isoformat(), "narration": f"Test entry {k.mark}",
            "lines": lines, "submit": True}, expect=expect)
        return await approve(made["id"]) if expect == (200, 201) else made

    k.line, k.balance, k.approve, k.voucher = line, balance, approve, voucher
    return k


def run(scenario):
    async def go():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
                api = Api(client)
                for who in PEOPLE:
                    await api.login(who)
                await scenario(api, await _books(api))
    asyncio.run(go())


def last_month_end():
    return today().replace(day=1) - datetime.timedelta(days=1)
