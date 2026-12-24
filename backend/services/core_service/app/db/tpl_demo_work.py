"""
Sample applications of the last months, on a new database only. Each is a story told in days: it says how long ago its next step was, and the steps of all
stories are taken in order of their days with the clock set back, through the same code as real work. So numbers, receipts, notices and history agree.
"""
import datetime
import heapq
import logging
import uuid
from typing import Any, AsyncIterator, Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import days_ago, today
from app.db.ptx_models import PtxProperty
from app.db.tpl_models import TplCase, TplPlanFeature, TplVisit
from app.db.tpl_money_models import TplDayClose, TplReceipt
from app.db.tpl_seed import CASHIER, CITIZEN, COMMISSIONER, INSPECTOR, PLANNER, TENANT, block, off
from app.db.uch_place_models import UchBooking

logger = logging.getLogger(__name__)
Story = AsyncIterator[int]
PEOPLE = {"A": ("K. Venkateshwarlu", "9000000101"), "B": ("R. Sujatha", "9000000811"), "C": ("M. Srinivas Reddy", "9000000812"), "D": ("Shaik Parveen", "9000000813"), "E": ("B. Mahender", "9000000814"),
          "F": ("G. Latha", "9000000815"), "G": ("T. Prabhakar Rao", "9000000816"), "H": ("Ch. Anuradha", "9000000817")}


def rect(ward: int, x: float, y: float, w: float, h: float) -> Dict[str, Any]:
    return block(ward, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)])


def spot(ward: int, x: float, y: float) -> Dict[str, Any]:
    return {"type": "Point", "coordinates": off(ward, x, y)}


