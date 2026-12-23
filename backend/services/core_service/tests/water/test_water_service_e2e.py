"""
End-to-end tests of Water connections and sewerage (SRS WTR-FR-001, 003, 005 to 014, 017, 019 and 021), one test per process, against a fresh
database with the demo connections.

Run from backend/services/core_service:
    python -m pytest tests/water/test_water_service_e2e.py -q
"""
import datetime
from decimal import Decimal

from test_water_e2e import ADMIN, CASHIER, COMMISSIONER, CSC, FIELD, OFFICER, READER, key
from test_water_network_e2e import CITIZEN, backdate, dmas, photo, put, run, sent, today, when  # noqa: F401  (run is the fixture)

DAY = datetime.timedelta(days=1)
STAFF_FOR = {"SITE_INSPECTION": FIELD, "WORK_ORDER": FIELD}


def cycle():
    return f"{today():%Y-%m}"


def no(n):
    return f"GWMC-W-{n:07d}"


def meter(serial, **more):
    return {"meter": {"serialNo": serial, "make": "Itron", "sizeMm": 15, "fixedOn": str(today()), "initialReading": 0, **more}}


async def apply(api, body, user=CSC, expect=(200, 201)):
    return await api.post("/applications", {"channel": "CSC", "consent": True, **body}, user, expect)


async def walk(api, app_no, data=None, until=None):
    """Takes an application through its steps as the right people, paying its charges and getting the road permission on the way."""
    for _ in range(12):
        a = await api.get(f"/applications/{app_no}", OFFICER)
        step = a["currentStep"]
        if a["status"] != "IN_PROGRESS" or step == until:
            return a
        if a.get("amountOutstanding") and a.get("estimateTotal"):
            await api.post("/payments", {"applicationNo": app_no, "amount": a["amountOutstanding"], "paymentMode": "CASH", "idempotencyKey": key()}, CASHIER)
        if step == "WORK_ORDER" and a["roadCut"] and a["roadCut"]["state"] == "ASKED":
            await api.post(f"/road-cuts/{a['roadCut']['cutNo']}/decide", {"grant": True, "permissionNo": "ENG/RC/7"}, OFFICER)
        await api.post(f"/applications/{app_no}/actions", {"action": "COMPLETE_STEP", "remark": f"{step} done", "data": (data or {}).get(step, {})}, STAFF_FOR.get(step, OFFICER))
    raise AssertionError(f"{app_no} is stuck at {step}")


async def conn(api, consumer_no):
    return await api.get(f"/connections/{consumer_no}", OFFICER)


async def of(consumer_no):
    from sqlalchemy import select
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterConnection
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(WaterConnection.id).where(WaterConnection.consumer_no == consumer_no))


async def mobile_of(consumer_no):
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterConnection
    async with AsyncSessionLocal() as db:
        return (await db.get(WaterConnection, await of(consumer_no))).mobile_number


async def ledger(consumer_no, component):
    from sqlalchemy import select
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterLedger
    cid = await of(consumer_no)
    async with AsyncSessionLocal() as db:
        return [Decimal(str(x.amount)) for x in (await db.execute(select(WaterLedger).where(WaterLedger.connection_id == cid, WaterLedger.component == component))).scalars().all()]


async def bill(consumer_no):
    """This period's bill for one connection, as a billing run raises it."""
    from app.api.v1.water.billing import bill_now
    from app.api.v1.water.common import WaterContext
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterConnection
    async with AsyncSessionLocal() as db:
        ctx = WaterContext(tenant_id="GWMC", sub_tenant_id=None, user={}, username="test", roles=set(), ip=None)
        got = await bill_now(db, ctx, await db.get(WaterConnection, await of(consumer_no)), cycle())
        await db.commit()
        return got


async def approvals(api):
    got = await api.get("/approvals", COMMISSIONER, limit=100)
    return got["items"] if isinstance(got, dict) else got


async def last_bill(api, consumer_no):
    b = next(x for x in await api.get(f"/connections/{consumer_no}/bills", OFFICER) if x["cycle"] == cycle())
    return b


async def read(api, consumer_no, plus):
    """A reading for this period, `plus` kL after the last one."""
    from sqlalchemy import func, select
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterReading
    cid = await of(consumer_no)
    async with AsyncSessionLocal() as db:
        last = await db.scalar(select(func.max(WaterReading.reading_value)).where(WaterReading.connection_id == cid, WaterReading.cycle < cycle(), WaterReading.status == "ACCEPTED"))
    return float(last or 0) + plus


async def spot(api, consumer_no, value, user=OFFICER):
    c = await conn(api, consumer_no)
    return await api.post("/spot/bill", {"consumerNo": consumer_no, "readingValue": value, "photoRef": await photo(api, user), "latitude": c["latitude"] or 17.98,
                                         "longitude": c["longitude"] or 79.59, "clientRef": key()}, user)


