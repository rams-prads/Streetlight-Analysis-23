"""Who owns the land, who may sign, the owner's undertakings, and buildings that RERA has to know of (SRS BPM-FR-004, BPM-FR-007)."""
from bpm_kit import *  # noqa: F401,F403
from bpm_kit import AGENCY, B, BLOCK, CITIZEN, ENGINEER, HOUSE, PLANNER, REVENUE, STRUCTURAL, X, act, applied, change, inspected, promised, rows, signed, today
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmDetail
from app.db.ptx_models import PtxParty, PtxProperty

ARCHITECT = "TS/ARCH/2214"


def fact(a, code):
    return next(f for f in (a["site"]["facts"] if "site" in a else a["facts"]) if f["code"] == code)


def test_the_records_are_asked_and_the_owner_signs(run):
    async def steps(api):
        prop = (await rows(PtxProperty, PtxProperty.upin == "GWMC-P-00000010"))[0]
        owner = (await rows(PtxParty, PtxParty.property_id == prop.id, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))[0].full_name
        body = {**HOUSE, "landNo": prop.upin, "projectName": "On record"}
        # somebody else's name: it says so, never whose land it is, and does not refuse
        other = await api.post("/preview", CITIZEN, body, 200, base=B)
        assert fact(other, "OWNER")["state"] == "ASK" and owner not in str(other)
        mine = await api.post("/preview", CITIZEN, {**body, "applicantName": owner}, 200, base=B)
        assert fact(mine, "OWNER")["state"] == "YES" and prop.upin in fact(mine, "LAND")["text"]

        # a licence that ran out, or is suspended, stops the application; one nobody knows is looked at
        for licence in ("TS/ENG/0231", "TS/ARCH/1502"):
            r = await api.post("/applications", CITIZEN, {**body, "architectName": "X", "architectLicence": licence}, 422, base=B)
            assert "licence" in r["detail"]
        assert fact(await api.post("/preview", CITIZEN, {**body, "architectLicence": "XX/99"}, 200, base=B), "PROFESSIONAL")["state"] == "ASK"
        seen = await api.get("/professionals/check", CITIZEN, base=B, licence=ARCHITECT.lower())
        assert seen["found"] and seen["name"] == "S. Kavitha" and "mobile" not in seen

        a = await api.post("/applications", CITIZEN, {**body, "applicantName": owner, "architectName": "S. Kavitha", "architectLicence": ARCHITECT}, base=B)
        no = a["appNo"]
        assert a["can"]["sign"] and fact(a, "PROFESSIONAL")["state"] == "YES" and len(a["site"]["undertaking"]["items"]) == 4
        await api.post(f"/applications/{no}/pay", CITIZEN, {}, 409, base=B)                                # nothing is signed
        await api.post(f"/applications/{no}/sign", CITIZEN, {"code": "123456"}, 400, base=B)                # no code was asked for
        await api.post(f"/applications/{no}/sign", CITIZEN, {"onPaper": True}, 403, base=B)
        sent = await api.post(f"/applications/{no}/sign/code", CITIZEN, {}, base=B)
        assert sent["sentTo"].endswith("0101") and "9000000101" not in sent["sentTo"]
        await api.post(f"/applications/{no}/sign/code", CITIZEN, {}, 409, base=B)                           # not twice in a row
        wrong = "000000" if sent["devCode"] != "000000" else "111111"
        for _ in range(5):
            await api.post(f"/applications/{no}/sign", CITIZEN, {"code": wrong}, 400, base=B)
        await api.post(f"/applications/{no}/sign", CITIZEN, {"code": sent["devCode"]}, 400, base=B)         # five tries, then a new one is needed
        await change(BpmDetail, BpmDetail.app_no == no, sign_until=None)
        a = await signed(api, no)
        assert a["site"]["undertaking"]["how"] == "OTP" and a["site"]["undertaking"]["seal"] and not a["can"]["sign"]
        await api.post(f"/applications/{no}/sign/code", CITIZEN, {}, 409, base=B)
        assert (await api.post(f"/applications/{no}/pay", CITIZEN, {}, base=B))["permitNo"]

        # the owner's name is put right in the tax register: asked again, the records agree
        b = await api.post("/applications", CITIZEN, {**body, "projectName": "Spelt otherwise"}, base=B)
        assert fact(b, "OWNER")["state"] == "ASK"
        await change(PtxParty, PtxParty.property_id == prop.id, PtxParty.role == "OWNER", full_name=HOUSE["applicantName"])
        assert fact(await api.post(f"/applications/{b['appNo']}/records", CITIZEN, {}, base=B), "OWNER")["state"] == "YES"
    run(steps)


