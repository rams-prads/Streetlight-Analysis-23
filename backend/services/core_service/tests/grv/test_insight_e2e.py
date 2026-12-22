"""
End-to-end tests of information, self-service and insight (Module 3, SRS GRV-FR-025 to 030), one test per process, against a
fresh database. The app starts once; each test works through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_insight_e2e.py -q
"""
import datetime

# sets the throwaway database and storage before the app is imported
from test_closure_e2e import AT, file, fix, photo, run, step  # noqa: F401  (run is a fixture)
from test_grv_e2e import AE_ELEC, AE_ROADS, ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, SANITARY, WARD14, backdate  # noqa: F401


async def owner_mobile(upin):
    from sqlalchemy import select
    from app.db.ptx_models import PtxParty, PtxProperty
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(PtxParty.mobile_number).join(PtxProperty, PtxProperty.id == PtxParty.property_id)
                               .where(PtxProperty.upin == upin, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))


def test_status_queries_across_modules(run):  # GRV-FR-025
    async def steps(api):
        # a citizen's own things, from every module at once, with what needs them first
        mine = await api.get("/status/mine", CITIZEN, limit=100)
        assert {x["moduleCode"] for x in mine["items"]} == {"PTX", "WTR", "TRL", "BPM", "FNC", "GRV"}
        order = [(x["finished"], not x["needsYou"]) for x in mine["items"]]
        assert order == sorted(order) and mine["totals"]["open"] + mine["totals"]["finished"] == mine["total"]
        assert mine["totals"]["amountDue"] == sum(x["amountDue"] or 0 for x in mine["items"]) > 0
        assert not any(k.startswith("_") for x in mine["items"] for k in x), "who holds it and their mobile stay on the server"
        licence = next(x for x in mine["items"] if x["kind"] == "LICENCE" and x["amountDue"])
        assert licence["overdue"] and "Renew for" in licence["text"]
        found = await api.get("/status/mine", CITIZEN, search=licence["number"])
        assert [x["number"] for x in found["items"]] == [licence["number"]]
        assert all(x["finished"] for x in (await api.get("/status/mine", CITIZEN, state="finished"))["items"])

        # it is live: a complaint shows the moment it is filed, and says so when it is fixed
        no = await file(api, "Garbage not lifted near the water tank since Friday.")
        now = await api.post("/status/find", {"number": no.lower()}, CITIZEN)
        assert now["kind"] == "COMPLAINT" and "to be fixed by" in now["text"] and not now["needsYou"]
        await fix(api, no)
        assert (await api.post("/status/find", {"number": no}, CITIZEN))["needsYou"]

        # the desk finds anyone's by number, and sees enough to check who is asking
        theirs = next(x for x in (await api.get("/status/mine", ANITHA, limit=100))["items"] if x["moduleCode"] == "PTX")
        seen = await api.post("/status/find", {"number": theirs["number"], "channel": "CALL_CENTRE"}, CALL)
        assert seen["holder"] and seen["mobileMasked"].startswith("*") and seen["amountDue"] == theirs["amountDue"]
        assert "No record" in (await api.post("/status/find", {"number": "NOT-A-NUMBER"}, CSC, 404))["detail"]
        await api.post("/status/find", {"number": theirs["number"]}, SANITARY, 403)
        await api.get("/status/mine", NODAL, 403)

        # another citizen needs the registered mobile; a wrong one gives the same answer as a number that does not exist
        wrong = await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 404)
        assert wrong == await api.post("/status/find", {"number": "GWMC-P-99999999", "mobile": "9000000001"}, CITIZEN, 404)
        right = await api.post("/status/find", {"number": theirs["number"], "mobile": await owner_mobile(theirs["number"])}, CITIZEN)
        assert right["text"] == theirs["text"] and "holder" not in right
        for _ in range(8):
            await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 404)
        assert "Too many" in (await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 400))["detail"]
    run(steps)