def test_a_sewer_is_put_into_use_and_joined(run):  # WTR-FR-001, 003, 014
    async def steps(api):
        area = (await dmas(api))["DMA-14"]
        line = {"type": "LineString", "coordinates": [[79.598, 17.981], [79.599, 17.982]]}
        s = await api.post("/network/assets", {"kind": "SEWER_LINE", "name": "Subedari sewer", "line": line, "sizeMm": 200, "material": "RCC"}, OFFICER)
        assert s["assetNo"].startswith("SL-") and s["lengthM"] > 100
        assert (await api.post("/network/assets", {"kind": "MANHOLE", "name": "Manhole 1", "longitude": 79.598, "latitude": 17.981}, OFFICER))["assetNo"].startswith("MH-")
        body = {"name": "Subedari sewer", "areaIds": [area["id"]], "commissionedOn": str(today() - 10 * DAY), "chargeFrom": str(today())}
        await api.post("/sewer/schemes", body, READER, expect=403)
        await api.post("/sewer/schemes", {**body, "areaIds": []}, OFFICER, expect=400)
        made = await api.post("/sewer/schemes", body, OFFICER)
        assert made["connections"] == area["connections"]
        assert len(await sent("SEWER_JOIN", made["schemeNo"])) == made["connections"]
        got = await api.get("/sewer/services", OFFICER, search=no(1))
        assert got["items"][0]["state"] == "NOT_CONNECTED" and got["notJoined"] == made["connections"] and not got["items"][0]["late"]
        assert (await conn(api, no(1)))["service"]["sewerAvailable"] is True
        # the application: the inspector measures the plot; the development charge is on it, once
        a = await apply(api, {"appType": "SEWER_CONNECTION", "consumerNo": no(1)})
        await api.post(f"/applications/{a['applicationNo']}/actions", {"action": "COMPLETE_STEP", "remark": "Documents seen"}, OFFICER)
        await api.post(f"/applications/{a['applicationNo']}/actions", {"action": "COMPLETE_STEP", "remark": "No plot area", "data": {"roadCuttingMetres": 0}}, FIELD, expect=400)
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 3, "roadSurface": "CONCRETE", "plotAreaSqm": 200, "sewerLineNo": s["assetNo"]}})
        assert done["status"] == "COMPLETED" and done["estimateTotal"] == 2500 + 200 * 20 + 3 * 1800
        service = (await conn(api, no(1)))["service"]
        assert service["sewerAvailable"] is False
        service = service["sewer"]
        assert service["state"] == "CONNECTED" and service["developmentCharge"] == 4000 and service["sewerLineNo"] == s["assetNo"]
        await apply(api, {"appType": "SEWER_CONNECTION", "consumerNo": no(1)}, expect=400)
        # a poor household pays less for water, and so less for the sewer, which is a share of it
        from app.db.water_service_models import WaterSewerService
        for n in (1, 2, 3):
            await backdate(WaterSewerService, "connection_id", await of(no(n)), charge_from=today().replace(day=1))
        await api.post(f"/connections/{no(2)}/concession", {"cardNo": "WAP1234567", "fromDate": str(today().replace(day=1))}, OFFICER)
        await api.post(f"/connections/{no(3)}/concession", {"cardNo": "wap1234567", "fromDate": str(today())}, OFFICER, expect=409)
        await api.post(f"/connections/{no(4)}/concession", {"cardNo": "WAP999", "fromDate": str(today())}, OFFICER, expect=400)  # a shop
        b = (await spot(api, no(2), await read(api, no(2), 12)))["bill"]
        lines = {x["component"]: x["amount"] for x in b["lines"]}
        assert lines["CONCESSION"] == -round(b["waterCharge"] / 2, 2) and abs(lines["SEWER_CHARGE"] - b["waterCharge"] / 2 * 0.6) < 0.011
        assert abs(b["currentDemand"] - (b["waterCharge"] + b["fixedCharge"] + b["cess"] + sum(lines.values()))) < 0.005
        # paid: every head gets its share and the receipt adds up
        await api.post("/payments", {"consumerNo": no(2), "amount": b["totalPayable"], "paymentMode": "CASH", "idempotencyKey": key()}, CASHIER)
        assert (await conn(api, no(2)))["dues"]["totalDue"] == 0
        assert sum(await ledger(no(2), "SEWER_CHARGE")) == 0
        await api.post(f"/connections/{no(2)}/concession/end", {"reason": "Card cancelled"}, OFFICER)
        # a property with its own well joins the sewer only
        ward = (await conn(api, no(1)))["wardId"]
        a = await apply(api, {"appType": "SEWER_CONNECTION", "applicantName": "Well Owner", "mobileNumber": "9876500001", "wardId": ward, "address": "H.No 2-4-900, Subedari",
                              "categoryCode": "DOMESTIC", "latitude": 17.9815, "longitude": 79.5985, "plotAreaSqm": 150})
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}})
        own = await conn(api, done["consumerNo"])
        assert own["service"]["sewer"]["kind"] == "SEWER_ONLY" and own["isMetered"] is False
        await backdate(WaterSewerService, "connection_id", await of(own["consumerNo"]), charge_from=today().replace(day=1))
        await bill(own["consumerNo"])
        b = await last_bill(api, own["consumerNo"])
        assert b["waterCharge"] == 0 and b["currentDemand"] == 120 and b["lines"][0]["component"] == "SEWER_CHARGE"
    run(steps)


