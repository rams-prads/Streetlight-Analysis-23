"""
Fire NOC seed: the city's rule set (from DEFAULT_SETTINGS), and in development a fire officer account and demo applications
at every stage, spread over the last six months, with a few certificates close to expiry.
"""
import datetime
import json
import logging
import secrets

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.fnc import DEFAULT_SETTINGS, checklist_for, fee_for, grade, utcnow
from app.core.config import settings
from app.core.module_kit import clock_text, commas
from app.core.security import hash_password
from app.db.fnc_models import FncApplication, FncCounter, FncSetting
from app.db.models import ComponentModel, User

logger = logging.getLogger("urban-fnc")
TENANT = "GWMC"
OFFICER = ("fire.officer@gwmc.gov.in", "B. Narsimha (District Fire Officer)", "fire_officer")
DEMO_PASSWORD = "Fire@123"
SHARED = ["commissioner@gwmc.gov.in", "citizen@gmail.com", "cashier@gwmc.gov.in"]

# SRS v0.35 Module 18: the 17 Fire NOC processes (code, name, kind, screen), for the module catalogue and component permissions
FNC_COMPONENTS = [
    ("FNC-N01", "Integrate or full mode", "Workflow", "overview"),
    ("FNC-N02", "Applicability rules", "Workflow", "overview"),
    ("FNC-N03", "Provisional NOC at building permission", "Process", "apply"),
    ("FNC-N04", "Occupancy (final) NOC", "Process", "apply"),
    ("FNC-N05", "Renewal and periodic inspection", "Process", "visits"),
    ("FNC-N06", "Fire NOC for establishments", "Process", "trades"),
    ("FNC-N07", "Inspection with checklist", "Process", "visits"),
    ("FNC-N08", "Deficiencies and re-inspection", "Process", "measures"),
    ("FNC-N09", "Third-party fire safety audits", "Process", "audits"),
    ("FNC-N10", "IoT monitoring of fire systems", "Service", "overview"),
    ("FNC-N11", "Enforcement on unsafe buildings", "Process", "unsafe"),
    ("FNC-N12", "Temporary NOCs for events and festival stalls", "Process", "apply"),
    ("FNC-N13", "Fees and refunds", "Service", "applications"),
    ("FNC-N14", "NOC register and verification", "Service", "applications"),
    ("FNC-N15", "GIS fire-risk map", "Service", "map"),
    ("FNC-N16", "Fire incidents and review", "Process", "fires"),
    ("FNC-N17", "Dashboards", "Service", "overview"),
]

# Development only: the demo city's hydrants (once part of DEFAULT_SETTINGS; a city's real register is entered by its fire cell)
DEMO_HYDRANTS = [
    {"id": "H-01", "name": "Hanamkonda chowrasta", "lat": 18.0089, "lng": 79.5627},
    {"id": "H-02", "name": "Kazipet junction", "lat": 17.9790, "lng": 79.5020},
    {"id": "H-03", "name": "Warangal fort road", "lat": 17.9580, "lng": 79.6120},
    {"id": "H-04", "name": "MGM hospital", "lat": 17.9740, "lng": 79.6000},
    {"id": "H-05", "name": "Subedari", "lat": 18.0020, "lng": 79.5560},
    {"id": "H-06", "name": "Station road, Warangal", "lat": 17.9690, "lng": 79.5940},
    {"id": "H-07", "name": "NIT campus gate", "lat": 17.9840, "lng": 79.5310},
    {"id": "H-08", "name": "Hanamkonda bus stand", "lat": 18.0050, "lng": 79.5710},
]


async def seed_fnc_components(db: AsyncSession) -> None:
    """Keeps the module catalogue's Fire NOC components in step with the SRS (the first catalogue listed three)."""
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "FNC"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(FNC_COMPONENTS, start=1):
        row = rows.get(code)
        route = f"/modules/fnc/{screen}"
        if row is None:
            db.add(ComponentModel(parent_module_code="FNC", code=code, name=name, description=f"{name} - Granular RBAC process under FNC",
                                  component_type=kind, route_path=route, frontend_permission_key=f"{code}:VIEW",
                                  backend_api_permission_key=f"FNC:{code}:EXECUTE",
                                  supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"],
                                  dependencies=[], status="Published", display_order=order))
        elif row.name != name or row.route_path != route:
            row.name, row.component_type, row.route_path, row.display_order = name, kind, route, order
            row.description = f"{name} - Granular RBAC process under FNC"
    await db.commit()

