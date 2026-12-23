"""
User Charges (SRS Module 6): its processes, always; and in development only, for the demonstration city, sample kinds of user and rates, parks and
parking places, sign-ins, and four months of bills, payments, fines, bookings, parking and road permits. Rates are samples, not the council's.
UCH_DEMO=0 leaves out the accounts and everything that happened to them.
"""
import datetime
import logging
import os
import random
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.config import settings
from app.core.module_kit import dumps, today, utcnow
from app.core.security import hash_password
from app.db.models import ComponentModel, ModuleModel, User, Ward
from app.db.uch_models import (UchAuditLog, UchBill, UchCategory, UchCounter, UchDayClose, UchEvent, UchFine, UchLedger, UchMessage, UchPickup, UchRate, UchReceipt, UchUser)
from app.db.uch_place_models import UchBooking, UchOrder, UchParkPlace, UchParkRate, UchParkReturn, UchParkTicket, UchRoadEvent, UchSpace
from app.db.water_seed import WARD_CENTRES

logger = logging.getLogger(__name__)
TENANT, SEED_ACTOR, DEMO_PASSWORD = "GWMC", "system.seed", "Charges@123"
OFFICER, COMMISSIONER, CASHIER, CITIZEN = "revenue.officer@gwmc.gov.in", "commissioner@gwmc.gov.in", "cashier@gwmc.gov.in", "citizen@gmail.com"
INSPECTOR, SWEEPER, ATTENDANT, CONTRACTOR = "sanitary.inspector@gwmc.gov.in", "sanitation.staff@gwmc.gov.in", "parking.attendant@gwmc.gov.in", "parking.contractor@gwmc.gov.in"

# (code, name, kind, screen); the screen is the last part of its address
UCH_COMPONENTS = [
    ("UCH-U01", "Automatic user registration", "Service", "accounts"), ("UCH-U02", "Bulk waste generator registration", "Process", "bulk"),
    ("UCH-U03", "Category and rate assignment", "Process", "rates"), ("UCH-U04", "Charge set-up", "Process", "rates"),
    ("UCH-U05", "Service-linked billing", "Service", "missed"), ("UCH-U06", "Demand generation", "Process", "bills"),
    ("UCH-U07", "Combined bill", "Service", "bills"), ("UCH-U08", "Collection", "Process", "collect"),
    ("UCH-U09", "Spot fines", "Process", "fines"), ("UCH-U10", "Event and one-time charges", "Process", "pickups"),
    ("UCH-U11", "Arrears and recovery", "Process", "recovery"), ("UCH-U12", "Exemptions and concessions", "Workflow", "concessions"),
    ("UCH-U13", "Disputes", "Workflow", "disputes"), ("UCH-U14", "Write-off and refunds", "Workflow", "adjustments"),
    ("UCH-U15", "Finance posting and GST", "Service", "day-close"), ("UCH-U16", "Self-declared accommodation use", "Service", "differences"),
    ("UCH-U17", "Dashboards", "Service", "home"), ("UCH-U18", "Street vending fees and maintenance charges", "Process", "vending"),
    ("UCH-U19", "Booking of parks, grounds and public spaces for gatherings", "Workflow", "bookings"),
    ("UCH-U20", "Industrial and commercial waste charges", "Process", "bulk"), ("UCH-U21", "Parking on municipal roads, lots and open spaces", "Process", "parking"),
    ("UCH-U22", "Religious processions, festivals and temporary use of roads", "Workflow", "events"), ("UCH-U23", "Documents, deposits and disputes", "Service", "receipts"),
]
USERS = [(INSPECTOR, "T. Ramesh (Sanitary Inspector)", "sanitary_inspector", None), (SWEEPER, "B. Komuramma (Sanitation Staff)", "sanitation_staff", "Ward-14"),
         (ATTENDANT, "Md. Azhar (Parking Attendant)", "parking_attendant", "Ward-22"), (CONTRACTOR, "Sri Balaji Parking Services", "parking_contractor", None)]