def test_an_apartment_building_and_its_units(run):  # WTR-FR-005
    async def steps(api):
        b = no(9)
        await put(api, f"/bulk/{b}", {"association": "Balaji Heights Residents Assn", "billTo": "UNITS", "splitBy": "METER"}, READER, expect=403)
        await put(api, f"/bulk/{b}", {"association": "Balaji Heights Residents Assn", "contactMobile": "9000000204", "billTo": "UNITS", "splitBy": "METER"}, OFFICER)
        units = [{"label": f"10{i}", "holderName": f"Owner {i}", "mobileNumber": f"987650010{i}", "areaSqft": 1000 + 100 * i, "subMeterNo": f"SM-{i}", "openingReading": 0} for i in (1, 2, 3)]
        await api.post(f"/bulk/{b}/units", {"units": [units[0], units[0]]}, OFFICER, expect=409)
        nos = (await api.post(f"/bulk/{b}/units", {"units": units}, OFFICER))["consumerNos"]
        got = await api.get(f"/bulk/{b}", OFFICER)
        assert [u["label"] for u in got["units"]] == ["101", "102", "103"] and got["toRead"] == 3
        assert (await api.get("/bulk", OFFICER, search="balaji"))["items"][0]["units"] == 3
        # the bill waits until every sub-meter is read
        held = await spot(api, b, await read(api, b, 400))
        assert held["billed"] is False and "Sub-meter not read" in held["reason"]
        await api.post(f"/bulk/{b}/readings", {"readings": [{"consumerNo": nos[0], "value": 100}, {"consumerNo": nos[1], "value": 100}]}, OFFICER)
        await api.post(f"/bulk/{b}/readings", {"readings": [{"consumerNo": nos[2], "value": 200}]}, OFFICER)
        assert (await bill(b))["units"] == 3
        main, parts = await last_bill(api, b), [await last_bill(api, n) for n in nos]
        assert main["currentDemand"] == 0 and parts[0]["currentDemand"] == parts[1]["currentDemand"] > 0
        assert abs(parts[2]["currentDemand"] - 2 * parts[0]["currentDemand"]) < 0.05
        shared = next(x for x in main["slabBreakup"] if x.get("label") == "SHARED_OVER_UNITS")["amount"]
        assert round(sum(p["currentDemand"] for p in parts), 2) == shared
        await api.post(f"/bulk/{b}/readings", {"readings": [{"consumerNo": nos[0], "value": 150}]}, OFFICER, expect=409)  # billed already
        await api.post(f"/bulk/{b}/units/{nos[0]}/remove", {"reason": "Entered by mistake"}, OFFICER, expect=400)  # it owes
        await put(api, f"/bulk/{b}/units/{nos[0]}", {**units[0], "holderName": "New Owner"}, OFFICER)
        assert (await conn(api, nos[0]))["consumerName"] == "New Owner"
        assert (await conn(api, nos[0]))["service"]["relatedTo"]["consumerNo"] == b
        assert (await api.get(f"/bulk/{b}/property-units", OFFICER, building="Nowhere"))["units"] == []
    run(steps)


