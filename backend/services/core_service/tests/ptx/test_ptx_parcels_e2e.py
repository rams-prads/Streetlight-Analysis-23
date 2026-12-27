"""
Permanent parcel and unit numbers, builder projects, splitting and joining plots on the map, part-uses of a floor or roof, trade licences on
homes, the road in front of a plot, guest accommodation and occupancy certificates (SRS PTX-FR-001, 002, 009, 011, 018, 034, 035, 036).
"""
import asyncio
import datetime

import httpx
from sqlalchemy import select

# sets the throwaway database before the app is imported
from test_ptx_e2e import ADMIN, CITIZEN, INSPECTOR, OFFICER, Api, advance, app, finalise_after_window, find, key, upin_of  # noqa: E402
from app.core import geo
from app.core.ptx_calc import explain_change
from app.db.gis_models import GisFeature
from app.db.ptx_models import PtxProperty
from app.db.session import AsyncSessionLocal
from app.db.trl_models import TrlEstablishment

CASHIER = ("ptx.cashier@gwmc.gov.in", OFFICER[1])


def test_plots_are_cut_and_joined_exactly():
    plot = geo.rectangle(79.6, 17.98, 20, 10)
    west, east = geo.split_polygon(plot, (79.6, 17.97), (79.6, 17.99))
    assert abs(geo.area_m2(west) - 100) < 1 and abs(geo.area_m2(east) - 100) < 1
    assert geo.split_polygon(plot, (79.7, 17.97), (79.7, 17.99)) == []                 # the line misses the plot
    whole, touching = geo.join_polygons([west, east])
    assert touching and abs(geo.area_m2(whole) - geo.area_m2(plot)) < 0.5
    assert geo.join_polygons([plot, geo.rectangle(79.61, 17.98, 20, 10)])[1] is False


