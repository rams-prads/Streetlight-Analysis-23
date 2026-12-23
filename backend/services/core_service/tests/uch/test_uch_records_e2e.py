"""
End-to-end tests of what the module keeps and shares: accounts that open with an approval in another module (SRS UCH-FR-001), a booking that knows of road events
near it (UCH-FR-017, 019), and who did what, the messages sent and the story of each record (SRS section 5).

Run from backend/services/core_service:
    python -m pytest tests/uch/test_uch_records_e2e.py -q
"""
import datetime

from uch_kit import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, LICENSING, OFFICER, SWEEPER, T, books_agree, key, on, rows, run, today  # noqa: F401
from app.db.ptx_models import PtxProperty
from app.db.trl_models import TrlEstablishment
from app.db.uch_models import UchUser

P = "/api/v1/ptx"


async def account_of(source, source_id):
    found = await rows(UchUser, UchUser.source == source, UchUser.source_id == source_id)
    return found[0] if found else None


async def demolish(api, upin):
    """Property Tax's own steps, to the approval."""
    body = {"appType": "DEMOLITION", "upin": upin, "consent": True, "effectiveFrom": (today() - datetime.timedelta(days=2)).isoformat(), "reason": "Building pulled down", "documents": ["demolition-permission", "site-photo"]}
    no = (await api.post("/cases", OFFICER, body, base=P))["applicationNo"]
    for remark in ("Permission verified", "Site visited: plot is clear", "Approved"):
        done = await api.post(f"/cases/{no}/actions", OFFICER, {"action": "COMPLETE_STEP", "remark": remark}, base=P)
    assert done["status"] == "COMPLETED", done


async def plain_homes():
    """Homes with an account and no trade in them."""
    traded = {e.ptx_property_id for e in await rows(TrlEstablishment)}
    users = [u for u in await rows(UchUser, UchUser.source == "PROPERTY", UchUser.category_code == "HOUSEHOLD", UchUser.status == "ACTIVE") if u.property_id not in traded]
    props = {p.id: p for p in await rows(PtxProperty, PtxProperty.status == "ACTIVE", PtxProperty.property_type != "VACANT_LAND")}
    return [(u, props[u.property_id]) for u in sorted(users, key=lambda x: x.user_no) if u.property_id in props]


