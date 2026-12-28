"""
Building Permissions seed: the city's rule set (from DEFAULT_SETTINGS), and in development demo applications at every stage
(registration, instant approval, single window, NOCs, site inspection, construction stages with a deviation, occupancy
certificate, rejection and revocation), spread over the last six months. The town planning officer from the main seed
(planner@gwmc.gov.in) works them; the commissioner, the demo citizen and super admins get the module too.
"""
import datetime
import json
import logging
import secrets
from types import SimpleNamespace

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.bpm import DEFAULT_SETTINGS, fees_for, grant_deemed, nocs_for, plan_check, route_for, utcnow
from app.core.config import settings
from app.core.module_kit import commas
from app.db.bpm_models import BpmApplication, BpmCounter, BpmSetting
from app.db.models import User

logger = logging.getLogger("urban-bpm")
TENANT = "GWMC"
OFFICER = "Ananya Sharma (Town Planning Officer)"
AUTO = "TS-bPASS (automatic)"
SHARED = ["commissioner@gwmc.gov.in", "citizen@gmail.com", "planner@gwmc.gov.in", "cashier@gwmc.gov.in"]

# name, address, ward, lat, lng, zone, use, plot, road, near water, height, floors, built-up, footprint, front, rear, side, parking,
# applicant, days ago, stage
DEMO = [
    ("Sri Sai Residency", "Naimnagar, Hanamkonda", 48, 18.0160, 79.5470, "R", "APARTMENT", 1800, 18, False, 17, 5, 4500, 900, 6, 5, 5, 48, "Sri Sai Builders", 175, "oc"),
    ("Kakatiya Commercial Complex", "Hanamkonda-Warangal road", 35, 17.9920, 79.5820, "C", "COMMERCIAL", 2400, 24, False, 21, 6, 7200, 1150, 7, 7, 7, 150, "Kakatiya Estates", 160, "construction_dev"),
    ("Sai Ganesh Apartments", "Kazipet road, Kazipet", 22, 17.9800, 79.5100, "M", "APARTMENT", 1200, 12, False, 15, 5, 3600, 600, 5, 3, 3, 40, "Sai Ganesh Constructions", 140, "construction_plinth"),
    ("Green Meadows Villa", "Excise colony, Hanamkonda", 48, 18.0110, 79.5430, "R", "HOUSE", 300, 9, False, 9, 2, 420, 180, 3, 1.5, 1.5, 0, "P. Sridevi", 120, "approved"),
    ("Small house, Rangampet", "Rangampet, Warangal", 56, 17.9610, 79.6050, "R", "HOUSE", 60, 6, False, 6.5, 2, 88, 44, 1.5, 1, 1, 0, "B. Mallaiah", 110, "commenced"),
    ("Prasad Clinic", "Subedari, Hanamkonda", 48, 18.0025, 79.5545, "C", "INSTITUTIONAL", 450, 12, False, 10, 3, 800, 280, 3, 1.5, 1.5, 12, "Dr. V. Prasad", 95, "approved"),
    ("Anjaneyulu house, Station road", "Station road, Warangal", 35, 17.9685, 79.5950, "R", "HOUSE", 350, 9, False, 10, 3, 600, 200, 3, 1.5, 1.5, 0, "M. Anjaneyulu", 90, "revoked"),
    ("Mulugu Road Workshop", "Industrial estate, Mulugu road", 56, 17.9950, 79.6100, "I", "INDUSTRIAL", 1500, 12, True, 9, 1, 700, 700, 4, 3, 3, 5, "Telangana Engineering Works", 40, "rejected"),
    ("Lake View Towers", "Bhadrakali lake road, Warangal", 35, 17.9930, 79.5880, "R", "APARTMENT", 5000, 30, True, 36, 12, 24000, 2200, 9, 9, 9, 250, "Lake View Developers", 55, "inspected"),
    ("Hanamkonda Function Palace", "Hunter road, Hanamkonda", 14, 18.0060, 79.5720, "C", "ASSEMBLY", 4000, 24, False, 12, 2, 5200, 2000, 6, 4, 4, 160, "Palace Events Pvt Ltd", 22, "scrutiny_late"),
    ("Little Angels School", "Kazipet bypass", 22, 17.9760, 79.5000, "P", "INSTITUTIONAL", 3200, 18, False, 14, 4, 6000, 1500, 5, 3, 3, 95, "Little Angels Educational Society", 20, "inspection_set"),
    ("City Centre Mall", "Hanamkonda chowrasta, Hanamkonda", 14, 18.0090, 79.5610, "C", "COMMERCIAL", 8000, 30, False, 28, 6, 30000, 3800, 8, 8, 8, 620, "City Centre Malls Ltd", 9, "scrutiny"),
    ("Lakshmi Nilayam", "Gopalpur, Hanamkonda", 48, 18.0215, 79.5380, "R", "HOUSE", 260, 9, False, 9, 3, 480, 160, 3, 1.5, 1.5, 0, "G. Lakshmi", 6, "approved"),
    ("Ravi Kumar residence", "Waddepally, Hanamkonda", 48, 18.0180, 79.5540, "R", "HOUSE", 420, 9, False, 10, 3, 700, 260, 3, 1.5, 1.5, 0, "R. Ravi Kumar", 4, "fee_due"),
    ("My house, Excise colony", "Plot 14, Excise colony, Hanamkonda", 48, 18.0125, 79.5415, "R", "HOUSE", 240, 9, False, 9.5, 3, 450, 150, 3, 1.5, 1.5, 0, "citizen", 2, "fee_due_citizen"),
]


