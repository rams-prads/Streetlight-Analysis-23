"""
End-to-end tests of closing a complaint properly (Module 3, SRS GRV-FR-012, 016, 017, 018 and 019), one test per process,
against a fresh database. The app starts once; each test files its own complaints through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_closure_e2e.py -q
"""
import asyncio

import httpx
import pytest

# sets the throwaway database and storage before the app is imported
from test_grv_e2e import (  # noqa: E402
    AE_ROADS, ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, PNG, SANITARY, WARD14, Api, app, backdate,
)

LAT, LNG = WARD14


@pytest.fixture(scope="module")
def run():
    """Runs a test's steps against one started app: run(steps) where steps is an async function taking the API client."""
    with asyncio.Runner() as runner:
        async def start():
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120)
            api = Api(client)
            for u in (NODAL, CALL, HEALTH, SANITARY, EE, AE_ROADS, COMMISSIONER, CSC, CITIZEN, ANITHA):
                await api.login(u)
            return lifespan, client, api

        async def stop(lifespan, client):
            await client.aclose()
            await lifespan.__aexit__(None, None, None)

        lifespan, client, api = runner.run(start())
        yield lambda steps: runner.run(steps(api))
        runner.run(stop(lifespan, client))


async def file(api, text, user=CITIZEN, **extra):
    """A new complaint in ward 14, by default the citizen's own garbage complaint with its place on the map."""
    body = {"categoryCode": "GARBAGE", "description": text, "latitude": LAT, "longitude": LNG, **extra}
    return (await api.post("/tickets", {k: v for k, v in body.items() if v is not None}, user))["ticketNo"]


def step(ticket, action):
    return [e for e in ticket["timeline"] if e["action"] == action]


def test_reassigning_needs_a_reason(run):  # GRV-FR-012
    async def steps(api):
        no = await file(api, "Garbage heap behind the bus shelter, three days now.")
        assert (await api.get(f"/tickets/{no}", HEALTH))["assignedTo"] == SANITARY  # the first hand-over is automatic
        refused = await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=HEALTH)
        assert "why" in refused["detail"].lower()
        await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=HEALTH, remark="  no ")
        await api.act(no, HEALTH, expect=400, action="ASSIGN", assignTo=SANITARY, remark="He already has this one")
        await api.act(no, SANITARY, expect=403, action="ASSIGN", assignTo=HEALTH, remark="Too much on my list today")
        await api.act(no, HEALTH, action="ASSIGN", assignTo=HEALTH, remark="Mallesh is on leave today")
        seen = await api.get(f"/tickets/{no}", NODAL)
        assert seen["assignedTo"] == HEALTH and step(seen, "REASSIGNED")[0]["remark"].endswith("Mallesh is on leave today")
        told = await api.get("/notifications", NODAL, search=no, limit=100)
        assert SANITARY in [n["recipient"] for n in told["items"] if n["template"] == "REASSIGNED"]  # the one who had it hears
        # the citizen sees that it changed hands, not the reason
        public = step(await api.get(f"/tickets/{no}", CITIZEN), "REASSIGNED")
        assert public and public[0]["remark"] is None
        # sending it to another department and closing it without action need a reason too
        await api.act(no, HEALTH, expect=400, action="TRANSFER", departmentCode="ENGINEERING")
        await api.act(no, NODAL, expect=400, action="REJECT")
    run(steps)
