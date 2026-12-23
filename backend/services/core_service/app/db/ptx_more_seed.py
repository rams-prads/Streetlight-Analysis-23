"""
Development only: sample records for the Property Tax features added after the first demo data (ptx_seed.py), so every new screen opens with
something to look at: show-cause notices at each step, a court case with a stay, concessions, rainwater certificates, a shop on a home, a mobile
tower, a builder's flats, guest rooms, a certificate from Building Permissions, land given up for a road, earlier years and a cut-over check.

It runs after the city's sample roads are on the map, works through the module's own functions, and stands on properties of its own, so the figures
of the first demo properties stay as they were. Each part is separate: one that cannot be added is logged and the rest go on.
"""
import datetime
import logging
from decimal import Decimal
from types import SimpleNamespace
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Ward
from app.db.fin_models import FinHeadMap, FinPeriod
from app.db.ptx_models import PtxCounter, PtxLedger, PtxProperty, PtxRecoveryCase, utcnow
from app.db.ptx_seed import CENTRES, SEED_ACTOR, TENANT

logger = logging.getLogger(__name__)
OFFICER = "revenue.officer@gwmc.gov.in"  # sends the notices, so that the Commissioner can decide them

HOME, SHOP = ("RESIDENTIAL", "RCC"), ("COMMERCIAL", "RCC")
# old number: ward, owner, mobile, door, address, land sq yd, built year, road class, floors [(floor, use and construction, sq ft)], metres north and east of the ward's centre
PLOTS = {
    "OLD-35-1020": (35, "Sri Sai Function Hall", "9100000701", "1-10-60", "Nakkalagutta Main Road", 900, 2014, "MAIN_ROAD", [(0, SHOP, 4200)], 330, 60),
    "OLD-22-1021": (22, "V. Ramulu", "9100000702", "3-9-18", "Excise Colony, Balasamudram", 150, 2009, "STREET", [(0, HOME, 1050)], 310, -40),
    "OLD-22-1022": (22, "P. Sujatha", "9100000703", "3-8-77", "Balasamudram, Hanamkonda", 220, 2017, "STREET", [(0, HOME, 1200), (1, HOME, 1200)], 330, 60),
    "OLD-56-1023": (56, "Balaji Complex", "9100000704", "4-1-72", "Mandi Bazar, Warangal", 260, 2013, "MAIN_ROAD", [(0, SHOP, 1600), (1, HOME, 1600)], 320, 40),
    "OLD-48-1024": (48, "Kakatiya Developers", "9100000705", "5-2-210", "Vidyanagar, Kazipet", 480, 2024, "STREET", [(0, HOME, 4000)], 330, 30),
    "OLD-48-1025": (48, "Srinivasa Steels", "9100000706", "5-3-44", "Industrial Estate, Kazipet", 700, 2003, "MAIN_ROAD", [(0, SHOP, 2600)], 350, -60),
    "OLD-35-1026": (35, "K. Nagamani", "9100000707", "1-12-31", "Green Meadows Avenue, Nakkalagutta", 260, 2012, "STREET", [(0, HOME, 1300)], 340, -30),
    "OLD-56-1027": (56, "Nandini Traders", "9100000708", "4-2-81", "Chowrasta, Warangal", 180, 2006, "MAIN_ROAD", [(0, SHOP, 1400)], 340, -40),
    "OLD-35-1028": (35, "Vacant plot - A. Sridhar", "9100000709", "Plot 12", "Teachers Colony, Nakkalagutta", 300, None, "STREET", [], 360, 10),
}
UNPAID = ("OLD-48-1025", "OLD-56-1027")  # these two owners have paid nothing
SETBACKS = {"OLD-35-1020": (12, 7), "OLD-35-1026": (8, 6.5)}  # approved and measured, in feet


