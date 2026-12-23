"""
End-to-end tests of Water's network and its running (SRS WTR-FR-001, 022 to 027, 031 and 034), one test per process, against a fresh
database with the demo network.

Run from backend/services/core_service:
    python -m pytest tests/water/test_water_network_e2e.py -q
"""
import asyncio
import datetime
import json
import sys
from decimal import Decimal

import httpx
import pytest

from test_water_e2e import ADMIN, CASHIER, COMMISSIONER, CSC, FIELD, OFFICER, PNG, READER, W, Api, app, key

SEWER, CITIZEN = "water.sewer@gwmc.gov.in", "citizen@gmail.com"
IST = datetime.timedelta(hours=5, minutes=30)
WARD14, WARD35, FAR = (17.9812, 79.5982), (17.9945, 79.5865), (18.2, 79.9)  # ward 35: beside its main


def at(place):
    return {"latitude": place[0], "longitude": place[1]}


def today():
    return (datetime.datetime.now(datetime.timezone.utc) + IST).date()


def when(hours):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).isoformat()


async def _no_demo_services(db):
    """These tests make their own sewers, buildings and road cuts, and count them; the demo ones have a test file of their own."""


@pytest.fixture(scope="module")
def run(request):
    with asyncio.Runner() as runner:
        async def start():
            if not getattr(request.module, "DEMO_SERVICES", False):
                sys.modules["app.main"].seed_water_service = _no_demo_services
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120)
            api = Api(client)
            for u in (OFFICER, READER, FIELD, CASHIER, COMMISSIONER, CSC, SEWER):
                await api.login(u)
            await api.login(ADMIN, "Admin@123")
            await api.login(CITIZEN, _citizen_password())
            return lifespan, client, api

        async def stop(lifespan, client):
            await client.aclose()
            await lifespan.__aexit__(None, None, None)

        lifespan, client, api = runner.run(start())
        yield lambda steps: runner.run(steps(api))
        runner.run(stop(lifespan, client))


def _citizen_password():
    import app.db.seed as seed
    import inspect
    import re
    # the demo citizen's password lives in the seed only
    text = inspect.getsource(seed)
    spot = text.index('"citizen@gmail.com"')
    near = text[max(0, spot - 600):spot + 600]
    found = re.search(r'hash_password\("([^"]+)"\)', near[600:]) or re.search(r'hash_password\("([^"]+)"\)', near)
    return found.group(1)


async def put(api, path, body, user, expect=200):
    r = await api.c.put(W + path, headers=api.h(user), json=body)
    assert r.status_code == expect, f"PUT {path} -> {r.status_code}: {r.text}"
    return r.json()


