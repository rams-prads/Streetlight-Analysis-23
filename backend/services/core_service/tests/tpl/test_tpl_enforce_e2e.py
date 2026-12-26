"""Enforcement, each from the first report to its end: unauthorised construction, encroachments and advertisements, removal drives, regularising a building (SRS TPL-FR-012, 013, 014, 017)."""
import datetime

from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CITIZEN, COMMISSIONER, G, INSPECTOR, NODAL, PLANNER, REVENUE, X, books_agree, change, d, nightly, rows, today
from app.db.ptx_models import PtxLedger, PtxProperty
from app.db.tpl_land_models import TplHandoff
from app.db.tpl_models import TplCase, TplNotice, TplVisit
from app.db.tpl_seed import off
from app.db.trl_models import TrlVendor

DAY = datetime.timedelta(days=1)
W = 22
MINE, OTHER = "GWMC-P-00000001", "GWMC-P-00000004"


def point(x, y):
    return {"type": "Point", "coordinates": off(W, x, y)}


async def where(no):
    c = (await rows(TplCase, TplCase.case_no == no))[0]
    return c.longitude, c.latitude


async def visit_of(no):
    return next(v.visit_no for v in await rows(TplVisit, TplVisit.ref_no == no, TplVisit.state == "PLANNED"))


async def look(api, no, expect=200, **found):
    """The inspector reports the visit that is waiting."""
    return await api.post(f"/visits/{await visit_of(no)}/report", INSPECTOR, {"values": {**await api.proof(INSPECTOR, await where(no)), "note": "Seen and measured.", **found}}, expect)


async def serve(api, no, lapse=False):
    page = await api.case(no)
    text = next(f["value"] for f in next(a for a in page["actions"] if a["code"] == "NOTICE")["fields"] if f["key"] == "text")
    more = {"considered": "The papers do not cover this floor."} if any(f["key"] == "considered" for a in page["actions"] if a["code"] == "NOTICE" for f in a["fields"]) else {}
    await api.act(no, "NOTICE", text=text, **more)
    await api.act(no, "NOTICE", expect=400, text=text)                 # not served yet: the next one is locked
    await api.act(no, "SERVED", INSPECTOR, how="HAND", **await api.proof(INSPECTOR, await where(no)))
    sent = (await api.case(no))["notices"][-1]
    if lapse:
        await run_out(sent["noticeNo"])
    return sent["noticeNo"]


async def run_out(notice):
    await change(TplNotice, TplNotice.notice_no == notice, issued_on=today() - 30 * DAY, served_on=today() - 30 * DAY, answer_by=today() - DAY)


def codes(page):
    return {a["code"]: a for a in page["actions"]}