class Office:
    """The people of the sample city at work."""

    def __init__(self, db: AsyncSession, people: Dict[str, Any]):
        self.db, self.people, self.papers = db, people, []

    async def ready(self) -> None:
        from app.api.v1.tpl.uploads import STORAGE_DIR
        from app.db.grv_seed import _demo_photo
        (STORAGE_DIR / TENANT).mkdir(parents=True, exist_ok=True)
        for done in (False, True):
            ref = f"{uuid.UUID(int=13 + done).hex}.png"
            (STORAGE_DIR / TENANT / ref).write_bytes(_demo_photo(done))
            self.papers.append(ref)

    @property
    def paper(self) -> List[str]:
        return [self.papers[0]]

    async def open(self, kind: str, who: str = "A", **values: Any) -> str:
        """The citizen of the demonstration applies for themselves; everybody else at the counter."""
        from app.api.v1.tpl.cases import open_case
        from app.schemas.tpl import OpenIn
        person, mobile = PEOPLE[who]
        if who != "A" and kind in ("LAYOUT", "LRS"):
            values = {"from": "DESK", **values}
        return (await open_case(kind, OpenIn(values={"person": person, "mobile": mobile, **values}), self.people[CITIZEN if who == "A" else PLANNER], self.db))["caseNo"]

    async def act(self, no: str, code: str, by: str = PLANNER, **values: Any) -> None:
        from app.api.v1.tpl.cases import act
        from app.schemas.tpl import ActIn
        await act(no, code, ActIn(values=values), self.people[by], self.db)

    async def page(self, no: str) -> Dict[str, Any]:
        from app.api.v1.tpl.cases import one_case
        return await one_case(no, self.people[PLANNER], self.db)

    async def offered(self, no: str, code: str) -> Dict[str, Any]:
        """The answers a step already suggests, and a reason when a check that did not pass has to be explained."""
        fields = next(a for a in (await self.page(no))["actions"] if a["code"] == code)["fields"]
        out = {f["key"]: f["value"] for f in fields if f.get("value") not in (None, "", [])}
        return {**out, **({"why": "Seen on site: the shapes on the map are approximate here."} if any(f["key"] == "why" for f in fields) else {})}

    async def pay(self, no: str, mode: str = "CASH") -> None:
        from app.api.v1.tpl.money import collect, finish_online, start_online, what_is_due
        from app.schemas.tpl import OnlinePayIn, OnlineStartIn, PayIn
        amount = (await what_is_due(no, self.people[CASHIER], self.db))["due"]
        if amount <= 0:
            return
        if mode == "ONLINE":
            order = await start_online(OnlineStartIn(ref_no=no, amount=amount), self.people[CITIZEN], self.db)
            await finish_online(order["orderId"], OnlinePayIn(success=True), self.people[CITIZEN], self.db)
            return
        more = {} if mode == "CASH" else {"reference": f"SAMPLE{uuid.uuid4().hex[:8].upper()}"}
        if mode == "DD":
            more.update(bank="State Bank of India", instrument_date=today())
        await collect(PayIn(ref_no=no, amount=amount, mode=mode, idempotency_key=f"demo-{uuid.uuid4().hex}", **more), self.people[CASHIER], self.db)

    async def visit(self, no: str, note: str, **found: Any) -> None:
        """The inspector reports the visit that waits for them, from the place."""
        from app.api.v1.tpl.visits import report
        from app.schemas.tpl import ActIn
        v = (await self.db.execute(select(TplVisit).where(TplVisit.tenant_id == TENANT, TplVisit.ref_no == no, TplVisit.state == "PLANNED"))).scalars().first()
        await report(v.visit_no, ActIn(values={"photoRef": self.papers[1], "latitude": v.latitude, "longitude": v.longitude, "note": note, **found}), self.people[INSPECTOR], self.db)

    async def objects(self, no: str, person: str, mobile: str, text: str) -> str:
        from app.api.v1.tpl.landuse import object_to_case
        from app.schemas.tpl import ObjectionIn
        return (await object_to_case(no, ObjectionIn(person=person, mobile=mobile, text=text), self.people[PLANNER], self.db))["objectionNo"]

    async def answers(self, objection: str, accept: bool, text: str) -> None:
        from app.api.v1.tpl.objections import answer
        from app.schemas.tpl import AnswerIn
        await answer(objection, AnswerIn(accept=accept, answer=text), self.people[PLANNER], self.db)

    async def close_days(self) -> None:
        """The cashier's earlier days, counted and checked."""
        from app.api.v1.tpl.money import check_day, close_day
        from app.schemas.tpl import DayCloseIn, DayVerifyIn
        days = (await self.db.execute(select(TplReceipt.receipt_date).where(TplReceipt.tenant_id == TENANT, TplReceipt.collected_by == CASHIER, TplReceipt.day_close_id.is_(None), TplReceipt.receipt_date < today()).distinct())).scalars().all()
        for on in sorted(days):
            with days_ago((today() - on).days):
                cash = sum(x for x in (await self.db.execute(select(TplReceipt.amount).where(TplReceipt.tenant_id == TENANT, TplReceipt.collected_by == CASHIER, TplReceipt.receipt_date == on, TplReceipt.payment_mode == "CASH",
                                                                                          TplReceipt.status != "CANCELLED"))).scalars().all())
                await close_day(DayCloseIn(close_date=on, declared_cash=cash), self.people[CASHIER], self.db)
                closed = await self.db.scalar(select(TplDayClose.id).where(TplDayClose.tenant_id == TENANT, TplDayClose.collector == CASHIER, TplDayClose.close_date == on))
                await check_day(closed, DayVerifyIn(received_cash=cash), self.people[PLANNER], self.db)


# ------------------------------------------------------------------------------------------------
# Layouts
# ------------------------------------------------------------------------------------------------

