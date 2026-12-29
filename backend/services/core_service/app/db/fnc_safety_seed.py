"""Demo data for the third part of Fire NOC: fire stations, the register of buildings, visits, missing measures, audits, action on unsafe buildings, and fires. The past goes through the same steps as real work."""
import datetime
import json
import logging
import secrets
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.fnc.enforce import CaseIn, NoticeIn, OrderIn, PublishIn, give_notice, open_case, order, publish
from app.api.v1.fnc.fires import tie
from app.api.v1.fnc.findings import settle
from app.api.v1.fnc.jobs import daily
from app.api.v1.fnc.register import BuildingIn, add_building, look_at, note, rate
from app.api.v1.fnc.rules import Ctx, checklist_for, fee_for, grade, next_number, settings_of
from app.api.v1.fnc.trades import trades_needing
from app.api.v1.fnc.visits import new_visit
from app.core.module_kit import day_text, days_ago, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncAudit, FncAuditor, FncBuilding, FncCase, FncEstablishment, FncFire, FncHydrantTest, FncQuery, FncStation, FncVisit
from app.db.trl_models import TrlEstablishment, TrlRegistration

logger = logging.getLogger("urban-fnc")
OFFICER, CHIEF = "B. Narsimha (District Fire Officer)", "Municipal Commissioner"

# name, address, phone, lat, lng, engines
STATIONS = [("Warangal fire station", "Station road, Warangal", "0870-2426101", 17.9712, 79.5975, 3), ("Hanamkonda fire station", "Near Public Gardens, Hanamkonda", "0870-2578101", 18.0052, 79.5668, 2), ("Kazipet fire station", "Kazipet junction", "0870-2438101", 17.9800, 79.5045, 1)]
# licence, agency, person, mobile, days until it ends
AUDITORS = [("TS/FSA/0117", "Suraksha Fire Audits, Hyderabad", "P. Kiran Kumar", "9848011701", 410), ("TS/FSA/0142", "Deccan Safety Engineers", "S. Farhana", "9848014202", 190), ("TS/FSA/0089", "Agni Consultants", "T. Mahesh", "9848008903", -20)]
# what the fire cell found without a NOC: name, address, ward, lat, lng, use, height, floors, sq m, people, stored, owner, mobile
FOUND = [
    ("Vijaya Shopping Complex", "JPN road, Warangal", 35, 17.9688, 79.5995, "COMMERCIAL", 18, 5, 3600, 700, None, "V. Raghu", "9848033101"),
    ("Old Bus Stand Lodge", "Old bus stand, Hanamkonda", 14, 18.0031, 79.5722, "HOTEL", 12, 4, 900, 90, None, "G. Swamy", "9848033102"),
    ("Balaji Plastics Godown", "Enumamula road, Warangal", 56, 17.9874, 79.6215, "STORAGE", 7, 1, 2100, 25, "Plastic granules", "Balaji Traders", "9848033103"),
]


def _ctx(tenant: str, username: str, name: str, role: str) -> Ctx:
    return Ctx(tenant, None, {"preferred_username": username, "name": name, "role": role})


async def _building(db: AsyncSession, tenant: str, name: str) -> Optional[FncBuilding]:
    return await db.scalar(select(FncBuilding).where(FncBuilding.tenant_id == tenant, FncBuilding.name == name))