def test_a_temporary_connection_from_start_to_refund(run):  # WTR-FR-006
    async def steps(api):
        ward = (await conn(api, no(11)))["wardId"]
        body = {"appType": "TEMP_CONNECTION", "applicantName": "Site Builder", "mobileNumber": "9876500021", "wardId": ward, "address": "Plot 12, Nakkalagutta", "latitude": 17.9950,
                "longitude": 79.5880, "pipeSizeMm": 15, "purpose": "CONSTRUCTION", "permitNo": "BP/1", "validFrom": str(today()), "validTo": str(today() + 5 * DAY)}
        await apply(api, {**body, "permitNo": None}, expect=400)
        await apply(api, {**body, "validTo": str(today() + 400 * DAY)}, expect=400)
        a = await apply(api, body)
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}, "WORK_ORDER": meter("TEMP-1")})
        t = done["consumerNo"]
        assert done["estimateTotal"] == 11500 and (await conn(api, t))["dues"]["depositHeld"] == 10000
        assert (await conn(api, t))["service"]["temporary"]["daysLeft"] == 5 and (await conn(api, t))["categoryCode"] == "NON_DOMESTIC"
        # reminded once before the end
        for _ in range(2):
            await api.post("/jobs/daily", None, ADMIN)
        assert len(await sent("TEMPORARY_ENDING", t)) == 1
        await api.post(f"/temporary/{t}/extend", {"validTo": str(today() + 3 * DAY), "reason": "Work goes on"}, OFFICER, expect=400)
        await api.post(f"/temporary/{t}/extend", {"validTo": str(today() + 20 * DAY), "reason": "Work goes on"}, OFFICER)
        from app.db.water_service_models import WaterTemporary
        await backdate(WaterTemporary, "connection_id", await of(t), valid_to=today() - DAY)
        await api.post("/jobs/daily", None, ADMIN)
        assert len(await sent("TEMPORARY_ENDED", t)) == 1
        got = await api.get("/temporary", OFFICER, state="EXPIRED")
        assert [x["consumerNo"] for x in got["items"]] == [t] and got["counts"]["EXPIRED"] == 1
        # closing: final reading and bill, the deposit pays it, the rest waits for the refund to be approved
        await api.post(f"/temporary/{t}/close", {"reason": "Work finished"}, OFFICER, expect=400)
        shut = await api.post(f"/temporary/{t}/close", {"finalReading": 30, "reason": "Work finished"}, OFFICER)
        assert shut["finalBillNo"] and shut["depositUsed"] > 0 and round(shut["depositUsed"] + shut["refund"], 2) == 10000 and shut["stillOwed"] == 0
        c = await conn(api, t)
        assert c["status"] == "CLOSED" and c["dues"]["totalDue"] == 0 and c["dues"]["depositHeld"] == shut["refund"]
        waiting = next(x for x in await approvals(api) if x["refNo"] == t)
        await api.post(f"/approvals/{waiting['id']}/decide", {"decision": "APPROVE", "remark": "Refund the deposit"}, COMMISSIONER)
        assert (await conn(api, t))["dues"]["depositHeld"] == 0
        await api.post(f"/temporary/{t}/close", {"finalReading": 31, "reason": "Work finished"}, OFFICER, expect=400)
    run(steps)


def test_a_new_owner_in_property_tax_becomes_the_holder(run):  # WTR-FR-007
    async def steps(api):
        from sqlalchemy import select
        from app.api.v1.water.property_link import property_changed_hands
        from app.db.ptx_models import PtxParty, PtxProperty
        from app.db.session import AsyncSessionLocal
        c = await conn(api, no(1))
        upin = c["upin"] or "GWMC-P-00000001"

        async def sell(new_name, source):
            async with AsyncSessionLocal() as db:
                prop = await db.scalar(select(PtxProperty).where(PtxProperty.upin == upin))
                for p in (await db.execute(select(PtxParty).where(PtxParty.property_id == prop.id, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))).scalars().all():
                    p.is_current = False
                db.add(PtxParty(tenant_id="GWMC", property_id=prop.id, role="OWNER", full_name=new_name, mobile_number="9876500031", share_percent=100, is_current=True, from_date=today()))
                await db.flush()
                made = [await property_changed_hands(db, "GWMC", upin, source, actor="ptx") for _ in range(2)]
                await db.commit()
                return made
        # nothing to pay by default, and doing it twice changes nothing
        assert await sell("Lakshmi Buyer", "PMU-1") == [1, 0]
        listed = (await api.get("/holder-changes", OFFICER, search="PMU-1"))["items"][0]
        if listed["state"] == "WAITING":  # the demo connection was not in the old owner's name
            await api.post(f"/holder-changes/{listed['id']}/decide", {"accept": True}, OFFICER)
        assert (await conn(api, no(1)))["consumerName"] == "Lakshmi Buyer"
        assert len(await sent("HOLDER_CHANGED", no(1))) == 1
        # the old owner held it: the next sale goes through by itself, for the city's fee
        s = await api.post("/admin/settings", {"key": "fees.changes", "value": {"holder": 250, "shifting": 1500, "conversion": 1000}, "effectiveFrom": str(today()), "reason": "Council order"}, ADMIN)
        assert s is not None
        assert await sell("Second Buyer", "PMU-2") == [1, 0]
        assert (await conn(api, no(1)))["consumerName"] == "Second Buyer" and sum(await ledger(no(1), "HOLDER_CHANGE_FEE")) == 250
        # a tenant holds the connection: an officer decides
        from app.db.water_models import WaterConnection
        await backdate(WaterConnection, "consumer_no", no(1), consumer_name="The Tenant", mobile_number="9876500039")
        assert await sell("Third Buyer", "PMU-3") == [1, 0]
        got = await api.get("/holder-changes", OFFICER, state="WAITING")
        assert got["waiting"] == 1 and got["items"][0]["note"]
        await api.post(f"/holder-changes/{got['items'][0]['id']}/decide", {"accept": False}, OFFICER, expect=400)
        await api.post(f"/holder-changes/{got['items'][0]['id']}/decide", {"accept": False, "note": "The tenant stays"}, OFFICER)
        assert (await conn(api, no(1)))["consumerName"] == "The Tenant"
    run(steps)


