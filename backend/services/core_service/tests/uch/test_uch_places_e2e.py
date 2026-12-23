"""
End-to-end tests of fines, pickups, street vending, bookings and road permits (SRS UCH-FR-009, 010, 016, 017, 019 and 020), one test per process, against a fresh database.

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_places_e2e.py -q
"""
import datetime

from uch_kit import CASHIER, CITIZEN, COMMISSIONER, F, ACCOUNTS, INSPECTOR, LICENSING, OFFICER, SWEEPER, T, books_agree, change, d, now, on, rows, run, today  # noqa: F401
from app.db.uch_seed import _off

W14 = dict(zip(("longitude", "latitude"), _off(14, 0, 0)))


def test_a_spot_fine(run):  # UCH-FR-009
    async def steps(api):
        photo = await api.photo(SWEEPER)
        fine = {"offenceCode": "LITTER", "name": "K. Suresh", "mobile": "9000000811", "place": "Market gate", "photoRef": photo, **W14}
        await api.post("/fines", SWEEPER, {**fine, "photoRef": "0" * 32 + ".png"}, expect=400)
        await api.post("/fines", SWEEPER, {k: v for k, v in fine.items() if k != "mobile"}, expect=422)
        await api.post("/fines", CASHIER, fine, expect=403)
        amounts = []
        for _ in range(4):
            assert d((await api.get("/fines/amount", SWEEPER, offence="LITTER", mobile="9000000811"))["amount"]) == [100, 200, 500, 500][len(amounts)]
            x = await api.post("/fines", SWEEPER, fine)
            amounts.append(d(x["amount"]))
        assert amounts == [100, 200, 500, 500] and x["times"] == 4
        assert (await api.get("/fines/repeat", INSPECTOR))["items"][0]["fines"] == 4
        await api.pay("FINE", x["fineNo"], 100, SWEEPER, expect=400)  # all of it or nothing
        await api.pay("FINE", x["fineNo"], 500, SWEEPER)
        assert (await api.get(f"/fines/{x['fineNo']}", INSPECTOR))["state"] == "PAID"
        # one not paid goes on the shop's account once its last day has gone
        no = await api.shop("Fined Stores", ward=14)
        y = await api.post("/fines", INSPECTOR, {**fine, "offenceCode": "PLASTIC", "userNo": no})
        from app.db.uch_models import UchFine
        await change(UchFine, UchFine.fine_no == y["fineNo"], pay_by=today() - datetime.timedelta(days=1))
        await api.post("/jobs/daily", OFFICER)
        assert (await api.get(f"/fines/{y['fineNo']}", INSPECTOR))["state"] == "ADDED" and await api.due("USER", no) == 500
        await books_agree(api)
    run(steps)


def test_waste_fetched_once(run):  # UCH-FR-010
    async def steps(api):
        ward = (await api.wards())[14]
        body = {"kind": "DEBRIS", "name": "R. Srinivas", "mobile": "9000000812", "address": "House 4, main road", "wardId": ward, "quantity": "3", "pickupOn": (today() + datetime.timedelta(days=2)).isoformat()}
        price = await api.get("/pickups/price", CITIZEN, kind="DEBRIS", quantity=3)
        assert d(price["total"]) == 500 + 3 * 300
        await api.post("/pickups", CITIZEN, {**body, "pickupOn": today().isoformat()}, expect=400)
        no = (await api.post("/pickups", CITIZEN, body))["pickupNo"]
        done = {"vehicle": "TS03T1234", "actualQuantity": "3", "photoRef": await api.photo(SWEEPER)}
        await api.post(f"/pickups/{no}/done", SWEEPER, done, expect=400)  # not paid
        await api.pay_online("PICKUP", no, price["total"])
        await api.post(f"/pickups/{no}/done", SWEEPER, done)
        assert (await api.get("/mine/pickups", CITIZEN))["items"][0]["state"] == "DONE"
        no = (await api.post("/pickups", CITIZEN, body))["pickupNo"]
        await api.pay_online("PICKUP", no, price["total"])
        assert "1400" in (await api.post(f"/pickups/{no}/cancel", CITIZEN, {"reason": "Work put off"}))["message"].replace(",", "")
        await books_agree(api)
    run(steps)


