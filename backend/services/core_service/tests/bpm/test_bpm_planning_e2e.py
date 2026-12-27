"""Building Permissions asks Town Planning about the place (SRS I-01, I-29): surveyed facts count, approximate ones go to an officer, and a later change reaches the application."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import B, CITIZEN, HOUSE, PLANNER, change, rows, today
from app.core import geo
from app.db.bpm_models import BpmApplication
from app.db.gis_models import GisGeometry
from app.db.ptx_models import PtxProperty
from app.db.session import AsyncSessionLocal
from app.db.tpl_models import TplAnswer, TplPlanFeature, TplRuleSet
from app.db.tpl_seed import off


def block(ward, x, y, wide, tall):
    ring = [off(ward, *s) for s in ((x, y), (x + wide, y), (x + wide, y + tall), (x, y + tall))]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


W, X, Y = 22, 4000, 1500  # empty ground, away from the sample shapes


async def survey(prop, x):
    """Gives a property a surveyed plot on the empty ground; returns where to click."""
    shape = block(W, x, Y, 14, 14)
    b = geo.bbox(shape)
    await change(GisGeometry, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == prop.id, geometry=shape, is_approximate=False, min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3])
    lng, lat = geo.middle(shape)
    await change(PtxProperty, PtxProperty.id == prop.id, latitude=lat, longitude=lng)
    return {"lat": lat, "lng": lng}


async def draw(layer, key, shape, sure=True, **facts):
    plan = (await rows(TplPlanFeature))[0].plan_id
    b = geo.bbox(shape) if shape["type"] == "Polygon" else geo.line_bbox(shape)
    async with AsyncSessionLocal() as db:
        db.add(TplPlanFeature(tenant_id="GWMC", plan_id=plan, layer=layer, feature_key=key, name=key, geometry=shape, is_approximate=not sure, valid_from=today(), min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3], **facts))
        await db.commit()


def test_what_the_map_knows_counts(run):
    async def steps(api):
        async def preview(**more):
            return await api.post("/preview", CITIZEN, {**HOUSE, **more}, 200, base=B)

        async def apply(expect=200, **more):
            return await api.post("/applications", CITIZEN, {**HOUSE, **more}, expect, base=B)
        first, second, third = (await rows(PtxProperty, PtxProperty.upin.in_(["GWMC-P-00000010", "GWMC-P-00000011", "GWMC-P-00000012"])))[:3]
        here, near_lake, rough = await survey(first, X), await survey(second, X + 300), await survey(third, X + 600)
        await draw("LANDUSE", "homes", block(W, X - 100, Y - 100, 900, 300), kind="RESIDENTIAL")
        line = {"type": "LineString", "coordinates": [off(W, X - 100, Y - 6), off(W, X + 800, Y - 6)]}
        await draw("ROAD", "Test Road", line, width_m=9.0)

        # without a place nothing changes; with one the map's own zone and road are used, whatever was typed
        assert (await preview())["planning"] is None
        ok = await preview(**here)
        assert ok["route"] == "INSTANT" and ok["planning"]["zone"]["code"] == "R" and ok["planning"]["doubts"] == [] and ok["scrutinyOk"]
        typed = await apply(**here, zone="C", roadWidthM=30, projectName="Typed wrongly")
        assert typed["zone"] == "R" and typed["roadWidthM"] == 9 and typed["route"] == "INSTANT"
        await apply(422, **here, zone="C", buildingUse="COMMERCIAL")
        tall = await preview(**here, roadWidthM=30, heightM=14, floors=4, builtUpSqm=440, setbackFrontM=5, setbackRearM=3, setbackSideM=3)
        assert [r["code"] for r in tall["scrutiny"] if not r["ok"]] == ["HEIGHT"], "a 9 m road allows 10 m, however wide it was typed"

        # a surveyed lake: no building within 30 m of it
        lake = await api.post("/areas", PLANNER, {"kind": "LAKE", "name": "Test Tank", "sizeHa": 20, "surveyed": True, "geometry": block(W, X + 320, Y, 60, 60)})
        wet = await preview(**near_lake)
        assert [r["en"] for r in wet["scrutiny"] if not r["ok"]] == ["Outside the limit of Test Tank"] and not wet["scrutinyOk"]
        await apply(422, **near_lake)
        # the same lake drawn roughly: an officer looks, nobody is refused
        await api.post(f"/areas/{lake['areaNo']}/change", PLANNER, {"kind": "LAKE", "name": "Test Tank", "sizeHa": 20, "surveyed": False, "geometry": block(W, X + 620, Y, 60, 60), "reason": "The first drawing was of another tank"})
        maybe = await preview(**rough)
        assert maybe["route"] == "SINGLE_WINDOW" and maybe["scrutinyOk"] and any("Test Tank" in x for x in maybe["planning"]["doubts"]) and [n["code"] for n in maybe["nocs"]] == ["IRRIGATION"]
        sent = await apply(**rough, projectName="Beside the tank")
        assert any(e["action"] == "TO_CONFIRM" for e in sent["events"])

        # a monument appears while an application waits: its NOC is asked for, and it is listed for the planner
        waiting = await apply(**here, projectName="Waiting to pay")
        assert waiting["nocs"] == [] and len(await rows(TplAnswer, TplAnswer.ref_no == waiting["appNo"])) == 1
        out = await api.post("/areas", PLANNER, {"kind": "MONUMENT", "name": "Test Gate", "surveyed": True, "geometry": block(W, X, Y + 150, 10, 10)})
        assert out["rechecked"] >= 1
        now = await api.get(f"/applications/{waiting['appNo']}", CITIZEN, base=B)
        assert "NMA" in [n["code"] for n in now["nocs"]] and any(e["action"] == "PLAN_CHANGED" for e in now["events"]) and now["planning"]["conditions"]
        listed = await api.get("/rechecks", PLANNER, search=waiting["appNo"])
        assert listed["total"] == 1 and listed["items"][0]["module"] == "BPM"
        # then a protected limit covers the plot: it cannot be paid for or approved, and it is not refused by itself
        await api.post("/areas", PLANNER, {"kind": "MONUMENT", "name": "Test Tower", "surveyed": True, "geometry": block(W, X + 40, Y, 10, 10)})
        now = await api.get(f"/applications/{waiting['appNo']}", CITIZEN, base=B)
        assert now["status"] == "FEE_DUE" and not now["scrutinyOk"] and now["route"] == "SINGLE_WINDOW"
        await signed(api, waiting["appNo"])
        await api.post(f"/applications/{waiting['appNo']}/pay", CITIZEN, {}, 409, base=B)

        # an application already decided is left alone
        done = await apply(**near_lake, projectName="Approved already")
        await signed(api, done["appNo"])
        await api.post(f"/applications/{done['appNo']}/pay", CITIZEN, {}, base=B)
        await api.post("/areas", PLANNER, {"kind": "MONUMENT", "name": "Test Arch", "surveyed": True, "geometry": block(W, X + 340, Y, 10, 10)})
        after = await api.get(f"/applications/{done['appNo']}", CITIZEN, base=B)
        assert after["status"] == "APPROVED" and after["scrutinyOk"] and not (await rows(TplAnswer, TplAnswer.ref_no == done["appNo"]))[0].is_open

        got = await api.get("/place", CITIZEN, base=B, **here)
        assert got["known"] and got["plan"]["plot"] and got["plan"]["shapes"]["roads"]
        # a city without Town Planning's rules goes on as before
        await change(TplRuleSet, TplRuleSet.tenant_id == "GWMC", state="REFUSED")
        assert (await api.get("/place", CITIZEN, base=B, **here))["known"] is False
        alone = await apply(**here, projectName="On its own")
        assert alone["planning"] is None and alone["zone"] == "R" and len(await rows(BpmApplication, BpmApplication.app_no == alone["appNo"])) == 1
    run(steps)