def test_a_part_another_connection_and_a_new_category(run):  # WTR-FR-008, WTR-FR-009
    async def steps(api):
        parent = no(12)
        body = {"appType": "PART_CONNECTION", "consumerNo": parent, "pipeSizeMm": 15, "areaSqft": 300, "label": "Ground floor shop"}
        await apply(api, {**body, "categoryCode": "DOMESTIC"}, expect=400)
        a = await apply(api, {**body, "categoryCode": "NON_DOMESTIC"})
        await api.post(f"/applications/{a['applicationNo']}/actions", {"action": "COMPLETE_STEP", "remark": "Seen"}, OFFICER)
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}, "WORK_ORDER": meter("PART-1", owner="PRIVATE", accuracyClass="B", warrantyUntil=str(today() + 700 * DAY))})
        part = await conn(api, done["consumerNo"])
        assert part["categoryCode"] == "NON_DOMESTIC" and part["service"]["relatedTo"]["consumerNo"] == parent and part["meter"]["owner"] == "PRIVATE" and part["meter"]["inWarranty"]
        assert (await conn(api, parent))["service"]["related"][0]["consumerNo"] == part["consumerNo"]
        await apply(api, {"appType": "ADDITIONAL_CONNECTION", "consumerNo": parent, "pipeSizeMm": 15}, expect=400)  # why?
        a = await apply(api, {"appType": "ADDITIONAL_CONNECTION", "consumerNo": parent, "pipeSizeMm": 15, "isMetered": False, "reason": "Second house on the plot"})
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}})
        assert (await conn(api, done["consumerNo"]))["service"]["relatedTo"]["kind"] == "ADDITIONAL"
        # a new category: this period's bill keeps the old one
        a = await apply(api, {"appType": "CATEGORY_CHANGE", "consumerNo": no(15), "categoryCode": "NON_DOMESTIC", "reason": "A shop now"})
        await walk(api, a["applicationNo"])
        c = await conn(api, no(15))
        assert c["categoryCode"] == "DOMESTIC" and c["service"]["changes"][0]["to"] == "NON_DOMESTIC"
        b = (await spot(api, no(15), await read(api, no(15), 15)))["bill"]
        assert b["categoryCode"] == "DOMESTIC"
        from app.db.water_service_models import WaterPendingChange
        await backdate(WaterPendingChange, "connection_id", await of(no(15)), effective_from=today())
        await api.post("/jobs/daily", None, ADMIN)
        c = await conn(api, no(15))
        assert c["categoryCode"] == "NON_DOMESTIC" and c["service"]["changes"] == []
    run(steps)


def test_moving_a_connection_and_changing_to_a_meter(run):  # WTR-FR-009, WTR-FR-011
    async def steps(api):
        from app.db.water_service_models import WaterPendingChange
        far = (await conn(api, no(18)))["wardId"]
        a = await apply(api, {"appType": "SHIFTING", "consumerNo": no(10), "address": "H.No 5-2-200, Vidyanagar, Kazipet", "doorNo": "5-2-200", "wardId": far, "latitude": 18.0126, "longitude": 79.5716})
        done = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}})
        c = await conn(api, no(10))
        assert done["status"] == "COMPLETED" and done["estimateTotal"] == 1500 and c["wardId"] == far and c["doorNo"] == "5-2-200" and c["network"]["dma"]["code"] == "DMA-48"
        # non-metered to metered: this period stays on the flat rate, the first metered bill counts from the opening reading
        await apply(api, {"appType": "METER_CONVERSION", "consumerNo": no(10), "isMetered": False}, expect=400)
        a = await apply(api, {"appType": "METER_CONVERSION", "consumerNo": no(10), "isMetered": True})
        a = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}}, until="WORK_ORDER")
        bad = {"action": "COMPLETE_STEP", "remark": "Fixed", "data": meter("CONV-1", make="NoSuchMake")}
        await api.post(f"/applications/{a['applicationNo']}/actions", bad, FIELD, expect=400)
        await walk(api, a["applicationNo"], {"WORK_ORDER": meter("CONV-1", initialReading=500)})
        c = await conn(api, no(10))
        assert c["isMetered"] is False and c["meter"]["serialNo"] == "CONV-1" and c["service"]["changes"][0]["to"] is True
        await backdate(WaterPendingChange, "connection_id", await of(no(10)), effective_from=today().replace(day=1))
        await api.post("/jobs/daily", None, ADMIN)
        assert (await conn(api, no(10)))["isMetered"] is True
        b = (await spot(api, no(10), 512))["bill"]
        assert b["basis"] == "ACTUAL" and b["consumptionKl"] == 12
        # metered to non-metered: the final reading bills this period
        a = await apply(api, {"appType": "METER_CONVERSION", "consumerNo": no(23), "isMetered": False})
        final = await read(api, no(23), 13)
        await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 0}, "WORK_ORDER": {"finalReading": final}})
        assert (await conn(api, no(23)))["service"]["changes"][0]["to"] is False
        await bill(no(23))
        b = await last_bill(api, no(23))
        assert b["basis"] == "ACTUAL" and b["consumptionKl"] == 13
        # whose meter it is
        await put(api, f"/connections/{no(22)}/meter/details", {"owner": "PRIVATE", "accuracyClass": "B"}, OFFICER)
        assert (await conn(api, no(22)))["meter"]["owner"] == "PRIVATE"
    run(steps)