def _ev(at: datetime.datetime, by: str, action: str, remark: str) -> dict:
    return {"at": at.isoformat() + "Z", "by": by, "action": action, "remark": remark}


async def seed_bpm_data(db: AsyncSession) -> None:
    """The first part of the module, then what was added to it since."""
    from app.db.bpm_site_seed import seed_bpm_drawing, seed_bpm_site
    from app.db.bpm_work_seed import seed_bpm_work
    await _seed_first(db)
    if settings.ENVIRONMENT != "development":
        return
    from app.db.fin_seed import seed_module_posting
    await seed_module_posting(db, "BPM")
    await seed_bpm_work(db, TENANT, OFFICER)
    await seed_bpm_site(db, TENANT, OFFICER)
    await seed_bpm_drawing(db, TENANT)
    deemed = await grant_deemed(db, TENANT)
    if deemed:
        logger.info("Building Permissions demo: %s deemed approvals.", deemed)


async def _seed_first(db: AsyncSession) -> None:
    for key, value in DEFAULT_SETTINGS.items():
        if await db.get(BpmSetting, (TENANT, key)) is None:
            db.add(BpmSetting(tenant_id=TENANT, key=key, value_json=json.dumps(value)))
    await db.commit()
    if settings.ENVIRONMENT != "development":
        return
    for user in (await db.execute(select(User).where(or_(User.username.in_(SHARED), User.role == "super_admin")))).scalars().all():
        mods = [m for m in (user.assigned_modules or "").split(",") if m]
        if "BPM" not in mods:
            user.assigned_modules = ",".join(mods + ["BPM"])
    await db.commit()
    if await db.scalar(select(BpmApplication.id).where(BpmApplication.tenant_id == TENANT).limit(1)):
        return

    s = DEFAULT_SETTINGS
    now = utcnow()
    counters = {"application": 0, "permit": 0, "oc": 0}
    for (name, addr, ward, lat, lng, zone, use, plot, road, water, height, floors, built, cover, front, rear, side, parking,
         applicant, days, stage) in DEMO:
        b = SimpleNamespace(zone=zone, building_use=use, plot_sqm=plot, road_width_m=road, near_water_body=water, height_m=height,
                            built_up_sqm=built, ground_cover_sqm=cover, setback_front_m=front, setback_rear_m=rear, setback_side_m=side,
                            parking_slots=parking)
        route, _ = route_for(s, plot, height, use)
        checks = plan_check(s, b)
        if not all(c["ok"] for c in checks):
            logger.warning("Demo plan %s breaks a rule; skipped.", name)
            continue
        fee, lines = fees_for(s, route, b)
        nocs = nocs_for(s, b)
        counters["application"] += 1
        created = now - datetime.timedelta(days=days, hours=3)
        citizen = applicant == "citizen"
        a = BpmApplication(
            tenant_id=TENANT, app_no=f"{TENANT}-BPM-{counters['application']:07d}", route=route, project_name=name, address=addr,
            ward_no=ward, survey_no=f"Sy. No. {100 + counters['application'] * 7}", lat=lat, lng=lng, zone=zone, building_use=use,
            plot_sqm=plot, road_width_m=road, near_water_body=1 if water else 0, height_m=height, floors=floors, cellars=1 if built > 5000 else 0,
            built_up_sqm=built, ground_cover_sqm=cover, setback_front_m=front, setback_rear_m=rear, setback_side_m=side, parking_slots=parking,
            applicant_name="K. Venkateshwarlu" if citizen else applicant, applicant_mobile="9849012345" if citizen else None,
            applicant_username="citizen@gmail.com" if citizen else None,
            architect_name=None if route == "EXEMPT" else "Ar. S. Kavitha", architect_licence=None if route == "EXEMPT" else "COA/2009/45871",
            channel="PORTAL" if citizen or route != "SINGLE_WINDOW" else "COUNTER", scrutiny_json=json.dumps(checks), fee=fee,
            fee_lines_json=json.dumps(lines), status="FEE_DUE", checklist_json="{}", stages_json="[]", created_at=created, updated_at=created)
        word = {"EXEMPT": "registration only", "INSTANT": "instant approval", "SINGLE_WINDOW": "single window"}[route]
        events = [_ev(created, "K. Venkateshwarlu" if citizen else applicant, "RECEIVED",
                      f"Plan check passed all {len(checks)} rules; {word}; fee Rs {commas(fee)}" + (" (self-certified by the owner)" if route == "INSTANT" else ""))]
        t = created
        if stage not in ("fee_due", "fee_due_citizen"):
            t = created + datetime.timedelta(days=1)
            a.fee_paid_at, a.fee_ref, a.status = t, "SIM-PG-" + secrets.token_hex(4).upper(), "SCRUTINY"
            events.append(_ev(t, applicant, "FEE_PAID", f"Fee of Rs {commas(fee)} paid ({a.fee_ref})"))
        if stage == "scrutiny_late":
            a.fee_paid_at = now - datetime.timedelta(days=17)
            events[-1]["at"] = a.fee_paid_at.isoformat() + "Z"
        sw = route == "SINGLE_WINDOW"
        if sw and stage in ("inspection_set", "inspected", "rejected", "approved", "commenced", "construction_plinth", "construction_dev", "oc", "revoked"):
            when = now + datetime.timedelta(days=2, hours=4) if stage == "inspection_set" else t + datetime.timedelta(days=5)
            a.inspection_at, a.inspector_username, a.inspector_name, a.status = when.replace(hour=11, minute=0, second=0, microsecond=0), "planner@gwmc.gov.in", OFFICER, "INSPECTION"
            events.append(_ev(t + datetime.timedelta(days=2), OFFICER, "INSPECTION_SET", f"Site inspection on {a.inspection_at:%d %b %Y}"))
            if stage != "inspection_set":
                t = a.inspection_at
                bad = {"ENCROACH"} if stage == "rejected" else set()
                a.checklist_json = json.dumps({c["code"]: c["code"] not in bad for c in s["checklist"]})
                a.inspected_at = t
                a.inspection_remark = "The compound wall sits 2 m into the nala on the east side." if bad else "Site and documents match the plan."
                events.append(_ev(t, OFFICER, "INSPECTED", "Site and documents in order" if not bad else "1 not in order: No encroachment on public land or drains"))
        # NOCs: all in for permits already issued; the first ones in for an inspected application still waiting on others
        if stage in ("inspected",):
            for n in nocs[:2]:
                n["ref"], n["at"] = f"{n['code']}/2026/{secrets.randbelow(9000) + 1000}", (t - datetime.timedelta(days=3)).isoformat() + "Z"
                events.append(_ev(t - datetime.timedelta(days=3), OFFICER, "NOC_RECEIVED", f"{n['en']} received ({n['ref']})"))
        if stage in ("approved", "commenced", "construction_plinth", "construction_dev", "oc", "revoked") and (sw or stage in ("oc", "construction_dev")):
            for n in nocs:
                n["ref"], n["at"] = f"{n['code']}/2026/{secrets.randbelow(9000) + 1000}", (t + datetime.timedelta(days=1)).isoformat() + "Z"
                events.append(_ev(t + datetime.timedelta(days=1), OFFICER, "NOC_RECEIVED", f"{n['en']} received ({n['ref']})"))
        a.nocs_json = json.dumps(nocs)
        if stage == "rejected":
            t = t + datetime.timedelta(days=2)
            a.status, a.decision_remark = "REJECTED", "The building encroaches on the nala buffer. Move the compound wall back and apply again."
            events.append(_ev(t, OFFICER, "REJECTED", a.decision_remark))
        if stage in ("approved", "commenced", "construction_plinth", "construction_dev", "oc", "revoked"):
            t = t + datetime.timedelta(days=2) if sw else t
            counters["permit"] += 1
            by = OFFICER if sw else AUTO
            a.permit_no = f"{TENANT}/BP/{t:%Y}/{counters['permit']:05d}"
            a.verify_code = secrets.token_hex(5).upper()
            a.approved_at, a.approved_by_name, a.status = t, by, "APPROVED"
            a.valid_until = t + datetime.timedelta(days=365 * s["validityYears"])
            word = "Building permit" if sw else ("Registered" if route == "EXEMPT" else "Approved instantly on self-certification")
            events.append(_ev(t, by, "APPROVED", f"{word}; permit {a.permit_no}, valid until {a.valid_until:%d %b %Y}"))
        if stage in ("commenced", "construction_plinth", "construction_dev", "oc"):
            t = t + datetime.timedelta(days=10)
            a.commenced_at, a.status = t, "CONSTRUCTION"
            events.append(_ev(t, applicant, "COMMENCED", "Work commencement notice given"))
        stages = []
        if stage in ("construction_plinth", "construction_dev", "oc"):
            t = t + datetime.timedelta(days=30)
            measured = round(cover * 1.02)
            stages.append({"stage": "PLINTH", "en": "Plinth level", "at": t.isoformat() + "Z", "by": OFFICER, "approvedSqm": cover,
                           "measuredSqm": measured, "deviationPct": round((measured - cover) / cover * 100, 1), "ok": True, "remark": None, "penalty": 0})
            events.append(_ev(t, OFFICER, "STAGE_CHECKED", f"Plinth level: within the plan ({stages[-1]['deviationPct']:+g}%)"))
        if stage in ("construction_dev", "oc"):
            t = t + datetime.timedelta(days=45)
            measured = round(built * (1.09 if stage == "construction_dev" else 1.01))
            dev = round((measured - built) / built * 100, 1)
            ok = dev <= s["deviation"]["tolerancePct"]
            pen = 0 if ok else round((measured - built * (1 + s["deviation"]["tolerancePct"] / 100)) * s["deviation"]["compoundingPerSqm"])
            stages.append({"stage": "ROOF", "en": "Roof level (frame complete)", "at": t.isoformat() + "Z", "by": OFFICER, "approvedSqm": built,
                           "measuredSqm": measured, "deviationPct": dev, "ok": ok,
                           "remark": None if ok else "An extra floor slab over part of the terrace, not in the approved plan.", "penalty": pen})
            a.penalty = pen
            events.append(_ev(t, OFFICER, "STAGE_CHECKED", f"Roof level: within the plan ({dev:+g}%)" if ok else
                              f"Roof level: {dev:+g}% over the plan, beyond the {s['deviation']['tolerancePct']}% allowed; compounding penalty Rs {commas(pen)}"))
        a.stages_json = json.dumps(stages)
        if stage == "oc":
            t = t + datetime.timedelta(days=20)
            counters["oc"] += 1
            a.oc_no, a.oc_issued_at, a.status = f"{TENANT}/OC/{t:%Y}/{counters['oc']:05d}", t, "OC_ISSUED"
            events.append(_ev(t, OFFICER, "OC_ISSUED", f"Occupancy certificate {a.oc_no} issued"))
        # instant permits are verified after issue; the older ones have been, the newest is still waiting
        if route == "INSTANT" and a.approved_at and stage != "revoked" and days > 30:
            events.append(_ev(a.approved_at + datetime.timedelta(days=9), OFFICER, "POST_CHECKED", "Self-certified plan verified on site: it matches"))
        if stage == "revoked":
            t = t + datetime.timedelta(days=12)
            a.status = "REVOKED"
            a.decision_remark = ("Checking the self-certified plan on site found the plot lies in the road-widening line of Station road, "
                                 "which the self-certification hid. Permit revoked.")
            events.append(_ev(t, OFFICER, "REVOKED", a.decision_remark))
        events.sort(key=lambda e: e["at"])
        a.events_json = json.dumps(events)
        a.updated_at = t
        db.add(a)
    for name, value in counters.items():
        db.add(BpmCounter(tenant_id=TENANT, name=name, value=value))
    await db.commit()
    logger.info("Building Permissions demo: %s applications.", counters["application"])