async def layout_finished(w: Office) -> Story:
    yield 172
    no = await w.open("LAYOUT", "C", name="Sai Nagar", number="Sy. No. 312", how="DRAW", frontM=12, depthM=18, roadM=12, firm="Sai Developers", planner="M. Ravi, B.Plan", licenceNo="LTP/114", papers=w.paper)
    await w.pay(no, "UPI")
    yield 160
    await w.act(no, "RECOMMEND", **await w.offered(no, "RECOMMEND"), conditions="Trees along both sides of every road.")
    yield 154
    await w.act(no, "APPROVE", COMMISSIONER)
    yield 149
    await w.pay(no, "DD")
    yield 96
    await w.act(no, "REPORT_WORKS", stages=["ROADS", "DRAINS"], photos=w.paper)
    yield 92
    await w.visit(no, "Roads are laid to their width. The drain on road 2 has no cover.", stage_ROADS="PASS", stage_DRAINS="FAIL", left_DRAINS="Cover the drain on road 2")
    yield 90
    await w.act(no, "RELEASE", **await w.offered(no, "RELEASE"))
    yield 44
    await w.act(no, "REPORT_WORKS", stages=["DRAINS", "WATER", "LIGHTS"], photos=w.paper)
    yield 39
    await w.visit(no, "All works are finished as approved.", stage_DRAINS="PASS", stage_WATER="PASS", stage_LIGHTS="PASS")
    yield 33
    await w.act(no, "DEED", deedNo="Doc 4471 of 2026", deedOn=today().isoformat(), papers=w.paper)
    yield 29
    await w.act(no, "FINAL", COMMISSIONER)


async def layout_in_works(w: Office) -> Story:
    """The demonstration citizen's own: roads done, drains to be checked by the inspector now."""
    yield 118
    no = await w.open("LAYOUT", name="Kakatiya Greens", plot=rect(56, -900, 60, 210, 150), how="DRAW", frontM=10, depthM=16, roadM=12, firm="Kakatiya Homes", planner="S. Padmaja, B.Plan", licenceNo="LTP/208", papers=w.paper)
    await w.pay(no, "ONLINE")
    yield 104
    await w.act(no, "RECOMMEND", **await w.offered(no, "RECOMMEND"))
    yield 98
    await w.act(no, "APPROVE", COMMISSIONER)
    yield 95
    await w.pay(no, "ONLINE")
    yield 36
    await w.act(no, "REPORT_WORKS", CITIZEN, stages=["ROADS"], photos=w.paper)
    yield 31
    await w.visit(no, "Roads and footpaths are complete.", stage_ROADS="PASS")
    yield 28
    await w.act(no, "RELEASE", **await w.offered(no, "RELEASE"))
    yield 3
    await w.act(no, "REPORT_WORKS", CITIZEN, stages=["DRAINS", "WATER"], photos=w.paper)


async def layout_from_state(w: Office) -> Story:
    yield 70
    await w.open("LAYOUT", "G", **{"from": "STATE", "stateNo": "DTCP/2026/884", "stateOn": (today() - datetime.timedelta(days=9)).isoformat()}, name="Green Homes", number="Sy. No. 127", how="DRAW", frontM=11, depthM=17, roadM=12, firm="Prabhakar Estates",
                 planner="M. Ravi, B.Plan", licenceNo="LTP/114", papers=w.paper)


async def layout_for_the_chief(w: Office) -> Story:
    yield 16
    no = await w.open("LAYOUT", "E", name="Rudrama Enclave", plot=rect(48, 260, 520, 160, 120), how="DRAW", frontM=9, depthM=15, roadM=12, planner="S. Padmaja, B.Plan", licenceNo="LTP/208", papers=w.paper)
    await w.pay(no, "UPI")
    yield 4
    await w.act(no, "RECOMMEND", **await w.offered(no, "RECOMMEND"))


async def layout_new(w: Office) -> Story:
    yield 6
    no = await w.open("LAYOUT", "B", name="Sujatha Nagar", plot=rect(22, 1500, 900, 130, 90), how="DRAW", frontM=8, depthM=14, roadM=9, planner="K. Raju, B.Arch", licenceNo="LTP/061", papers=w.paper)
    await w.pay(no)


# ------------------------------------------------------------------------------------------------
# Land use, plots and old layouts
# ------------------------------------------------------------------------------------------------

