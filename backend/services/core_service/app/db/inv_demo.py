"""
Sample work for the demonstration city's stores, on a new database only (INV_DEMO=0 leaves it out): six months of material asked for, given and used, through
the same steps and checks as real work, and today's work waiting at every step. The stores ran by themselves until today, when they join Finance: what Finance
already held of three items is exactly what lies in the stores that day.
"""
import datetime
import logging
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import days_ago, today
from app.db.inv_demo_buy import Buying
from app.db.inv_demo_care import Care
from app.db.inv_models import InvCounter, InvItem, InvSlipLine, InvStock, InvStore, InvTransferLine
from app.db.inv_seed import COMMISSIONER, CREW, KEEPER, OFFICER, TENANT, WATER_OFFICER
from app.db.models import User, Ward
from app.db.tpl_seed import off
from app.db.water_models import WaterComplaint

logger = logging.getLogger(__name__)
INSPECTOR, SWEEPER, ENGINEER = "sanitary.inspector@gwmc.gov.in", "sanitation.staff@gwmc.gov.in", "engineering.dept@gwmc.gov.in"
WEEKS = 26
#: who asks and who approves for each department
PEOPLE = {"WATER": (CREW, WATER_OFFICER), "SANITATION": (SWEEPER, INSPECTOR), "ENGINEERING": (OFFICER, ENGINEER), "LIGHTING": (OFFICER, ENGINEER), "PARKS": (OFFICER, ENGINEER), "OFFICE": (KEEPER, OFFICER)}
# department, kind of job, what it is, ward, metres east and north of its centre, what it takes, who collects it
JOBS: List[Tuple[str, str, str, int, int, int, List[Tuple[str, float]], str]] = [
    ("WATER", "WORK", "Burst pipe, Subedari main road", 14, 120, -60, [("PIPE110", 18), ("COUP110", 6), ("CLAMP110", 2), ("SOLVENT", 2)], "M. Suresh"),
    ("SANITATION", "WORK", "Street sweeping supplies, zone 2", 56, 40, 80, [("BROOM", 60), ("GARBBAG", 400), ("LIME", 12), ("PHENYL", 12)], "B. Komuramma"),
    ("ENGINEERING", "WORK", "Pothole repairs, Hunter Road", 22, -150, 90, [("COLDMIX", 45)], "T. Ravinder"),
    ("LIGHTING", "WORK", "Street light repairs, Mandi Bazar", 56, -60, -40, [("LED70", 12), ("DRIVER70", 6), ("TAPE", 12), ("CABLE4", 45)], "Md. Ismail"),
    ("WATER", "WORK", "Chlorination of the service reservoirs", 35, 60, 40, [("ALUM", 500), ("HYPO", 7), ("CHLORTAB", 40)], "P. Komuraiah"),
    ("ENGINEERING", "WORK", "Side drain repair, Nayeem Nagar", 48, -140, -40, [("CEMENT", 35), ("SAND", 4), ("AGG20", 4), ("TMT12", 180)], "T. Ravinder"),
    ("PARKS", "WORK", "Avenue planting, Balasamudram", 22, 180, 120, [("SAPLING", 90), ("COMPOST", 14)], "K. Laxmi"),
    ("WATER", "WORK", "New house connections, Hanamkonda", 22, 60, -130, [("FERRULE15", 18), ("METER15", 18), ("PIPE90", 40)], "M. Yadagiri (Water Field Staff)"),
    ("SANITATION", "WORK", "Desilting of drains, Desaipet", 35, -90, 70, [("GLOVES", 60), ("MASK", 150), ("BLEACH", 40)], "B. Komuramma"),
    ("OFFICE", "OFFICE", "Stationery for the ward offices", 22, 0, 0, [("PAPERA4", 14), ("TONER", 2), ("REGISTER", 6)], "A. Rajitha"),
    ("WATER", "WORK", "Leak on the 160 mm line, Kazipet", 48, 90, 60, [("PIPE160", 24), ("CLAMP160", 3)], "M. Suresh"),
    ("LIGHTING", "WORK", "New lights, Nayeem Nagar lanes", 48, 20, 110, [("LED35", 24), ("CABLE4", 60), ("MCB32", 5)], "Md. Ismail"),
    ("SANITATION", "WORK", "Fogging against mosquitoes", 14, -70, 30, [("MALATHION", 7), ("DIESEL", 60)], "B. Komuramma"),
    ("ENGINEERING", "WORK", "Broken manhole covers, Subedari", 14, 30, 130, [("MANHOLE", 5), ("CEMENT", 10)], "T. Ravinder"),
    ("SANITATION", "VEHICLE", "Tipper service, AP36 TA 4412", 22, 90, 60, [("FILTER", 4), ("ENGOIL", 24), ("TYRE", 2)], "G. Raju"),
    ("WATER", "WORK", "Pump overhaul, Balasamudram pump house", 22, -110, -70, [("BEARING", 2), ("SEAL40", 2), ("SEWER150", 12)], "P. Komuraiah"),
]
#: on which shelf each kind of item is kept, in the central store and in the zone stores
SHELF = {"PIPE": ("A1", "A1"), "CONSTRUCTION": ("Y1", "B1"), "CHEMICAL": ("D1", "D1"), "ELECTRICAL": ("B1", "B1"), "PPE": ("B2", "B1"), "OFFICE": ("C1", "B1"), "TOOL": ("T1", "B1"), "CONSUMABLE": ("C1", "B1"),
         "GARDEN": ("Y1", "B1"), "FUEL": ("Y1", "B1"), "SPARE": ("C1", "B1"), "EQUIPMENT": ("Y1", "B1")}
