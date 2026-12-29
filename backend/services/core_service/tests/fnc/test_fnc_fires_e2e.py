"""Fires tied to their building and looked into within the week, hydrants and stations, and the report (SRS FNC-FR-015, 016, 017)."""
import datetime

from fnc_kit import *  # noqa: F403


def test_a_fire_is_tied_to_its_building_and_the_second_one_brings_an_audit(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.issued(lat=18.1101)
        b = await f.building(a["appNo"])
        no = b["buildingNo"]
        assert (await rows(FncApplication, FncApplication.app_no == a["appNo"]))[0].issued_at
        await change(FncApplication, FncApplication.app_no == a["appNo"], issued_at=now() - datetime.timedelta(days=9))
        near = (await f.get("/buildings-near", lat=18.1101, lng=79.5302))["items"]
        assert near[0]["buildingNo"] == no
        station = (await f.get("/stations"))["items"][0]["name"]
        at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))) - datetime.timedelta(hours=4)  # city time, with its zone
        fire = {"at": at.isoformat(), "reachedAt": (at + datetime.timedelta(minutes=9)).isoformat(), "station": station, "engines": 1, "cause": "ELECTRICAL", "text": "Short circuit in the lift room.", "loss": "125000.50"}
        await f.post("/fires", CITIZEN, 403, **fire, buildingNo=no)
        await f.post("/fires", expect=400, **fire)                                                          # nowhere
        await f.post("/fires", expect=400, **{**fire, "reachedAt": (at - datetime.timedelta(minutes=1)).isoformat()}, buildingNo=no)
        await f.post("/fires", expect=400, **{**fire, "station": "No such station"}, buildingNo=no)
        one = await f.post("/fires", **fire, buildingNo=no, photos=[await f.photo(None)])
        assert (one["nocThen"], one["minutesToReach"], float(one["loss"])) == ("VALID", 9, 125000.5)
        look = (await f.get("/visits", search=no, view="TODO"))["items"][0]
        assert look["purpose"] == "AFTER_FIRE" and (datetime.date.fromisoformat(look["dueOn"]) - today()).days <= 7
        await f.report(look["visitNo"])
        await f.post(f"/visits/{look['visitNo']}/decide", COMMISSIONER, accept=True)
        done = (await f.get("/fires", search=one["fireNo"]))["items"][0]
        assert done["state"] == "DONE" and done["reviewText"]

        # in the open first, then found to be this building
        two = await f.post("/fires", **fire, place="Lane behind the test hotel", lat=18.1101, lng=79.5302, wardNo=14)
        assert two["buildingNo"] is None
        await f.post(f"/fires/{two['fireNo']}/building", buildingNo=no)
        await f.post(f"/fires/{two['fireNo']}/building", expect=409, buildingNo=no)
        now_ = await f.building(a["appNo"])
        assert now_["score"] > b["score"] and now_["auditDue"] and datetime.date.fromisoformat(now_["auditDue"]) <= today() + datetime.timedelta(days=31)
        await f.post(f"/fires/{two['fireNo']}/cause", cause="KITCHEN")
        await f.post(f"/fires/{two['fireNo']}/cause", expect=400, cause="NOPE")
    run(scenario)


def test_map_hydrants_and_stations(run):
    async def scenario(api):
        f = Fire(api)
        m = await f.get("/map")
        assert {"buildings", "stations", "hydrants"} <= set(m) and m["stations"] and m["hydrants"]
        await f.get("/map", CITIZEN, 403)
        h = m["hydrants"][0]
        n = h.get("hydrantNo") or h["id"]
        weak = await f.post("/hydrants/tests", hydrantNo=n, bar=0.9)
        assert weak
        assert n in str((await f.get("/hydrants", view="WEAK"))["items"])
        await f.post("/hydrants/tests", expect=400, hydrantNo="H-999", bar=3)
        s = {"name": "Test Fire Station", "lat": 18.12, "lng": 79.53, "engines": 1}
        made = await f.post("/stations", **s)
        await f.post("/stations", expect=409, **s)
        changed = await api.call("PUT", f"/stations/{made['id']}", FIRE, {**s, "engines": 3}, 200, base=N)
        assert changed["engines"] == 3
        await f.post("/stations", CITIZEN, 403, **{**s, "name": "Another Station"})
    run(scenario)


def test_the_sample_city_adds_up(run):
    async def scenario(api):
        f = Fire(api)
        home = await f.get("/dashboard")
        assert home["standing"]
        r = await f.get("/report")
        assert r
        await f.get("/report", CITIZEN, 403)
        await f.get("/report", expect=400, **{"from": str(today()), "to": str(today() - datetime.timedelta(days=1))})
        for path in ("/buildings", "/visits", "/findings", "/audits", "/cases", "/fires", "/trades", "/hydrants", "/stations", "/auditors"):
            one = await f.get(path, limit=1)
            assert one["total"] >= 1 and len(one["items"]) == 1, path
            assert (await f.get(path, search="nothing-has-this-name"))["total"] == 0, path
        for path, views in {"/visits": ("TODO", "LATE", "LOOK", "DONE"), "/audits": ("WAITING", "LATE", "LOOK", "DONE"), "/findings": ("LATE", "OPEN", "FIXED", "CLOSED"), "/hydrants": ("WEAK",)}.items():
            for v in views:
                assert (await f.get(path, view=v))["total"] >= 0
    run(scenario)
