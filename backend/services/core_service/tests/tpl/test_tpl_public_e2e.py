"""The public planning pages, without signing in: check a plot, plan papers, drafts, layouts, how an application stands and whether a paper is genuine (SRS TPL-FR-021)."""
from tpl_kit import *  # noqa: F401,F403
from tpl_kit import CITIZEN, COMMISSIONER, P, PLANNER, PNG, change, rows, today
from app.db.models import Tenant
from app.db.tpl_models import TplCase, TplNotice, TplObjection
from app.db.tpl_land_models import TplPlot
from app.db.session import AsyncSessionLocal

import datetime

PHONE, NAME = "9000000101", "Venkateshwarlu"


def test_anyone_may_read_the_plan(run):
    async def steps(api):
        async def open_(path, expect=200, method="GET", body=None, **params):
            """No sign-in: only the city is named."""
            r = await api.c.request(method, f"{P}/public{path}", params={"tenant": "GWMC", **params}, json=body)
            assert r.status_code == expect, f"{path} -> {r.status_code}: {r.text[:500]}"
            assert PHONE not in r.text and NAME not in r.text, f"{path} names somebody"
            return r.json() if "json" in r.headers["content-type"] else r

        first = await open_("/start")
        assert first["cityName"] == (await rows(Tenant, Tenant.tenant_id == "GWMC"))[0].name and first["plan"]["name"] and first["openForObjections"] == 0
        where = await open_("/map")
        assert where["basemaps"][0]["tiles"] and len(where["extent"]) == 4
        assert (await open_("/check/choices"))["uses"]
        # the same answer as for someone who signed in, without the address
        found = await open_("/find", search="GWMC-P-00000001")
        assert found["items"][0]["number"] == "GWMC-P-00000001" and "," not in found["items"][0]["detail"]
        mine, theirs = await open_("/check", method="POST", body={"number": "GWMC-P-00000001"}), await api.post("/check", CITIZEN, {"number": "GWMC-P-00000001"})
        assert mine["verdict"] == theirs["verdict"] and "address" not in mine["place"]
        box = ",".join(str(x) for x in where["extent"])
        assert (await open_("/plan-map", bbox=box))["features"] and "features" in await open_("/area-map", bbox=box)
        # nothing else of the module opens
        for path in ("/cases", "/home", "/report", "/wards", "/find?search=GWMC"):
            assert (await api.c.get(P + path, headers={"X-Tenant-ID": "GWMC"})).status_code in (401, 403), path

        # a draft and its paper: closed while it is a draft, open to all once it is published
        ref = await api.photo(PLANNER)
        made = await api.post("/plans", PLANNER, {"name": "Variation 1: Balasamudram", "about": "A wider road.", "papers": [ref]})
        no = made["planNo"]
        await open_(f"/files/{ref}", 404)
        assert all(p["planNo"] != no for p in (await open_("/plans"))["items"])
        road = {"layer": "ROAD", "key": "Public test road", "name": "Public test road", "widthM": 9, "plannedWidthM": 12, "geometry": {"type": "LineString", "coordinates": [[79.6031, 17.9891], [79.6041, 17.9891]]}}
        await api.post(f"/plans/{no}/pieces", PLANNER, road)
        await api.post(f"/plans/{no}/publish", PLANNER, {})
        assert (await open_(f"/files/{ref}")).content == PNG
        draft = next(p for p in (await open_("/plans", search="Variation 1"))["items"] if p["planNo"] == no)
        assert draft["state"] == "OBJECTIONS" and [x["ref"] for x in draft["papers"]] == [ref]
        shown = next(p for p in await open_("/open-plans") if p["planNo"] == no)
        assert shown["features"][0]["geometry"] and shown["mine"] == [] and shown["createdBy"] is None
        assert (await open_("/start"))["openForObjections"] == 1
        assert [p["kind"] for p in (await open_("/plans", limit=1))["items"]] == ["MASTER"], "the master plan comes first"
        # what somebody else said is not shown, and to object one signs in
        await api.post(f"/plans/{no}/objections", CITIZEN, {"person": "K. Venkateshwarlu", "mobile": PHONE, "text": "Our gate opens on this road."})
        assert "gate opens" not in str(await open_("/open-plans")) and len(await rows(TplObjection)) == 1
        assert (await api.c.post(f"{P}/plans/{no}/objections", headers={"X-Tenant-ID": "GWMC"}, json={"person": "X Y", "text": "No sign-in at all here."})).status_code in (401, 403)
        # a private paper of an application never opens here
        private = await api.photo(CITIZEN)
        await open_(f"/files/{private}", 404)
    run(steps)


