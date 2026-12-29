"""A licence for part of a building, and every module told the same minute (SRS TRL-FR-002, 009, 011, 018): issued, changed, moved, given a floor, and closed."""
from trl_kit import *  # noqa: F401,F403

from app.db.ptx_models import PtxFloor, PtxProperty
from app.db.ptx_parcel_models import PtxSegment
from app.db.trl_models import TrlEstablishment, TrlLedger


async def parts(licence):
    return sorted(await rows(PtxSegment, PtxSegment.licence_no == licence), key=lambda s: s.segment_no)


def test_part_of_a_building_from_issue_to_closing(run):
    async def steps(api):
        setup = await api.get("/portal/setup", CITIZEN)
        assert {"ATM", "TOWER"} <= {k["code"] for k in setup["spotKinds"]} and setup["enterprise"]["kinds"] and "HAZARDOUS_WASTE" in {k["code"] for k in setup["registrationKinds"]}
        assert (await api.get("/portal/property", CITIZEN, number=RENTED))["floorNos"] == [0]
        # the part and its floor have to be said, and the floor must exist
        await api.apply("atm", kind="PART_AREA", expect=400)
        await api.apply("atm", kind="PART_AREA", spot={"kind": "ATM"}, expect=400)
        await api.apply("atm", kind="PART_AREA", spot={"kind": "ATM", "floorNo": 7}, expect=400)
        await api.apply("atm", kind="PART_AREA", spot={"kind": "SPACESHIP", "floorNo": 0}, expect=400)
        no = await api.licence("atm", kind="PART_AREA", spot={"kind": "ATM", "floorNo": 0}, areaSqft=60, tradeName="Corner bank ATM")
        told = await api.told(no)
        assert told["why"] == "ISSUED" and not told["waiting"] and told["PTX"]["state"] == "DONE" and set(told) >= {"PTX", "UCH", "WTR", "FNC"}
        place = await api.get(f"/establishments/{no}/place", OFFICER)
        assert place["spot"]["kindName"] == "ATM" and place["spot"]["where"] == "Ground floor"
        [part] = await parts(no)
        assert part.status == "ACTIVE" and int(part.area_sqft) == 60 and part.usage_code == "COMMERCIAL" and part.floor_no == 0
        seen = await api.get("/segments", REVENUE, base=X, search=no)
        assert seen["total"] == 1, "Property Tax's own list shows it"
        cert = await api.get(f"/establishments/{no}/certificate", OFFICER)
        assert cert["spot"]["where"] == "Ground floor"

        # a larger area replaces the part; the floors add up to what was built
        await api.change(no, kind="CHANGE", areaSqft=90)
        old, new = await parts(no)
        assert (old.status, new.status, int(new.area_sqft)) == ("ENDED", "ACTIVE", 90) and (await api.told(no))["why"] == "CHANGED"
        prop = (await rows(PtxProperty, PtxProperty.upin == RENTED))[0]
        floors = await rows(PtxFloor, PtxFloor.property_id == prop.id, PtxFloor.is_current.is_(True))
        assert sum(d(f.builtup_sqft) for f in floors) == 1600, "no area is lost or made up"

        # moved: the part ends in the old building and opens in the new one
        await api.change(no, kind="SHIFT", propertyNumber="GWMC-P-00000005", tenure="RENT", spot={"kind": "ATM", "floorNo": 0})
        assert (await api.told(no))["why"] == "MOVED"
        here = [s for s in await parts(no) if s.status == "ACTIVE"]
        moved_to = (await rows(PtxProperty, PtxProperty.upin == "GWMC-P-00000005"))[0]
        assert [s.property_id for s in here] == [moved_to.id]

        # closed: nothing of it stays taxed, and the waste charge ends
        await api.change(no, kind="SURRENDER")
        told = await api.told(no)
        assert told["why"] == "CLOSED" and "ended" in told["PTX"]["text"] and not [s for s in await parts(no) if s.status == "ACTIVE"]
        assert told["UCH"]["state"] == "NONE" or "closed" in told["UCH"]["text"]
        master = await api.get("/master", OFFICER, licenceNo=no)
        assert master["items"][0]["status"] == "CLOSED" and master["items"][0]["upin"] == "GWMC-P-00000005"
        assert (await api.get("/master", OFFICER, live=True, search=no))["total"] == 0
        await api.get("/master", CITIZEN, expect=403)
    run(steps)


