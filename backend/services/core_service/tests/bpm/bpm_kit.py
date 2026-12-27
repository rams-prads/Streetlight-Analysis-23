"""What the Building Permissions tests share: the Town Planning kit, since the two modules work the same applications."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tpl"))
from tpl_kit import *  # noqa: E402,F401,F403

HOUSE = {"projectName": "Test house", "address": "Postal Colony, Hanamkonda", "zone": "R", "buildingUse": "HOUSE", "plotSqm": 200, "roadWidthM": 9, "heightM": 9, "floors": 3, "groundCoverSqm": 120, "builtUpSqm": 330,
         "setbackFrontM": 3, "setbackRearM": 1.5, "setbackSideM": 1.5, "parkingSlots": 1, "applicantName": "K. Venkateshwarlu", "applicantMobile": "9000000101", "selfCertified": True}
BLOCK = {**HOUSE, "projectName": "Test apartments", "buildingUse": "APARTMENT", "plotSqm": 1800, "roadWidthM": 18, "heightM": 17, "floors": 5, "groundCoverSqm": 900, "builtUpSqm": 4500, "setbackFrontM": 6, "setbackRearM": 5,
         "setbackSideM": 5, "parkingSlots": 48}
# a hall 20 m tall beside a lake: Fire Services and the irrigation department are both asked
HALL = {**BLOCK, "projectName": "Test hall", "zone": "C", "buildingUse": "COMMERCIAL", "roadWidthM": 24, "heightM": 20, "setbackFrontM": 7, "setbackRearM": 7, "setbackSideM": 7, "nearWaterBody": True, "parkingSlots": 120}

import app.db.fnc_seed as fnc_seed  # noqa: E402
from app.db.bpm_models import BpmApplication  # noqa: E402

N = "/api/v1/fnc"
FIRE, ACCOUNTANT = fnc_seed.OFFICER[0], "accountant@gwmc.gov.in"
PASSWORDS.update({FIRE: fnc_seed.DEMO_PASSWORD, ACCOUNTANT: fin_seed.DEMO_PASSWORD})  # noqa: F405
SITE = {"roadWidthM": 18, "gateWidthM": 6, "drivewayM": 6, "turningRadiusM": 9}


def fire_block(name, height, area, floors=5, **more):
    """A block that meets the sample fire rules for a commercial building up to 24 m."""
    return {"name": name, "heightM": height, "floors": floors, "builtUpSqm": area, "floorSqm": round(area / floors, 1), "exits": 2, "staircases": 2, "stairWidthM": 1.5, "travelM": 28, "refugeAreas": 0, "fireLifts": 1, "hydrants": True,
            "sprinklers": True, "alarms": True, **more}


async def act(api, no, action, user=PLANNER, expect=200, base=B, **more):  # noqa: F405
    return await api.post(f"/applications/{no}/actions", user, {"action": action, **more}, expect, base=base)


ENGINEER, STRUCTURAL, AGENCY = "TS/ENG/0412", "TS/STR/0155", "TS/TPI/003"  # from the sample register
PITS = [{"kind": "PIT", "count": 1, "acrossM": 2, "wideM": 2, "deepM": 2.5}]  # holds 5 cubic metres


async def signed(api, no, user=CITIZEN):  # noqa: F405
    sent = await api.post(f"/applications/{no}/sign/code", user, {}, base=B)  # noqa: F405
    return await api.post(f"/applications/{no}/sign", user, {"code": sent["devCode"]}, base=B)  # noqa: F405


async def promised(api, a, user=CITIZEN):  # noqa: F405
    """The rainwater design and the waste plan, where the building needs them."""
    if a["can"]["rain"]:
        need = a["site"]["rain"]["needM3"]
        a = await api.post(f"/applications/{a['appNo']}/rain", user, {"parts": [{**PITS[0], "count": int(need // 5) + 1}], "firstFlush": True, "engineerLicence": ENGINEER}, base=B)  # noqa: F405
    if a["can"]["waste"]:
        a = await api.post(f"/applications/{a['appNo']}/waste", user, {"reusePct": 30, "goesTo": "City yard, Rampur", "carrier": "Warangal Debris Carriers", "kept": "Fenced corner of the plot"}, base=B)  # noqa: F405
    return a


async def rain_certified(api, no, **more):
    a = await api.get(f"/applications/{no}", PLANNER, base=B)  # noqa: F405
    r = a["site"]["rain"]
    if r["state"] in ("NONE", "CERTIFIED"):
        return a
    return await api.post(f"/applications/{no}/rain/inspect", PLANNER, {"parts": [{k: p[k] for k in ("kind", "count", "acrossM", "wideM", "deepM")} for p in r["parts"]], "firstFlush": True, "works": True, **more}, base=B)  # noqa: F405


async def applied(api, plan, user=CITIZEN, pay=True, **more):  # noqa: F405
    a = await api.post("/applications", user, {**plan, **more}, base=B)  # noqa: F405
    await signed(api, a["appNo"], user)
    a = await promised(api, a, user)
    return await api.post(f"/applications/{a['appNo']}/pay", user, {}, base=B) if pay else a  # noqa: F405


async def at_site(api, a, purpose_user=PLANNER, east_m=20):  # noqa: F405
    """A position and a photo at the plot, for an application that has a place."""
    if a["lat"] is None:
        return {}
    return {"spot": {"lat": a["lat"], "lng": a["lng"] + east_m / 105900, "accuracyM": 8}, "photos": [await paper(api, a["appNo"], purpose_user)]}


async def inspected(api, no):
    await act(api, no, "SCHEDULE", inspectionAt=on(2))  # noqa: F405
    codes = [c["code"] for c in (await api.get("/setup", PLANNER, base=B))["checklist"]]  # noqa: F405
    a = await api.get(f"/applications/{no}", PLANNER, base=B)  # noqa: F405
    return await act(api, no, "INSPECT", checklist={c: True for c in codes}, **await at_site(api, a))


async def paper(api, no, user=CITIZEN, expect=201):  # noqa: F405
    r = await api.c.post(f"{B}/applications/{no}/files", headers=await api._head(user), files={"file": ("drawing.png", PNG, "image/png")})  # noqa: F405
    assert r.status_code == expect, r.text
    return r.json().get("ref")


async def mortgaged(api, no, area, user=CITIZEN):  # noqa: F405
    await api.post(f"/applications/{no}/mortgage", user, {"areaSqm": area, "where": "Two flats on the first floor", "deedNo": "4410/2026", "deedDate": str(today()), "office": "Sub-Registrar, Hanamkonda"}, base=B)  # noqa: F405
    return await api.post(f"/applications/{no}/mortgage/check", PLANNER, {"ok": True}, base=B)  # noqa: F405


async def built(api, plan, **more):
    """An application taken to the end of its stage inspections."""
    a = await applied(api, plan, **more)
    no = a["appNo"]
    if a["route"] == "SINGLE_WINDOW":
        await inspected(api, no)
        await act(api, no, "APPROVE")
        await mortgaged(api, no, a["builtUpSqm"] / 10)
    await act(api, no, "COMMENCE", CITIZEN, licenceNo=ENGINEER, **await at_site(api, a, CITIZEN))  # noqa: F405
    await act(api, no, "STAGE", measuredSqm=a["groundCoverSqm"], **await at_site(api, a))
    await act(api, no, "STAGE", measuredSqm=a["builtUpSqm"], **await at_site(api, a))
    return await rain_certified(api, no, **await at_site(api, a))


async def notice(api, no, units, kind="FULL", height=17, user=CITIZEN, expect=201, **more):  # noqa: F405
    ref = await paper(api, no, user)
    papers = [{"code": "DRAWINGS", "by": "Ar. S. Kavitha", "ref": "AB/1", "file": ref}, {"code": "STRUCTURE", "by": "Er. M. Praveen", "ref": "SS/1"}, {"code": "LIFT", "by": "Lift inspectorate", "ref": "L/1"},
              {"code": "POWER", "by": "Er. M. Praveen", "ref": "P/1"}]
    return await api.post(f"/applications/{no}/completion", user, {"kind": kind, "heightM": height, "papers": papers, "units": [{"floorNo": f, "name": n, "use": use, "areaSqm": sqm} for f, n, use, sqm in units], **more}, expect, base=B)


async def measured(api, no, plan, area, expect=200, checks=None, **more):
    """The last inspection; anything not given is as on the plan."""
    more = {**await at_site(api, await api.get(f"/applications/{no}", PLANNER, base=B)), **more}  # noqa: F405
    codes = [c["code"] for c in (await api.get("/setup", PLANNER, base=B))["completion"]["checks"]]  # noqa: F405
    return await api.post(f"/applications/{no}/completion/inspect", PLANNER, {"builtUpSqm": area, "heightM": plan["heightM"], "frontM": plan["setbackFrontM"], "rearM": plan["setbackRearM"], "sideM": plan["setbackSideM"],  # noqa: F405
                                                                             "checks": {c: True for c in codes} | (checks or {}), **more}, expect, base=B)


async def days_ago(no, days, *fields):
    """Moves an application's dates back, as if time had passed."""
    a = (await rows(BpmApplication, BpmApplication.app_no == no))[0]  # noqa: F405
    await change(BpmApplication, BpmApplication.app_no == no, **{f: getattr(a, f) - datetime.timedelta(days=days) for f in fields})  # noqa: F405


async def pay_out(api, kind, ref_id, **payee):
    """Accounts orders the payment, someone else approves it, the bank confirms it."""
    waiting = await api.get("/fin/payables", ACCOUNTANT, base=F, kind=kind, limit=100)  # noqa: F405
    assert ref_id in [x["refId"] for x in waiting["items"]], waiting
    bank = next(b for b in (await api.get("/fin/payments/banks", ACCOUNTANT, base=F))["items"] if b["fundCode"] == "GEN" and b["free"] > 1000)  # noqa: F405
    p = await api.post("/fin/payments", ACCOUNTANT, {"bankAccountId": bank["id"], "mode": "CHEQUE", "instrumentNo": key()[:8], "narration": "Paid out for the test", "items": [{"kind": kind, "refId": ref_id, **payee}]}, base=F)  # noqa: F405
    await api.post(f"/fin/payments/{p['id']}/approve", COMMISSIONER, {}, base=F)  # noqa: F405
    return await api.post(f"/fin/payments/{p['id']}/result", ACCOUNTANT, {"itemIds": [i["id"] for i in p["items"]], "paid": True, "paidOn": str(today()), "utr": "UTR0001"}, base=F)  # noqa: F405