def test_a_road_is_cut_only_with_permission_and_repaired(run):  # WTR-FR-010
    async def steps(api):
        a = await apply(api, {"appType": "SHIFTING", "consumerNo": no(16), "address": "H.No 5-2-103, Main Road, Kazipet", "latitude": 18.0125, "longitude": 79.5714})
        a = await walk(api, a["applicationNo"], {"SITE_INSPECTION": {"roadCuttingMetres": 4, "roadSurface": "PAVER"}}, until="WORK_ORDER")
        cut = a["roadCut"]["cutNo"]
        act = {"action": "COMPLETE_STEP", "remark": "Pipe laid"}
        await api.post(f"/applications/{a['applicationNo']}/actions", act, FIELD, expect=400)
        await api.post(f"/road-cuts/{cut}/decide", {"grant": True}, OFFICER, expect=400)
        await api.post(f"/road-cuts/{cut}/decide", {"grant": True, "permissionNo": "ENG/RC/44", "validUntil": str(today() + 9 * DAY)}, FIELD, expect=403)
        await api.post(f"/road-cuts/{cut}/decide", {"grant": True, "permissionNo": "ENG/RC/44", "validUntil": str(today() + 9 * DAY)}, OFFICER)
        await api.post(f"/applications/{a['applicationNo']}/actions", act, FIELD)
        row = (await api.get("/road-cuts", OFFICER, search=cut))["items"][0]
        assert row["state"] == "CUT" and row["charge"] == 3600 and row["repairDueOn"] == str(today() + 15 * DAY)
        done = {"repairedOn": str(today()), "photoRef": await photo(api, FIELD), "repairedBy": "Ward contractor"}
        await api.post(f"/road-cuts/{cut}/repaired", done, FIELD)
        await api.post(f"/road-cuts/{cut}/check", {"passed": False, "note": "Surface is uneven"}, OFFICER)
        from app.db.water_service_models import WaterRoadCut
        await backdate(WaterRoadCut, "cut_no", cut, repair_due_on=today() - DAY)
        assert (await api.get("/road-cuts", OFFICER, late=True))["total"] == 1
        await api.post(f"/road-cuts/{cut}/repaired", done, FIELD)
        await api.post(f"/road-cuts/{cut}/check", {"passed": True}, OFFICER)
        assert (await api.get("/road-cuts", OFFICER, search=cut))["items"][0]["state"] == "PASSED"
        assert (await api.get("/road-cuts/repairs", OFFICER))["total"] == 0
    run(steps)


def test_a_bill_and_a_payment_at_the_door_and_a_special_reading(run):  # WTR-FR-012
    async def steps(api):
        got = await spot(api, no(8), await read(api, no(8), 0))  # nothing used: still a bill
        assert got["billed"] and got["modes"] == ["UPI", "CASH"]
        got = await spot(api, no(7), await read(api, no(7), 500))
        assert got["billed"] is False and got["flag"] == "HIGH"  # the officer looks first
        got = await spot(api, no(3), await read(api, no(3), 17), READER)  # the reader works in ward 14
        due = got["dues"]["totalDue"]
        pay = {"consumerNo": no(3), "amount": due, "mode": "UPI", "idempotencyKey": key()}
        await api.post("/spot/payments", pay, READER, expect=400)  # no reference
        await api.post("/spot/payments", {**pay, "referenceNo": "UPI123"}, COMMISSIONER, expect=403)
        r = await api.post("/spot/payments", {**pay, "referenceNo": "UPI123"}, READER)
        again = await api.post("/spot/payments", {**pay, "referenceNo": "UPI123"}, READER)
        assert r["receiptNo"] == again["receiptNo"] and (await conn(api, no(3)))["dues"]["totalDue"] == 0
        # a special reading: asked by the holder, charged, and done after the bill without upsetting the next one
        s = await api.post("/citizen/special-readings", {"consumerNo": no(3), "reason": "Moving out", "wantedOn": str(today())}, CITIZEN, expect=404)
        s = await api.post("/citizen/special-readings", {"consumerNo": no(3), "reason": "Moving out", "wantedOn": str(today())}, CITIZEN, mobile="9000000103")
        assert (await conn(api, no(3)))["dues"]["totalDue"] == 100
        await api.post("/special-readings", {"consumerNo": no(3), "reason": "Moving out", "wantedOn": str(today())}, OFFICER, expect=409)
        await api.post(f"/special-readings/{s['requestNo']}/done", {"readingValue": 1, "photoRef": await photo(api, READER)}, READER, expect=400)
        done = await api.post(f"/special-readings/{s['requestNo']}/done", {"readingValue": await read(api, no(3), 18), "photoRef": await photo(api, READER)}, READER)
        assert done["status"] == "ON_REQUEST" and (await api.get("/special-readings", OFFICER, state="DONE"))["total"] == 1
        s = await api.post("/special-readings", {"consumerNo": no(22), "reason": "A dispute", "wantedOn": str(today() + DAY)}, OFFICER)
        before = (await conn(api, no(22)))["dues"]["totalDue"]
        await api.post(f"/special-readings/{s['requestNo']}/cancel", {"reason": "Settled already"}, OFFICER)
        assert (await conn(api, no(22)))["dues"]["totalDue"] == before - 100
    run(steps)


