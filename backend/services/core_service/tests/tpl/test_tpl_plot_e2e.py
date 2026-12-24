"""Check a plot, protected areas, building rules and the land-use certificate, from the map to the signed paper (SRS TPL-FR-002, 003, 019, 023, 024)."""
import copy
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, change, d, rows, today
from app.core import geo
from app.db.gis_models import GisGeometry
from app.db.ptx_models import PtxProperty
from app.db.tpl_models import TplArea, TplCase, TplPlanFeature
from app.db.tpl_seed import off


def block(ward, x, y, wide, tall):
    ring = [off(ward, *s) for s in ((x, y), (x + wide, y), (x + wide, y + tall), (x, y + tall))]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


# empty ground east of ward 22, away from the sample shapes
W, X, Y = 22, 4000, 1500


def test_a_plot_and_what_limits_it(run):
    async def steps(api):
        prop = (await rows(PtxProperty, PtxProperty.upin == "GWMC-P-00000001"))[0]
        by_number = await api.post("/check", PLANNER, {"number": prop.upin})
        assert by_number["place"]["upin"] == prop.upin and by_number["zone"] and by_number["place"]["address"]
        by_click = await api.post("/check", CITIZEN, {"latitude": prop.latitude, "longitude": prop.longitude})
        assert by_click["place"]["upin"] == prop.upin and "address" not in by_click["place"], "a citizen is never told whose plot it is"
        await api.post("/check", CITIZEN, {"number": "Sy. No. 999999"}, 404)
        await api.post("/check", CITIZEN, {}, 422)
        assert any(x["number"] == prop.upin for x in (await api.get("/find", CITIZEN, search="00000001"))["items"])

        # a lake of 20 ha: nothing within 30 m of it
        lake = block(W, X, Y, 200, 200)
        added = await api.post("/areas", PLANNER, {"kind": "LAKE", "name": "Sample Tank", "sizeHa": 20, "surveyed": True, "geometry": lake})
        await api.post("/areas", CITIZEN, {"kind": "LAKE", "name": "Mine", "geometry": lake}, 403)

        async def ask(shape, **more):
            return await api.post("/check", PLANNER, {"geometry": shape, **more})
        on_line = await ask(block(W, X + 230, Y, 20, 20))        # its edge exactly on the 30 m line
        assert on_line["areas"] == []
        half = await ask(block(W, X + 220, Y, 20, 20))           # half inside
        hit = half["areas"][0]
        assert hit["areaNo"] == added["areaNo"] and hit["limitM"] == 30 and 0.4 <= hit["share"] <= 0.6 and half["conditions"][0]["code"] == "LAKE"
        whole = await ask(block(W, X + 202, Y, 20, 20))          # all of it inside
        assert whole["verdict"] == "DOUBT", "a plot drawn by hand is never refused by itself"
        assert all(a["noc"]["code"] == "IRRIGATION" for a in whole["areas"])

        # the same on a surveyed parcel is a plain no
        parcel = block(W, X + 202, Y, 20, 20)
        box = geo.bbox(parcel)
        await change(GisGeometry, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == prop.id, geometry=parcel, is_approximate=False, min_lng=box[0], min_lat=box[1], max_lng=box[2], max_lat=box[3])
        sure = await api.post("/check", PLANNER, {"number": prop.upin})
        assert sure["verdict"] == "NO" and any("Sample Tank" in r["text"] for r in sure["reasons"] if r["state"] == "fail")

        # a small lake has a narrower limit: 9 m below 10 ha
        lakes = await api.get(f"/areas/{added['areaNo']}", PLANNER)
        assert lakes["limitM"] == 30 and lakes["limit"]
        await api.post(f"/areas/{added['areaNo']}/change", PLANNER, {"kind": "LAKE", "name": "Sample Tank", "sizeHa": 6, "surveyed": True, "geometry": lake, "reason": "Measured again by Irrigation"})
        assert (await ask(block(W, X + 215, Y, 20, 20)))["areas"] == []
        old = await api.get(f"/areas/{added['areaNo']}", PLANNER)
        assert old["limitM"] == 9 and len(await rows(TplArea, TplArea.area_no == added["areaNo"])) == 2

        # a monument: none within 100 m, with permission to 200 m more
        await api.post("/areas", PLANNER, {"kind": "MONUMENT", "name": "Sample Fort Gate", "surveyed": True, "geometry": block(W, X, Y + 1200, 20, 20)})
        ring = await ask(block(W, X + 170, Y + 1200, 20, 20))
        assert ring["areas"][0]["ring"] == 2 and ring["nocs"][0]["code"] == "NMA" and ring["areas"][0]["effect"] == "NOC"
        # land in two zones takes the stricter answer
        plan = (await rows(TplPlanFeature, TplPlanFeature.layer == "SURVEY"))[0].plan_id
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            for key, kind, x in (("t-green", "GREEN", 0), ("t-home", "RESIDENTIAL", 50)):
                shape = block(W, X + 1000 + x, Y, 50, 100)
                b = geo.bbox(shape)
                db.add(TplPlanFeature(tenant_id="GWMC", plan_id=plan, layer="LANDUSE", feature_key=key, name=key, kind=kind, geometry=shape, is_approximate=False, valid_from=today(), min_lng=b[0], min_lat=b[1], max_lng=b[2], max_lat=b[3]))
            await db.commit()
        two = await ask(block(W, X + 1030, Y + 20, 40, 20), use="HOUSE")
        assert {z["code"] for z in two["zones"]} == {"R", "G"} and next(u for u in two["uses"] if u["code"] == "HOUSE")["answer"] == "NO"
        assert any(c["code"] == "ZONES" for c in two["conditions"]) and two["verdict"] == "DOUBT"
        nowhere = await ask(block(W, X + 1400, Y + 800, 20, 20))
        assert nowhere["verdict"] == "UNKNOWN"
        # low-lying land that floods badly
        await api.post("/areas", PLANNER, {"kind": "FLOOD", "name": "Low land", "geometry": block(W, X + 1000, Y, 200, 200)}, 400)
        await api.post("/areas", PLANNER, {"kind": "FLOOD", "name": "Low land", "grade": "MEDIUM", "geometry": block(W, X + 1050, Y, 60, 60)})
        assert any(a["kind"] == "FLOOD" and a["noc"] for a in (await ask(block(W, X + 1060, Y + 10, 20, 20)))["areas"])
        # a file from another department, with one shape that has no name
        file = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "Line one", "voltage_kv": 33}, "geometry": {"type": "LineString", "coordinates": [off(W, X, Y + 600), off(W, X + 300, Y + 600)]}},
                                                          {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": off(W, X, Y)}}]}
        out = await api.post("/areas/file", PLANNER, {"kind": "POWER", "features": file, "reason": "File from the power company"})
        assert (out["added"], out["problemCount"]) == (1, 1)
        again = await api.post("/areas/file", PLANNER, {"kind": "POWER", "features": file, "reason": "The same file once more"})
        assert (again["added"], again["changed"]) == (0, 1)
        listed = await api.get("/areas", PLANNER, search="Line one", limit=5)
        assert listed["total"] == 1 and listed["items"][0]["limitM"] == 2
        assert (await api.get("/area-map", CITIZEN, bbox=",".join(str(v) for v in geo.grow_bbox(box, 300))))["features"]
    run(steps)


def test_certificate_from_fee_to_signature(run):
    async def steps(api):
        form = await api.get("/case-kinds/CERTIFICATE/form", CITIZEN)
        assert {f["key"] for f in form["fields"]} >= {"number", "plot", "person", "mobile", "purpose"}
        await api.open("CERTIFICATE", expect=400, purpose="BUILD")                                   # no plot
        await api.open("CERTIFICATE", expect=400, number="GWMC-P-00000004")                          # no purpose
        await api.open("CERTIFICATE", expect=400, number="GWMC-P-00000004", purpose="BUILD", mobile="12")
        opened = await api.open("CERTIFICATE", number="GWMC-P-00000004", purpose="BUILD")
        no = opened["caseNo"]
        assert d(opened["due"]) == 500 and (await api.case(no, CITIZEN))["state"] == "PAY"
        await api.act(no, "ISSUE", expect=400)                                                        # not before it is paid
        # nobody else's
        page = await api.case(no, CITIZEN)
        assert page["money"]["due"] == 500 and page["map"]["plot"] and page["answer"]["zone"] and all("actor" not in h for h in page["history"])
        assert (await api.get("/counter", CASHIER, search=no))["total"] == 1
        await api.pay(no, 400, expect=400)                                                            # in full only
        paid = await api.pay_online(no)
        assert (await api.case(no, CITIZEN))["state"] == "OFFICE" and paid["receiptNo"]
        await api.act(no, "ISSUE", CITIZEN, expect=403)
        await api.act(no, "SEND_BACK", what="Attach the sale deed", days=5)
        assert (await api.case(no, CITIZEN))["ask"] == "Attach the sale deed"
        await api.act(no, "REPLY", CITIZEN, answer="Attached here", papers=[await api.photo(CITIZEN)])
        await api.act(no, "ISSUE", remark="For the bank only")
        paper = await api.get(f"/cases/{no}/paper", CITIZEN)
        assert paper["documentNo"].startswith("LUC-") and len(paper["code"]) == 12 and any(r["label"] == "Zone" for r in paper["rows"]) and "For the bank only" in paper["notes"]
        from app.core.tpl_calc import months_after
        assert months_after(datetime.date(2026, 8, 31), 6) == datetime.date(2027, 2, 28) and (await rows(TplCase, TplCase.case_no == no))[0].valid_until == months_after(today(), 6), "whole months, not to the first of one"
        await api.act(no, "ISSUE", expect=400)
        done = await api.get("/cases", CITIZEN, view="done", kinds="CERTIFICATE")
        assert done["total"] == 1 and done["counts"]["open"] == 0
        # at the office, for somebody with no sign-in; the office may then answer for them
        desk = (await api.open("CERTIFICATE", PLANNER, number="GWMC-P-00000003", purpose="LOAN"))["caseNo"]
        await api.call("GET", f"/cases/{desk}", CITIZEN, expect=404)
        assert (await api.pay(desk))["receiptNo"]
        refused = await api.act(desk, "REFUSE", reason="The papers do not match the plot")
        assert refused["state"] == "REFUSED"
        assert (await api.call("GET", "/cases", INSPECTOR))["total"] >= 2
    run(steps)


def test_waiting_applications_follow_a_change(run):
    """A lake's limit, then a building rule, changes while an application waits: it is asked again, listed and never refused by itself."""
    async def steps(api):
        no = (await api.open("CERTIFICATE", number="GWMC-P-00000017", purpose="BUILD"))["caseNo"]
        await api.pay_online(no)
        first = (await api.case(no))["answer"]
        east, north = 148, 200  # where the plot is, from the middle of ward 48
        out = await api.post("/areas", PLANNER, {"kind": "LAKE", "name": "Forgotten Tank", "sizeHa": 14, "geometry": block(48, east + 30, north - 40, 80, 80)})
        assert out["rechecked"] >= 1
        page = await api.case(no)
        assert not first["areas"] and page["state"] == "OFFICE" and any("Forgotten Tank" in a["text"] for a in page["answer"]["areas"])
        mine = await api.get("/rechecks", PLANNER, search=no)
        assert mine["total"] == 1 and "Forgotten Tank" in mine["items"][0]["change"]
        await api.post(f"/rechecks/{mine['items'][0]['id']}/seen", PLANNER)
        assert (await api.get("/rechecks", PLANNER, search=no))["total"] == 0

        now = await api.get("/rules/now", PLANNER)
        rules = copy.deepcopy(now)
        lake = next(k for k in rules["protected"] if k["code"] == "LAKE")
        lake["limits"][-1]["m"] = 5
        body = {"rules": rules, "reason": "New irrigation order", "effectiveFrom": today().isoformat()}
        diff = await api.post("/rules/compare", PLANNER, body)
        assert len(diff["changes"]) == 1 and "30 m" in diff["changes"][0]["was"]
        await api.post("/rules", COMMISSIONER, body, 403)
        await api.post("/rules", PLANNER, {**body, "rules": now}, 400)                                # nothing changed
        await api.post("/rules", PLANNER, body)
        await api.post("/rules", PLANNER, body, 409)                                                  # one at a time
        n = (await api.get("/rules/now", PLANNER))["waiting"]
        await api.post(f"/rules/{n}/decide", PLANNER, {"approve": True}, 403)
        await api.post(f"/rules/{n}/decide", COMMISSIONER, {"approve": True, "note": "Agreed"})
        assert (await api.get("/rules/now", PLANNER))["version"] == n
        page = await api.case(no)
        assert not any("Forgotten Tank" in a["text"] for a in page["answer"]["areas"]), "the limit is 5 m now, and the plot is further"
        assert "no longer limits" in (await api.get("/rechecks", PLANNER, search=no))["items"][0]["change"]
        before = await api.post("/check", PLANNER, {"number": "GWMC-P-00000017"})
        assert before["rulesVersion"] == n
        listed = await api.get("/rules", PLANNER)
        assert listed["total"] == 2 and listed["items"][0]["state"] == "IN_FORCE"
    run(steps)
