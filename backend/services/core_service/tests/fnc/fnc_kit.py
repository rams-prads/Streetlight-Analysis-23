"""What the Fire NOC tests share: the Town Planning kit, a building to try things on, and being at it with a phone."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tpl"))
from tpl_kit import *  # noqa: E402,F401,F403

import app.db.fnc_seed as fnc_seed  # noqa: E402
from app.db.fnc_models import FncApplication  # noqa: E402,F401
from app.db.fnc_safety_models import FncBuilding, FncFinding, FncMessage, FncNotice, FncQuery, FncVisit  # noqa: E402,F401

N = "/api/v1/fnc"
FIRE = fnc_seed.OFFICER[0]
PASSWORDS[FIRE] = fnc_seed.DEMO_PASSWORD  # noqa: F405
# a hotel of 12 m: moderate risk, and in a place of its own away from the sample buildings
HOTEL = {"kind": "FINAL", "buildingName": "Test Residency", "address": "Test road, Hanamkonda", "wardNo": 14, "lat": 18.0301, "lng": 79.5301, "occupancy": "HOTEL", "heightM": 12, "floors": 4, "builtUpSqm": 1500, "occupants": 120, "applicantName": "K. Venkateshwarlu",
         "applicantMobile": "9000000101"}


class Fire:
    """The Fire NOC pages, as one person after another uses them."""

    def __init__(self, api):
        self.api = api

    async def get(self, path, user=FIRE, expect=200, **params):
        return await self.api.get(path, user, expect, base=N, **params)

    async def post(self, path, user=FIRE, expect=(200, 201), **body):
        return await self.api.post(path, user, body, expect, base=N)

    async def act(self, no, action, user=FIRE, expect=200, **more):
        return await self.post(f"/applications/{no}/actions", user, expect, action=action, **more)

    async def photo(self, subject, user=FIRE, expect=201):
        """`subject`: an application's or a building's number, or nothing for a fire."""
        path = "/fires" if subject is None else f"/{'buildings' if '-FB-' in subject else 'applications'}/{subject}"
        r = await self.api.c.post(f"{N}{path}/files", headers=await self.api._head(user), files={"file": ("photo.png", PNG, "image/png")})  # noqa: F405
        assert r.status_code == expect, r.text
        return r.json().get("ref")

    async def open_file(self, ref, user):
        return (await self.api.c.get(f"{N}/files/{ref}", headers=await self.api._head(user))).status_code

    async def there(self, subject, lat=HOTEL["lat"], lng=HOTEL["lng"], east_m=10):
        return {"spot": {"lat": lat, "lng": lng + east_m / 105900, "accuracyM": 8}, "photos": [await self.photo(subject)]}

    async def inspect(self, no, missing=(), expect=200, **more):
        """Every measure in place but `missing`, and every system working."""
        a = await self.get(f"/applications/{no}")
        found = {c["code"]: {"reading": c["measure"]["least"] + 1} for c in a["checklist"] if c["measure"]}
        tests = {t["code"]: {"ok": True, "reading": 9} for t in a["tests"] or []}
        return await self.act(no, "INSPECT", FIRE, expect, checklist={c["code"]: c["code"] not in missing for c in a["checklist"]}, tests=tests, **{"found": found, **await self.there(no, a["lat"], a["lng"]), **more})

    async def issued(self, plan=HOTEL, user=CITIZEN, missing=(), **more):  # noqa: F405
        """An application taken to its NOC."""
        a = await self.post("/applications", user, **{**plan, **more})
        no = a["appNo"]
        await self.post(f"/applications/{no}/pay", user)
        await self.act(no, "SCHEDULE", inspectionAt=on(1))  # noqa: F405
        await self.inspect(no, missing)
        return await self.act(no, "ISSUE", COMMISSIONER)  # noqa: F405

    async def building(self, app_no):
        return next(b for b in (await self.get("/buildings", search=app_no))["items"] if b["appNo"] == app_no)

    async def report(self, visit, missing=(), user=FIRE, expect=200, **more):
        v = await self.get(f"/visits/{visit}", user)
        found = {c["code"]: {"ok": c["code"] not in missing, "reading": (c["measure"]["least"] + 1 if c["code"] not in missing else 0.1) if c["measure"] else None, "note": "Not there" if c["code"] in missing else None} for c in v["items"]}
        return await self.post(f"/visits/{visit}/report", user, expect, **{"found": found, "remark": "Looked at from top to bottom.", **await self.there(v["buildingNo"], v["latitude"], v["longitude"]), **more})


async def nightly_fire():
    from app.api.v1.fnc import daily
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return await daily(db, "GWMC")
