"""
Module 1 (PTX) - property tax rules engine and pure helpers (no database code).

Money is Decimal rounded half-up to two places (SRS 2.5). No rate is hard-coded: every number comes from the
approved rate table or the versioned settings passed in by the caller (SRS 2.5, PT-10, PT-NF-50).

Tax method (all values from the rate table, placeholders until GWMC confirms - SRS Appendix A #2):
  built property, per floor:  monthly rental value per sq ft (by rate zone, use and construction)
                              x built-up area x 12 x occupancy factor (owner / tenant)
                              less depreciation by age of the building  = annual rental value (ARV)
                              ARV x tax rate for the use                = property tax for the floor
  small homes:                residential ARV up to the exempt limit pays no property tax
  vacant land:                site area (sq yd) x vacant land rate for the rate zone
  then:                       exemption / concession percent (PT-20), minimum tax, cess as % of property tax
"""
import datetime
import hashlib
import hmac
import math
import os
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from app.core.config import settings
from app.core.security import derived_secret

TWO = Decimal("0.01")
DUES_BUCKETS = ("PENALTY", "FEE", "ARREAR", "CURRENT")

# The key that signs printed documents: its own setting, else the token key (as before), else one made from the running
# service's key. There is no key written in the code, so a document's code cannot be forged from the source.
_DOC_SECRET = os.getenv("PTX_DOCUMENT_SECRET") or os.getenv("JWT_SECRET_KEY") or derived_secret("ptx-documents")
# Aadhaar numbers are stored only as salted hashes. The salt must be a private setting on a server: with a salt known from the
# code, every 12-digit number could be tried. Development keeps the old salt so existing demo data still matches.
_AADHAAR_SALT = os.getenv("PTX_AADHAAR_SALT") or ("urban-ptx-aadhaar-salt" if settings.is_development else "")
if not _AADHAAR_SALT:
    raise RuntimeError("PTX_AADHAAR_SALT must be set when ENVIRONMENT is not 'development'.")


def money(value) -> Decimal:
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(TWO, rounding=ROUND_HALF_UP)


def dec(value) -> Decimal:
    return Decimal(str(value if value is not None else 0))


# ------------------------------------------------------------------------------------------------
# Financial years and demand periods (financial year runs April to March - SRS 2.5)
# ------------------------------------------------------------------------------------------------

