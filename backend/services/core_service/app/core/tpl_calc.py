"""
Town Planning arithmetic (Module 13): pure functions over shapes, rules, dates and Decimals, with no database. Money is rounded to the paisa, half up.

A plot is asked three questions: which zone is it in, how much of it do roads take, and which protected areas limit it. The answer always names the rule and
says when it rests on a shape nobody has surveyed; such a shape raises a doubt but never says no.
"""
import calendar
import datetime
import hashlib
import hmac
import os
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.core import geo
from app.core.tpl_rules import ASK, LAND_OWNERS, NO, YES
from app.core.uch_calc import HALF_PAISA, ZERO, gst_on, inr, money, number_text, rupee, split_in_order, split_payment  # noqa: F401

_SECRET = os.getenv("TPL_DOC_SECRET", os.getenv("PTX_DOC_SECRET", "local-development-only"))
FT = 0.3048
#: a plot this close to a limit is on it, not past it: map corners are kept to about a centimetre
TOUCH_M = 0.05
#: more of a plot than this inside a limit and there is nowhere left to build
WHOLE = 0.95


def document_code(doc_type: str, number: str, fact: Any) -> str:
    """The short code on a certificate, order or receipt, so that anyone can check it is genuine."""
    msg = f"TPL|{doc_type}|{number}|{fact}".encode("utf-8")
    return hmac.new(_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:12].upper()


def metres(value: Any) -> str:
    return f"{round(float(value), 1):g} m"


def sqm(value: Any) -> str:
    """'1,250 sq m'; small areas keep one decimal."""
    v = float(value)
    return f"{v:,.0f} sq m" if v >= 100 or v == int(v) else f"{v:,.1f} sq m"


def row_for(table: Sequence[Sequence[float]], value: float) -> Sequence[float]:
    """The first row whose upper limit covers the value; tables rise."""
    return next((row for row in table if value <= row[0]), table[-1])


def add_years(day: datetime.date, years: int) -> datetime.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


# ------------------------------------------------------------------------------------------------
# The rules themselves
# ------------------------------------------------------------------------------------------------

def _table(rows: Any, width: int, what: str, empty: bool = False) -> None:
    if not isinstance(rows, list) or (not rows and not empty):
        raise ValueError(f"{what}: give at least one row.")
    last = 0.0
    for r in rows:
        if not isinstance(r, list) or len(r) != width or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in r):
            raise ValueError(f"{what}: each row has {width} numbers, 0 or more.")
        if r[0] <= last:
            raise ValueError(f"{what}: each row reaches further than the one before it.")
        last = r[0]


def check_rules(rules: Dict[str, Any]) -> None:
    """Refuses a set of rules that something reading it would trip over, in words the planner can act on."""
    if not isinstance(rules, dict):
        raise ValueError("The rules are missing.")
    _table(rules.get("gaps"), 4, "Gaps around the building")
    _table(rules.get("heightByRoad"), 2, "Height by road")
    _table(rules.get("cover"), 2, "Cover of the plot")
    _table(rules.get("floorAreaByRoad") or [], 2, "Built-up area by road", empty=True)
    if any(r[1] > 100 for r in rules["cover"]):
        raise ValueError("Cover of the plot: no more than 100%.")
    if not isinstance(rules.get("highRiseM"), (int, float)) or rules["highRiseM"] <= 0:
        raise ValueError("Give the height from which a building is a high-rise.")
    uses = [u.get("code") for u in rules.get("uses") or []]
    if not uses or len(set(uses)) != len(uses) or not all(u.get("name") for u in rules["uses"]):
        raise ValueError("Each use needs a name and a code of its own.")
    if any(isinstance(u.get("parkingPer100Sqm"), bool) or not isinstance(u.get("parkingPer100Sqm"), (int, float)) or u["parkingPer100Sqm"] < 0 for u in rules["uses"]):
        raise ValueError("Each use needs its parking spaces per 100 sq m, 0 or more.")
    zones = rules.get("zones") or []
    if not zones or len({z.get("code") for z in zones}) != len(zones):
        raise ValueError("Each zone needs a code of its own.")
    for z in zones:
        if not z.get("name") or any(z.get("uses", {}).get(u) not in (YES, ASK, NO) for u in uses):
            raise ValueError(f"{z.get('name') or 'A zone'}: say for every use whether it is allowed.")
    kinds = rules.get("protected") or []
    if len({k.get("code") for k in kinds}) != len(kinds):
        raise ValueError("Each kind of protected area needs a code of its own.")
    for k in kinds:
        limits = k.get("limits") or [{"m": k.get("m")}]
        if any(isinstance(x.get("m"), bool) or not isinstance(x.get("m"), (int, float)) or x["m"] < 0 for x in limits + ([k["beyond"]] if k.get("beyond") else [])):
            raise ValueError(f"{k.get('name')}: give each distance in metres, 0 or more.")


