"""
What a bill holds beyond the slab charge (SRS WTR-FR-003, 005, 008, 011, 013 and 014): the sewer charge, meter rent, the concession for poor
households, who gets the free quantity, what to bill when a meter has not been read for long, and how a building's bill is shared.

billing.py raises the bills; everything here only works out numbers from the city's settings and the connection's own records.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import cycle_for_date, cycle_period, money, qty
from app.db.water_models import WaterBill, WaterConnection, WaterMeter, utcnow
from app.db.water_service_models import (
    WaterBillLine, WaterBulkAccount, WaterConcession, WaterMeterInfo, WaterPendingChange, WaterRelated, WaterSewerService, WaterUnitReading,
)
from .common import WaterContext, balances, emit_event, get_setting, timeline, today
from .connections import record_change

ZERO = Decimal("0")


async def next_period_start(db: AsyncSession, tenant_id: str) -> datetime.date:
    """The first day of the next billing period: changes to how somebody is billed start there (SRS WTR-FR-008 and 009)."""
    months = int(await get_setting(db, tenant_id, "billing.cycleMonths"))
    return cycle_period(cycle_for_date(today(), months), months)[1] + datetime.timedelta(days=1)


def _rate(table: Optional[Dict], category: str) -> Decimal:
    return Decimal(str((table or {}).get(category, 0) or 0))


# ------------------------------------------------------------------------------------------------
# Changes that wait for a billing period
# ------------------------------------------------------------------------------------------------

def _typed(field: str, value: Optional[str]) -> Any:
    return value == "True" if field == "is_metered" else value


async def change_from_next_period(db: AsyncSession, ctx: WaterContext, conn: WaterConnection, field: str, new_value: Any, reference_no: str, reason: str) -> WaterPendingChange:
    for earlier in (await db.execute(select(WaterPendingChange).where(WaterPendingChange.connection_id == conn.id, WaterPendingChange.field == field,
                                                                      WaterPendingChange.state == "WAITING"))).scalars().all():
        earlier.state = "CANCELLED"
    change = WaterPendingChange(tenant_id=conn.tenant_id, connection_id=conn.id, field=field, old_value=str(getattr(conn, field)), new_value=str(new_value),
                                effective_from=await next_period_start(db, conn.tenant_id), reference_no=reference_no, reason=reason, created_by=ctx.username)
    db.add(change)
    await db.flush()
    timeline(db, ctx, "connection", conn.id, "CHANGE_PLANNED", f"{field} becomes {new_value} from {change.effective_from:%d-%m-%Y}")
    return change


async def apply_due_changes(db: AsyncSession, ctx: WaterContext, on: Optional[datetime.date] = None) -> int:
    """Puts approved changes into effect once their billing period has begun. Does not commit."""
    rows = (await db.execute(select(WaterPendingChange, WaterConnection).join(WaterConnection, WaterConnection.id == WaterPendingChange.connection_id).where(
        WaterPendingChange.tenant_id == ctx.tenant_id, WaterPendingChange.state == "WAITING", WaterPendingChange.effective_from <= (on or today()))
        .order_by(WaterPendingChange.effective_from))).all()
    for change, conn in rows:
        change.state, change.applied_at = "APPLIED", utcnow()
        if conn.status == "CLOSED":
            change.state = "CANCELLED"
            continue
        record_change(db, ctx, conn, change.field, _typed(change.field, change.new_value), f"{change.reference_no}: {change.reason or 'approved change'}")
        emit_event(db, ctx.tenant_id, "connection.changed", conn.id, {"consumerNo": conn.consumer_no, "fields": [change.field]})
    await db.flush()
    return len(rows)


async def terms_on(db: AsyncSession, conn: WaterConnection, period_from: datetime.date) -> Tuple[str, bool]:
    """(category, metered) of a connection for a billing period: a change that starts later does not touch an earlier bill."""
    values = {"category_code": conn.category_code, "is_metered": conn.is_metered}
    rows = (await db.execute(select(WaterPendingChange).where(WaterPendingChange.connection_id == conn.id, WaterPendingChange.state.in_(["WAITING", "APPLIED"]))
                             .order_by(WaterPendingChange.effective_from.desc()))).scalars().all()
    for c in rows:
        if c.state == "APPLIED" and c.effective_from > period_from:
            values[c.field] = _typed(c.field, c.old_value)
    for field in values:
        waiting = [c for c in rows if c.field == field and c.state == "WAITING" and c.effective_from <= period_from]
        if waiting:
            values[field] = _typed(field, waiting[0].new_value)
    return values["category_code"], values["is_metered"]


async def waiting_changes(db: AsyncSession, conn: WaterConnection) -> List[Dict]:
    rows = (await db.execute(select(WaterPendingChange).where(WaterPendingChange.connection_id == conn.id, WaterPendingChange.state == "WAITING"))).scalars().all()
    return [{"field": c.field, "from": _typed(c.field, c.old_value), "to": _typed(c.field, c.new_value), "effectiveFrom": c.effective_from, "referenceNo": c.reference_no} for c in rows]


# ------------------------------------------------------------------------------------------------
# No reading for long (WTR-FR-013), free quantity (WTR-FR-014)
# ------------------------------------------------------------------------------------------------

async def without_reading(db: AsyncSession, conn: WaterConnection, cycle: str, category: str, months: int) -> Optional[Tuple[str, Decimal]]:
    """(basis, kL) once the average has been used for as many periods in a row as the city allows; None while the average still applies."""
    rule = await get_setting(db, conn.tenant_id, "billing.averageLimit")
    limit = int(rule.get("cycles") or 0)
    if limit <= 0:
        return None
    last = (await db.execute(select(WaterBill.basis).where(WaterBill.connection_id == conn.id, WaterBill.cycle < cycle).order_by(WaterBill.cycle.desc()).limit(limit))).scalars().all()
    if len(last) < limit or any(b not in ("AVERAGE", "ASSESSED", "MINIMUM") for b in last):
        return None
    if rule.get("then") == "MINIMUM":
        return "MINIMUM", ZERO
    return "ASSESSED", qty(_rate(rule.get("assessedKlPerMonth"), category) * months)


async def free_quantity(db: AsyncSession, conn: WaterConnection, tariff_free: Decimal, metered: bool) -> Tuple[Decimal, Optional[str]]:
    """The free kL this connection gets, and why not when it gets none."""
    free = Decimal(str(tariff_free or 0))
    if free <= 0:
        return ZERO, None
    rule = await get_setting(db, conn.tenant_id, "freeWater")
    if rule.get("meteredOnly") and not metered:
        return ZERO, "NEEDS_METER"
    if rule.get("propertyLinked") and not conn.upin:
        return ZERO, "NEEDS_PROPERTY"
    if rule.get("oneConnection") and conn.upin:
        first = await db.scalar(select(func.min(WaterConnection.consumer_no)).where(
            WaterConnection.tenant_id == conn.tenant_id, WaterConnection.upin == conn.upin, WaterConnection.category_code == conn.category_code, WaterConnection.status == "ACTIVE"))
        if first and first != conn.consumer_no:
            return ZERO, "ANOTHER_CONNECTION"
    if rule.get("maxArrears") is not None and (await balances(db, conn.tenant_id, connection_id=conn.id))["ARREAR"] > Decimal(str(rule["maxArrears"])):
        return ZERO, "ARREARS"
    return free, None


async def concession_on(db: AsyncSession, conn: WaterConnection, category: str, day: datetime.date) -> Optional[Dict]:
    rule = await get_setting(db, conn.tenant_id, "concession.BPL", day)
    if category not in (rule.get("categories") or []):
        return None
    c = await active_concession(db, conn.id, day)
    return rule if c is not None else None


async def active_concession(db: AsyncSession, connection_id: str, day: datetime.date) -> Optional[WaterConcession]:
    return await db.scalar(select(WaterConcession).where(WaterConcession.connection_id == connection_id, WaterConcession.from_date <= day,
                                                         or_(WaterConcession.to_date.is_(None), WaterConcession.to_date >= day)).limit(1))


# ------------------------------------------------------------------------------------------------
# The extra lines
# ------------------------------------------------------------------------------------------------

LINE_NAME = {"SEWER_CHARGE": ("Sewer charge", "మురుగు ఛార్జీ"), "METER_RENT": ("Meter rent", "మీటరు అద్దె"),
             "CONCESSION": ("Concession (below poverty line)", "రాయితీ (దారిద్య్ర రేఖకు దిగువన)")}


async def sewer_of(db: AsyncSession, connection_id: str) -> Optional[WaterSewerService]:
    return await db.get(WaterSewerService, connection_id)


async def extra_lines(db: AsyncSession, conn: WaterConnection, *, category: str, metered: bool, period_from: datetime.date, water_charge: Decimal,
                      months: int, sewer: Optional[WaterSewerService]) -> List[Dict]:
    """The lines beside water, fixed charge and cess, in the order they are printed."""
    lines: List[Dict] = []

    def add(component: str, amount: Decimal, note_en: str = "", note_te: str = "") -> None:
        amount = money(amount)
        if amount != 0:
            en, te = LINE_NAME[component]
            lines.append({"component": component, "labelEn": en + note_en, "labelTe": te + note_te, "amount": amount})

    discount = ZERO
    if water_charge > 0:
        bpl = await concession_on(db, conn, category, period_from)
        if bpl:
            discount = money(water_charge * Decimal(str(bpl.get("percentOfWater") or 0)) / 100)
    if sewer is not None and sewer.charge_from <= period_from:
        rule = await get_setting(db, conn.tenant_id, "sewer", period_from)
        if sewer.state == "CONNECTED" or rule.get("chargeBeforeJoining", True):
            if sewer.kind == "SEWER_ONLY":
                add("SEWER_CHARGE", _rate(rule.get("ownSourcePerMonth"), category) * months, " (own water source)", " (సొంత నీటి వనరు)")
            elif rule.get("basis") == "FLAT":
                add("SEWER_CHARGE", _rate(rule.get("flatPerMonth"), category) * months)
            else:
                pct = _rate(rule.get("percentOfWater"), category)
                add("SEWER_CHARGE", (water_charge - discount) * pct / 100, f" ({pct.normalize():f}% of water)", f" (నీటి ఛార్జీలో {pct.normalize():f}%)")
    if metered:
        rent = (await get_setting(db, conn.tenant_id, "meters", period_from)).get("rentPerMonth") or {}
        if rent:
            row = (await db.execute(select(WaterMeter, WaterMeterInfo.owner).outerjoin(WaterMeterInfo, WaterMeterInfo.meter_id == WaterMeter.id).where(
                WaterMeter.connection_id == conn.id, WaterMeter.status.in_(["ACTIVE", "FAULTY"])).limit(1))).first()
            if row and row[1] != "PRIVATE":
                add("METER_RENT", Decimal(str(rent.get(str(row[0].size_mm), 0) or 0)) * months)
    add("CONCESSION", -discount)
    return lines


async def store_lines(db: AsyncSession, bill: WaterBill, lines: Iterable[Dict]) -> None:
    db.add_all([WaterBillLine(tenant_id=bill.tenant_id, bill_id=bill.id, component=x["component"], label_en=x["labelEn"], label_te=x["labelTe"], amount=x["amount"]) for x in lines])


async def lines_of(db: AsyncSession, bill_ids: Iterable[str]) -> Dict[str, List[Dict]]:
    ids, out = list(bill_ids), {}
    order = {"SEWER_CHARGE": 0, "METER_RENT": 1, "CONCESSION": 2}
    for start in range(0, len(ids), 500):
        for x in (await db.execute(select(WaterBillLine).where(WaterBillLine.bill_id.in_(ids[start:start + 500])))).scalars().all():
            out.setdefault(x.bill_id, []).append({"component": x.component, "labelEn": x.label_en, "labelTe": x.label_te, "amount": float(x.amount)})
    for rows in out.values():
        rows.sort(key=lambda x: order.get(x["component"], 9))
    return out


# ------------------------------------------------------------------------------------------------
# A building's bill (WTR-FR-005)
# ------------------------------------------------------------------------------------------------

async def units_of(db: AsyncSession, parent_id: str) -> List[Tuple[WaterRelated, WaterConnection]]:
    return list((await db.execute(select(WaterRelated, WaterConnection).join(WaterConnection, WaterConnection.id == WaterRelated.connection_id).where(
        WaterRelated.parent_id == parent_id, WaterRelated.kind == "UNIT", WaterRelated.is_active.is_(True), WaterConnection.status != "CLOSED")
        .order_by(WaterRelated.label, WaterConnection.consumer_no))).all())


async def unit_weights(db: AsyncSession, account: WaterBulkAccount, units: List[Tuple[WaterRelated, WaterConnection]], cycle: str) -> Tuple[Optional[List[Decimal]], Optional[str]]:
    """What each unit counts for in the split, or why it cannot be split yet."""
    if account.split_by == "EQUAL":
        return [Decimal(1)] * len(units), None
    if account.split_by == "AREA":
        missing = [r.label or c.consumer_no for r, c in units if not r.area_sqft]
        return (None, f"No area for unit {', '.join(missing[:5])}") if missing else ([Decimal(str(r.area_sqft)) for r, _ in units], None)
    read = {x.connection_id: Decimal(str(x.consumption_kl)) for x in (await db.execute(select(WaterUnitReading).where(
        WaterUnitReading.connection_id.in_([c.id for _, c in units]), WaterUnitReading.cycle == cycle))).scalars().all()}
    missing = [r.label or c.consumer_no for r, c in units if c.id not in read]
    if missing:
        return None, f"Sub-meter not read for unit {', '.join(missing[:5])}"
    weights = [read[c.id] for _, c in units]
    return (weights if sum(weights) > 0 else [Decimal(1)] * len(units)), None


def split_money(amount: Decimal, weights: List[Decimal]) -> List[Decimal]:
    """Shares that add up to the amount to the paisa; what rounding leaves goes to the largest shares."""
    total, amount = sum(weights), money(amount)
    exact = [amount * w / total for w in weights]
    shares = [money(int(x * 100) / Decimal(100)) if x >= 0 else -money(int(-x * 100) / Decimal(100)) for x in exact]
    left = int((amount - sum(shares)) * 100)
    order = sorted(range(len(weights)), key=lambda i: (-abs(exact[i] - shares[i]), i))
    step = Decimal("0.01") if left > 0 else Decimal("-0.01")
    for k in range(abs(left)):
        shares[order[k % len(order)]] += step
    return shares
