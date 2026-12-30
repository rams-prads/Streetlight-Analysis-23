"""
What the sample city's stores bought: suppliers, rate contracts, six months of orders and deliveries, and today's buying waiting at every step. Everything goes
through the same steps and checks as real work.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select

from app.core.module_kit import days_ago, today
from app.core.ptx_calc import financial_year_start
from app.db.fin_models import FinVendor
from app.db.inv_buy_models import InvPurchase, InvReceiptLine
from app.db.inv_seed import ACCOUNTANT, ACCOUNTS, COMMISSIONER, KEEPER, OFFICER, TENANT

#: the suppliers: name, tax numbers, telephone, the kinds of item they sell, and whether the city has a rate contract with them
SUPPLIERS: Dict[str, Tuple[str, str, str, Tuple[str, ...], bool]] = {
    "PIPES": ("Kakatiya Pipes and Fittings (demo)", "AAECK4101A", "9000000141", ("PIPE",), True),
    "CLEAN": ("Godavari Sanitation Supplies (demo)", "AAECG4102B", "9000000142", ("CHEMICAL", "CONSUMABLE", "PPE"), True),
    "BUILD": ("Rudrama Building Materials (demo)", "AAECR4103C", "9000000143", ("CONSTRUCTION", "GARDEN"), True),
    "LIGHT": ("Deccan Electricals (demo)", "AAECD4104D", "9000000144", ("ELECTRICAL",), True),
    "FUEL": ("Thousand Pillar Fuel Station (demo)", "AAECT4105E", "9000000145", ("FUEL",), True),
    "SPARES": ("Orugallu Auto Spares (demo)", "AAECO4106F", "9000000146", ("SPARE", "EQUIPMENT", "TOOL"), False),
    "PAPER": ("Bhadrakali Paper Mart (demo)", "AAECB4107G", "9000000147", ("OFFICE",), False),
}
#: too seldom bought to be on a contract
OFF_CONTRACT = ("MANHOLE", "TMT12", "HARNESS")
MEMBERS = [("S. Padma", "Stores officer"), ("T. Ravinder", "Engineer"), ("K. Srilatha", "Accounts officer")]
MINUTES = "The committee opened and compared the offers. The lowest meets what was asked for in every point and its rate is close to that of the last purchase. The committee recommends it."


def recent(days: int) -> int:
    """So many days ago, but not before this financial year: money is only set aside in an open year."""
    return min(days, (today() - financial_year_start(today())).days)


class Buying:
    def __init__(self, sample):
        self.s, self.db = sample, sample.db
        self.vendors: Dict[str, FinVendor] = {}
        self.rates = {code: item.rate for code, item in sample.items.items()}  # what things cost half a year ago
        self.turn = 0

    @property
    def officer(self):
        return self.s.people[OFFICER]

    async def start(self) -> None:
        from app.api.v1.fin.common import next_number
        for key, (name, pan, mobile, _, _) in SUPPLIERS.items():
            v = await self.db.scalar(select(FinVendor).where(FinVendor.tenant_id == TENANT, FinVendor.name == name))
            if v is None:
                v = FinVendor(tenant_id=TENANT, vendor_no=f"V-{await next_number(self.db, TENANT, 'vendor'):05d}", kind="SUPPLIER", name=name, pan=pan, gstin=f"36{pan}1Z5", address="Warangal (demo)", mobile=mobile,
                              bank_name="Sample Payee Bank", account_number=f"20000020{mobile[-4:]}", ifsc="SAMP0000009", status="ACTIVE", changed_by=ACCOUNTANT, verified_by=ACCOUNTS, verified_at=datetime.datetime.combine(today(), datetime.time(6)))
                self.db.add(v)
                await self.db.flush()
            self.vendors[key] = v

    def before_tax(self, code: str, part: Decimal = Decimal(1)) -> Decimal:
        return (self.rates[code] * part * 100 / (100 + self.s.items[code].gst_percent)).quantize(Decimal("0.01"))

    async def contracts(self) -> None:
        """One a year with each regular supplier; the chemicals one is about to end."""
        from app.api.v1.inv.suppliers import add_contract
        from app.schemas.inv import ContractIn, ContractLineIn
        for n, (key, (_, _, _, kinds, on)) in enumerate(SUPPLIERS.items(), start=1):
            lines = [ContractLineIn(item=c, rate=self.before_tax(c, Decimal("0.97")), gst_percent=i.gst_percent) for c, i in self.s.items.items() if i.category in kinds and c not in OFF_CONTRACT]
            if on:
                last = 215 if key == "CLEAN" else 365
                await add_contract(self.db, self.officer, ContractIn(contract_no=f"RC/{today():%Y}/{n:02d}", vendor_id=self.vendors[key].id, valid_from=today(), valid_to=today() + datetime.timedelta(days=last), delivery_days=7, lines=lines))

    def supplier_of(self, code: str) -> str:
        return next(k for k, v in SUPPLIERS.items() if self.s.items[code].category in v[3])

    # ---- the steps ----
    async def start_purchase(self, title: str, lines: Sequence[Tuple[str, Any]], *, reason: str = "Stock is down to its reorder level", days: int = 20, gem: bool = False) -> InvPurchase:
        from app.api.v1.inv.purchase import open_purchase
        from app.schemas.inv import PurchaseIn, PurchaseLineIn
        return await open_purchase(self.db, self.officer, PurchaseIn(title=title, reason=reason, store="CEN", needed_by=today() + datetime.timedelta(days=days), on_gem=gem,
                                                                     lines=[PurchaseLineIn(item=c, quantity=Decimal(str(n))) for c, n in lines]))

    async def offer(self, pr: InvPurchase, who: str, part: str, *, maker: Optional[str] = None, days: int = 10, refusal: Optional[str] = None):
        """An offer at a share of what things usually cost. `who`: one of the suppliers above, or the name of another firm."""
        from app.api.v1.inv.purchase import add_offer, lines_of
        from app.schemas.inv import QuoteIn, QuoteLineIn
        codes = {i.id: c for c, i in self.s.items.items()}
        known = self.vendors.get(who)
        return await add_offer(self.db, self.officer, pr, QuoteIn(
            vendor_id=known.id if known else None, vendor_name=None if known else who, maker=maker, quoted_on=today(), valid_until=today() + datetime.timedelta(days=60), delivery_days=days, accepted=refusal is None, refusal=refusal,
            lines=[QuoteLineIn(line_no=x.line_no, rate=self.before_tax(codes[x.item_id], Decimal(part)), gst_percent=self.s.items[codes[x.item_id]].gst_percent) for x in await lines_of(self.db, pr)]))

    async def choose(self, pr: InvPurchase, quote) -> None:
        from app.api.v1.inv.purchase import choose_offer
        from app.schemas.inv import ChooseIn
        await choose_offer(self.db, self.officer, pr, ChooseIn(quote_id=quote.id))

    async def minutes(self, pr: InvPurchase) -> None:
        from app.api.v1.inv.purchase import record_minutes
        from app.schemas.inv import MemberIn, MinutesIn
        await record_minutes(self.db, self.officer, pr, MinutesIn(met_on=today(), text=MINUTES, members=[MemberIn(name=n, post=p) for n, p in MEMBERS]))

    async def ready(self, pr: InvPurchase, key: str) -> None:
        """Whatever the route asks for, done as the stores officer would."""
        from app.api.v1.inv.common import get_setting
        from app.api.v1.inv.purchase import rule_of, set_route
        from app.schemas.inv import RouteIn
        if pr.route != "CONTRACT":
            rule = rule_of((await get_setting(self.db, TENANT, "buying"))["rules"], pr.route)
            best = await self.offer(pr, key, "0.98", maker="Everest" if pr.on_gem else None)
            for name, maker, part in (("Sri Sai Traders (demo)", "Falcon", "1.03"), ("Laxmi Enterprises (demo)", "Sagar", "1.06"))[:max(rule["quotes"] - 1, 0)]:
                await self.offer(pr, name, part, maker=maker if pr.on_gem else None)
            await self.choose(pr, best)
            if rule["minutes"]:
                await self.minutes(pr)
            if pr.split_json or rule.get("tender"):
                await set_route(self.db, self.officer, pr, RouteIn(route=pr.route, reference=f"NIT/{today():%Y}/{pr.purchase_no[-3:]}" if rule.get("tender") else None,
                                                                   split_reason="The usual stock for the month. The last purchase is used up" if pr.split_json else None))

    async def approve(self, pr: InvPurchase, note: Optional[str] = None) -> None:
        from app.api.v1.inv.purchase import decide_purchase, send_purchase
        from app.schemas.inv import PurchaseDecideIn
        await send_purchase(self.db, self.officer, pr)
        await decide_purchase(self.db, self.s.people[COMMISSIONER], pr, PurchaseDecideIn(approve=True, note=note))

    async def order(self, pr: InvPurchase, due: Sequence[Tuple[int, int, Any]] = ()):
        """`due`: (line, days from now, quantity)"""
        from app.api.v1.inv.orders import place_order
        from app.schemas.inv import DueIn, OrderIn
        return await place_order(self.db, self.officer, pr, OrderIn(gem_no=f"GEMC-51168{today():%y%m}{pr.purchase_no[-4:]}" if pr.on_gem else None,
                                                                    due=[DueIn(line_no=n, due_on=today() + datetime.timedelta(days=d), quantity=Decimal(str(q))) for n, d, q in due]))

    async def came(self, o, share: Dict[int, Any] = {}):  # noqa: B006
        """What came, counted by the storekeeper: everything still open, or the quantity given for a line."""
        from app.api.v1.inv.orders import order_lines
        from app.api.v1.inv.receipts import take_in
        from app.db.inv_demo import SHELF
        from app.schemas.inv import CameIn, CameLine
        codes, lines = {i.id: c for c, i in self.s.items.items()}, []
        for x in await order_lines(self.db, o):
            n = Decimal(str(share.get(x.line_no, x.quantity - x.received)))
            if n > 0:
                code = codes[x.item_id]
                lines.append(CameLine(line_no=x.line_no, challan_qty=n, counted=n, lot_no=self.s.lot(code), expires_on=self.s.last_day(code), bin=SHELF[self.s.items[code].category][0]))
        return await take_in(self.db, self.s.people[KEEPER], o, CameIn(challan_no=f"DC-{o.order_no[-9:]}-{len(share) or 1}", challan_on=today(), came_on=today(), vehicle_no="TS03 UB 7719", lines=lines))

    async def inspect(self, r, refused: Optional[Tuple[int, str]] = None, tested: Optional[str] = None) -> None:
        """All of it accepted, but for `refused`: so many of the first line, and why."""
        from app.api.v1.inv.receipts import inspect_goods, receipt_lines
        from app.schemas.inv import InspectIn, InspectLine
        rows: List[InvReceiptLine] = await receipt_lines(self.db, r)
        lines = [InspectLine(line_id=x.id, accepted=x.counted - (min(refused[0], int(x.counted)) if refused and n == 0 else 0), reason=refused[1] if refused and n == 0 else None) for n, x in enumerate(rows)]
        await inspect_goods(self.db, self.officer, r, InspectIn(how="TESTED" if tested else "LOOKED", lab_name="Regional Testing Laboratory (demo)" if tested else None, lab_report=tested, lines=lines))

    # ---- six months of it ----
    async def restock(self, day: int, wants: Dict[str, Decimal]) -> None:
        """One order to each supplier for what was running out, delivered on that day."""
        from app.api.v1.inv.receipts import record_sent_back
        from app.schemas.inv import SentBackIn
        by: Dict[Tuple[str, bool], List[Tuple[str, Decimal]]] = {}
        for code, n in wants.items():
            key = self.supplier_of(code)
            by.setdefault((key, not SUPPLIERS[key][4] or code in OFF_CONTRACT), []).append((code, n))
        titles = {"PIPES": "Pipes and fittings", "CLEAN": "Cleaning material and chemicals", "BUILD": "Building material", "LIGHT": "Street light material", "FUEL": "Fuel and oil", "SPARES": "Spares for vehicles and pumps", "PAPER": "Paper and stationery"}
        for (key, loose), lines in by.items():
            self.turn += 1
            late = self.turn % 5 == 0
            with days_ago(day + (13 if late else 4 + self.turn % 4)):
                pr = await self.start_purchase(f"{titles[key]} for the stores", lines, gem=loose and all(self.s.items[c].gem_category for c, _ in lines))
                await self.ready(pr, key)
                await self.approve(pr)
                o = await self.order(pr, [(n, 7, q) for n, (_, q) in enumerate(lines, start=1)] if late else ())
            with days_ago(day):
                r = await self.came(o)
                some = self.turn % 9 == 4 and lines[0][1] >= 20
                await self.inspect(r, (int(lines[0][1] / 20), "Damaged on the way") if some else None)
                if some:
                    await record_sent_back(self.db, self.s.people[KEEPER], r, SentBackIn(on=today(), note="Taken back by the same lorry"))
                    from app.api.v1.inv.orders import close_order
                    await close_order(self.db, self.officer, o, "The few that were damaged are left out")

    # ---- today ----
    async def _bill(self, o, r) -> None:
        """Entered by the accountant against the order and passed by the accounts officer."""
        from app.api.v1.fin.bills import _store, checklist_for, pass_bill, submit_bill
        from app.api.v1.fin.common import FinContext
        from app.db.fin_models import FinCommitment
        from app.schemas.fin import BillIn, BillLineIn
        c = await self.db.get(FinCommitment, o.commitment_id)
        clerk, chief = (FinContext(tenant_id=TENANT, user={}, username=u, roles={self.s.people[u].user["role"]}) for u in (ACCOUNTANT, ACCOUNTS))
        bill = await _store(self.db, clerk, None, BillIn(bill_type="SUPPLY", vendor_id=o.vendor_id, commitment_id=c.id, fund_id=c.fund_id, gst_amount=r.gst, grn_ref=r.receipt_no, invoice_no=f"INV/{today():%y%m}/{o.order_no[-3:]}",
                                                         invoice_date=today(), received_date=today(), narration=f"Goods on order {o.order_no}", lines=[BillLineIn(account_head_id=c.account_head_id, function_id=c.function_id, amount=r.value)]))
        await submit_bill(self.db, clerk, bill)
        await pass_bill(self.db, chief, bill, await checklist_for(self.db, TENANT, "SUPPLY"))

    async def today(self) -> None:
        """Buying at every step: compared, waiting for approval, to be ordered, late, to be inspected, refused in part, and paid for."""
        from app.api.v1.inv.planning import make_plan, year_code
        from app.api.v1.inv.purchase import send_purchase
        from app.schemas.inv import PlanIn
        # late: chlorine that a request waits for
        with days_ago(recent(12)):
            pr = await self.start_purchase("Chlorine and phenyl for the rains", [("HYPO", 45), ("PHENYL", 60)], reason="Reservoirs are chlorinated from this stock")
            await self.approve(pr)
            await self.order(pr, [(1, 7, 45), (2, 7, 60)])
        # came yesterday, to be inspected
        with days_ago(recent(8)):
            pr = await self.start_purchase("Breakers and cable for street lights", [("MCB32", 30), ("CABLE4", 300)], reason="Repairs wait for these parts")
            await self.approve(pr)
            lights = await self.order(pr)
        with days_ago(recent(1)):
            await self.came(lights)
        # the first half came with cracked pipes; the second half is still to come
        with days_ago(recent(9)):
            pr = await self.start_purchase("Pipes for the summer works", [("PIPE110", 400), ("COUP110", 80)], reason="New connections in Hanamkonda and Kazipet")
            await self.approve(pr)
            pipes = await self.order(pr, [(1, 7, 200), (1, 25, 200), (2, 7, 80)])
        with days_ago(recent(1)):
            half = await self.came(pipes, {1: 200, 2: 80})
        await self.inspect(half, (12, "Cracked at the socket end"), tested="RTL/2291")
        # bought, received and paid for
        with days_ago(recent(14)):
            pr = await self.start_purchase("Tyres for the tippers", [("TYRE", 5)], reason="Two tippers are off the road", gem=True)
            await self.ready(pr, "SPARES")
            await self.approve(pr)
            tyres = await self.order(pr)
        with days_ago(recent(2)):
            fitted = await self.came(tyres)
        await self.inspect(fitted)
        await self._bill(tyres, fitted)
        # and again, a fortnight later: together they are above the limit
        pr = await self.start_purchase("More tyres for the tippers", [("TYRE", 4)], reason="One more tipper needs a full set", gem=True, days=12)
        await self.offer(pr, "SPARES", "0.98", maker="Everest")
        # compared, and waiting for the committee
        with days_ago(recent(2)):
            pr = await self.start_purchase("Manhole covers", [("MANHOLE", 24), ("TMT12", 400)], reason="Six open manholes on Desaipet Road, and the store is nearly empty", days=9)
            best = await self.offer(pr, "BUILD", "0.97", days=8)
            await self.offer(pr, "Sri Sai Traders (demo)", "1.02", days=15)
            await self.offer(pr, "Laxmi Enterprises (demo)", "0.88", days=20, refusal="Cast iron offered, and ductile iron was asked for")
            await self.offer(pr, "Hanuman Castings (demo)", "1.05", days=6)
            await self.choose(pr, best)
        # waiting for the Commissioner
        with days_ago(recent(3)):
            pr = await self.start_purchase("Dewatering pumps before the rains", [("DEWATER", 2)], reason="Two pumps failed last season and low areas flood within an hour", gem=True, days=25)
            await self.ready(pr, "SPARES")
            await send_purchase(self.db, self.officer, pr)
        # approved, and to be ordered
        with days_ago(recent(4)):
            pr = await self.start_purchase("Paper for the offices", [("PAPERA4", 120)], reason="Stock for the quarter", gem=True)
            await self.ready(pr, "PAPER")
        await self.approve(pr, "Order at once")
        # next year's plan
        plan = await make_plan(self.db, self.officer, PlanIn(year=year_code(today() + datetime.timedelta(days=370)), growth_percent=Decimal(5)))
        plan.state, plan.sent_at = "SENT", datetime.datetime.combine(today(), datetime.time(5))
        await self.db.commit()