def test_a_tampered_meter_and_no_reading_for_long(run):  # WTR-FR-013
    async def steps(api):
        body = {"consumerNo": no(4), "grounds": "Seal broken and a wire in the meter", "photoRef": await photo(api, READER)}
        case = (await api.post("/hearings/tampering", body, READER))["case"]
        assert case["penalty"] == 15000 and case["assessedKl"] == 150 and case["assessedCharge"] > 0
        await api.post("/hearings/tampering", body, FIELD, expect=409)
        c = case["caseNo"]
        await api.post(f"/hearings/{c}/decide", {"outcome": "CONFIRMED", "orderText": "Penalty as in the notice"}, COMMISSIONER, expect=400)  # no notice yet
        await api.post(f"/hearings/{c}/issue", None, OFFICER)
        assert len(await sent("SHOW_CAUSE", c)) == 1 and (await conn(api, no(4)))["dues"]["fees"] == 0
        assert (await api.get("/citizen/service", CITIZEN, consumerNo=no(4), mobile="9000000104"))["cases"][0]["canReply"]
        await api.post(f"/citizen/hearings/{c}/reply", {"reply": "The seal broke in the rain", "mobile": "9111111111"}, CITIZEN, expect=404)
        await api.post(f"/citizen/hearings/{c}/reply", {"reply": "The seal broke in the rain", "mobile": "9000000104"}, CITIZEN)
        await api.post(f"/hearings/{c}/schedule", {"hearingAt": when(24), "place": "Water office"}, OFFICER, expect=400)
        await api.post(f"/hearings/{c}/schedule", {"hearingAt": when(24 * 4), "place": "Water office"}, OFFICER)
        await api.post(f"/hearings/{c}/held", {"attended": True, "note": "Heard the consumer"}, OFFICER, expect=400)
        from app.db.water_service_models import WaterHearing
        await backdate(WaterHearing, "case_no", c, hearing_at=datetime.datetime.now() - 2 * DAY)
        await api.post(f"/hearings/{c}/held", {"attended": True, "note": "Heard the consumer"}, OFFICER)
        await api.post(f"/hearings/{c}/decide", {"outcome": "CONFIRMED", "orderText": "Penalty as in the notice"}, OFFICER, expect=400)  # sent the notice
        await api.post(f"/hearings/{c}/decide", {"outcome": "REDUCED", "orderText": "First time, so half", "penalty": 20000}, COMMISSIONER, expect=400)
        done = await api.post(f"/hearings/{c}/decide", {"outcome": "REDUCED", "orderText": "First time, so half", "penalty": 7500}, COMMISSIONER)
        assert done["case"]["finalPenalty"] == 7500 and sum(await ledger(no(4), "TAMPER_PENALTY")) == 7500
        assert sum(await ledger(no(4), "ASSESSED_CHARGE")) == Decimal(str(case["assessedCharge"]))
        # two bills on the average already: the third is on the city's assessed use
        from sqlalchemy import select, update
        from app.db.session import AsyncSessionLocal
        from app.db.water_models import WaterBill
        cid = await of(no(17))
        async with AsyncSessionLocal() as db:
            ids = (await db.execute(select(WaterBill.id).where(WaterBill.connection_id == cid).order_by(WaterBill.cycle.desc()).limit(2))).scalars().all()
            await db.execute(update(WaterBill).where(WaterBill.id.in_(ids)).values(basis="AVERAGE"))
            await db.commit()
        from app.db.water_models import WaterReading
        await backdate(WaterReading, "connection_id", cid, status="SUPERSEDED")
        await bill(no(17))
        b = await last_bill(api, no(17))
        assert b["basis"] == "ASSESSED" and b["consumptionKl"] == 150
    run(steps)


