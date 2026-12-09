"""
Trade Licences phase 2 sample data (development only): which trades need a Fire NOC, food safety or another registration
before their licence (TRL-T16, T17); a trade for ATMs, kiosks and towers (TRL-T02); applications waiting on the licensing
desk, one fee due and one sent back; a licence and an application for the demo citizen; and the Finance mapping that lets
licence money post (I-09). Each part runs once and leaves a city that already has its own data alone.
"""
import datetime
import logging
import uuid
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import dumps, loads, today
from app.core.trl_calc import (
    concession_applies, due_date, licence_year_of, rupees, temporary_days, temporary_fee, work_out, working_json, year_end, year_label, year_start,
)
from app.db.models import Ward
from app.db.trl_models import (
    TrlApplication, TrlApplicationNote, TrlCategoryNeed, TrlCitizenLink, TrlCounter, TrlEstablishment, TrlFeeSchedule, TrlLicenceYear,
    TrlRegistration, TrlTradeCategory, TrlTradeClass,
)

logger = logging.getLogger("urban-trl")

TENANT = "GWMC"
OFFICER = "licensing.officer@gwmc.gov.in"
INSPECTOR = "licensing.inspector@gwmc.gov.in"
CITIZEN = "citizen@gmail.com"

# trade code -> [(registration, needed above this area in sq ft, needed above this many units)]
NEEDS = {
    "medical": [("DRUG_LICENCE", None, None)],
    "clinic": [("FIRE_NOC", 5000, None)],
    "tiffin": [("FOOD_SAFETY", None, None)],
    "bakery": [("FOOD_SAFETY", None, None)],
    "tea": [("FOOD_SAFETY", None, None)],
    "lodge": [("FIRE_NOC", None, None), ("FOOD_SAFETY", None, None), ("POLICE", None, None)],
    "hall": [("FIRE_NOC", None, None)],
    "hostel": [("FIRE_NOC", None, 25), ("POLICE", None, None)],
    "stay": [("POLICE", None, None)],
    "godown": [("FIRE_NOC", 5000, None)],
    "fuel": [("FIRE_NOC", None, None), ("PETROLEUM", None, None), ("POLLUTION", None, None)],
    "lpg": [("FIRE_NOC", None, None), ("PETROLEUM", None, None)],
    "meat": [("FOOD_SAFETY", None, None)],
    "mill": [("FIRE_NOC", 10000, None), ("FOOD_SAFETY", None, None), ("POLLUTION", None, None)],
    "press": [("POLLUTION", None, None)],
}


def sample_pdf(title: str) -> bytes:
    """A one-page PDF that says it is a sample, standing in for a document a trader would attach."""
    text = f"SAMPLE DOCUMENT - {title}".replace("(", "[").replace(")", "]").replace("\\", "/")
    content = f"BT /F1 20 Tf 60 760 Td ({text}) Tj 0 -30 Td /F1 12 Tf (Sample data for the PUROJAS demonstration. Not a real document.) Tj ET"
    content_bytes = content.encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content_bytes) + content_bytes + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def _documents(names: List[str]) -> str:
    from app.api.v1.trl.uploads import STORAGE_DIR
    folder = STORAGE_DIR / TENANT
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for name in names:
        ref = f"{uuid.uuid4().hex}.pdf"
        (folder / ref).write_bytes(sample_pdf(name))
        out.append({"name": name, "ref": ref})
    return dumps(out)


async def seed_needs(db: AsyncSession) -> None:
    if await db.scalar(select(TrlCategoryNeed.id).where(TrlCategoryNeed.tenant_id == TENANT).limit(1)):
        return
    cats = {c.code: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT))).scalars().all()}
    for code, needs in NEEDS.items():
        if code in cats:
            for kind, above_area, above_units in needs:
                db.add(TrlCategoryNeed(tenant_id=TENANT, category_id=cats[code].id, kind=kind, above_area=above_area, above_units=above_units))
    if "atm" not in cats and await db.scalar(select(TrlTradeClass.id).where(TrlTradeClass.tenant_id == TENANT, TrlTradeClass.code == "A")):
        order = await db.scalar(select(func.max(TrlTradeCategory.display_order)).where(TrlTradeCategory.tenant_id == TENANT)) or 0
        db.add(TrlTradeCategory(tenant_id=TENANT, code="atm", name="ATM, kiosk or telecom tower", class_code="A", risk="LOW", is_general=False,
                                decide_days=7, display_order=order + 1))
    await db.commit()