def test_a_floor_that_is_missing_waits_for_the_officer(run):
    async def steps(api):
        prop = (await rows(PtxProperty, PtxProperty.upin == "GWMC-P-00000009"))[0]
        base = (await rows(PtxFloor, PtxFloor.property_id == prop.id, PtxFloor.is_current.is_(True)))[0]
        async with AsyncSessionLocal() as db:
            values = {c.name: getattr(base, c.name) for c in PtxFloor.__table__.columns if c.name not in ("id", "floor_no")}
            db.add(PtxFloor(**values, floor_no=1))
            await db.commit()
        no = await api.licence("kirana", propertyNumber="GWMC-P-00000009", areaSqft=300, tradeName="Two floor shop")
        told = await api.told(no)
        assert told["waiting"] and told["PTX"]["state"] == "WAIT" and "which floor" in told["PTX"]["text"]
        waiting = await api.get("/publications", OFFICER, waiting=True, limit=100)
        assert no in [p["licenceNo"] for p in waiting["items"]] and waiting["canManage"]
        # tonight's try changes nothing while the floor is unknown
        before = (await api.get("/publications", OFFICER, licenceNo=no))["total"]
        await api.post("/jobs/daily", OFFICER)
        assert (await api.get("/publications", OFFICER, licenceNo=no))["total"] == before
        await api.post(f"/establishments/{no}/place", INSPECTOR, {"kind": "WHOLE", "floorNo": 9}, expect=(400, 403))
        await api.post(f"/establishments/{no}/place", OFFICER, {"kind": "WHOLE", "floorNo": 9}, expect=400)
        done = await api.post(f"/establishments/{no}/place", OFFICER, {"kind": "WHOLE", "floorNo": 1})
        assert "opened" in done["message"] and not done["publication"]["waiting"]
        assert no not in [p["licenceNo"] for p in (await api.get("/publications", OFFICER, waiting=True, limit=100))["items"]]
        again = await api.post(f"/establishments/{no}/publish", OFFICER)
        assert len([s for s in await parts(no) if s.status == "ACTIVE"]) == 1, "told twice, taxed once"
        assert next(r for r in again["publication"]["results"] if r["module"] == "PTX")["state"] == "NONE"
        await api.post(f"/establishments/{no}/publish", COMMISSIONER, expect=(200, 403))
    run(steps)


def test_a_tower_pays_gst_to_the_paisa_and_finance_takes_it(run):
    async def steps(api):
        q = await api.get("/portal/quote", CITIZEN, kind="PART_AREA", categoryId=await api.trade("atm"), area=333, width=30, spot="TOWER")
        assert q["gstPercent"] == 18 and d(q["gst"]) == (d(q["fee"]) * 18 / 100).quantize(d("0.01")) and d(q["toPay"]) == d(q["fee"]) + d(q["gst"])
        plain = await api.get("/portal/quote", CITIZEN, kind="PART_AREA", categoryId=await api.trade("atm"), area=333, width=30, spot="ATM")
        assert plain["gst"] == 0 and plain["fee"] == q["fee"]
        a = await api.apply("atm", kind="PART_AREA", spot={"kind": "TOWER"}, areaSqft=333, propertyNumber="GWMC-P-00000007", tradeName="Roof tower")
        sheet = await api.get(f"/applications/{a['applicationNo']}", OFFICER)
        assert d(sheet["toPay"]) == d(q["toPay"]) and sheet["spot"]["where"] == "On the roof"
        await api.approve(a["applicationNo"])
        paid = await api.pay(a["applicationNo"])
        assert d(paid["amount"]) == d(q["toPay"])
        est = (await rows(TrlEstablishment, TrlEstablishment.licence_no == paid["licenceNo"]))[0]
        ledger = await rows(TrlLedger, TrlLedger.establishment_id == est.id)
        assert sum(d(x.amount) for x in ledger) == 0 and sum(d(x.amount) for x in ledger if x.component == "GST" and x.txn_type == "DEMAND") == d(q["gst"])
        [part] = await parts(paid["licenceNo"])
        assert part.kind == "ROOFTOP" and part.rooftop_type == "MOBILE_TOWER"
        await books_agree(api)
    run(steps)


def test_water_lists_trades_on_home_connections(run):
    async def steps(api):
        out = await api.get("/trade-checks", COMMISSIONER, base=W)
        assert out["total"] >= 1 and all(r["licenceNo"] and r["consumerNo"] for r in out["items"])
        assert (await api.get("/trade-checks", COMMISSIONER, base=W, search="no such trade"))["total"] == 0
    run(steps)