def test_status_and_papers(run):
    async def steps(api):
        async def ask(path, expect=200, **params):
            r = await api.c.get(f"{P}/public{path}", params={"tenant": "gwmc", **params})
            assert r.status_code == expect, r.text
            assert PHONE not in r.text and NAME not in r.text
            return r.json()

        no = (await api.open("CERTIFICATE", number="GWMC-P-00000001", purpose="BUILD"))["caseNo"]
        now = await ask("/status", no=no.lower(), mobile="0101")
        assert now["yourTurn"] and now["kindText"] == "Land-use certificate" and [s["now"] for s in now["steps"]].count(True) == 1 and not any(s["done"] for s in now["steps"][:1])
        # a wrong number and wrong digits are told the same thing
        wrong, other = await ask("/status", 404, no=no, mobile="0102"), await ask("/status", 404, no="TUC-GWMC-202601-999999", mobile="0101")
        assert wrong == other
        await ask("/status", 422, no=no, mobile="01")
        await api.pay_online(no)
        await api.act(no, "ISSUE", PLANNER)
        done = await ask("/status", no=no, mobile="0101")
        assert done["documentNo"] and all(s["done"] for s in done["steps"]) and not done["yourTurn"]

        case = (await rows(TplCase, TplCase.case_no == no))[0]
        paper = await ask("/paper", no=case.document_no, code=case.document_code.lower())
        facts = {f["label"]: f["value"] for f in paper["facts"]}
        assert paper["genuine"] and paper["stands"] and facts["Property number"] == "GWMC-P-00000001" and "•" in facts["Given to"]
        bad = await ask("/paper", no=case.document_no, code="AAAA-0000")
        assert not bad["genuine"] and bad["facts"] == [] and bad["what"] is None
        await change(TplCase, TplCase.case_no == no, valid_until=today() - datetime.timedelta(days=1))
        old = await ask("/paper", no=case.document_no, code=case.document_code)
        assert old["genuine"] and not old["stands"] and old["why"]
        receipt = (await api.case(no))["money"]["receipts"][0]
        code = (await api.get(f"/receipts/{receipt['receiptNo']}", CITIZEN))["verificationCode"]
        assert (await ask("/paper", no=receipt["receiptNo"], code=code))["what"] == "Receipt"

        # an enforcement case is told to nobody, though its notice can be checked
        bad_building = (await api.open("ILLEGAL", PLANNER, number="GWMC-P-00000001", what="BEYOND", says="A third floor is going up on a two floor house."))["caseNo"]
        await ask("/status", 404, no=bad_building, mobile="0101")
        async with AsyncSessionLocal() as db:
            db.add(TplNotice(tenant_id="GWMC", notice_no="TNO-GWMC-TEST-1", ref_type="CASE", ref_no=bad_building, code="ORDER", title="Speaking order", text="x", answer_days=1, code_check="ABCD-1234", issued_by=PLANNER, issued_on=today()))
            await db.commit()
        told = await ask("/paper", no="TNO-GWMC-TEST-1", code="abcd-1234")
        assert told["genuine"] and told["what"] == "Speaking order" and bad_building not in str(told)
    run(steps)


def test_layouts_for_buyers(run):
    async def steps(api):
        async with AsyncSessionLocal() as db:
            db.add(TplCase(tenant_id="GWMC", case_no="TLP-TEST-1", kind="LAYOUT", state="WORKS", title="Green Meadows", person="K. Venkateshwarlu", mobile=PHONE, firm="Meadow Homes", opened_on=today(), created_by=CITIZEN, details_json="{}"))
            db.add(TplCase(tenant_id="GWMC", case_no="TLP-TEST-2", kind="LAYOUT", state="OFFICE", title="Not approved yet", opened_on=today(), created_by=CITIZEN, details_json="{}"))
            for n, held in (("1", True), ("2", False)):
                db.add(TplPlot(tenant_id="GWMC", case_no="TLP-TEST-1", plot_no=n, area_sqm=200, mortgaged=held, geometry={"type": "Polygon", "coordinates": [[[79.6, 17.98], [79.601, 17.98], [79.601, 17.981], [79.6, 17.98]]]}))
            await db.commit()
        r = await api.c.get(f"{P}/public/layouts", params={"tenant": "GWMC", "search": "meadow"})
        page = r.json()
        assert page["total"] == 1 and page["items"][0]["held"] == ["1"] and page["items"][0]["plots"] == 2 and PHONE not in r.text and NAME not in r.text
        assert (await api.c.get(f"{P}/public/layouts", params={"tenant": "GWMC"})).json()["total"] == 1, "one that is not approved is not listed"
        drawn = await api.c.get(f"{P}/public/layouts/TLP-TEST-1/plots", params={"tenant": "GWMC"})
        assert [(x["id"], x["held"]) for x in drawn.json()] == [("1", True), ("2", False)] and (await api.c.get(f"{P}/public/layouts/TLP-TEST-2/plots", params={"tenant": "GWMC"})).status_code == 404
        # and on the City Map, for a citizen too
        plots = (await api.get("/layers/tpl-layouts", CITIZEN, base="/api/v1/gis"))["features"]
        assert sorted(f["properties"]["state"] for f in plots) == ["HELD", "PLOT"]
        assert (await api.get("/layers/tpl-violations", COMMISSIONER, base="/api/v1/gis"))["features"]
        await api.get("/layers/tpl-violations", CITIZEN, 403, base="/api/v1/gis")
        assert {f["properties"]["state"] for f in (await api.get("/layers/tpl-hoardings", PLANNER, base="/api/v1/gis"))["features"]} <= {"FREE", "LIVE", "SOON", "OVER"}
    run(steps)