def test_an_account_follows_an_approval_at_once(run, monkeypatch):  # UCH-FR-001
    async def steps(api):
        await api.post("/users/refresh", OFFICER)
        others = {u.user_no: (u.status, u.category_code) for u in await rows(UchUser)}
        (gone, prop), (kept, second) = (await plain_homes())[:2]
        await demolish(api, prop.upin)
        assert (await account_of("PROPERTY", gone.source_id)).status == "CLOSED"
        after = {u.user_no: (u.status, u.category_code) for u in await rows(UchUser)}
        assert {no for no in others if after[no] != others[no]} == {gone.user_no}  # nobody else's account moved

        # a new building: the account is there when the officer approves it
        ward = (await api.wards())[14]
        floors = [{"floorNo": 0, "usageCode": "RESIDENTIAL", "constructionCode": "RCC", "builtupSqft": 1000}]
        no = (await api.post("/cases", OFFICER, {"appType": "NEW_ASSESSMENT", "channel": "COUNTER", "consent": True, "applicantName": "P. Sravani", "mobileNumber": "9100000701",
                                                  "property": {"wardId": ward, "doorNo": "2-9-78", "address": "2-9-78, New Colony", "siteAreaSqyd": 180, "constructionYear": 2025, "latitude": 17.9821, "longitude": 79.5990},
                                                  "floors": floors, "owners": [{"fullName": "P. Sravani", "mobileNumber": "9100000701", "aadhaarNumber": "123412341234"}], "documents": ["doc-ref-1"]}, base=P))["applicationNo"]
        await api.post(f"/cases/{no}/actions", OFFICER, {"action": "COMPLETE_STEP", "remark": "Documents in order"}, base=P)
        await api.post(f"/cases/{no}/actions", OFFICER, {"action": "COMPLETE_STEP", "remark": "Measured", "floors": floors, "photoRefs": ["photo-1"], "latitude": 17.9821, "longitude": 79.5990}, base=P)
        done = await api.post(f"/cases/{no}/actions", OFFICER, {"action": "COMPLETE_STEP", "remark": "Approved as measured"}, base=P)
        built = (await rows(PtxProperty, PtxProperty.upin == done["upin"]))[0]
        fresh = await rows(UchUser, UchUser.property_id == built.id)
        assert [(u.source, u.category_code, u.status) for u in fresh] == [("PROPERTY", "HOUSEHOLD", "ACTIVE")]

        # a licence: paid, issued, and on the waste charge register in the same step
        home = next(p for p in (await api.get("/portal/properties", CITIZEN, base=T))["items"])
        trade = next(t for t in (await api.get("/portal/trades", CITIZEN, limit=100, base=T))["items"] if t["code"] == "kirana")
        r = await api.c.post(T + "/portal/uploads", headers=await api._head(CITIZEN), files={"file": ("p.pdf", b"%PDF-1.4 paper", "application/pdf")})
        papers = [{"name": n, "ref": r.json()["ref"], "code": c} for c, n in (("PHOTO_ID", "Photo ID"), ("SITE_PHOTO", "Photo of the shop"), ("OWNER_NOC", "Owner's consent"), ("CONSTITUTION_PROOF", "Deed"))]
        made = (await api.post("/portal/applications", CITIZEN, {"kind": "NEW", "mobile": "9100000701", "declarations": ["1", "2", "3", "4"], "registrations": [], "constitution": "INDIVIDUAL", "documents": papers, "categoryId": trade["id"],
                                                                "tradeName": "Venkateswara Corner Shop", "propertyNumber": home["upin"], "tenure": "OWN", "areaSqft": 180, "roadWidthFt": 24}, base=T))["application"]
        if made["status"] == "WITH_DESK":  # a trade on a narrow road is looked at first
            await api.post(f"/applications/{made['applicationNo']}/decide", LICENSING, {"decision": "APPROVE"}, base=T)
        paid = await api.post(f"/portal/applications/{made['applicationNo']}/pay", CITIZEN, {"mode": "UPI", "idempotencyKey": key()}, base=T)
        est = (await rows(TrlEstablishment, TrlEstablishment.licence_no == paid["licenceNo"]))[0]
        shop = await account_of("TRADE", est.id)
        assert shop.status == "ACTIVE" and shop.name == "Venkateswara Corner Shop"

        # and closed when the licensing officer accepts that it has shut
        shut = next(a for a in (await api.get("/applications", LICENSING, status="WITH_DESK", limit=100, base=T))["items"] if a["kind"] == "SURRENDER")
        est = (await rows(TrlEstablishment, TrlEstablishment.licence_no == shut["licenceNo"]))[0]
        assert (await account_of("TRADE", est.id)).status == "ACTIVE"
        await api.post(f"/applications/{shut['applicationNo']}/decide", LICENSING, {"decision": "APPROVE"}, base=T)
        assert (await account_of("TRADE", est.id)).status == "CLOSED"

        # nothing is left for the nightly run
        again = await api.post("/users/refresh", OFFICER)
        assert (again["opened"], again["closed"]) == (0, 0), again

        # if this module fails, Property Tax's approval stands and the nightly run does the rest
        from app.api.v1.uch import users

        async def broken(*a, **k):
            raise RuntimeError("no luck")
        with monkeypatch.context() as m:
            m.setattr(users, "sync_users", broken)
            await demolish(api, second.upin)
        assert (await rows(PtxProperty, PtxProperty.id == second.id))[0].status != "ACTIVE"
        assert (await account_of("PROPERTY", kept.source_id)).status == "ACTIVE"
        assert (await api.post("/users/refresh", OFFICER))["closed"] == 1
        await books_agree(api)
    run(steps)


def test_a_booking_knows_of_a_procession(run):  # UCH-FR-017, UCH-FR-019
    async def steps(api):
        hall = next(s for s in (await api.get("/spaces", OFFICER, limit=100))["items"] if s["code"] == "HAL-35")
        at = (hall["longitude"], hall["latitude"])
        route = {"type": "LineString", "coordinates": [[at[0] - 0.002, at[1] + 0.0002], [at[0] + 0.002, at[1] + 0.0002]]}
        ask = {"spaceCode": "HAL-35", "purpose": "FAMILY", "startsAt": on(25, 9), "endsAt": on(25, 21)}
        assert (await api.post("/bookings/price", CITIZEN, ask))["warnings"] == []
        march = {"kind": "PROCESSION", "wardId": (await api.wards())[35], "geometry": route, "crowd": 200, "startsAt": on(25, 16), "endsAt": on(25, 20), "title": "Goddess procession", "organiser": "Temple committee", "mobile": "9000000815",
                 "place": "Main road", "agrees": True}
        no = (await api.post("/events", CITIZEN, march))["eventNo"]
        said = await api.post("/bookings/price", CITIZEN, ask)
        assert said["free"] and len(said["warnings"]) == 1 and "Goddess" not in said["warnings"][0]  # still free; not told whose it is
        assert (await api.post("/bookings/price", CITIZEN, {**ask, "startsAt": on(26, 9), "endsAt": on(26, 21)}))["warnings"] == []
        booking = (await api.post("/bookings", CITIZEN, {**ask, "title": "Naming ceremony", "organiser": "K. Rao", "mobile": "9000000813", "guests": 100, "agrees": True}))["bookingNo"]
        seen = (await api.get(f"/bookings/{booking}", OFFICER))["clashes"]
        assert [x["number"] for x in seen] == [no] and "Goddess procession" in seen[0]["text"] and not seen[0]["serious"]
        assert [x["number"] for x in (await api.get(f"/bookings/{booking}", CITIZEN))["clashes"]] == [None]
        await api.post(f"/bookings/{booking}/decide", OFFICER, {"approve": True})  # a warning, not a refusal
        await api.post(f"/events/{no}/cancel", CITIZEN, {"reason": "Rain is expected"})
        assert (await api.get(f"/bookings/{booking}", OFFICER))["clashes"] == []
    run(steps)