async def land_use_done(w: Office) -> Story:
    yield 150
    no = await w.open("LAND_USE", "C", plot=rect(35, 260, 420, 55, 45), newUse="COMMERCIAL", why="The road was widened and shops stand on both sides.", papers=w.paper)
    await w.pay(no)
    yield 143
    await w.act(no, "PUBLISH", **await w.offered(no, "PUBLISH"))
    yield 130
    said = await w.objects(no, "P. Narsaiah", "9000000713", "Vans will stand in the lane where our children play.")
    yield 121
    await w.answers(said, True, "Loading must be inside the plot. It is a condition of the order.")
    yield 110
    await w.act(no, "COUNCIL", advice="It fits the road and the shops beside it. Loading inside the plot answers the one objection.")
    yield 92
    await w.act(no, "RESOLVE", COMMISSIONER, decision="YES", resolutionNo="CR 41/2026", resolutionOn=today().isoformat())
    yield 58
    await w.act(no, "STATE", decision="YES", orderNo="Lr. 2214/P/2026", orderOn=today().isoformat())
    yield 52
    await w.pay(no, "DD")
    yield 47
    await w.act(no, "SIGN", COMMISSIONER)


async def land_use_notice(w: Office) -> Story:
    """The citizen's own, with its public notice running and two people against it."""
    yield 19
    no = await w.open("LAND_USE", number="Sy. No. 91/1", newUse="MIXED", why="Shops on the ground floor and homes above, as on the plots beside it.", papers=w.paper)
    await w.pay(no, "ONLINE")
    yield 12
    await w.act(no, "PUBLISH", **await w.offered(no, "PUBLISH"))
    yield 8
    said = await w.objects(no, "R. Sujatha", "9000000811", "Lorries will stand in our lane all day. Please keep it for homes.")
    yield 5
    await w.objects(no, "Ward 56 residents’ association", "9000000821", "We agree if there is parking inside the plot for the shops.")
    yield 2
    await w.answers(said, False, "The shops are small and loading is kept inside the plot by a condition.")


async def land_use_council(w: Office) -> Story:
    yield 64
    no = await w.open("LAND_USE", "D", plot=rect(48, 640, -160, 70, 50), newUse="PUBLIC", why="A school for the ward, on land given by the family.", papers=w.paper)
    await w.pay(no, "UPI")
    yield 57
    await w.act(no, "PUBLISH", **await w.offered(no, "PUBLISH"))
    yield 21
    await w.act(no, "COUNCIL", advice="The ward has no high school within one kilometre. The road is wide enough.")


async def split_done(w: Office) -> Story:
    yield 74
    no = await w.open("PLOTS", what="EQUAL", number="GWMC-P-00000023", parts=2, papers=w.paper)
    await w.pay(no, "ONLINE")
    yield 66
    await w.act(no, "APPROVE", **await w.offered(no, "APPROVE"))
    yield 63
    await w.pay(no, "ONLINE")


async def join_new(w: Office) -> Story:
    yield 5
    no = await w.open("PLOTS", "H", what="JOIN", numbers="Sy. No. 214/A, Sy. No. 214/B", papers=w.paper)
    await w.pay(no)


async def old_plot(w: Office, start: int, who: str, ward: int, x: float, y: float, size: float, deed: str, deed_on: str, value: str, upto: str) -> Story:
    yield start
    no = await w.open("LRS", who, plot=rect(ward, x, y, 12, size / 12), areaSqm=size, plotNo=deed[-2:], deedNo=deed, deedOn=deed_on, value=value, papers=w.paper)
    if upto == "NEW":
        return
    await w.pay(no, "ONLINE" if who == "A" else "UPI")
    if upto == "PAID":
        return
    yield start - 11
    await w.act(no, "APPROVE", **await w.offered(no, "APPROVE"))
    if upto == "CHARGES":
        return
    yield start - 17
    await w.pay(no, "CASH")