def test_the_register_of_professionals(run):
    async def steps(api):
        await api.get("/professionals", CITIZEN, 403, base=B)
        first = await api.get("/professionals", PLANNER, base=B, limit=5)
        assert first["total"] >= 10 and len(first["items"]) == 5 and first["counts"]["RAN_OUT"] == 1 and first["counts"]["SUSPENDED"] == 1
        good_until = str(today() + datetime.timedelta(days=400))
        new = {"licenceNo": "ts/eng/9001", "kind": "ENGINEER", "name": "P. Latha", "validTo": good_until}
        assert (await api.post("/professionals", PLANNER, new, 201, base=B))["licenceNo"] == "TS/ENG/9001"
        await api.post("/professionals", PLANNER, new, 409, base=B)
        await api.post("/professionals", PLANNER, {**new, "licenceNo": "TS/ENG/9002", "validTo": "2020-01-01"}, 400, base=B)
        await api.post("/professionals/change", PLANNER, {"suspended": True}, 400, base=B, licence="TS/ENG/9001")     # why?
        assert (await api.post("/professionals/change", PLANNER, {"suspended": True, "note": "Signed for a building never seen"}, base=B, licence="TS/ENG/9001"))["state"] == "SUSPENDED"
        assert (await api.get("/professionals", PLANNER, base=B, state="SUSPENDED", search="latha"))["total"] == 1
        back = await api.post("/professionals/change", PLANNER, {"validTo": good_until}, base=B, licence="TS/ENG/0231")
        assert back["state"] == "ACTIVE"
    run(steps)


def test_flats_are_not_sold_before_rera_knows(run):
    async def steps(api):
        small = await api.post("/preview", CITIZEN, {**BLOCK, "plotSqm": 480, "groundCoverSqm": 200, "homes": 8, "forSale": True}, 200, base=B)
        assert small["rera"] is None                                                                     # 8 homes on 480 sq m: neither is over
        assert (await api.post("/preview", CITIZEN, {**BLOCK, "homes": 20, "forSale": False}, 200, base=B))["rera"] is None
        a = await applied(api, {**BLOCK, "homes": 20, "forSale": True, "projectName": "Flats for sale"})
        no = a["appNo"]
        assert a["site"]["rera"]["why"] and not a["site"]["rera"]["sentAt"] and not a["can"]["rera"]
        await api.post(f"/applications/{no}/rera", CITIZEN, {"number": "P0110000999", "on": str(today())}, 409, base=B)
        await inspected(api, no)
        a = await act(api, no, "APPROVE")
        assert a["site"]["rera"]["ack"] and a["can"]["rera"] and a["site"]["waste"]["sent"]

        # Property Tax keeps the builder's block whole until the number is there
        prop = next(p for p in await rows(PtxProperty, PtxProperty.status == "ACTIVE", PtxProperty.property_type != "VACANT_LAND", PtxProperty.site_area_sqyd > 100))
        await change(PtxProperty, PtxProperty.id == prop.id, building_permission_no=a["permitNo"])
        flats = [{"unitNo": n, "floorNo": f, "usageCode": "RESIDENTIAL", "constructionCode": "RCC", "builtupSqft": 600} for n, f in (("101", 0), ("201", 1))]
        body = {"upin": prop.upin, "name": "Flats for sale", "units": flats}
        r = await api.call("POST", "/builder-projects", REVENUE, body, (400, 409), base=X)
        assert "RERA" in r["detail"], r
        await api.post(f"/applications/{no}/rera", CITIZEN, {"number": "P01100004521", "on": str(today())}, 409, base=B)   # another building's
        await api.post(f"/applications/{no}/rera", CITIZEN, {"number": "P0110000999", "on": "2020-01-01"}, 400, base=B)
        assert (await api.post(f"/applications/{no}/rera", CITIZEN, {"number": "P0110000999", "on": str(today())}, base=B))["site"]["rera"]["no"] == "P0110000999"
        r = await api.call("POST", "/builder-projects", REVENUE, body, (200, 201, 400, 409), base=X)
        assert "RERA" not in str(r.get("detail", ""))
    run(steps)
