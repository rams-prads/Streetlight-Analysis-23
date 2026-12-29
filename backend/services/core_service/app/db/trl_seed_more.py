"""
Sample data (development only) for what came after Trade Licences' six phases: a city where low-risk licences renew by themselves and for up to three years, an ATM with
its place in the building, enterprises whose numbers wait to be looked up, applications of the state single window, and the vending committee's meetings, charter and audit.
Runs once, on a city that has none of it.
"""
import datetime
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import dumps, today
from app.db.trl_models import TrlApplication, TrlCitizenLink, TrlCounter, TrlEstablishment, TrlSetting, TrlTradeCategory, TrlTvcDecision, TrlTvcMember, TrlVendor
from app.db.trl_more_models import TrlEnterprise, TrlSocialAudit, TrlSpot, TrlTvcMeeting, TrlTvcReason, TrlVendCharter, TrlVendorFile, TrlWindowCase

logger = logging.getLogger("urban-trl")
TENANT = "GWMC"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"

CHARTER = [("Every vendor in the city is counted at least once in five years, free of charge.", None), ("A certificate of vending is given after a spot is allotted.", 30),
           ("Thirty days' written notice is given before any move, and never during a festival week.", None), ("Goods that spoil are given back the same day.", 0),
           ("Other goods are given back after the fine is paid.", 2), ("A complaint to the dispute committee is answered.", 30)]