async def _properties(db: AsyncSession) -> List[Tuple]:
    """Property Tax demo properties, largest built area first: (property, built sq ft)."""
    from app.db.ptx_models import PtxFloor, PtxProperty
    built = func.coalesce(func.sum(PtxFloor.builtup_sqft), 0)
    return (await db.execute(select(PtxProperty, built).outerjoin(PtxFloor, (PtxFloor.property_id == PtxProperty.id) & PtxFloor.is_current.is_(True))
                             .where(PtxProperty.tenant_id == TENANT, PtxProperty.status == "ACTIVE")
                             .group_by(PtxProperty.id).order_by(built.desc(), PtxProperty.upin))).all()


def _at(day: datetime.date, hour: int = 11) -> datetime.datetime:
    """A time on a day, in UTC, as the notes keep it (11 am India time by default)."""
    return datetime.datetime.combine(day, datetime.time(hour, 0)) - datetime.timedelta(hours=5, minutes=30)


async def seed_desk(db: AsyncSession) -> None:
    """Sample applications for the licensing desk, and the demo citizen's licence and application. Once only."""
    if await db.scalar(select(TrlApplication.id).where(TrlApplication.tenant_id == TENANT).limit(1)):
        return
    from app.api.v1.trl.common import new_application_no, person_label
    from app.api.v1.trl.licensing import road_from_address
    from app.db.ptx_models import PtxCitizenLink

    cats = {c.code: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT))).scalars().all()}
    classes = {c.code: c for c in (await db.execute(select(TrlTradeClass).where(TrlTradeClass.tenant_id == TENANT))).scalars().all()}
    now = today()
    schedule = await db.scalar(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == TENANT, TrlFeeSchedule.effective_from <= now)
                               .order_by(TrlFeeSchedule.effective_from.desc()).limit(1))
    wards = (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all()
    if not schedule or not wards or not all(c in cats for c in ("fuel", "hostel", "mill", "hall", "stay", "kirana", "atm")):
        return
    rules = loads(schedule.rules_json, {})
    year = licence_year_of(now)
    labels = {u: await person_label(db, u, r) for u, r in ((OFFICER, "Licensing officer"), (INSPECTOR, "Licensing inspector"))}
    props = await _properties(db)
    mine = (await db.execute(select(PtxCitizenLink).where(PtxCitizenLink.tenant_id == TENANT, func.lower(PtxCitizenLink.username) == CITIZEN,
                                                          PtxCitizenLink.relation == "OWN"))).scalars().all()
    mine_ids = {m.property_id for m in mine}
    # places that hold no licence yet, so a new trade is not shown inside someone else's hotel
    licensed = set((await db.execute(select(TrlEstablishment.ptx_property_id).where(TrlEstablishment.tenant_id == TENANT,
                                                                                    TrlEstablishment.ptx_property_id.is_not(None)))).scalars().all())
    others = [(p, b) for p, b in props if p.id not in mine_ids and p.id not in licensed and float(b or 0) > 0]
    if len(others) < 4:
        return

    def fee_for(code: str, area: int = 0, width: float = 0, units: int = 0, msme: bool = False):
        cls = classes[cats[code].class_code]
        return work_out(rules, cls.basis, cls.code, area=area, width=width, units=units, concession=concession_applies(rules, msme, year, year))

    def place(prop) -> Dict:
        return {"ward_id": prop.ward_id, "door_no": prop.door_no, "road_name": road_from_address(prop), "ptx_property_id": prop.id,
                "property_upin": prop.upin}

    async def make(*, code: Optional[str], kind: str, status: str, trade_name: str, applicant: str, mobile: str, received: datetime.date,
                   working: Dict, where: Dict, submitted_by: str = "counter@gwmc.gov.in", channel: str = "PORTAL", tenure: Optional[str] = None,
                   area: int = 0, width: float = 0, units: int = 0, regs: Tuple = (), documents: Tuple = (), notes: Tuple = (),
                   decided: Optional[datetime.date] = None, conditions: Tuple = (), **extra) -> TrlApplication:
        cat = cats[code] if code else None
        days = cat.decide_days if cat else 3
        if kind == "PART_AREA":
            days = max(days, 7)
        app = TrlApplication(tenant_id=TENANT, application_no=await new_application_no(db, TENANT), kind=kind, status=status, channel=channel,
                             category_id=cat.id if cat else None, trade_name=trade_name, applicant_name=applicant, applicant_mobile=mobile,
                             tenure=tenure, area_sqft=area, road_width_ft=width, units=units, fee=working["total"],
                             working_json=dumps(working_json(working)), schedule_id=schedule.id, documents_json=_documents(list(documents)),
                             declarations_json=dumps([]), conditions_json=dumps(list(conditions)), received_on=received,
                             due_on=due_date(received, days) if status in ("WITH_DESK", "RETURNED") else None, decided_on=decided,
                             decided_by=OFFICER if decided else None, submitted_by=submitted_by, **where, **extra)
        app.created_at = app.updated_at = _at(received, 10)
        db.add(app)
        await db.flush()
        for kind_code, number, valid_to in regs:
            db.add(TrlRegistration(tenant_id=TENANT, application_id=app.id, kind=kind_code, number=number, valid_to=valid_to))
        for day, note_kind, author, text in notes:
            label = labels.get(author) or ("System" if author == "system" else f"{applicant}, applicant")
            db.add(TrlApplicationNote(tenant_id=TENANT, application_id=app.id, kind=note_kind, author=author, author_label=label, text=text,
                                      created_at=_at(day, 11 if note_kind != "SYSTEM" else 10)))
        return app

    def ago(days: int) -> datetime.date:
        return now - datetime.timedelta(days=days)

    big, second, third = others[0][0], others[1][0], others[2][0]
    industrial_ward = wards[min(8, len(wards) - 1)]

    # a fuel station on leased open land, not yet in Property Tax: the service time ran out two days ago
    received = ago(17)
    bypass_ward = wards[min(14, len(wards) - 1)]
    await make(code="fuel", kind="NEW", status="WITH_DESK", trade_name="Bharat Fuel Station", applicant="Anil Yadav", mobile="9100771204",
               received=received, working=fee_for("fuel", area=5200, width=60), tenure="RENT", area=5200, width=60,
               where={"ward_id": bypass_ward.id, "door_no": "Sy. No. 214", "road_name": f"{bypass_ward.ward_name} Bypass Road"},
               regs=(("FIRE_NOC", "FN-2026-0291", datetime.date(2029, 9, 30)), ("PETROLEUM", "P/SC/TS/14/2291", datetime.date(2030, 12, 31)),
                     ("POLLUTION", "CTO-2026-0418", datetime.date(2031, 3, 31))),
               documents=("Lease deed", "Site plan", "Fire NOC", "Petroleum storage licence", "Consent to operate"),
               notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 15):%d %b %Y}."),
                      (received, "APPLICANT", "applicant", "New dealership on the bypass: three underground tanks of 20 kl each."),
                      (ago(3), "INSPECTION", INSPECTOR, "Inspected with the fire officer. Tanks, earthing, sand buckets and extinguishers in order. "
                                                       "Recommend approval.")))
    # a hostel above 25 beds: the inspector found two things to fix
    received = ago(5)
    await make(code="hostel", kind="NEW", status="WITH_DESK", trade_name="Annapurna Ladies Hostel", applicant="Padma Reddy", mobile="9100663318",
               received=received, working=fee_for("hostel", units=42), where=place(second), tenure="RENT", units=42,
               regs=(("FIRE_NOC", "FN-2026-0318", datetime.date(2029, 8, 12)), ("POLICE", "PS-2026-0118", None)),
               documents=("Rent agreement", "Owner's consent", "Fire NOC", "Police registration"),
               notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 7):%d %b %Y}."),
                      (received, "APPLICANT", "applicant", "42 beds on three floors. Breakfast and dinner served."),
                      (ago(2), "INSPECTION", INSPECTOR, "Inspected. 40 beds in use. The fire extinguisher on the second floor is past its refill date, "
                                                       "and the terrace stair has no exit sign. Fit to license with these two as conditions.")))
    # a festival stall
    kite_from = datetime.date(now.year + (1 if now.month > 1 or now.day > 3 else 0), 1, 10)
    kite_to = kite_from + datetime.timedelta(days=6)
    kite_ward = wards[min(3, len(wards) - 1)]
    received = ago(1)
    await make(code=None, kind="TEMPORARY", status="WITH_DESK", trade_name="Sameer Kite Stall", applicant="Sameer Shaikh", mobile="9100552047",
               received=received, working=temporary_fee(rules, temporary_days(kite_from, kite_to)),
               where={"ward_id": kite_ward.id, "place_note": f"Open plot beside {kite_ward.ward_name} Main Road"}, activity="Kites and cotton manja",
               temp_from=kite_from, temp_to=kite_to, documents=("Plot booking receipt",),
               notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 3):%d %b %Y}."),
                      (received, "APPLICANT", "applicant", "Kite and cotton manja stall for the Sankranti week. No glass-coated manja.")))
    # an ATM in part of a building
    received = ago(3)
    await make(code="atm", kind="PART_AREA", status="WITH_DESK", trade_name="City Co-operative Bank ATM", applicant="City Co-operative Bank",
               mobile="9100448810", received=received, working=fee_for("atm", area=60, width=40), where=place(third), tenure="RENT", area=60, width=40,
               documents=("Owner's consent for 60 sq ft", "Floor sketch"),
               notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 7):%d %b %Y}."),
                      (received, "APPLICANT", "applicant", "ATM with one machine. No cash kept beyond the machine.")))
    # a food unit from the state single window, with the MSME concession; its Fire NOC is not yet issued
    received = ago(9)
    await make(code="mill", kind="NEW", status="WITH_DESK", trade_name="Deccan Agro Foods", applicant="Ravi Kumar", mobile="9100339921",
               received=received, working=fee_for("mill", area=12000, msme=True), channel="SINGLE_WINDOW",
               where={"ward_id": industrial_ward.id, "road_name": f"{industrial_ward.ward_name} Industrial Area", "door_no": "Plot 14"},
               area=12000, is_msme=True, udyam_no="UDYAM-TS-09-0031872",
               regs=(("FOOD_SAFETY", "23626012000417", datetime.date(2031, 11, 15)), ("POLLUTION", "CTE-2026-0233", datetime.date(2031, 6, 30))),
               documents=("Allotment letter", "Udyam certificate", "Consent to establish", "Plant layout"),
               notes=((received, "SYSTEM", "system", "Received from the state single window with the Udyam registration. "
                                                     f"A decision is due by {due_date(received, 15):%d %b %Y}."),
                      (ago(4), "STAFF", OFFICER, "Fire NOC applied for with the Fire department on the applicant's word; ask for its number before approval.")))
    # a function hall, approved: the fee is due
    received, decided = ago(8), ago(2)
    area = min(8000, int(float(others[0][1]))) or 8000
    await make(code="hall", kind="NEW", status="PAYMENT_DUE", trade_name="Sri Sai Convention Hall", applicant="Prakash Reddy", mobile="9100225568",
               received=received, decided=decided, working=fee_for("hall", area=area, width=40), where=place(big), tenure="OWN", area=area, width=40,
               regs=(("FIRE_NOC", "FN-2026-0275", datetime.date(2029, 4, 30)),), documents=("Sale deed", "Fire NOC", "Parking plan"),
               notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 7):%d %b %Y}."),
                      (ago(4), "INSPECTION", INSPECTOR, "Inspected. Two fire exits, extinguishers in date, parking for 60 cars. Recommend approval."),
                      (decided, "DECISION", OFFICER, "Approved. Fire exits and parking are adequate.")))

    # the demo citizen: a kirana licensed since 2021 on their own property, and a homestay application sent back
    if mine:
        from app.db.ptx_models import PtxProperty
        home = await db.get(PtxProperty, mine[0].property_id)
        citizen_name = "K. Venkateshwarlu"
        if home is not None and not await db.scalar(select(TrlCitizenLink.id).where(TrlCitizenLink.tenant_id == TENANT,
                                                                                     TrlCitizenLink.username == CITIZEN)):
            counter = await db.scalar(select(TrlCounter).where(TrlCounter.tenant_id == TENANT, TrlCounter.name == "licence").with_for_update())
            if counter is None:
                await db.commit()
                return
            counter.value += 1
            est = TrlEstablishment(tenant_id=TENANT, licence_no=f"TL-{counter.value}", name="Sri Venkateswara Kirana and General Stores",
                                   owner_name=citizen_name, owner_mobile=mine[0].mobile_number, category_id=cats["kirana"].id, ward_id=home.ward_id,
                                   door_no=home.door_no, road_name=road_from_address(home), road_width_ft=30, area_sqft=220,
                                   ptx_property_id=home.id, property_upin=home.upin, status="IN_FORCE", first_year=year - 5, valid_to=year_end(year))
            db.add(est)
            await db.flush()
            schedules = (await db.execute(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == TENANT).order_by(TrlFeeSchedule.effective_from))).scalars().all()
            kirana = classes[cats["kirana"].class_code]
            for y in range(year - 5, year + 1):
                sched = [x for x in schedules if x.effective_from <= year_start(y)][-1]
                w = work_out(loads(sched.rules_json, {}), kirana.basis, kirana.code, area=220, width=30)
                paid_on = year_start(y) - datetime.timedelta(days=9) if y > year - 5 else datetime.date(y, 6, 14)
                # the next receipt number of that year, so the year's series has no gap and no clash
                prefix = f"TLR/{year_label(y)}/"
                used = (await db.execute(select(TrlLicenceYear.receipt_no).where(TrlLicenceYear.tenant_id == TENANT,
                                                                                 TrlLicenceYear.receipt_no.like(f"{prefix}%")))).scalars().all()
                number = max((int(n[len(prefix):]) for n in used if n and n[len(prefix):].isdigit()), default=0) + 1
                db.add(TrlLicenceYear(tenant_id=TENANT, establishment_id=est.id, year=y, outcome="NEW" if y == year - 5 else "ON_TIME", fee=w["total"],
                                      late_percent=0, late_fee=0, paid=w["total"], paid_on=paid_on, receipt_no=f"{prefix}{number:06d}",
                                      pay_mode="UPI", schedule_id=sched.id, working_json=dumps(working_json(w))))
                await db.flush()
            db.add(TrlCitizenLink(tenant_id=TENANT, username=CITIZEN, establishment_id=est.id, how="APPLIED"))
        stay_home = (await db.get(PtxProperty, mine[1].property_id)) if len(mine) > 1 else home
        if stay_home is not None:
            received, decided = ago(6), ago(1)
            await make(code="stay", kind="NEW", status="RETURNED", trade_name="Venkateshwara Homestay", applicant=citizen_name,
                       mobile=mine[0].mobile_number, received=received, decided=decided, working=fee_for("stay", units=3),
                       where=place(stay_home), tenure="OWN", units=3, submitted_by=CITIZEN, documents=("Photos of the rooms",),
                       notes=((received, "SYSTEM", "system", f"Received through the portal. A decision is due by {due_date(received, 7):%d %b %Y}."),
                              (received, "APPLICANT", "applicant", "Three rooms on the first floor for visitors to the Thousand Pillar Temple."),
                              (decided, "DECISION", OFFICER, "Sent back. A homestay needs its police registration. Register the homestay "
                                                            "with the local police station and send the number.")))
    await db.commit()
    logger.info("Trade licence sample applications seeded (development only).")


