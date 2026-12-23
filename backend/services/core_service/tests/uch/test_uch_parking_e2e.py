"""
End-to-end tests of parking, a citizen's own pages and the officers' home page (SRS UCH-FR-018 and 022), one test per process, against a fresh database.

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_parking_e2e.py -q
"""
import datetime

from uch_kit import ATTENDANT, CASHIER, CITIZEN, COMMISSIONER, CONTRACTOR, INSPECTOR, OFFICER, add_months, books_agree, change, d, key, month_end, month_start, now, run, today  # noqa: F401
from app.db.uch_seed import _off


async def quiet(api):
    """The same price all day, open all day, so the test does not depend on the hour it runs."""
    s = next(x for x in (await api.get("/settings", COMMISSIONER))["items"] if x["key"] == "parking")["value"]
    if not s["peaks"]:
        return
    await api.put("/settings/parking", OFFICER, {"value": {**s, "peaks": []}, "reason": "No busy hours"}, expect=403)
    await api.put("/settings/parking", COMMISSIONER, {"value": {**s, "peaks": []}, "reason": "No busy hours"})


def bay(wards, code, east, **more):
    line = {"type": "LineString", "coordinates": [_off(22, east, 400), _off(22, east + 60, 400)]}
    return {"code": code, "name": f"Test bays {code}", "kind": "ROAD", "zoneCode": "A", "wardId": wards[22], "geometry": line, "bays": {"CAR": 4, "TWO": 10}, "opens": "00:00", "closes": "23:59", "clearOfFootpath": True, **more}


def tkt(plate, place="T-01", **more):
    return {"placeCode": place, "vehicleNo": plate, "vehicleClass": "CAR", "hours": 2, "mode": "CASH", "idempotencyKey": key(), **more}


def test_parking_by_the_hour(run):  # UCH-FR-018
    async def steps(api):
        await quiet(api)
        wards = await api.wards()
        await api.put("/parking/places/T-01", OFFICER, bay(wards, "T-01", 500, clearOfFootpath=False), expect=400)
        await api.put("/parking/places/T-01", ATTENDANT, bay(wards, "T-01", 500), expect=403)
        await api.put("/parking/places/T-01", OFFICER, bay(wards, "T-01", 500, residents=True))
        # on the road it is twice the price off it: 20 and 10 an hour become 60 for two hours, tax included
        assert d((await api.post("/parking/price", ATTENDANT, tkt("TS03AB1001")))["amount"]) == 60
        await api.post("/parking/tickets", ATTENDANT, tkt("AB12"), expect=422)
        t = await api.post("/parking/tickets", ATTENDANT, tkt("ts 03 ab 1001"))
        assert t["vehicleNo"] == "TS03AB1001" and d(t["receipt"]["amount"]) == 60 and d(t["due"]) == 0
        await api.post("/parking/tickets", ATTENDANT, tkt("TS03AB1001", place="P-A01"), expect=(409, 400))
        out = await api.post(f"/parking/tickets/{t['ticketNo']}/leave", ATTENDANT, {"idempotencyKey": key()})
        assert out["state"] == "OUT" and out["receipt"] is None
        # stays an hour and a half longer than paid for: two more hours
        from app.db.uch_place_models import UchParkTicket
        t = await api.post("/parking/tickets", ATTENDANT, tkt("TS03AB1002"))
        await change(UchParkTicket, UchParkTicket.ticket_no == t["ticketNo"], entered_at=now() - datetime.timedelta(minutes=210), paid_until=now() - datetime.timedelta(minutes=90))
        assert d((await api.get(f"/parking/tickets/{t['ticketNo']}", ATTENDANT))["toLeave"]) == 40
        assert (await api.get("/parking/tickets", OFFICER, state="OVER"))["total"] == 1
        photo = await api.photo(ATTENDANT)
        lng, lat = _off(22, 500, 400)
        act = {"kind": "FINE", "reasonCode": "OVERSTAY", "vehicleNo": "TS03AB1002", "vehicleClass": "CAR", "place": "Test bays", "photoRef": photo, "latitude": lat, "longitude": lng}
        await api.post("/parking/actions", ATTENDANT, {**act, "vehicleNo": "TS03AB9999"}, expect=400)
        a = await api.post("/parking/actions", ATTENDANT, act)
        await api.post("/parking/actions", ATTENDANT, act, expect=409)
        assert d(a["amount"]) == 200
        await api.post(f"/parking/tickets/{t['ticketNo']}/leave", ATTENDANT, {"idempotencyKey": key()}, expect=400)  # how is it paid
        out = await api.post(f"/parking/tickets/{t['ticketNo']}/leave", ATTENDANT, {"mode": "FASTAG", "reference": "FT-1", "idempotencyKey": key()})
        assert d(out["receipt"]["amount"]) == 40
        # a clamp comes off once it is paid
        c = await api.post("/parking/actions", ATTENDANT, {**act, "kind": "CLAMP", "reasonCode": "NO_PARKING"})
        assert d(c["amount"]) == 1000
        await api.post(f"/parking/actions/{c['actionNo']}/release", ATTENDANT, expect=400)
        await api.pay("ACTION", c["actionNo"], 1000, ATTENDANT, "FASTAG", reference="FT-2")
        await api.post(f"/parking/actions/{c['actionNo']}/release", ATTENDANT)
        await api.post("/parking/actions", ATTENDANT, {**act, "kind": "TOW", "reasonCode": "BLOCKING"}, expect=422)  # where is it kept
        # nearly full: a quarter more; full: no more tickets
        for i in range(4):
            x = await api.post("/parking/tickets", ATTENDANT, tkt(f"TS03AC200{i}"))
        assert d(x["charge"]) == 60  # three of four bays is 75%
        await api.post("/parking/tickets", ATTENDANT, tkt("TS03AC2009"), expect=409)
        await books_agree(api)
    run(steps)


