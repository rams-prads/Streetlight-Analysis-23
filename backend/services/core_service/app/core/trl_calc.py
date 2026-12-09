"""
Trade Licence fee rules (TRL-T05, TRL-T06), kept pure so the register, the calculator, the seed and the tests agree.

A fee schedule's rules (stored as JSON on TrlFeeSchedule):

    {
      "roadBands": [{"upTo": 20}, {"upTo": 30}, {"upTo": null}],          widths in feet; the last band has no upper end
      "scales": [{"name": "Small", "upTo": 5000}, ..., {"name": "Large", "upTo": null}],   for industry, by area in sq ft
      "rates": {"A": [1, 1.5, 2], "E": [4, 5.5, 7], "H": [150]},          one rate per band, per scale, or one per unit
      "minimumFee": 500,                                                   the smallest fee for a year's licence
      "temporaryPerDay": 50,                                               temporary and festival stalls
      "msmePercent": 50, "msmeYears": 3,                                   concession for MSMEs and startups, first years
      "lateSteps": [{"from": "04-01", "percent": 25}, {"from": "07-01", "percent": 50}]
    }

Fees are in whole rupees. The licence year runs 1 April to 31 March; year 2026 is 2026-27. A renewal paid before the year
starts is on time; from each late step's date the late fee is that percentage of the year's fee.
"""
import datetime
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional

BASES = ("AREA_ROAD", "AREA_SCALE", "PER_UNIT")
RUPEE = Decimal("1")
MAX_RATE = Decimal("100000")


class FeeError(ValueError):
    """A rule or an input that cannot give a fee; the message is shown to the person as it is."""


