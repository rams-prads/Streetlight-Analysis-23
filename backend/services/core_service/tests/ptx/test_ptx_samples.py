"""
The sample records for the later Property Tax features (app/db/ptx_more_seed.py): every part loads, each new screen has something to show, and
starting again adds nothing twice.
"""
import asyncio
import logging
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ptx-samples-")
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/ptx.db"
os.environ["PTX_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["WATER_STORAGE_DIR"] = os.path.join(_TMP, "water-storage")
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.db.ptx_more_seed import seed_ptx_more  # noqa: E402
from app.db.ptx_seed import DEMO_PASSWORD  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.main import app  # noqa: E402

OFFICER, COMMISSIONER, CITIZEN = "revenue.officer@gwmc.gov.in", "commissioner@gwmc.gov.in", "citizen@gmail.com"
PASSWORD = {OFFICER: DEMO_PASSWORD, COMMISSIONER: "Water@123", CITIZEN: "Citizen@123"}
LISTS = ["/show-causes", "/disputes", "/planning-referrals", "/surrenders", "/concessions", "/rainwater", "/segments", "/licence-checks", "/accommodation", "/accommodation/checks",
         "/builder-projects", "/occupancy-certificates", "/parcels", "/roads"]


async def scenario(caplog):
    async with app.router.lifespan_context(app):
        assert not [r.getMessage() for r in caplog.records if r.name == "app.db.ptx_more_seed" and r.levelno >= logging.ERROR]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=60) as client:
            tokens = {}
            for who, password in PASSWORD.items():
                tokens[who] = (await client.post("/api/v1/auth/signin", json={"userName": who, "password": password})).json()["accessToken"]

            async def get(path, who=OFFICER, **params):
                r = await client.get("/api/v1/ptx" + path, headers={"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {tokens[who]}"}, params=params)
                assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"
                return r.json()

            totals = {path: (await get(path))["total"] for path in LISTS}
            assert all(totals.values()), {p: n for p, n in totals.items() if not n}
            steps = await get("/show-causes/summary")
            assert steps["toSend"] and steps["waiting"] and steps["replied"] and steps["toDecide"], steps
            to_decide = (await get("/show-causes", COMMISSIONER, status="HEARD"))["items"][0]
            assert "DECIDE" in to_decide["actions"]                                                     # sent by the officer, so the Commissioner can decide
            assert (await get("/disputes", stayed="true"))["total"] == 1
            mine = (await get("/citizen/my-properties", CITIZEN))
            own = (mine["items"] if isinstance(mine, dict) else mine)[0]["upin"]
            waiting = (await get("/show-causes", search=own))["items"][0]
            assert waiting["status"] == "ISSUED" and waiting["replyUntil"]                                # served: the demo citizen has something to answer
            assert len((await get(f"/properties/{own}"))["earlierYears"]) == 3

            assert mine[0]["toAnswer"][0]["caseNo"] == waiting["caseNo"]
            check = (await get("/migration/cutover-checks"))["items"][0]
            assert check["wards"] == 5 and check["differences"] == 2                                      # two wards to look into, the rest agree

            async with AsyncSessionLocal() as db:
                await seed_ptx_more(db)
            assert {path: (await get(path))["total"] for path in LISTS} == totals


def test_every_sample_part_loads(caplog):
    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario(caplog))
