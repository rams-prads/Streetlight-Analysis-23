"""What the newer Trade Licences tests share: the app on a fresh database, sign-ins, and applying, deciding and paying in one call each."""
import asyncio
import base64
import os
import tempfile
import uuid
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="trl-kit-")
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/trl.db"
for _name in ("TRL", "FNC", "TPL", "UCH", "WATER", "PTX", "GRV", "BPM"):
    os.environ[f"{_name}_STORAGE_DIR"] = os.path.join(_TMP, _name.lower())
os.environ["ENVIRONMENT"] = "development"
for _name in ("TRL", "UCH", "FNC", "TPL"):
    os.environ[f"{_name}_AUTO_JOBS"] = "0"

os.environ.setdefault("UCH_DEMO", "0")
os.environ.setdefault("TPL_DEMO", "0")

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from app.core.module_kit import today  # noqa: E402,F401
from app.db.fin_seed import DEMO_PASSWORD as FIN_PASSWORD  # noqa: E402
from app.db.ptx_seed import DEMO_PASSWORD as PTX_PASSWORD  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.trl_seed import DEMO_PASSWORD  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as CITY_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

T, X, U, W, F = "/api/v1/trl", "/api/v1/ptx", "/api/v1/uch", "/api/v1/water", "/api/v1/fin"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
OFFICER, INSPECTOR, COMMISSIONER, CASHIER = "licensing.officer@gwmc.gov.in", "licensing.inspector@gwmc.gov.in", "commissioner@gwmc.gov.in", "cashier@gwmc.gov.in"
ACCOUNTS, CITIZEN, REVENUE, OTHER = "accounts.officer@gwmc.gov.in", "citizen@gmail.com", "revenue.officer@gwmc.gov.in", "anitha@citizen.in"
PASSWORDS = {OFFICER: DEMO_PASSWORD, INSPECTOR: DEMO_PASSWORD, COMMISSIONER: CITY_PASSWORD, CASHIER: CITY_PASSWORD, ACCOUNTS: FIN_PASSWORD, REVENUE: PTX_PASSWORD, OTHER: "Demo@123", CITIZEN: "Citizen@123"}
PAPERS = ("PHOTO_ID", "SITE_PHOTO", "SITE_PLAN", "RENT_AGREEMENT", "OWNER_NOC", "CONSTITUTION_PROOF")
HOME, SHOP, RENTED = "GWMC-P-00000001", "GWMC-P-00000002", "GWMC-P-00000003"


def key():
    return uuid.uuid4().hex


def d(value):
    return Decimal(str(value))


class Api:
    def __init__(self, client):
        self.c, self.tokens, self.paper, self.trades = client, {}, None, {}

    async def head(self, user, tenant="GWMC"):
        if user not in self.tokens:
            r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": PASSWORDS[user]})
            assert r.status_code == 200, f"{user}: {r.text}"
            self.tokens[user] = r.json()["accessToken"]
        return {"X-Tenant-ID": tenant, "Authorization": f"Bearer {self.tokens[user]}"}

    async def call(self, method, path, user, body=None, expect=(200, 201), base=T, tenant="GWMC", **params):
        r = await self.c.request(method, base + path, headers=await self.head(user, tenant), json=body, params=params)
        assert r.status_code in (expect if isinstance(expect, tuple) else (expect,)), f"{method} {path} as {user} -> {r.status_code}: {r.text[:900]}"
        return r.json()

    async def get(self, path, user, expect=200, **params):
        return await self.call("GET", path, user, expect=expect, **params)

    async def post(self, path, user, body=None, expect=(200, 201), **params):
        return await self.call("POST", path, user, body or {}, expect, **params)

    async def photo(self, path, user):
        r = await self.c.post(T + path, headers=await self.head(user), files={"file": ("p.png", PNG, "image/png")})
        assert r.status_code == 201, r.text
        return r.json()["ref"]

    async def trade(self, code):
        if not self.trades:
            self.trades = {t["code"]: t["id"] for t in (await self.get("/portal/trades", CITIZEN, limit=100))["items"]}
        return self.trades[code]

    async def apply(self, code, expect=201, user=CITIZEN, **over):
        self.paper = self.paper or await self.photo("/portal/uploads", CITIZEN)
        body = {"kind": "NEW", "mobile": "9100000701", "declarations": ["1", "2", "3", "4"], "registrations": [], "constitution": "INDIVIDUAL", "propertyNumber": RENTED, "tenure": "RENT", "areaSqft": 120,
                "roadWidthFt": 30, "categoryId": await self.trade(code), "tradeName": f"Test {code}", "documents": [{"name": c, "ref": self.paper, "code": c} for c in PAPERS]}
        out = await self.post("/portal/applications", user, {**body, **over}, expect)
        return out.get("application") or out

    async def approve(self, no, expect=200):
        return await self.post(f"/applications/{no}/decide", OFFICER, {"decision": "APPROVE", "note": "Seen and in order."}, expect)

    async def pay(self, no, user=CITIZEN, expect=(200, 201)):
        return await self.post(f"/portal/applications/{no}/pay", user, {"mode": "UPI", "idempotencyKey": key()}, expect)

    async def licence(self, code, **over):
        """Applied for, approved where the desk decides, and paid: the licence number."""
        a = await self.apply(code, **over)
        if a["status"] == "WITH_DESK":
            await self.approve(a["applicationNo"])
        return (await self.pay(a["applicationNo"]))["licenceNo"]

    async def change(self, licence, **body):
        """Asks for a change, has it approved, and pays what it costs."""
        self.paper = self.paper or await self.photo("/portal/uploads", CITIZEN)
        papers = [{"name": c, "ref": self.paper, "code": c} for c in PAPERS] if body["kind"] == "SHIFT" else []
        a = (await self.post(f"/portal/licences/{licence}/changes", CITIZEN, {"note": "Asked for in a test of the register.", "documents": papers, **body}))["application"]
        out = await self.approve(a["applicationNo"])
        if out["application"]["status"] == "PAYMENT_DUE":
            await self.pay(a["applicationNo"])
        return out

    async def told(self, licence):
        """What each module did when it was last told of the licence."""
        last = (await self.get(f"/establishments/{licence}/place", OFFICER))["last"]
        return {**{r["module"]: r for r in last["results"]}, "why": last["why"], "waiting": last["waiting"]}


async def rows(table, *where):
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(table).where(*where))).scalars().all())


async def change_row(table, *where, **values):
    async with AsyncSessionLocal() as db:
        await db.execute(update(table).where(*where).values(**values))
        await db.commit()


async def books_agree(api):
    """Finance takes every entry in, with an account for each."""
    out = await api.post("/postings/run", ACCOUNTS, base=F)
    assert not [p for p in out["problems"] if "Trade Licences" in p], out
    stuck = await api.get("/postings/exceptions", ACCOUNTS, base=F, module="TRL")
    assert stuck["total"] == 0, stuck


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