def test_who_did_what(run):  # SRS section 5: every record shows its history
    async def steps(api):
        for user in (CASHIER, SWEEPER, CITIZEN, INSPECTOR):
            await api.get("/activity", user, expect=403)
            await api.get("/messages", user, expect=403)
        no = await api.shop("History Stores", months_ago=1)
        await api.post("/bills/run", OFFICER, {"period": today().isoformat()})
        receipt = (await api.pay("USER", no, 100))["receiptNo"]
        log = await api.get("/activity", COMMISSIONER, search=receipt)
        assert log["total"] == 1 and log["items"][0]["text"] == f"Took ₹100 for account {no}, receipt {receipt}" and log["items"][0]["page"] == "accounts" and log["items"][0]["area"] == "MONEY"
        assert log["items"][0]["actor"] == CASHIER
        everything = await api.get("/activity", OFFICER, limit=2)
        assert len(everything["items"]) == 2 < everything["total"]
        second = await api.get("/activity", OFFICER, skip=2, limit=2)
        assert not {x["id"] for x in second["items"]} & {x["id"] for x in everything["items"]}
        money = await api.get("/activity", OFFICER, area="MONEY", limit=100)
        assert money["items"] and {x["area"] for x in money["items"]} == {"MONEY"}
        assert (await api.get("/activity", OFFICER, search="opened account"))["total"] >= 1  # by what was done
        assert (await api.get("/activity", OFFICER, until=(today() - datetime.timedelta(days=1)).isoformat()))["total"] == 0
        assert (await api.get("/activity", OFFICER, since=today().isoformat(), until=today().isoformat()))["total"] == everything["total"]
        await api.get("/activity", OFFICER, since=today().isoformat(), until=(today() - datetime.timedelta(days=1)).isoformat(), expect=400)
        await api.get("/activity", OFFICER, area="NOPE", expect=400)
        assert all("_" not in x["text"] for x in (await api.get("/activity", OFFICER, limit=100))["items"])  # words, not codes

        sent = await api.get("/messages", OFFICER, search=no)
        assert sent["total"] == sum(sent["counts"].values()) >= 1 and receipt in " ".join(x["text"] for x in sent["items"]) and "Receipt" in {x["kindText"] for x in sent["items"]}
        assert (await api.get("/messages", OFFICER, search=no, state="NO_NUMBER"))["total"] == sent["counts"]["NO_NUMBER"]
        await api.get("/messages", OFFICER, state="NOPE", expect=400)

        # one record's own story, for those who may open the record
        story = await api.get("/history/receipts", CASHIER, no=receipt)
        assert story["items"] and receipt in story["items"][0]["text"]
        await api.get("/history/receipts", SWEEPER, no="NOPE-1", expect=404)
        await api.get("/history/nothing", OFFICER, no="X", expect=404)
        await api.get("/history/changes", SWEEPER, no="X", expect=403)
        pickup = {"kind": "DEBRIS", "name": "R. Srinivas", "mobile": "9000000812", "address": "House 4, main road", "wardId": (await api.wards())[22], "quantity": "3", "pickupOn": (today() + datetime.timedelta(days=2)).isoformat()}
        pick = (await api.post("/pickups", CITIZEN, pickup))["pickupNo"]
        assert (await api.get("/history/pickups", OFFICER, no=pick))["items"]
        await api.get("/history/pickups", SWEEPER, no=pick, expect=(403, 404))  # another ward's
        # every kind of record a list shows has a story to tell, or none without failing
        for kind, path, field in (("fines", "/fines", "fineNo"), ("tickets", "/parking/tickets", "ticketNo"), ("parking", "/parking/places", "code"), ("differences", "/mismatches", "id"), ("concessions", "/concessions", "concessionNo")):
            for x in (await api.get(path, OFFICER, limit=1))["items"]:
                assert "items" in await api.get(f"/history/{kind}", OFFICER, no=x[field])
    run(steps)
