"""What the Stores tests share: the app on a fresh database, sign-ins, stock to work with, and the check that everything adds up."""
import asyncio
import base64
import inspect
import os
import re
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="inv-e2e-")
# TEST_DATABASE_URL runs the same test on PostgreSQL (an empty database you can throw away); SQLite otherwise
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/inv.db"
for _name in ("FNC", "TPL", "UCH", "WATER", "PTX", "GRV", "BPM", "INV"):
    os.environ[f"{_name}_STORAGE_DIR"] = os.path.join(_TMP, _name.lower())
os.environ["ENVIRONMENT"] = "development"
os.environ["UCH_AUTO_JOBS"] = os.environ["FNC_AUTO_JOBS"] = os.environ["TPL_AUTO_JOBS"] = os.environ["INV_AUTO_JOBS"] = "0"
for _name in ("TPL", "UCH", "INV"):
    os.environ.setdefault(f"{_name}_DEMO", "0")

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

import app.db.fin_seed as fin_seed  # noqa: E402
import app.db.inv_seed as inv_seed  # noqa: E402
import app.db.seed as seed  # noqa: E402
import app.db.water_seed as water_seed  # noqa: E402
from app.core.module_kit import today, utcnow  # noqa: E402,F401
from app.db.inv_models import InvSetting  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.main import app  # noqa: E402

P, W, F = "/api/v1/inv", "/api/v1/water", "/api/v1/fin"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
OFFICER, KEEPER, COMMISSIONER = inv_seed.OFFICER, inv_seed.KEEPER, inv_seed.COMMISSIONER
WATER, CREW, ACCOUNTANT, ACCOUNTS = inv_seed.WATER_OFFICER, inv_seed.CREW, inv_seed.ACCOUNTANT, inv_seed.ACCOUNTS
CITIZEN = "citizen@gmail.com"


def _seed_password(user):
    text = inspect.getsource(seed)  # this demo password lives in the seed only
    spot = text.index(f'"{user}"')
    near = text[max(0, spot - 600):spot + 600]
    return (re.search(r'hash_password\("([^"]+)"\)', near[600:]) or re.search(r'hash_password\("([^"]+)"\)', near)).group(1)


PASSWORDS = {OFFICER: inv_seed.DEMO_PASSWORD, KEEPER: inv_seed.DEMO_PASSWORD, COMMISSIONER: water_seed.DEMO_PASSWORD, WATER: water_seed.DEMO_PASSWORD, CREW: water_seed.DEMO_PASSWORD,
             ACCOUNTANT: fin_seed.DEMO_PASSWORD, ACCOUNTS: fin_seed.DEMO_PASSWORD, CITIZEN: _seed_password(CITIZEN)}


def key():
    return uuid.uuid4().hex


def d(value):
    return Decimal(str(value))


def day(n=0):
    import datetime
    return (today() + datetime.timedelta(days=n)).isoformat()


class Api:
    def __init__(self, client):
        self.c, self.tokens = client, {}

    async def head(self, user):
        if user not in self.tokens:
            r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
            assert r.status_code == 200, f"{user}: {r.text}"
            self.tokens[user] = r.json()["accessToken"]
        return {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, body=None, expect=(200, 201), base=P, **params):
        r = await self.c.request(method, base + path, headers=await self.head(user), json=body, params=params)
        assert r.status_code in (expect if isinstance(expect, tuple) else (expect,)), f"{method} {path} as {user} -> {r.status_code}: {r.text[:900]}"
        return r.json()

    async def get(self, path, user=OFFICER, expect=200, **params):
        return await self.call("GET", path, user, expect=expect, **params)

    async def post(self, path, user, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, user, body or {}, expect, **params)

    async def put(self, path, user, body, expect=200):
        return await self.call("PUT", path, user, body, expect)

    async def photo(self, user):
        r = await self.c.post(P + "/uploads", headers=await self.head(user), files={"file": ("p.png", PNG, "image/png")})
        assert r.status_code == 201, r.text
        return r.json()["ref"]

    # ---- the steps most tests need ----
    async def stock(self, *lines, store="CEN"):
        """(item, quantity, value, more) already lying in a store."""
        rows = [{"item": i, "quantity": str(n), "value": str(v), **(more[0] if more else {})} for i, n, v, *more in lines]
        return await self.post("/opening", OFFICER, {"store": store, "lines": rows})

    async def ask(self, *lines, user=WATER, department="WATER", expect=201, **more):
        body = {"department": department, "jobTitle": "Pipe repair, Hunter Road", "jobRef": "WRK-1", "neededBy": day(1), "lines": [{"item": i, "quantity": str(n)} for i, n in lines], **more}
        return (await self.post("/requests", user, body, expect)).get("requestNo")

    async def approve(self, no, user=COMMISSIONER, **more):
        return await self.post(f"/requests/{no}/decide", user, {"approve": True, **more})

    async def give(self, no, *lines, store="CEN", user=KEEPER, expect=201, to="M. Suresh"):
        return (await self.post(f"/requests/{no}/give", user, {"store": store, "givenTo": to, "lines": [{"lineNo": n, "quantity": str(q)} for n, q in lines]}, expect)).get("slipNo")

    async def free(self, item, store=None):
        x = await self.get(f"/items/{item}")
        return d(x["free"]) if store is None else next((d(s["free"]) for s in x["stores"] if s["code"] == store), d(0))


async def change(table, *where, **values):
    """Moves a row's dates, as if time had passed."""
    async with AsyncSessionLocal() as db:
        await db.execute(update(table).where(*where).values(**values))
        await db.commit()


async def set_value(name, **parts):
    """Part of a setting, as if the city had chosen it some time ago."""
    from app.api.v1.inv.common import get_setting
    from app.core.module_kit import dumps
    async with AsyncSessionLocal() as db:
        value = {**await get_setting(db, "GWMC", name), **parts}
        db.add(InvSetting(tenant_id="GWMC", key=name, value_json=dumps(value), effective_from=today(), reason="For the test", created_by="test"))
        await db.commit()


async def nightly():
    """What runs by itself every night."""
    from app.api.v1.inv.common import system_context
    from app.api.v1.inv.jobs import daily
    async with AsyncSessionLocal() as db:
        return await daily(db, system_context("GWMC"))


async def rows(table, *where):
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(table).where(*where))).scalars().all())


async def adds_up():
    """Shelves, the way between stores, movements and Finance all say the same, to the paisa."""
    from app.api.v1.inv.common import system_context
    from app.api.v1.inv.finance import agreement
    from app.api.v1.inv.ledger import check
    async with AsyncSessionLocal() as db:
        wrong = await check(db, "GWMC")
        assert wrong == [], wrong
        books = await agreement(db, system_context("GWMC"))
        assert books["on"] and books["differences"] == [], books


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