def rule_changes(old: Dict[str, Any], new: Dict[str, Any]) -> List[Dict[str, str]]:
    """What a new set of rules changes, line by line, for the person who approves it."""
    out: List[Dict[str, str]] = []
    word = {YES: "allowed", ASK: "allowed if the officer agrees", NO: "not allowed", None: "not there"}

    def say(what: str, was: str, now: str) -> None:
        if was != now:
            out.append({"what": what, "was": was, "now": now})

    def table(key: str, what: str, line) -> None:
        a, b = {r[0]: r for r in old.get(key) or []}, {r[0]: r for r in new.get(key) or []}
        for k in sorted(set(a) | set(b)):
            say(what.format(limit=f"{k:g}" if k < 999 else "any"), line(a[k]) if k in a else "not there", line(b[k]) if k in b else "removed")
    names = {u["code"]: u["name"] for u in (old.get("uses") or []) + (new.get("uses") or [])}
    before, after = {z["code"]: z for z in old.get("zones") or []}, {z["code"]: z for z in new.get("zones") or []}
    for code in [*before, *(c for c in after if c not in before)]:
        a, b = before.get(code) or {"uses": {}}, after.get(code) or {"uses": {}}
        for use in names:
            say(f"{names[use]} in the {(b.get('name') or a.get('name')).lower()} zone", word.get(a["uses"].get(use), "not there"), word.get(b["uses"].get(use), "removed"))
    table("heightByRoad", "Height on a road up to {limit} m", lambda r: metres(r[1]))
    table("gaps", "Gaps for a building up to {limit} m", lambda r: f"front {metres(r[1])}, back {metres(r[2])}, sides {metres(r[3])}")
    table("cover", "Cover on a plot up to {limit} sq m", lambda r: f"{r[1]:g}%")
    table("floorAreaByRoad", "Built-up area on a road up to {limit} m", lambda r: f"{r[1]:g} times the plot")
    say("High-rise from", metres(old.get("highRiseM") or 0), metres(new.get("highRiseM") or 0))
    parking = [{u["code"]: u["parkingPer100Sqm"] for u in x.get("uses") or []} for x in (old, new)]
    for use in names:
        say(f"Parking for each 100 sq m: {names[use].lower()}", f"{parking[0][use]:g}" if use in parking[0] else "not there", f"{parking[1][use]:g}" if use in parking[1] else "removed")
    before, after = {k["code"]: k for k in old.get("protected") or []}, {k["code"]: k for k in new.get("protected") or []}
    for code in [*before, *(c for c in after if c not in before)]:
        a, b = before.get(code), after.get(code)
        say(f"Limit around: {(b or a)['name'].lower()}", limit_text(a) if a else "not there", limit_text(b) if b else "removed")
    return out