# (code, English, Telugu, group, basis, amount or steps, what the steps count, least)
KINDS = [
    ("HOUSEHOLD", "Home", "నివాస గృహం", "HOME", "SLAB", [(1000, 50), (2000, 80), (None, 120)], "AREA", 0),
    ("SHOP", "Shop", "దుకాణం", "SHOP", "SLAB", [(200, 100), (1000, 250), (None, 500)], "AREA", 0),
    ("OFFICE", "Office", "కార్యాలయం", "SHOP", "SLAB", [(1000, 200), (None, 500)], "AREA", 0),
    ("EATERY", "Hotel, tiffin centre or bakery", "హోటల్, టిఫిన్ సెంటర్ లేదా బేకరీ", "SHOP", "SLAB", [(300, 300), (1000, 750), (None, 2000)], "AREA", 0),
    ("HOTEL", "Lodge or hotel with rooms", "లాడ్జి లేదా గదులున్న హోటల్", "SHOP", "ROOM", 50, None, 500),
    ("FUNCTION_HALL", "Function hall", "ఫంక్షన్ హాల్", "SHOP", "FLAT", 3000, None, 0),
    ("PG_HOSTEL", "Hostel or paying guests", "హాస్టల్ లేదా పేయింగ్ గెస్ట్", "STAY", "BED", 25, None, 300),
    ("HOMESTAY", "Homestay", "హోమ్‌స్టే", "STAY", "ROOM", 100, None, 200),
    ("INSTITUTION", "School, office or institution", "పాఠశాల, కార్యాలయం లేదా సంస్థ", "INSTITUTION", "AREA", 5, None, 200),
    ("HOSPITAL", "Clinic or hospital", "క్లినిక్ లేదా ఆసుపత్రి", "INSTITUTION", "AREA", 20, None, 300),
    ("INDUSTRY", "Factory or mill", "ఫ్యాక్టరీ లేదా మిల్లు", "INDUSTRY", "KG", 20, None, 500),
    ("MSME", "Workshop or small industry", "వర్క్‌షాప్ లేదా చిన్న పరిశ్రమ", "INDUSTRY", "KG", 15, None, 300),
    ("VENDOR", "Street vendor", "వీధి వ్యాపారి", "VENDOR", None, None, None, 0),
]
# (code, name, kind, ward, east and north of its centre in metres, sq m, people, opens, closes, prices by purpose, deposit, cleaning, a group's month)
SPACES = [
    ("PRK-14", "Subedari Park", "PARK", 14, -260, 180, 6000, 800, "05:30", "21:00", {"FITNESS": (100, 0), "CULTURAL": (500, 4000), "MEETING": (300, 2000)}, 2000, 500, 1000),
    ("GND-22", "Municipal Grounds", "GROUND", 22, 320, -220, 18000, 5000, "06:00", "22:00", {"FAMILY": (0, 15000), "CULTURAL": (0, 10000), "EXHIBITION": (0, 20000), "MEETING": (1000, 8000)}, 20000, 3000, 0),
    ("HAL-35", "Community Hall", "HALL", 35, 150, 260, 700, 400, "07:00", "22:00", {"FAMILY": (800, 6000), "MEETING": (400, 2500), "CULTURAL": (500, 4000), "FITNESS": (150, 0)}, 5000, 800, 1500),
    ("THR-48", "Open-air Theatre", "THEATRE", 48, -180, -140, 2500, 1200, "09:00", "22:00", {"CULTURAL": (1000, 8000), "SHOOT": (3000, 25000), "MEETING": (600, 4000)}, 10000, 1500, 0),
]
CONDITIONS = ["Leave the place clean and as you found it", "Loudspeakers stop at 10 pm", "Nothing is dug, nailed or painted", "No food waste is left behind"]
# (code, name, kind, zone, ward, shape around the ward's centre in metres, bays, residents, run by a contractor)
PARKING = [
    ("P-A01", "Market Road bays", "ROAD", "A", 22, [(-180, 60), (-60, 25)], {"TWO": 60, "CAR": 18, "AUTO": 6}, False, False),
    ("P-A02", "Bus Station lot", "LOT", "A", 22, [(80, 90), (150, 90), (150, 140), (80, 140)], {"TWO": 120, "CAR": 60, "BUS": 8}, False, True),
    ("P-B01", "Temple Street bays", "ROAD", "B", 35, [(-140, -70), (-30, -45)], {"TWO": 30, "CAR": 10}, True, False),
    ("P-B02", "Lorry ground", "GROUND", "B", 56, [(-90, -120), (30, -120), (30, -40), (-90, -40)], {"GOODS": 40, "COACH": 10, "CAR": 20}, False, True),
]
# off the road: first hour, each further hour, a day, a month, a year, a resident's month
PARK_RATES = {"A": {"TWO": (10, 5, 40, 500, 5000, 200), "CAR": (20, 10, 100, 1500, 15000, 600), "AUTO": (15, 10, 80, 1000, 10000, 0), "GOODS": (40, 20, 250, 3000, 30000, 0), "BUS": (50, 25, 300, 4000, 40000, 0), "COACH": (60, 30, 400, 5000, 50000, 0)},
              "B": {"TWO": (5, 5, 25, 300, 3000, 100), "CAR": (10, 10, 60, 900, 9000, 400), "AUTO": (10, 5, 50, 600, 6000, 0), "GOODS": (30, 15, 180, 2200, 22000, 0), "BUS": (40, 20, 220, 3000, 30000, 0), "COACH": (50, 25, 300, 4000, 40000, 0)}}


async def seed_uch_data(db: AsyncSession) -> None:
    await _sync_components(db)
    if settings.ENVIRONMENT != "development":
        return
    wards = {w.ward_number: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == TENANT, Ward.ward_number.in_(WARD_CENTRES)))).scalars().all()}
    if len(wards) < len(WARD_CENTRES):
        return
    await _seed_users(db)
    await _seed_reference(db, wards)
    from app.db.fin_seed import seed_module_posting
    await seed_module_posting(db, "UCH")
    if os.getenv("UCH_DEMO", "1") != "0" and not await db.scalar(select(UchCounter.value).where(UchCounter.tenant_id == TENANT, UchCounter.name == "seed_done")):
        await _Demo(db, wards).run()


async def _sync_components(db: AsyncSession) -> None:
    if not await db.scalar(select(ModuleModel.code).where(ModuleModel.code == "UCH")):
        return
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "UCH"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(UCH_COMPONENTS, start=1):
        row, path = rows.get(code), f"/modules/uch/{screen}"
        if row is None:
            db.add(ComponentModel(parent_module_code="UCH", code=code, name=name, description=f"{name} - Granular RBAC process under UCH", component_type=kind, route_path=path,
                                  frontend_permission_key=f"{code}:VIEW", backend_api_permission_key=f"UCH:{code}:EXECUTE", supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"],
                                  dependencies=[], status="Published", display_order=order))
        elif row.name != name or row.route_path != path:
            row.name, row.component_type, row.route_path, row.display_order, row.description = name, kind, path, order, f"{name} - Granular RBAC process under UCH"
    await db.commit()


async def _seed_users(db: AsyncSession) -> None:
    for username, name, role, ward in USERS:
        if not await db.scalar(select(User.id).where(User.username == username)):
            db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD), full_name=name, role=role, assigned_modules="UCH", assigned_ward=ward))
    for username in (COMMISSIONER, CASHIER, CITIZEN, OFFICER, INSPECTOR):  # people who already have a sign-in for other modules
        user = await db.scalar(select(User).where(User.username == username))
        if user is not None and "UCH" not in (user.assigned_modules or "").split(","):
            user.assigned_modules = ",".join(filter(None, [user.assigned_modules, "UCH"]))
    await db.commit()