def test_vending_fees(run):  # UCH-FR-016
    async def steps(api):
        await api.post("/users/refresh", OFFICER)
        day = (await api.get("/vending", OFFICER, how="DAILY"))["items"][0]
        got = await api.post("/vending/today", CASHIER, {"userNo": day["userNo"], "mode": "CASH"})
        assert d(got["amount"]) == d(day["fee"]) and (await api.get("/vending", OFFICER, search=day["userNo"]))["items"][0]["paidToday"]
        await api.post("/vending/today", CASHIER, {"userNo": day["userNo"], "mode": "CASH"}, expect=409)
        await api.post("/bills/run", OFFICER, {"period": today().isoformat()})
        month = (await api.get("/vending", OFFICER, how="MONTHLY"))["items"][0]
        await api.post("/vending/today", CASHIER, {"userNo": month["userNo"], "mode": "CASH"}, expect=400)
        assert d(month["due"]) > 0
        # a certificate is not renewed while fees are owed
        from app.api.v1.uch.vendors import renewal_block
        from app.db.session import AsyncSessionLocal
        from app.db.uch_models import UchUser
        u = (await rows(UchUser, UchUser.user_no == month["userNo"]))[0]
        async with AsyncSessionLocal() as db:
            assert month["userNo"] in await renewal_block(db, "GWMC", u.source_id)
        await api.pay("USER", month["userNo"], month["due"])
        async with AsyncSessionLocal() as db:
            assert await renewal_block(db, "GWMC", u.source_id) is None
        await books_agree(api)
    run(steps)


