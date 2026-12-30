"""
Inventory and Stores arithmetic (SRS Module 17), without a database: quantities to three places, money to the paisa, what an issue is worth, when to
order again, which items matter most, the route a purchase takes, and the penalty for a late delivery.
"""
import datetime
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ZERO, NIL = Decimal("0.00"), Decimal("0.000")
DAYS_IN_MONTH = Decimal("30")


def money(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(ZERO, rounding=ROUND_HALF_UP)


def qty(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(NIL, rounding=ROUND_HALF_UP)


def qty_text(value: Any) -> str:
    """12, 2.5: a quantity as people write it."""
    text = f"{qty(value):,.3f}".rstrip("0").rstrip(".")
    return text or "0"


SHORT_UNITS = {"nos", "ltr", "mtr", "sqm", "cum", "rmt", "qtl", "gm", "doz", "each"}


def unit_word(unit: str, quantity: Any) -> str:
    """bags, boxes, m, no.: a unit that is a word takes its plural, a short form stays."""
    word = unit.split()[-1] if unit.split() else ""
    if len(word) < 3 or not word.isalpha() or word.lower() in SHORT_UNITS or word.endswith("s") or 0 < abs(qty(quantity)) <= 1:
        return unit
    return f"{unit}es" if word.endswith(("x", "ch", "sh")) else f"{unit}s"


def amount(value: Any, unit: str) -> str:
    """12 bags, 1 bag, 2.5 m."""
    return f"{qty_text(value)} {unit_word(unit, value)}"


def share(total_value: Any, total_qty: Any, part: Any) -> Decimal:
    """What part of a quantity is worth; the last of it takes whatever is left, so nothing is lost to rounding."""
    total_qty, part = qty(total_qty), qty(part)
    if total_qty <= 0:
        return ZERO
    return money(total_value) if part >= total_qty else money(money(total_value) * part / total_qty)


def fifo(layers: Sequence[Tuple[Any, Any]], part: Any) -> List[Tuple[Decimal, Decimal]]:
    """(quantity, value) taken from each layer, oldest first."""
    left, out = qty(part), []
    for held, value in layers:
        take = min(left, qty(held))
        out.append((take, share(value, held, take) if take else ZERO))
        left -= take
    return out


def with_gst(rate: Any, gst: Any, quantity: Any) -> Decimal:
    """What a line costs with its tax: a city cannot claim the tax back on most of what it uses, so the tax is part of the cost."""
    return money(Decimal(str(rate)) * qty(quantity) * (100 + Decimal(str(gst or 0))) / 100)


# ---- when to order again ------------------------------------------------------------------------------------------------

def daily_use(used: Any, days: int) -> Decimal:
    return Decimal(str(used)) / days if days > 0 and used else Decimal(0)


def levels(per_day: Decimal, lead_days: int, safety_days: int, order_days: int) -> Dict[str, Decimal]:
    """Least: enough for the safety days. Reorder: that and what is used while the order comes. Most: that and one order's worth."""
    up = lambda x: Decimal(x).quantize(Decimal(1), rounding=ROUND_UP)  # noqa: E731
    least = up(per_day * safety_days)
    again = up(per_day * (safety_days + lead_days))
    return {"min": qty(least), "reorder": qty(again), "max": qty(up(per_day * (safety_days + lead_days + order_days)))}


def lasts_days(free: Any, per_day: Decimal) -> Optional[int]:
    """How many days what is free lasts at the present rate; None when it is not being used."""
    return int(max(qty(free), NIL) / per_day) if per_day > 0 else None


def abc(values: Dict[str, Any], a_percent: Any = 70, b_percent: Any = 90) -> Dict[str, str]:
    """A: the few items that take most of the money; B: the next; C: the many that take little. Nothing used is C."""
    total = sum((Decimal(str(v)) for v in values.values()), Decimal(0))
    out, running = {}, Decimal(0)
    for key, value in sorted(values.items(), key=lambda kv: (-Decimal(str(kv[1])), kv[0])):
        before = running * 100 / total if total else Decimal(100)
        running += Decimal(str(value))
        out[key] = "C" if not total or not value else "A" if before < Decimal(str(a_percent)) else "B" if before < Decimal(str(b_percent)) else "C"
    return out


# ---- buying -------------------------------------------------------------------------------------------------------------

def _fits(rule: Dict[str, Any], value: Decimal, on_gem: bool) -> bool:
    over, up_to = rule.get("over"), rule.get("upTo")
    if rule.get("gem") is not None and bool(rule["gem"]) != on_gem:
        return False
    if over is not None and value <= Decimal(str(over)):
        return False
    if rule.get("from") is not None and value < Decimal(str(rule["from"])):
        return False
    if up_to is not None and value > Decimal(str(up_to)):
        return False
    return rule.get("below") is None or value < Decimal(str(rule["below"]))


def route_for(rules: Iterable[Dict[str, Any]], value: Any, on_gem: bool, on_contract: bool = False) -> Optional[Dict[str, Any]]:
    """The first rule of the state's list that fits the value. A rate contract that covers every item comes before them all."""
    rules, value = list(rules), money(value)
    if on_contract:
        found = next((r for r in rules if r.get("contract")), None)
        if found:
            return found
    return next((r for r in rules if not r.get("contract") and not r.get("byHand") and _fits(r, value, on_gem)), None)


def penalty_on(dues: Sequence[Tuple[datetime.date, Any]], before: Any, came_qty: Any, came: datetime.date, unit_value: Any, percent_a_week: Any, most_percent: Any) -> Tuple[Decimal, int]:
    """The penalty on what came, and by how many days the latest of it was late. What came earlier fills the first delivery dates."""
    skip, left, total, late = qty(before), qty(came_qty), ZERO, 0
    for due, wanted in sorted(dues, key=lambda d: d[0]):
        wanted = qty(wanted)
        used = min(skip, wanted)
        skip, take = skip - used, min(left, wanted - used)
        if take <= 0:
            continue
        left -= take
        if came > due:
            total += late_penalty(Decimal(str(unit_value)) * take, due, came, percent_a_week, most_percent)
            late = max(late, (came - due).days)
    return money(total), late


def late_penalty(value: Any, due: datetime.date, came: datetime.date, percent_a_week: Any, most_percent: Any) -> Decimal:
    """Liquidated damages: so much for each week late or part of one, up to a limit."""
    late = (came - due).days
    if late <= 0:
        return ZERO
    weeks = -(-late // 7)
    percent = min(Decimal(str(percent_a_week)) * weeks, Decimal(str(most_percent)))
    return money(money(value) * percent / 100)


# ---- fuel ---------------------------------------------------------------------------------------------------------------

def fuel_use(meter: str, run: Any, litres: Any) -> Optional[Decimal]:
    """Kilometres to the litre; for a machine with an hour meter, litres to the hour."""
    if run is None or Decimal(str(run)) <= 0 or not litres or Decimal(str(litres)) <= 0:
        return None
    run, litres = Decimal(str(run)), Decimal(str(litres))
    return money(run / litres if meter == "KM" else litres / run)


def fuel_more(meter: str, run: Any, litres: Any, normal: Any) -> Optional[Decimal]:
    """How much more fuel than normal was burnt, in percent. A minus is less."""
    if fuel_use(meter, run, litres) is None or Decimal(str(normal)) <= 0:
        return None
    run, normal = Decimal(str(run)), Decimal(str(normal))
    expected = run / normal if meter == "KM" else run * normal
    return ((Decimal(str(litres)) / expected - 1) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def left_over(lots: Sequence[Tuple[int, Any]], a_day: Any) -> List[Decimal]:
    """(days left, quantity) of each lot, the first to expire first -> how much of each will not be used in time."""
    used, out = NIL, []
    for days, quantity in lots:
        can = max(Decimal(str(a_day)) * max(days + 1, 0) - used, NIL)
        take = min(can, qty(quantity))
        used += take
        out.append(qty(qty(quantity) - take))
    return out


def add_months(day: datetime.date, months: int) -> datetime.date:
    """The same day some months later; the last of the month when there is no such day."""
    import calendar
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return datetime.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))
