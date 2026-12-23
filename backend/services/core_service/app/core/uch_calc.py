"""
User Charges arithmetic (Module 6): pure functions over Decimals and dates, with no database. Money is rounded to the paisa, half up; parking
and permits to the rupee, as they are paid in cash on the spot.
"""
import calendar
import datetime
import hashlib
import hmac
import math
import os
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ZERO = Decimal("0.00")
# a sum above this is owed: a database that adds in floating point can leave a trace of nothing behind on a paid account
HALF_PAISA = Decimal("0.005")
_SECRET = os.getenv("UCH_DOC_SECRET", os.getenv("PTX_DOC_SECRET", "local-development-only"))
BASES = ("FLAT", "SLAB", "AREA", "BED", "ROOM", "KG")
MEASURES = {"AREA": "area_sqft", "BED": "beds", "ROOM": "rooms", "KG": "kg_per_day"}
UNIT_TEXT = {"AREA": "sq ft", "BED": "beds", "ROOM": "rooms", "KG": "kg a day"}
CYCLES = {"DAILY": 0, "MONTHLY": 1, "QUARTERLY": 3, "YEARLY": 12}
PAY_BUCKETS = ("ARREAR", "PENALTY", "FEE", "CURRENT")
VEHICLE_NO = re.compile(r"^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[0-9]{2}BH[0-9]{4}[A-Z]{1,2})$")