def test_unauthorised_construction(run):
    async def steps(api):
        ask = {"number": MINE, "what": "BEYOND", "says": "A third floor is going up on a two floor house."}
        await api.open("ILLEGAL", CITIZEN, 403, **ask)
        no = (await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": ask}))["caseNo"]
        await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": ask}, 400)      # one case for one building
        page = await api.case(no)
        assert page["person"] and page["state"] == "FOUND" and any(c["what"] == "Building permission" and c["state"] == "fail" for c in page["checks"])
        await look(api, no, found="UNAUTH", areaSqm=40, stage="ROOF", going="GOING")
        page = await api.case(no)
        assert page["state"] == "NOTICES" and [n["days"] for n in page["noticesAhead"]] == [7, 15, 3] and "ASK_ORDER" not in codes(page)

        # the owner reads and answers online; nobody else may
        first = await serve(api, no)
        page = await api.case(no, CITIZEN)
        assert page["notices"][0]["noticeNo"] == first and "SERVED" not in codes(page) and "third floor" not in str(page["sections"])
        paper = await api.get(f"/notices/{first}/paper", CITIZEN)
        assert paper["documentNo"] == first and "40 sq m" in paper["says"]
        assert codes(await api.case(no))["NOTICE"]["locked"], "the second notice waits for the first"
        await api.act(no, "NOTICE", expect=400, text="Remove the unauthorised part within the days of this notice.")
        await api.act(no, "ANSWER", CITIZEN, answer="I asked for the permission last month.")
        second = await serve(api, no)
        assert codes(await api.case(no))["NOTICE"]["locked"]
        await run_out(second)
        await nightly()
        assert (await api.case(no))["waitsFor"] == "OFFICE"

        # a court stops it, then lets it go on
        await api.act(no, "COURT", court="High Court for the State of Telangana", courtNo="WP 77/2026", says="Status quo for two weeks.")
        page = await api.case(no)
        assert page["state"] == "COURT" and set(codes(page)) <= {"COURT_OVER", "PAPERS"}
        await api.act(no, "COURT_OVER", outcome="ON", says="The petition is dismissed.")
        third = await serve(api, no)
        assert codes(await api.case(no))["ASK_ORDER"]["locked"]
        await api.act(no, "ASK_ORDER", expect=400, wanted="DEMOLISH", advice="All three notices were served.")
        await run_out(third)
        await api.act(no, "ASK_ORDER", wanted="DEMOLISH", advice="All three notices were served.")
        order = {"order": "DEMOLISH", "on": (today() + DAY).isoformat(), "police": "Hanamkonda police station", "engineer": "Ward engineering team"}
        await api.act(no, "ORDER", PLANNER, 403, **order)
        await api.act(no, "NOT_ORDERED", COMMISSIONER, again="LOOK", reason="Attach the photographs first.")
        await api.act(no, "ASK_ORDER", wanted="DEMOLISH", advice="The photographs are attached now.")
        await api.act(no, "ORDER", COMMISSIONER, **order)
        page = await api.case(no, CITIZEN)
        assert page["state"] == "ACTION" and page["documentNo"].startswith("TDO") and "police" not in str(page["sections"]).lower()
        assert "demolish" in (await api.get(f"/cases/{no}/paper", CITIZEN))["title"].lower()

        # done, and charged to the paisa: the cost and the fine for each square metre
        await look(api, no, result="REMOVED", cost="15000.50")
        page = await api.case(no)
        assert page["state"] == "COST" and await api.due(no) == d("55000.50")
        await api.act(no, "TO_DUES", expect=400)                                       # the owner still has time
        await api.pay(no, "5000.50", expect=400)                                        # paid whole, or moved whole
        await change(TplCase, TplCase.case_no == no, due_on=today() - DAY)
        await api.act(no, "TO_DUES")
        page = await api.case(no)
        assert page["state"] == "DONE" and await api.due(no) == 0
        assert [d(x.amount) for x in await rows(PtxLedger, PtxLedger.reference_no == no)] == [d("55000.50")]
        await books_agree(api)
    run(steps)


def test_a_wrong_report_and_a_stranger(run):
    async def steps(api):
        no = (await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": {"number": OTHER, "what": "USE", "says": "A shop is run in a house."}}))["caseNo"]
        await api.get(f"/cases/{no}", CITIZEN, 404)                                     # somebody else's building
        await look(api, no, found="OK")
        assert (await api.case(no))["state"] == "NOTHING"
        # put right after the notice: closed, nothing charged
        no = (await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": {"number": OTHER, "what": "SETBACK", "says": "The side gap is being built on."}}))["caseNo"]
        await look(api, no, found="UNAUTH", areaSqm=6, stage="WALLS", going="GOING")
        await serve(api, no)
        await api.act(no, "VISIT", on=today().isoformat())
        await look(api, no, going="PUT_RIGHT")
        page = await api.case(no)
        assert page["state"] == "FIXED" and await api.due(no) == 0
    run(steps)


def test_encroachments_from_the_complaint_to_the_drive(run):
    async def steps(api):
        async def complain(text, spot, **more):
            lng, lat = spot["coordinates"]
            return (await api.post("/tickets", CITIZEN, {"categoryCode": "ENCROACHMENT", "description": text, "latitude": lat, "longitude": lng, **more}, base=G)) ["ticketNo"]
        t1 = await complain("A shop has put its shelves on the footpath here.", point(1900, 1100))
        desk = await api.get(f"/tickets/{t1}", NODAL, base=G)
        assert desk["handoff"]["status"] == "WITH_MODULE" and desk["handoff"]["moduleCode"] == "TPL", desk["handoff"]
        no = desk["handoff"]["ref"]
        t2 = await complain("Shelves of a shop are blocking the footpath here.", point(1905, 1100))
        assert (await api.get(f"/tickets/{t2}", NODAL, base=G))["handoff"]["ref"] == no, "one place, one case"
        sign = await complain("A big hoarding was put up last night.", point(2100, 1100), subcategoryCode="HOARDING")
        board = (await api.get(f"/tickets/{sign}", NODAL, base=G))["handoff"]["ref"]
        assert (await api.case(no))["kind"] == "ENCROACH" and (await api.case(board))["kind"] == "ADVERT_OUT"

        await look(api, no, found="GOODS", areaSqm=4, person="S. Ramulu", mobile="9000000188")
        await look(api, board, found="OUT", areaSqm=18)
        await serve(api, no)
        assert (await api.get(f"/tickets/{t1}", NODAL, base=G))["status"] in ("RESOLVED", "CLOSED"), "the person hears once the notice is served"
        await api.post("/drives", PLANNER, {"title": "Too early", "plannedOn": today().isoformat(), "cases": [no]}, 400)
        await run_out((await api.case(no))["notices"][-1]["noticeNo"])
        await serve(api, no, lapse=True)
        await serve(api, board, lapse=True)
        await nightly()
        assert (await api.case(no))["state"] == "READY" == (await api.case(board))["state"]

        # one drive for both; reported case by case, with what was taken away
        await api.post("/drives", INSPECTOR, {"title": "Main road", "plannedOn": today().isoformat(), "cases": [no]}, 403)
        drive = (await api.post("/drives", PLANNER, {"title": "Balasamudram main road", "plannedOn": today().isoformat(), "police": "Two constables", "cases": [no, board]}))["driveNo"]
        await api.post("/drives", PLANNER, {"title": "Again", "plannedOn": today().isoformat(), "cases": [no]}, 409)
        page = await api.get(f"/drives/{drive}", INSPECTOR)
        assert page["can"]["report"] and [c["usualCost"] for c in page["list"]] == [2000, 5000] and (await api.get("/drives", PLANNER, search=no))["total"] == 1
        photo = await api.photo(INSPECTOR)
        done = [{"caseNo": no, "result": "REMOVED", "cost": 2000, "goods": [{"item": "Steel shelf", "quantity": 2, "photoRef": photo}]}, {"caseNo": board, "result": "REMOVED", "cost": "5000"}]
        await api.post(f"/drives/{drive}/report", INSPECTOR, {"results": done[:1], "photos": [photo]}, 400)
        await api.post(f"/drives/{drive}/report", INSPECTOR, {"results": done, "photos": [photo]}, 400)     # where are the goods?
        await api.post(f"/drives/{drive}/report", INSPECTOR, {"results": done, "photos": [photo], "keptAt": "Store at Balasamudram"})
        assert await api.due(no) == 2500 and (await api.case(board))["state"] == "DONE", "nobody known to be responsible for the board"
        goods = (await api.get("/goods", PLANNER, search="shelf"))["items"][0]
        await api.post(f"/goods/{goods['goodsNo']}/done", PLANNER, {"how": "RETURNED", "note": "Given to the owner"}, 400)
        await api.post(f"/goods/{goods['goodsNo']}/done", PLANNER, {"how": "DISPOSED", "note": "Sold as scrap"}, 400)
        await api.pay(no)
        await api.post(f"/goods/{goods['goodsNo']}/done", PLANNER, {"how": "RETURNED", "note": "Given to the owner"})
        page = await api.case(no)
        assert page["state"] == "DONE" and page["goods"][0]["state"] == "RETURNED"

        # a vendor counted in the survey is not removed: the vending section takes over
        vendor = (await rows(TrlVendor, TrlVendor.status == "CERTIFIED"))[0]
        cart = (await api.post("/case-kinds/ENCROACH/open", PLANNER, {"values": {"plot": point(2300, 1100), "what": "FOOTPATH", "address": "Near the bus stop", "says": "A cart stands on the footpath all day."}}))["caseNo"]
        await look(api, cart, 400, found="VENDOR", covNo="CV-1999-0001")
        await look(api, cart, found="VENDOR", covNo=vendor.cov_no)
        assert (await api.case(cart))["state"] == "VENDING"
        sent = (await rows(TplHandoff, TplHandoff.case_no == cart))[0]
        assert sent.state == "DONE" and "warning" in (sent.result or ""), (sent.state, sent.result)

        # the complaint is opened again: somebody goes back to look
        await api.post(f"/tickets/{sign}/actions", CITIZEN, {"action": "REOPEN", "remark": "It is standing there again."}, (200, 400, 404, 422), base=G)
        await books_agree(api)
    run(steps)


def test_regularising_a_building(run):
    async def steps(api):
        # Property Tax sends a building with less space in front: opened by itself, answered by itself
        prop = (await rows(PtxProperty, PtxProperty.upin == "GWMC-P-00000006"))[0]
        await change(PtxProperty, PtxProperty.id == prop.id, approved_setback_ft=10, measured_setback_ft=6)
        out = await api.post(f"/properties/{prop.upin}/planning-referral", REVENUE, {"note": "Short by 4 ft in front"}, base=X)
        no = out["planningNo"]
        assert no and no.startswith("TBR")
        page = await api.case(no)
        assert page["source"] == "PTX" and codes(page)["APPROVE"]["locked"]
        await look(api, no, setbackFt=10.5, extraSqm=0)
        await api.act(no, "IN_ORDER", reason="Measured again from the kerb: the gap is as permitted.")
        ref = next(r for r in (await api.get("/planning-referrals", REVENUE, base=X))["items"] if r["referralNo"] == out["referralNo"])
        assert ref["status"] == "ANSWERED" and ref["answer"] == "NO_DEVIATION" and (await api.case(no))["state"] == "IN_ORDER"

        # an owner asks; the case of unauthorised construction on the same building waits for the answer
        bad = (await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": {"number": MINE, "what": "BEYOND", "says": "The first floor is larger than permitted."}}))["caseNo"]
        await look(api, bad, found="UNAUTH", areaSqm=20, stage="DONE", going="STOPPED")
        ask = {"number": MINE, "use": "HOUSE", "permitNo": "OLD/112/2015", "permittedSqm": 200, "builtSqm": 220, "why": "A bigger bedroom upstairs."}
        assert "At most 25%" in (await api.post("/case-kinds/BRS/preview", CITIZEN, {"values": {**ask, "builtSqm": 260}}))["problem"]
        fix = (await api.open("BRS", **ask, papers=[await api.photo(CITIZEN)]))["caseNo"]
        await api.open("BRS", expect=400, **ask, papers=[await api.photo(CITIZEN)])
        await api.pay_online(fix)
        assert (await api.case(bad))["state"] == "BRS"
        await api.act(fix, "APPROVE", expect=400, use="HOUSE", permittedSqm=200, extraSqm=20)              # not seen yet
        await look(api, fix, extraSqm=20)
        await api.act(fix, "APPROVE", expect=400, use="HOUSE", permittedSqm=200, extraSqm=60)
        await api.act(fix, "APPROVE", use="HOUSE", permittedSqm=200, extraSqm=20)
        rate = (await api.get("/settings", PLANNER))
        rate = next(s["value"] for s in rate["items"] if s["key"] == "brs")["perSqm"]["HOUSE"]
        assert await api.due(fix) == d(rate) * 20
        await api.pay_online(fix)
        page = await api.case(fix, CITIZEN)
        assert page["state"] == "DONE" and page["documentNo"].startswith("TRB") and "20 sq m" in (await api.get(f"/cases/{fix}/paper", CITIZEN))["says"]
        assert (await api.case(bad))["state"] == "FIXED"

        # refused: the other case goes on from where it stood
        bad = (await api.post("/case-kinds/ILLEGAL/open", PLANNER, {"values": {"number": MINE, "what": "BEYOND", "says": "A room was added on the roof."}}))["caseNo"]
        await look(api, bad, found="UNAUTH", areaSqm=30, stage="DONE", going="STOPPED")
        again = (await api.open("BRS", **{**ask, "builtSqm": 230}, papers=[await api.photo(CITIZEN)]))["caseNo"]
        await api.pay_online(again)
        await api.act(again, "REFUSE", reason="The room stands on the common stairs.")
        assert (await api.case(bad))["state"] == "NOTICES" and (await api.case(again))["state"] == "REFUSED"
        await books_agree(api)
    run(steps)