# kind, building, address, ward, lat, lng, occupancy, height, floors, built-up, occupants, hazardous, applicant, days ago, stage
DEMO = [
    ("FINAL", "Sri Venkateswara Multi-speciality Hospital", "Hanamkonda main road, Hanamkonda", 14, 18.0070, 79.5650, "HOSPITAL", 28, 7, 9800, 600, "Medical oxygen cylinders", "Dr. K. Ravinder", 170, "issued_soon"),
    ("FINAL", "Asian Cinemas, Warangal", "Station road, Warangal", 35, 17.9700, 79.5960, "ASSEMBLY", 18, 4, 5200, 1200, None, "Asian Cinemas Pvt Ltd", 160, "issued"),
    ("RENEWAL", "Kakatiya Function Hall", "Kazipet road, Kazipet", 22, 17.9810, 79.5070, "ASSEMBLY", 9, 2, 3100, 900, None, "M. Srinivas", 150, "issued_soon"),
    ("FINAL", "Hotel Ratna Grand", "Hanamkonda chowrasta, Hanamkonda", 14, 18.0095, 79.5605, "HOTEL", 21, 6, 4300, 250, None, "Ratna Hotels", 140, "issued"),
    ("FINAL", "Sri Chaitanya Junior College", "Subedari, Hanamkonda", 48, 18.0030, 79.5530, "EDUCATIONAL", 15, 5, 6400, 1500, None, "Sri Chaitanya Educational Society", 120, "issued"),
    ("PROVISIONAL", "Lakshmi Towers (residential)", "Naimnagar, Hanamkonda", 48, 18.0150, 79.5480, "RESIDENTIAL_HIGHRISE", 39, 13, 14200, 520, None, "Lakshmi Constructions", 100, "issued"),
    ("FINAL", "Warangal Agro Godown", "Enumamula market yard, Warangal", 56, 17.9890, 79.6240, "STORAGE", 10, 1, 7600, 40, "Pesticides and fertiliser", "Telangana Agro Traders", 75, "inspection_failed"),
    ("FINAL", "Kakatiya Textiles Mill", "Industrial estate, Mulugu road", 56, 17.9960, 79.6080, "INDUSTRIAL", 14, 3, 18500, 420, "Dyes and solvents", "Kakatiya Textiles Ltd", 60, "inspected_ok"),
    ("EVENT", "Bathukamma celebrations, Hanamkonda grounds", "Public Gardens, Hanamkonda", 14, 18.0040, 79.5690, "EVENT", 6, 1, 12000, 8000, None, "Ward 14 Bathukamma committee", 40, "inspection_set"),
    ("FINAL", "Big Bazaar Mall", "Hanamkonda-Warangal road", 35, 17.9930, 79.5800, "COMMERCIAL", 22, 5, 11800, 2200, None, "Future Retail Ltd", 25, "inspection_set"),
    ("PROVISIONAL", "MGM Nursing Hostel", "MGM campus, Warangal", 35, 17.9750, 79.6010, "RESIDENTIAL_HIGHRISE", 24, 8, 5600, 380, None, "Kakatiya Medical College", 18, "scrutiny"),
    ("FINAL", "Sai Krishna Petrol Bunk and store", "Kazipet bypass", 22, 17.9750, 79.4990, "COMMERCIAL", 6, 1, 600, 30, "Petrol and diesel storage", "Sai Krishna Fuels", 12, "scrutiny"),
    ("RENEWAL", "Little Flowers High School", "Kazipet", 22, 17.9830, 79.5150, "EDUCATIONAL", 12, 4, 3900, 1100, None, "Little Flowers Educational Trust", 6, "fee_due"),
    ("FINAL", "Ganesh Fireworks store", "Old Warangal", 56, 17.9560, 79.6170, "STORAGE", 5, 1, 450, 10, "Fireworks", "Ganesh Traders", 30, "rejected"),
    ("PROVISIONAL", "Green Valley Apartments", "Excise colony, Hanamkonda", 48, 18.0120, 79.5420, "RESIDENTIAL_HIGHRISE", 17, 6, 4800, 300, None, "citizen", 3, "fee_due_citizen"),
]