def _off(ward: int, east: float, north: float) -> List[float]:
    lat, lng = WARD_CENTRES[ward]
    return [round(lng + east / geo.m_per_deg_lng(lat), 6), round(lat + north / geo.M_PER_DEG_LAT, 6)]


async def _seed_reference(db: AsyncSession, wards: Dict[int, Ward]) -> None:
    if await db.scalar(select(UchCategory.id).where(UchCategory.tenant_id == TENANT).limit(1)):
        return
    day = today()
    start, words = datetime.date(day.year - 1 if day.month > 3 else day.year - 2, 4, 1), "Sample rates (not the council's)"
    for order, (code, en, te, grp, basis, what, by, least) in enumerate(KINDS, start=1):
        db.add(UchCategory(tenant_id=TENANT, code=code, name_en=en, name_te=te, grp=grp, sort_order=order))
        if basis:
            steps = basis == "SLAB"
            db.add(UchRate(tenant_id=TENANT, category_code=code, basis=basis, amount=0 if steps else what, slab_by=by, minimum=least, resolution_no=words, effective_from=start, status="APPROVED",
                           slabs_json=dumps([{"upTo": top, "amount": str(amount)} for top, amount in what] if steps else []), proposed_by=SEED_ACTOR, decided_by=SEED_ACTOR, decided_at=utcnow()))
    for code, name, kind, ward, east, north, area, people, opens, closes, prices, deposit, cleaning, group in SPACES:
        lng, lat = _off(ward, east, north)
        db.add(UchSpace(tenant_id=TENANT, code=code, name=f"{name}, {wards[ward].ward_name}", kind=kind, ward_id=wards[ward].id, address=f"{wards[ward].ward_name}, ward {ward}", latitude=lat, longitude=lng, area_sqm=area, capacity=people,
                        opens=opens, closes=closes, rates={k: {"hour": str(h), "day": str(d)} for k, (h, d) in prices.items()}, deposit=deposit, cleaning=cleaning, group_month=group, conditions=CONDITIONS, updated_by=SEED_ACTOR))
    for code, name, kind, zone, ward, shape, bays, residents, contracted in PARKING:
        points = [_off(ward, *p) for p in shape]
        geometry = {"type": "LineString", "coordinates": points} if kind == "ROAD" else {"type": "Polygon", "coordinates": [points + points[:1]]}
        lng, lat = geo.along(points, 0.5) if kind == "ROAD" else geo.centroid(geometry)
        lease: Dict[str, Any] = {"run_by": "CONTRACTOR", "contractor": "Sri Balaji Parking Services", "contractor_mobile": "9000000701", "contractor_username": CONTRACTOR, "lease_no": f"SAMPLE/PK/{code}", "lease_to": datetime.date(day.year + 1, 12, 31)} if contracted else {}
        if contracted:
            lease["lease_month" if code == "P-B02" else "share_percent"] = Decimal("18000") if code == "P-B02" else Decimal("40")
        db.add(UchParkPlace(tenant_id=TENANT, code=code, name=f"{name}, {wards[ward].ward_name}", kind=kind, zone_code=zone, ward_id=wards[ward].id, geometry=geometry, latitude=lat, longitude=lng, bays=bays, residents=residents, created_by=SEED_ACTOR, **lease))
    for zone, classes in PARK_RATES.items():
        for cls, (first, more, whole, month, year, home) in classes.items():
            db.add(UchParkRate(tenant_id=TENANT, zone_code=zone, vehicle_class=cls, first_hour=first, next_hour=more, day=whole, month=month, year=year, resident_month=home, effective_from=start, resolution_no=words, created_by=SEED_ACTOR))
    await db.commit()
    logger.info("User charges reference data seeded: kinds of user, sample rates, places to book and to park (development only).")