async def seed_phase3(db: AsyncSession) -> None:
    """
    Phase 3 sample data, once only: the demo citizen's bakery that has not renewed this year; a change, a move and a closing
    on the licensing desk; and a hotel's petition against its 50% late fee.
    """
    from app.db.trl_models import TrlCase, TrlChangeRequest
    if await db.scalar(select(TrlCase.id).where(TrlCase.tenant_id == TENANT).limit(1)) or \
            await db.scalar(select(TrlChangeRequest.id).where(TrlChangeRequest.tenant_id == TENANT).limit(1)):
        return
    from app.api.v1.trl.common import new_application_no, new_case_no
    from app.api.v1.trl.licensing import road_from_address
    from app.db.ptx_models import PtxCitizenLink, PtxProperty

    now = today()
    year = licence_year_of(now)
    cats = {c.code: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT))).scalars().all()}
    classes = {c.code: c for c in (await db.execute(select(TrlTradeClass).where(TrlTradeClass.tenant_id == TENANT))).scalars().all()}
    schedules = (await db.execute(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == TENANT).order_by(TrlFeeSchedule.effective_from))).scalars().all()
    if not schedules or not all(c in cats for c in ("bakery", "kirana", "medical", "textile")):
        return
    current = [s for s in schedules if s.effective_from <= now][-1]
    labels = {OFFICER: "K. Lavanya, Licensing officer", INSPECTOR: "K. Naresh, Licensing inspector"}

    def fee_of(code: str, *, area: int = 0, width: float = 0, units: int = 0, on: datetime.date = now):
        sched = [s for s in schedules if s.effective_from <= on][-1]
        cls = classes[cats[code].class_code]
        return sched, work_out(loads(sched.rules_json, {}), cls.basis, cls.code, area=area, width=width, units=units)

    def ago(days: int) -> datetime.date:
        return now - datetime.timedelta(days=days)

    async def next_receipt(y: int) -> str:
        prefix = f"TLR/{year_label(y)}/"
        used = (await db.execute(select(TrlLicenceYear.receipt_no).where(TrlLicenceYear.tenant_id == TENANT,
                                                                         TrlLicenceYear.receipt_no.like(f"{prefix}%")))).scalars().all()
        return f"{prefix}{max((int(n[len(prefix):]) for n in used if n and n[len(prefix):].isdigit()), default=0) + 1:06d}"

    # ---- the demo citizen's bakery, not renewed for this year ----
    mine = (await db.execute(select(PtxCitizenLink).where(PtxCitizenLink.tenant_id == TENANT, func.lower(PtxCitizenLink.username) == CITIZEN,
                                                          PtxCitizenLink.relation == "OWN"))).scalars().all()
    counter = await db.scalar(select(TrlCounter).where(TrlCounter.tenant_id == TENANT, TrlCounter.name == "licence").with_for_update())
    if mine and counter is not None:
        home = await db.get(PtxProperty, mine[-1].property_id)
        counter.value += 1
        bakery = TrlEstablishment(tenant_id=TENANT, licence_no=f"TL-{counter.value}", name="Lakshmi Sweets and Bakery", owner_name="K. Venkateshwarlu",
                                  owner_mobile=mine[0].mobile_number, category_id=cats["bakery"].id, ward_id=home.ward_id, door_no=home.door_no,
                                  road_name=road_from_address(home), road_width_ft=24, area_sqft=560, ptx_property_id=home.id, property_upin=home.upin,
                                  status="NOT_RENEWED", first_year=year - 4, valid_to=year_end(year - 1))
        db.add(bakery)
        await db.flush()
        for y in range(year - 4, year + 1):
            sched, w = fee_of("bakery", area=560, width=24, on=year_start(y))
            if y == year:
                db.add(TrlLicenceYear(tenant_id=TENANT, establishment_id=bakery.id, year=y, outcome="NOT_RENEWED", fee=w["total"], late_percent=0,
                                      late_fee=0, paid=0, schedule_id=sched.id, working_json=dumps(working_json(w))))
            else:
                paid_on = datetime.date(y, 5, 9) if y == year - 4 else year_start(y) - datetime.timedelta(days=12)
                db.add(TrlLicenceYear(tenant_id=TENANT, establishment_id=bakery.id, year=y, outcome="NEW" if y == year - 4 else "ON_TIME",
                                      fee=w["total"], late_percent=0, late_fee=0, paid=w["total"], paid_on=paid_on, receipt_no=await next_receipt(y),
                                      pay_mode="UPI", schedule_id=sched.id, working_json=dumps(working_json(w))))
            await db.flush()
        db.add(TrlCitizenLink(tenant_id=TENANT, username=CITIZEN, establishment_id=bakery.id, how="APPLIED"))

    # ---- a change, a move and a closing on the desk ----
    async def first_in_force(code: str, min_area: int = 0):
        return await db.scalar(select(TrlEstablishment).join(TrlLicenceYear, (TrlLicenceYear.establishment_id == TrlEstablishment.id) &
                                                             (TrlLicenceYear.year == year))
                               .where(TrlEstablishment.tenant_id == TENANT, TrlEstablishment.category_id == cats[code].id,
                                      TrlEstablishment.status == "IN_FORCE", TrlLicenceYear.outcome == "ON_TIME", TrlEstablishment.area_sqft >= min_area,
                                      TrlEstablishment.owner_name != "K. Venkateshwarlu")
                               .order_by(TrlEstablishment.licence_no).limit(1))

    async def snapshot(est: TrlEstablishment) -> Dict:
        ward = await db.get(Ward, est.ward_id)
        return {"tradeName": est.name, "categoryId": est.category_id, "trade": (await db.get(TrlTradeCategory, est.category_id)).name,
                "areaSqft": est.area_sqft, "units": est.units, "roadWidthFt": est.road_width_ft, "ownerName": est.owner_name,
                "propertyUpin": est.property_upin,
                "place": ", ".join(x for x in (est.door_no, est.road_name, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)}

    async def ask(est: TrlEstablishment, *, kind: str, received: datetime.date, days: int, note: str, after: Dict, working=None, fee=Decimal("0"),
                  paid=Decimal("0"), place: Optional[Dict] = None, documents: Tuple = (), close_from=None, staff: Tuple = ()):
        p = place or {"ward_id": est.ward_id, "door_no": est.door_no, "road_name": est.road_name, "ptx_property_id": est.ptx_property_id,
                      "property_upin": est.property_upin}
        app = TrlApplication(tenant_id=TENANT, application_no=await new_application_no(db, TENANT), kind=kind, status="WITH_DESK", channel="PORTAL",
                             category_id=after.get("categoryId") or est.category_id, trade_name=after.get("tradeName") or est.name,
                             applicant_name=est.owner_name, applicant_mobile=est.owner_mobile, road_width_ft=after.get("roadWidthFt") or est.road_width_ft,
                             area_sqft=after.get("areaSqft") or est.area_sqft, units=est.units, is_msme=est.is_msme, fee=fee,
                             working_json=dumps(working_json(working)) if working else None, schedule_id=current.id if working else None,
                             documents_json=_documents(list(documents)), received_on=received, due_on=due_date(received, days),
                             establishment_id=est.id, licence_no=est.licence_no, submitted_by="counter@gwmc.gov.in",
                             tenure=p.get("tenure"), **{k: v for k, v in p.items() if k != "tenure"})
        app.created_at = app.updated_at = _at(received, 10)
        db.add(app)
        await db.flush()
        db.add(TrlChangeRequest(tenant_id=TENANT, application_id=app.id, establishment_id=est.id, before_json=dumps(await snapshot(est)),
                                after_json=dumps({**(await snapshot(est)), **after}), paid_this_year=paid, close_from=close_from))
        db.add(TrlApplicationNote(tenant_id=TENANT, application_id=app.id, kind="SYSTEM", author="system", author_label="System",
                                  text=f"Received through the portal for licence {est.licence_no}. A decision is due by {due_date(received, days):%d %b %Y}.",
                                  created_at=_at(received, 10)))
        db.add(TrlApplicationNote(tenant_id=TENANT, application_id=app.id, kind="APPLICANT", author="applicant", author_label=f"{est.owner_name}, licensee",
                                  text=note, created_at=_at(received, 11)))
        for day, who, text in staff:
            db.add(TrlApplicationNote(tenant_id=TENANT, application_id=app.id, kind="INSPECTION", author=who, author_label=labels[who], text=text,
                                      created_at=_at(day, 12)))
        return app

    shop = await first_in_force("kirana", 150)
    if shop is not None:
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == shop.id, TrlLicenceYear.year == year))
        area = shop.area_sqft + 60
        _, w = fee_of("kirana", area=area, width=shop.road_width_ft)
        paid = rupees(row.fee)
        await ask(shop, kind="CHANGE", received=ago(12), days=7, after={"areaSqft": area}, working=w, fee=max(w["total"] - paid, Decimal("0")), paid=paid,
                  note="Extended the shop front to add a mobile recharge counter and a stationery rack.", documents=("Revised shop sketch",),
                  staff=((ago(10), INSPECTOR, f"Visited. Front extended, {area} sq ft measured. Nothing unsafe. Recommend approval."),))
    medical = await first_in_force("medical")
    licensed = set((await db.execute(select(TrlEstablishment.ptx_property_id).where(TrlEstablishment.tenant_id == TENANT,
                                                                                    TrlEstablishment.ptx_property_id.is_not(None)))).scalars().all())
    new_place = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == TENANT, PtxProperty.status == "ACTIVE",
                                                          PtxProperty.id.notin_(licensed or {""}), PtxProperty.id.notin_({m.property_id for m in mine} or {""}))
                                .order_by(PtxProperty.upin.desc()).limit(1))
    if medical is not None and new_place is not None:
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == medical.id, TrlLicenceYear.year == year))
        _, w = fee_of("medical", area=300, width=40)
        paid = rupees(row.fee)
        await ask(medical, kind="SHIFT", received=ago(5), days=7, after={"areaSqft": 300, "roadWidthFt": 40, "propertyUpin": new_place.upin,
                                                                       "place": ", ".join(x for x in (new_place.door_no, road_from_address(new_place)) if x)},
                  working=w, fee=max(w["total"] - paid, Decimal("0")), paid=paid,
                  place={"ward_id": new_place.ward_id, "door_no": new_place.door_no, "road_name": road_from_address(new_place),
                         "ptx_property_id": new_place.id, "property_upin": new_place.upin, "tenure": "RENT"},
                  note="Moving opposite the district hospital from next month; a bigger shop on a wider road.",
                  documents=("Rent agreement", "Owner's consent", "Drug licence with the new address"))
    textiles = await first_in_force("textile", 500)
    if textiles is not None:
        await ask(textiles, kind="SURRENDER", received=ago(2), days=3, after={}, close_from=ago(2), documents=("Surrender letter", "Original licence"),
                  note="Closing the shop after many years. The original licence is returned with this letter.")

    # ---- a hotel's petition against its 50% late fee ----
    hotel = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == TENANT, TrlEstablishment.name == "Hotel Kakatiya Residency"))
    if hotel is not None:
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == hotel.id, TrlLicenceYear.year == year))
        if row is not None and row.late_fee and row.paid:
            filed = ago(17)
            db.add(TrlCase(tenant_id=TENANT, case_no=await new_case_no(db, TENANT), kind="REVISION", establishment_id=hotel.id, status="OPEN",
                           reason="We could not renew without the Fire NOC, which the Fire department renewed only in July. We ask that the late fee be waived.",
                           year=year, amount=row.late_fee, filed_on=filed, hearing_on=filed + datetime.timedelta(days=30), filed_by="counter@gwmc.gov.in",
                           notes_json="[]"))
    await db.commit()
    logger.info("Trade licence phase 3 sample data seeded (development only).")