def _ev(at: datetime.datetime, by: str, action: str, remark: str) -> dict:
    return {"at": at.isoformat() + "Z", "by": by, "action": action, "remark": remark}


async def seed_fnc_data(db: AsyncSession) -> None:
    """The first part of the module, then what was added to it since."""
    from app.db.fnc_safety_seed import seed_fnc_safety
    from app.db.fnc_work_seed import seed_fnc_work
    await _seed_first(db)
    if settings.ENVIRONMENT != "development":
        return
    from app.db.fin_seed import seed_module_posting
    await seed_module_posting(db, "FNC")
    await seed_fnc_work(db, TENANT)
    await seed_fnc_safety(db, TENANT)


async def _seed_first(db: AsyncSession) -> None:
    upgrade_fees = False
    for key, value in DEFAULT_SETTINGS.items():
        row = await db.get(FncSetting, (TENANT, key))
        if row is None:
            db.add(FncSetting(tenant_id=TENANT, key=key, value_json=json.dumps(value)))
        elif key == "fees" and json.loads(row.value_json or "{}").get("version", 1) < value.get("version", 1):
            # the sample fee rule gave way to the department's published one: move the setting over (demo fees follow below)
            row.value_json = json.dumps(value)
            upgrade_fees = True
        elif key == "checklist":
            # measures added to the default list later (the fire tower from 24 m) join a city's list once; nothing is removed
            have = json.loads(row.value_json or "[]")
            codes = {c.get("code") for c in have}
            added = [c for c in value if c["code"] not in codes and c.get("fromHeightM")]
            if added:
                row.value_json = json.dumps(have + added)
    await db.commit()
    await seed_fnc_components(db)
    if settings.ENVIRONMENT != "development":
        return
    hydrants = await db.get(FncSetting, (TENANT, "hydrants"))
    if hydrants is not None and not json.loads(hydrants.value_json or "[]"):
        hydrants.value_json = json.dumps(DEMO_HYDRANTS)
        await db.commit()
    username, name, role = OFFICER
    if await db.scalar(select(User.id).where(User.username == username)) is None:
        db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD), full_name=name,
                    role=role, assigned_modules="FNC"))
    for user in (await db.execute(select(User).where(or_(User.username.in_(SHARED), User.role == "super_admin")))).scalars().all():
        mods = [m for m in (user.assigned_modules or "").split(",") if m]
        if "FNC" not in mods:
            user.assigned_modules = ",".join(mods + ["FNC"])
    await db.commit()
    if upgrade_fees:
        rows = (await db.execute(select(FncApplication).where(FncApplication.tenant_id == TENANT))).scalars().all()
        for a in rows:
            a.fee = fee_for(DEFAULT_SETTINGS, a.kind, a.height_m, a.built_up_sqm, a.occupancy)
        await db.commit()
        logger.info("Fire NOC fees moved to the department's published rates for %s applications.", len(rows))
    if await db.scalar(select(FncApplication.id).where(FncApplication.tenant_id == TENANT).limit(1)):
        return
    s = DEFAULT_SETTINGS
    now = utcnow()
    officer = name
    for i, (kind, bname, addr, ward, lat, lng, occ, h, fl, area, people, haz, applicant, ago, stage) in enumerate(DEMO, start=1):
        score, g, reasons = grade(s, occ, h, people, area, bool(haz))
        created = now - datetime.timedelta(days=ago, hours=i)
        citizen = applicant == "citizen"
        a = FncApplication(
            tenant_id=TENANT, app_no=f"{TENANT}-FNC-{i:07d}", kind=kind, building_name=bname, address=addr, ward_no=ward, lat=lat, lng=lng,
            occupancy=occ, height_m=h, floors=fl, built_up_sqm=area, occupants=people, hazardous_storage=haz,
            applicant_name="K. Venkateshwarlu" if citizen else applicant, applicant_mobile="9848022331" if citizen else None,
            applicant_username="citizen@gmail.com" if citizen else None, channel="PORTAL" if citizen or i % 2 else "COUNTER",
            risk_score=score, risk_grade=g, risk_reasons_json=json.dumps(reasons), fee=fee_for(s, kind, h, area, occ),
            status="FEE_DUE", checklist_json="{}", created_at=created, updated_at=created)
        if kind == "EVENT":
            a.event_from, a.event_to = now + datetime.timedelta(days=5), now + datetime.timedelta(days=7)
        ev = [_ev(created, a.applicant_name, "RECEIVED", f"Graded {g.lower()} risk ({score} points); fee Rs {commas(a.fee)}")]
        if stage.startswith("fee_due"):
            pass
        else:
            paid = created + datetime.timedelta(hours=5)
            a.fee_paid_at, a.fee_ref, a.status = paid, "SIM-PG-" + secrets.token_hex(4).upper(), "SCRUTINY"
            ev.append(_ev(paid, a.applicant_name, "FEE_PAID", f"Fee of Rs {commas(a.fee)} paid ({a.fee_ref})"))
        if stage in ("inspection_set", "inspected_ok", "inspection_failed", "issued", "issued_soon"):
            when = created + datetime.timedelta(days=4) if stage != "inspection_set" else (now + datetime.timedelta(days=2)).replace(hour=5, minute=30, second=0, microsecond=0) + datetime.timedelta(hours=i % 5)
            a.inspection_at, a.inspector_username, a.inspector_name, a.status = when, username, officer, "INSPECTION"
            ev.append(_ev(created + datetime.timedelta(days=1), officer, "INSPECTION_SET", f"Joint inspection on {clock_text(when)}"))
        if stage in ("inspected_ok", "inspection_failed", "issued", "issued_soon"):
            items = checklist_for(s, g, h)
            checks = {c["code"]: True for c in items}
            if stage == "inspection_failed":
                checks["SPRINKLERS"] = checks.get("SPRINKLERS") and False
                checks["WATER_TANK"] = False
            a.checklist_json = json.dumps(checks)
            a.inspected_at = a.inspection_at + datetime.timedelta(hours=2)
            missing = [c["en"] for c in items if not checks.get(c["code"])]
            a.inspection_remark = "Sprinkler heads missing in the basement; no fire water tank." if missing else "Systems tested and working."
            ev.append(_ev(a.inspected_at, officer, "INSPECTED", "All safety measures in place" if not missing else
                          f"{len(missing)} not in place: " + "; ".join(missing)))
            if missing:
                a.deficiency_due_at = a.inspected_at + datetime.timedelta(days=int(s["deficiencyDays"][g]))
                ev.append(_ev(a.inspected_at, officer, "DEFICIENCY_NOTICE",
                              f"Put the {len(missing)} missing measures in place by {a.deficiency_due_at:%d %b %Y}"))
        if stage in ("issued", "issued_soon"):
            issued = a.inspected_at + datetime.timedelta(days=2)
            n = i
            a.certificate_no, a.verify_code = f"{TENANT}/FNOC/{issued:%Y}/{n:05d}", secrets.token_hex(5).upper()
            a.issued_at, a.issued_by_name, a.status = issued, officer, "ISSUED"
            a.valid_until = now + datetime.timedelta(days=20 + i * 2) if stage == "issued_soon" else issued + datetime.timedelta(days=365 * s["validityYears"][g])
            ev.append(_ev(issued, officer, "ISSUED", f"Fire NOC {a.certificate_no} issued, valid until {a.valid_until:%d %b %Y}"))
        if stage == "rejected":
            a.status, a.decision_remark = "REJECTED", "A fireworks store is not allowed in a residential lane under the zoning rules."
            ev.append(_ev(created + datetime.timedelta(days=3), officer, "REJECTED", a.decision_remark))
        a.events_json = json.dumps(ev)
        a.updated_at = now
        db.add(a)
    db.add(FncCounter(tenant_id=TENANT, name="application", value=len(DEMO)))
    db.add(FncCounter(tenant_id=TENANT, name="certificate", value=len(DEMO)))
    await db.commit()
    logger.info("Fire NOC demo data seeded.")