def money(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rupee(value: Any) -> Decimal:
    return money(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def inr(value: Any) -> str:
    """An amount as people read it here: ₹1,34,909.40, with no paise when there are none."""
    amount = money(value or 0)
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return ("-" if amount < 0 else "") + "₹" + (f"{groups},{tail}" if head else tail) + ("" if paise == "00" else f".{paise}")


def number_text(value: Any) -> str:
    """12.50 -> '12.5', 24.00 -> '24'."""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def document_code(doc_type: str, number: str, amount: Any) -> str:
    """Short code printed with a bill, receipt or permit so anyone can check it is genuine."""
    msg = f"UCH|{doc_type}|{number}|{money(amount)}".encode("utf-8")
    return hmac.new(_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:12].upper()


def vehicle_number(text: str) -> str:
    """'ts 03 ab-1234' -> 'TS03AB1234'; empty when it is not the shape of an Indian registration number."""
    clean = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    return clean if VEHICLE_NO.match(clean) else ""


# ------------------------------------------------------------------------------------------------
# Months and periods
# ------------------------------------------------------------------------------------------------

def month_start(day: datetime.date) -> datetime.date:
    return day.replace(day=1)


def add_months(first: datetime.date, months: int) -> datetime.date:
    y, m = divmod(first.year * 12 + first.month - 1 + months, 12)
    return datetime.date(y, m + 1, 1)


def month_end(day: datetime.date) -> datetime.date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def period_of(cycle: str, day: datetime.date) -> Tuple[datetime.date, datetime.date]:
    """The billing period a day is in. Quarters and years follow the financial year, from April."""
    size = CYCLES[cycle] or 1
    first = month_start(day)
    if size > 1:
        since_april = (day.month - 4) % 12
        first = add_months(first, -(since_april % size))
    return first, add_months(first, size) - datetime.timedelta(days=1)


def period_text(first: datetime.date, last: datetime.date) -> str:
    if (first.year, first.month) == (last.year, last.month):
        return f"{first:%B %Y}"
    return f"{first:%b %Y} to {last:%b %Y}"


def months_between(first: datetime.date, last: datetime.date) -> List[datetime.date]:
    out, m = [], month_start(first)
    while m <= last:
        out.append(m)
        m = add_months(m, 1)
    return out


# ------------------------------------------------------------------------------------------------
# The charge for a month (UCH-FR-003, 004)
# ------------------------------------------------------------------------------------------------

def check_slabs(slabs: Sequence[Dict]) -> str:
    """What is wrong with a list of size steps, or an empty string."""
    if len(slabs) < 2:
        return "Give at least two size steps."
    last = Decimal("0")
    for i, s in enumerate(slabs):
        end = i == len(slabs) - 1
        if end != (s.get("upTo") is None):
            return "Only the last step has no upper size."
        if not end:
            if Decimal(str(s["upTo"])) <= last:
                return "Each step must go further than the one before."
            last = Decimal(str(s["upTo"]))
        if money(s["amount"]) < 0:
            return "An amount cannot be less than zero."
    return ""


def month_charge(rate: Dict[str, Any], size: Dict[str, Any]) -> Tuple[Optional[Decimal], str]:
    """
    (charge for one month, the working in words). None when the size the rate counts is not known, with what is missing.
    rate: basis, amount, slab_by, slabs, minimum. size: AREA, BED, ROOM and KG to numbers.
    """
    basis = rate["basis"]
    if basis == "FLAT":
        return money(rate["amount"]), f"{inr(rate['amount'])} a month"
    by = rate["slab_by"] if basis == "SLAB" else basis
    have = size.get(by)
    if have is None or Decimal(str(have)) <= 0:
        return None, {"AREA": "its area", "BED": "how many beds it has", "ROOM": "how many rooms it has", "KG": "how much waste it makes a day"}[by]
    have = Decimal(str(have))
    if basis == "SLAB":
        low = Decimal("0")
        for s in rate["slabs"]:
            if s["upTo"] is None or have <= Decimal(str(s["upTo"])):
                step = f"over {number_text(low)}" if s["upTo"] is None else f"up to {number_text(s['upTo'])}"
                return money(s["amount"]), f"{number_text(have)} {UNIT_TEXT[by]} ({step}): {inr(s['amount'])} a month"
            low = Decimal(str(s["upTo"]))
        raise ValueError("the last step must have no upper size")
    if basis == "AREA":
        charge, words = have / 100 * Decimal(str(rate["amount"])), f"{number_text(have)} sq ft at {inr(rate['amount'])} per 100 sq ft"
    else:
        charge, words = have * Decimal(str(rate["amount"])), f"{number_text(have)} {UNIT_TEXT[by]} at {inr(rate['amount'])}"
    charge = money(charge)
    least = money(rate.get("minimum") or 0)
    return (least, f"{words}, but no less than {inr(least)}") if charge < least else (charge, f"{words} a month")


def missed_rebate(charge: Decimal, days_in_month: int, missed: int, rule: Dict[str, Any]) -> Decimal:
    """The month's charge for each missed day, once more than `freeDays` were missed; the first ones count too then."""
    if not rule.get("enabled") or missed <= int(rule.get("freeDays") or 0):
        return ZERO
    return money(charge * min(missed, days_in_month) / days_in_month)


def gst_on(treatment: Dict[str, Any], amount: Any) -> Tuple[Decimal, Decimal]:
    """(charge without tax, tax). `included`: the price people see already has the tax in it."""
    amount, percent = money(amount), Decimal(str(treatment.get("percent") or 0))
    if percent <= 0 or amount <= 0:
        return amount, ZERO
    if treatment.get("included"):
        tax = money(amount * percent / (100 + percent))
        return amount - tax, tax
    return amount, money(amount * percent / 100)


def split_payment(amount: Decimal, owed: Dict[str, Decimal]) -> Dict[str, Decimal]:
    """Oldest first; what is left over is kept as an advance."""
    left, out = money(amount), {}
    for bucket in PAY_BUCKETS:
        take = min(max(money(owed.get(bucket, 0)), ZERO), left)
        if take > 0:
            out[bucket] = take
            left -= take
    if left > 0:
        out["ADVANCE"] = left
    return out


def split_in_order(amount: Decimal, parts: Iterable[Tuple[str, Decimal]]) -> List[Tuple[str, Decimal]]:
    left, out = money(amount), []
    for key, owed in parts:
        take = min(max(money(owed), ZERO), left)
        if take > 0:
            out.append((key, take))
            left -= take
    return out


# ------------------------------------------------------------------------------------------------
# Parking (UCH-FR-018)
# ------------------------------------------------------------------------------------------------

def _minutes(clock: str) -> int:
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


def in_band(moment: datetime.datetime, band: Dict[str, Any]) -> bool:
    """Is a moment within a peak band? {"days": [1..7], "from": "17:00", "to": "21:00", "times": 1.5}"""
    if band.get("days") and moment.isoweekday() not in band["days"]:
        return False
    now = moment.hour * 60 + moment.minute
    return _minutes(band["from"]) <= now < _minutes(band["to"])


def parking_charge(rate: Dict[str, Any], came: datetime.datetime, left: datetime.datetime, *, on_road: bool, rules: Dict[str, Any]) -> Tuple[Decimal, str]:
    """
    (what a stay costs, the working). Hours are counted up, after the grace minutes; each hour costs more in a peak band, all of it more on
    the road, and no 24 hours cost more than the day price.
    """
    multiple = Decimal(str(rules.get("roadTimes") or 1)) if on_road else Decimal("1")
    minutes = max((left - came).total_seconds() / 60, 0)
    grace = float(rules.get("graceMinutes") or 0)
    hours = max(math.ceil(max(minutes - grace, 0) / 60), 1)
    total, peak_hours = Decimal("0"), 0
    for start in range(0, hours, 24):
        day = Decimal("0")
        for h in range(start, min(start + 24, hours)):
            price = Decimal(str(rate["first_hour"] if h == 0 else rate["next_hour"]))
            times = max((Decimal(str(b.get("times") or 1)) for b in rules.get("peaks") or [] if in_band(came + datetime.timedelta(hours=h), b)), default=Decimal("1"))
            peak_hours += times > 1
            day += price * times
        total += min(day, Decimal(str(rate["day"])))
    words = f"{hours} {'hour' if hours == 1 else 'hours'}"
    if peak_hours:
        words += f", {peak_hours} at the busy-time price"
    if multiple != 1:
        words += f", {number_text(multiple)} times on the road"
    return rupee(total * multiple), words


# ------------------------------------------------------------------------------------------------
# Bookings and road permits (UCH-FR-017, 019)
# ------------------------------------------------------------------------------------------------

def space_charge(rate: Dict[str, Any], hours: Any, share_percent: int) -> Tuple[Decimal, str]:
    """By the hour, or by the day where that is cheaper, for the part of the space asked for."""
    hours = Decimal(str(hours))
    hour, day = Decimal(str(rate.get("hour") or 0)), Decimal(str(rate.get("day") or 0))
    days = max(int(math.ceil(hours / 24)), 1)
    by_hour, by_day = hour * hours, day * days
    if day and (not hour or by_day < by_hour):
        amount, words = by_day, f"{days} {'day' if days == 1 else 'days'} at {inr(day)}"
    else:
        amount, words = by_hour, f"{number_text(hours)} hours at {inr(hour)}"
    if share_percent < 100:
        amount, words = amount * share_percent / 100, f"{words}, for {share_percent}% of the space"
    return rupee(amount), words


def event_fee(rule: Dict[str, Any], *, days: int, length_m: int, size_sqm: int, crowd: int) -> Dict[str, Any]:
    """The fee, concession and deposit of a permit from its kind's rule."""
    parts = [("", rule.get("base"), 1), (f"{days} {'day' if days == 1 else 'days'}", rule.get("perDay"), days),
             (f"{length_m} m of road", rule.get("per100m"), Decimal(length_m) / 100), (f"{size_sqm} sq m", rule.get("per100sqm"), Decimal(size_sqm) / 100),
             (f"{crowd} people", rule.get("per100people"), Decimal(crowd) / 100)]
    fee, words = Decimal("0"), []
    for label, price, count in parts:
        if not price or not count:
            continue
        fee += Decimal(str(price)) * count
        words.append(f"{inr(price)} to start with" if not label else label)
    fee = rupee(fee)
    concession = rupee(fee * Decimal(str(rule.get("concessionPercent") or 0)) / 100)
    text = " + ".join(words) or "No fee"
    if concession:
        text += f", less {number_text(rule['concessionPercent'])}% the council allows"
    return {"fee": fee, "concession": concession, "deposit": money(rule.get("deposit") or 0), "working": text}


def overlaps(a_from, a_to, b_from, b_to) -> bool:
    return a_from < b_to and b_from < a_to