async def photo(api, user):
    r = await api.c.post(W + "/uploads", headers=api.h(user), files={"file": ("p.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    return r.json()["ref"]


async def dmas(api):
    return {a["code"]: a for a in (await api.get("/network/areas", OFFICER, kind="DMA"))["items"]}


async def sent(template, ref=None):
    from sqlalchemy import select
    from app.db.session import AsyncSessionLocal
    from app.db.water_models import WaterNotification as N
    async with AsyncSessionLocal() as db:
        stmt = select(N).where(N.template == template)
        return (await db.execute(stmt.where(N.ref_no == ref) if ref else stmt)).scalars().all()


async def backdate(model, no_field, no, **values):
    from sqlalchemy import update
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        await db.execute(update(model).where(getattr(model, no_field) == no).values(**values))
        await db.commit()


def test_connections_sit_on_the_network(run):  # WTR-FR-001
    async def steps(api):
        areas = await dmas(api)
        assert len(areas) == 5 and sum(a["connections"] for a in areas.values()) == 23
        c = await api.get("/connections/GWMC-W-0000001", OFFICER)
        assert c["network"]["dma"]["code"] == "DMA-14" and c["network"]["pressureZone"]["code"] == "PZ-S" and c["network"]["how"] == "MAP"
        c = await api.get("/connections/GWMC-W-0000005", OFFICER)  # not on the map yet: its ward decides
        assert c["network"]["dma"]["code"] == "DMA-14" and c["network"]["how"] == "WARD"
        inside = await api.get("/connections", OFFICER, areaId=areas["DMA-14"]["id"], limit=100)
        assert inside["total"] == areas["DMA-14"]["connections"] == 5
        # set by hand, and a bulk connection against its building
        await put(api, "/network/connections/GWMC-W-0000009", {"serves": "BUILDING"}, OFFICER, expect=400)
        got = await put(api, "/network/connections/GWMC-W-0000009", {"serves": "BUILDING", "buildingName": "Balaji Heights", "dmaId": areas["DMA-14"]["id"]}, OFFICER)
        assert got["how"] == "STAFF" and got["dma"]["code"] == "DMA-14" and got["buildingName"] == "Balaji Heights"
        await put(api, "/network/connections/GWMC-W-0000009", {"serves": "UNIT"}, READER, expect=403)
        buildings = await api.get("/network/buildings", OFFICER)  # from the property tax register, to choose from
        assert buildings["total"] == len(buildings["items"]) and all(b["units"] >= 1 for b in buildings["items"])
        # areas changed: what staff chose stays, the rest is placed again
        a = areas["DMA-14"]
        full = next(x for x in (await api.get("/network/map", OFFICER))["areas"] if x["id"] == a["id"])
        body = {"kind": "DMA", "code": "dma-14", "name": "Subedari DMA", "parentId": (full["parent"] or {}).get("id"), "wardIds": full["wardIds"], "boundary": full["boundary"]}
        await put(api, f"/network/areas/{a['id']}", {**body, "code": "DMA-22"}, OFFICER, expect=409)
        assert (await put(api, f"/network/areas/{a['id']}", body, OFFICER))["name"] == "Subedari DMA"
        assert (await api.get("/connections/GWMC-W-0000009", OFFICER))["network"]["how"] == "STAFF"
        await put(api, "/network/connections/GWMC-W-0000009", {"serves": "BUILDING", "buildingName": "Balaji Heights"}, OFFICER)  # worked out again
        assert (await api.get("/connections/GWMC-W-0000009", OFFICER))["network"]["dma"]["code"] == "DMA-22"
        await api.post("/network/areas", body, READER, expect=403)
    run(steps)


def test_the_network_register_and_fire_hydrants(run):  # WTR-FR-001, WTR-FR-034
    async def steps(api):
        kinds = {k["kind"]: k for k in await api.get("/network/kinds", OFFICER)}
        assert kinds["HYDRANT"]["count"] == 5 and kinds["HYDRANT"]["notWorking"] == 1 and kinds["PIPE"]["count"] == 10
        await api.post("/network/assets", {"kind": "HYDRANT", "name": "Bus stand hydrant"}, OFFICER, expect=400)  # no place
        h = await api.post("/network/assets", {"kind": "HYDRANT", "name": "Bus stand hydrant", "sizeMm": 80, **at(WARD14)}, OFFICER)
        assert h["dma"]["code"] == "DMA-14" and h["assetNo"].startswith("H-")
        await api.post(f"/network/assets/{h['assetNo']}/status", {"status": "NOT_WORKING"}, FIELD, expect=400)
        await api.post(f"/network/assets/{h['assetNo']}/status", {"status": "NOT_WORKING", "note": "No water comes out"}, FIELD)
        await api.post(f"/network/assets/{h['assetNo']}/status", {"status": "RETIRED", "note": "Taken out"}, FIELD, expect=403)
        # Fire NOC's map has it, with its state, next to the ones Fire NOC already listed
        r = await api.c.get("/api/v1/fnc/dashboard", headers=api.h(ADMIN))
        assert r.status_code == 200, r.text
        shown = {x["id"]: x for x in r.json()["hydrants"]}
        assert shown[h["assetNo"]]["status"] == "NOT_WORKING" and shown[h["assetNo"]]["pressureZone"] == "South pressure zone" and shown[h["assetNo"]]["note"] == "No water comes out"
        assert any(x["status"] == "UNKNOWN" and x["source"] == "FNC" for x in shown.values())
        layers = {}
        for layer in ("fnc-hydrants", "wtr-dmas", "wtr-pipes", "wtr-assets", "wtr-faults"):
            r = await api.c.get(f"/api/v1/gis/layers/{layer}", headers=api.h(ADMIN), params={"bbox": "79,17,80,19", "zoom": 16})
            assert r.status_code == 200, f"{layer}: {r.text}"
            layers[layer] = r.json()["features"]
        assert all(layers.values())
        # a network file: what cannot be read is reported and the rest loaded
        pipe = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[79.598, 17.981], [79.601, 17.983]]}, "properties": {"kind": "PIPE", "assetNo": "OLD-7", "name": "Lane pipe", "sizeMm": 90}}
        bad = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [79.598, 17.981]}, "properties": {"kind": "TREE"}}
        got = await api.post("/network/import", {"features": [pipe, bad]}, OFFICER)
        assert got["added"] == 1 and got["problemCount"] == 1 and got["problems"][0]["line"] == 2
        got = await api.post("/network/import", {"features": [pipe]}, OFFICER)
        assert got["updated"] == 1 and got["added"] == 0
        found = await api.get("/network/assets", OFFICER, search="OLD-7")
        assert found["total"] == 1 and found["items"][0]["lengthM"] > 300
    run(steps)