def rupees(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(RUPEE, rounding=ROUND_HALF_UP)


def licence_year_of(d: datetime.date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def year_label(year: int) -> str:
    return f"{year}-{(year + 1) % 100:02d}"


def year_start(year: int) -> datetime.date:
    return datetime.date(year, 4, 1)


def year_end(year: int) -> datetime.date:
    return datetime.date(year + 1, 3, 31)


def _upper(steps: List[Dict]) -> List[Optional[float]]:
    return [s.get("upTo") for s in steps]


def band_labels(rules: Dict) -> List[str]:
    """'Road up to 20 ft', 'Road 21 to 30 ft', 'Road over 30 ft'."""
    tops = _upper(rules["roadBands"])
    out = []
    for i, top in enumerate(tops):
        below = tops[i - 1] if i else None
        if top is None:
            out.append(f"Road over {_num(below)} ft" if below is not None else "Any road")
        elif below is None:
            out.append(f"Road up to {_num(top)} ft")
        else:
            out.append(f"Road {_num(below + 1)} to {_num(top)} ft")
    return out


def scale_labels(rules: Dict) -> List[str]:
    """'Small, up to 5,000 sq ft', 'Medium, up to 15,000 sq ft', 'Large, over 15,000 sq ft'."""
    steps = rules["scales"]
    out = []
    for i, s in enumerate(steps):
        top, below = s.get("upTo"), steps[i - 1].get("upTo") if i else None
        if top is None:
            out.append(f"{s['name']}, over {below:,} sq ft" if below is not None else s["name"])
        else:
            out.append(f"{s['name']}, up to {top:,} sq ft")
    return out


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def _step_of(value: float, tops: List[Optional[float]]) -> int:
    for i, top in enumerate(tops):
        if top is None or value <= top:
            return i
    return len(tops) - 1


def _month_day(text: str) -> tuple:
    try:
        month, day = (int(p) for p in str(text).split("-"))
        datetime.date(2024, month, day)  # a leap year, so 02-29 is accepted
    except (TypeError, ValueError):
        raise FeeError(f"A late fee starts on a date written month-day, like 07-01; '{text}' is not one.")
    return month, day


def _position(month: int, day: int) -> int:
    """Days into the licence year, April first, so steps can be put in order."""
    return ((month - 4) % 12) * 31 + day


def validate_rules(rules: Dict, classes: Dict[str, str]) -> Dict:
    """
    Checks a schedule's rules against the city's fee classes ({code: basis}) and returns them cleaned. Every class in use needs
    its rates; widths, areas, rates and percentages must make sense. Raises FeeError naming the first problem.
    """
    if not isinstance(rules, dict):
        raise FeeError("The fee rules are missing.")
    out: Dict[str, Any] = {}
    for key, noun, unit in (("roadBands", "road-width band", "ft"), ("scales", "industry scale", "sq ft")):
        steps = rules.get(key) or []
        if not steps:
            raise FeeError(f"Give at least one {noun}.")
        clean, last = [], None
        for i, s in enumerate(steps):
            top = s.get("upTo")
            final = i == len(steps) - 1
            if final and top is not None:
                raise FeeError(f"The last {noun} has no upper limit; leave its 'up to' empty.")
            if not final:
                if top is None:
                    raise FeeError(f"Only the last {noun} may have no upper limit.")
                top = float(top)
                if top <= 0 or (last is not None and top <= last):
                    raise FeeError(f"Each {noun} must end above the one before it ({unit}).")
                last = top
            row = {"upTo": None if top is None else (int(top) if float(top).is_integer() else top)}
            if key == "scales":
                name = str(s.get("name") or "").strip()
                if not name:
                    raise FeeError("Give every industry scale a name, such as Small, Medium or Large.")
                row["name"] = name[:40]
            clean.append(row)
        out[key] = clean

    rates_in = rules.get("rates") or {}
    rates: Dict[str, List[float]] = {}
    for code, basis in classes.items():
        need = len(out["roadBands"]) if basis == "AREA_ROAD" else len(out["scales"]) if basis == "AREA_SCALE" else 1
        given = rates_in.get(code)
        if not isinstance(given, list) or len(given) != need:
            raise FeeError(f"Class {code} needs {need} rate{'s' if need > 1 else ''}.")
        row = []
        for r in given:
            try:
                value = Decimal(str(r))
            except Exception:
                raise FeeError(f"A rate for class {code} is not a number.")
            if value <= 0 or value > MAX_RATE:
                raise FeeError(f"Every rate for class {code} must be more than zero.")
            row.append(float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
        rates[code] = row
    out["rates"] = rates

    for key, label, low, high in (("minimumFee", "The smallest fee", 0, 1000000), ("temporaryPerDay", "The temporary stall rate", 0, 100000),
                                  ("msmePercent", "The MSME concession", 0, 100), ("msmeYears", "The years of MSME concession", 0, 10)):
        try:
            value = Decimal(str(rules.get(key, 0) or 0))
        except Exception:
            raise FeeError(f"{label} is not a number.")
        if value < low or value > high:
            raise FeeError(f"{label} must be between {low} and {high:,}.")
        out[key] = int(value) if key in ("msmePercent", "msmeYears") else float(rupees(value))

    steps, last = [], None
    for s in rules.get("lateSteps") or []:
        month, day = _month_day(s.get("from"))
        percent = int(Decimal(str(s.get("percent") or 0)))
        if percent <= 0 or percent > 200:
            raise FeeError("Every late fee must be between 1% and 200% of the fee.")
        pos = _position(month, day)
        if last is not None and pos <= last[0]:
            raise FeeError("Late fees must run in date order through the licence year, April to March.")
        if last is not None and percent < last[1]:
            raise FeeError("A later late fee cannot be smaller than an earlier one.")
        last = (pos, percent)
        steps.append({"from": f"{month:02d}-{day:02d}", "percent": percent})
    out["lateSteps"] = steps
    return out


def late_percent(rules: Dict, year: int, paid_on: datetime.date) -> int:
    """The late fee percentage for a licence year renewed on `paid_on`: 0 if paid before the year starts."""
    if paid_on < year_start(year):
        return 0
    percent = 0
    for s in rules.get("lateSteps") or []:
        month, day = _month_day(s["from"])
        starts = datetime.date(year if month >= 4 else year + 1, month, day)
        if paid_on >= starts:
            percent = int(s["percent"])
    return percent


def concession_applies(rules: Dict, is_msme: bool, first_year: Optional[int], year: int) -> bool:
    years = int(rules.get("msmeYears") or 0)
    return bool(is_msme and first_year is not None and years and 0 <= year - first_year < years and int(rules.get("msmePercent") or 0))


def work_out(rules: Dict, basis: str, class_code: str, *, area: float = 0, width: float = 0, units: int = 0,
             concession: bool = False) -> Dict[str, Any]:
    """
    The year's fee, shown as the sum the certificate prints: quantity x rate = works out to; raised to the smallest fee if
    below it; less the MSME concession (never below the smallest fee). Money values are Decimal whole rupees.
    """
    if basis not in BASES:
        raise FeeError("This trade's class has no way of working out a fee.")
    rates = (rules.get("rates") or {}).get(class_code)
    if not rates:
        raise FeeError(f"The fee schedule has no rate for class {class_code}.")
    if basis == "PER_UNIT":
        if not units or units < 1:
            raise FeeError("Give the number of beds or rooms.")
        quantity, step, step_label = int(units), 0, ""
    else:
        if not area or area <= 0:
            raise FeeError("Give the area in sq ft.")
        quantity = area
        if basis == "AREA_ROAD":
            if not width or width <= 0:
                raise FeeError("Give the width of the road in front, in feet.")
            step = _step_of(width, _upper(rules["roadBands"]))
            step_label = band_labels(rules)[step]
        else:
            step = _step_of(area, _upper(rules["scales"]))
            step_label = rules["scales"][step]["name"] + " scale"
    rate = Decimal(str(rates[min(step, len(rates) - 1)]))
    works_out = rupees(Decimal(str(quantity)) * rate)
    minimum = rupees(rules.get("minimumFee") or 0)
    fee = max(works_out, minimum)
    percent = int(rules.get("msmePercent") or 0) if concession else 0
    total = fee
    if percent:
        total = max(rupees(fee * (100 - percent) / 100), minimum)
    return {
        "basis": basis, "classCode": class_code, "quantity": quantity, "step": step, "stepLabel": step_label, "rate": rate,
        "worksOut": works_out, "minimumFee": minimum, "raisedToMinimum": works_out < minimum, "fee": fee,
        "concessionPercent": percent, "concession": fee - total, "total": total,
    }


def working_json(w: Dict[str, Any]) -> Dict[str, Any]:
    """A working with plain numbers, for JSON."""
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in w.items()}


# ------------------------------------------------------------------------------------------------
# Phase 2: applications (TRL-T01 to T04, T16, T17, T21)
# ------------------------------------------------------------------------------------------------

# a new licence for a whole place, for part of a building (an ATM, a kiosk, a tower), or for a few days (a festival stall)
KINDS = ("NEW", "PART_AREA", "TEMPORARY")
# where an application stands: waiting for the fee; with the licensing desk; sent back to the trader; refused; licence issued
STATUSES = ("PAYMENT_DUE", "WITH_DESK", "RETURNED", "REJECTED", "ISSUED")
UDYAM_PATTERN = re.compile(r"^UDYAM-[A-Z]{2}-\d{2}-\d{7}$")


def temporary_days(start: datetime.date, end: datetime.date) -> int:
    """Days a temporary licence covers, both ends included."""
    return (end - start).days + 1


def temporary_fee(rules: Dict, days: int) -> Dict[str, Any]:
    """
    A temporary stall pays the day rate for each day it trades, with no smallest fee: a week's kite stall pays for a week. The
    working has the same shape as a year's fee, so the sum is shown the same way.
    """
    if days < 1:
        raise FeeError("A temporary licence is for at least one day.")
    rate = rupees(rules.get("temporaryPerDay") or 0)
    if rate <= 0:
        raise FeeError("The fee schedule has no rate for temporary stalls.")
    fee = rupees(rate * days)
    zero = Decimal("0")
    return {"basis": "TEMPORARY", "classCode": "", "quantity": days, "step": 0, "stepLabel": "", "rate": rate, "worksOut": fee,
            "minimumFee": zero, "raisedToMinimum": False, "fee": fee, "concessionPercent": 0, "concession": zero, "total": fee}


def due_date(received: datetime.date, days: int) -> datetime.date:
    """The day a decision is due: the service time, in calendar days, from the day the application was received."""
    return received + datetime.timedelta(days=max(int(days or 0), 0))


def registration_needed(need: Dict, *, area: float = 0, units: int = 0) -> bool:
    """
    Whether a registration (a Fire NOC, a food safety registration ...) is needed for this trade at this size. A need may say
    it applies only above an area or a number of beds: a hostel needs a Fire NOC above 25 beds.
    """
    above_area, above_units = need.get("aboveArea"), need.get("aboveUnits")
    if above_area is None and above_units is None:
        return True
    return (above_area is not None and (area or 0) > above_area) or (above_units is not None and (units or 0) > above_units)


def udyam_problem(number: Optional[str]) -> str:
    """Why an Udyam registration number cannot be right, or an empty string. This checks its shape, not the Udyam portal."""
    text = (number or "").strip().upper()
    if not text:
        return "Give the Udyam registration number to have the MSME concession."
    if not UDYAM_PATTERN.match(text):
        return "An Udyam number looks like UDYAM-TS-09-0031872."
    return ""


# ------------------------------------------------------------------------------------------------
# Phase 3: renewals and changes (TRL-T06 to T11, T15)
# ------------------------------------------------------------------------------------------------

CHANGE_KINDS = ("CHANGE", "SHIFT", "SURRENDER")


def renewal_opens(year: int, month_day: str) -> datetime.date:
    """The day renewals for licence year `year` open: '01-01' is 1 January before the year starts on 1 April."""
    month, day = _month_day(month_day)
    # Jan to Mar fall in the calendar year the licence year starts in; Apr to Dec in the year before it
    return datetime.date(year if month < 4 else year - 1, month, day)


def renewal_year(status: str, valid_to: Optional[datetime.date], on: datetime.date, opens_month_day: str) -> Optional[int]:
    """
    The licence year a licence renews for today, or None. A licence that ended unrenewed renews for this year (late, if the late
    fee has started); a licence in force renews for next year once next season's renewals open.
    """
    year = licence_year_of(on)
    if status == "NOT_RENEWED":
        return year
    if status == "IN_FORCE" and valid_to == year_end(year) and on >= renewal_opens(year + 1, opens_month_day):
        return year + 1
    return None


def extra_fee(new_fee: Decimal, paid_this_year: Decimal) -> Decimal:
    """A change asks only the difference from the fee already paid for the year; nothing is refunded for a cheaper change."""
    return max(rupees(new_fee) - rupees(paid_this_year), Decimal("0"))


# ---- phase 4: inspections and unlicensed trades -----------------------------------------------------------------------

#: The records that can say a trade runs at a place, in the order they are shown.
SIGNAL_SOURCES = ("PROPERTY_TAX", "POWER", "PHOTO", "COMPLAINT", "ONLINE")


def add_months(d: datetime.date, months: int) -> datetime.date:
    """The same day `months` later, or the month's last day when it has fewer days: 31 Aug + 6 months is 28 Feb."""
    total = d.month - 1 + months
    year, month = d.year + total // 12, total % 12 + 1
    nxt = datetime.date(year + (month == 12), month % 12 + 1, 1)
    return min(d.replace(year=year, month=month, day=1) + datetime.timedelta(days=d.day - 1), nxt - datetime.timedelta(days=1))


def month_end(d: datetime.date) -> datetime.date:
    return add_months(d.replace(day=1), 1) - datetime.timedelta(days=1)


def next_inspection(done_on: datetime.date, risk: str, every_months: Dict[str, int]) -> Optional[datetime.date]:
    """When a trade is next inspected after a visit: by its risk, or never for a risk with no routine visit (low risk)."""
    months = int(every_months.get(risk) or 0)
    return add_months(done_on, months) if months > 0 else None


def place_key(ward_id: str, door_no: Optional[str], road_name: Optional[str] = None, upin: Optional[str] = None) -> str:
    """
    One key per place, so records from different departments meet: the property's number when it is known, otherwise the
    ward and the door number written the same way ("2-4-123", "2/4/123" and "H.No 2-4-123" all match).
    """
    if upin:
        return f"P:{upin.strip().upper()}"
    door = re.sub(r"^(H\.?\s*NO\.?|D\.?\s*NO\.?|PLOT)\s*", "", (door_no or "").strip().upper())
    door = re.sub(r"[^0-9A-Z]+", "-", door).strip("-")
    if not door:
        road = re.sub(r"[^0-9A-Z]+", "-", (road_name or "").strip().upper()).strip("-")
        return f"W:{ward_id}:R:{road}"
    return f"W:{ward_id}:D:{door}"


def strength(score: int, strong_at: int) -> str:
    """How strong a case is: STRONG when `strong_at` or more records agree, LIKELY with two, WEAK with one."""
    return "STRONG" if score >= strong_at else "LIKELY" if score >= 2 else "WEAK"


def unlicensed_penalty_percent(steps: List[Dict], notice_on: Optional[datetime.date], on: datetime.date) -> int:
    """
    The one-time penalty for trading without a licence, as a percent of the year's fee: each step is {withinDays, percent},
    the last without withinDays. Applying within 15 days of the notice costs the first step; later, the next.
    """
    if not steps:
        return 0
    if notice_on is None:
        return int(steps[-1]["percent"])
    waited = (on - notice_on).days
    for step in steps:
        within = step.get("withinDays")
        if within is None or waited <= int(within):
            return int(step["percent"])
    return int(steps[-1]["percent"])


def checklist_for(risk: str, needs: List[str], settings: Dict) -> List[str]:
    """The questions for a visit: the risk's list, with a question for each registration the trade must hold."""
    questions = list((settings.get("checklists") or {}).get(risk) or (settings.get("checklists") or {}).get("LOW") or [])
    extra = settings.get("byRegistration") or {}
    for kind in needs:
        q = extra.get(kind)
        if q and q not in questions:
            questions.insert(max(len(questions) - 1, 0), q)
    return questions


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Metres between two points on the earth, near enough for "is the inspector at the place"."""
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(a))))


# ---- phase 5: street vending -----------------------------------------------------------------------------------------

def vending_cap(population: int, percent: float) -> int:
    """The most vendors the city plans for: the Act's 2.5% of the people, or what the state's scheme sets."""
    return int(population * percent / 100)


def kept_spots(spots: int, kept: List[Dict]) -> List[Dict]:
    """
    The spots of a draw kept for each group, in the committee's order: each group's percent of the spots, rounded to the
    nearest whole spot, never more than the spots left. [{group, label, count}]
    """
    out, left = [], spots
    for k in kept:
        n = min(left, int(Decimal(str(spots * float(k["percent"]) / 100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
        out.append({"group": k["group"], "label": k.get("label", k["group"]), "count": n})
        left -= n
    return out


def in_group(vendor: Dict, group: str) -> bool:
    """Whether a vendor belongs to a kept group: WOMEN, SC_ST, DISABLED or a social category by name."""
    if group == "WOMEN":
        return bool(vendor.get("isWoman"))
    if group == "SC_ST":
        return vendor.get("social") in ("SC", "ST")
    if group == "DISABLED":
        return bool(vendor.get("hasDisability"))
    return vendor.get("social") == group


def draw_spots(entrants: List[Dict], spots: int, kept: List[Dict], seed: int) -> List[Dict]:
    """
    The lottery for a zone's free spots. Kept spots are drawn first, group by group, among the vendors in the group; a kept
    spot nobody in its group can take goes to the open draw. The rest are drawn among everyone left. The same seed always
    gives the same winners. Returns [{id, kept}] in the order drawn, `kept` naming the group or None.
    """
    import random
    rnd = random.Random(seed)
    pool = sorted(entrants, key=lambda v: v["surveyNo"])
    winners: List[Dict] = []
    for k in kept_spots(min(spots, len(pool)), kept):
        eligible = [v for v in pool if in_group(v, k["group"])]
        for v in rnd.sample(eligible, min(k["count"], len(eligible))):
            winners.append({"id": v["id"], "kept": k["group"]})
            pool.remove(v)
    rest = min(spots, len(entrants)) - len(winners)
    for v in rnd.sample(pool, max(rest, 0)):
        winners.append({"id": v["id"], "kept": None})
    return winners


def add_working_days(d: datetime.date, days: int, holidays: Optional[List[datetime.date]] = None) -> datetime.date:
    """`days` working days after `d`, skipping Sundays and the city's holidays; 0 is the same day."""
    off = set(holidays or [])
    while days > 0:
        d += datetime.timedelta(days=1)
        if d.weekday() != 6 and d not in off:
            days -= 1
    return d