async def _seen(db: AsyncSession, s: Dict[str, Any], b: FncBuilding, purpose: str, missing: Dict[str, str], state: str, remark: str, v: Optional[FncVisit] = None) -> None:
    """A visit made today (as the clock stands): reported, or accepted with what it found."""
    names = {c["code"]: c for c in look_at(s, b)}
    found = {c: {"en": x["en"], "ok": c not in missing, "note": missing.get(c), "reading": (x["measure"].get("least", 0) + 0.3 if c not in missing else None) if x.get("measure") else None, "unit": (x.get("measure") or {}).get("unit"), "photo": None} for c, x in names.items()}
    v = v or await new_visit(db, b.tenant_id, purpose, today(), building_no=b.building_no, why="Its turn")
    v.state, v.username, v.person, v.at, v.lat, v.lng, v.away_m, v.found_json, v.remark = "REPORTED", "fire.officer@gwmc.gov.in", OFFICER, utcnow(), b.lat, b.lng, 14, json.dumps(found, ensure_ascii=False), remark
    note(db, b.tenant_id, b.building_no, "VISIT", "Regular visit: " + (f"{len(missing)} not in place" if missing else "every measure in place"), OFFICER)
    if state == "ACCEPTED":
        v.state, v.decided_by, v.decided_at, b.visited_on = "ACCEPTED", CHIEF, utcnow(), today()
        due = today() + datetime.timedelta(days=int(s["deficiencyDays"][b.grade]))
        await settle(db, found, tenant_id=b.tenant_id, building_no=b.building_no, app_no=None, source="VISIT", source_no=v.visit_no, due=due, by=OFFICER)
    await rate(db, s, b, OFFICER)


async def _held(db: AsyncSession, s: Dict[str, Any], tenant: str, name: str, address: str, ward: Optional[int], spot: Tuple[float, float], use: str, kind: str, size: Tuple[float, int, float, int], owner: str, mobile: Optional[str], ends_in: int,
                username: Optional[str] = None, part: str = "Whole building", beds: Optional[int] = None, licence_no: Optional[str] = None) -> FncApplication:
    """An establishment that was given its NOC 340 days ago or, when it has ended, two years before that. `size`: height, floors, sq m, people."""
    now, (height, floors, area, people) = utcnow(), size
    score, g, reasons = grade(s, use, height, people, area, False)
    end = now + datetime.timedelta(days=ends_in)
    at = now - datetime.timedelta(days=340) if ends_in > 0 else end - datetime.timedelta(days=730)
    a = FncApplication(tenant_id=tenant, app_no=f"{tenant}-FNC-{await next_number(db, tenant, 'application'):07d}", kind="ESTABLISHMENT", building_name=name, address=address, ward_no=ward, lat=spot[0], lng=spot[1], occupancy=use,
                       height_m=height, floors=floors, built_up_sqm=area, occupants=people, applicant_name=owner, applicant_mobile=mobile, applicant_username=username, channel="PORTAL" if username else "COUNTER", risk_score=score, risk_grade=g, risk_reasons_json=json.dumps(reasons),
                       fee=fee_for(s, "ESTABLISHMENT", height, area, use), fee_paid_at=at, fee_ref=f"SIM-PG-{secrets.token_hex(4).upper()}", status="ISSUED", inspection_at=at + datetime.timedelta(days=3), inspected_at=at + datetime.timedelta(days=3), inspector_name=OFFICER,
                       inspector_username="fire.officer@gwmc.gov.in", checklist_json=json.dumps({c["code"]: True for c in checklist_for(s, g, height, use)}), certificate_no=f"{tenant}/FNOC/{at:%Y}/{await next_number(db, tenant, 'certificate'):05d}", verify_code=secrets.token_hex(5).upper(),
                       issued_at=at + datetime.timedelta(days=5), issued_by_name=CHIEF, valid_until=end, created_at=at - datetime.timedelta(days=1), updated_at=now)
    said = [("RECEIVED", a.created_at, a.applicant_name, f"Graded {g.lower()} risk ({score} points)"), ("INSPECTED", a.inspected_at, OFFICER, "All safety measures in place"), ("ISSUED", a.issued_at, CHIEF, f"Fire NOC {a.certificate_no} issued, valid until {day_text(end)}")]
    a.events_json = json.dumps([{"at": t.isoformat() + "Z", "by": by, "action": k, "remark": r} for k, t, by, r in said])
    db.add_all([a, FncEstablishment(tenant_id=tenant, app_no=a.app_no, kind=kind, part=part, beds=beds, licence_no=licence_no)])
    await db.commit()
    return a