def test_supply_times_and_shutdowns_reach_the_people(run):  # WTR-FR-025
    async def steps(api):
        areas = await dmas(api)
        times = await api.get("/supply/times", OFFICER, search="DMA-14")
        assert times["items"][0]["rows"][0]["from"] == "05:30" and times["items"][0]["next"]
        body = {"areaIds": [areas["DMA-14"]["id"]], "rows": [{"weekdays": [0, 1, 2, 3, 4, 5, 6], "starts": "18:00", "ends": "20:00"}], "note": "Summer hours"}
        await api.post("/supply/times", body, FIELD, expect=403)
        await api.post("/supply/times", body, OFFICER)
        assert (await api.get("/supply/times", OFFICER, search="DMA-14"))["items"][0]["rows"][0]["from"] == "18:00"
        assert len(await sent("SUPPLY_TIMES")) >= 5
        # both DMAs of the north zone have their own times, so the zone's times change nothing for anybody there
        zone = next(a for a in (await api.get("/supply/times", OFFICER, search="PZ-N"))["items"] if a["area"]["code"] == "PZ-N")
        assert (await api.post("/supply/times", {**body, "areaIds": [zone["area"]["id"]]}, OFFICER))["told"] == 0
        # a shutdown at short notice needs its reason; everybody on the DMA is told, once each
        plan = {"areaIds": [areas["DMA-14"]["id"]], "startsAt": when(30), "endsAt": when(36), "reason": "Cleaning the reservoir"}
        await api.post("/supply/shutdowns", {**plan, "startsAt": when(3)}, OFFICER, expect=400)
        await api.post("/supply/shutdowns", {**plan, "endsAt": when(2)}, OFFICER, expect=400)
        s = await api.post("/supply/shutdowns", plan, OFFICER)
        assert s["state"] == "COMING" and s["told"] == 5 and len(await sent("SHUTDOWN_PLANNED", s["shutdownNo"])) == 5
        look = await api.get("/citizen/lookup", CITIZEN, consumerNo="GWMC-W-0000002", mobile="9000000102")
        assert look["supply"]["area"]["code"] == "DMA-14" and look["supply"]["shutdowns"][0]["shutdownNo"] == s["shutdownNo"] and look["supply"]["lastTest"]["passed"] is True
        assert any(n.get("shutdownNo") == s["shutdownNo"] or s["shutdownNo"] in json.dumps(n) for n in look["notices"]) if "notices" in look else True
        moved = await api.post(f"/supply/shutdowns/{s['shutdownNo']}/change", {"action": "MOVE", "startsAt": when(50), "endsAt": when(54), "note": "Contractor is late"}, OFFICER)
        assert len(moved["changes"]) == 1 and len(await sent("SHUTDOWN_MOVE", s["shutdownNo"])) == 5
        await api.post(f"/supply/shutdowns/{s['shutdownNo']}/change", {"action": "OVER", "note": "Water is back"}, OFFICER, expect=400)  # not begun
        off = await api.post(f"/supply/shutdowns/{s['shutdownNo']}/change", {"action": "CANCEL", "note": "Not needed now"}, OFFICER)
        assert off["status"] == "CANCELLED"
        await api.post(f"/supply/shutdowns/{s['shutdownNo']}/change", {"action": "CANCEL", "note": "Once more"}, OFFICER, expect=400)
    run(steps)


