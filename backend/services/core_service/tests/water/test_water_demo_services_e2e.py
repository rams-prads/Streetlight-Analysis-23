"""
The demo records for Water's connection services: every list has something to show, each record can be worked on, and starting the
service again adds nothing.

Run from backend/services/core_service:
    python -m pytest tests/water/test_water_demo_services_e2e.py -q
"""
from test_water_e2e import COMMISSIONER, FIELD, OFFICER, READER
from test_water_network_e2e import photo, run, today  # noqa: F401  (the fixture)

DEMO_SERVICES = True
LISTS = {"/sewer/schemes": 1, "/bulk": 1, "/temporary": 1, "/road-cuts": 3, "/hearings": 1, "/special-readings": 1, "/settlement-schemes": 1}


def test_every_list_has_a_demo_record(run):  # noqa: F811
    async def steps(api):
        from app.db.session import AsyncSessionLocal
        from app.db.water_service_seed import seed_water_service
        for _ in range(2):
            for path, count in LISTS.items():
                assert (await api.get(path, OFFICER))["total"] == count, path
            async with AsyncSessionLocal() as db:
                await seed_water_service(db)
        services = await api.get("/sewer/services", OFFICER)
        assert {x["state"] for x in services["items"]} == {"CONNECTED", "NOT_CONNECTED"} and services["late"] > 0
        assert len((await api.get(f"/bulk/{(await api.get('/bulk', OFFICER))['items'][0]['consumerNo']}", OFFICER))["units"]) == 4
        # each waits for the right person
        case = (await api.get("/hearings", OFFICER))["items"][0]
        assert case["state"] == "ISSUED" and "reply" in case["actions"] and case["assessedCharge"] > 0
        waiting = [x for x in await approvals(api) if x["approvalType"] == "SETTLEMENT_SCHEME"]
        await api.post(f"/approvals/{waiting[0]['id']}/decide", {"decision": "APPROVE", "remark": "As resolved"}, COMMISSIONER)
        assert (await api.get("/settlement-schemes", OFFICER))["items"][0]["running"] is True
        cuts = {x["state"]: x for x in (await api.get("/road-cuts", OFFICER))["items"]}
        await api.post(f"/road-cuts/{cuts['ASKED']['cutNo']}/decide", {"grant": True, "permissionNo": "RW/130"}, OFFICER)
        await api.post(f"/road-cuts/{cuts['CUT']['cutNo']}/repaired", {"repairedOn": str(today()), "photoRef": await photo(api, FIELD)}, FIELD)
        assert {x["state"] for x in (await api.get("/road-cuts", OFFICER))["items"]} == {"GRANTED", "REPAIRED"}
        assert (await api.get("/special-readings", READER))["total"] == 1
    run(steps)


async def approvals(api):
    got = await api.get("/approvals", COMMISSIONER, limit=100)
    return got["items"] if isinstance(got, dict) else got