async def old_plot_list(w: Office) -> Story:
    yield 10
    from app.api.v1.tpl.lrs import ListIn, take_list
    line = {"number": "Sy. No. 312", "areaSqm": 180, "deedNo": "5521", "deedOn": "2016-02-10", "value": 5200, "person": "J. Swapna", "mobile": "9000000822", "fromNo": "SR/WGL/2231", "plotNo": "41"}
    await take_list(ListIn(source="REGISTRAR", rows=[line, {**line, "fromNo": "SR/WGL/2232", "deedNo": "5522", "plotNo": "42", "areaSqm": 210, "person": "V. Ramesh", "mobile": "9000000823"},
                                                     {**line, "fromNo": "SR/WGL/2240", "deedNo": "5530", "plotNo": "7", "number": "Sy. No. 88", "person": "S. Komuraiah", "mobile": "9000000824"}]), w.people[PLANNER], w.db)


async def certificate(w: Office, start: int, who: str, number: str, done: bool) -> Story:
    from app.api.v1.tpl.certificates import PURPOSES
    yield start
    no = await w.open("CERTIFICATE", who, number=number, purpose=PURPOSES[start % len(PURPOSES)]["value"])
    await w.pay(no, "ONLINE" if who == "A" else "CASH")
    if done:
        yield start - 3
        await w.act(no, "ISSUE")


# ------------------------------------------------------------------------------------------------
# Hoardings, banners, towers and streets
# ------------------------------------------------------------------------------------------------

# (name, kind, zone, longitude, latitude, largest size, offered)
SITES = [("Hunter Road, near the zoo park gate", "HOARDING", "A", 79.57240, 17.98560, 40, True), ("Hunter Road, bus depot corner", "DIGITAL", "A", 79.58050, 17.97880, 24, True), ("National Highway 163, Naimnagar", "HOARDING", "A", 79.56760, 18.00790, 40, True),
         ("National Highway 163, Mulugu cross road", "HOARDING", "A", 79.58640, 17.99860, 40, True), ("MG Road, head post office", "SIGN", "A", 79.59760, 17.98980, 12, True), ("Narsampet Road, market yard", "HOARDING", "A", 79.60610, 17.98170, 30, True),
         ("Desaipet Road, college gate", "ARCH", "B", 79.60650, 17.99470, 20, True), ("Jayaprakash Narayan Road, park wall", "HOARDING", "B", 79.59960, 17.98040, 18, True), ("Desaipet Road, north end", "HOARDING", "B", 79.61300, 18.00690, 30, False)]


async def sites(w: Office) -> Story:
    yield 210
    from app.api.v1.tpl.adverts import add_site
    from app.schemas.tpl import SiteIn
    for name, kind, zone, lng, lat, size, offered in SITES:
        await add_site(SiteIn(name=name, kind=kind, zone=zone, longitude=lng, latitude=lat, max_sqm=size, is_open=offered, note=None if offered else "Kept back until the road is widened"), w.people[PLANNER], w.db)


async def hoarding(w: Office, start: int, who: str, site: int, wide: float, high: float, firm: str, upto: str = "LIVE", ends_in: int = 0) -> Story:
    yield start
    from app.db.tpl_land_models import TplSite
    no = await w.db.scalar(select(TplSite.site_no).where(TplSite.tenant_id == TENANT, TplSite.name == SITES[site][0]))
    year = (today() + datetime.timedelta(days=400)).isoformat()
    case = await w.open("HOARDING", who, where="SITE", siteNo=no, widthM=wide, heightM=high, faces="1", firm=firm, safeUntil=year, insuredUntil=year, safety=w.paper, insurance=w.paper)
    if upto == "NEW":
        return
    yield start - 4
    await w.act(case, "APPROVE", zone=SITES[site][2])
    if upto == "CHARGES":
        return
    yield start - 6
    await w.pay(case, "ONLINE" if who == "A" else "UPI")
    if ends_in:  # one near its last day, or past it: a whole year back would be before the books of the sample city begin
        yield 0
        row = await w.db.scalar(select(TplCase).where(TplCase.tenant_id == TENANT, TplCase.case_no == case))
        row.valid_until = today() + datetime.timedelta(days=ends_in)
        await w.db.commit()