def test_booking_a_hall(run):  # UCH-FR-017, UCH-FR-020
    async def steps(api):
        ask = {"spaceCode": "HAL-35", "purpose": "FAMILY", "startsAt": on(12, 9), "endsAt": on(12, 21)}
        p = await api.post("/bookings/price", CITIZEN, ask)
        assert p["free"] and (d(p["charge"]), d(p["cleaning"]), d(p["gst"]), d(p["deposit"])) == (6000, 800, d("1224.00"), 5000)  # the day is cheaper than 12 hours
        form = {**ask, "title": "Naming ceremony", "organiser": "K. Rao", "mobile": "9000000813", "guests": 350, "agrees": True}
        await api.post("/bookings", CITIZEN, {**form, "agrees": False}, expect=400)
        await api.post("/bookings", CITIZEN, {**form, "guests": 900}, expect=400)
        await api.post("/bookings", CITIZEN, {**form, "startsAt": on(12, 5)}, expect=400)  # before it opens
        no = (await api.post("/bookings", CITIZEN, form))["bookingNo"]
        assert not (await api.post("/bookings/price", CITIZEN, ask))["free"]
        await api.post("/bookings", CITIZEN, form, expect=409)
        await api.post(f"/bookings/{no}/decide", OFFICER, {"approve": True}, expect=400)  # a crowd of 350 needs the police
        await api.post(f"/bookings/{no}/police", CITIZEN, {"policeNo": "PS/77/26"})
        await api.post(f"/bookings/{no}/decide", OFFICER, {"approve": True})
        await api.pay("BOOKING", no, 1000, expect=400)
        await api.pay_online("BOOKING", no, p["total"])
        b = await api.get(f"/bookings/{no}", CITIZEN)
        assert b["state"] == "BOOKED" and b["refundPercent"] == 100
        assert [x["held"] for x in (await api.get("/fin/deposits/bookings", ACCOUNTS, search=no, base=F))["items"]] == [5000.0]
        assert (await api.get("/pickups", OFFICER, search="Naming ceremony"))["total"] + (await api.get("/pickups", OFFICER, search="K. Rao"))["total"] >= 1
        taken = (await api.get("/spaces/HAL-35", CITIZEN, month=(today() + datetime.timedelta(days=12)).isoformat()))["taken"]
        assert taken and "title" not in taken[0]  # a citizen sees that it is taken, not by whom
        # over: damage comes out of the deposit
        from app.db.uch_place_models import UchBooking
        shots = [await api.photo(INSPECTOR)]
        await api.post(f"/bookings/{no}/inspect", INSPECTOR, {"damage": "1500", "note": "Two chairs broken", "photos": shots}, expect=400)
        await change(UchBooking, UchBooking.booking_no == no, starts_at=now() - datetime.timedelta(hours=14), ends_at=now() - datetime.timedelta(hours=2))
        said = await api.post(f"/bookings/{no}/inspect", INSPECTOR, {"damage": "1500", "note": "Two chairs broken", "photos": shots})
        assert "3500" in said["message"].replace(",", "")
        # cancelled five days before: half of the charge and all of the deposit come back
        no = (await api.post("/bookings", CITIZEN, {**form, "startsAt": on(5, 9), "endsAt": on(5, 21), "guests": 100}))["bookingNo"]
        await api.post(f"/bookings/{no}/decide", OFFICER, {"approve": True})
        await api.pay_online("BOOKING", no, p["total"])
        said = await api.post(f"/bookings/{no}/cancel", CITIZEN, {"reason": "Function put off"})
        assert str(5000 + (6000 + 800 + 1224) // 2) in said["message"].replace(",", "")
        # agreed, not paid in time: the hall is free again
        no = (await api.post("/bookings", CITIZEN, {**form, "startsAt": on(20, 9), "endsAt": on(20, 12), "guests": 100}))["bookingNo"]
        await api.post(f"/bookings/{no}/decide", OFFICER, {"approve": True})
        await change(UchBooking, UchBooking.booking_no == no, pay_by=now() - datetime.timedelta(hours=1))
        await api.post("/jobs/daily", OFFICER)
        assert (await api.get(f"/bookings/{no}", CITIZEN))["state"] == "CANCELLED"
        # two groups share the park, a third does not fit
        month = f"{today().replace(day=28) + datetime.timedelta(days=10):%Y-%m}"
        group = {"spaceCode": "PRK-14", "purpose": "FITNESS", "passMonth": month, "weekdays": [1, 3], "fromTime": "06:00", "toTime": "07:00", "sharePercent": 50, "title": "Yoga group", "organiser": "Yoga group", "mobile": "9000000814", "guests": 30, "agrees": True}
        for expect in (201, 201, 409):
            await api.post("/bookings", CITIZEN, group, expect=expect)
        await books_agree(api)
    run(steps)


def test_a_procession_and_a_pandal(run):  # UCH-FR-019, UCH-FR-020
    async def steps(api):
        ward = (await api.wards())[35]
        site = {"type": "Polygon", "coordinates": [[_off(35, *p) for p in ((60, 40), (80, 40), (80, 50), (60, 50), (60, 40))]]}
        route = {"type": "LineString", "coordinates": [_off(35, *p) for p in ((-200, 20), (200, 45))]}
        permit = (await api.post("/committees", CITIZEN, {"name": "Ganesh Samithi", "contact": "B. Raju", "mobile": "9000000815", "kind": "PANDAL", "wardId": ward, "place": "Near the temple", "geometry": site, "years": 5}))["permitNo"]
        await api.post(f"/committees/{permit}/decide", OFFICER, {"approve": True}, expect=400)  # nobody looked at the site
        await api.post(f"/committees/{permit}/decide", OFFICER, {"approve": True, "siteCheckedOn": today().isoformat()})
        ask = {"kind": "PANDAL", "wardId": ward, "geometry": site, "crowd": 300, "startsAt": on(15, 6), "endsAt": on(17, 22)}
        c = await api.post("/events/check", CITIZEN, ask)
        assert d(c["fee"]) == 300 + 3 * 100 + round(c["sizeSqm"] * 2) and d(c["concession"]) * 2 == d(c["fee"]) or abs(d(c["concession"]) * 2 - d(c["fee"])) <= 1
        assert set(c["nocs"]) == {"Police", "Traffic police", "Fire department"}
        form = {**ask, "title": "Festival pandal", "organiser": "Ganesh Samithi", "mobile": "9000000815", "place": "Near the temple", "permitNo": permit, "agrees": True}
        await api.post("/events", CITIZEN, {**form, "startsAt": on(3, 6)}, expect=400)  # too late to ask
        no = (await api.post("/events", CITIZEN, form))["eventNo"]
        await api.post(f"/events/{no}/decide", COMMISSIONER, {"approve": True}, expect=400)
        for code in ("POLICE", "TRAFFIC", "FIRE"):
            await api.post(f"/events/{no}/noc", OFFICER, {"code": code, "given": True, "no": f"{code}/1"})
        await api.post(f"/events/{no}/decide", COMMISSIONER, {"approve": True})
        e = await api.get(f"/events/{no}", CITIZEN)
        await api.pay_online("EVENT", no, e["due"])
        e = await api.get(f"/events/{no}", OFFICER)
        assert e["state"] == "PERMITTED" and e["permitCode"] and {o["department"] for o in e["orders"]} == {"SANITATION", "LIGHTING", "WATER"}
        assert (await api.get("/public/verify", CITIZEN, no=no, code=e["permitCode"]))["genuine"]
        order = next(o for o in e["orders"] if o["department"] == "SANITATION")
        await api.post(f"/orders/{order['orderNo']}/done", INSPECTOR, {"note": "Bins placed"})

        # a procession past the pandal on the same evening clashes, and the officer has to say why
        march = {**form, "kind": "PROCESSION", "geometry": route, "startsAt": on(16, 16), "endsAt": on(16, 21), "title": "Goddess procession", "permitNo": None, "crowd": 900}
        c = await api.post("/events/check", OFFICER, {k: march[k] for k in ask})
        assert any(x["serious"] and x["number"] == no for x in c["clashes"]) and "Fire department" in c["nocs"]  # more than 500 people
        two = (await api.post("/events", CITIZEN, march))["eventNo"]
        for code in ("POLICE", "TRAFFIC", "FIRE"):
            await api.post(f"/events/{two}/noc", OFFICER, {"code": code, "given": True, "no": f"{code}/2"})
        await api.post(f"/events/{two}/decide", COMMISSIONER, {"approve": True}, expect=409)
        await api.post(f"/events/{two}/decide", COMMISSIONER, {"approve": True, "overClashes": True, "note": "The police will hold one lane"})
        await api.post(f"/events/{two}/cancel", CITIZEN, {"reason": "Rain is expected"})

        # over: damage beyond the deposit becomes a case, and is still paid on the permit's number
        from app.db.uch_place_models import UchRoadEvent
        await change(UchRoadEvent, UchRoadEvent.event_no == no, starts_at=now() - datetime.timedelta(days=2), ends_at=now() - datetime.timedelta(hours=2))
        said = await api.post(f"/events/{no}/inspect", INSPECTOR, {"damage": "7000", "note": "Footpath tiles broken", "photos": [await api.photo(INSPECTOR)]})
        assert "2000" in said["message"].replace(",", "") and (await api.get("/cases", OFFICER, kind="DAMAGE"))["total"] == 1
        await api.pay("EVENT", no, 2000)
        case = (await api.get("/cases", OFFICER, kind="DAMAGE"))["items"][0]["caseNo"]
        await api.post(f"/cases/{case}/close", OFFICER, {"outcome": "RECOVERED", "note": "Paid at the counter"})
        await books_agree(api)
    run(steps)