def limit_text(kind: Dict[str, Any]) -> str:
    """A kind's distances in words: '9 m below 10 ha, else 30 m'."""
    unit = {"SIZE": "ha", "WIDTH": "m wide", "VOLTAGE": "kV"}.get(kind.get("by") or "", "")
    effect = {NO: "no building", "NOC": "with permission", "HEIGHT": "height limit", "NOTE": "a warning", "ADS": "no hoardings"}

    def one(x: Dict[str, Any]) -> str:
        reach = metres(x["m"]) if x["m"] else "inside it"
        if x.get("grade"):
            return f"{x['grade'].lower()}: {effect[x.get('effect') or kind['effect']]}"
        return f"{reach} below {x['below']:g} {unit}" if x.get("below") else f"{reach} up to {x['upTo']:g} {unit}" if x.get("upTo") else reach
    limits = kind.get("limits") or [{"m": kind["m"]}]
    text = ", ".join(one(x) if i == 0 or x.get("grade") or x.get("below") or x.get("upTo") else f"others {one(x) if kind.get('by') != 'GRADE' else effect[x.get('effect') or kind['effect']]}" for i, x in enumerate(limits))
    if kind.get("by") != "GRADE":
        text += f", {effect[kind['effect']]}"
    if kind.get("beyond"):
        text += f"; {metres(kind['beyond']['m'])} beyond it {effect[kind['beyond']['effect']]}"
    return text


# ------------------------------------------------------------------------------------------------
# Protected areas around a plot (TPL-FR-019, 023)
# ------------------------------------------------------------------------------------------------

def limit_of(kind: Dict[str, Any], area: Dict[str, Any]) -> Tuple[float, str]:
    """(how far the limit reaches, what it means) for one area. A size, width or voltage nobody recorded takes the widest limit, to be safe."""
    limits, effect = kind.get("limits"), kind["effect"]
    if area.get("own_limit_m") is not None:
        return float(area["own_limit_m"]), effect
    if not limits:
        return float(kind["m"]), effect
    if kind.get("by") == "GRADE":
        x = next((x for x in limits if x.get("grade") and x["grade"] == area.get("grade")), limits[-1])
        return float(x["m"]), x.get("effect") or effect
    value = area.get({"SIZE": "size_ha", "WIDTH": "width_m", "VOLTAGE": "voltage_kv"}[kind["by"]])
    if value is None:
        return max(float(x["m"]) for x in limits), effect
    x = next((x for x in limits if ("below" in x and value < x["below"]) or ("upTo" in x and value <= x["upTo"]) or not ("below" in x or "upTo" in x)), limits[-1])
    return float(x["m"]), effect


def reach_of(kind: Dict[str, Any], area: Dict[str, Any]) -> float:
    return limit_of(kind, area)[0] + float((kind.get("beyond") or {}).get("m") or 0)