async def _trades(db: AsyncSession, s: Dict[str, Any], tenant: str) -> None:
    """Licensed trades that gave a Fire NOC number: two in force, one that ended, two the register does not have."""
    rows = {k: sorted((r for r in await trades_needing(db, tenant) if r["categoryCode"] == k and not r["upin"]), key=lambda r: r["licenceNo"]) for k in ("lodge", "hall", "fuel")}
    if min(len(x) for x in rows.values()) < 2:
        return
    lodge, hall, fuel = rows["lodge"], rows["hall"], rows["fuel"]
    given = []
    for r, use, kind, spot, size, beds, ends in ((lodge[0], "HOTEL", "HOTEL", (18.0021, 79.5794), (12, 4, 480, 60), 32, 410), (hall[0], "ASSEMBLY", "CINEMA", (17.9742, 79.6018), (9, 2, 810, 450), None, 220), (lodge[1], "HOTEL", "HOTEL", (17.9655, 79.5921), (11, 3, 450, 48), 26, -24)):
        a = await _held(db, s, tenant, r["name"], r["address"], None, spot, use, kind, size, r["ownerName"], r["ownerMobile"], ends, beds=beds, licence_no=r["licenceNo"])
        given.append((r, a.certificate_no, a.valid_until.date()))
    given += [(hall[1], "TSFS/WGL/2024/0318", None), (fuel[0], "FNOC-7741", None)]
    ids = {e.licence_no: e.id for e in (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant, TrlEstablishment.licence_no.in_([r["licenceNo"] for r, _, _ in given])))).scalars().all()}
    db.add_all([TrlRegistration(tenant_id=tenant, establishment_id=ids[r["licenceNo"]], kind="FIRE_NOC", number=no, valid_to=end) for r, no, end in given])
    await db.commit()


async def _fire(db: AsyncSession, s: Dict[str, Any], tenant: str, ago: int, b: Optional[FncBuilding], cause: str, text: str, reach: int, engines: int, station: str, loss: str, hurt: int = 0, place: Optional[str] = None, spot: Optional[List[float]] = None) -> FncFire:
    with days_ago(ago):
        at = utcnow() - datetime.timedelta(hours=5)
        x = FncFire(tenant_id=tenant, fire_no=f"{tenant}-FF-{await next_number(db, tenant, 'fire'):05d}", place=place or b.address, ward_no=b.ward_no if b else 14, lat=spot[0] if spot else b.lat, lng=spot[1] if spot else b.lng, noc_then="NOT_NEEDED", at=at, station=station,
                    reached_at=at + datetime.timedelta(minutes=reach), out_at=at + datetime.timedelta(minutes=reach + 55), engines=engines, cause=cause, text=text, hurt=hurt, died=0, loss=Decimal(loss), photos_json="[]", state="DONE", added_by=OFFICER, added_at=utcnow())
        db.add(x)
        if b is not None:
            await tie(db, s, x, b, OFFICER)
    return x


