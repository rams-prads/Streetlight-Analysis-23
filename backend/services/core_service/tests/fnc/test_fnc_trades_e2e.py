"""Renewing with the year's papers, NOCs for establishments, and what Trade Licences learns from the register (SRS FNC-FR-005, 006, I-04)."""
import datetime

from fnc_kit import *  # noqa: F403
from app.db.trl_models import TrlEstablishment  # noqa: E402

T = "/api/v1/trl"


def test_a_noc_is_renewed_with_its_test_records_and_loses_no_days(run):
    async def scenario(api):
        f = Fire(api)
        a = await f.issued(lat=18.0801)
        no = a["appNo"]
        contract = {"contractor": "Suraksha Fire Services", "contractNo": "AMC/77", "contractTo": str(today() + datetime.timedelta(days=200)), "testedOn": str(today() - datetime.timedelta(days=30)), "papers": [await f.photo(no, CITIZEN)], "unchanged": True}
        await f.post(f"/applications/{no}/renew", CITIZEN, 409, **contract)                              # years to go
        ends = now() + datetime.timedelta(days=20)
        await change(FncApplication, FncApplication.app_no == no, valid_until=ends)
        await nightly_fire()
        await nightly_fire()
        sent = [m.once for m in await rows(FncMessage, FncMessage.template == "NOC_ENDING") if m.once.startswith(no)]
        assert len(sent) == len(set(sent)) == 1                                                             # told once, however often the job runs
        card = next(b for b in (await f.get("/mine", CITIZEN))["items"] if b["appNo"] == no)
        assert card["buildingNo"]
        await f.post(f"/applications/{no}/renew", CITIZEN, 400, **{**contract, "unchanged": False})
        await f.post(f"/applications/{no}/renew", CITIZEN, 400, **{**contract, "contractTo": str(today() - datetime.timedelta(days=1))})
        await f.post(f"/applications/{no}/renew", CITIZEN, 400, **{**contract, "testedOn": str(today() - datetime.timedelta(days=400))})
        await f.post(f"/applications/{no}/renew", CASHIER, 404, **contract)
        r = await f.post(f"/applications/{no}/renew", CITIZEN, **contract)
        assert r["kind"] == "RENEWAL" and r["renewal"]["fromAppNo"] == no
        await f.post(f"/applications/{no}/renew", CITIZEN, 409, **contract)
        await f.post(f"/applications/{r['appNo']}/pay", CITIZEN)
        await f.act(r["appNo"], "SCHEDULE", inspectionAt=on(1))
        await f.inspect(r["appNo"])
        done = await f.act(r["appNo"], "ISSUE", COMMISSIONER)
        until = datetime.datetime.fromisoformat(done["validUntil"].replace("Z", "")).date()
        assert (until - ends.date()).days >= 364                                                            # from the old last day, not from today
        same = (await f.get("/buildings", search="Test Residency"))["items"]
        assert [b["appNo"] for b in same if abs(b["latitude"] - 18.0801) < 1e-6] == [r["appNo"]]           # still one building
    run(scenario)


def test_an_establishment_is_told_if_it_needs_one_and_gets_it(run):
    async def scenario(api):
        f = Fire(api)
        choice = (await f.get("/setup", CITIZEN))["establishments"]
        kinds = choice["kinds"] if isinstance(choice, dict) else choice
        assert {"HOSTEL"} <= {k["code"] for k in kinds}
        yes = await f.get("/establishments/check", CITIZEN, kind="HOSTEL", beds=60, heightM=9, sqm=900)
        assert yes["needed"] and yes["why"]
        hostel = {**HOTEL, "kind": "ESTABLISHMENT", "buildingName": "Test Hostel", "lat": 18.0901, "establishment": {"kind": "HOSTEL", "part": "First and second floor", "beds": 60}}
        await f.post("/applications", CITIZEN, 400, **{k: v for k, v in hostel.items() if k != "establishment"})
        await f.post("/applications", CITIZEN, 400, **{**hostel, "establishment": {**hostel["establishment"], "licenceNo": "TL-999999"}})
        a = await f.issued(hostel)
        assert a["kind"] == "ESTABLISHMENT" and a["establishment"]["part"] == "First and second floor"
        b = await f.building(a["appNo"])
        assert b["part"] == "First and second floor" and b["noc"] == "VALID"
    run(scenario)


def test_trade_licences_reads_the_register(run):
    async def scenario(api):
        f = Fire(api)
        from app.api.v1.fnc import fire_state, fire_stop
        from app.db.session import AsyncSessionLocal
        a = await f.issued(lat=18.1001)
        number, no = a["certificateNo"], a["appNo"]

        async def state(n=number, **more):
            async with AsyncSessionLocal() as db:
                return await fire_state(db, "GWMC", n, **more)
        assert (await state())["state"] == "VALID" and not (await state())["stops"]
        assert ((await state("FN-2026-0001"))["state"], (await state("FN-2026-0001"))["stops"]) == ("UNKNOWN", False)
        await change(FncApplication, FncApplication.app_no == no, property_upin="TEST-FIRE-1")
        assert (await state(upin="TEST-FIRE-2"))["state"] == "OTHER_PLACE"
        await change(FncApplication, FncApplication.app_no == no, valid_until=now() - datetime.timedelta(days=3))
        assert (await state())["state"] == "ENDED" and (await state())["stops"]

        # a sealed building stops the renewal of the trade inside it, whatever its kind
        trade = (await rows(TrlEstablishment, TrlEstablishment.tenant_id == "GWMC", TrlEstablishment.status == "IN_FORCE"))[0]
        await change(FncBuilding, FncBuilding.app_no == no, licence_no=trade.licence_no, state="SEALED")
        async with AsyncSessionLocal() as db:
            assert "sealed" in await fire_stop(db, trade)
        await change(FncBuilding, FncBuilding.app_no == no, licence_no=None, state="OK")
        listed = await f.get("/trades", limit=100)
        assert listed["total"] == listed["counts"]["ALL"] and all(x["state"] != "VALID" for x in listed["items"])
        # what trades said they hold, against the register; a number it does not have is told apart from none given
        assert all(listed["counts"][k] >= 1 for k in ("NONE", "UNKNOWN", "ENDED", "VALID")), listed["counts"]
        assert all(x["number"] for x in (await f.get("/trades", view="UNKNOWN"))["items"]) and all(not x["number"] for x in (await f.get("/trades", view="NONE"))["items"])

        # one without a NOC goes on the register of buildings, filled in from its licence, and only once
        t = next(x for x in (await f.get("/trades", view="NONE", search="Lodge"))["items"] if not x["buildingNo"])
        assert t["occupancy"] == "HOTEL"
        new = dict(name=t["name"], address=t["address"], lat=17.9911, lng=79.6101, occupancy=t["occupancy"], heightM=9, floors=3, builtUpSqm=t["areaSqm"], occupants=40, ownerName=t["ownerName"], ownerMobile=t["ownerMobile"], licenceNo=t["licenceNo"])
        b = await f.post("/buildings", expect=201, **new)
        assert next(x for x in (await f.get("/trades", search=t["licenceNo"]))["items"])["buildingNo"] == b["buildingNo"]
        await f.post("/buildings", expect=409, **new)
        await f.get("/trades", CITIZEN, 403)
    run(scenario)