async def banner(w: Office) -> Story:
    yield 1
    b = (await w.db.execute(select(UchBooking).where(UchBooking.tenant_id == TENANT, UchBooking.state == "BOOKED", UchBooking.username == CITIZEN, UchBooking.starts_at > datetime.datetime.combine(today(), datetime.time())).order_by(UchBooking.starts_at))).scalars().first()
    if b is not None:
        await w.open("BANNER", bookingNo=b.booking_no, count=4, widthM=2, heightM=1, says=f"Welcome to {b.title}", places="On the ground’s own fence and gate")


async def tower_on_a_roof(w: Office) -> Story:
    yield 81
    homes = (await w.db.execute(select(PtxProperty).where(PtxProperty.tenant_id == TENANT, PtxProperty.status == "ACTIVE", PtxProperty.property_type != "VACANT_LAND", PtxProperty.latitude.is_not(None)).order_by(PtxProperty.upin))).scalars().all()
    home = homes[len(homes) // 2]
    no = await w.open("TOWER", "G", what="ROOF", number=home.upin, heightM=12, areaSqm=20, floorNo=2, firm="Deccan Telecom", licenceNo="IP-1/221", structure=w.paper, consent=w.paper)
    await w.pay(no, "UPI")
    yield 72
    await w.act(no, "APPROVE")


async def tower_others(w: Office) -> Story:
    yield 24
    cable = await w.open("TOWER", "H", what="CABLE", line={"type": "LineString", "coordinates": [off(22, -210, 90), off(22, -60, 60), off(22, 40, 70)]}, surface="BT", firm="Kakatiya Fibre", licenceNo="ISP-B/118")
    await w.pay(cable, "UPI")
    yield 15
    await w.act(cable, "APPROVE", conditions="Work at night only, and mend the road within seven days.")
    yield 7
    no = await w.open("TOWER", "G", what="GROUND", plot=spot(56, 430, 330), heightM=30, areaSqm=80, firm="Deccan Telecom", licenceNo="IP-1/221", structure=w.paper)
    await w.pay(no, "UPI")


async def streets(w: Office) -> Story:
    from app.api.v1.tpl.streets import decide, number_doors, place_on, propose
    from app.schemas.tpl import StreetDecideIn, StreetIn
    yield 88
    roads = {name: (key, line) for name, key, line in (await w.db.execute(select(TplPlanFeature.name, TplPlanFeature.feature_key, TplPlanFeature.geometry).where(TplPlanFeature.tenant_id == TENANT, TplPlanFeature.layer == "ROAD", TplPlanFeature.valid_to.is_(None)))).all()}
    homes = (await w.db.execute(select(PtxProperty.longitude, PtxProperty.latitude).where(PtxProperty.tenant_id == TENANT, PtxProperty.status == "ACTIVE", PtxProperty.latitude.is_not(None)))).all()

    def doors(line: Dict[str, Any]) -> int:
        return sum(1 for p in homes if place_on(line, *p)[1] <= 40)
    # a lane through the most homes, drawn where the plan has no road of its own
    lanes = [{"type": "LineString", "coordinates": [off(ward, -260, y), off(ward, 260, y + slope)]} for ward in (14, 22, 35, 48, 56) for y in range(-240, 241, 40) for slope in (-60, 0, 60)]
    lane = max(lanes, key=doors)
    named = (await propose(StreetIn(name="Kaloji Narayana Rao Street", name_te="కాళోజీ నారాయణరావు వీధి", old_name="Second Cross Lane", reason="Named after the poet of Warangal, at the ward’s request.", geometry=lane), w.people[PLANNER], w.db))["streetNo"]
    yield 60
    await decide(named, StreetDecideIn(approve=True, resolution_no="CR 44/2026", resolution_on=today()), w.people[COMMISSIONER], w.db)
    yield 55
    if doors(lane):
        await number_doors(named, w.people[PLANNER], w.db)
    yield 40
    key, line = roads["Jayaprakash Narayan Road"]
    no = (await propose(StreetIn(name="New Market Road", reason="The traders asked for a shorter name.", geometry=line, road_key=key), w.people[PLANNER], w.db))["streetNo"]
    yield 26
    await decide(no, StreetDecideIn(approve=False, resolution_no="CR 57/2026", resolution_on=today(), note="The present name honours a national leader and stays."), w.people[COMMISSIONER], w.db)
    yield 9
    key, line = roads["Desaipet Road"]
    await propose(StreetIn(name="Rani Rudrama Devi Road", name_te="రాణి రుద్రమదేవి రోడ్డు", reason="Asked for by three ward committees for the Kakatiya festival.", geometry=line, road_key=key), w.people[PLANNER], w.db)


def stories(w: Office) -> List[Story]:
    return [
        sites(w), layout_finished(w), layout_in_works(w), layout_from_state(w), layout_for_the_chief(w), layout_new(w), land_use_done(w), land_use_notice(w), land_use_council(w), split_done(w), join_new(w), old_plot_list(w),
        old_plot(w, 80, "B", 22, 700, -420, 200, "4410", "2015-06-01", "4000", "DONE"), old_plot(w, 61, "F", 48, 300, 300, 144, "2917", "2018-03-14", "6500", "DONE"), old_plot(w, 25, "A", 35, -200, -420, 240, "6120", "2017-11-20", "7200", "CHARGES"),
        old_plot(w, 13, "D", 56, 640, 500, 180, "3308", "2014-09-05", "3600", "PAID"), old_plot(w, 2, "H", 22, 730, -460, 168, "7745", "2019-01-22", "4800", "NEW"),
        certificate(w, 95, "A", "Sy. No. 312", True), certificate(w, 48, "F", "Sy. No. 127", True), certificate(w, 20, "C", "Sy. No. 214/A", True), certificate(w, 7, "D", "GWMC-P-00000034", True), certificate(w, 1, "A", "GWMC-P-00000034", False),
        hoarding(w, 190, "C", 0, 6, 4, "Orugallu Ads", ends_in=14), hoarding(w, 120, "G", 1, 4, 3, "City Screens"), hoarding(w, 140, "C", 3, 8, 4, "Orugallu Ads"), hoarding(w, 185, "E", 5, 6, 3, "Mahender Publicity", ends_in=-6),
        hoarding(w, 9, "A", 7, 4, 3, "Venkateshwara Stores", "CHARGES"), hoarding(w, 3, "H", 2, 6, 4, "Anuradha Silks", "NEW"),
        banner(w), tower_on_a_roof(w), tower_others(w), streets(w),
    ]


async def seed_work(db: AsyncSession, people: Dict[str, Any]) -> None:
    from app.api.v1.tpl.common import system_context
    from app.api.v1.tpl.jobs import daily
    w = Office(db, people)
    await w.ready()
    told = stories(w)
    waits: List[Any] = []

    async def on(i: int) -> None:
        """Takes a story to its next day. One that cannot go on stops there; the others are not touched."""
        try:
            heapq.heappush(waits, (-await anext(told[i]), i))
        except StopAsyncIteration:
            pass
        except Exception as exc:
            await db.rollback()
            logger.warning("Town planning sample %s stopped: %s", told[i].ag_code.co_name, getattr(exc, "detail", None) or exc)
    for i in range(len(told)):
        await on(i)
    while waits:
        ago, i = heapq.heappop(waits)
        with days_ago(-ago):
            await on(i)
    await w.close_days()
    await daily(db, system_context(TENANT))
    late = (await db.execute(select(TplCase).where(TplCase.tenant_id == TENANT, TplCase.kind == "HOARDING", TplCase.state == "EXPIRED"))).scalars().all()
    logger.info("Town planning: %s sample applications, %s hoardings past their date.", len(told), len(late))