async def seed_gst(db: AsyncSession) -> None:
    """
    GST numbers in the demo data, so the register, a trade's record, the desk and the trader's own licences show one. Most trades
    of any size are registered for GST and the smallest are not; the demo trader runs all three of their places under one number,
    as one business does. Each is a made-up number in the right shape, for the state of the city's own GST registration in
    Finance. It tops up what is missing and never changes a number already there, so it can run on every start.
    """
    import random
    from app.api.v1.trl.licensing import GST, city_gst_state
    from app.core.fin_calc import gstin_check_digit
    state = await city_gst_state(db, TENANT)
    if not state:
        return
    letters = "ABCDEFGHJKLMNPRSTUVWXYZ"

    def number(rnd: random.Random, holder: str) -> str:
        # the fourth letter of a PAN says what holds it: P a person, F a firm, C a company
        pan = "".join(rnd.choice(letters) for _ in range(3)) + holder + rnd.choice(letters) + f"{rnd.randint(1000, 9999)}" + rnd.choice(letters)
        first = f"{state}{pan}1Z"
        return first + gstin_check_digit(first)

    held = set((await db.execute(select(TrlRegistration.establishment_id).where(
        TrlRegistration.tenant_id == TENANT, TrlRegistration.kind == GST, TrlRegistration.establishment_id.is_not(None)))).scalars().all())
    mine = {r[0] for r in (await db.execute(select(TrlCitizenLink.establishment_id).where(TrlCitizenLink.tenant_id == TENANT))).all()}
    # how likely a trade is to be registered: by its class and the size of the place it uses
    chance = {"C": 0.95, "D": 0.95, "E": 1.0, "H": 0.6, "S": 0.35}
    rows = (await db.execute(select(TrlEstablishment.id, TrlEstablishment.licence_no, TrlEstablishment.area_sqft, TrlTradeCategory.class_code)
                             .join(TrlTradeCategory, TrlTradeCategory.id == TrlEstablishment.category_id)
                             .where(TrlEstablishment.tenant_id == TENANT).order_by(TrlEstablishment.licence_no))).all()
    added = 0
    for est_id, licence_no, area, cls in rows:
        if est_id in held or est_id in mine:
            continue
        rnd = random.Random(f"gst:{licence_no}")
        by_size = 0.9 if (area or 0) >= 1200 else 0.6 if (area or 0) >= 400 else 0.25
        if rnd.random() < chance.get(cls, by_size):
            db.add(TrlRegistration(tenant_id=TENANT, establishment_id=est_id, kind=GST, number=number(rnd, "C" if cls == "E" else rnd.choice("PPF"))))
            added += 1
    # the demo trader's places share one number
    if mine:
        owned = [e for e in mine if e not in held]
        shared = number(random.Random("gst:demo-trader"), "P")
        for est_id in owned:
            db.add(TrlRegistration(tenant_id=TENANT, establishment_id=est_id, kind=GST, number=shared))
            added += 1
    # applications the desk is working on: the larger new ones give one
    apps = (await db.execute(select(TrlApplication).where(TrlApplication.tenant_id == TENANT, TrlApplication.kind.in_(["NEW", "PART_AREA"])))).scalars().all()
    given = set((await db.execute(select(TrlRegistration.application_id).where(
        TrlRegistration.tenant_id == TENANT, TrlRegistration.kind == GST, TrlRegistration.application_id.is_not(None)))).scalars().all())
    for a in apps:
        if a.id in given or a.establishment_id or a.status == "RETURNED" or (a.area_sqft or 0) < 1000 and a.units < 20:
            continue
        db.add(TrlRegistration(tenant_id=TENANT, application_id=a.id, kind=GST, number=number(random.Random(f"gst:{a.application_no}"), "C")))
        added += 1
    await db.flush()
    # a business that has a GST number has a PAN in it, and the fourth letter of a PAN says what kind of body holds it
    from app.db.trl_models import TrlBusinessProfile
    holders = {"P": "INDIVIDUAL", "F": "PARTNERSHIP", "C": "COMPANY", "H": "HUF", "T": "TRUST", "A": "TRUST"}
    have = {(r[0], r[1]) for r in (await db.execute(select(TrlBusinessProfile.establishment_id, TrlBusinessProfile.application_id)
                                                     .where(TrlBusinessProfile.tenant_id == TENANT))).all()}
    have_est = {e for e, _ in have if e}
    have_app = {a for _, a in have if a}
    for reg in (await db.execute(select(TrlRegistration).where(TrlRegistration.tenant_id == TENANT, TrlRegistration.kind == GST))).scalars().all():
        if (reg.establishment_id and reg.establishment_id in have_est) or (reg.application_id and reg.application_id in have_app):
            continue
        pan = reg.number[2:12]
        db.add(TrlBusinessProfile(tenant_id=TENANT, establishment_id=reg.establishment_id, application_id=reg.application_id,
                                  constitution=holders.get(pan[3], "OTHER"), pan=pan))
        added += 1
    await db.commit()
    if added:
        logging.getLogger(__name__).info("Trade licences: %s demo GST numbers and business details added", added)
