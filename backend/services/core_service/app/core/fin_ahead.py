"""
Money ahead: the rules behind the Finance home graph (what was held, and what is expected to come in and go out).

It is a plan, not a forecast. Approved and contracted payments are taken as paid on their due date, or a few days from today
when they have none. A cost is "usual" when it was paid in each of the last three complete months; it is expected again each
month at the middle amount, around the usual day. Collections are each module's average month. Nothing here reads the
database: the endpoint in api/v1/fin/ahead.py gathers the figures and these functions shape them.
"""
import datetime
import statistics
from decimal import ROUND_CEILING, Decimal
from typing import Dict, Iterable, List, Optional, Tuple

ZERO = Decimal("0.00")
USUAL_MONTHS = 3          # a cost repeats when it was paid in each of this many complete months
USUAL_SPREAD = Decimal("0.25")  # ... and each month's total was within a quarter of the middle one
INCOME_MONTHS = 6         # collections are averaged over at most this many complete months
MID_MONTH = 15            # collections are counted at the middle of the month


def month_start(d: datetime.date) -> datetime.date:
    return d.replace(day=1)


def add_months(d: datetime.date, n: int) -> datetime.date:
    """The first of the month n months from d's month."""
    index = d.year * 12 + d.month - 1 + n
    return datetime.date(index // 12, index % 12 + 1, 1)


def month_end(d: datetime.date) -> datetime.date:
    return add_months(d, 1) - datetime.timedelta(days=1)


def month_key(d: datetime.date) -> str:
    return d.strftime("%Y-%m")


def horizons(today: datetime.date) -> List[Dict]:
    """How far the graph can look: to the end of this month, three months, and five months. Each shows some of the past."""
    first = month_start(today)
    this_end, three, five = month_end(today), month_end(add_months(first, 2)), month_end(add_months(first, 4))
    return [
        {"key": "month", "label": f"To {this_end.day} {this_end:%b}", "from": add_months(first, -1), "to": this_end},
        {"key": "quarter", "label": "Three months", "from": add_months(first, -1), "to": three},
        {"key": "long", "label": f"To {five.day} {five:%B}", "from": add_months(first, -2), "to": five},
    ]


def complete_months(today: datetime.date, count: int, since: Optional[datetime.date] = None) -> List[str]:
    """The last `count` whole months before this one, oldest first, none before `since`."""
    out = []
    for n in range(count, 0, -1):
        first = add_months(month_start(today), -n)
        if since is None or first >= month_start(since):
            out.append(month_key(first))
    return out


def daily_balances(opening: Decimal, moves: Dict[datetime.date, Decimal], start: datetime.date, end: datetime.date) -> List[float]:
    """The balance at the end of each day from start to end, given the balance before start and each day's net movement."""
    out, balance, day = [], opening, start
    while day <= end:
        balance += moves.get(day, ZERO)
        out.append(float(balance))
        day += datetime.timedelta(days=1)
    return out


def usual_costs(payments: Iterable[Tuple[str, datetime.date, Decimal]], months: List[str]) -> Dict[str, Dict]:
    """
    Costs paid in each of the given months with a steady total. payments: (head id, date paid, amount). Returns, per head,
    the middle monthly amount and the usual day of the month.
    """
    if len(months) < USUAL_MONTHS:
        return {}
    by_head: Dict[str, Dict[str, List[Tuple[datetime.date, Decimal]]]] = {}
    for head, day, amount in payments:
        key = month_key(day)
        if key in months and amount > 0:
            by_head.setdefault(head, {}).setdefault(key, []).append((day, amount))
    out = {}
    for head, seen in by_head.items():
        if any(m not in seen for m in months[-USUAL_MONTHS:]):
            continue
        totals = [sum((a for _, a in seen[m]), ZERO) for m in months if m in seen]
        middle = Decimal(statistics.median(totals)).quantize(Decimal("0.01"))
        if middle <= 0 or any(abs(t - middle) > middle * USUAL_SPREAD for t in totals[-USUAL_MONTHS:]):
            continue
        days = [min(d for d, _ in seen[m]).day for m in months if m in seen]
        out[head] = {"amount": middle, "day": int(statistics.median_low(days)), "months": len(totals)}
    return out


def on_day(month_first: datetime.date, day: int) -> datetime.date:
    return month_first.replace(day=min(day, month_end(month_first).day))


def repeat_monthly(today: datetime.date, end: datetime.date, day: int, skip: Iterable[str] = ()) -> List[datetime.date]:
    """The dates a monthly payment falls on from tomorrow to end; a month in skip is left out, and this month's, if its day
    has passed without a payment, is taken as tomorrow."""
    out, first, skipped = [], month_start(today), set(skip)
    while first <= end:
        if month_key(first) not in skipped:
            when = on_day(first, day)
            if first == month_start(today):
                when = max(when, today + datetime.timedelta(days=1))
            if when <= end and when > today:
                out.append(when)
        first = add_months(first, 1)
    return out


def average_month(totals: Dict[str, Decimal], months: List[str]) -> Decimal:
    """The average of the given months' totals; a month with nothing in it counts as nothing."""
    if not months:
        return ZERO
    return (sum((totals.get(m, ZERO) for m in months), ZERO) / len(months)).quantize(Decimal("0.01"))


def collections_ahead(today: datetime.date, end: datetime.date, monthly: Decimal) -> List[Tuple[datetime.date, Decimal]]:
    """Expected collections: an average month counted in the middle of each month, and only the rest of this month."""
    out = []
    first = month_start(today)
    while first <= end and monthly > 0:
        if first == month_start(today):
            last = month_end(today)
            share = Decimal((last - today).days) / Decimal(last.day)
            amount = (monthly * share).quantize(Decimal("0.01"))
            when = max(on_day(first, MID_MONTH), today + datetime.timedelta(days=1))
            if amount > 0 and when <= min(end, last):
                out.append((when, amount))
        else:
            when = on_day(first, MID_MONTH)
            if when <= end:
                out.append((when, monthly))
        first = add_months(first, 1)
    return out


def expected_date(today: datetime.date, due: Optional[datetime.date], within: int) -> datetime.date:
    """When money already approved should leave: on its due date, or `within` days from today when it has none or it has passed."""
    soon = today + datetime.timedelta(days=max(within, 1))
    if due is None or due <= today:
        return soon
    return due


def default_safety_line(usual_total: Decimal) -> Decimal:
    """Without a chosen level, warn below one month of usual costs, rounded up to the next lakh."""
    if usual_total <= 0:
        return ZERO
    lakh = Decimal("100000")
    return (usual_total / lakh).to_integral_value(rounding=ROUND_CEILING) * lakh
