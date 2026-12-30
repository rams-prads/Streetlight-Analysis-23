"""
Half a year of looking after things in the sample city's stores: fuel for seven vehicles, safety gear for the field workers, tools lent and brought back, the
yearly check, and what was sold as scrap. Goes through the same steps as real work, and leaves something waiting at each of them.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select

from app.core.module_kit import days_ago, today
from app.db.inv_care_models import InvCount, InvWorker
from app.db.inv_models import InvStock
from app.db.inv_seed import ACCOUNTANT, COMMISSIONER, KEEPER, OFFICER, TENANT

# number, name, kind of work, department, ward, sizes
WORKERS: List[Tuple[str, str, str, str, int, str]] = [
    ("SW-2201", "B. Komuramma", "SANITATION", "SANITATION", 22, "Boots 5"), ("SW-2202", "E. Sammakka", "SANITATION", "SANITATION", 22, "Boots 6"), ("SW-2203", "D. Ilaiah", "SANITATION", "SANITATION", 22, "Boots 8"),
    ("SW-5601", "G. Mallamma", "SANITATION", "SANITATION", 56, "Boots 5"), ("SW-5602", "T. Yellaiah", "SANITATION", "SANITATION", 56, "Boots 9"), ("SW-5603", "K. Saramma", "SANITATION", "SANITATION", 56, "Boots 6"),
    ("SW-1401", "J. Rajaiah", "SANITATION", "SANITATION", 14, "Boots 8"), ("SW-4801", "M. Posham", "SANITATION", "SANITATION", 48, "Boots 9"), ("SE-0101", "N. Bikshapathi", "SEWER", "WATER", 14, "Boots 9"),
    ("SE-0102", "Ch. Ravi", "SEWER", "WATER", 56, "Boots 8"), ("SE-0103", "P. Kumaraswamy", "SEWER", "WATER", 48, "Boots 9"), ("WL-0201", "M. Suresh", "WATER", "WATER", 14, "Boots 8"), ("WL-0202", "P. Komuraiah", "WATER", "WATER", 35, "Boots 9"),
    ("WL-0203", "S. Naveen", "WATER", "WATER", 48, "Boots 8"), ("WL-0204", "A. Kavitha", "WATER", "WATER", 22, "Boots 6"), ("EL-0301", "Md. Ismail", "ELECTRICAL", "LIGHTING", 56, ""), ("EL-0302", "V. Srikanth", "ELECTRICAL", "LIGHTING", 48, ""),
    ("GD-0401", "K. Laxmi", "GARDENER", "PARKS", 22, "Boots 5"), ("GD-0402", "R. Odelu", "GARDENER", "PARKS", 22, "Boots 8"), ("DR-0501", "G. Raju", "DRIVER", "SANITATION", 22, ""), ("DR-0502", "B. Sadanandam", "DRIVER", "WATER", 22, ""),
    ("EN-0601", "T. Ravinder", "", "ENGINEERING", 35, ""),
]
# number, name, kind, department, fuel, meter, normal, tank, how it is filled, driver, its number in the water section, distance or hours a week
VEHICLES: List[Tuple[str, str, str, str, str, str, str, int, str, str, Optional[str], int]] = [
    ("TS03WT1101", "Water tanker, 5 kL", "TANKER", "WATER", "DIESEL", "KM", "4", 120, "CARD", "B. Sadanandam", "TS03WT1101", 380), ("TS03WT1102", "Water tanker, 10 kL", "TANKER", "WATER", "DIESEL", "KM", "3.2", 220, "CARD", "K. Rajesh", "TS03WT1102", 420),
    ("TS03JT3301", "Sewer jetting machine", "TANKER", "WATER", "DIESEL", "KM", "3", 120, "CARD", "N. Bikshapathi", "TS03JT3301", 210), ("AP36TA4412", "Tipper, zone 2", "TIPPER", "SANITATION", "DIESEL", "KM", "4.2", 160, "CARD", "G. Raju", None, 460),
    ("TS03GA7018", "Waste collection auto, Hanamkonda", "AUTO", "SANITATION", "DIESEL", "KM", "14", 25, "COUPON", "S. Venkat", None, 240), ("TS03EA2210", "Jeep of the engineering section", "CAR", "ENGINEERING", "PETROL", "KM", "11", 45, "COUPON", "L. Prakash", None, 290),
    ("GEN1", "Generator, Balasamudram pump house", "MACHINE", "WATER", "DIESEL", "HOURS", "6", 100, "STORE", "P. Komuraiah", None, 8),
]
#: tools that get a number: item, how many
TOOLS = [("DRILL", 3), ("CUTTER", 4), ("WRENCH", 6), ("DEWATER", 2), ("LADDER", 3), ("GASMETER", 2), ("HARNESS", 4)]
#: who takes what in turn, for a week at a time
TURNS = [("WRENCH", "WL-0201", "Leak repair, Subedari"), ("GASMETER", "SE-0101", "Manhole cleaning, Mandi Bazar"), ("LADDER", "EL-0301", "Street lights, MG Road"), ("DEWATER", "WL-0202", "Flooded valve pit, Desaipet"),
         ("DRILL", "EL-0302", "New lights, Nayeem Nagar"), ("CUTTER", "WL-0203", "New connections, Hanamkonda"), ("HARNESS", "SE-0102", "Sewer cleaning, Kazipet")]
BOARD = [("Commissioner of the city", "Chairperson"), ("K. Srilatha", "Accounts officer"), ("T. Ravinder", "Municipal engineer")]


class Care:
    def __init__(self, sample):
        self.s, self.db = sample, sample.db
        self.tools: Dict[str, List[str]] = {}
        self.meters: Dict[str, Decimal] = {}
        self.turn = 0

    async def week(self, week: int) -> None:
        """Called once for every week of the past half year, the oldest first."""
        if week == 25:
            with days_ago(week * 7):
                await self._start()
        if week in (24, 20, 16, 12, 8, 4, 2):
            with days_ago(week * 7 - 1):
                await self._gear(last=week == 2)
        if week <= 14:
            with days_ago(week * 7 - 2):
                await self._fuel(week)
        if week in (22, 18, 14, 10, 6):
            await self._tools(week)
        if week == 11:
            await self._checks()
        if week in (15, 10, 5):
            await self._expired(week)
        if week == 9:
            await self._scrap()
        if week == 7:
            await self._lost()
        if week == 3:
            with days_ago(18):
                await self._count("CYCLE", "CEN", KEEPER, {})

    async def _start(self) -> None:
        from app.api.v1.inv.fuel import add_vehicle
        from app.api.v1.inv.gear import add_worker
        from app.api.v1.inv.tools import number_tools
        from app.schemas.inv import ToolsIn, VehicleIn, WorkerIn
        who = self.s.people[OFFICER]
        for n, (no, name, kind, department, ward, sizes) in enumerate(WORKERS):
            await add_worker(self.db, who, WorkerIn(worker_no=no, name=name, kind=kind or None, department=department, ward_id=self.s.wards[ward].id, mobile=f"90000009{n:02d}", sizes=sizes or None,
                                                    joined_on=today() - datetime.timedelta(days=400 + 97 * n)))
        for n, (reg, name, kind, department, fuel, meter, normal, tank, how, driver, water, _) in enumerate(VEHICLES):
            await add_vehicle(self.db, who, VehicleIn(reg_no=reg, name=name, kind=kind, department=department, fuel=fuel, meter=meter, normal=Decimal(normal), tank_litres=Decimal(tank), card_no=f"FC-10{n}" if how == "CARD" else None,
                                                      driver=driver, water_vehicle=water))
            self.meters[reg] = Decimal(1840 if meter == "HOURS" else 21000 + 7350 * n)
        for code, n in TOOLS:
            row = await self.db.scalar(select(InvStock).where(InvStock.item_id == self.s.items[code].id, InvStock.store_id == self.s.stores["CEN"].id, InvStock.state == "GOOD", InvStock.quantity >= n).limit(1))
            if row is not None:
                self.tools[code] = [t.tool_no for t in await number_tools(self.db, who, ToolsIn(stock_id=row.id, how_many=n, serials=[f"{code[:2]}{today():%y}-{k + 1:03d}" for k in range(n)]))]

    async def _gear(self, last: bool) -> None:
        """What is due is given, except to a few the last time, who are waiting for it today."""
        from app.api.v1.inv.gear import give_gear, standing
        from app.schemas.inv import GearIn, GearLine
        who = self.s.people[KEEPER]
        workers = (await self.db.execute(select(InvWorker).where(InvWorker.tenant_id == TENANT).order_by(InvWorker.worker_no))).scalars().all()
        codes = {i.id: c for c, i in self.s.items.items()}
        for w in workers[:-6] if last else workers:
            due = [(codes[x["itemId"]], x["due"]) for x in (await standing(self.db, who, [w]))[w.id] if x["due"] > 0]
            lines = [GearLine(item=c, quantity=n) for c, n in due if await self._has(c, n)]
            if lines:
                await give_gear(self.db, who, w.worker_no, GearIn(store="CEN", lines=lines))
        if last:
            await give_gear(self.db, who, "SE-0101", GearIn(store="CEN", lines=[GearLine(item="GLOVES", quantity=Decimal(1))], early_because="Torn while lifting a manhole cover"))

    async def _has(self, code: str, n: Decimal) -> bool:
        from app.api.v1.inv.ledger import free_by_store
        item, store = self.s.items[code].id, self.s.stores["CEN"].id
        return (await free_by_store(self.db, TENANT, [item])).get((item, store), {}).get("free", Decimal(0)) >= n

    async def _fuel(self, week: int) -> None:
        from app.api.v1.inv.fuel import fill, looked_into
        from app.schemas.inv import FillIn, LookIn
        for n, (reg, _, _, _, fuel, meter, normal, _, how, _, _, run) in enumerate(VEHICLES):
            went = Decimal(run * (100 + (week * 5 + n * 3) % 9 - 4) // 100)
            self.meters[reg] += went
            share = Decimal(100 + (week * 7 + n) % 9 - 4) / 100
            if reg == "TS03WT1102" and week <= 5:
                share = Decimal("1.36")  # since a month this tanker uses far more than it should
            litres = (went * Decimal(normal) if meter == "HOURS" else went / Decimal(normal)) * share
            litres = litres.quantize(Decimal("0.1"))
            blind = reg == "TS03EA2210" and week == 1
            more: Dict[str, Any] = {"store": "CEN"} if how == "STORE" else {"amount": (litres * self.s.items[fuel].rate).quantize(Decimal("0.01")), "pump": "Bharat Petroleum, Hunter Road"}
            more |= {"slip_no": f"BP-{today():%m%d}{n}"} if how == "CARD" else {"coupon_no": f"CP-{today():%y%m%d}-{n}"} if how == "COUPON" else {}
            f = await fill(self.db, self.s.people[KEEPER], reg, FillIn(how=how, filled_on=today(), litres=litres, reading=None if blind else self.meters[reg], no_reading_because="The meter cable is broken" if blind else None, **more))
            if f.state == "ODD" and week > 3:
                await looked_into(f.fill_no, LookIn(outcome="REPAIR", note="Sent to the workshop: the injector leaks"), self.s.people[OFFICER], self.db)
        await self.db.flush()

    # ---- tools ----
    async def _tools(self, week: int) -> None:
        from app.api.v1.inv.tools import lend, take_back
        from app.schemas.inv import LendIn, ToolBackIn
        who = self.s.people[KEEPER]
        with days_ago(week * 7 - 1):
            for code, worker, job in TURNS:
                if code in self.tools:
                    await lend(self.db, who, self.tools[code][self.turn % len(self.tools[code])], LendIn(worker=worker, job_ref=job))
        with days_ago(week * 7 - 6):
            for code, _, _ in TURNS:
                if code in self.tools:
                    broken = code == "DRILL" and week == 6
                    await take_back(self.tools[code][self.turn % len(self.tools[code])], ToolBackIn(damaged=broken, note="The switch does not work" if broken else None), who, self.db)
        self.turn += 1

    async def _lost(self) -> None:
        """A wrench that was not found again; its price is still to be recovered."""
        from app.api.v1.inv.corrections import decide_correction
        from app.api.v1.inv.tools import lend, lost
        from app.db.inv_models import InvCorrection
        from app.schemas.inv import DecideIn, LendIn, PapersIn
        if "WRENCH" not in self.tools:
            return
        no = self.tools["WRENCH"][-1]
        with days_ago(45):
            await lend(self.db, self.s.people[KEEPER], no, LendIn(worker="WL-0203", job_ref="Pipe laying, Nayeem Nagar"))
        with days_ago(37):
            made = await lost(no, PapersIn(reason="Left at the work site and not found the next day"), self.s.people[KEEPER], self.db)
        with days_ago(35):
            c = await self.db.scalar(select(InvCorrection).where(InvCorrection.tenant_id == TENANT, InvCorrection.correction_no == made["correctionNo"]))
            await decide_correction(self.db, self.s.people[COMMISSIONER if c.needs == "COMMISSIONER" else OFFICER], c, DecideIn(approve=True, note="Recover it from the pay"))
        await self.db.commit()

    async def _expired(self, week: int) -> None:
        """Chemicals that were not used in time are written off."""
        from app.api.v1.inv.corrections import decide_correction, write_off_from
        from app.schemas.inv import DecideIn
        with days_ago(week * 7 - 3):
            past = (await self.db.execute(select(InvStock).where(InvStock.tenant_id == TENANT, InvStock.state == "GOOD", InvStock.quantity > 0, InvStock.expires_on < today()))).scalars().all()
            made = [await write_off_from(self.db, self.s.people[OFFICER], x.id, "EXPIRED", x.quantity, "Not used before its last day") for x in past]
        with days_ago(week * 7 - 5):
            for c in made:
                await decide_correction(self.db, self.s.people[COMMISSIONER], c, DecideIn(approve=True, note="Order less of it each time"))
        await self.db.commit()

    # ---- counts ----
    async def _count(self, kind: str, store: str, who: str, off: Dict[str, int], items: Sequence[str] = ()) -> Optional[InvCount]:
        """Everything on the list is counted; `off`: how much less was found of some items."""
        from fastapi import HTTPException
        from app.api.v1.inv import counts
        from app.api.v1.inv.ledger import lock_items
        from app.schemas.inv import CountIn
        try:
            c = await counts.start_count(self.db, self.s.people[OFFICER], CountIn(kind=kind, store=store, due_on=today() + datetime.timedelta(days=7), counter=who, items=list(items)))
        except HTTPException:  # nothing is due there
            return None
        codes, left = {i.id: k for k, i in self.s.items.items()}, dict(off)
        for x in await counts.lines_of(self.db, c):
            item = (await lock_items(self.db, self.s.people[who], [x.item_id]))[x.item_id]
            row = await self.db.scalar(select(InvStock.quantity).where(InvStock.store_id == x.store_id, InvStock.item_id == x.item_id, InvStock.bin_id == x.bin_id, InvStock.lot_no == x.lot_no, InvStock.state == x.from_state))
            await counts._write(self.db, self.s.people[who], x, item, max(row - left.pop(codes[x.item_id], 0), Decimal(0)), None)
        await self.db.flush()
        await counts.hand_in(c.count_no, self.s.people[who], self.db)
        await self.db.commit()
        return c

    async def _checks(self) -> None:
        """The yearly check of the three stores by people who do not keep them."""
        from app.api.v1.inv.corrections import decide_correction
        from app.api.v1.inv.counts import lines_of, settle
        from app.db.inv_models import InvCorrection
        from app.schemas.inv import DecideIn, SettleIn, SettleLine
        with days_ago(76):
            c = await self._count("YEARLY", "CEN", ACCOUNTANT, {"BROOM": 4, "TAPE": 3})
            await self._count("YEARLY", "WGL", ACCOUNTANT, {})
            await self._count("YEARLY", "KZP", OFFICER, {})
        if c is None or c.state != "COUNTED":
            return
        with days_ago(74):
            await settle(c.count_no, SettleIn(lines=[SettleLine(line_id=x.id, reason="Broken pieces were thrown away without a note") for x in await lines_of(self.db, c) if x.difference]), self.s.people[OFFICER], self.db)
        with days_ago(72):
            for k in (await self.db.execute(select(InvCorrection).where(InvCorrection.tenant_id == TENANT, InvCorrection.ref_type == "COUNT", InvCorrection.state == "ASKED"))).scalars().all():
                await decide_correction(self.db, self.s.people[COMMISSIONER], k, DecideIn(approve=True, note="Seen. Note every breakage from now on"))
        await self.db.commit()

    # ---- disposal ----
    async def _propose(self, title: str, why: str, reason: str, way: str, stock: Sequence[Tuple[str, int, int]], tools: Sequence[Tuple[str, int]] = ()):
        from app.api.v1.inv.disposal import propose_disposal
        from app.schemas.inv import DisposalIn, DisposalLineIn
        lines = []
        for code, n, reserve in stock:
            row = await self.db.scalar(select(InvStock).where(InvStock.item_id == self.s.items[code].id, InvStock.store_id == self.s.stores["CEN"].id, InvStock.state == "GOOD", InvStock.quantity >= n).order_by(InvStock.since).limit(1))
            if row is not None:
                lines.append(DisposalLineIn(stock_id=row.id, quantity=Decimal(n), reserve=Decimal(reserve)))
        lines += [DisposalLineIn(tool_no=no, reserve=Decimal(r)) for no, r in tools]
        return await propose_disposal(self.db, self.s.people[OFFICER], DisposalIn(title=title, why=why, reason=reason, way=way, lines=lines)) if lines else None

    async def _board(self, d) -> None:
        from app.api.v1.inv.disposal import decide_disposal
        from app.schemas.inv import BoardIn, MemberIn
        await decide_disposal(self.db, self.s.people[COMMISSIONER], d, BoardIn(approve=True, met_on=today(), members=[MemberIn(name=n, post=p) for n, p in BOARD]))

    async def _scrap(self) -> None:
        from app.api.v1.inv.disposal import let_go, lines_of, record_sale
        from app.schemas.inv import LeftIn, SoldIn, SoldLine
        with days_ago(62):
            d = await self._propose("Worn tyres and cracked litter bins", "WORN_OUT", "The tyres are below the safe tread and the bins are cracked through", "AUCTION", [("TYRE", 4, 700), ("BIN120", 3, 250)])
        if d is None:
            return
        with days_ago(57):
            await self._board(d)
        with days_ago(41):
            await record_sale(self.db, self.s.people[OFFICER], d, SoldIn(sale_ref=f"MSTC/{today():%y}/1182", sold_on=today(), buyer="Sri Lakshmi Scrap Traders (demo)", lines=[SoldLine(line_no=x.line_no, amount=x.reserve + 145) for x in await lines_of(self.db, d)]))
        with days_ago(38):
            await let_go(self.db, self.s.people[OFFICER], d, LeftIn(left_on=today(), paid_ref="RC-20418", paid_on=today(), vehicle_no="TS03UB7712"))
        await self.db.commit()

    # ---- what waits today ----
    async def today(self) -> None:
        from app.api.v1.inv.counts import start_count
        from app.api.v1.inv.tools import lend, lost
        from app.schemas.inv import CountIn, LendIn, PapersIn
        keeper = self.s.people[KEEPER]
        for ago, days, turns in ((12, 7, TURNS[1:3]), (3, 7, [TURNS[0], TURNS[3], TURNS[6]])):  # two late, three in time
            with days_ago(ago):
                for code, worker, job in turns:
                    if code in self.tools:
                        await lend(self.db, keeper, self.tools[code][0], LendIn(worker=worker, job_ref=job, due_on=today() + datetime.timedelta(days=days)))
        if "CUTTER" in self.tools:
            with days_ago(9):
                await lend(self.db, keeper, self.tools["CUTTER"][1], LendIn(worker="WL-0204", job_ref="House connections, Balasamudram"))
            with days_ago(1):
                await lost(self.tools["CUTTER"][1], PapersIn(reason="Taken from the work site at night. Reported to the police"), keeper, self.db)
        with days_ago(1):
            await self._count("SPOT", "CEN", KEEPER, {"GLOVES": 6, "VEST": 1}, ("GLOVES", "BOOTS", "MASK", "VEST", "HELMET"))
            await start_count(self.db, self.s.people[OFFICER], CountIn(kind="SPOT", store="CEN", due_on=today() + datetime.timedelta(days=3), counter=KEEPER, category="CHEMICAL"))
        # one lot is past its last day and one is about to be
        lots = (await self.db.execute(select(InvStock).where(InvStock.tenant_id == TENANT, InvStock.store_id == self.s.stores["WGL"].id, InvStock.state == "GOOD", InvStock.quantity > 0, InvStock.expires_on.is_not(None),
                                                             InvStock.item_id.in_([self.s.items["CHLORTAB"].id, self.s.items["PHENYL"].id])).order_by(InvStock.expires_on))).scalars().all()
        for days, lot in zip((-2, 24), lots):
            lot.expires_on = today() + datetime.timedelta(days=days)
        with days_ago(6):
            await self._propose("Failed LED street lights", "SCRAP", "Burnt drivers and broken covers; the makers say they cannot be repaired", "RECYCLER", [("LED35", 12, 1500)])
        if "DEWATER" in self.tools:
            with days_ago(14):
                d = await self._propose("Dewatering pump with a burnt motor", "WORN_OUT", "The motor is burnt. A new winding would cost more than the pump is worth", "AUCTION", [], [(self.tools["DEWATER"][1], 9000)])
            with days_ago(8):
                await self._board(d)
        await self.db.commit()