class _Demo:
    """Four months at the revenue counter, made through the module's own steps and then moved back to the day each belongs to."""

    def __init__(self, db: AsyncSession, wards: Dict[int, Ward]) -> None:
        self.db, self.day, self.dice = db, today(), random.Random(6)
        self.wards = {n: SimpleNamespace(id=w.id, ward_name=w.ward_name) for n, w in wards.items()}  # kept apart from the session, which is emptied often

    def as_(self, username: str, role: str):
        from app.api.v1.uch.common import UchContext
        return UchContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    async def run(self) -> None:
        from app.db.grv_seed import _demo_photo
        from app.api.v1.uch.uploads import STORAGE_DIR
        self.officer, self.chief, self.cashier = self.as_(OFFICER, "revenue_officer"), self.as_(COMMISSIONER, "commissioner"), self.as_(CASHIER, "cashier")
        self.inspector, self.citizen = self.as_(INSPECTOR, "sanitary_inspector"), self.as_(CITIZEN, "citizen")
        (STORAGE_DIR / TENANT).mkdir(parents=True, exist_ok=True)
        self.photos = []
        for done in (False, True):
            ref = f"{uuid.UUID(int=6 + done).hex}.png"
            (STORAGE_DIR / TENANT / ref).write_bytes(_demo_photo(done))
            self.photos.append(ref)
        await self.bills()
        await self.requests()
        await self.street()
        await self.places()
        await self.parking()
        await self.roads()
        self.db.add(UchCounter(tenant_id=TENANT, name="seed_done", value=1))
        await self.db.commit()
        logger.info("User charges demo data seeded (development only).")

    async def back_to(self, mark: datetime.datetime, day: datetime.date) -> None:
        """What was made since `mark` happened on `day`."""
        await self.db.flush()
        shift = datetime.timedelta(days=(self.day - day).days)
        if not shift:
            return
        for table, moment, others in ((UchLedger, "created_at", {"entry_date": day}), (UchReceipt, "created_at", {"receipt_date": day}), (UchBill, "created_at", {"due_date": day + datetime.timedelta(days=20)}),
                                      (UchEvent, "at", {}), (UchMessage, "created_at", {}), (UchAuditLog, "created_at", {})):
            column = getattr(table, moment)
            await self.db.execute(update(table).where(table.tenant_id == TENANT, column >= mark).values({moment: utcnow() - shift, **others}).execution_options(synchronize_session=False))
        self.db.expire_all()

    async def pay(self, kind: str, no: str, who=None, mode: str = "UPI", amount: Optional[Decimal] = None, channel: str = "COUNTER") -> Decimal:
        from app.api.v1.uch.common import balances, owed
        from app.api.v1.uch.money import load, take_payment
        ref, obj = await load(self.db, TENANT, kind, no)
        due = amount or owed(await balances(self.db, TENANT, kind, no))
        if due > 0:
            await take_payment(self.db, who or self.cashier, ref, obj, amount=due, mode=mode, channel=channel, key=f"seed:{uuid.uuid4().hex}", instrument={"no": f"SAMPLE{self.dice.randrange(10**8):08d}"} if mode != "CASH" else None)
        return due

    async def bills(self) -> None:
        from app.api.v1.uch.billing import _add_missed, run_bills
        from app.api.v1.uch.common import audit
        from app.api.v1.uch.citizen import users_of
        from app.api.v1.uch.users import register_waste, sync_users
        from app.core.uch_calc import add_months, month_start
        from app.schemas.uch import BulkIn
        db, this = self.db, month_start(self.day)
        await sync_users(db, self.officer, since=add_months(this, -3))
        users = list((await db.execute(select(UchUser).where(UchUser.tenant_id == TENANT).order_by(UchUser.user_no))).scalars().all())
        mine = {u.user_no for u in await users_of(db, TENANT, CITIZEN)}
        for u in users:
            if u.source == "TRADE" and u.user_no not in mine and self.dice.random() < 0.06:
                u.start_on = add_months(this, -self.dice.randrange(0, 3))  # shops that opened since
        await _add_missed(db, self.inspector, self.wards[35].id, None, [add_months(this, -1) + datetime.timedelta(days=d) for d in (6, 7, 8, 14)], "Collection vehicle under repair", "OFFICE")
        await db.commit()
        big = [u.user_no for u in users if u.category_code == "INDUSTRY"][:1]
        for no in big:
            await register_waste(no, BulkIn(daily_kg=Decimal("80"), processing="PART", processed_kg=Decimal("30"), method="Husk is sold as boiler fuel", segregates=True, waste_kind="Rice husk and packing"), ctx=self.officer, db=db)
        # most pay each month, some pay every second month or later, a few never have
        habits = {u.user_no: self.dice.random() * (0.8 if u.user_no in mine else 1) for u in users if u.cycle != "DAILY"}
        went_out = {back: add_months(this, -back) for back in (3, 2, 1)} | {0: max(this, self.day - datetime.timedelta(days=8))}  # this month's bills went out last week
        for back in (3, 2, 1, 0):
            first, mark, sent = add_months(this, -back), utcnow(), went_out[back]
            await run_bills(db, self.officer, first)
            audit(db, self.officer, "BILLS_RUN", "bills", f"{first:%Y-%m}", None, {})
            await self.back_to(mark, sent)
            await db.commit()
            window = (went_out[back - 1] if back else self.day + datetime.timedelta(days=1)) - sent  # until the next bill, or today
            days: Dict[datetime.date, List[str]] = {}
            for no, habit in habits.items():
                chance = 0 if habit > 0.96 or (no in mine and back == 0) else 0.45 if habit > 0.8 else 0.94
                if self.dice.random() > chance * (1 if back else 0.62):
                    continue
                if window.days > 2:  # sooner more often than later
                    days.setdefault(sent + datetime.timedelta(days=min(self.dice.randrange(1, window.days), self.dice.randrange(1, window.days)) if back else self.dice.randrange(1, window.days)), []).append(no)
            await self.paid_in_bulk(days)
            await db.commit()
        db.expire_all()

    async def paid_in_bulk(self, days: Dict[datetime.date, List[str]]) -> None:
        """
        The counter's receipts of a month, all that each account owed, written many at a time: the same rows take_payment writes, with the day they belong to.
        Each earlier day is counted and checked.
        """
        from app.api.v1.uch.common import heads_of, take_numbers
        from app.core.uch_calc import document_code, inr, split_payment
        db, heads = self.db, await heads_of(self.db, self.cashier)
        users = {u.user_no: u for u in (await db.execute(select(UchUser).where(UchUser.tenant_id == TENANT))).scalars().all()}
        left: Dict[str, Dict[str, Decimal]] = {}
        for no, bucket, amount in (await db.execute(select(UchLedger.ref_no, UchLedger.bucket, func.sum(UchLedger.amount)).where(UchLedger.tenant_id == TENANT, UchLedger.ref_type == "USER").group_by(UchLedger.ref_no, UchLedger.bucket))).all():
            left.setdefault(no, {})[bucket] = Decimal(str(amount)).quantize(Decimal("0.01"))
        plan = [(on, no, sum(left.get(no, {}).values(), Decimal("0"))) for on in sorted(days) for no in days[on]]
        plan = [x for x in plan if x[2] > 0]
        if not plan:
            return
        number = await take_numbers(db, TENANT, "receipt", len(plan))
        rows: Dict[Any, List[Dict]] = {t: [] for t in (UchDayClose, UchReceipt, UchLedger, UchEvent, UchMessage, UchAuditLog)}
        closes: Dict[datetime.date, Dict] = {}
        for i, (on, no, amount) in enumerate(plan):
            u, mode, rid = users[no], ("UPI", "CASH", "UPI", "CARD", "UPI", "CASH")[i % 6], str(uuid.uuid4())
            receipt = f"URC-{TENANT}-{on:%Y%m}-{number + i:06d}"
            at = datetime.datetime.combine(on, datetime.time(4, 40)) + datetime.timedelta(minutes=self.dice.randrange(0, 420))  # the counter's hours, kept in UTC
            if on == self.day:
                at = min(at, utcnow())
            day = closes.setdefault(on, {"id": str(uuid.uuid4()), "tenant_id": TENANT, "collector": CASHIER, "close_date": on, "receipt_count": 0, "system_cash": Decimal("0"), "system_non_cash": Decimal("0"), "variance": 0, "status": "VERIFIED",
                                         "verified_by": OFFICER, "verified_at": datetime.datetime.combine(on, datetime.time(12, 30)), "created_at": datetime.datetime.combine(on, datetime.time(12, 0))})
            day["receipt_count"] += 1
            day["system_cash" if mode == "CASH" else "system_non_cash"] += amount
            code = document_code("RECEIPT", receipt, amount)
            shares = {bucket: ({"PENALTY": "LATE_FEE"}.get(bucket) or ("VENDING_FEE" if u.source == "VENDOR" else "WASTE_CHARGE"), part) for bucket, part in split_payment(amount, left[no]).items()}
            rows[UchReceipt].append({"id": rid, "tenant_id": TENANT, "receipt_no": receipt, "ref_type": "USER", "ref_no": no, "user_id": u.id, "ward_id": u.ward_id, "amount": amount, "payment_mode": mode, "channel": "COUNTER",
                                     "instrument_no": None if mode == "CASH" else f"SAMPLE{self.dice.randrange(10**8):08d}", "idempotency_key": f"seed:{uuid.uuid4().hex}", "allocation_json": dumps({f"{b}:{c}": v for b, (c, v) in shares.items()}),
                                     "payer_name": u.name, "payer_mobile": u.mobile, "collected_by": CASHIER, "receipt_date": on, "created_at": at, "verification_code": code, "day_close_id": day["id"] if on < self.day else None})
            rows[UchLedger] += [{"tenant_id": TENANT, "ref_type": "USER", "ref_no": no, "user_id": u.id, "ward_id": u.ward_id, "entry_date": on, "txn_type": "PAYMENT", "component": c, "bucket": b, "account_head": heads.get(c) or "AH-UCH-UNMAPPED",
                                 "amount": -v, "payment_mode": mode, "reference_no": receipt, "receipt_id": rid, "narration": f"Receipt {receipt}", "created_by": CASHIER, "created_at": at} for b, (c, v) in shares.items()]
            rows[UchEvent].append({"tenant_id": TENANT, "ref_type": "USER", "ref_no": no, "text": f"{inr(amount)} paid, receipt {receipt}", "is_public": True, "actor": CASHIER, "at": at})
            rows[UchAuditLog].append({"tenant_id": TENANT, "actor": CASHIER, "ip_address": "127.0.0.1", "action": "PAYMENT_TAKEN", "entity_type": "USER", "entity_id": no, "created_at": at,
                                      "new_json": dumps({"receiptNo": receipt, "amount": amount, "mode": mode, "channel": "COUNTER"})})
            rows[UchMessage].append({"tenant_id": TENANT, "recipient": u.mobile, "template": "RECEIPT", "message_en": f"Received Rs {amount} for {no}. Receipt {receipt}, code {code}.", "message_te": f"{no} కోసం రూ. {amount} అందింది. రసీదు {receipt}, కోడ్ {code}.",
                                     "ref_type": "USER", "ref_no": no, "dedupe_key": f"receipt:{receipt}", "status": "LOGGED_STAND_IN" if u.mobile else "NO_RECIPIENT", "created_at": at})
        rows[UchDayClose] = [{**c, "declared_cash": c["system_cash"], "received_cash": c["system_cash"]} for on, c in closes.items() if on < self.day]
        for table, many in rows.items():
            if many:
                await db.execute(insert(table), many)

    async def _closed(self, on: datetime.date, cash: Decimal) -> None:
        """The cashier's day, counted and checked."""
        rows = (await self.db.execute(select(UchReceipt).where(UchReceipt.tenant_id == TENANT, UchReceipt.receipt_date == on, UchReceipt.collected_by == CASHIER, UchReceipt.day_close_id.is_(None)))).scalars().all()
        if not rows or on == self.day or await self.db.scalar(select(UchDayClose.id).where(UchDayClose.tenant_id == TENANT, UchDayClose.collector == CASHIER, UchDayClose.close_date == on)):
            return
        cash = sum((r.amount for r in rows if r.payment_mode == "CASH"), Decimal("0"))
        x = UchDayClose(id=str(uuid.uuid4()), tenant_id=TENANT, collector=CASHIER, close_date=on, receipt_count=len(rows), system_cash=cash, system_non_cash=sum((r.amount for r in rows), Decimal("0")) - cash, declared_cash=cash, received_cash=cash,
                        variance=0, status="VERIFIED", verified_by=OFFICER, verified_at=utcnow(), created_at=utcnow())
        self.db.add(x)
        for r in rows:
            r.day_close_id = x.id

    async def requests(self) -> None:
        """What waits: a rate to approve, concessions, a dispute, a write-off, and the first reminders."""
        from app.api.v1.uch.common import owed_by
        from app.api.v1.uch.money import ask_adjustment
        from app.api.v1.uch.rates import propose_rate
        from app.api.v1.uch.recovery import add_dispute, ask_concession, decide_concession, send
        from app.core.uch_calc import add_months, month_start
        from app.schemas.uch import AdjustIn, ConcessionIn, DecideIn, DisputeIn, NoticeIn, RateIn, SlabIn
        db, nxt = self.db, add_months(month_start(self.day), 1)
        homes = list((await db.execute(select(UchUser.user_no).where(UchUser.tenant_id == TENANT, UchUser.category_code == "HOUSEHOLD", UchUser.status == "ACTIVE").order_by(UchUser.user_no))).scalars().all())
        shops = list((await db.execute(select(UchUser.user_no).where(UchUser.tenant_id == TENANT, UchUser.category_code.in_(["SHOP", "EATERY", "OFFICE"]), UchUser.status == "ACTIVE").order_by(UchUser.user_no))).scalars().all())
        await propose_rate(RateIn(category_code="EATERY", basis="SLAB", slab_by="AREA", slabs=[SlabIn(up_to=300, amount=350), SlabIn(up_to=1000, amount=850), SlabIn(amount=2200)], resolution_no="SAMPLE/COUNCIL/2026/118", effective_from=nxt), ctx=self.officer, db=db)
        for i, no in enumerate(homes[2:4]):
            got = await ask_concession(ConcessionIn(user_no=no, code="BPL", proof_no=f"SAMPLE-RC-{i + 1:04d}", valid_from=month_start(self.day), valid_to=self.day + datetime.timedelta(days=300)), ctx=self.cashier, db=db)
            if i == 0:
                await decide_concession(got["concessionNo"], DecideIn(approve=True, note="Ration card seen"), ctx=self.officer, db=db)
        due = {no: v for no, v in (await owed_by(db, TENANT, "USER", shops)).items() if v > 0}
        late = sorted(due, key=due.get, reverse=True)
        if len(late) > 3:
            await add_dispute(DisputeIn(work_code="CHARGE", ref_type="USER", ref_no=late[0], grounds="The shop was closed for repairs for two of these months"), ctx=self.officer, db=db)
            await ask_adjustment(AdjustIn(kind="WRITE_OFF", ref_type="USER", ref_no=late[1], amount=due[late[1]], reason="The shop has shut and the owner has left the city"), ctx=self.officer, db=db)
            await send(NoticeIn(user_nos=late[2:8]), ctx=self.officer, db=db)

    async def street(self) -> None:
        """Fines, pickups and the day's vending fees."""
        from app.api.v1.uch.fines import ask_pickup, give_fine
        from app.api.v1.uch.vendors import collect_today
        from app.schemas.uch import FineIn, PickupIn, VendorDayIn
        db = self.db
        for i, (kind, ward, name, mobile, place, ago) in enumerate([
                ("LITTER", 22, "K. Suresh", "9000000711", "Beside the vegetable market", 24), ("LITTER", 22, "K. Suresh", "9000000711", "Beside the vegetable market", 9), ("LITTER", 22, "K. Suresh", "9000000711", "Vegetable market, north gate", 3), ("UNSORTED", 14, "Sri Sai Tiffins", "9000000712", "Main road", 15),
                ("BURNING", 48, "P. Narsaiah", "9000000713", "Open plot near the school", 6), ("DEBRIS", 56, "Lakshmi Constructions", "9000000714", "Tank bund road", 12), ("PLASTIC", 22, "New Bombay Bakery", "9000000715", "Station road", 2),
                ("SPITTING", 35, "Not known", "9000000716", "Bus stop", 1)]):
            lng, lat = _off(ward, self.dice.randrange(-220, 220), self.dice.randrange(-220, 220))
            mark, on = utcnow(), self.day - datetime.timedelta(days=ago)
            no = (await give_fine(FineIn(offence_code=kind, name=name, mobile=mobile, place=place, photo_ref=self.photos[0], latitude=lat, longitude=lng), ctx=self.inspector, db=db))["fineNo"]
            if i in (0, 3, 7):
                await self.pay("FINE", no)
            await self.back_to(mark, on)
            await db.execute(update(UchFine).where(UchFine.tenant_id == TENANT, UchFine.fine_no == no).values(issued_on=on, issued_at=utcnow() - datetime.timedelta(days=ago), pay_by=on + datetime.timedelta(days=7)).execution_options(synchronize_session=False))
            await self._closed(on, Decimal("0"))
            await db.commit()
        for kind, ward, name, quantity, ahead, paid in (("DEBRIS", 56, "R. Srinivas", 3, 1, True), ("BULKY", 14, "S. Padmavathi", 2, 2, True), ("GARDEN", 35, "Sri Vani School", 1, 3, False)):
            got = await ask_pickup(PickupIn(kind=kind, name=name, mobile="9000000721", address=f"{self.wards[ward].ward_name} main road", ward_id=self.wards[ward].id, quantity=quantity, pickup_on=self.day + datetime.timedelta(days=ahead)), ctx=self.officer, db=db)
            if paid:
                await self.pay("PICKUP", got["pickupNo"])
        await db.execute(update(UchPickup).where(UchPickup.tenant_id == TENANT, UchPickup.kind == "DEBRIS").values(pickup_on=self.day).execution_options(synchronize_session=False))
        db.expire_all()
        for no in (await db.execute(select(UchUser.user_no).where(UchUser.tenant_id == TENANT, UchUser.cycle == "DAILY").order_by(UchUser.user_no).limit(12))).scalars().all():
            await collect_today(VendorDayIn(user_no=no, mode="UPI", reference="SAMPLE"), ctx=self.officer, db=db)

    async def places(self) -> None:
        """Bookings at every stage, one of them over and waiting to be looked at."""
        from app.api.v1.uch.spaces import book, decide
        from app.core.uch_calc import add_months, month_start
        from app.schemas.uch import BookingIn, DecideIn
        db, at = self.db, lambda ahead, hour: datetime.datetime.combine(self.day + datetime.timedelta(days=ahead), datetime.time(hour))
        nxt = add_months(month_start(self.day), 1)
        plan = [  # (who asks, form, how far it goes)
            (self.citizen, dict(space_code="HAL-35", purpose="FAMILY", starts_at=at(12, 9), ends_at=at(12, 21), title="Naming ceremony", organiser="K. Venkateshwarlu", mobile="9000000101", guests=180), "TO_PAY"),
            (self.officer, dict(space_code="GND-22", purpose="EXHIBITION", starts_at=at(20, 9), ends_at=at(23, 21), title="Handloom fair", organiser="Weavers' society", mobile="9000000732", guests=2000), "ASKED"),
            (self.officer, dict(space_code="THR-48", purpose="CULTURAL", starts_at=at(8, 17), ends_at=at(8, 21), title="Kuchipudi evening", organiser="Nataraja Academy", mobile="9000000733", guests=600, police_no="SAMPLE/PS/88"), "BOOKED"),
            (self.officer, dict(space_code="PRK-14", purpose="FITNESS", pass_month=f"{nxt:%Y-%m}", weekdays=[1, 3, 5], from_time="06:00", to_time="07:00", title="Morning yoga", organiser="Subedari yoga group", mobile="9000000734", guests=40, share_percent=25), "BOOKED"),
            (self.officer, dict(space_code="HAL-35", purpose="MEETING", starts_at=at(3, 10), ends_at=at(3, 13), title="Residents' meeting", organiser="Ward 35 residents", mobile="9000000735", guests=120), "OVER"),
            (self.officer, dict(space_code="PRK-14", purpose="CULTURAL", starts_at=at(5, 16), ends_at=at(5, 20), title="Bathukamma rehearsal", organiser="Mahila Mandali", mobile="9000000736", guests=200), "ASKED"),
            (self.officer, dict(space_code="HAL-35", purpose="FAMILY", starts_at=at(4, 10), ends_at=at(4, 20), title="Engagement ceremony", organiser="P. Anitha", mobile="9000000737", guests=150), "BOOKED"),
            (self.citizen, dict(space_code="THR-48", purpose="CULTURAL", starts_at=at(6, 17), ends_at=at(6, 21), title="School annual day", organiser="K. Venkateshwarlu", mobile="9000000101", guests=300, police_no="SAMPLE/PS/91"), "BOOKED")]
        for who, form, stage in plan:
            no = (await book(BookingIn(agrees=True, **form), ctx=who, db=db))["bookingNo"]
            if stage != "ASKED":
                await decide(no, DecideIn(approve=True), ctx=self.officer, db=db)
            if stage in ("BOOKED", "OVER"):
                await self.pay("BOOKING", no)
                await db.commit()
            if stage == "OVER":
                await db.execute(update(UchBooking).where(UchBooking.tenant_id == TENANT, UchBooking.booking_no == no).values(starts_at=at(-1, 10), ends_at=at(-1, 13)).execution_options(synchronize_session=False))
                await db.commit()
        db.expire_all()

    async def parking(self) -> None:
        from app.api.v1.uch.common import get_setting, local_now, new_doc_no
        from app.api.v1.uch.parking import _charge, _cost, _pay, act, ask_pass, close_month, rates_now
        from app.core.uch_calc import add_months, month_end, month_start
        from app.schemas.uch import ActionIn, LeaseMonthIn, PassIn
        db, now, plate = self.db, local_now(), lambda: f"TS{self.dice.randrange(1, 37):02d}{self.dice.choice('ABCEFGH')}{self.dice.choice('ABCDEF')}{self.dice.randrange(1000, 9999)}"
        spots = {p.code: p for p in (await db.execute(select(UchParkPlace).where(UchParkPlace.tenant_id == TENANT))).scalars().all()}
        # inside now, on tickets bought earlier today; one has stayed too long
        rules, prices, attendant = await get_setting(db, TENANT, "parking"), await rates_now(db, TENANT), self.as_(ATTENDANT, "parking_attendant")
        for i in range(24):
            p, cls = spots["P-A01" if i % 3 else "P-B01"], "CAR" if i % 2 else "TWO"
            came = now - datetime.timedelta(minutes=self.dice.randrange(5, 100) if i else 180)
            t = UchParkTicket(tenant_id=TENANT, ticket_no=await new_doc_no(db, TENANT, "UPT", "ticket"), place_id=p.id, ward_id=p.ward_id, vehicle_no=plate(), vehicle_class=cls, entered_at=came,
                              paid_until=came + datetime.timedelta(hours=2), state="IN", taken_by=ATTENDANT)
            t.charge, t.working = _cost(prices[(p.zone_code, cls)], p, rules, came, t.paid_until, Decimal("1"))
            db.add(t)
            await db.flush()
            await _charge(db, attendant, t, t.charge, f"Parking at {p.name}, {t.working}")
            await _pay(db, attendant, t, "CASH" if i % 2 else "UPI", None if i % 2 else f"SAMPLE{i:06d}", f"PARK:seed-{i:04d}", t.charge)
        await db.commit()
        got = await ask_pass(PassIn(kind="MONTH", place_code="P-A01", vehicle_no="TS03AB1234", vehicle_class="CAR", holder="Sri Lakshmi Jewellers", mobile="9000000741", valid_from=self.day), ctx=self.officer, db=db)
        await self.pay("PASS", got["passNo"])
        await db.commit()
        lng, lat = _off(22, -40, 30)
        await act(ActionIn(kind="CLAMP", reason_code="NO_PARKING", vehicle_no="TS03CD4321", vehicle_class="CAR", place="In front of the market gate", place_code="P-A01", photo_ref=self.photos[1], latitude=lat, longitude=lng), ctx=self.as_(ATTENDANT, "parking_attendant"), db=db)
        # the contractor's returns: last month whole, this month up to yesterday; the lot on a share is still to be closed
        last = add_months(month_start(self.day), -1)
        for code, low in (("P-A02", 6000), ("P-B02", 1500)):
            on = last
            while on < self.day:
                n = self.dice.randrange(90, 190)
                db.add(UchParkReturn(tenant_id=TENANT, place_id=spots[code].id, return_date=on, vehicles=n, amount=Decimal(low + 25 * n), sent_by=CONTRACTOR, sent_at=utcnow() - datetime.timedelta(days=(self.day - on).days)))
                on += datetime.timedelta(days=1)
        await db.commit()
        if month_end(last) < self.day:
            await close_month(LeaseMonthIn(place_code="P-B02", month=f"{last:%Y-%m}"), ctx=self.officer, db=db)

    async def roads(self) -> None:
        """A committee with its permit, its pandal permitted, and a procession on the same evening that still waits."""
        from app.api.v1.uch.roads import apply, ask_committee, decide, decide_committee, record_noc
        from app.schemas.uch import CommitteeDecideIn, CommitteeIn, EventDecideIn, EventIn, NocIn
        db, at = self.db, lambda ahead, hour: datetime.datetime.combine(self.day + datetime.timedelta(days=ahead), datetime.time(hour))
        site = {"type": "Polygon", "coordinates": [[_off(35, *p) for p in ((60, 40), (85, 40), (85, 55), (60, 55), (60, 40))]]}
        other = {"type": "Polygon", "coordinates": [[_off(48, *p) for p in ((-60, 20), (-40, 20), (-40, 35), (-60, 35), (-60, 20))]]}
        route = {"type": "LineString", "coordinates": [_off(35, *p) for p in ((-260, 10), (0, 30), (300, 60))]}
        w35, w48 = self.wards[35], self.wards[48]
        permit = (await ask_committee(CommitteeIn(name="Sri Ganesh Utsava Samithi", contact="B. Raju", mobile="9000000751", kind="PANDAL", ward_id=w35.id, place=f"Near the temple, {w35.ward_name}", geometry=site, years=5), ctx=self.officer, db=db))["permitNo"]
        await decide_committee(permit, CommitteeDecideIn(approve=True, site_checked_on=self.day, note="Site is clear of the junction"), ctx=self.chief, db=db)
        await ask_committee(CommitteeIn(name="Durga Devi Utsava Samithi", contact="M. Laxmi", mobile="9000000752", kind="PANDAL", ward_id=w48.id, place=f"Open plot, {w48.ward_name}", geometry=other, years=3), ctx=self.officer, db=db)
        pandal = (await apply(EventIn(kind="PANDAL", ward_id=w35.id, geometry=site, crowd=400, starts_at=at(15, 6), ends_at=at(18, 22), title="Sankranti pandal", organiser="Sri Ganesh Utsava Samithi", mobile="9000000751", place=f"Near the temple, {w35.ward_name}",
                                      permit_no=permit, agrees=True), ctx=self.officer, db=db))["eventNo"]
        for i, code in enumerate(("POLICE", "TRAFFIC", "FIRE")):
            await record_noc(pandal, NocIn(code=code, given=True, no=f"SAMPLE/{code}/{41 + i}"), ctx=self.officer, db=db)
        await decide(pandal, EventDecideIn(approve=True), ctx=self.chief, db=db)
        await self.pay("EVENT", pandal)
        await db.commit()
        # a walk in the coming week, past the theatre, so a booking there that morning is warned of it. The rules want ten days' notice, so it is asked for at that distance and its day is moved nearer afterwards
        rally = (await apply(EventIn(kind="PROCESSION", ward_id=w48.id, geometry={"type": "LineString", "coordinates": [_off(48, *p) for p in ((-300, -90), (-120, -90), (0, 0), (260, 40))]}, crowd=350, starts_at=at(15, 7), ends_at=at(15, 10),
                                     title="Clean city walk", organiser="Residents’ welfare association", mobile="9000000754", place=f"Main road, {w48.ward_name}", agrees=True), ctx=self.officer, db=db))["eventNo"]
        asked = await db.scalar(select(UchRoadEvent.nocs).where(UchRoadEvent.tenant_id == TENANT, UchRoadEvent.event_no == rally))
        for i, code in enumerate(n["code"] for n in asked):
            await record_noc(rally, NocIn(code=code, given=True, no=f"SAMPLE/{code}/{61 + i}"), ctx=self.officer, db=db)
        await decide(rally, EventDecideIn(approve=True), ctx=self.chief, db=db)
        await self.pay("EVENT", rally)
        await db.execute(update(UchRoadEvent).where(UchRoadEvent.tenant_id == TENANT, UchRoadEvent.event_no == rally).values(starts_at=at(5, 7), ends_at=at(5, 10)))
        await db.execute(update(UchOrder).where(UchOrder.tenant_id == TENANT, UchOrder.ref_no == rally).values(due_on=self.day + datetime.timedelta(days=4)))
        await db.commit()
        march = (await apply(EventIn(kind="PROCESSION", ward_id=w35.id, geometry=route, crowd=900, starts_at=at(16, 16), ends_at=at(16, 21), title="Goddess procession", organiser="Temple committee", mobile="9000000753",
                                     place=f"Temple to the tank, {w35.ward_name}", agrees=True), ctx=self.officer, db=db))["eventNo"]
        await record_noc(march, NocIn(code="POLICE", given=True, no="SAMPLE/POLICE/52"), ctx=self.officer, db=db)