def test_a_disconnection_notice_is_answered_and_heard(run):  # WTR-FR-019
    async def steps(api):
        notice = next(o for o in (await api.get("/orders", OFFICER, limit=100))["items"] if o["orderType"] == "NOTICE" and o["status"] == "OPEN")
        n, who = notice["orderNo"], notice["consumerNo"]
        mobile = await mobile_of(who)
        mine = await api.get("/citizen/service", CITIZEN, consumerNo=who, mobile=mobile)
        assert mine["notice"]["orderNo"] == n and not mine["notice"]["answered"]
        c = (await api.post(f"/citizen/notices/{n}/answer", {"reply": "I will pay after the harvest", "mobile": mobile}, CITIZEN))["caseNo"]
        await api.post(f"/orders/{n}/answer", {"reply": "Told us again at the counter"}, CSC, expect=(400, 403))
        from app.db.water_models import WaterOrder
        await backdate(WaterOrder, "order_no", n, notice_until=today() - DAY)
        ran = await api.post("/arrears/disconnection-run", {}, OFFICER)
        assert ran["answersToDecide"] >= 1

        async def status():
            return next(o for o in (await api.get("/orders", OFFICER, limit=100, search=n))["items"] if o["orderNo"] == n)["status"]
        assert await status() == "OPEN"  # not listed while the answer waits
        await api.post(f"/hearings/{c}/decide", {"outcome": "DROPPED", "orderText": "Not a choice for a notice"}, OFFICER, expect=400)
        await api.post(f"/hearings/{c}/decide", {"outcome": "TIME_GIVEN", "orderText": "Time to the end of the month", "timeUntil": str(today() + 12 * DAY)}, COMMISSIONER)
        await api.post("/arrears/disconnection-run", {}, OFFICER)
        assert await status() == "OPEN"
        await backdate(WaterOrder, "order_no", n, notice_until=today() - DAY)
        await api.post("/arrears/disconnection-run", {}, OFFICER)
        assert await status() != "OPEN"  # the time given has passed
    run(steps)


def test_a_settlement_lets_the_penalty_off_with_the_payment(run):  # WTR-FR-021
    async def steps(api):
        body = {"name": "Year-end settlement", "fromDate": str(today()), "toDate": str(today() + 30 * DAY), "waivePercent": 100, "orderRef": "G.O. 12", "reason": "Council resolution"}
        await api.post("/settlement-schemes", body, READER, expect=403)
        s = (await api.post("/settlement-schemes", body, OFFICER))["schemeNo"]
        await api.post("/settlement-schemes", body, OFFICER, expect=409)
        who = no(13)
        dues = (await conn(api, who))["dues"]
        assert dues["penalty"] > 0 and (await api.get(f"/connections/{who}/settlement", CASHIER))["offer"] is None
        a = next(x for x in await approvals(api) if x["refNo"] == s)
        await api.post(f"/approvals/{a['id']}/decide", {"decision": "APPROVE", "remark": "Approved"}, COMMISSIONER)
        o = (await api.get(f"/connections/{who}/settlement", CASHIER))["offer"]
        assert o["waive"] == dues["penalty"] and round(o["pay"] + o["waive"], 2) == dues["totalDue"]
        # a part payment gets nothing; the full rest gets the waiver at once
        await api.post("/payments", {"consumerNo": who, "amount": 100, "paymentMode": "CASH", "idempotencyKey": key()}, CASHIER)
        assert sum(await ledger(who, "SETTLEMENT")) == 0
        o = (await api.get(f"/connections/{who}/settlement", CASHIER))["offer"]
        r = await api.post("/payments", {"consumerNo": who, "amount": o["pay"], "paymentMode": "CASH", "idempotencyKey": key()}, CASHIER)
        assert (await conn(api, who))["dues"]["totalDue"] == 0 and sum(await ledger(who, "SETTLEMENT")) == -Decimal(str(o["waive"]))
        row = (await api.get("/settlement-schemes", OFFICER))["items"][0]
        assert row["settled"] == 1 and row["waived"] == o["waive"] and row["running"]
        # the receipt is cancelled: the waiver goes back
        await api.post(f"/receipts/{r['receiptNo']}/cancel", {"reason": "Entered twice by mistake"}, CASHIER)
        a = next(x for x in await approvals(api) if x["refNo"] == r["receiptNo"])
        await api.post(f"/approvals/{a['id']}/decide", {"decision": "APPROVE", "remark": "Approved"}, COMMISSIONER)
        assert sum(await ledger(who, "SETTLEMENT")) == 0 and (await conn(api, who))["dues"]["totalDue"] == round(o["pay"] + o["waive"], 2)
        assert (await api.get("/settlement-schemes", OFFICER))["items"][0]["settled"] == 0
        await api.post(f"/settlement-schemes/{s}/stop", {"reason": "Ended early"}, COMMISSIONER)
        assert (await api.get(f"/connections/{who}/settlement", CASHIER))["offer"] is None
    run(steps)


def test_one_bill_for_water_and_property_tax(run):  # WTR-FR-017
    async def steps(api):
        assert (await api.get("/combined-bill", OFFICER, consumerNo=no(1)))["enabled"] is False
        await api.post("/admin/settings", {"key": "combinedBill", "value": {"enabled": True}, "effectiveFrom": str(today()), "reason": "One bill for a property"}, ADMIN)
        b = (await api.get("/combined-bill", OFFICER, consumerNo=no(1)))["bill"]
        assert b["upin"] == "GWMC-P-00000001" and no(1) in [w["consumerNo"] for w in b["water"]]
        assert round(b["propertyTax"] + sum(w["due"] for w in b["water"]), 2) == b["total"]
        assert (await api.get("/combined-bill", CITIZEN, consumerNo=no(1)))["bill"]["total"] == b["total"]  # their own property
    run(steps)
