"""What the Town Planning tests share: the app on a fresh database, sign-ins, and a way to move a row's dates into the past."""
import asyncio
import base64
import datetime
import inspect
import os
import re
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="tpl-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/tpl.db"
for _name in ("FNC", "TPL", "UCH", "WATER", "PTX", "GRV", "BPM"):
    os.environ[f"{_name}_STORAGE_DIR"] = os.path.join(_TMP, _name.lower())
os.environ["ENVIRONMENT"] = "development"
os.environ["UCH_AUTO_JOBS"] = os.environ["FNC_AUTO_JOBS"] = os.environ["TPL_AUTO_JOBS"] = "0"
os.environ.setdefault("TPL_DEMO", "0")  # a test makes its own cases
os.environ.setdefault("UCH_DEMO", "0")

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

import app.db.fin_seed as fin_seed  # noqa: E402
import app.db.grv_seed as grv_seed  # noqa: E402
import app.db.ptx_seed as ptx_seed  # noqa: E402
import app.db.seed as seed  # noqa: E402
import app.db.tpl_seed as tpl_seed  # noqa: E402
import app.db.water_seed as water_seed  # noqa: E402
from app.core.module_kit import today, utcnow  # noqa: E402,F401
from app.core.uch_calc import add_months, month_end, month_start  # noqa: E402,F401
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.fin_models import FinSourceLink  # noqa: E402
from app.main import app  # noqa: E402

P, U, G, F, T, X, B = "/api/v1/tpl", "/api/v1/uch", "/api/v1/grv", "/api/v1", "/api/v1/trl", "/api/v1/ptx", "/api/v1/bpm"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
PLANNER, COMMISSIONER, CASHIER, CITIZEN, INSPECTOR = tpl_seed.PLANNER, tpl_seed.COMMISSIONER, tpl_seed.CASHIER, tpl_seed.CITIZEN, tpl_seed.INSPECTOR
ACCOUNTS, NODAL, REVENUE = "accounts.officer@gwmc.gov.in", "grievance.officer@gwmc.gov.in", ptx_seed.OFFICER if hasattr(ptx_seed, "OFFICER") else "revenue.officer@gwmc.gov.in"


def _seed_password(user):
    text = inspect.getsource(seed)  # these demo passwords live in the seed only
    spot = text.index(f'"{user}"')
    near = text[max(0, spot - 600):spot + 600]
    return (re.search(r'hash_password\("([^"]+)"\)', near[600:]) or re.search(r'hash_password\("([^"]+)"\)', near)).group(1)


PASSWORDS = {PLANNER: _seed_password(PLANNER), CITIZEN: _seed_password(CITIZEN), COMMISSIONER: water_seed.DEMO_PASSWORD, CASHIER: water_seed.DEMO_PASSWORD, INSPECTOR: tpl_seed.DEMO_PASSWORD, ACCOUNTS: fin_seed.DEMO_PASSWORD,
             NODAL: grv_seed.DEMO_PASSWORD, REVENUE: ptx_seed.DEMO_PASSWORD}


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

    async def call(self, method, path, user, body=None, expect=(200, 201), base=P, **params):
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
        r = await self.c.post(P + "/uploads", headers=await self._head(user), files={"file": ("p.png", PNG, "image/png")})
        assert r.status_code == 201, r.text
        return r.json()["ref"]

    async def pay(self, no, amount=None, user=CASHIER, mode="CASH", expect=(200, 201), **more):
        amount = amount if amount is not None else await self.due(no)
        return await self.post("/payments", user, {"refNo": no, "amount": str(amount), "mode": mode, "idempotencyKey": key(), **more}, expect)

    async def pay_online(self, no, amount=None, user=CITIZEN):
        amount = amount if amount is not None else await self.due(no, user)
        order = await self.post("/payments/online", user, {"refNo": no, "amount": str(amount)})
        return await self.post(f"/payments/online/{order['orderId']}/pay", user, {"success": True})

    async def due(self, no, user=CASHIER):
        return d((await self.get(f"/due/{no}", user))["due"])

    async def open(self, kind, user=CITIZEN, expect=201, **values):
        """Fills in an application's own form."""
        return await self.post(f"/case-kinds/{kind}/open", user, {"values": {"person": "K. Venkateshwarlu", "mobile": "9000000101", **values}}, expect)

    async def act(self, no, code, user=PLANNER, expect=200, **values):
        return await self.post(f"/cases/{no}/act/{code}", user, {"values": values}, expect)

    async def case(self, no, user=PLANNER):
        return await self.get(f"/cases/{no}", user)

    async def proof(self, user, spot):
        """A photo taken at a place: (lng, lat)."""
        return {"photoRef": await self.photo(user), "latitude": spot[1], "longitude": spot[0]}


async def change(table, *where, **values):
    """Moves a row's dates, as if time had passed."""
    async with AsyncSessionLocal() as db:
        await db.execute(update(table).where(*where).values(**values))
        await db.commit()


async def nightly():
    """What runs by itself every night."""
    from app.api.v1.tpl.common import system_context
    from app.api.v1.tpl.jobs import daily
    async with AsyncSessionLocal() as db:
        return await daily(db, system_context("GWMC"))


async def rows(table, *where):
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(table).where(*where))).scalars().all())


async def books_agree(api):
    """Finance takes everything in and its control accounts match what the module says is owed."""
    out = await api.post("/fin/postings/run", ACCOUNTS, base=F)
    assert out["problems"] == [], out
    check = await api.get("/fin/postings/control", ACCOUNTS, base=F)
    assert check["agrees"], [r for r in check["rows"] if not r["agrees"]]
    lost = [(x.source_type, x.suspense_json) for x in await rows(FinSourceLink) if x.suspense_json]
    assert check["suspense"] == 0 and not lost, lost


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