async def seed_more(db: AsyncSession) -> None:
    if await db.scalar(select(TrlVendCharter.id).where(TrlVendCharter.tenant_id == TENANT).limit(1)):
        return
    ests = (await db.execute(select(TrlEstablishment, TrlTradeCategory).join(TrlTradeCategory, TrlTradeCategory.id == TrlEstablishment.category_id)
                             .where(TrlEstablishment.tenant_id == TENANT, TrlEstablishment.status == "IN_FORCE").order_by(TrlEstablishment.licence_no))).all()
    if not ests:
        return
    from app.api.v1.trl.common import DEFAULT_SETTINGS
    now = today()
    db.add(TrlSetting(tenant_id=TENANT, key="renewal", value_json=dumps({**DEFAULT_SETTINGS["renewal"], "autoRenewal": True, "maxYears": 3}), effective_from=now, created_by="seed"))

    # where parts of buildings are
    for app in (await db.execute(select(TrlApplication).where(TrlApplication.tenant_id == TENANT, TrlApplication.kind == "PART_AREA"))).scalars().all():
        db.add(TrlSpot(tenant_id=TENANT, application_id=app.id, establishment_id=app.establishment_id, kind="ATM", floor_no=0))

    # enterprises, some still to be looked up
    mills = [e for e, c in ests if c.class_code == "E"][:4]
    for i, est in enumerate(mills):
        found = i % 2 == 0
        db.add(TrlEnterprise(tenant_id=TENANT, establishment_id=est.id, kind="INDUSTRY", scale=("SMALL", "MICRO", "MEDIUM", "MICRO")[i], udyam_no=f"UDYAM-TS-31-00{41870 + i * 137}", check_state="FOUND" if found else "PENDING",
                             checked_by=OFFICER if found else None, checked_on=now - datetime.timedelta(days=20 + i) if found else None))
    offices = [e for e, c in ests if c.risk == "LOW" and c.class_code != "E"][:2]
    for est, kind, number in zip(offices, ("STARTUP", "MSME_SERVICE"), ("DIPP48213", "UDYAM-TS-31-0052118")):
        db.add(TrlEnterprise(tenant_id=TENANT, establishment_id=est.id, kind=kind, scale=None if kind == "STARTUP" else "MICRO", udyam_no=number if kind != "STARTUP" else None,
                             startup_no=number if kind == "STARTUP" else None, check_state="PENDING", no_visits_until=now.replace(day=1) + datetime.timedelta(days=700)))

    # the state's applications already here
    for i, app in enumerate((await db.execute(select(TrlApplication).where(TrlApplication.tenant_id == TENANT, TrlApplication.channel == "SINGLE_WINDOW").order_by(TrlApplication.application_no))).scalars().all(), start=1):
        db.add(TrlWindowCase(tenant_id=TENANT, window_ref=f"SW-{app.received_on.year}-{70410 + i}", application_id=app.id, received_on=app.received_on, decide_by=app.received_on + datetime.timedelta(days=30), loaded_by=OFFICER))
        if app.is_msme and app.udyam_no:
            db.add(TrlEnterprise(tenant_id=TENANT, application_id=app.id, establishment_id=app.establishment_id, kind="INDUSTRY", scale="SMALL", udyam_no=app.udyam_no, check_state="PENDING"))

    # street vending: two certificates about to end, with a nominee
    ending = (await db.execute(select(TrlVendor).where(TrlVendor.tenant_id == TENANT, TrlVendor.status == "CERTIFIED").order_by(TrlVendor.survey_no).limit(3))).scalars().all()
    for i, v in enumerate(ending):
        if i < 2:
            v.valid_to, v.issued_on = now + datetime.timedelta(days=35 + 12 * i), now + datetime.timedelta(days=36 + 12 * i) - datetime.timedelta(days=1096)
        family = v.name.split()[-1]
        db.add(TrlVendorFile(tenant_id=TENANT, vendor_id=v.id, place="Beside the bus shelter", timing="7 am to 1 pm", since_year=2014 + i, nominee_name=f"{('Lalitha', 'Mahesh', 'Sujatha')[i]} {family}",
                             nominee_relation=("SPOUSE", "CHILD", "SPOUSE")[i], counted_by=INSPECTOR, counted_on=datetime.date(v.survey_year, 8, 4 + i)))

    # the committee
    members = (await db.execute(select(TrlTvcMember.name).where(TrlTvcMember.tenant_id == TENANT).order_by(TrlTvcMember.name))).scalars().all()
    decisions = (await db.execute(select(TrlTvcDecision).where(TrlTvcDecision.tenant_id == TENANT).order_by(TrlTvcDecision.decided_on.desc()).limit(2))).scalars().all()
    if members and decisions:
        held_on = decisions[0].decided_on
        no = f"TM-{held_on.year}-001"
        db.add(TrlTvcMeeting(tenant_id=TENANT, meeting_no=no, on_date=held_on, place="Council hall, main office", agenda_json=dumps(["Vendors in the way of ambulances", "Spots kept for the vendors who move"]), status="HELD",
                             present_json=dumps(list(members[:14])), members_then=len(members), created_by=OFFICER,
                             minutes="The committee heard the vendors of the junction and the traffic police. It agreed that the vendors move together and keep their neighbours."))
        db.add(TrlTvcReason(tenant_id=TENANT, decision_id=decisions[0].id, meeting_no=no, reason="The vendors stand where vehicles turn, and two were hurt this year. The new place has the same customers and is a few minutes' walk away."))
        db.add(TrlTvcMeeting(tenant_id=TENANT, meeting_no=f"TM-{now.year}-002", on_date=now + datetime.timedelta(days=16), place="Council hall, main office", created_by=OFFICER,
                             agenda_json=dumps(["Lottery for the free spots", "Hours of the night market in summer", "Findings of the last social audit"])))
        db.add(TrlCounter(tenant_id=TENANT, name=f"vending-meeting-{now.year}", value=2))
    db.add(TrlVendCharter(tenant_id=TENANT, version=1, items_json=dumps([{"promise": p, "days": d} for p, d in CHARTER]), published_on=now - datetime.timedelta(days=120), published_by=OFFICER))
    audited = datetime.date.fromisoformat(DEFAULT_SETTINGS["vending.committee"]["lastAudit"])
    db.add(TrlSocialAudit(tenant_id=TENANT, audit_no=f"SA-{audited.year}-001", on_date=audited, auditor="Ward volunteers with the vendors' association", vendors_heard=64, created_by=OFFICER,
                          findings_json=dumps([{"text": "Some vendors did not know they could name a nominee.", "action": "Told at every zone, and asked at renewal.", "doneOn": (audited + datetime.timedelta(days=40)).isoformat()},
                                               {"text": "The night market has no toilet nearby.", "action": None, "doneOn": None}])))
    db.add(TrlCounter(tenant_id=TENANT, name=f"vending-audit-{audited.year}", value=1))
    await db.flush()

    # the trades matched to a property, told to the other modules once, so the first list is not empty; the demo trader's own are told when they next change
    from app.api.v1.trl.publish import publish
    mine = set((await db.execute(select(TrlCitizenLink.establishment_id).where(TrlCitizenLink.tenant_id == TENANT))).scalars().all())
    for est, _ in [r for r in ests if r[0].ptx_property_id and r[0].id not in mine][:8]:
        await publish(db, est, "system", "AGAIN")
    await db.commit()
    logger.info("Trade licence sample data for enterprises, the single window and the vending committee seeded (development only).")
