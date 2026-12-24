"""Hoardings, event banners, telecom towers and cables, street names and door numbers, each to its end (SRS TPL-FR-017, 018, 020)."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, books_agree, change, d, nightly, now, on, rows, today
from app.api.v1.tpl.streets import next_numbers, place_on
from app.core.tpl_calc import months_after
from app.db.gis_models import GisFeature
from app.db.ptx_models import PtxProperty
from app.db.session import AsyncSessionLocal
from app.db.tpl_models import TplCase, TplMessage, TplPlanFeature, TplVisit
from app.db.tpl_seed import off
from app.db.uch_place_models import UchBooking, UchSpace

DAY = datetime.timedelta(days=1)
W, X, Y = 22, 1900, 1100


def point(x, y):
    return {"type": "Point", "coordinates": off(W, x, y)}


async def removal(no):
    return (await rows(TplVisit, TplVisit.ref_no == no, TplVisit.purpose == "REMOVAL", TplVisit.state == "PLANNED"))[0].visit_no


def test_hoardings_and_banners(run):
    async def steps(api):
        lng, lat = off(W, X, Y)
        site = {"name": "Balasamudram circle, north side", "kind": "HOARDING", "zone": "A", "latitude": lat, "longitude": lng, "maxSqm": 18}
        await api.post("/sites", CITIZEN, site, 403)
        made = await api.post("/sites", PLANNER, site)
        lng2, lat2 = off(W, X + 30, Y)
        assert "50 m" in (await api.post("/sites", PLANNER, {**site, "name": "Too near", "longitude": lng2, "latitude": lat2}, 400))["detail"]
        assert "not allowed" in (await api.post("/sites", PLANNER, {**site, "name": "By the temple", "longitude": 79.5762, "latitude": 18.0034}, 400))["detail"]
        assert (await api.get("/sites", CITIZEN, state="FREE"))["items"][0]["siteNo"] == made["siteNo"]

        year = (today() + 400 * DAY).isoformat()
        ask = {"where": "SITE", "siteNo": made["siteNo"], "widthM": 4, "heightM": 3, "faces": "1", "firm": "Kakatiya Ads", "safeUntil": year, "insuredUntil": year}
        shown = await api.post("/case-kinds/HOARDING/preview", CITIZEN, {"values": ask})
        assert shown["rows"][-1]["value"] == "₹21,992", shown                     # 12 sq m at 1,200, 18% GST and 5,000 deposit
        assert "up to" in (await api.post("/case-kinds/HOARDING/preview", CITIZEN, {"values": {**ask, "widthM": 9}}))["problem"]
        papers = {"safety": [await api.photo(CITIZEN)], "insurance": [await api.photo(CITIZEN)]}
        no = (await api.open("HOARDING", **ask, **papers))["caseNo"]
        await api.open("HOARDING", expect=(400, 409), **ask, **papers)              # the site is asked for
        # a private place too near a standing site cannot be approved
        near = (await api.open("HOARDING", PLANNER, where="OWN", adKind="SIGN", plot=point(X + 20, Y), widthM=2, heightM=1, faces="1", safeUntil=year, insuredUntil=year, safety=[await api.photo(PLANNER)],
                               insurance=[await api.photo(PLANNER)], consent=[await api.photo(PLANNER)]))["caseNo"]
        await api.act(near, "APPROVE", expect=400, zone="B")
        await api.act(near, "REFUSE", reason="It stands too near a city site.")
        assert await api.due(near) == 0

        await api.act(no, "APPROVE", CITIZEN, (403, 400), zone="A")
        await api.act(no, "APPROVE", zone="A")
        assert await api.due(no) == 21992
        cheque = await api.pay(no, mode="CHEQUE", reference="700101", bank="SBI", instrumentDate=today().isoformat())
        page = await api.case(no, CITIZEN)
        first = page["documentNo"]
        assert page["state"] == "LIVE" and first.startswith("TAP") and d(page["money"]["deposit"]) == 5000
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        page = await api.case(no)
        assert page["state"] == "CHARGES" and page["documentNo"] is None and d(page["money"]["deposit"]) == 0
        await api.pay_online(no)
        page = await api.case(no)
        assert page["state"] == "LIVE" and page["documentNo"] != first and d(page["money"]["deposit"]) == 5000 and await api.due(no) == 0

        # its last weeks: one reminder, and a renewal from the last day
        await api.act(no, "RENEW", CITIZEN, (400, 403, 404, 409), safeUntil=year, insuredUntil=year, **papers)
        last = today() + 10 * DAY
        await change(TplCase, TplCase.case_no == no, valid_until=last)
        for _ in range(2):
            await nightly()
        assert len(await rows(TplMessage, TplMessage.ref_no == no, TplMessage.template == "AD_REMIND")) == 1
        await api.act(no, "RENEW", CITIZEN, 400, safeUntil=today().isoformat(), insuredUntil=year, **papers)
        await api.act(no, "RENEW", CITIZEN, safeUntil=year, insuredUntil=year, **papers)
        assert await api.due(no) == 16992                                           # no second deposit
        await api.pay_online(no)
        assert (await rows(TplCase, TplCase.case_no == no))[0].valid_until == months_after(last, 12)

        # it runs out: on the inspector's list, taken down by the city, the cost paid, the deposit returned
        await change(TplCase, TplCase.case_no == no, valid_until=today() - DAY)
        await nightly()
        assert (await api.case(no))["state"] == "EXPIRED"
        spot = off(W, X, Y)
        await api.post(f"/visits/{await removal(no)}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, spot), "note": "It was still standing.", "gone": "CITY"}})
        assert (await api.case(no))["state"] == "COST" and await api.due(no) == 5000
        await api.pay_online(no)
        page = await api.case(no)
        assert page["state"] == "REMOVED" and d(page["money"]["deposit"]) == 0
        assert (await api.get("/sites", CITIZEN, state="FREE"))["items"][0]["siteNo"] == made["siteNo"], "the site is free again"

        # banners belong to a paid booking of User Charges
        space = (await rows(UchSpace))[0]
        async with AsyncSessionLocal() as db:
            for ref, state in (("T-BOOK-1", "BOOKED"), ("T-BOOK-2", "ASKED")):
                db.add(UchBooking(tenant_id="GWMC", booking_no=ref, space_id=space.id, ward_id=space.ward_id, purpose="WEDDING", title="Kakatiya Festival", organiser="K. Venkateshwarlu", mobile="9000000101", username=CITIZEN, guests=200,
                                  starts_at=now().replace(tzinfo=None) + 3 * DAY, ends_at=now().replace(tzinfo=None) + 3 * DAY + datetime.timedelta(hours=1), charge=0, conditions=[], state=state, decide_by=today(), created_by=CITIZEN))
            await db.commit()
        ask = {"bookingNo": "T-BOOK-1", "count": 5, "widthM": 2, "heightM": 1, "says": "Welcome to the festival", "places": "On the ground's own fence"}
        assert "not confirmed" in (await api.post("/case-kinds/BANNER/preview", CITIZEN, {"values": {**ask, "bookingNo": "T-BOOK-2"}}))["problem"]
        flag = (await api.open("BANNER", **ask))["caseNo"]
        await api.open("BANNER", expect=409, **ask)
        assert await api.due(flag) == 0, "nothing is taken before the office agrees"
        await api.act(flag, "APPROVE")
        days = ((now() + 3 * DAY + datetime.timedelta(hours=1)).date() - today()).days + 1
        assert await api.due(flag) == d(10 * 10 * days) * d("1.18")
        await api.pay_online(flag)
        page = await api.case(flag)
        assert page["state"] == "LIVE" and page["documentNo"].startswith("TBP")
        await change(TplCase, TplCase.case_no == flag, valid_until=today() - DAY)
        await nightly()
        await api.post(f"/visits/{await removal(flag)}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, (space.longitude, space.latitude) if space.latitude else spot), "note": "The fence is clear.", "gone": "OWNER"}})
        assert (await api.case(flag))["state"] == "REMOVED"
        await books_agree(api)
    run(steps)


def test_towers_and_cables(run):
    async def steps(api):
        from app.db.ptx_parcel_models import PtxSegment
        home = next(p for p in await rows(PtxProperty, PtxProperty.status == "ACTIVE", PtxProperty.property_type != "VACANT_LAND") if p.latitude)
        ask = {"what": "ROOF", "number": home.upin, "heightM": 12, "areaSqm": 20, "floorNo": 2, "firm": "Deccan Telecom", "licenceNo": "IP-1/221"}
        shown = await api.post("/case-kinds/TOWER/preview", CITIZEN, {"values": ask})
        assert not shown.get("problem") and shown["rows"], shown
        no = (await api.open("TOWER", **ask, structure=[await api.photo(CITIZEN)], consent=[await api.photo(CITIZEN)]))["caseNo"]
        await api.pay_online(no)
        await api.act(no, "APPROVE")
        page = await api.case(no)
        sent = (await api.get("/handoffs", PLANNER, search=no))["items"][0]
        assert page["state"] == "DONE" and page["documentNo"].startswith("TPT") and sent["state"] == "DONE", sent
        part = (await rows(PtxSegment, PtxSegment.property_id == home.id, PtxSegment.kind == "ROOFTOP"))
        assert len(part) == 1 and abs(float(part[0].area_sqft) - 215.3) < 0.2

        line = {"type": "LineString", "coordinates": [off(W, X, Y), off(W, X + 100, Y)]}
        ask = {"what": "CABLE", "line": line, "surface": "BT", "firm": "Deccan Telecom", "licenceNo": "IP-1/221"}
        form = await api.get("/case-kinds/TOWER/form", CITIZEN)
        surfaces = next(f for f in form["fields"] if f["key"] == "surface")["options"]
        ask["surface"] = surfaces[0]["value"] if "value" in surfaces[0] else surfaces[0]["code"]
        cable = (await api.open("TOWER", **ask))["caseNo"]
        await api.pay_online(cable)
        await api.act(cable, "APPROVE")
        owed = await api.due(cable)
        page = await api.case(cable)
        assert page["state"] == "CHARGES" and owed > 0 and any("crosses" in c["what"] for c in page["checks"]) is False
        cheque = await api.pay(cable, mode="CHEQUE", reference="700102", bank="SBI", instrumentDate=today().isoformat())
        assert (await api.case(cable))["state"] == "DONE"
        await api.post(f"/receipts/{cheque['receiptNo']}/returned", CASHIER, {"reason": "Not enough money"})
        page = await api.case(cable)
        assert page["state"] == "CHARGES" and page["documentNo"] is None
        await api.pay_online(cable)
        assert (await api.case(cable))["state"] == "DONE"
        await books_agree(api)
    run(steps)


def test_street_names_and_doors(run):
    # a new door between two numbered ones takes the one before it with /1; nobody's number changes
    rule = {"start": 1, "sides": "ODD_LEFT"}
    first = next_numbers(rule, [], [(10, "LEFT", "a"), (30, "LEFT", "b"), (20, "RIGHT", "c")])
    assert dict(first) == {"a": "1", "b": "3", "c": "2"}
    assert dict(next_numbers(rule, [(10, "LEFT", "1"), (30, "LEFT", "3")], [(20, "LEFT", "x"), (21, "LEFT", "y"), (40, "LEFT", "z")])) == {"x": "1/1", "y": "1/2", "z": "5"}

    async def steps(api):
        props = [p for p in await rows(PtxProperty, PtxProperty.status == "ACTIVE", PtxProperty.location_pending.is_(False)) if p.latitude]
        roads = await rows(TplPlanFeature, TplPlanFeature.layer == "ROAD", TplPlanFeature.valid_to.is_(None))
        near = lambda r: [p for p in props if place_on(r.geometry, p.longitude, p.latitude)[1] <= 40]  # noqa: E731
        road = max(roads, key=lambda r: len(near(r)))
        assert near(road)
        ask = {"name": "Kaloji Narayana Rao Street", "nameTe": "కాళోజీ నారాయణరావు వీధి", "reason": "Named after the poet, at the ward's request.", "roadKey": road.feature_key, "geometry": road.geometry}
        await api.post("/streets", CITIZEN, ask, 403)
        no = (await api.post("/streets", PLANNER, ask))["streetNo"]
        await api.post("/streets", PLANNER, ask, 409)
        await api.post(f"/streets/{no}/number", PLANNER, {}, 400)                    # not named yet
        say = {"approve": True, "resolutionNo": "CR 60/2026", "resolutionOn": today().isoformat()}
        await api.post(f"/streets/{no}/decide", PLANNER, say, 403)
        await api.post(f"/streets/{no}/decide", COMMISSIONER, {**say, "resolutionOn": (today() + DAY).isoformat()}, 400)
        await api.post(f"/streets/{no}/decide", COMMISSIONER, say)
        await api.post(f"/streets/{no}/decide", COMMISSIONER, say, 400)
        assert any(g.name == ask["name"] for g in await rows(GisFeature, GisFeature.layer == "ROAD", GisFeature.feature_key == road.feature_key)), "the City Map shows the new name"
        page = await api.get(f"/streets/{no}", PLANNER)
        assert page["state"] == "NAMED" and page["toNumber"] and page["oldName"] == road.name
        want = {x["upin"]: (x["doorNo"], x["oldDoorNo"]) for x in page["toNumber"]}
        await api.post(f"/streets/{no}/number", PLANNER)
        await api.post(f"/streets/{no}/number", PLANNER, {}, 400)
        for upin, (new, old) in want.items():
            assert (await rows(PtxProperty, PtxProperty.upin == upin))[0].door_no == new
            hits = (await api.get("/doors", PLANNER, search=old or new))["items"]
            assert any(h["upin"] == upin and h["doorNo"] == new for h in hits)
        log = (await api.get("/activity", COMMISSIONER, limit=100))["items"]
        assert log and not any("_" in x["said"] if "said" in x else False for x in log)
    run(steps)