def touched(kind: Dict[str, Any], area: Dict[str, Any], plot: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    What one area means for a plot (any shape, or a point), or None when it is out of reach. `share`: how much of the plot is inside the limit; a point is
    in or out. A plot exactly on the limit is outside it.
    """
    limit, effect = limit_of(kind, area)
    away = geo.shape_gap_m(plot, area["geometry"])
    ring = 1
    if away >= limit - TOUCH_M and not (limit == 0 and away == 0):
        beyond = kind.get("beyond")
        if not beyond or away >= limit + beyond["m"] - TOUCH_M:
            return None
        limit, effect, ring = limit + float(beyond["m"]), beyond["effect"], 2
    share = 1.0
    if plot.get("type") != "Point":
        spots = geo.inside_points(plot)
        within = sum(1 for x, y in spots if geo.distance_from(area["geometry"], x, y) < max(limit, TOUCH_M / 10))
        share = within / len(spots) if spots else 1.0
        if limit == 0 and share == 0:
            return None  # only the edge touches
    return {"effect": effect, "limitM": limit, "awayM": round(away, 1), "share": round(share, 3), "ring": ring}


# ------------------------------------------------------------------------------------------------
# Zone and road
# ------------------------------------------------------------------------------------------------

def zone_shares(areas: Sequence[Dict[str, Any]], plot: Dict[str, Any]) -> List[Tuple[Dict[str, Any], float]]:
    """
    The land-use areas a plot lies in and how much of it each has. Where areas lie over each other, a surveyed one counts before an approximate one and a
    small one before the large one around it.
    """
    def size(a: Dict[str, Any]) -> float:
        box = geo.bbox(a["geometry"])
        return (box[2] - box[0]) * (box[3] - box[1])
    ordered = sorted(areas, key=lambda a: (bool(a.get("is_approximate")), size(a)))
    spots = [(plot["coordinates"][0], plot["coordinates"][1])] if plot.get("type") == "Point" else geo.inside_points(plot)
    counts: Dict[int, int] = {}
    for x, y in spots:
        i = next((i for i, a in enumerate(ordered) if geo.contains(a["geometry"], x, y)), None)
        if i is not None:
            counts[i] = counts.get(i, 0) + 1
    joined: Dict[str, List[Any]] = {}
    for i, n in counts.items():
        a = ordered[i]
        row = joined.setdefault(a["kind"], [a, 0])
        row[1] += n
        if row[0].get("is_approximate") and not a.get("is_approximate"):
            row[0] = a
    return sorted(((a, n / len(spots)) for a, n in joined.values()), key=lambda p: -p[1])


def road_takes(road: Dict[str, Any], plot: Dict[str, Any]) -> Tuple[float, float]:
    """(how deep, how many sq m) a road at its planned width takes from a plot, counted from its centre line. (0, 0) when it takes nothing."""
    planned = road.get("planned_width_m") or 0
    if planned <= (road.get("width_m") or 0) or planned <= 0:
        return 0.0, 0.0
    deep = planned / 2 - geo.shape_gap_m(plot, road["geometry"])
    if deep <= TOUCH_M:
        return 0.0, 0.0
    if plot.get("type") == "Point":
        return deep, 0.0
    wide = geo.strip(road["geometry"], planned / 2)
    return deep, geo.overlap_m2(plot, wide) if wide else 0.0


def building_limits(rules: Dict[str, Any], road_m: Optional[float], plot_sqm: Optional[float]) -> Dict[str, Any]:
    """What the tables say for a road this wide and a plot this size; a thing nobody knows is left out."""
    out: Dict[str, Any] = {"maxHeightM": None, "coverPercent": None, "floorArea": None, "gaps": []}
    if road_m:
        out["maxHeightM"] = row_for(rules["heightByRoad"], road_m)[1]
        if rules.get("floorAreaByRoad"):
            out["floorArea"] = row_for(rules["floorAreaByRoad"], road_m)[1]
    if plot_sqm:
        out["coverPercent"] = row_for(rules["cover"], plot_sqm)[1]
    top = out["maxHeightM"]
    for up_to, front, back, side in rules["gaps"]:
        out["gaps"].append({"upToM": min(up_to, top) if top else up_to, "front": front, "back": back, "side": side})
        if top and up_to >= top:
            break
    return out


# ------------------------------------------------------------------------------------------------
# Dates and shares used by several kinds of application
# ------------------------------------------------------------------------------------------------

def months_after(day: datetime.date, months: int) -> datetime.date:
    """The same day so many months later, or the last day of a shorter month."""
    y, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    return datetime.date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def share_of(total: Any, percent: Any) -> Decimal:
    return money(Decimal(str(total)) * Decimal(str(percent)) / 100)


def worth(rate: Any, size: Any) -> Decimal:
    """A rate for each sq m on a size, to the rupee."""
    return rupee(Decimal(str(rate)) * Decimal(str(size)))


def owner_stops(kind: Optional[str]) -> bool:
    return bool(kind) and kind != "PRIVATE" and kind in LAND_OWNERS


def in_force(rows: Iterable[Any], day: datetime.date) -> List[Any]:
    return [r for r in rows if r.valid_from and r.valid_from <= day and (r.valid_to is None or r.valid_to > day)]