async def seed_ptx_more(db: AsyncSession) -> None:
    if settings.ENVIRONMENT != "development" or await _counter(db, "seed_more_done") or not await _counter(db, "seed_done"):
        return
    wards = {w.ward_number: w.id for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(CENTRES)))).scalars().all()}
    if len(wards) < len(CENTRES):
        return
    parts = (_properties, _opening_in_books, _setbacks, _recovery, _earlier_years, _reliefs, _home_notice, _part_uses, _builder, _guest_rooms, _certificates, _numbers, _cutover)
    for part in parts:
        try:
            await part(db, wards)
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Property tax sample data: %s was left out", part.__name__.strip("_"))
    db.add(PtxCounter(tenant_id=TENANT, name="seed_more_done", value=1))
    await db.commit()


async def _counter(db: AsyncSession, name: str) -> Optional[int]:
    return await db.scalar(select(PtxCounter.value).where(PtxCounter.tenant_id == TENANT, PtxCounter.name == name))


def _ctx(username: str = OFFICER):
    from app.api.v1.ptx.common import PtxContext
    return PtxContext(tenant_id=TENANT, sub_tenant_id=None, user={}, username=username, roles={"super_admin"}, ip="127.0.0.1")


async def _prop(db: AsyncSession, old_no: str) -> PtxProperty:
    found = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == TENANT, PtxProperty.old_assessment_no == old_no))
    if found is None:
        raise LookupError(f"sample property {old_no} is not there")
    return found


# ---- the properties themselves, billed since last year ----

async def _properties(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.arrears import run_interest
    from app.api.v1.ptx.assess import calculate, create_property, new_assessment, raise_demand
    from app.api.v1.ptx.common import balances, dues_total, get_setting, today
    from app.api.v1.ptx.parcels import outline_of
    from app.api.v1.ptx.payments import take_payment
    from app.core.ptx_calc import financial_year_start, period_bounds, periods_between
    from app.db.gis_seed import _parcel

    start = financial_year_start(financial_year_start(today()) - datetime.timedelta(days=1))
    made: List[PtxProperty] = []
    for old_no, (ward_no, owner, mobile, door, street, site, year, road, floors, north, east) in PLOTS.items():
        lat, lng = round(CENTRES[ward_no][0] + north / 111_320, 6), round(CENTRES[ward_no][1] + east / 105_900, 6)
        approved, measured = SETBACKS.get(old_no, (None, None))
        details = {"propertyType": "BUILT" if floors else "VACANT_LAND", "wardId": wards[ward_no], "doorNo": door, "address": f"{door}, {street}", "latitude": lat, "longitude": lng,
                   "siteAreaSqyd": site, "constructionYear": year, "roadClass": road, "approvedSetbackFt": approved, "measuredSetbackFt": measured, "outline": _parcel(lng, lat, site)}
        rows = [{"floorNo": n, "usageCode": use, "constructionCode": built, "builtupSqft": area, "occupancy": "OWNER"} for n, (use, built), area in floors]
        calc = await calculate(db, TENANT, details, rows, start)
        prop = await create_property(db, SEED_ACTOR, TENANT, None, details, rows, [{"fullName": owner, "mobileNumber": mobile}], [], "COUNTER", start, None, old_no)
        await new_assessment(db, SEED_ACTOR, prop, "NEW", calc, start, "FINAL")
        await db.flush()
        (await outline_of(db, TENANT, prop.id)).is_approximate = True  # a sample shape, not a survey
        made.append(prop)
    await db.commit()
    due_days = int(await get_setting(db, TENANT, "demand.dueDaysFromPeriodStart"))
    for period in periods_between(start, today(), await get_setting(db, TENANT, "demand.frequency")):
        first, _ = period_bounds(period)
        for n, prop in enumerate(made):
            await raise_demand(db, SEED_ACTOR, prop, period, on_date=min(first + datetime.timedelta(days=2), today()))
            due, paid_on = dues_total(await balances(db, TENANT, prop.id)), first + datetime.timedelta(days=22 + n)
            if prop.old_assessment_no not in UNPAID and due > 0 and paid_on < today():
                await take_payment(db, SEED_ACTOR, prop, amount=due, mode="UPI", channel="COUNTER", idempotency_key=f"SEED2:{period}:{prop.upin}", on_date=paid_on)
        await db.commit()
        after_due = first + datetime.timedelta(days=due_days + 35)
        if after_due <= today():
            await run_interest(db, SEED_ACTOR, TENANT, after_due)
            await db.commit()


async def _opening_in_books(db: AsyncSession, wards: Dict[int, str]) -> None:
    """The demo books may have begun already: what these properties owed on that day comes in as an opening balance, as for the others."""
    from app.api.v1.fin.common import FinContext, get_setting
    from app.api.v1.fin.vouchers import new_voucher, post_voucher, submit_voucher

    begin, setup = await get_setting(db, TENANT, "posting.beginDate"), (await get_setting(db, TENANT, "posting.modules") or {}).get("PTX")
    if not begin or not setup:
        return
    begin = datetime.date.fromisoformat(begin)
    held = (await db.execute(select(PtxLedger.bucket, func.sum(PtxLedger.amount)).join(PtxProperty, PtxProperty.id == PtxLedger.property_id).where(
        PtxLedger.tenant_id == TENANT, PtxLedger.entry_date < begin, PtxProperty.old_assessment_no.in_(PLOTS)).group_by(PtxLedger.bucket))).all()
    heads = dict((await db.execute(select(FinHeadMap.source_code, FinHeadMap.account_head_id).where(FinHeadMap.tenant_id == TENANT, FinHeadMap.module == "PTX"))).all())
    legs: Dict[str, Decimal] = {}
    for bucket, amount in held:
        head = heads.get(f"BUCKET:{bucket}") or heads["SUSPENSE"]
        legs[head] = legs.get(head, Decimal("0")) + Decimal(str(amount))
    municipal = heads["OPENING"]
    legs[municipal] = legs.get(municipal, Decimal("0")) - sum(legs.values(), Decimal("0"))
    lines = [{"account_head_id": h, "function_id": setup["functionId"], "ward_id": None, "debit": a if a > 0 else Decimal("0"), "credit": -a if a < 0 else Decimal("0"),
              "narration": None} for h, a in legs.items() if a != 0]
    if len(lines) < 2:
        return
    officer, commissioner = (FinContext(tenant_id=TENANT, user={}, username=u, roles={r}, ip="127.0.0.1")
                             for u, r in (("accounts.officer@gwmc.gov.in", "accounts_officer"), ("commissioner@gwmc.gov.in", "commissioner")))
    closed = (await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == TENANT, FinPeriod.status == "CLOSED"))).scalars().all()
    for period in closed:
        period.status = "OPEN"
    await db.flush()
    voucher = await new_voucher(db, officer, voucher_type="OPENING", fund_id=setup["fundId"], voucher_date=begin, narration="Opening balances of the later sample properties (demo)",
                                lines=lines, source_key="OPENING:MODULE:PTX:SAMPLES")
    await submit_voucher(db, officer, voucher)
    await post_voucher(db, commissioner, voucher)
    for period in closed:
        period.status = "CLOSED"