def test_passes_and_a_citizens_ticket(run):  # UCH-FR-018
    async def steps(api):
        await quiet(api)
        wards = await api.wards()
        await api.put("/parking/places/T-02", OFFICER, bay(wards, "T-02", 700, residents=True))
        form = {"kind": "MONTH", "placeCode": "T-02", "vehicleNo": "TS03AD3001", "vehicleClass": "CAR", "holder": "K. Rao", "mobile": "9000000821", "validFrom": today().isoformat()}
        p = await api.post("/parking/passes", CITIZEN, form)
        assert d(p["total"]) == 1500
        await api.post("/parking/passes", CITIZEN, form, expect=409)
        await api.pay_online("PASS", p["passNo"], 1500)
        t = await api.post("/parking/tickets", ATTENDANT, tkt("TS03AD3001", "T-02"))
        assert t["passNo"] == p["passNo"] and d(t["charge"]) == 0
        # a resident's permit: a home in the ward, its papers, and an officer
        from app.db.ptx_models import PtxProperty
        from uch_kit import rows
        homes = await rows(PtxProperty, PtxProperty.tenant_id == "GWMC", PtxProperty.upin.isnot(None))
        home, away = next(h for h in homes if h.ward_id == wards[22]), next(h for h in homes if h.ward_id != wards[22])
        res = {**form, "kind": "RESIDENT", "vehicleNo": "TS03AD3002", "upin": away.upin, "files": [await api.photo(CITIZEN)]}
        await api.post("/parking/passes", CITIZEN, res, expect=400)
        r = await api.post("/parking/passes", CITIZEN, {**res, "upin": home.upin})
        await api.post(f"/parking/passes/{r['passNo']}/decide", OFFICER, {"approve": True})
        assert d((await api.get(f"/parking/passes/{r['passNo']}", CITIZEN))["due"]) == 600
        # a motorist scans the place's code, pays, and leaves
        t = await api.post("/parking/tickets", CITIZEN, {k: v for k, v in tkt("TS03AD3003", "T-02").items() if k != "mode"})
        assert d(t["due"]) == 60 and (await api.get("/mine/home", CITIZEN))["parked"]
        assert (await api.post(f"/parking/tickets/{t['ticketNo']}/leave", CITIZEN, {"idempotencyKey": key()}))["state"] == "IN"  # pay first
        await api.pay_online("TICKET", t["ticketNo"], 60)
        assert (await api.post(f"/parking/tickets/{t['ticketNo']}/leave", CITIZEN, {"idempotencyKey": key()}))["state"] == "OUT"
        await books_agree(api)
    run(steps)