async def seed_fnc_safety(db: AsyncSession, tenant: str) -> None:
    if await db.scalar(select(FncBuilding.id).where(FncBuilding.tenant_id == tenant).limit(1)):
        return
    s = await settings_of(db, tenant)
    officer, chief = _ctx(tenant, "fire.officer@gwmc.gov.in", OFFICER, "fire_officer"), _ctx(tenant, "commissioner@gwmc.gov.in", CHIEF, "commissioner")
    db.add_all([FncStation(tenant_id=tenant, name=n, address=a, phone=p, lat=lat, lng=lng, engines=e, changed_by=OFFICER) for n, a, p, lat, lng, e in STATIONS])
    db.add_all([FncAuditor(tenant_id=tenant, licence_no=no, name=n, person=p, mobile=m, valid_to=today() + datetime.timedelta(days=d), changed_by=OFFICER) for no, n, p, m, d in AUDITORS])
    # the demo citizen's own building: a hostel whose NOC ends in 25 days, so it can be renewed
    await _held(db, s, tenant, "Sri Sai Ladies Hostel", "Excise colony, Hanamkonda", 48, (18.0112, 79.5437), "HOTEL", "HOSTEL", (13, 4, 1150, 96), "K. Venkateshwarlu", "9848022331", 25, username="citizen@gmail.com", part="Ground to third floor", beds=80)
    await _trades(db, s, tenant)
    await daily(db, tenant)

    # buildings found without a NOC, and what was done about two of them
    with days_ago(50):
        for name, address, ward, lat, lng, occ, h, fl, area, people, haz, owner, mobile in FOUND:
            await add_building(BuildingIn(name=name, address=address, ward_no=ward, lat=lat, lng=lng, occupancy=occ, height_m=h, floors=fl, built_up_sqm=area, occupants=people, hazardous=haz, owner_name=owner, owner_mobile=mobile), officer, db)
    shops, lodge = await _building(db, tenant, "Vijaya Shopping Complex"), await _building(db, tenant, "Old Bus Stand Lodge")

    async def step(ago: int, no: str, kind: str, text: str) -> None:
        with days_ago(ago):
            await give_notice(no, NoticeIn(text=text, served_how="HAND", served_on=today()), officer, db)
    with days_ago(46):
        one = (await open_case(lodge.building_no, CaseIn(ground="NO_NOC", text="The lodge takes guests on four floors with one staircase and no Fire NOC."), officer, db))["caseNo"]
    await step(45, one, "FIRST", "Apply for a Fire NOC and stop taking guests above the ground floor.")
    await step(28, one, "FINAL", "No application was made and guests were found on every floor.")
    with days_ago(18):
        await order(one, OrderIn(text="The lodge is to be emptied and sealed until it holds a Fire NOC."), chief, db)
        await publish(one, PublishIn(on=True), chief, db)
    with days_ago(16):
        c = await db.scalar(select(FncCase).where(FncCase.tenant_id == tenant, FncCase.case_no == one))
        c.state, c.sealed_at, c.sealed_by, c.seal_lat, c.seal_lng, lodge.state = "SEALED", utcnow(), OFFICER, lodge.lat, lodge.lng, "SEALED"
        c.cuts_json = json.dumps([{"code": "POWER", "en": "Electricity", "to": "The electricity company", "letterNo": "FIRE/212", "sentOn": today(), "doneOn": today() + datetime.timedelta(days=2), "restoredOn": None, "by": OFFICER}], default=str)
        note(db, tenant, lodge.building_no, "CASE", "Building sealed", OFFICER)
    with days_ago(20):
        two = (await open_case(shops.building_no, CaseIn(ground="NO_NOC", text="Five floors of shops, 18 m high, in use without a Fire NOC."), officer, db))["caseNo"]
    await step(18, two, "FIRST", "Apply for a Fire NOC and clear the goods from both staircases.")

    # visits: one whose measures ran late, one waiting to be accepted
    cinema, college, hotel = [await _building(db, tenant, n) for n in ("Asian Cinemas, Warangal", "Sri Chaitanya Junior College", "Hotel Ratna Grand")]
    hostel, hospital, mill = [await _building(db, tenant, n) for n in ("Sri Sai Ladies Hostel", "Sri Venkateswara Multi-speciality Hospital", "Kakatiya Textiles Mill")]
    with days_ago(40):
        await _seen(db, s, cinema, "PERIODIC", {"AISLES": "Loose chairs in the balcony aisle", "EXIT_SIGNS": "Two signs not lit"}, "ACCEPTED", "Screen 2 balcony is overcrowded on weekends.")
    with days_ago(9):
        await _seen(db, s, hostel, "PERIODIC", {"ROOM_PLAN": "No plan on the second floor", "EXTINGUISHERS": "Three past their refill date"}, "ACCEPTED", "Otherwise well kept.")
    with days_ago(1):
        v = await db.scalar(select(FncVisit).where(FncVisit.tenant_id == tenant, FncVisit.building_no == college.building_no, FncVisit.state == "DUE"))
        await _seen(db, s, college, "PERIODIC", {"DRILL": "Last drill was over a year ago"}, "REPORTED", "Staircase doors open and clear.", v)

    # audits: one accepted, one the agency is late with
    with days_ago(35):
        for b, who, back in ((hotel, AUDITORS[0], True), (hospital, AUDITORS[1], False)):
            x = FncAudit(tenant_id=tenant, audit_no=f"{tenant}-FA-{await next_number(db, tenant, 'audit'):05d}", building_no=b.building_no, licence_no=who[0], auditor=who[1], why="Its turn", state="ASKED", asked_by=OFFICER, asked_at=utcnow(), due_on=today() + datetime.timedelta(days=21), found_json="[]", photos_json="[]")
            db.add(x)
            note(db, tenant, b.building_no, "AUDIT", f"Audit asked of {who[1]}", OFFICER)
            if back:
                x.state, x.visited_on, x.summary, x.reported_at, x.decided_by, x.decided_at, b.audited_on = "ACCEPTED", today() + datetime.timedelta(days=12), "Alarm panel, pumps and both staircases tried. Kitchen gas needs an outside valve.", utcnow(), OFFICER, utcnow() + datetime.timedelta(days=15), today() + datetime.timedelta(days=12)
                x.found_json = json.dumps([{"code": "KITCHEN_GAS", "en": "Kitchen gas can be shut off from outside", "note": "The valve is inside the kitchen"}])
                await settle(db, {"KITCHEN_GAS": {"ok": False, "en": "Kitchen gas can be shut off from outside", "note": "The valve is inside the kitchen"}}, tenant_id=tenant, building_no=b.building_no, app_no=None, source="AUDIT", source_no=x.audit_no, due=today() + datetime.timedelta(days=45), by=OFFICER)

    # fires: two at the mill within two years, one at the hotel still to be looked at, one in the open
    old = [await _fire(db, s, tenant, 420, mill, "ELECTRICAL", "Short circuit in the carding section; bales near the panel caught fire.", 14, 3, "Warangal fire station", "1850000", 2),
           await _fire(db, s, tenant, 60, mill, "FLAMMABLE", "Solvent vapour caught fire in the dyeing shed. Put out before it reached the store.", 12, 2, "Warangal fire station", "640000")]
    await db.flush()
    for x in old:
        x.state, x.review_text, x.reviewed_by, x.reviewed_at = "DONE", "Panel moved and solvents kept in a store of their own.", OFFICER, x.at + datetime.timedelta(days=6)
        v = await db.scalar(select(FncVisit).where(FncVisit.tenant_id == tenant, FncVisit.fire_no == x.fire_no))
        v.state, v.username, v.person, v.at, v.remark, v.decided_by, v.decided_at = "ACCEPTED", "fire.officer@gwmc.gov.in", OFFICER, x.reviewed_at, x.review_text, CHIEF, x.reviewed_at
    await _fire(db, s, tenant, 3, hotel, "KITCHEN", "Oil fire in the ground floor kitchen, put out with the hotel's own extinguishers.", 7, 1, "Hanamkonda fire station", "85000")
    await _fire(db, s, tenant, 12, None, "WASTE", "Dry leaves and waste burning behind the market; no building touched.", 9, 1, "Hanamkonda fire station", "0", place="Behind the vegetable market, Hanamkonda", spot=[18.0068, 79.5752])

    for no, bar, ago in (("H-01", 3.8, 30), ("H-02", 2.1, 26), ("H-05", 3.4, 12), ("H-08", 1.6, 5)):
        db.add(FncHydrantTest(tenant_id=tenant, hydrant_no=no, bar=bar, by=OFFICER, at=utcnow() - datetime.timedelta(days=ago)))
    bunk = await db.scalar(select(FncApplication).where(FncApplication.tenant_id == tenant, FncApplication.status == "SCRUTINY", FncApplication.building_name.like("Sai Krishna%")))
    if bunk is not None:
        db.add(FncQuery(tenant_id=tenant, app_no=bunk.app_no, question="Send the explosives licence for the underground tanks, with their capacity.", asked_by=OFFICER, asked_at=utcnow() - datetime.timedelta(days=4), papers_json="[]"))
    await db.commit()
    await daily(db, tenant)
    logger.info("Fire NOC demo: the register of buildings, visits, audits, cases and fires added.")
