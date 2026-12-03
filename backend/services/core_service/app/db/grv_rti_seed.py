"""
Right to Information (GRV-G20..G25) start-up data.

Always (any environment): the corporation's RTI units with their Public Information Officer (PIO), assistant PIOs and first
appellate authority, and the 17 items of the Section 4(1)(b) proactive disclosure register. Who holds each post and each item's
text are PLACEHOLDERS until the city confirms them; they are changed on the RTI screens, never in code.

Development only: about ten demo applications in every state (waiting for the fee, with the PIO, late, waiting for the copy fee,
answered, transferred, in first appeal, at the Information Commission), made through the module's own functions.
"""
import datetime
import json
import logging
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import (
    GrvCounter, GrvDepartment, GrvRtiAppeal, GrvRtiApplication, GrvRtiDisclosure, GrvRtiEvent, GrvRtiUnit, utcnow,
)

logger = logging.getLogger(__name__)

TENANT = "GWMC"
NODAL = "grievance.officer@gwmc.gov.in"
APPELLATE = "addl.commissioner@gwmc.gov.in"
COUNTER = "csc.operator@gwmc.gov.in"
DEMO_DOC = "0000000000000000000000000a0d0c01.pdf"  # a stored upload reference, so the demo replies' documents open


def _demo_pdf() -> bytes:
    """A one-page PDF saying it is a demo document."""
    nl = b"\n"
    text = b"BT /F1 18 Tf 72 720 Td (PUROJAS demo RTI reply document) Tj 0 -28 Td /F1 12 Tf (Test system only.) Tj ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(text)).encode() + b" >>" + nl + b"stream" + nl + text + nl + b"endstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4" + nl, []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj".encode() + nl + body + nl + b"endobj" + nl
    xref = len(out)
    rows = [f"xref", f"0 {len(objs) + 1}", "0000000000 65535 f "] + [f"{o:010d} 00000 n " for o in offsets]
    rows += [f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>", "startxref", str(xref), "%%EOF", ""]
    return out + nl.join(r.encode() for r in rows)


# code, English, Telugu, what it holds, PIO, assistant PIOs, appellate authority, words that point to it
UNITS = [
    ("GENERAL", "Commissioner's office and general administration", "కమిషనర్ కార్యాలయం, సాధారణ పరిపాలన",
     "Council and standing committee, staff, budget and accounts, anything not held elsewhere", NODAL, [COUNTER], APPELLATE,
     ["council", "committee", "meeting", "minutes", "staff", "salary", "budget", "accounts", "recruitment", "transfer order"]),
    ("REVENUE", "Revenue: property tax and trade licences", "రెవెన్యూ: ఆస్తి పన్ను, ట్రేడ్ లైసెన్సులు",
     "Assessments, demand and collection, mutations, trade licences", "revenue.officer@gwmc.gov.in", [COUNTER], APPELLATE,
     ["property tax", "assessment", "mutation", "demand", "collection", "trade licence", "arrears", "tax"]),
    ("WATER", "Water supply and sewerage", "నీటి సరఫరా, మురుగునీరు",
     "Connections, tanker trips, water quality, pipelines and sewer lines", "water.officer@gwmc.gov.in", [COUNTER], APPELLATE,
     ["water", "tanker", "pipeline", "tap", "connection", "sewer", "water quality", "bore"]),
    ("ENGINEERING", "Engineering: roads, drains and street lights", "ఇంజనీరింగ్: రోడ్లు, కాలువలు, వీధి దీపాలు",
     "Works, estimates, tenders, work orders, contractor bills, street lights", "ee.engineering@gwmc.gov.in", [COUNTER], APPELLATE,
     ["road", "drain", "tender", "work order", "contractor", "estimate", "street light", "bill", "cc road", "culvert"]),
    ("HEALTH", "Public health and sanitation", "ప్రజారోగ్యం, పారిశుధ్యం",
     "Sanitation staff and vehicles, garbage, births and deaths, mosquito control", "health.officer@gwmc.gov.in", [COUNTER], APPELLATE,
     ["sanitation", "garbage", "sweeper", "birth", "death", "mosquito", "fogging", "dumping yard", "sanitary"]),
    ("PLANNING", "Town planning", "పట్టణ ప్రణాళిక",
     "Building permissions, layouts, setbacks, unauthorised construction notices", "planner@gwmc.gov.in", [COUNTER], APPELLATE,
     ["building permission", "layout", "plan", "setback", "unauthorised", "construction", "demolition", "occupancy"]),
]

# clause, English, Telugu, unit that keeps it, summary (placeholder), days since last review
DISCLOSURES = [
    ("4(1)(b)(i)", "The organisation, its functions and duties", "సంస్థ వివరాలు, విధులు, బాధ్యతలు", "GENERAL",
     "Greater Warangal Municipal Corporation: wards, zones, departments and the services each gives.", 200),
    ("4(1)(b)(ii)", "Powers and duties of officers and employees", "అధికారులు, ఉద్యోగుల అధికారాలు, విధులు", "GENERAL",
     "Powers delegated to the Commissioner, Additional Commissioner, heads of department and ward officers.", 200),
    ("4(1)(b)(iii)", "How decisions are made, with supervision and accountability", "నిర్ణయాలు తీసుకునే విధానం, పర్యవేక్షణ, జవాబుదారీతనం", "GENERAL",
     "Files move from the section to the head of department to the Commissioner; council decides policy.", 380),
    ("4(1)(b)(iv)", "Norms set for doing the work", "విధుల నిర్వహణకు ప్రమాణాలు", "GENERAL",
     "Citizen's charter time limits for each service.", 120),
    ("4(1)(b)(v)", "Rules, regulations, instructions, manuals and records used", "నియమాలు, నిబంధనలు, సూచనలు, మాన్యువల్స్, రికార్డులు", "GENERAL",
     "Telangana Municipalities Act 2019, building rules, accounts manual and the corporation's bye-laws.", 120),
    ("4(1)(b)(vi)", "Kinds of documents held", "దగ్గర ఉన్న పత్రాల రకాలు", "GENERAL",
     "Assessment registers, building files, works files, birth and death registers, council minutes.", 150),
    ("4(1)(b)(vii)", "How the public is consulted on policy", "విధాన రూపకల్పనలో ప్రజల సంప్రదింపులు", "GENERAL",
     "Ward committees and area sabhas; draft bye-laws are published for objections for 30 days.", 150),
    ("4(1)(b)(viii)", "Boards, councils and committees, and whether their meetings are open", "బోర్డులు, కౌన్సిళ్లు, కమిటీలు, సమావేశాలు", "GENERAL",
     "The council, standing committee and ward committees. Council meetings are open to the public.", 90),
    ("4(1)(b)(ix)", "Directory of officers and employees", "అధికారులు, ఉద్యోగుల డైరెక్టరీ", "GENERAL",
     "Names, posts and office telephone numbers, section by section.", 60),
    ("4(1)(b)(x)", "Monthly pay of officers and employees", "అధికారులు, ఉద్యోగుల నెలవారీ వేతనం", "GENERAL",
     "Pay scale and gross monthly pay for each post.", 400),
    ("4(1)(b)(xi)", "Budget of each part, with plans, spending and payments made", "బడ్జెట్ కేటాయింపులు, ప్రణాళికలు, ఖర్చుల నివేదికలు", "REVENUE",
     "Budget estimates and the revised budget for the year, with spending to date.", 100),
    ("4(1)(b)(xii)", "How subsidy schemes are run, amounts and beneficiaries", "సబ్సిడీ పథకాల అమలు, లబ్ధిదారులు", "GENERAL",
     "Housing and livelihood schemes run through the corporation, with beneficiary lists.", 150),
    ("4(1)(b)(xiii)", "Who received concessions, permits or licences", "రాయితీలు, అనుమతులు, లైసెన్సులు పొందినవారు", "PLANNING",
     "Building permissions and occupancy certificates given, month by month.", 30),
    ("4(1)(b)(xiv)", "Information held in electronic form", "ఎలక్ట్రానిక్ రూపంలో ఉన్న సమాచారం", "GENERAL",
     "Property tax, water connections, birth and death records and building permissions are online.", 60),
    ("4(1)(b)(xv)", "How citizens can get information, including reading room hours", "సమాచారం పొందేందుకు పౌరులకు ఉన్న సౌకర్యాలు", "GENERAL",
     "Citizen service centre counters, 10 am to 5 pm on working days; the portal at any time.", 60),
    ("4(1)(b)(xvi)", "Names and details of the Public Information Officers", "ప్రజా సమాచార అధికారుల పేర్లు, హోదాలు, వివరాలు", "GENERAL",
     "See the PIO for each unit on this portal; the first appellate authority is the Additional Commissioner.", 30),
    ("4(1)(b)(xvii)", "Other information as prescribed", "నిర్దేశించిన ఇతర సమాచారం", "GENERAL",
     "Annual RTI returns to the State Information Commission.", 420),
]


async def _seed_reference(db: AsyncSession) -> bool:
    if await db.scalar(select(GrvRtiUnit.id).where(GrvRtiUnit.tenant_id == TENANT)):
        return False
    for i, (code, en, te, subjects, pio, apio, appellate, words) in enumerate(UNITS):
        db.add(GrvRtiUnit(tenant_id=TENANT, code=code, name_en=en, name_te=te, subjects_en=subjects, pio_username=pio,
                          apio_usernames_json=json.dumps(apio), appellate_username=appellate, keywords_json=json.dumps(words), sort_order=i))
    now = utcnow()
    for i, (clause, en, te, unit, summary, age) in enumerate(DISCLOSURES):
        reviewed = now - datetime.timedelta(days=age)
        db.add(GrvRtiDisclosure(tenant_id=TENANT, clause=clause, title_en=en, title_te=te, unit_code=unit, summary=summary,
                                published=True, sort_order=i, updated_by="system.seed", updated_at=reviewed,
                                review_due_at=reviewed + datetime.timedelta(days=365)))
    await db.commit()
    return True


async def _ctx(db: AsyncSession, username: str, roles: set):
    from app.api.v1.grv.common import GrvContext, loads
    ctx = GrvContext(tenant_id=TENANT, sub_tenant_id=None, user={}, username=username, roles=roles, ip="127.0.0.1")
    for d in (await db.execute(select(GrvDepartment).where(GrvDepartment.tenant_id == TENANT))).scalars().all():
        if d.officer_username == username:
            ctx.officer_of.add(d.code)
        if username in loads(d.field_usernames_json, []):
            ctx.field_of.add(d.code)
    for u in (await db.execute(select(GrvRtiUnit).where(GrvRtiUnit.tenant_id == TENANT))).scalars().all():
        if u.pio_username == username:
            ctx.pio_of.add(u.code)
        if username in loads(u.apio_usernames_json, []):
            ctx.apio_of.add(u.code)
        if u.appellate_username == username:
            ctx.appellate_of.add(u.code)
    return ctx


async def _shift(db: AsyncSession, rti_no: str, days: float) -> None:
    """Moves everything that has happened to an application so far back in time, so the demo has a history."""
    delta = datetime.timedelta(days=days)
    a = await db.scalar(select(GrvRtiApplication).where(GrvRtiApplication.tenant_id == TENANT, GrvRtiApplication.rti_no == rti_no))
    for col in ("created_at", "received_at", "due_at", "fee_paid_at", "copy_fee_asked_at", "copy_fee_paid_at", "replied_at"):
        if getattr(a, col):
            setattr(a, col, getattr(a, col) - delta)
    for p in (await db.execute(select(GrvRtiAppeal).where(GrvRtiAppeal.application_id == a.id))).scalars().all():
        for col in ("filed_at", "due_at", "hearing_at", "decided_at"):
            if getattr(p, col):
                setattr(p, col, getattr(p, col) - delta)
    for e in (await db.execute(select(GrvRtiEvent).where(GrvRtiEvent.application_id == a.id))).scalars().all():
        e.at = e.at - delta
    await db.commit()


async def _seed_demo(db: AsyncSession) -> None:
    from app.api.v1.grv.rti import act_on_appeal, act_on_application, create_application, file_appeal, pay_fee, run_rti_jobs
    from app.schemas.grv import RtiActionIn, RtiAppealActionIn, RtiAppealIn, RtiCreate, RtiDocument, RtiPayIn

    from app.api.v1.grv.admin import STORAGE_DIR
    folder = STORAGE_DIR / TENANT
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / DEMO_DOC).exists():
        (folder / DEMO_DOC).write_bytes(_demo_pdf())
    citizen = await _ctx(db, "citizen@gmail.com", {"citizen"})
    anitha = await _ctx(db, "anitha@citizen.in", {"citizen"})
    counter = await _ctx(db, COUNTER, {"csc_operator"})
    nodal = await _ctx(db, NODAL, {"grievance_officer"})
    appellate = await _ctx(db, APPELLATE, {"additional_commissioner"})
    pio = {code: await _ctx(db, user, set()) for code, user in
           [("WATER", "water.officer@gwmc.gov.in"), ("REVENUE", "revenue.officer@gwmc.gov.in"),
            ("ENGINEERING", "ee.engineering@gwmc.gov.in"), ("HEALTH", "health.officer@gwmc.gov.in"),
            ("PLANNING", "planner@gwmc.gov.in"), ("GENERAL", NODAL)]}
    pio["GENERAL"].roles = {"grievance_officer"}
    home = "H.No 2-4-118, Subedari, Hanamkonda, Warangal 506001"

    async def new(who, **kw) -> str:
        body = {"applicant_name": "Ravi Kumar", "address": home, "mobile": "9848022331"} | kw
        return (await create_application(RtiCreate(**body), ctx=who, db=db))["rtiNo"]

    async def act(no, who, **kw):
        await act_on_application(no, RtiActionIn(**kw), ctx=who, db=db)

    made: List[str] = []
    # 1. With the PIO, a few days in
    no = await new(citizen, subject="Water tanker trips in ward 14", information="Copies of the log of water tanker trips to ward 14 "
                   "for October and November 2026, with the vehicle numbers and the streets served.")
    await pay_fee(no, RtiPayIn(kind="APPLICATION", mode="ONLINE"), ctx=citizen, db=db)
    await _shift(db, no, 4)
    made.append(no)
    # 2. Saved online, fee not paid yet
    no = await new(citizen, subject="Street light spending in ward 14", information="How much was spent on street light repairs and "
                   "new street lights in ward 14 between April and November 2026, contractor by contractor.")
    await _shift(db, no, 1)
    made.append(no)
    # 3. Taken at the counter with cash; no reply in time: deemed refused
    no = await new(counter, channel="WALK_IN", applicant_name="M. Sudhakar", mobile="9000011102", address="2-4-310, Subedari, Hanamkonda",
                   subject="CC road works in ward 22", information="Copies of the estimate, work order and bills paid for the cement "
                   "concrete road laid in Kazipet railway colony, ward 22, in 2026.", fee_mode="CASH")
    await _shift(db, no, 40)
    made.append(no)
    # 4. Answered in full, after a fee for 12 pages of copies
    no = await new(anitha, applicant_name="K. Anitha", mobile="9100000103", address="H.No 5-9-21, Nakkalagutta, Hanamkonda",
                   subject="Assessment of my property", information="Certified copies of the assessment register entry and the "
                   "measurement sheet for property 1001-014-0021, which was reassessed in 2025.")
    await pay_fee(no, RtiPayIn(kind="APPLICATION", mode="ONLINE"), ctx=anitha, db=db)
    await _shift(db, no, 6)
    await act(no, pio["REVENUE"], action="ASK_COPY_FEE", pages=12)
    await _shift(db, no, 2)
    await pay_fee(no, RtiPayIn(kind="COPIES", mode="ONLINE"), ctx=anitha, db=db)
    await _shift(db, no, 3)
    await act(no, pio["REVENUE"], action="REPLY", decision="GRANTED", remark="Certified copies of the assessment register entry "
              "and the measurement sheet are attached (12 pages).", documents=[RtiDocument(ref=DEMO_DOC, name="Assessment copies.pdf")])
    await _shift(db, no, 10)
    made.append(no)
    # 5. Below the poverty line; refused in part; first appeal with a hearing set
    no = await new(counter, channel="WALK_IN", applicant_name="G. Yellaiah", mobile="9000011301", address="Ward 35, Gandhinagar, Warangal",
                   subject="Sanitation workers in ward 35", information="The list of sanitation workers posted to ward 35, their "
                   "attendance for September 2026 and their home addresses.", is_bpl=True, bpl_card_no="WAP-35-118204")
    await _shift(db, no, 25)
    await act(no, pio["HEALTH"], action="REPLY", decision="PARTLY", remark="The list of workers and their attendance is attached. "
              "Home addresses are personal information and are not given.", grounds=["8(1)(j)"],
              documents=[RtiDocument(ref=DEMO_DOC, name="Ward 35 workers and attendance.pdf")])
    await _shift(db, no, 8)
    await file_appeal(no, RtiAppealIn(level=1, grounds="The attendance sheet has no signatures; I asked for the signed register."),
                      ctx=counter, db=db)
    await _shift(db, no, 5)
    made.append(no)
    # 6. Refused; first appeal dismissed; second appeal at the Commission
    no = await new(citizen, subject="Building permission next door", information="A copy of the building permission and approved plan "
                   "for the three-floor building being built at H.No 2-4-120, Subedari, next to my house.")
    await pay_fee(no, RtiPayIn(kind="APPLICATION", mode="ONLINE"), ctx=citizen, db=db)
    await _shift(db, no, 20)
    await act(no, pio["PLANNING"], action="REPLY", decision="REFUSED", remark="The approved plan was submitted by the owner in "
              "confidence and contains their design. It is not given.", grounds=["8(1)(d)"])
    await _shift(db, no, 10)
    await file_appeal(no, RtiAppealIn(level=1, grounds="A building permission is a public record; the neighbours have a right to see it."),
                      ctx=citizen, db=db)
    await _shift(db, no, 28)
    ap1 = await db.scalar(select(GrvRtiAppeal.appeal_no).join(GrvRtiApplication, GrvRtiApplication.id == GrvRtiAppeal.application_id)
                          .where(GrvRtiApplication.rti_no == no, GrvRtiAppeal.level == 1))
    await act_on_appeal(ap1, RtiAppealActionIn(action="DECIDE", decision="DISMISSED", remark="The PIO's reply is upheld; the plan "
                        "drawings are the owner's commercial design."), ctx=appellate, db=db)
    await _shift(db, no, 12)
    await file_appeal(no, RtiAppealIn(level=2, grounds="Permissions under the building rules must be displayed at the site; refusal is wrong."),
                      ctx=citizen, db=db)
    await _shift(db, no, 6)
    made.append(no)
    # 7. Held by another public authority: transferred
    no = await new(counter, channel="POST", applicant_name="T. Srinivas", mobile="9000011204", address="Kazipet, Warangal 506003",
                   subject="Highway widening near Kazipet", information="The land acquisition notice and compensation paid for the "
                   "national highway widening near Kazipet junction.", fee_mode="POSTAL_ORDER", fee_reference="IPO 47F 228190")
    await _shift(db, no, 3)
    await act(no, nodal, action="TRANSFER_OUT", transfer_to="National Highways Authority of India, Project Implementation Unit, Warangal",
              remark="Land acquisition for the highway is done by NHAI.")
    await _shift(db, no, 9)
    made.append(no)
    # 8. Life or liberty: 48 hours
    no = await new(counter, channel="WALK_IN", applicant_name="B. Lakshmi", mobile="9000011502", address="Ward 56, Hasanparthy, Warangal",
                   subject="Demolition notice on my house", information="Whether a demolition order has been passed for my house at "
                   "Ward 56, and the date set for demolition, as I have been told it will happen tomorrow.", life_liberty=True,
                   unit_code="PLANNING", fee_mode="CASH")
    await _shift(db, no, 0.5)
    made.append(no)
    # 9. Waiting for the fee for copies
    no = await new(citizen, channel="PORTAL", subject="Water quality test reports",
                   information="Copies of the water quality test reports for the Wadepally filter bed for the last six months.")
    await pay_fee(no, RtiPayIn(kind="APPLICATION", mode="ONLINE"), ctx=citizen, db=db)
    await _shift(db, no, 9)
    await act(no, pio["WATER"], action="ASK_COPY_FEE", pages=40)
    await _shift(db, no, 2)
    made.append(no)
    # 10. First appeal allowed: back with the PIO to comply
    no = await new(anitha, applicant_name="K. Anitha", mobile="9100000103", address="H.No 5-9-21, Nakkalagutta, Hanamkonda",
                   subject="Council minutes on parking fees", information="Copies of the council resolution and minutes that "
                   "approved the new parking fees at Hanamkonda bus stand.")
    await pay_fee(no, RtiPayIn(kind="APPLICATION", mode="ONLINE"), ctx=anitha, db=db)
    await _shift(db, no, 32)
    await run_rti_jobs(db, TENANT)
    await file_appeal(no, RtiAppealIn(level=1, grounds="No reply was given within 30 days."), ctx=anitha, db=db)
    await _shift(db, no, 10)
    ap1 = await db.scalar(select(GrvRtiAppeal.appeal_no).join(GrvRtiApplication, GrvRtiApplication.id == GrvRtiAppeal.application_id)
                          .where(GrvRtiApplication.rti_no == no, GrvRtiAppeal.level == 1))
    await act_on_appeal(ap1, RtiAppealActionIn(action="DECIDE", decision="ALLOWED", remark="Council minutes are public records. The "
                        "PIO is to give certified copies free of cost within 15 days."), ctx=appellate, db=db)
    await _shift(db, no, 2)
    made.append(no)
    # a hearing on appeal 5, set last so it stays in the future
    no5 = made[4]
    ap5 = await db.scalar(select(GrvRtiAppeal.appeal_no).join(GrvRtiApplication, GrvRtiApplication.id == GrvRtiAppeal.application_id)
                          .where(GrvRtiApplication.rti_no == no5, GrvRtiAppeal.level == 1))
    when = (datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))) + datetime.timedelta(days=4)).replace(
        hour=11, minute=0, second=0, microsecond=0, tzinfo=None)
    await act_on_appeal(ap5, RtiAppealActionIn(action="HEARING", hearing_at=when.isoformat(), remark="Both sides to attend with records."),
                        ctx=appellate, db=db)
    await run_rti_jobs(db, TENANT)
    db.add(GrvCounter(tenant_id=TENANT, name="rti_seed_done", value=1))
    await db.commit()
    logger.info("RTI demo data: %s applications.", len(made))


async def seed_rti_data(db: AsyncSession, development: bool) -> None:
    created = await _seed_reference(db)
    if created:
        logger.info("RTI units and the Section 4 disclosure register seeded.")
    if not development:
        return
    done = await db.scalar(select(GrvCounter.value).where(GrvCounter.tenant_id == TENANT, GrvCounter.name == "rti_seed_done"))
    if not done and created:
        await _seed_demo(db)
