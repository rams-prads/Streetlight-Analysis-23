"""The report, the public register with its map, the layers of the City Map, and that the sample data opens everywhere (SRS BPM-FR-018, BPM-FR-019)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, CITIZEN, COMMISSIONER, HOUSE, PLANNER, applied, d, rows, today
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmLedger


def test_the_report_adds_up(run):
    async def steps(api):
        await api.get("/report", CITIZEN, 403, base=B)
        a = await applied(api, HOUSE, projectName="Counted today")
        r = await api.get("/report", PLANNER, base=B, **{"from": str(today()), "to": str(today())})
        house = next(k for k in r["kinds"] if k["code"] == "HOUSE")
        assert house["received"] == 1 and house["permits"] == 1
        paid = -sum(x.amount for x in await rows(BpmLedger, BpmLedger.ref_no == a["appNo"], BpmLedger.txn_type == "PAYMENT"))
        assert sum(d(h["amount"]) for h in r["collected"]["heads"]) == paid == d(a["fee"])
        assert d(r["collected"]["own"]) + d(r["collected"]["cess"]) + d(r["collected"]["held"]) == paid
        year = await api.get("/report", COMMISSIONER, base=B, **{"from": "2020-01-01", "to": str(today())})
        assert len(year["kinds"]) > 3 and year["agencies"] and sum(k["permits"] for k in year["kinds"]) == len([x for x in await rows(BpmApplication) if x.approved_at])
        assert all(x["asked"] >= 0 and x["waiting"] >= x["late"] for x in year["agencies"])
        await api.get("/report", PLANNER, 400, base=B, **{"from": str(today()), "to": "2020-01-01"})
        dash = (await api.get("/dashboard", PLANNER, base=B))["figures"]
        assert dash["rainCertified"] >= 2 and dash["treesAsked"] == 1 and dash["changes"] == 1 and dash["stagesWaiting"] == 1
    run(steps)


def test_anyone_sees_the_register_but_no_names(run):
    async def steps(api):
        a = await applied(api, HOUSE, projectName="On the public list", applicantName="Q. Unmistakable")
        got = (await api.c.get(f"{B}/public/register", params={"tenant": "GWMC", "search": a["permitNo"]}))
        assert got.status_code == 200 and got.json()["total"] == 1 and "Unmistakable" not in got.text and "9000000101" not in got.text
        every = (await api.c.get(f"{B}/public/register", params={"tenant": "GWMC", "limit": 5})).json()
        assert every["total"] == sum(every["counts"].values()) and len(every["items"]) == 5 and every["map"]
        finished = (await api.c.get(f"{B}/public/register", params={"tenant": "GWMC", "kind": "OC"})).json()
        assert finished["total"] == every["counts"]["OC"] and all(x["ocNo"] for x in finished["items"])
        assert (await api.c.get(f"{B}/public/register", params={"tenant": "GWMC", "limit": 500})).status_code == 422
    run(steps)


def test_every_sample_application_opens(run):
    async def steps(api):
        for x in await rows(BpmApplication):
            for who in (PLANNER, COMMISSIONER):
                a = await api.get(f"/applications/{x.app_no}", who, base=B)
                assert a["site"] and isinstance(a["can"]["change"], list)
        for path in ("/visits", "/changes", "/rain", "/trees", "/professionals"):
            got = await api.get(path, PLANNER, base=B)
            assert got["total"] >= 1 and got["counts"], path
        assert (await api.get("/rain", CITIZEN, base=B))["total"] >= 1
        # the City Map
        layers = await api.get("/layers", COMMISSIONER, base="/api/v1/gis")
        assert {"bpm-permits", "bpm-rain"} <= {x["id"] for x in layers["layers"]}, layers
        assert "permits" in [v["id"] for v in (await api.get("/config", COMMISSIONER, base="/api/v1/gis"))["views"]]
        pins = (await api.get("/layers/bpm-permits", COMMISSIONER, base="/api/v1/gis"))["features"]
        assert len(pins) == len([a for a in await rows(BpmApplication) if a.lat and a.status not in ("REJECTED", "REVOKED")])
        rain = (await api.get("/layers/bpm-rain", COMMISSIONER, base="/api/v1/gis"))["features"]
        assert {f["properties"]["state"] for f in rain} == {"GOOD", "CHECK", "STOPPED"} and all(f["properties"]["rechargeM3PerYear"] > 0 for f in rain), rain
        await api.get("/layers/bpm-permits", CITIZEN, (403, 404), base="/api/v1/gis")
    run(steps)