# ---- notices, disputes and recovery ----

async def _send(db: AsyncSession, case_no: str, served: bool = True) -> None:
    """Sends a drafted show-cause notice and, usually, records that it was served."""
    from app.api.v1.ptx.arrears import record_service
    from app.api.v1.ptx.showcause import issue_show_cause, load_show_cause
    from app.schemas.ptx import NoticeService
    from app.schemas.ptx_disputes import ShowCauseIssue
    ctx = _ctx()
    sent = await issue_show_cause(case_no, ShowCauseIssue(grounds=(await load_show_cause(db, ctx, case_no)).grounds), ctx, db)
    if served:
        await record_service(db, ctx, sent["noticeNo"], NoticeService(served=True, latitude=17.98, longitude=79.59, photo_ref="seed-photo"))
        await db.commit()


async def _setbacks(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.setbacks import record_surrender, refer_to_planning
    from app.api.v1.ptx.showcause import create_show_cause, staff_reply
    from app.schemas.ptx_disputes import ReferralIn, ShowCauseCreate, ShowCauseReply, SurrenderIn
    ctx = _ctx()
    hall, home = (await _prop(db, "OLD-35-1020")).upin, (await _prop(db, "OLD-35-1026")).upin
    answered = await create_show_cause(ShowCauseCreate(purpose="SETBACK_PENALTY", upin=hall), ctx, db)
    await _send(db, answered["caseNo"])
    await staff_reply(answered["caseNo"], ShowCauseReply(text="The steps in front were built for the fire exit and can be removed. Please hear us before deciding.",
                                                         documents=["Letter from the architect"]), ctx, db)
    await refer_to_planning(hall, ReferralIn(note="Front setback short by 5 ft at the entrance steps."), ctx, db)
    await create_show_cause(ShowCauseCreate(purpose="SETBACK_PENALTY", upin=home), ctx, db)  # left as a draft for the officer to check and send
    await record_surrender(SurrenderIn(upin=(await _prop(db, "OLD-35-1028")).upin, road_name="Nakkalagutta Main Road", area_sqyd=Decimal("18.5"), surrendered_on=_ago(20),
                                       compensation="TDR", reference_no="TDR/2026/114", documents=["Gift deed DOC-3301/2026"]), ctx, db)


async def _recovery(db: AsyncSession, wards: Dict[int, str]) -> None:
    """One owner went to court and has a stay; the other has been heard and waits for the order."""
    from app.api.v1.ptx.arrears import advance_recovery, next_recovery_stage, run_recovery
    from app.api.v1.ptx.common import get_setting, today
    from app.api.v1.ptx.disputes import dispute_event, record_court_case
    from app.api.v1.ptx.showcause import create_show_cause, load_show_cause, record_hearing, staff_reply
    from app.schemas.ptx import RecoveryAdvance
    from app.schemas.ptx_disputes import CourtCaseCreate, DisputeEvent, HearingRecord, ShowCauseCreate, ShowCauseReply
    ctx = _ctx()
    await run_recovery(db, SEED_ACTOR, TENANT, today())
    await db.commit()
    trader = await _prop(db, "OLD-56-1027")
    case = await db.scalar(select(PtxRecoveryCase).where(PtxRecoveryCase.property_id == trader.id, PtxRecoveryCase.status == "OPEN"))
    if case is not None:
        wanted = (await get_setting(db, TENANT, "showCause")).get("recoveryStages", [])
        while (stage := await next_recovery_stage(db, TENANT, case)) and stage not in wanted:
            await advance_recovery(case.case_no, RecoveryAdvance(remark="Notice served, still unpaid"), ctx, db)
            case = await db.scalar(select(PtxRecoveryCase).where(PtxRecoveryCase.property_id == trader.id, PtxRecoveryCase.status == "OPEN"))
        notice = await create_show_cause(ShowCauseCreate(purpose="RECOVERY", case_no=case.case_no), ctx, db)
        await _send(db, notice["caseNo"])
        await staff_reply(notice["caseNo"], ShowCauseReply(text="Business has been slow since the road works. I ask for three instalments."), ctx, db)
        sc = await load_show_cause(db, ctx, notice["caseNo"])
        sc.hearing_at, sc.hearing_place, sc.status = utcnow() - datetime.timedelta(days=1), "Revenue Section, GWMC main office", "HEARING"
        await db.commit()
        await record_hearing(notice["caseNo"], HearingRecord(attended=True, note="The owner came with their accounts and asked to pay in three instalments."), ctx, db)
    steel = (await _prop(db, "OLD-48-1025")).upin
    court = await record_court_case(CourtCaseCreate(upin=steel, authority="High Court for the State of Telangana", external_no="WP 20418/2026",
                                                    subject="The owner says the yard was measured as a covered shed.", held_amount=Decimal("5000"),
                                                    next_hearing_on=today() + datetime.timedelta(days=16)), ctx, db)
    await dispute_event(court["disputeNo"], DisputeEvent(kind="STAY", note="Interim stay of recovery until the next hearing", order_no="IA 1/2026", on=_ago(9)), ctx, db)


async def _home_notice(db: AsyncSession, wards: Dict[int, str]) -> None:
    """The demo citizen's own property: a notice that waits for their answer."""
    from app.api.v1.ptx.concessions import record_rainwater
    from app.schemas.ptx_rules import RainwaterIn
    home = await _prop(db, "1081400234")
    asked = await record_rainwater(RainwaterIn(upin=home.upin, status="MISSING", note="The plot is over 200 sq yd and no pit was seen on site"), _ctx(), db)
    if asked["showCauseNo"]:
        await _send(db, asked["showCauseNo"])


# ---- what changes the tax ----

async def _reliefs(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.common import today
    from app.api.v1.ptx.concessions import grant_concession, record_rainwater
    from app.schemas.ptx_rules import ConcessionIn, RainwaterIn
    ctx, weaver, home = _ctx(), (await _prop(db, "OLD-22-1021")).upin, (await _prop(db, "OLD-22-1022")).upin
    await grant_concession(ConcessionIn(upin=weaver, kind="SCHEME", name="Handloom weavers’ relief", percent=20, valid_from=_ago(330), valid_to=today() + datetime.timedelta(days=24),
                                        document_ref="Weaver identity card WR-2217", scheme_ref="GSC-2026-0118"), ctx, db)
    await record_rainwater(RainwaterIn(upin=home, status="CERTIFIED", certificate_no="RWH/2026/0231", valid_to=today() + datetime.timedelta(days=400)), ctx, db)


async def _part_uses(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.segments import add_segment
    from app.schemas.ptx_parcels import SegmentIn
    ctx, upin = _ctx(), (await _prop(db, "OLD-56-1023")).upin
    await add_segment(SegmentIn(upin=upin, floor_no=1, area_sqft=450, usage_code="COMMERCIAL", occupant="Lakshmi Tailors", occupant_mobile="9100000711", start_on=_ago(60)), ctx, db)
    await add_segment(SegmentIn(upin=upin, kind="ROOFTOP", floor_no=2, area_sqft=120, rooftop_type="MOBILE_TOWER", occupant="Deccan Towers", start_on=_ago(200)), ctx, db)


async def _builder(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.parcels import record_sale, start_project
    from app.schemas.ptx import PartyIn
    from app.schemas.ptx_parcels import BuilderProjectIn, BuilderUnitIn, UnitSaleIn
    ctx = _ctx()
    flats = [BuilderUnitIn(unit_no=f"{floor}0{n}", floor_no=floor, usage_code=HOME[0], construction_code=HOME[1], builtup_sqft=area) for floor in (1, 2, 3) for n, area in ((1, 1150), (2, 850))]
    project = await start_project(BuilderProjectIn(upin=(await _prop(db, "OLD-48-1024")).upin, name="Kakatiya Heights", common_area_sqft=600, units=flats), ctx, db)
    await record_sale(project["projectNo"], "101", UnitSaleIn(deed_no="DOC-4102/2026", deed_date=_ago(15), buyers=[PartyIn(full_name="B. Harish", mobile_number="9100000712")]), ctx, db)


async def _guest_rooms(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.segments import _kinds, declare_accommodation, record_listings
    from app.schemas.ptx_parcels import AccommodationIn, ListingBatch, ListingIn
    ctx, home, other = _ctx(), await _prop(db, "OLD-22-1022"), await _prop(db, "OLD-35-1026")
    kind = (await _kinds(db, TENANT))[0]["code"]
    await declare_accommodation(AccommodationIn(upin=home.upin, kind=kind, rooms=3, beds=6, floor_no=1, area_sqft=600, started_on=_ago(75), note="Three rooms on the first floor"), ctx, db)
    await record_listings(ListingBatch(listings=[ListingIn(platform="Booking site", listing_ref="NKG-88", title="Quiet rooms near Nakkalagutta", rooms=2, latitude=other.latitude,
                                                           longitude=other.longitude)]), ctx, db)


async def _certificates(db: AsyncSession, wards: Dict[int, str]) -> None:
    """Two occupancy certificates as Building Permissions sends them: one stands on a vacant plot on record, one says a use the tax rules do not know."""
    from app.api.v1.ptx.occupancy import receive_certificate
    plot = await _prop(db, "OLD-35-1028")
    common = dict(tenant_id=TENANT, cellars=0, road_width_m=9.0, oc_issued_at=utcnow() - datetime.timedelta(days=2))
    await receive_certificate(db, SimpleNamespace(**common, oc_no="OC-SAMPLE-0041", permit_no="BP-SAMPLE-0188", project_name="Sridhar Nivas", ward_no=35, address=plot.address, lat=plot.latitude,
                                                  lng=plot.longitude, building_use="HOUSE", plot_sqm=235.0, built_up_sqm=260.0, floors=2, setback_front_m=3.0,
                                                  applicant_name="A. Sridhar", applicant_mobile="9100000709"))
    second = await receive_certificate(db, SimpleNamespace(**common, oc_no="OC-SAMPLE-0042", permit_no="BP-SAMPLE-0190", project_name="Sai Clinic", ward_no=None, address="Judicial Complex Road",
                                                           lat=None, lng=None, building_use="OTHER", plot_sqm=300.0, built_up_sqm=420.0, floors=2, setback_front_m=3.0,
                                                           applicant_name="Dr. N. Latha", applicant_mobile="9100000713"))
    second.status, second.message = "NEEDS_DETAILS", "The certificate does not say the ward, the use of the building. Fill it in to open the assessment."


# ---- numbers and history ----

async def _earlier_years(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.common import today
    from app.core.ptx_calc import financial_year_start
    from app.db.ptx_rule_models import PtxLegacyYear
    first = financial_year_start(today()).year - 3
    for old_no, demand in (("1081400234", 4200), ("OLD-14-1000", 3900)):
        prop = await _prop(db, old_no)
        for n in range(3):
            year = first - n
            asked = Decimal(demand - 250 * n)
            db.add(PtxLegacyYear(tenant_id=TENANT, property_id=prop.id, financial_year=f"{year}-{(year + 1) % 100:02d}", demand=asked, collection=asked, loaded_by=SEED_ACTOR))


async def _numbers(db: AsyncSession, wards: Dict[int, str]) -> None:
    from app.api.v1.ptx.parcels import ensure_ids, number_missing, set_state_number, set_ulpin
    from app.api.v1.ptx.roads import derive_roads
    from app.db.ptx_parcel_models import PtxParcel
    from app.schemas.ptx_parcels import StateNumberIn, UlpinIn
    ctx = _ctx()
    await number_missing(db, SEED_ACTOR, TENANT)
    await derive_roads(db, SEED_ACTOR, TENANT)
    await db.commit()
    prop = await _prop(db, "OLD-22-1021")
    parcel = await db.get(PtxParcel, (await ensure_ids(db, SEED_ACTOR, prop)).parcel_id)
    await set_ulpin(parcel.parcel_no, UlpinIn(ulpin="36WGL22A001021", source="Survey Department letter SD/2026/77"), ctx, db)
    await set_state_number(prop.upin, StateNumberIn(number="1082201021", reason="From the state platform’s list"), ctx, db)


async def _cutover(db: AsyncSession, wards: Dict[int, str]) -> None:
    """The old system's totals beside what was loaded: every ward agrees but two, one short of a record and one short of some arrears."""
    from app.api.v1.ptx.common import today
    from app.api.v1.ptx.cutover import _loaded, run_check
    from app.schemas.ptx_rules import CutoverIn, CutoverRow
    loaded, rows = await _loaded(db, TENANT), []
    for number, ward_id in sorted(wards.items()):
        have = {k: Decimal(str(v or 0)) for k, v in loaded.get(ward_id, {}).items()}
        if not have:
            continue
        rows.append(CutoverRow(ward_number=number, assessments=int(have.get("assessments", 0)) + (number == 35),
                               annual_demand=have.get("annualDemand", Decimal(0)) + (Decimal("6240.00") if number == 35 else 0),
                               arrears=have.get("arrears", Decimal(0)) + (Decimal("1850.00") if number == 48 else 0),
                               collection=have.get("collection", Decimal(0))))
    await run_check(CutoverIn(source="Old property tax system, ward totals", as_of=today(), rows=rows), _ctx(SEED_ACTOR), db)


def _ago(days: int) -> datetime.date:
    from app.api.v1.ptx.common import today
    return today() - datetime.timedelta(days=days)