def test_the_monthly_balance_finds_the_losses(run):  # WTR-FR-022
    async def steps(api):
        areas = await dmas(api)
        last = (today().replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")
        rows = {r["area"]["code"]: r for r in (await api.get("/losses/balances", OFFICER, month=last))["items"]}
        assert rows["DMA-35"]["high"] and abs(rows["DMA-35"]["lossPercent"] - 33) < 1 and not rows["DMA-14"]["high"]
        r = rows["DMA-14"]
        assert Decimal(r["lossKl"]) == Decimal(r["inflowKl"]) - Decimal(r["meteredKl"]) - Decimal(r["unmeteredKl"]) - Decimal(r["unbilledKl"])
        # water used with permission lowers the loss; working the month out again shows it
        await api.post("/losses/unbilled", {"areaId": areas["DMA-35"]["id"], "month": last, "use": "FIRE", "kl": "20", "note": "Market fire"}, FIELD, expect=(201, 403))
        await api.post("/losses/unbilled", {"areaId": areas["DMA-35"]["id"], "month": last, "use": "PARTY", "kl": "20"}, OFFICER, expect=400)
        before = float(rows["DMA-35"]["lossKl"])
        await api.post("/losses/balances", {"month": last}, OFFICER)
        now = {r["area"]["code"]: r for r in (await api.get("/losses/balances", OFFICER, month=last))["items"]}["DMA-35"]
        assert round(before - float(now["lossKl"]), 2) == 20
        zone = {r["area"]["code"]: r for r in (await api.get("/losses/balances", OFFICER, month=last, kind="ZONE"))["items"]}["PZ-N"]
        assert zone["inflowKl"] and zone["connections"] == 9
        # readings: a day read twice is corrected, not doubled; an unknown meter is refused
        meter = (await api.get("/losses/inflows", OFFICER, month=last))["items"][0]["assetNo"]
        day = str(today() - datetime.timedelta(days=1))
        await api.post("/losses/inflows", {"rows": [{"assetNo": meter, "day": day, "kl": "30.5"}]}, FIELD)
        await api.post("/losses/inflows", {"source": "SCADA", "rows": [{"assetNo": meter, "day": day, "kl": "31"}]}, OFFICER)
        await api.post("/losses/inflows", {"rows": [{"assetNo": "BM-9999", "day": day, "kl": "30"}]}, OFFICER, expect=(400, 404))
        assert len(await api.get(f"/losses/balances/{areas['DMA-35']['id']}", OFFICER)) >= 1
        await api.post("/losses/balances", {"month": last}, READER, expect=403)
    run(steps)


def test_leaks_and_illegal_connections_on_the_map(run):  # WTR-FR-023
    async def steps(api):
        areas = await dmas(api)
        last = (today().replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")
        crew = next(c for c in (await api.get("/crews", OFFICER))["items"] if c["leadUsername"] == FIELD)
        d = await api.post("/losses/drives", {"areaId": areas["DMA-35"]["id"], "month": last, "crewId": crew["id"]}, OFFICER)
        assert d["lossPercent"] and d["crewName"] and (await sent("DRIVE_STARTED", d["driveNo"]))
        await api.post("/losses/drives", {"areaId": areas["DMA-35"]["id"]}, OFFICER, expect=400)  # one at a time
        ref = await photo(api, FIELD)
        leak = await api.post("/losses/faults", {"kind": "LEAK", "description": "Water seeping at the joint", "driveNo": d["driveNo"], "photoRef": ref, **at(WARD35)}, FIELD)
        assert leak["foundBy"] == "DRIVE" and leak["pipe"] and leak["dma"]["code"] == "DMA-35" and leak["complaintNo"].startswith("WCP-")
        job = await api.get(f"/complaints/{leak['complaintNo']}", OFFICER)
        assert job["status"] == "OPEN" and job["assignedTo"]
        await api.post("/losses/faults", {"kind": "ILLEGAL", "description": "Pipe tapped behind the shop", **at(WARD35)}, FIELD, expect=400)  # photo
        tap = await api.post("/losses/faults", {"kind": "ILLEGAL", "description": "Pipe tapped behind the shop", "photoRef": ref, "driveNo": d["driveNo"], **at(WARD35)}, FIELD)
        assert tap["caseNo"] and tap["open"]
        await api.post("/losses/faults", {"kind": "LEAK", "description": "Somewhere else", **at(FAR)}, FIELD, expect=400)  # no ward there
        # repaired: the mark is no longer open
        pic = await photo(api, FIELD)
        act = f"/complaints/{leak['complaintNo']}/actions"
        await api.post(act, {"action": "START", "remark": "Digging", "photoRef": pic, **at(WARD35)}, OFFICER)
        await api.post(act, {"action": "CLOSE", "remark": "Joint renewed", "photoRef": pic, **at(WARD35)}, OFFICER)
        opened = [f["faultNo"] for f in (await api.get("/losses/faults", OFFICER, state="OPEN", limit=100))["items"]]
        assert leak["faultNo"] not in opened and tap["faultNo"] in opened
        d = await api.post(f"/losses/drives/{d['driveNo']}/done", {"findings": "One leak repaired and one tap reported"}, FIELD)
        assert d["status"] == "DONE" and d["leaks"] == 1 and d["illegal"] == 1
        await api.post("/losses/faults", {"kind": "LEAK", "description": "Late find", "driveNo": d["driveNo"], **at(WARD35)}, FIELD, expect=400)
    run(steps)


def test_a_failed_sample_warns_the_area(run):  # WTR-FR-024, WTR-FR-030
    async def steps(api):
        points = (await api.get("/quality/points", FIELD))["items"]
        p = next(x for x in points if x["dma"]["code"] == "DMA-56")
        s = await api.post("/quality/samples", {"pointNo": p["pointNo"]}, FIELD)
        assert s["status"] == "AT_LAB"
        res = f"/quality/samples/{s['sampleNo']}/results"
        await api.post(res, {"lab": "City lab", "results": [{"code": "ECOLI", "value": "0"}]}, FIELD, expect=403)
        await api.post(res, {"lab": "City lab", "results": [{"code": "ECOLI", "value": "0"}]}, OFFICER, expect=400)  # chlorine is required
        got = await api.post(res, {"lab": "City lab", "results": [{"code": "ECOLI", "value": "3"}, {"code": "CHLORINE", "value": "0.1"}]}, OFFICER)
        assert got["status"] == "FAILED" and got["incidentNo"] and got["told"] == 4
        i = await api.get(f"/incidents/{got['incidentNo']}", OFFICER)
        assert [a["code"] for a in i["areas"]] == ["DMA-56"] and i["status"] != "CLOSED"
        from sqlalchemy import select
        from app.db.session import AsyncSessionLocal
        from app.db.water_models import WaterNotification
        async with AsyncSessionLocal() as db:
            told = (await db.execute(select(WaterNotification.message_en).where(WaterNotification.ref_no == got["incidentNo"], WaterNotification.template.like("INCIDENT_%")))).scalars().all()
        assert len(told) == 4 and all("boil it" in m for m in told)
        await api.post(res, {"lab": "City lab", "results": [{"code": "ECOLI", "value": "0"}]}, OFFICER, expect=400)  # once only
        # it cannot be closed until a fresh sample passes
        close = f"/incidents/{got['incidentNo']}/close"
        end = {"cause": "A cracked joint let the drain in", "note": "Line flushed and chlorinated", "photoRef": await photo(api, OFFICER)}
        refused = await api.post(close, end, OFFICER, expect=400)
        assert p["name"] in refused["detail"] or p["pointNo"] in refused["detail"]
        again = await api.post("/quality/samples", {"pointNo": p["pointNo"], "reason": "RETEST", "retestOf": s["sampleNo"]}, FIELD)
        got = await api.post(f"/quality/samples/{again['sampleNo']}/results", {"lab": "City lab", "results": [{"code": "ECOLI", "value": "0"}, {"code": "CHLORINE", "value": "0.4"}]}, OFFICER)
        assert got["status"] == "PASSED"
        await api.post(close, end, OFFICER)
    run(steps)


async def slot(api, service, user, ahead=1):
    s = await api.get("/trips/slots", user, service=service)
    day = s["days"][ahead]
    return {"slotDate": day["date"], "slotCode": day["slots"][0]["code"]}, day["slots"][0]["left"]


def test_a_tanker_is_booked_paid_and_delivered(run):  # WTR-FR-026
    async def steps(api):
        s, left = await slot(api, "TANKER", CITIZEN)
        body = {"service": "TANKER", "sizeCode": "5KL", "consumerNo": "GWMC-W-0000002", "mobile": "9000000102", **s}
        await api.post("/trips", {**body, "mobile": "9999999999"}, CITIZEN, expect=400)  # not theirs
        b = await api.post("/trips", body, CITIZEN)
        assert b["status"] == "TO_PAY" and b["charge"] == "600.00" and b["channel"] == "PORTAL" and "driverUsername" not in b
        no = b["bookingNo"]
        assert (await slot(api, "TANKER", CITIZEN))[1] == left - 1
        await api.post("/trips", body, CITIZEN, expect=400)  # too soon after the other
        await api.get(f"/trips/{no}", READER)
        # paid online through the same gateway as a bill
        order = await api.post(f"/trips/{no}/pay-online", None, CITIZEN)
        assert (await api.post(f"/trips/{no}/pay-online", None, CITIZEN))["orderId"] == order["orderId"]
        await api.post("/payments/online/stub-gateway", {"orderId": order["orderId"], "outcome": "SUCCESS"}, CITIZEN)
        b = await api.get(f"/trips/{no}", CITIZEN)
        assert b["status"] == "BOOKED" and b["receiptNo"] and len(await sent("TRIP_BOOKED", no)) == 1
        receipt = await api.get(f"/receipts/{b['receiptNo']}", CASHIER)
        assert receipt["bookingNo"] == no and receipt["amount"] == 600
        # the charge and the payment are both in the ledger, under the tanker head
        from sqlalchemy import select
        from app.db.session import AsyncSessionLocal
        from app.db.water_models import WaterLedger
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(WaterLedger).where(WaterLedger.component == "TANKER_CHARGE"))).scalars().all()
        assert len(rows) == 2 and sum(r.amount for r in rows) == 0
        # sent with a vehicle, followed and finished at the address
        fleet = {v["regNo"]: v for v in (await api.get("/trips/vehicles", OFFICER))["items"]}
        await api.post(f"/trips/{no}/send", {"vehicleId": fleet["TS03DS2201"]["id"]}, OFFICER, expect=400)  # not a tanker
        await api.post(f"/trips/{no}/send", {"vehicleId": fleet["TS03WT1101"]["id"]}, FIELD, expect=403)
        await api.post(f"/trips/{no}/send", {"vehicleId": fleet["TS03WT1101"]["id"]}, OFFICER)
        assert no in [t["bookingNo"] for t in (await api.get("/trips", FIELD, mine="true"))["items"]]
        await api.post(f"/trips/{no}/start", None, SEWER, expect=400)  # another driver's
        await api.post(f"/trips/{no}/start", at((17.99, 79.60)), FIELD)
        await api.post(f"/trips/{no}/cancel", {"reason": "Changed my mind"}, CITIZEN, expect=400)
        got = await api.post("/trips/positions", {"points": [{"trackerId": fleet["TS03WT1101"]["trackerId"], **at((17.985, 79.599))}, {"trackerId": "NOBODY", **at(WARD14)}]}, OFFICER)
        assert got["saved"] == 1 and got["unknown"] == ["NOBODY"]
        b = await api.get(f"/trips/{no}", CITIZEN)
        assert len(b["track"]) == 2 and b["vehicle"]["latitude"] == 17.985
        pic = await photo(api, FIELD)
        far = await api.post(f"/trips/{no}/done", {"photoRef": pic, **at(WARD35)}, FIELD, expect=400)
        assert "from the address" in far["detail"]
        home = (b["latitude"], b["longitude"])
        done = await api.post(f"/trips/{no}/done", {"photoRef": pic, **at(home)}, FIELD)
        assert done["status"] == "DONE" and done["doneKl"] == 5 and done["photoRef"] == pic
        assert "latitude" not in ((await api.get(f"/trips/{no}", CITIZEN))["vehicle"] or {})  # the vehicle is no longer theirs to follow
        # somebody else's booking cannot be opened by a citizen
        other = await api.post("/trips", {"service": "TANKER", "sizeCode": "5KL", "name": "S. Rao", "mobile": "9000000999", "address": "Subedari", "channel": "PHONE",
                                          "wardId": b["wardId"], **(await slot(api, "TANKER", CSC, 2))[0]}, CSC)
        assert other["channel"] == "PHONE"
        await api.get(f"/trips/{other['bookingNo']}", CITIZEN, expect=404)
        # cash at the counter, then cancelled: the refund needs an approval
        await api.post(f"/trips/{other['bookingNo']}/pay", {"paymentMode": "CASH", "idempotencyKey": key()}, READER, expect=403)
        k = key()
        paid = await api.post(f"/trips/{other['bookingNo']}/pay", {"paymentMode": "CASH", "idempotencyKey": k}, CASHIER)
        assert (await api.post(f"/trips/{other['bookingNo']}/pay", {"paymentMode": "CASH", "idempotencyKey": k}, CASHIER))["receiptNo"] == paid["receiptNo"]
        gone = await api.post(f"/trips/{other['bookingNo']}/cancel", {"reason": "Supply is back"}, CSC)
        assert gone["status"] == "CANCELLED" and gone["refundWaiting"]
    run(steps)