def test_changes_are_explained_in_words():
    before = {"rateTableId": "a", "lines": [{"kind": "FLOOR", "floorNo": 0, "usageCode": "R", "usage": "Residential", "builtupSqft": 1000, "tax": 900}]}
    after = {"rateTableId": "b", "orderReference": "GO 5", "locationText": "corner plot x 1.1", "lines": [
        {"kind": "FLOOR", "floorNo": 0, "usageCode": "R", "usage": "Residential", "builtupSqft": 800, "tax": 720},
        {"kind": "FLOOR", "floorNo": 0, "usageCode": "C", "usage": "Commercial", "builtupSqft": 200, "tax": 600}]}
    said = explain_change(before, after)
    assert said == ["Ground floor, Commercial: 200 sq ft added, Rs 600.00 a year.", "Ground floor, Residential: 1000 is now 800 sq ft.",
                    "The city's rates changed (order GO 5).", "Road and location: corner plot x 1.1."], said
    assert explain_change(None, after) == [] and explain_change(after, after) == []


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120) as client:
            api = Api(client)
            for who in (ADMIN, OFFICER, INSPECTOR, CASHIER, CITIZEN):
                await api.login(who)
            today = datetime.date.today()
            day = today.isoformat()

            # ---- every property has a parcel, building and unit number; an ULPIN replaces the provisional one (PTX-FR-001) ----
            await api.post("/parcels/backfill", {}, OFFICER)
            assert (await api.post("/parcels/backfill", {}, OFFICER))["numbered"] == 0                       # safe to run again
            swathi = await upin_of(api, "OLD-22-1004")
            ids = (await api.get(f"/properties/{swathi}", OFFICER))["identity"]
            assert ids["provisional"] and ids["unitCode"] == f"{ids['parcelNo']}-B01-U0001", ids
            vacant = await upin_of(api, "OLD-56-1017")
            land = (await api.get(f"/properties/{vacant}", OFFICER))["identity"]
            assert land["unitCode"] == land["parcelNo"]                                                       # land without a building
            await api.post(f"/parcels/{ids['parcelNo']}/ulpin", {"ulpin": "123", "source": "Survey"}, OFFICER, expect=422)
            got = await api.post(f"/parcels/{ids['parcelNo']}/ulpin", {"ulpin": "ab12cd34ef56gh", "source": "Survey Department list 7"}, OFFICER)
            assert got["parcelNo"] == "AB12CD34EF56GH" and got["units"][0]["unitCode"] == "AB12CD34EF56GH-B01-U0001"
            await api.post("/parcels/AB12CD34EF56GH/ulpin", {"ulpin": "ZZ12CD34EF56GH", "source": "Again"}, OFFICER, expect=400)
            await api.post(f"/parcels/{land['parcelNo']}/ulpin", {"ulpin": "AB12CD34EF56GH", "source": "Same number"}, OFFICER, expect=409)
            for text in (ids["unitCode"], "AB12CD34EF56GH"):                                                   # the old number still finds it
                assert [r["upin"] for r in (await api.get("/properties", OFFICER, search=text))["items"]] == [swathi], (text, ids, (await api.get("/properties", OFFICER, search=text))["items"])
            assert (await api.get("/parcels", OFFICER, search=swathi))["total"] == 1
            await api.post(f"/properties/{swathi}/state-number", {"number": "12AB", "reason": "From the state list"}, OFFICER, expect=400)
            await api.post(f"/properties/{swathi}/state-number", {"number": "1022004567", "reason": "From the state list"}, OFFICER)
            await api.post(f"/properties/{vacant}/state-number", {"number": "1022004567", "reason": "From the state list"}, OFFICER, expect=409)
            again = await api.post(f"/properties/{swathi}/state-number", {"number": "1022004568", "reason": "The state corrected it"}, OFFICER)
            assert again["stateNumber"] == "1022004568" and {"kind": "STATE", "number": "1022004567", "note": "The state corrected it"} in again["earlierNumbers"]

            # ---- a shop in a home and a tower on its roof: own rows, own lines on the bill, area given back (PTX-FR-034) ----
            home = await upin_of(api, "OLD-48-1012")
            start = await api.get(f"/properties/{home}", OFFICER)
            tax0 = start["assessment"]["annualTax"]
            shop = {"upin": home, "kind": "PART", "floorNo": 0, "areaSqft": 200, "usageCode": "COMMERCIAL", "occupant": "Kavya Tailors", "startOn": day}
            await api.post("/segments", {**shop, "areaSqft": 5000}, OFFICER, expect=400)
            await api.post("/segments", {**shop, "usageCode": "RESIDENTIAL"}, OFFICER, expect=400)              # that is what the floor already is
            await api.post("/segments", shop, CASHIER, expect=403)
            one = await api.post("/segments", shop, OFFICER)
            tower = await api.post("/segments", {"upin": home, "kind": "ROOFTOP", "floorNo": 1, "areaSqft": 100, "rooftopType": "MOBILE_TOWER", "occupant": "Tower Co", "startOn": day}, OFFICER)
            now = await api.get(f"/properties/{home}", OFFICER)
            assert now["assessment"]["annualTax"] > tax0 and one["annualTax"] > 0 and tower["annualTax"] > 0
            assert sorted((f["portion"], f["builtupSqft"], f.get("occupant")) for f in now["floors"]) == [
                ("FULL", 1100.0, None), ("PART", 200.0, "Kavya Tailors"), ("ROOFTOP", 100.0, "Tower Co")], now["floors"]
            line = find(now["assessment"]["calculation"]["lines"], segmentNo=one["segmentNo"])
            assert line["occupant"] == "Kavya Tailors" and line["usageCode"] == "COMMERCIAL"
            demands = await api.get(f"/properties/{home}/demands", OFFICER)
            bill = await api.get(f"/demands/{demands[0]['demandNo']}", OFFICER)
            assert {p["occupant"] for p in bill["parts"]} == {"Kavya Tailors", "Tower Co"}, bill["parts"]
            second = await api.post("/segments", {**shop, "areaSqft": 150, "occupant": "Sai Mobiles"}, OFFICER)   # a second shop on the floor
            assert (await api.get("/segments", OFFICER, search="Sai Mobiles"))["items"][0]["annualTax"] == second["annualTax"]
            for s, why in ((second, "Shop closed"), (one, "The tailor moved out"), (tower, "The tower was taken down")):
                await api.post(f"/segments/{s['segmentNo']}/end", {"reason": why}, OFFICER)
            await api.post(f"/segments/{one['segmentNo']}/end", {"reason": "Again please"}, OFFICER, expect=400)
            back = await api.get(f"/properties/{home}", OFFICER)
            assert back["assessment"]["annualTax"] == tax0 and [f["builtupSqft"] for f in back["floors"]] == [1300.0], back["floors"]

            # ---- a trade licence on a home is listed until it is a part-use; the part ends with the licence (PTX-FR-011) ----
            async with AsyncSessionLocal() as db:
                est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.status == "IN_FORCE", TrlEstablishment.ptx_property_id.is_(None)).limit(1))
                if est is None:
                    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.status == "IN_FORCE").limit(1))
                est.ptx_property_id = (await db.scalar(select(PtxProperty).where(PtxProperty.upin == home))).id
                licence, est_id = est.licence_no, est.id
                await db.commit()
            listed = await api.get("/licence-checks", OFFICER, search=licence)
            assert [(x["licenceNo"], x["upin"]) for x in listed["items"]] == [(licence, home)]
            await api.post("/segments", {**shop, "licenceNo": licence, "upin": swathi}, OFFICER, expect=400)     # a licence of another property
            part = await api.post("/segments", {**shop, "licenceNo": licence, "occupant": "Licensed trade"}, OFFICER)
            assert (await api.get("/licence-checks", OFFICER, search=licence))["total"] == 0
            async with AsyncSessionLocal() as db:
                (await db.get(TrlEstablishment, est_id)).status = "CLOSED"
                await db.commit()
            job = await api.post("/jobs/daily", {}, OFFICER)
            assert job["partUses"]["ended"] == 1, job
            ended = (await api.get("/segments", OFFICER, search=part["segmentNo"]))["items"][0]
            assert ended["status"] == "ENDED" and "no longer in force" in ended["endReason"]
            assert (await api.get(f"/properties/{home}", OFFICER))["assessment"]["annualTax"] == tax0

            # ---- guest rooms: listed online, declared by the owner, accepted, taxed as such (PTX-FR-036) ----
            place = await api.get(f"/properties/{home}", OFFICER)
            offers = {"listings": [{"platform": "StayEasy", "listingRef": "R-1", "title": "Kavya guest rooms", "rooms": 2, "latitude": place["latitude"], "longitude": place["longitude"]},
                                   {"platform": "StayEasy", "listingRef": "R-2", "title": "Somewhere else", "latitude": 10.0, "longitude": 70.0}]}
            assert (await api.post("/accommodation/listings", offers, OFFICER)) == {"added": 2, "matched": 1, "alreadyKnown": 0}
            assert (await api.post("/accommodation/listings", offers, OFFICER))["alreadyKnown"] == 2
            checks = await api.get("/accommodation/checks", OFFICER, limit=100)
            mine = find(checks["items"], title="Kavya guest rooms")
            assert mine["upin"] == home and "not declared" in mine["text"]
            say = {"upin": home, "mobile": "9100000402", "kind": "HOMESTAY", "rooms": 2, "beds": 4, "floorNo": 0, "areaSqft": 300, "startedOn": day}
            await api.post("/accommodation", {**say, "mobile": "9000000000"}, CITIZEN, expect=404)
            await api.post("/accommodation", {**say, "areaSqft": 9000}, CITIZEN, expect=400)
            told = await api.post("/accommodation", say, CITIZEN)
            await api.post("/accommodation", say, CITIZEN, expect=409)
            await api.post(f"/accommodation/{told['declarationNo']}/decide", {"accept": True, "note": "Seen on site"}, CITIZEN, expect=403)
            taken = await api.post(f"/accommodation/{told['declarationNo']}/decide", {"accept": True, "note": "Seen on site"}, OFFICER)
            assert taken["status"] == "ACCEPTED"
            guest = await api.get(f"/properties/{home}", OFFICER)
            assert guest["assessment"]["annualTax"] > tax0 and any(f["declaredAccommodation"] and f["builtupSqft"] == 300 for f in guest["floors"])
            checks = (await api.get("/accommodation/checks", OFFICER, limit=100))["items"]
            assert not [c for c in checks if c["title"] == "Kavya guest rooms"] and find(checks, title=told["declarationNo"])["kind"] == "NO_LICENCE"
            other = find(checks, title="Somewhere else")
            await api.post(f"/accommodation/listings/{other['listingId']}/clear", {"note": "Outside the city"}, OFFICER)
            seg = (await api.get("/segments", OFFICER, search=home, kind="ACCOMMODATION", status="ACTIVE"))["items"][0]
            await api.post(f"/segments/{seg['segmentNo']}/end", {"reason": "The owner stopped taking guests"}, OFFICER)
            assert (await api.get(f"/accommodation", OFFICER, search=told["declarationNo"]))["items"][0]["status"] == "ENDED"

            # ---- the road in front, read from the map; a widened road is listed, then revised (PTX-FR-035) ----
            read = await api.post("/roads/derive", {"wardIds": []}, OFFICER)
            assert read["checked"] > 10
            facts = await api.get("/roads", OFFICER, limit=100)
            assert facts["total"] > 0
            shape = geo.rectangle(place["longitude"], place["latitude"], 15, 20)
            south = shape["coordinates"][0][0][1]
            async with AsyncSessionLocal() as db:                                        # a surveyed road along the south side of the plot
                y, x = south - 4 / geo.M_PER_DEG_LAT, place["longitude"]
                line_at = {"type": "LineString", "coordinates": [[x - 0.001, y], [x + 0.001, y]]}
                db.add(GisFeature(tenant_id="GWMC", layer="ROAD", feature_key="surveyed-road", geometry=line_at, min_lng=x - 0.001, min_lat=y, max_lng=x + 0.001, max_lat=y,
                                  source="TEST", is_approximate=False, updated_by="test", name="Surveyed Road", width_ft=22))
                await db.commit()
            await api.post("/roads/derive", {"wardIds": []}, OFFICER)
            road = (await api.get(f"/properties/{home}", OFFICER))["road"]
            seen = road["proposed"] or road["inUse"]
            assert seen["roadName"] == "Surveyed Road" and seen["widthFt"] == 22 and seen["roadClass"] == "STREET" and seen["frontageFt"] and not seen["approximate"], road
            if road["proposed"]:
                await api.post("/roads/revise", {"upins": [home], "reason": "First reading of the surveyed road"}, OFFICER)
            async with AsyncSessionLocal() as db:
                (await db.scalar(select(GisFeature).where(GisFeature.feature_key == "surveyed-road"))).width_ft = 60
                await db.commit()
            await api.post("/roads/derive", {"wardIds": []}, OFFICER)
            wide = find((await api.get("/roads", OFFICER, different="true", search=home))["items"], upin=home)
            assert wide["roadClass"] == "MAIN_ROAD" and wide["usedWidthFt"] == 22 and wide["registerClass"] == "STREET", wide
            was = (await api.get(f"/properties/{home}", OFFICER))["assessment"]["annualTax"]
            await api.post("/roads/revise", {"upins": [home], "reason": "Road widened under the city plan"}, INSPECTOR, expect=403)
            revised = await api.post("/roads/revise", {"upins": [home], "reason": "Road widened under the city plan"}, OFFICER)
            assert revised["revised"] == 1 and revised["results"][0]["was"] == was and revised["results"][0]["now"] != was, revised
            assert (await api.get("/roads", OFFICER, different="true", search=home))["total"] == 0
            put = await api.post(f"/roads/{home}/override", {"widthFt": 24, "isCorner": True, "reason": "Measured with a tape on site"}, OFFICER)
            assert put["source"] == "OFFICER" and put["state"] == "PROPOSED" and put["roadClass"] == "STREET"
            await api.post("/roads/derive", {"wardIds": []}, OFFICER)                                                # the map never replaces what an officer measured
            assert (await api.get(f"/properties/{home}", OFFICER))["road"]["proposed"]["source"] == "OFFICER"

            # ---- a plot cut on the map, then the parts joined again (PTX-FR-018) ----
            plot = await api.get(f"/properties/{vacant}", OFFICER)
            lng, lat = plot["longitude"], plot["latitude"]
            await api.post("/parcels/split-preview", {"upin": vacant, "lines": [{"start": [70.0, 10.0], "end": [70.1, 10.0]}]}, OFFICER, expect=400)
            whole = await api.post("/parcels/split-preview", {"upin": vacant, "lines": []}, OFFICER)                                      # the plot before any cut
            assert len(whole["parts"]) == 1 and whole["parts"][0]["areaSqyd"] == plot["siteAreaSqyd"], whole
            cut = await api.post("/parcels/split-preview", {"upin": vacant, "lines": [{"start": [lng, lat - 0.0003], "end": [lng, lat + 0.0003]}]}, OFFICER)
            assert len(cut["parts"]) == 2 and abs(sum(p["areaSqyd"] for p in cut["parts"]) - plot["siteAreaSqyd"]) < 0.001, cut
            q = await api.get(f"/properties/{vacant}/payable", CASHIER)
            await api.post("/payments", {"upin": vacant, "amount": q["payToClearAll"], "paymentMode": "CASH", "idempotencyKey": key()}, CASHIER)
            case = await api.post("/cases", {"appType": "SUBDIVISION", "upin": vacant, "consent": True, "documents": ["partition-deed"], "parts": [
                {"property": {"doorNo": f"Plot 77/{n}", "siteAreaSqyd": p["areaSqyd"], "propertyType": "VACANT_LAND", "outline": p["outline"]}} for n, p in enumerate(cut["parts"], 1)]}, OFFICER)
            for remark in ("Deed verified", "Both parts measured", "Approved"):
                await advance(api, case["applicationNo"], OFFICER, remark)
            kids = (await finalise_after_window(api, case["applicationNo"], OFFICER))["result"]["newUpins"]
            assert (await api.get("/parcels", OFFICER, search=land["parcelNo"]))["items"][0]["status"] == "RETIRED"
            kid = await api.get(f"/properties/{kids[0]}", OFFICER)
            assert kid["identity"]["parcelNo"] != land["parcelNo"] and kid["longitude"] != lng                      # a new number, in the middle of its own part
            join = await api.post("/parcels/merge-preview", {"upins": kids}, OFFICER)
            assert join["touching"] and join["outline"]["type"] == "Polygon" and abs(join["areaSqyd"] - plot["siteAreaSqyd"]) < 0.01, join

            # ---- a builder's block: taxed as one until each flat is sold (PTX-FR-009) ----
            block = await upin_of(api, "OLD-22-1018")
            flats = [{"unitNo": n, "floorNo": f, "usageCode": "RESIDENTIAL", "constructionCode": "RCC", "builtupSqft": a} for n, f, a in (("101", 0, 600), ("201", 1, 600), ("301", 2, 800))]
            await api.post("/builder-projects", {"upin": block, "name": "Sai Residency", "units": flats}, INSPECTOR, expect=403)
            await api.post("/builder-projects", {"upin": block, "name": "Sai Residency", "units": [flats[0], flats[0]]}, OFFICER, expect=400)
            project = await api.post("/builder-projects", {"upin": block, "name": "Sai Residency", "commonAreaSqft": 200, "units": flats}, OFFICER)
            shares = [u["landShareSqyd"] for u in project["unitList"]]
            assert project["shareRule"] == "BY_AREA" and shares == [42.0, 42.0, 56.0] and sum(u["commonShareSqft"] for u in project["unitList"]) == 200, project
            whole = (await api.get(f"/properties/{block}", OFFICER))["assessment"]["annualTax"]
            sale = {"deedNo": "DOC-900/2026", "deedDate": day, "buyers": [{"fullName": "K. Ramya", "mobileNumber": "9100000601"}]}
            sold = await api.post(f"/builder-projects/{project['projectNo']}/units/201/sell", sale, OFFICER)
            await api.post(f"/builder-projects/{project['projectNo']}/units/201/sell", sale, OFFICER, expect=409)
            flat = await api.get(f"/properties/{sold['newUpin']}", OFFICER)
            rest = await api.get(f"/properties/{block}", OFFICER)
            assert flat["owners"][0]["fullName"] == "K. Ramya" and flat["siteAreaSqyd"] == 42.0 and rest["siteAreaSqyd"] == 98.0
            assert flat["identity"]["parcelNo"] == rest["identity"]["parcelNo"] and flat["identity"]["unitCode"].endswith("-B01-U0002"), flat["identity"]
            assert abs(flat["assessment"]["annualTax"] + rest["assessment"]["annualTax"] - whole) < 1, (flat["assessment"], rest["assessment"], whole)
            deed = {"deedNo": "DOC-901/2026", "registrationOffice": "Sub-Registrar, Hanamkonda", "deedDate": day, "deedType": "sale", "upin": block, "unitNo": "101",
                    "sellers": ["N. Sailu"], "buyers": [{"fullName": "P. Arun", "mobileNumber": "9100000602"}], "considerationAmount": 3500000}
            from_registry = await api.post("/integration/registration/deeds", {"deeds": [deed]}, OFFICER)
            assert from_registry["results"][0]["status"] == "COMPLETED", from_registry
            last = await api.post(f"/builder-projects/{project['projectNo']}/units/301/sell", {**sale, "deedNo": "DOC-902/2026"}, OFFICER)
            assert last["project"]["status"] == "CLOSED" and (await api.get(f"/properties/{block}", OFFICER))["status"] == "RETIRED"
            assert (await api.get("/parcels", OFFICER, search=last["newUpin"]))["items"][0]["status"] == "ACTIVE"     # the flats are still on it

            # ---- an occupancy certificate opens the first assessment (PTX-FR-002) ----
            async def permit_with_certificate():
                ward = next(r["wardNo"] for r in (await client.get("/api/v1/bpm/applications", headers=api.h(ADMIN), params={"limit": 50})).json()["items"] if r["wardNo"])
                house = {"wardNo": ward, "projectName": "Test house", "address": "Postal Colony, Hanamkonda", "zone": "R", "buildingUse": "HOUSE", "plotSqm": 200, "roadWidthM": 9, "heightM": 9, "floors": 3, "groundCoverSqm": 120,
                         "builtUpSqm": 330, "setbackFrontM": 3, "setbackRearM": 1.5, "setbackSideM": 1.5, "parkingSlots": 1, "applicantName": "K. Venkateshwarlu", "applicantMobile": "9000000101", "selfCertified": True}
                r = await client.post("/api/v1/bpm/applications", headers=api.h(ADMIN), json=house)
                assert r.status_code == 200, r.text
                no = r.json()["appNo"]
                pit = {"parts": [{"kind": "PIT", "count": 1, "acrossM": 2, "wideM": 2, "deepM": 2.5}], "firstFlush": True}  # a building over 200 sq m keeps its rain
                for _ in range(16):
                    a = (await client.get(f"/api/v1/bpm/applications/{no}", headers=api.h(ADMIN))).json()
                    if a["can"]["oc"]:
                        break
                    step = ("sign", {"onPaper": True}) if a["can"]["sign"] else ("rain", {**pit, "engineerLicence": "TS/ENG/0412"}) if a["site"]["rain"]["state"] == "NONE" else ("rain/inspect", {**pit, "works": True}) if a["can"]["inspectRain"] else None
                    if step:
                        r = await client.post(f"/api/v1/bpm/applications/{no}/{step[0]}", headers=api.h(ADMIN), json=step[1])
                        assert r.status_code == 200, r.text
                        continue
                    if a["can"]["pay"]:
                        r = await client.post(f"/api/v1/bpm/applications/{no}/pay", headers=api.h(ADMIN), json={})
                        assert r.status_code == 200, r.text
                        continue
                    if a["can"]["commence"]:
                        body = {"action": "COMMENCE"}
                    elif a["can"]["stage"]:
                        body = {"action": "STAGE", "measuredSqm": a["groundCoverSqm"] if a["nextStage"]["measures"] == "groundCover" else a["builtUpSqm"]}
                    elif a["can"]["complete"]:
                        form = (await client.get(f"/api/v1/bpm/applications/{no}/completion", headers=api.h(ADMIN))).json()
                        photo = await client.post(f"/api/v1/bpm/applications/{no}/files", headers=api.h(ADMIN), files={"file": ("d.png", b"\x89PNG", "image/png")})
                        papers = [{"code": p["code"], "by": "Er. M. Praveen", "ref": "C-1", "file": photo.json()["ref"] if p.get("file") else None} for p in form["papers"] if p["needed"]]
                        r = await client.post(f"/api/v1/bpm/applications/{no}/completion", headers=api.h(ADMIN), json={"kind": "FULL", "heightM": a["heightM"], "papers": papers,
                                              "units": [{"floorNo": n, "name": f"Floor {n}", "use": a["use"], "areaSqm": round(a["builtUpSqm"] / a["floors"], 2)} for n in range(a["floors"])]})
                        assert r.status_code == 201, r.text
                        continue
                    elif a["can"]["inspectFinished"]:
                        checks = {c["code"]: True for c in (await client.get("/api/v1/bpm/setup", headers=api.h(ADMIN))).json()["completion"]["checks"]}
                        r = await client.post(f"/api/v1/bpm/applications/{no}/completion/inspect", headers=api.h(ADMIN), json={"builtUpSqm": a["builtUpSqm"], "heightM": a["heightM"], "frontM": a["setbackFrontM"],
                                              "rearM": a["setbackRearM"], "sideM": a["setbackSideM"], "checks": checks})
                        assert r.status_code == 200, r.text
                        continue
                    else:
                        raise AssertionError(f"nothing to do next: {a['status']}, {a['waits']}")
                    r = await client.post(f"/api/v1/bpm/applications/{no}/actions", headers=api.h(ADMIN), json=body)
                    assert r.status_code == 200, r.text
                r = await client.post(f"/api/v1/bpm/applications/{no}/actions", headers=api.h(ADMIN), json={"action": "OC"})
                assert r.status_code == 200 and r.json()["ocNo"], r.text
                return r.json()

            permit = await permit_with_certificate()
            row = (await api.get("/occupancy-certificates", OFFICER, search=permit["ocNo"]))["items"][0]
            assert row["status"] == "WAITING" and row["builtupSqft"] > 0, row                                        # the link is off: it waits for an officer
            await api.post(f"/occupancy-certificates/{row['id']}/open", {}, CASHIER, expect=403)
            opened = await api.post(f"/occupancy-certificates/{row['id']}/open", {}, OFFICER)
            assert opened["status"] == "OPENED", opened
            first = await api.get(f"/cases/{opened['applicationNo']}", OFFICER)
            assert first["appType"] in ("NEW_ASSESSMENT", "REASSESSMENT") and permit["ocNo"] in str(first["details"])
            await api.post(f"/occupancy-certificates/{row['id']}/close", {"reason": "Not needed"}, OFFICER, expect=400)
            # with the link on, the certificate opens the case by itself
            await api.post("/integration/links/I-03/toggle", {"enabled": True, "reason": "Building Permissions is live"}, ADMIN)
            permit = await permit_with_certificate()
            row = (await api.get("/occupancy-certificates", OFFICER, search=permit["ocNo"]))["items"][0]
            assert row["status"] == ("OPENED" if row["wardId"] else "NEEDS_DETAILS"), row


def test_parcels_parts_roads_and_certificates():
    asyncio.run(scenario())
