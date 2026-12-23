"""What the User Charges tests share: the app on a fresh database, sign-ins, and a way to move a row's dates into the past."""
import asyncio
import base64
import datetime
import inspect
import os
import re
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="uch-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/uch.db"
for _name in ("UCH", "WATER", "PTX", "GRV"):
    os.environ[f"{_name}_STORAGE_DIR"] = os.path.join(_TMP, _name.lower())
os.environ["ENVIRONMENT"] = "development"
os.environ["UCH_AUTO_JOBS"] = "0"

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

import app.db.fin_seed as fin_seed  # noqa: E402
import app.db.grv_seed as grv_seed  # noqa: E402
import app.db.ptx_seed as ptx_seed  # noqa: E402
import app.db.seed as seed  # noqa: E402
import app.db.trl_seed as trl_seed  # noqa: E402
import app.db.uch_seed as uch_seed  # noqa: E402
import app.db.water_seed as water_seed  # noqa: E402
from app.core.module_kit import today, utcnow  # noqa: E402,F401
from app.core.uch_calc import add_months, month_end, month_start  # noqa: E402,F401
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.main import app  # noqa: E402

U, G, F, T, W = "/api/v1/uch", "/api/v1/grv", "/api/v1", "/api/v1/trl", "/api/v1/water"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
OFFICER, COMMISSIONER, CASHIER, CITIZEN = uch_seed.OFFICER, uch_seed.COMMISSIONER, uch_seed.CASHIER, uch_seed.CITIZEN
INSPECTOR, SWEEPER, ATTENDANT, CONTRACTOR = uch_seed.INSPECTOR, uch_seed.SWEEPER, uch_seed.ATTENDANT, uch_seed.CONTRACTOR
ACCOUNTS, NODAL, LICENSING, WATER_OFFICER = "accounts.officer@gwmc.gov.in", "grievance.officer@gwmc.gov.in", "licensing.officer@gwmc.gov.in", "water.officer@gwmc.gov.in"


def _citizen_password():
    text = inspect.getsource(seed)  # the demo citizen's password lives in the seed only
    spot = text.index('"citizen@gmail.com"')
    near = text[max(0, spot - 600):spot + 600]
    return (re.search(r'hash_password\("([^"]+)"\)', near[600:]) or re.search(r'hash_password\("([^"]+)"\)', near)).group(1)


PASSWORDS = {OFFICER: ptx_seed.DEMO_PASSWORD, COMMISSIONER: water_seed.DEMO_PASSWORD, CASHIER: water_seed.DEMO_PASSWORD, WATER_OFFICER: water_seed.DEMO_PASSWORD, CITIZEN: _citizen_password(), ACCOUNTS: fin_seed.DEMO_PASSWORD,
             NODAL: grv_seed.DEMO_PASSWORD, INSPECTOR: grv_seed.DEMO_PASSWORD, LICENSING: trl_seed.DEMO_PASSWORD, **{u: uch_seed.DEMO_PASSWORD for u in (SWEEPER, ATTENDANT, CONTRACTOR)}}


def key():
    return uuid.uuid4().hex


def d(value):
    return Decimal(str(value))


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=5, minutes=30)


def on(days, hour=10):
    """City time, some days from now."""
    return datetime.datetime.combine(today() + datetime.timedelta(days=days), datetime.time(hour)).isoformat()


class Api:
    def __init__(self, client):
        self.c, self.tokens = client, {}

    async def _head(self, user):
        if user not in self.tokens:
            r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
            assert r.status_code == 200, f"{user}: {r.text}"
            self.tokens[user] = r.json()["accessToken"]
        return {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, body=None, expect=(200, 201), base=U, **params):
        r = await self.c.request(method, base + path, headers=await self._head(user), json=body, params=params)
        assert r.status_code in (expect if isinstance(expect, tuple) else (expect,)), f"{method} {path} as {user} -> {r.status_code}: {r.text[:900]}"
        return r.json()

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect=expect, **params)

    async def post(self, path, user, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, user, body or {}, expect, **params)

    async def put(self, path, user, body, expect=200):
        return await self.call("PUT", path, user, body, expect)

    async def photo(self, user):
        r = await self.c.post(U + "/uploads", headers=await self._head(user), files={"file": ("p.png", PNG, "image/png")})
        assert r.status_code == 201, r.text
        return r.json()["ref"]

    async def wards(self):
        return {w["number"]: w["id"] for w in (await self.get("/options", OFFICER))["wards"]}

    async def pay(self, kind, no, amount, user=CASHIER, mode="CASH", expect=(200, 201), **more):
        return await self.post("/payments", user, {"refType": kind, "refNo": no, "amount": str(amount), "mode": mode, "idempotencyKey": key(), **more}, expect)

    async def pay_online(self, kind, no, amount, user=CITIZEN):
        order = await self.post("/payments/online", user, {"refType": kind, "refNo": no, "amount": str(amount)})
        return await self.post(f"/payments/online/{order['orderId']}/pay", user, {"success": True})

    async def due(self, kind, no, user=CASHIER):
        return d((await self.get(f"/due/{kind}/{no}", user))["due"])

    async def shop(self, name="Sample Stores", ward=22, months_ago=0, **more):
        """An account of the office's own, a 500 sq ft shop: 250 a month."""
        body = {"name": name, "mobile": "9000000801", "address": "Main road, sample", "wardId": (await self.wards())[ward], "categoryCode": "SHOP", "areaSqft": "500", "startOn": add_months(month_start(today()), -months_ago).isoformat(), **more}
        return (await self.post("/users", OFFICER, body))["userNo"]


async def change(table, *where, **values):
    """Moves a row's dates, as if time had passed."""
    async with AsyncSessionLocal() as db:
        await db.execute(update(table).where(*where).values(**values))
        await db.commit()


async def rows(table, *where):
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(table).where(*where))).scalars().all())


async def books_agree(api):
    """Finance takes everything in and its control accounts match what the module says is owed."""
    out = await api.post("/fin/postings/run", ACCOUNTS, base=F)
    assert out["problems"] == [], out
    check = await api.get("/fin/postings/control", ACCOUNTS, base=F)
    assert check["agrees"] and check["suspense"] == 0, [r for r in check["rows"] if not r["agrees"]]


@pytest.fixture(scope="module")
def run():
    with asyncio.Runner() as runner:
        async def start():
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            return lifespan, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180)

        async def stop(lifespan, client):
            await client.aclose()
            await lifespan.__aexit__(None, None, None)
        lifespan, client = runner.run(start())
        api = Api(client)
        yield lambda steps: runner.run(steps(api))
        runner.run(stop(lifespan, client))