def test_tankers_are_free_during_an_incident(run):  # WTR-FR-026
    async def steps(api):
        areas = await dmas(api)
        types = await api.get("/call-types", OFFICER)
        types = types["items"] if isinstance(types, dict) else types
        assert any(t["code"] == "NO_SUPPLY" for t in types)
        i = await api.post("/incidents", {"callCode": "NO_SUPPLY", "title": "No water in the DMA", "areaIds": [areas["DMA-22"]["id"]], "etaAt": when(20)}, OFFICER)
        s, _ = await slot(api, "TANKER", CSC, 1)
        b = await api.post("/trips", {"service": "TANKER", "sizeCode": "5KL", "consumerNo": "GWMC-W-0000007", "channel": "PHONE", **s}, CSC)
        assert b["status"] == "BOOKED" and b["charge"] == "0.00" and b["incidentNo"] == i["incidentNo"] and b["freeBecause"]
        await api.post("/trips", {"service": "TANKER", "sizeCode": "5KL", "consumerNo": "GWMC-W-0000007", **s}, CSC, expect=400)  # one a day
        far = await api.post("/trips", {"service": "TANKER", "sizeCode": "5KL", "consumerNo": "GWMC-W-0000011", **s}, CSC)  # outside the area
        assert far["status"] == "TO_PAY"
        moved = await api.post(f"/trips/{b['bookingNo']}/move", (await slot(api, "TANKER", CSC, 3))[0], CSC)
        assert moved["slotDate"] != b["slotDate"]
        # nobody paid: the slot is given up
        from app.db.water_network_models import WaterBooking
        await backdate(WaterBooking, "booking_no", far["bookingNo"], created_at=datetime.datetime.utcnow() - datetime.timedelta(hours=3))
        await api.post("/jobs/daily", None, ADMIN)
        assert (await api.get(f"/trips/{far['bookingNo']}", OFFICER))["status"] == "CANCELLED"
    run(steps)