def test_a_contractors_lot(run):  # UCH-FR-018
    async def steps(api):
        last = add_months(month_start(today()), -1)
        month = f"{last:%Y-%m}"
        assert {p["code"] for p in (await api.get("/parking/places", CONTRACTOR))["items"]} == {"P-A02", "P-B02"}
        await api.post("/parking/tickets", ATTENDANT, tkt("TS03AE4001", "P-A02"), expect=400)
        await api.post("/parking/returns", CONTRACTOR, {"placeCode": "P-A01", "returnDate": last.isoformat(), "vehicles": 5, "amount": "100"}, expect=404)
        days = month_end(last).day
        from app.db.uch_place_models import UchParkPlace
        await change(UchParkPlace, UchParkPlace.code == "P-A02", created_at=datetime.datetime.combine(add_months(last, -1), datetime.time()))
        for i in range(days - 1):
            await api.post("/parking/returns", CONTRACTOR, {"placeCode": "P-A02", "returnDate": (last + datetime.timedelta(days=i)).isoformat(), "vehicles": 50, "amount": "1000"})
        await api.post("/parking/lease-months", OFFICER, {"placeCode": "P-A02", "month": month}, expect=400)  # a day is missing
        await api.post("/parking/returns", CONTRACTOR, {"placeCode": "P-A02", "returnDate": month_end(last).isoformat(), "vehicles": 50, "amount": "1000"})
        assert (await api.get("/parking/lease-months", OFFICER, month=month))["toClose"]
        await api.post("/parking/lease-months", CONTRACTOR, {"placeCode": "P-A02", "month": month}, expect=403)
        m = (await api.post("/parking/lease-months", OFFICER, {"placeCode": "P-A02", "month": month}))["leaseBillNo"]
        owed = days * 1000 * d("0.40") * d("1.18")
        assert await api.due("LEASE", m, OFFICER) == owed
        await api.post("/parking/returns", CONTRACTOR, {"placeCode": "P-A02", "returnDate": last.isoformat(), "vehicles": 1, "amount": "1"}, expect=409)
        await api.pay_online("LEASE", m, 5000, CONTRACTOR)
        assert await api.due("LEASE", m, OFFICER) == owed - 5000
        await books_agree(api)
    run(steps)


def test_a_citizens_own_pages(run):  # UCH-FR-008, 012, 022
    async def steps(api):
        await api.post("/users/refresh", OFFICER)
        no = await api.shop("Citizen's Stores", mobile="9000000822")
        await api.post("/bills/run", OFFICER, {"period": today().isoformat()})
        await api.get(f"/mine/accounts/{no}", CITIZEN, expect=404)
        await api.post("/mine/link", CITIZEN, {"userNo": no, "mobile": "9000000999"}, expect=400)
        await api.post("/mine/link", CITIZEN, {"userNo": no, "mobile": "9000000822"})
        home = await api.get("/mine/home", CITIZEN)
        assert len(home["accounts"]) >= 2 and any(a["upin"] for a in home["accounts"])  # their property's account was there already
        assert any(w["refNo"] == no and d(w["amount"]) == 250 for w in home["waiting"])
        a = await api.get(f"/mine/accounts/{no}", CITIZEN)
        assert d(a["month"]["amount"]) == 250 and a["bills"][0]["billNo"] and a["concessionKinds"] == []
        mine = next(x for x in home["accounts"] if x["upin"] and x["categoryCode"] == "HOUSEHOLD")
        ask = {"userNo": mine["userNo"], "code": "BPL", "proofNo": "RC-9", "validFrom": today().isoformat(), "validTo": (today() + datetime.timedelta(days=200)).isoformat()}
        await api.post("/concessions", CITIZEN, ask, expect=400)  # with a scan
        await api.post("/concessions", CITIZEN, {**ask, "files": [await api.photo(CITIZEN)]})
        assert (await api.get(f"/mine/accounts/{mine['userNo']}", CITIZEN))["concessions"][0]["state"] == "ASKED"
        await api.get("/users", CITIZEN, expect=403)
        for what in ("bookings", "permits", "passes", "tickets", "pickups", "fines", "parking-fines", "committees"):
            await api.get(f"/mine/{what}", CITIZEN)
    run(steps)