def financial_year_of(d: datetime.date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def fy_start_year(fy: str) -> int:
    try:
        return int(fy.split("-")[0])
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Financial year '{fy}' must look like 2026-27.") from exc


def financial_year_start(d: datetime.date) -> datetime.date:
    return datetime.date(fy_start_year(financial_year_of(d)), 4, 1)


def period_for_date(d: datetime.date, frequency: str) -> str:
    fy = financial_year_of(d)
    if frequency == "YEARLY":
        return f"{fy}-Y"
    if frequency != "HALF_YEARLY":
        raise ValueError("Demand frequency must be HALF_YEARLY or YEARLY.")
    return f"{fy}-H1" if 4 <= d.month <= 9 else f"{fy}-H2"


def period_bounds(period: str) -> Tuple[datetime.date, datetime.date]:
    """2026-27-H1 -> 01-04-2026..30-09-2026; -H2 -> 01-10-2026..31-03-2027; -Y -> whole year."""
    try:
        fy, part = period.rsplit("-", 1)
        start_year = fy_start_year(fy)
    except ValueError as exc:
        raise ValueError(f"Period '{period}' must look like 2026-27-H1, 2026-27-H2 or 2026-27-Y.") from exc
    if f"{start_year}-{str(start_year + 1)[-2:]}" != fy:
        raise ValueError(f"Period '{period}' has an invalid financial year.")
    if part == "H1":
        return datetime.date(start_year, 4, 1), datetime.date(start_year, 9, 30)
    if part == "H2":
        return datetime.date(start_year, 10, 1), datetime.date(start_year + 1, 3, 31)
    if part == "Y":
        return datetime.date(start_year, 4, 1), datetime.date(start_year + 1, 3, 31)
    raise ValueError(f"Period '{period}' must end in H1, H2 or Y.")


def period_start_for(d: datetime.date, frequency: str) -> datetime.date:
    """Assessments apply from the start of the demand period containing their effective date."""
    return period_bounds(period_for_date(d, frequency))[0]


def periods_between(first: datetime.date, last: datetime.date, frequency: str) -> List[str]:
    """Every period from the one containing `first` up to the one containing `last`."""
    out: List[str] = []
    cursor = period_start_for(first, frequency)
    while cursor <= last:
        p = period_for_date(cursor, frequency)
        out.append(p)
        cursor = period_bounds(p)[1] + datetime.timedelta(days=1)
    return out


def period_label(period: str) -> str:
    fy, part = period.rsplit("-", 1)
    return {"H1": f"First half {fy} (Apr-Sep)", "H2": f"Second half {fy} (Oct-Mar)", "Y": f"Year {fy}"}.get(part, period)


def period_share(amount: Decimal, period: str) -> Decimal:
    """Splits an annual amount so the two halves always add up to the annual figure exactly."""
    amount = money(amount)
    part = period.rsplit("-", 1)[1]
    if part == "Y":
        return amount
    first = money(amount / 2)
    return first if part == "H1" else money(amount - first)


def add_months(d: datetime.date, months: int) -> datetime.date:
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last_day = [31, 29 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return datetime.date(year, month, min(d.day, last_day))


# ------------------------------------------------------------------------------------------------
# Rate table rules
# ------------------------------------------------------------------------------------------------

REQUIRED_RULE_KEYS = ("rateZones", "occupancyFactor", "depreciation", "cess", "vacantLandRatePerSqydPerYear")

# How the value of a floor is worked out; the state chooses one in the rate table (SRS PTX-FR-006). Each reads its own list of values
# (rate zone > use > construction) and its own tax rates by use; everything after that is the same for all three.
METHODS = {
    "ARV": {"values": "monthlyRentalValuePerSqft", "rates": "taxRatePercentOfArv", "times": 12, "unit": "x 12 months ", "name": "ARV",
            "label": "Annual rental value"},
    "UNIT_AREA": {"values": "unitAreaValuePerSqft", "rates": "taxRatePercentOfAnnualValue", "times": 1, "unit": "", "name": "annual value",
                  "label": "Unit area value"},
    "CAPITAL_VALUE": {"values": "capitalValuePerSqft", "rates": "taxRatePercentOfCapitalValue", "times": 1, "unit": "", "name": "capital value",
                      "label": "Capital value"},
}
LOCATION_METHODS = ("ROAD_CLASS", "ROAD_WIDTH", "NONE")


def method_of(rules: Dict) -> Dict:
    spec = METHODS.get(rules.get("method", "ARV"))
    if spec is None:
        raise ValueError(f"The calculation method must be one of {', '.join(METHODS)}.")
    return spec


def validate_rules(rules: Dict) -> None:
    method = method_of(rules)
    missing = [k for k in (*REQUIRED_RULE_KEYS, method["values"], method["rates"]) if k not in rules]
    if missing:
        raise ValueError("Rate table is missing: " + ", ".join(missing) + ".")
    if "default" not in rules["rateZones"]:
        raise ValueError("rateZones needs a 'default' zone.")
    for zone, by_use in rules[method["values"]].items():
        for use, by_construction in by_use.items():
            for ctype, rate in by_construction.items():
                if dec(rate) < 0:
                    raise ValueError(f"The value for {zone}/{use}/{ctype} cannot be negative.")
    bands = rules["depreciation"]
    if not bands or bands[0].get("fromAge", 0) != 0 or bands[-1].get("toAge") is not None:
        raise ValueError("Depreciation bands must start at age 0 and the last band must be open-ended.")
    for use, pct in rules[method["rates"]].items():
        if not (0 <= dec(pct) <= 100):
            raise ValueError(f"Tax rate for {use} must be between 0 and 100 percent.")
    for c in rules["cess"]:
        if not c.get("code") or dec(c.get("percentOfTax", -1)) < 0:
            raise ValueError("Each cess needs a code and a percent of tax of zero or more.")
    for road, pct in (rules.get("roadClassFactorPercent") or {}).items():
        if dec(pct) <= 0 or dec(pct) > 300:
            raise ValueError(f"Road class factor for {road} must be more than 0 and at most 300 percent.")
    for kind, spec in (rules.get("rooftopInstallations") or {}).items():
        if dec(spec.get("annualTaxPerInstallation", spec.get("monthlyRatePerSqft", -1))) < 0:
            raise ValueError(f"Rooftop installation {kind} needs a monthly rate per sq ft, or a yearly tax per installation, of zero or more.")
    acc = rules.get("accommodation")
    if acc and acc.get("usageCode") not in rules[method["rates"]]:
        raise ValueError("Accommodation use must be one of the uses that have a tax rate.")
    sb = rules.get("setbackPenalty")
    if sb and not (0 <= dec(sb.get("percentOfTax", -1)) <= 100):
        raise ValueError("Setback penalty must be between 0 and 100 percent of tax.")
    if rules.get("method") == "CAPITAL_VALUE" and any("annualTaxPerInstallation" not in s for s in (rules.get("rooftopInstallations") or {}).values()):
        raise ValueError("With capital values, rooftop installations need a yearly tax per installation.")
    if rules.get("locationMethod", "ROAD_CLASS") not in LOCATION_METHODS:
        raise ValueError(f"The location method must be one of {', '.join(LOCATION_METHODS)}.")
    bands = rules.get("roadWidthBands") or []
    if rules.get("locationMethod") == "ROAD_WIDTH" and not bands:
        raise ValueError("Add the road width bands with their factors.")
    for i, b in enumerate(bands):
        if dec(b.get("percent", 0)) <= 0 or dec(b["percent"]) > 300:
            raise ValueError("Each road width band needs a factor of more than 0 and at most 300 percent.")
        if i and dec(b["fromFt"]) != dec(bands[i - 1].get("toFt") or -1):
            raise ValueError("Each road width band must start where the one before it ends.")
    if bands and (dec(bands[0].get("fromFt", 0)) != 0 or bands[-1].get("toFt") is not None):
        raise ValueError("Road width bands must start at 0 ft and the last band must be open-ended.")
    if not (0 < dec(rules.get("cornerPlotFactorPercent", 100)) <= 300):
        raise ValueError("The corner plot factor must be more than 0 and at most 300 percent.")
    limits = rules.get("revisionLimits") or {}
    for key in ("maxIncreasePercent", "maxDecreasePercent"):
        if limits.get(key) is not None and dec(limits[key]) < 0:
            raise ValueError("Limits on a revision must be zero or more.")


def location_factor(rules: Dict, road_class: Optional[str], location: Optional[Dict], labels: Dict) -> Tuple[Decimal, Optional[str]]:
    """The multiplier for where the property is, and how it was reached: road class, width of the road in front, or zone only,
    as the rate table says; a corner plot can add its own factor (SRS PTX-FR-006, 010, 035)."""
    location, parts, factor = location or {}, [], Decimal("1")
    how = rules.get("locationMethod", "ROAD_CLASS")
    if how == "ROAD_CLASS" and road_class:
        pct = dec((rules.get("roadClassFactorPercent") or {}).get(road_class, 100))
        if pct != 100:
            factor *= pct / Decimal("100")
            parts.append(f"{labels.get(road_class, road_class)} x {pct / Decimal('100')}")
    elif how == "ROAD_WIDTH" and location.get("widthFt"):
        width = dec(location["widthFt"])
        band = next((b for b in rules.get("roadWidthBands") or [] if width >= dec(b.get("fromFt", 0)) and (b.get("toFt") is None or width < dec(b["toFt"]))), None)
        if band is not None and dec(band["percent"]) != 100:
            factor *= dec(band["percent"]) / Decimal("100")
            parts.append(f"road {width.normalize():f} ft wide x {dec(band['percent']) / Decimal('100')}")
    corner = dec(rules.get("cornerPlotFactorPercent", 100))
    if how != "NONE" and location.get("corner") and corner != 100:
        factor *= corner / Decimal("100")
        parts.append(f"corner plot x {corner / Decimal('100')}")
    return factor, ", ".join(parts) or None


def applied_reliefs(reliefs: Sequence[Dict], rule: Optional[Dict]) -> List[Tuple[Dict, Decimal]]:
    """Which exemptions, concessions and rebates count, and for how many percent (SRS PTX-FR-015). HIGHEST: only the best one.
    ADD: together, but not above `maxPercent` unless a single one is worth more by itself."""
    reliefs = sorted((r for r in reliefs if dec(r.get("percent", 0)) > 0), key=lambda r: -dec(r["percent"]))
    if not reliefs:
        return []
    best = min(dec(reliefs[0]["percent"]), Decimal("100"))
    if (rule or {}).get("combine", "HIGHEST") != "ADD":
        return [(reliefs[0], best)]
    left = max(best, min(dec((rule or {}).get("maxPercent", 100)), Decimal("100")))
    out = []
    for r in reliefs:
        take = min(dec(r["percent"]), left)
        if take > 0:
            out.append((r, take))
            left -= take
    return out


def scale_tax(calc: Dict, target: Decimal, line: Dict, step: str) -> Dict:
    """Brings the year's tax to `target`, spread over its parts in proportion, and says so on the sheet."""
    full, target = money(calc["annualTax"]), money(target)
    names = list(calc["components"])
    parts = {k: money(money(calc["components"][k]) * target / full) for k in names}
    parts[names[0]] = money(parts[names[0]] + target - sum(parts.values(), Decimal("0")))
    sheet = dict(calc["sheet"])
    sheet["lines"] = [*sheet["lines"], {**line, "fullTax": float(full), "annualTax": float(target), "factor": float(target / full)}]
    sheet["steps"] = [*sheet["steps"], step]
    sheet.update({"annualTax": float(target), "components": {k: float(v) for k, v in parts.items()}})
    return {**calc, "annualTax": target, "components": parts, "sheet": sheet}


def _uses(sheet: Dict) -> List[Tuple]:
    return sorted((str(x.get("floorNo")), x.get("usageCode") or "", x.get("occupancy") or "", x.get("portion") or "", x.get("rooftopType") or "",
                   bool(x.get("declaredAccommodation"))) for x in sheet.get("lines", []) if x.get("kind") in ("FLOOR", "ROOFTOP", "VACANT_LAND"))


def explain_change(before: Optional[Dict], after: Dict) -> List[str]:
    """What is different between two calculation sheets, in sentences for the owner's notice (SRS PTX-FR-011)."""
    if not before:
        return []

    def rows(sheet: Dict) -> Dict[Tuple, Dict]:
        out: Dict[Tuple, Dict] = {}
        for x in sheet.get("lines", []):
            if x.get("kind") in ("FLOOR", "ROOFTOP", "VACANT_LAND"):
                key = (x["kind"], x.get("floorNo"), x.get("usageCode"), x.get("rooftopType"), bool(x.get("declaredAccommodation")))
                row = out.setdefault(key, {**x, "area": Decimal("0"), "sum": Decimal("0")})
                row["area"] += dec(x.get("builtupSqft", x.get("siteAreaSqyd", 0)))
                row["sum"] += dec(x.get("tax", 0))
        return out

    def name(x: Dict) -> str:
        if x["kind"] == "VACANT_LAND":
            return "Vacant land"
        floor = "Ground floor" if x.get("floorNo") == 0 else f"Floor {x.get('floorNo')}"
        return f"{floor}, {x.get('installation') or x.get('usage')}" + (" (guest accommodation)" if x.get("declaredAccommodation") else "")

    old, new, out = rows(before), rows(after), []
    for key in sorted(set(old) | set(new), key=str):
        a, b = old.get(key), new.get(key)
        if a is None:
            out.append(f"{name(b)}: {b['area'].normalize():f} sq ft added, Rs {money(b['sum'])} a year.")
        elif b is None:
            out.append(f"{name(a)}: {a['area'].normalize():f} sq ft no longer charged, Rs {money(a['sum'])} a year less.")
        elif a["area"] != b["area"]:
            out.append(f"{name(b)}: {a['area'].normalize():f} is now {b['area'].normalize():f} {'sq yd' if b['kind'] == 'VACANT_LAND' else 'sq ft'}.")
        elif a.get("occupancy") != b.get("occupancy"):
            out.append(f"{name(b)}: now {'let out' if b.get('occupancy') == 'TENANT' else 'used by the owner'}.")
    if before.get("rateTableId") != after.get("rateTableId"):
        out.append("The city's rates changed" + (f" (order {after['orderReference']})" if after.get("orderReference") else "") + ".")
    if before.get("locationText") != after.get("locationText"):
        out.append(f"Road and location: {after.get('locationText') or 'no longer changes the value'}" + (f" (it was {before['locationText']})" if before.get("locationText") else "") + ".")
    if before.get("rateZone") != after.get("rateZone"):
        out.append(f"The property is now in rate zone {after.get('rateZone')}.")

    def extras(sheet: Dict) -> Dict[str, str]:
        text = {"EXEMPTION": lambda x: f"{x.get('name') or x.get('code')} ({x.get('percent'):g}% off)", "SETBACK": lambda x: "setback penalty",
                "RAINWATER": lambda x: "rainwater harvesting penalty", "REVISION_LIMIT": lambda x: "limit on the general revision"}
        return {f"{x['kind']}{x.get('code') or ''}{x.get('percent') or ''}": text[x["kind"]](x) for x in sheet.get("lines", []) if x.get("kind") in text}

    a, b = extras(before), extras(after)
    out += [f"Now applied: {b[k]}." for k in b if k not in a] + [f"No longer applied: {a[k]}." for k in a if k not in b]
    return out


def limit_revision(calc: Dict, before: Optional[Dict], old_tax, limits: Optional[Dict]) -> Dict:
    """A general revision may raise or lower a bill only within the notified limits, unless its use or occupancy changed (SRS PTX-FR-012).
    `before` is the calculation sheet in force until now."""
    old, new = money(old_tax or 0), money(calc["annualTax"])
    if not limits or old <= 0 or new <= 0 or before is None or _uses(before) != _uses(calc["sheet"]):
        return calc
    up, down = limits.get("maxIncreasePercent"), limits.get("maxDecreasePercent")
    if up is not None and new > money(old * (100 + dec(up)) / 100):
        pct, target, way = dec(up), money(old * (100 + dec(up)) / 100), "INCREASE"
    elif down is not None and new < money(old * (100 - dec(down)) / 100):
        pct, target, way = dec(down), money(old * (100 - dec(down)) / 100), "DECREASE"
    else:
        return calc
    return scale_tax(calc, target, {"kind": "REVISION_LIMIT", "direction": way, "percent": float(pct), "previousTax": float(old)},
                     f"The new rates give Rs {new}. A revision may {'raise' if way == 'INCREASE' else 'lower'} a bill by at most {pct.normalize():f}% "
                     f"of the earlier Rs {old}, so the tax is Rs {target}.")


def carry_limit(calc: Dict, before: Dict) -> Dict:
    """Keeps a revision's limit when something else about the property changes under the same rate table and the same use."""
    line = next((x for x in before.get("lines", []) if x.get("kind") == "REVISION_LIMIT"), None)
    if line is None or before.get("rateTableId") != calc["sheet"].get("rateTableId") or _uses(before) != _uses(calc["sheet"]) or calc["annualTax"] <= 0:
        return calc
    target = money(money(calc["annualTax"]) * dec(line["annualTax"]) / dec(line["fullTax"]))
    return scale_tax(calc, target, {k: line[k] for k in ("kind", "direction", "percent", "previousTax")},
                     f"The limit on the last general revision still applies, so the tax is Rs {target}.")


def rate_zone(rules: Dict, ward_number: Optional[int], locality_code: Optional[str]) -> str:
    zones = rules["rateZones"]
    if locality_code and locality_code in zones.get("byLocalityCode", {}):
        return zones["byLocalityCode"][locality_code]
    if ward_number is not None and str(ward_number) in zones.get("byWardNumber", {}):
        return zones["byWardNumber"][str(ward_number)]
    return zones["default"]


def _depreciation(rules: Dict, age: int) -> Decimal:
    for band in rules["depreciation"]:
        if age >= int(band.get("fromAge", 0)) and (band.get("toAge") is None or age <= int(band["toAge"])):
            return dec(band.get("percent", 0))
    return Decimal("0")


def compute_annual_tax(*, rules: Dict, property_type: str, site_area_sqyd, construction_year: Optional[int],
                       floors: Sequence[Dict], ward_number: Optional[int], locality_code: Optional[str],
                       as_of: datetime.date, exemption: Optional[Dict] = None, labels: Optional[Dict] = None,
                       road_class: Optional[str] = None, setback: Optional[Dict] = None, charge_setback: bool = True,
                       location: Optional[Dict] = None, reliefs: Sequence[Dict] = (), relief_rule: Optional[Dict] = None,
                       rainwater_penalty_percent=0) -> Dict:
    """
    Works out the annual tax and the calculation sheet shown to officer and owner (PT-10, PT-11, PT-20).
    floors: [{"floorNo", "usageCode", "constructionCode", "builtupSqft", "occupancy", "portion", "rooftopType", "declaredAccommodation"}]
      portion: FULL (default), PART (part of a floor used differently, PT-31), COMMON (share of an apartment's common areas, PT-07)
               or ROOFTOP (tower, hoarding or other installation on the roof, PT-31).
      declaredAccommodation: the owner declares guest / paying-guest / lodging use of this area (PT-33).
    road_class: code of the road the property is on; scales the rental value (PT-32).
    setback: {"approvedFt", "measuredFt"} from the inspection; a shortfall adds a penalty (PT-12), but only once a show-cause notice
      has been answered and decided: until then charge_setback is False and the sheet only says what may follow (SRS PTX-FR-014).
    exemption: {"code", "percent", "nameEn"} or None. labels: code -> English name for the sheet.
    location: {"widthFt", "corner"} of the road in front. reliefs: concessions, scheme benefits and rebates in force, shaped like
      `exemption` with a "kind"; `relief_rule` says how they combine. rainwater_penalty_percent: extra tax where rainwater harvesting
      is required and missing, once a show-cause notice about it was decided.
    """
    labels = labels or {}
    zone = rate_zone(rules, ward_number, locality_code)
    method = method_of(rules)
    road_factor, road_text = location_factor(rules, road_class, location, labels)
    lines: List[Dict] = []
    steps: List[str] = []
    tax = Decimal("0.00")
    tax_component = "PROPERTY_TAX"

    if property_type == "VACANT_LAND":
        rate = rules["vacantLandRatePerSqydPerYear"].get(zone)
        if rate is None:
            raise ValueError(f"No vacant land rate is set for rate zone {zone}.")
        area = dec(site_area_sqyd)
        if area <= 0:
            raise ValueError("Site area is needed to assess vacant land.")
        tax = money(area * dec(rate) * road_factor)
        tax_component = "VACANT_LAND_TAX"
        lines.append({"kind": "VACANT_LAND", "siteAreaSqyd": float(area), "ratePerSqydPerYear": float(dec(rate)), "roadFactor": float(road_factor), "tax": float(tax)})
        steps.append(f"Vacant land: {area} sq yd x Rs {dec(rate)} per sq yd per year"
                     + (f" x {road_factor} ({road_text})" if road_factor != 1 else "") + f" = Rs {tax}.")
    else:
        if not floors:
            raise ValueError("Add at least one floor with its built-up area and use.")
        age = max(0, as_of.year - int(construction_year)) if construction_year else 0
        dep = _depreciation(rules, age)
        residential_arv = Decimal("0")
        floor_rows = []
        for f in floors:
            portion = f.get("portion") or "FULL"
            area = dec(f["builtupSqft"])
            where = f"Floor {f.get('floorNo')}"
            segment = {k: f[k] for k in ("segmentNo", "occupant") if f.get(k)}  # its own line on the bill (SRS PTX-FR-034)
            if area <= 0:
                raise ValueError(f"{where}: area must be more than zero.")
            if portion == "ROOFTOP":
                spec = (rules.get("rooftopInstallations") or {}).get(f.get("rooftopType") or "")
                if spec is None:
                    raise ValueError(f"{where}: no rate is set for rooftop installation '{f.get('rooftopType')}'.")
                use = spec.get("usageCode", "COMMERCIAL")
                if use not in rules[method["rates"]]:
                    raise ValueError(f"No tax rate is set for use {use}.")
                if spec.get("annualTaxPerInstallation") is not None:  # a fixed yearly tax, whatever its area (SRS PTX-FR-034)
                    fixed = money(spec["annualTaxPerInstallation"])
                    floor_rows.append({
                        "kind": "ROOFTOP", "chargedBy": "INSTALLATION", "floorNo": f.get("floorNo"), "usageCode": use, "usage": labels.get(use, use),
                        "rooftopType": f.get("rooftopType"), "installation": spec.get("labelEn", f.get("rooftopType")), "builtupSqft": float(area),
                        "tax": float(fixed), "occupancy": "OWNER", "construction": "-", **segment,
                    })
                    continue
                mrv, rate_pct = dec(spec["monthlyRatePerSqft"]), dec(rules[method["rates"]][use])
                gross = money(area * mrv * 12 * road_factor)
                floor_tax = money(gross * rate_pct / Decimal("100"))
                floor_rows.append({
                    "kind": "ROOFTOP", "floorNo": f.get("floorNo"), "usageCode": use, "usage": labels.get(use, use),
                    "rooftopType": f.get("rooftopType"), "installation": spec.get("labelEn", f.get("rooftopType")),
                    "builtupSqft": float(area), "monthlyRatePerSqft": float(mrv), "roadFactor": float(road_factor),
                    "grossArv": float(gross), "netArv": float(gross), "depreciationPercent": 0.0, "taxRatePercent": float(rate_pct), "tax": float(floor_tax),
                    "occupancy": "OWNER", "occupancyFactor": 1.0, "construction": "-", **segment,
                })
                continue
            use, ctype = f["usageCode"], f["constructionCode"]
            accommodation = bool(f.get("declaredAccommodation"))
            factor_pct = Decimal("100")
            if accommodation:
                acc = rules.get("accommodation") or {}
                use, factor_pct = acc.get("usageCode", "COMMERCIAL"), dec(acc.get("rateFactorPercent", 100))
            try:
                mrv = dec(rules[method["values"]][zone][use][ctype])
            except KeyError:
                raise ValueError(f"No {method['label'].lower()} is set for rate zone {zone}, use {use}, construction {ctype}.")
            mrv = money(mrv * factor_pct / Decimal("100")) if factor_pct != 100 else mrv
            occ = dec(rules["occupancyFactor"].get(f.get("occupancy", "OWNER"), 1))
            if use not in rules[method["rates"]]:
                raise ValueError(f"No tax rate is set for use {use}.")
            rate_pct = dec(rules[method["rates"]][use])
            gross = money(area * mrv * method["times"] * occ * road_factor)
            net = money(gross * (Decimal("100") - dep) / Decimal("100"))
            floor_tax = money(net * rate_pct / Decimal("100"))
            if use == "RESIDENTIAL":
                residential_arv += net
            floor_rows.append({
                **segment, "kind": "FLOOR", "floorNo": f.get("floorNo"), "usageCode": use, "usage": labels.get(use, use), "portion": portion,
                "declaredAccommodation": accommodation, "constructionCode": ctype, "construction": labels.get(ctype, ctype),
                "occupancy": f.get("occupancy", "OWNER"), "builtupSqft": float(area), "monthlyRatePerSqft": float(mrv),
                "occupancyFactor": float(occ), "roadFactor": float(road_factor), "grossArv": float(gross), "depreciationPercent": float(dep),
                "netArv": float(net), "taxRatePercent": float(rate_pct), "tax": float(floor_tax),
            })
        exempt_limit = dec(rules.get("residentialExemptUptoArv", 0))
        small_home = exempt_limit > 0 and Decimal("0") < residential_arv <= exempt_limit
        for row in floor_rows:
            if small_home and row["usageCode"] == "RESIDENTIAL":
                row["tax"] = 0.0
                row["note"] = f"Residential {method['name']} Rs {residential_arv} is within the small-home limit of Rs {exempt_limit}: no property tax."
            tax += dec(row["tax"])
        tax = money(tax)
        lines.extend(floor_rows)
        steps.append(f"Rate zone {zone}. Building age {age} years, so {dep}% depreciation.")
        if road_factor != 1:
            steps.append(f"Road and location: {road_text}, so values x {road_factor}.")
        for row in floor_rows:
            road = f" x {row['roadFactor']} (road)" if row.get("roadFactor", 1) != 1 else ""
            if row.get("chargedBy") == "INSTALLATION":
                steps.append(f"Rooftop {row['installation']}: a fixed Rs {row['tax']} a year.")
                continue
            if row["kind"] == "ROOFTOP":
                steps.append(f"Rooftop {row['installation']} ({row['builtupSqft']} sq ft): x Rs {row['monthlyRatePerSqft']} x 12 months{road} "
                             f"= ARV Rs {row['grossArv']}; x {row['taxRatePercent']}% = Rs {row['tax']}.")
                continue
            no = row["floorNo"]
            label = {"PART": f"Part of floor {no}", "COMMON": f"Share of common areas (floor {no})"}.get(row["portion"], f"Floor {no}")
            if row["declaredAccommodation"]:
                label = f"Guest accommodation declared on floor {no}"
            steps.append(
                f"{label} ({row['usage']}, {row['construction']}, {row['occupancy'].lower()}): "
                f"{row['builtupSqft']} sq ft x Rs {row['monthlyRatePerSqft']} {method['unit']}x {row['occupancyFactor']}{road} "
                f"= Rs {row['grossArv']}; less {row['depreciationPercent']}% = {method['name']} Rs {row['netArv']}; "
                f"x {row['taxRatePercent']}% = Rs {row['tax']}.")
        if small_home:
            steps.append(f"Small home: residential {method['name']} within Rs {exempt_limit}, so no property tax on the residential part.")

    before_reliefs = tax
    claimed = [r for r in ([{**exemption, "kind": "EXEMPTION"}] if exemption else []) + list(reliefs) if dec(r.get("percent", 0)) > 0]
    counted = applied_reliefs(claimed, relief_rule)
    for r, pct in counted:
        relief = min(money(before_reliefs * pct / Decimal("100")), tax)
        tax = money(tax - relief)
        what = {"EXEMPTION": "Exemption", "CONCESSION": "Concession", "SCHEME": "Scheme benefit", "RAINWATER": "Rainwater harvesting rebate"}.get(r["kind"], "Relief")
        lines.append({"kind": "EXEMPTION", "reliefKind": r["kind"], "code": r.get("code"), "name": r.get("nameEn"),
                      "percent": float(pct), "relief": float(relief)})
        steps.append(f"{what} '{r.get('nameEn', r.get('code'))}': {pct}% off, saves Rs {relief}.")
    if len(counted) < len(claimed):
        left_out = [str(r.get("nameEn") or r.get("code")) for r in claimed if all(r is not c for c, _ in counted)]
        steps.append(f"Not added: {', '.join(left_out)}. " + ("Only the highest relief counts." if (relief_rule or {}).get("combine", "HIGHEST") != "ADD"
                                                              else "The most that reliefs can add up to is already reached."))

    minimum = money(rules.get("minimumAnnualTax", 0))
    if Decimal("0") < tax < minimum:
        lines.append({"kind": "MINIMUM", "minimum": float(minimum), "topUp": float(money(minimum - tax))})
        steps.append(f"Raised to the minimum annual tax of Rs {minimum}.")
        tax = minimum

    components: Dict[str, Decimal] = {tax_component: tax}
    rule = rules.get("setbackPenalty")
    if rule and setback and setback.get("approvedFt") is not None and setback.get("measuredFt") is not None and tax > 0:
        approved, measured, tolerance = dec(setback["approvedFt"]), dec(setback["measuredFt"]), dec(rule.get("toleranceFt", 0))
        shortfall = approved - measured
        if shortfall > tolerance:
            penalty = money(tax * dec(rule.get("percentOfTax", 0)) / Decimal("100"))
            if penalty > 0 and not charge_setback:
                lines.append({"kind": "SETBACK_NOTICE", "approvedFt": float(approved), "measuredFt": float(measured), "shortfallFt": float(shortfall),
                              "percentOfTax": float(dec(rule.get("percentOfTax", 0))), "amount": float(penalty)})
                steps.append(f"Setback: approved {approved} ft, measured {measured} ft (short by {shortfall} ft). Not charged now: a penalty of "
                             f"{dec(rule.get('percentOfTax', 0))}% (Rs {penalty} a year) can follow only after a show-cause notice and hearing.")
            elif penalty > 0:
                components["SETBACK_PENALTY"] = penalty
                lines.append({"kind": "SETBACK", "approvedFt": float(approved), "measuredFt": float(measured), "shortfallFt": float(shortfall),
                              "toleranceFt": float(tolerance), "percentOfTax": float(dec(rule.get("percentOfTax", 0))), "amount": float(penalty)})
                steps.append(f"Setback: approved {approved} ft, measured {measured} ft (short by {shortfall} ft, tolerance {tolerance} ft): "
                             f"penalty {dec(rule.get('percentOfTax', 0))}% of Rs {tax} = Rs {penalty} a year until the building is regularised.")
    water = dec(rainwater_penalty_percent or 0)
    if water > 0 and tax > 0:
        penalty = money(tax * water / Decimal("100"))
        components["RAINWATER_PENALTY"] = penalty
        lines.append({"kind": "RAINWATER", "percentOfTax": float(water), "amount": float(penalty)})
        steps.append(f"No rainwater harvesting certificate: {water}% of Rs {tax} = Rs {penalty} a year until one is received.")
    for c in rules["cess"]:
        amount = money(tax * dec(c["percentOfTax"]) / Decimal("100"))
        components[c["code"]] = amount
        lines.append({"kind": "CESS", "code": c["code"], "name": c.get("labelEn", c["code"]),
                      "percentOfTax": float(dec(c["percentOfTax"])), "amount": float(amount)})
        steps.append(f"{c.get('labelEn', c['code'])}: {dec(c['percentOfTax'])}% of Rs {tax} = Rs {amount}.")
    annual = money(sum(components.values(), Decimal("0")))
    steps.append(f"Total tax for the year: Rs {annual}.")
    return {
        "rateZone": zone,
        "annualTax": annual,
        "components": components,
        "sheet": {"method": rules.get("method", "ARV"), "methodLabel": method["label"], "valueName": method["name"], "locationText": road_text,
                  "lines": lines, "steps": steps, "rateZone": zone, "annualTax": float(annual),
                  "components": {k: float(v) for k, v in components.items()}},
    }


# ------------------------------------------------------------------------------------------------
# Payments, dues and ageing
# ------------------------------------------------------------------------------------------------

def allocate_payment(amount: Decimal, balances: Dict[str, Decimal], order: Sequence[str]) -> Dict[str, Decimal]:
    """Splits a payment over dues buckets in the configured order (PT-33); the rest is held as ADVANCE."""
    remaining = money(amount)
    if remaining <= 0:
        raise ValueError("Payment amount must be more than zero.")
    if sorted(order) != sorted(DUES_BUCKETS):
        raise ValueError(f"Payment order must list each of {', '.join(DUES_BUCKETS)} exactly once.")
    applied: Dict[str, Decimal] = {}
    for bucket in order:
        due = money(balances.get(bucket, 0))
        if due <= 0 or remaining <= 0:
            continue
        take = min(due, remaining)
        applied[bucket] = take
        remaining = money(remaining - take)
    if remaining > 0:
        applied["ADVANCE"] = remaining
    return applied


def age_outstanding(principal: Decimal, demands: Sequence[Dict], opening_date: Optional[datetime.date],
                    as_of: datetime.date) -> List[Dict]:
    """
    Spreads unpaid principal (arrears + current) over demands, newest first, since payments clear older dues
    first. demands: [{"id","demandNo","period","dueDate","amount"}] newest first. Anything older than every
    demand is the migrated opening arrear, aged from the date it was taken on.
    """
    remaining = money(principal)
    rows: List[Dict] = []
    for d in demands:
        if remaining <= 0:
            break
        part = min(money(d["amount"]), remaining)
        if part > 0:
            rows.append({"demandId": d["id"], "demandNo": d["demandNo"], "period": d["period"], "dueDate": d["dueDate"],
                         "unpaid": part, "ageDays": max(0, (as_of - d["dueDate"]).days)})
            remaining = money(remaining - part)
    if remaining > 0:
        age = max(0, (as_of - opening_date).days) if opening_date else max((r["ageDays"] for r in rows), default=0)
        rows.append({"demandId": None, "demandNo": "OPENING-ARREAR", "period": None, "dueDate": opening_date,
                     "unpaid": remaining, "ageDays": age})
    return rows


def band_for(age_days: int, bands: Sequence[Dict]) -> str:
    """bands: [{"label": "Under 1 year", "maxDays": 365}, ..., {"label": "Over 3 years", "maxDays": None}]"""
    for b in bands:
        if b.get("maxDays") is None or age_days <= int(b["maxDays"]):
            return b["label"]
    return bands[-1]["label"]


def payment_status(bal: Dict[str, Decimal]) -> str:
    older = money(bal.get("ARREAR", 0)) + money(bal.get("PENALTY", 0)) + money(bal.get("FEE", 0))
    if older > 0:
        return "ARREARS"
    if money(bal.get("CURRENT", 0)) > 0:
        return "DUE"
    return "PAID"


# ------------------------------------------------------------------------------------------------
# Misc
# ------------------------------------------------------------------------------------------------

def document_code(doc_type: str, number: str, amount) -> str:
    """Short code printed in the QR so anyone can check a receipt, notice or certificate is genuine (SRS 3.1.1)."""
    msg = f"PTX|{doc_type}|{number}|{money(amount)}".encode("utf-8")
    return hmac.new(_DOC_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:12].upper()


def hash_aadhaar(aadhaar: str) -> Tuple[str, str]:
    """(salted hash, last 4 digits). The full number is never stored (PT-NF-21)."""
    digits = "".join(ch for ch in (aadhaar or "") if ch.isdigit())
    if len(digits) != 12:
        raise ValueError("Aadhaar number must have 12 digits.")
    return hashlib.sha256((_AADHAAR_SALT + digits).encode("utf-8")).hexdigest(), digits[-4:]


def mask_mobile(mobile: Optional[str]) -> Optional[str]:
    if not mobile:
        return mobile
    return ("*" * max(0, len(mobile) - 4)) + mobile[-4:]


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