def test_a_septic_tank_is_emptied_and_the_load_accounted_for(run):  # WTR-FR-027
    async def steps(api):
        tanks = await api.get("/trips/tanks", OFFICER, due="true")
        assert tanks["dueCount"] == 2 and tanks["items"][0]["overdue"]
        t = tanks["items"][0]
        assert await sent("TANK_DUE")  # the daily job told the owners
        s, _ = await slot(api, "DESLUDGING", OFFICER)
        b = await api.post("/trips", {"service": "DESLUDGING", "sizeCode": "UPTO3", "tankId": t["id"], **s}, OFFICER)
        no = b["bookingNo"]
        assert b["channel"] == "CYCLE" and b["status"] == "TO_PAY" and b["charge"] == "1500.00"
        await api.post("/trips", {"service": "JETTING", "sizeCode": "LINE", "tankId": t["id"], **s}, OFFICER, expect=400)
        await api.post(f"/trips/{no}/pay", {"paymentMode": "UPI", "idempotencyKey": key(), "instrumentNo": "UPI-778812"}, CASHIER)
        truck = next(v for v in (await api.get("/trips/vehicles", OFFICER, service="DESLUDGING"))["items"])
        op = next(o for o in (await api.get("/trips/operators", OFFICER))["items"] if o["id"] == truck["operatorId"])
        lapsed = {k: op[k] for k in ("name", "licenceNo", "mobile")}
        await put(api, f"/trips/operators/{op['id']}", {**lapsed, "licenceUntil": str(today() - datetime.timedelta(days=2))}, OFFICER)
        refused = await api.post(f"/trips/{no}/send", {"vehicleId": truck["id"]}, OFFICER, expect=400)
        assert "licence" in refused["detail"].lower()
        await put(api, f"/trips/operators/{op['id']}", {**lapsed, "licenceUntil": str(today() + datetime.timedelta(days=200))}, OFFICER)
        await api.post(f"/trips/{no}/send", {"vehicleId": truck["id"]}, OFFICER)
        await api.post(f"/trips/{no}/start", None, SEWER)
        pic, home = await photo(api, SEWER), (t["latitude"], t["longitude"])
        await api.post(f"/trips/{no}/done", {"photoRef": pic, "kl": "9", **at(home)}, SEWER, expect=400)  # more than it holds
        b = await api.post(f"/trips/{no}/done", {"photoRef": pic, "kl": "3", **at(home)}, SEWER)
        assert b["status"] == "COLLECTED" and b["manifest"]["manifestNo"].startswith("SDM-") and b["manifest"]["receivedKl"] is None
        plant = (await api.get("/network/assets", OFFICER, kind="PLANT"))["items"][0]
        there = {"plantNo": plant["assetNo"], "receivedBy": "Plant operator", "slipNo": "WB-11", "photoRef": pic, **at((plant["latitude"], plant["longitude"]))}
        await api.post(f"/trips/{no}/manifest", {**there, "receivedKl": "3", **at(home)}, SEWER, expect=400)  # not at the plant
        await api.post(f"/trips/{no}/manifest", {**there, "receivedKl": "1.5"}, SEWER, expect=400)  # half of it is missing: say why
        b = await api.post(f"/trips/{no}/manifest", {**there, "receivedKl": "2.9"}, SEWER)
        assert b["status"] == "DONE" and b["manifest"]["plantName"] == plant["name"]
        t = next(x for x in (await api.get("/trips/tanks", OFFICER, limit=100))["items"] if x["id"] == t["id"])
        assert t["lastEmptiedOn"] == str(today()) and not t["due"]
    run(steps)


def test_performance_adds_up(run):  # WTR-FR-031
    async def steps(api):
        await api.get("/performance", READER, expect=403)
        first = today().replace(month=1, day=1)
        p = await api.get("/performance", COMMISSIONER, **{"from": str(first), "to": str(today())})
        total = p["dcb"]["total"]
        for r in (*p["dcb"]["rows"], total):
            assert Decimal(r["opening"]) + Decimal(r["demand"]) - Decimal(r["collection"]) + Decimal(r["adjustments"]) == Decimal(r["closing"])
        assert sum(Decimal(r["closing"]) for r in p["dcb"]["rows"]) == Decimal(total["closing"])
        assert {r["code"] for r in p["dcb"]["rows"]} >= {"ARREAR", "CURRENT", "PENALTY"}
        assert sum(r["connections"] for r in p["metering"]["byDma"]) == p["metering"]["connections"] >= 23 and 0 < p["metering"]["percent"] < 100
        assert len(p["losses"]["rows"]) == 5 and any(r["high"] for r in p["losses"]["rows"])
        assert p["callSla"]["calls"] > 0 and p["defaulters"] and len(p["defaulters"]) <= 10 and p["efficiencyByWard"]
    run(steps)