#: items the zone stores keep some of, as a share of what the central store holds
ZONES = {"WGL": ("PIPE110", "COUP110", "CLAMP110", "BROOM", "GARBBAG", "PHENYL", "LIME", "CHLORTAB", "GLOVES", "MASK"), "KZP": ("PIPE160", "CLAMP160", "BROOM", "GARBBAG", "LIME")}
#: what is left at the end, so that the lists have something to show; the rest ends where its use leaves it
LEFT = {"MANHOLE": 4, "HYPO": 0, "DRIVER70": 0, "CLAMP110": 9, "ALUM": 350, "LED70": 38, "GLOVES": 210, "COLDMIX": 32, "TYRE": 7, "SEAL40": 6}
#: items used so rarely that they lie still
SLOW = {"BRICK": 1400, "SEWER150": 150}


def _whole(n: Decimal) -> Decimal:
    return n.quantize(Decimal(1), rounding=ROUND_HALF_UP)


class Sample:
    """The people, items and stores the sample works with, and the steps it takes in their name."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.people: Dict[str, Any] = {}
        self.items: Dict[str, InvItem] = {}
        self.stores: Dict[str, InvStore] = {}
        self.wards: Dict[int, Ward] = {}
        self.books: Dict[str, Tuple[Decimal, Decimal]] = {}  # what Finance already holds: quantity and value

    async def start(self) -> None:
        from app.api.v1.inv.common import InvContext, _stores_kept
        for u in (await self.db.execute(select(User).where(User.tenant_id == TENANT, User.is_active.is_(True)))).scalars().all():
            self.people[u.username] = InvContext(tenant_id=TENANT, user={"id": u.id, "name": u.full_name, "email": u.email, "role": u.role}, username=u.username, roles={u.role})
            self.people[u.username].extra["alone"] = True  # the stores ran by themselves until they join Finance, today
        self.people[KEEPER].store_ids = await _stores_kept(self.db, TENANT, KEEPER)
        self.items = {i.code: i for i in (await self.db.execute(select(InvItem).where(InvItem.tenant_id == TENANT))).scalars().all()}
        self.stores = {s.code: s for s in (await self.db.execute(select(InvStore).where(InvStore.tenant_id == TENANT))).scalars().all()}
        from app.api.v1.inv.finance import held_there
        from app.db.fin_models import FinStockItem
        for code, fin in (await self.db.execute(select(FinStockItem.code, FinStockItem.id).where(FinStockItem.tenant_id == TENANT, FinStockItem.code.in_(list(self.items))))).all():
            n, worth = await held_there(self.db, fin)
            if n > 0:
                self.books[code] = (n, worth)
        self.wards = {w.ward_number: w for w in (await self.db.execute(select(Ward).where(Ward.tenant_id == TENANT))).scalars().all()}

    async def once(self, step: str) -> bool:
        name = f"demo:{step}"
        if await self.db.scalar(select(InvCounter.value).where(InvCounter.tenant_id == TENANT, InvCounter.name == name)):
            return False
        self.db.add(InvCounter(tenant_id=TENANT, name=name, value=1))
        return True

    async def free(self, code: str) -> Decimal:
        from app.api.v1.inv.ledger import free_total
        return (await free_total(self.db, TENANT, [self.items[code].id]))[self.items[code].id]

    def last_day(self, code: str, part: float = 1.0) -> Optional[datetime.date]:
        days = self.items[code].shelf_days
        return today() + datetime.timedelta(days=int(days * part)) if days else None

    def lot(self, code: str) -> Optional[str]:
        return f"{code[:3]}{today():%y%m%d}" if self.items[code].shelf_days else None

    async def ask(self, department: str, kind: str, title: str, lines: Sequence[Tuple[str, float]], *, place: Tuple[int, int, int], who: Optional[str] = None, days: int = 1, urgent: bool = False,
                  ref: Optional[str] = None, note: Optional[str] = None):
        from app.api.v1.inv.requests import open_request
        from app.schemas.inv import RequestIn, RequestLineIn
        ward, east, north = place
        lng, lat = off(ward, east, north)
        r = await open_request(self.db, self.people[who or PEOPLE[department][0]], RequestIn(
            department=department, job_type=kind, job_ref=ref, job_title=title, ward_id=self.wards[ward].id, latitude=lat, longitude=lng, needed_by=today() + datetime.timedelta(days=days), urgent=urgent,
            note=note, lines=[RequestLineIn(item=c, quantity=Decimal(str(n))) for c, n in lines]))
        await self.db.flush()
        return r

    async def decide(self, r, approve: bool = True, note: Optional[str] = None, less: Optional[Dict[int, float]] = None) -> None:
        from app.api.v1.inv.requests import decide_request, lines_of
        from app.schemas.inv import ApprovedLine, RequestDecideIn
        who = COMMISSIONER if r.needs == "COMMISSIONER" else PEOPLE[r.department][1]
        lines = [ApprovedLine(line_no=x.line_no, quantity=Decimal(str((less or {}).get(x.line_no, x.asked)))) for x in await lines_of(self.db, r)] if approve else []
        await decide_request(self.db, self.people[who], r, RequestDecideIn(approve=approve, note=note, lines=lines))
        await self.db.flush()

    async def give(self, r, to: str, share: float = 1.0) -> List[Any]:
        """Everything kept aside for a request, one slip from each store that keeps some."""
        from app.api.v1.inv.issues import give
        from app.api.v1.inv.requests import held_for, lines_of
        from app.schemas.inv import GiveIn, GiveLine
        lines = {x.id: x for x in await lines_of(self.db, r)}
        by_store: Dict[str, List[GiveLine]] = {}
        for line_id, holds in (await held_for(self.db, list(lines))).items():
            for h in holds:
                n = _whole(h.quantity * Decimal(str(share))) if share < 1 else h.quantity
                if n > 0:
                    by_store.setdefault(h.store_id, []).append(GiveLine(line_no=lines[line_id].line_no, quantity=n))
        out = []
        for store in self.stores.values():
            if store.id in by_store:
                keeper = self.people[KEEPER if store.id in self.people[KEEPER].store_ids else OFFICER]
                out.append(await give(self.db, keeper, r, GiveIn(store=store.code, given_to=to, lines=sorted(by_store[store.id], key=lambda x: x.line_no))))
                await self.db.flush()
        return out

    async def finish(self, slip, back: float = 0) -> None:
        """What was used on the job; `back`: the share that was not, and came back."""
        from app.api.v1.inv.issues import bring_back
        from app.core.module_kit import utcnow
        from app.schemas.inv import SlipLineIn, SlipPartIn
        rows = (await self.db.execute(select(InvSlipLine).where(InvSlipLine.slip_id == slip.id))).scalars().all()
        left = {x.id: _whole(x.quantity * Decimal(str(back))) for x in rows}
        if any(n > 0 for n in left.values()):
            await bring_back(self.db, self.people[OFFICER], slip, SlipPartIn(lines=[SlipLineIn(line_id=i, quantity=n) for i, n in left.items() if n > 0]))
        for x in (await self.db.execute(select(InvSlipLine).where(InvSlipLine.slip_id == slip.id).execution_options(populate_existing=True))).scalars().all():
            x.used, x.settled_at = x.quantity - x.returned, utcnow()
        await self.db.flush()

    async def move(self, a: str, b: str, lines: Sequence[Tuple[str, Decimal]], reason: str, arrived: bool = True):
        from app.api.v1.inv.transfers import receive, send
        from app.schemas.inv import ArrivedIn, ArrivedLine, TransferIn, TransferLineIn
        t = await send(self.db, self.people[KEEPER], TransferIn(from_store=a, to_store=b, reason=reason, carried_by="G. Raju", vehicle_no="AP36 TA 4412", lines=[TransferLineIn(item=c, quantity=n) for c, n in lines]))
        if arrived:
            rows = (await self.db.execute(select(InvTransferLine).where(InvTransferLine.transfer_id == t.id))).scalars().all()
            category = {i.id: i.category for i in self.items.values()}
            shelf = {"A1", "B1", "D1"} if b == "WGL" else {"A1", "B1"}
            to = lambda x: SHELF[category[x.item_id]][1]  # noqa: E731
            await receive(self.db, self.people[OFFICER], t, ArrivedIn(lines=[ArrivedLine(line_id=x.id, quantity=x.sent, bin=to(x) if to(x) in shelf else None) for x in rows]))
        await self.db.flush()
        return t

    def full(self, code: str, part: str) -> Decimal:
        """How much a delivery fills the store up to; an item Finance holds stays below that, so that the last delivery can bring it to the same."""
        return _whole(self.books[code][0] * Decimal("0.65") if code in self.books else self.items[code].max_qty * Decimal(part))

    async def stock_up(self, code: str, quantity: Decimal, value: Optional[Decimal] = None) -> None:
        """Goods received into the central store."""
        from app.api.v1.inv.ledger import Why, bring_in, lock_items
        from app.api.v1.inv.requests import fill_waiting
        ctx, item = self.people[OFFICER], self.items[code]
        shelf = await self._bin("CEN", SHELF[item.category][0])
        held = (await lock_items(self.db, ctx, [item.id]))[item.id]
        # prices move a little from one purchase to the next
        price = (item.rate * Decimal(100 + (today().month * 7 + len(code)) % 9 - 4) / 100).quantize(Decimal("0.01"))
        await bring_in(self.db, ctx, held, self.stores["CEN"], quantity, value or quantity * price, Why("RECEIPT", f"GRN-{today():%y%m}-{code}"), bin_id=shelf, lot_no=self.lot(code) or "", expires_on=self.last_day(code))
        await fill_waiting(self.db, ctx, [item.id])

    async def _bin(self, store: str, shelf: str) -> str:
        from app.api.v1.inv.common import load_bin
        return await load_bin(self.db, self.people[OFFICER], self.stores[store], shelf)


async def _opening(s: Sample) -> None:
    from app.api.v1.inv.items import open_stock
    from app.schemas.inv import OpeningLine
    lines = []
    for code, item in s.items.items():
        n = Decimal(SLOW.get(code) or s.full(code, "0.7"))
        lines.append(OpeningLine(item=code, quantity=n, value=(n * item.rate).quantize(Decimal("0.01")), bin=SHELF[item.category][0], lot_no=s.lot(code), expires_on=s.last_day(code)))
    await open_stock(s.db, s.people[OFFICER], "CEN", lines)
    await s.db.commit()


async def _to_zones(s: Sample) -> None:
    """The zone stores are filled from the central one, up to a third of it."""
    from app.api.v1.inv.ledger import free_by_store
    for zone, codes in ZONES.items():
        ids = [s.items[c].id for c in codes]
        there = await free_by_store(s.db, TENANT, ids)
        lines = []
        for c in codes:
            here, at = (there.get((s.items[c].id, s.stores[k].id), {}).get("free", Decimal(0)) for k in ("CEN", zone))
            n = _whole(here * Decimal("0.35") - at)
            if n > 0 and at < here * Decimal("0.2"):
                lines.append((c, n))
        if lines:
            await s.move("CEN", zone, lines, "Monthly stock for the zone")


async def _six_months(s: Sample, buy: Buying, care: Care) -> None:
    turn = 0
    for week in range(WEEKS, 0, -1):
        for n in range(5):
            department, kind, title, ward, east, north, lines, to = JOBS[turn % len(JOBS)]
            turn += 1
            day = week * 7 - n
            if day < 4:
                continue
            with days_ago(day):
                r = await s.ask(department, kind, title, lines, place=(ward, east, north), days=2, ref=f"WRK-{today():%y%m}-{turn:03d}")
            with days_ago(day - 1):
                await s.decide(r)
                slips = await s.give(r, to)
            with days_ago(max(day - 3, 1)):
                for slip in slips:
                    if day > 14:
                        await s.finish(slip, back=0.15 if turn % 6 == 0 else 0)
        with days_ago(week * 7 - 5):
            wants = {}
            if week > 3:
                for code, item in s.items.items():
                    free = await s.free(code)
                    if code not in SLOW and not item.is_asset and free <= min(item.reorder_qty, s.full(code, "0.8") * Decimal("0.75")):
                        wants[code] = _whole(s.full(code, "0.8") - free)
        await buy.restock(week * 7 - 5, wants)
        with days_ago(week * 7 - 5):
            if week % 4 == 0:
                await _to_zones(s)
        await care.week(week)
        await s.db.commit()


async def _levels(s: Sample) -> None:
    """A last large job takes some items down to where the lists have something to say."""
    lines = []
    with days_ago(5):
        for code, left in LEFT.items():
            free = await s.free(code)
            if free > left:
                lines.append((code, float(free - left)))
        r = await s.ask("ENGINEERING", "WORK", "Repairs after the heavy rain", lines, place=(35, 20, -40), ref="WRK-RAIN-01")
    with days_ago(4):
        await s.decide(r)
        for slip in await s.give(r, "T. Ravinder"):
            await s.finish(slip)
    with days_ago(3):
        for code, (n, worth) in s.books.items():
            item = s.items[code]
            await s.db.refresh(item)
            if n > item.held_qty and worth > item.held_value:
                await s.stock_up(code, n - item.held_qty, worth - item.held_value)
    await s.db.commit()


async def _join(s: Sample) -> None:
    """The stores join Finance: what every item is worth goes into the books, and the Commissioner approves it."""
    from app.api.v1.fin.common import FinContext
    from app.api.v1.fin.vouchers import post_voucher
    from app.api.v1.inv.finance import join_all
    from app.db.fin_models import FinVoucher
    for ctx in s.people.values():
        ctx.extra.pop("alone")
    if await join_all(s.db, s.people[OFFICER]):
        voucher = await s.db.scalar(select(FinVoucher).where(FinVoucher.tenant_id == TENANT, FinVoucher.source_module == "STOCK", FinVoucher.prepared_by == OFFICER).order_by(FinVoucher.prepared_at.desc()).limit(1))
        if voucher is not None:
            await post_voucher(s.db, FinContext(tenant_id=TENANT, user={}, username=COMMISSIONER, roles={"commissioner"}), voucher)
    await s.db.commit()


async def _today(s: Sample) -> None:
    """Work at every step, waiting for someone."""
    from app.api.v1.inv.corrections import write_off_from
    db = s.db
    leak = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == TENANT, WaterComplaint.status != "CLOSED", WaterComplaint.latitude.is_not(None), WaterComplaint.complaint_type.in_(
        ("LEAK", "LEAKAGE", "PIPE_BURST", "NO_SUPPLY", "LOW_PRESSURE"))).order_by(WaterComplaint.created_at.desc()).limit(1))
    if leak is not None:  # the one to show: a complaint, the store and the job's own list of material
        await s.ask("WATER", "WATER_COMPLAINT", "", [("PIPE110", 12), ("COUP110", 4), ("CLAMP110", 1)], place=(14, 0, 0), days=0, urgent=True, ref=leak.complaint_no, note="Road is open; traffic police are waiting")
    with days_ago(4):
        await s.ask("SANITATION", "WORK", "Drain cleaning before the festival, Mandi Bazar", [("BLEACH", 50), ("GLOVES", 40), ("LIME", 10)], place=(56, -50, 60), days=5)
    with days_ago(1):
        await s.ask("LIGHTING", "WORK", "Festival lighting, MG Road", [("LED70", 24), ("CABLE4", 120), ("TAPE", 20)], place=(56, 70, 20), days=6)
        ready = await s.ask("PARKS", "WORK", "Planting beside Bhadrakali Lake", [("SAPLING", 40), ("COMPOST", 6)], place=(22, 200, 160), days=1)
        await s.decide(ready)
        waits = await s.ask("ENGINEERING", "WORK", "Manhole covers, Desaipet Road", [("MANHOLE", 6), ("CEMENT", 6)], place=(35, 110, 90), days=3, urgent=True)
        await s.decide(waits)
    with days_ago(2):
        none = await s.ask("WATER", "WORK", "Chlorination of the Kazipet reservoir", [("HYPO", 6)], place=(48, 40, 30), days=2)
        await s.decide(none)
        no = await s.ask("SANITATION", "OFFICE", "Chairs and registers for the sanitation office", [("REGISTER", 40)], place=(22, 0, 0), days=6)
        await s.decide(no, approve=False, note="Ten registers were given last month. Ask again when they are finished.")
        out = await s.ask("WATER", "WORK", "Valve change, Subedari", [("VALVE100", 2), ("SOLVENT", 3)], place=(14, 60, 20), days=1)
        await s.decide(out)
    await s.give(out, "M. Yadagiri (Water Field Staff)")
    with days_ago(1):
        await s.move("CEN", "KZP", [("PIPE160", Decimal(20)), ("GARBBAG", Decimal(200))], "Kazipet store is running low")
        await s.move("CEN", "WGL", [("BROOM", Decimal(40)), ("PHENYL", Decimal(10))], "Street sweeping, zone 2", arrived=False)
    # two bags found wet, and a can that is past its last day
    rows = {(st.item_id, st.store_id): st for st in (await db.execute(select(InvStock).where(InvStock.tenant_id == TENANT, InvStock.quantity > 3, InvStock.state == "GOOD"))).scalars().all()}
    wet = rows.get((s.items["CEMENT"].id, s.stores["CEN"].id))
    if wet is not None:
        await write_off_from(db, s.people[KEEPER], wet.id, "DAMAGED", Decimal(3), "Bags got wet under the leaking roof")
    await db.commit()


async def seed_demo(db: AsyncSession) -> None:
    s = Sample(db)
    await s.start()
    if len(s.items) < 40 or not all(p in s.people for p in (CREW, WATER_OFFICER, SWEEPER, INSPECTOR, ENGINEER, COMMISSIONER)) or not await s.once("work"):
        return
    buy = Buying(s)
    await buy.start()
    with days_ago(WEEKS * 7 + 3):
        await _opening(s)
        await _to_zones(s)
        await db.commit()
    with days_ago(WEEKS * 7 + 20):
        await buy.contracts()
    care = Care(s)
    await _six_months(s, buy, care)
    await _levels(s)
    await _join(s)
    await _today(s)
    await buy.today()
    await care.today()
    moves = await db.scalar(select(func.count()).select_from(InvStock).where(InvStock.tenant_id == TENANT, InvStock.quantity > 0))
    logger.info("Stores: six months of sample work; %d lots on the shelves.", moves)
