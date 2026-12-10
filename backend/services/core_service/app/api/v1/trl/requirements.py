"""
What an application must satisfy (TRL-T01) before a licence is issued, as rules the city sets rather than code.

A city's licensing office asks for more than a form and a fee: the premises must be in order (property tax paid up, a use the
master plan allows, a building that meets fire rules), the papers must be there (a photo ID, a photograph of the shop, the
owner's consent for a rented place, a firm's deed) and other authorities must have given their say (a Fire NOC, a food safety
registration, a pollution consent). The shipped rules follow the Municipal Corporation of Delhi's checklist as reported by its
own notices and press; the setting "requirements" holds them, so another city changes the list and not the program.

Each rule says WHEN it applies (the kind of application, the trade, the size, the tenure, the kind of business, and facts from
the property's record in Property Tax) and what it THEN requires: a registration, a paper, a check for the desk, a reason the
licensing section must decide it, or a block. One function works all of it out, so the trader sees the same list as they fill
in the form, as the application is sent, and as the desk reviews it.
"""
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from .common import get_setting
from .licensing import needed_kinds, needs_of, property_facts, registration_kinds

PAN_PATTERN = r"^[A-Z]{5}[0-9]{4}[A-Z]$"


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else [value]


def pollution_of(settings: Dict, cat) -> Optional[str]:
    """The pollution board's colour for this trade, from the city's list: its own entry first, then its fee class's."""
    board = settings.get("pollution") or {}
    return (board.get("byCategory") or {}).get(cat.code) or (board.get("byClass") or {}).get(cat.class_code)


def is_home_based(settings: Dict, cat, area: float, built: float) -> bool:
    """A home-based trade that uses no more than the allowed share of what is built, so the home need not be converted."""
    home = settings.get("homeBased") or {}
    if cat.code not in (home.get("categories") or []) or not built:
        return False
    return area <= built * float(home.get("maxSharePercent") or 0) / 100


def matches(when: Dict[str, Any], c: Dict[str, Any]) -> bool:
    """
    Whether every condition of a rule holds. A condition about the property fails when no property is known yet, so a rule that
    needs the building is not applied to a trade whose place has not been chosen; a condition the program does not understand
    never matches, rather than applying a rule on a guess.
    """
    for key, want in when.items():
        if key == "kinds":
            ok = c["kind"] in want
        elif key == "classes":
            ok = c["class_code"] in want
        elif key == "categories":
            ok = c["category_code"] in want
        elif key == "risk":
            ok = c["risk"] in want
        elif key == "general":
            ok = c["general"] is not None and c["general"] == want
        elif key == "tenure":
            ok = c["tenure"] == want
        elif key == "constitutions":
            ok = c["constitution"] is not None and c["constitution"] in want
        elif key == "constitutionsNot":
            ok = c["constitution"] is not None and c["constitution"] not in want
        elif key == "minStoreys":
            ok = c["storeys"] is not None and c["storeys"] >= want
        elif key == "minAreaSqft":
            ok = c["area"] >= want
        elif key == "minUnits":
            ok = c["units"] >= want
        elif key == "residentialOnly":
            ok = c["residential_only"] is not None and c["residential_only"] == want
        elif key == "homeBased":
            ok = c["home_based"] is not None and c["home_based"] == want
        elif key == "pollution":
            ok = c["pollution"] is not None and c["pollution"] in want
        elif key == "landUse":
            ok = c.get("land_use") is not None and c["land_use"] in want
        elif key == "onNotifiedStreet":
            ok = c.get("on_notified") is not None and c["on_notified"] == want
        elif key == "nearPlace":
            # a place of one of these kinds within this many metres: {"kinds": ["SCHOOL"], "withinM": 100}
            near = c.get("near")
            ok = near is not None and any(near.get(k) is not None and near[k] <= float(want.get("withinM") or 0) for k in want.get("kinds") or [])
        elif key == "noBuildingApproval":
            ok = c["building_approved"] is not None and (not c["building_approved"]) == want
        else:
            ok = False
        if not ok:
            return False
    return True


def _on_approximate_layer(when: Dict[str, Any], site: Optional[Dict]) -> bool:
    if not site:
        return False
    if "landUse" in when and (site.get("landUse") or {}).get("approximate"):
        return True
    if "onNotifiedStreet" in when and (site.get("road") or {}).get("approximate"):
        return True
    return "nearPlace" in when and bool(site.get("nearApproximate"))


def _rs(amount: float) -> str:
    return f"₹{int(amount):,}"


async def evaluate(db: AsyncSession, tenant_id: str, *, kind: str, cat, cls, area: float = 0, units: int = 0, tenure: Optional[str] = None,
                   constitution: Optional[str] = None, prop=None, facts: Optional[Dict] = None, site: Optional[Dict] = None) -> Dict[str, Any]:
    """
    Everything this application must satisfy, from the city's rules:
      blocks         reasons it cannot be sent at all
      desk           reasons the licensing section must decide it, so it cannot be issued at once
      registrations  what other authorities must have given, with the reason for each and the form of its number
      documents      the papers to attach, with the reason for each
      checks         notes for the desk to look at
    """
    settings = await get_setting(db, tenant_id, "requirements")
    kinds = await registration_kinds(db, tenant_id)
    if prop is not None and facts is None:
        facts = await property_facts(db, prop)
    built = float(facts["builtSqft"]) if facts else None
    c: Dict[str, Any] = {
        "kind": kind, "class_code": cat.class_code if cat else None, "category_code": cat.code if cat else None, "risk": cat.risk if cat else None,
        "general": bool(cat.is_general) if cat else None, "tenure": tenure, "constitution": constitution, "area": float(area or 0), "units": int(units or 0),
        "storeys": facts["storeys"] if facts else None,
        "residential_only": bool(facts["residentialOnly"]) if facts else None,
        "home_based": is_home_based(settings, cat, float(area or 0), built) if (cat and facts) else None,
        "pollution": pollution_of(settings, cat) if cat else None,
        "building_approved": facts["buildingApproved"] if facts else None,
        "land_use": ((site or {}).get("landUse") or {}).get("code"),
        "on_notified": (site or {}).get("onNotifiedStreet"),
        "near": (site or {}).get("near"),
    }
    blocks: List[str] = []
    desk: List[str] = []
    checks: List[Dict[str, Any]] = []
    registrations: Dict[str, Dict[str, Any]] = {}
    documents: Dict[str, Dict[str, Any]] = {}

    def add_registration(code: str, why: Optional[str], source: Optional[str]) -> None:
        meta = kinds.get(code, {})
        row = registrations.setdefault(code, {"kind": code, "name": meta.get("name", code.replace("_", " ").capitalize()), "why": [], "sources": [],
                                              "example": meta.get("example"), "pattern": meta.get("pattern"), "patternHint": meta.get("patternHint"),
                                              "hasEnd": meta.get("hasEnd", True)})
        if why and why not in row["why"]:
            row["why"].append(why)
        if source and source not in row["sources"]:
            row["sources"].append(source)

    # the property: still on the tax rolls, and its past property tax paid
    if facts is not None:
        if facts["status"] != "ACTIVE":
            blocks.append("This property is no longer in Property Tax, so a licence cannot be given for it. Choose the property as it stands now.")
        mode = (settings.get("propertyTax") or "BLOCK").upper()
        if mode != "OFF" and facts["overdue"] > 0:
            text = (f"Property tax of {_rs(facts['overdue'])} from earlier is unpaid on this property. Pay it first, then apply."
                    if tenure != "RENT" else "Property tax from earlier is unpaid on this property. Ask the owner to clear it before you apply.")
            (blocks if mode == "BLOCK" else desk).append(text)

    # the registrations set for the trade itself, by its size
    if cat is not None:
        for code in needed_kinds((await needs_of(db, tenant_id, [cat.id])).get(cat.id, []), area, units):
            add_registration(code, "Set for this trade, at this size", "The city's trade list")

    # the city's rules
    for rule in settings.get("rules") or []:
        if not matches(rule.get("when") or {}, c):
            continue
        then, why, source = rule.get("then") or {}, rule.get("why"), rule.get("source")
        for code in _as_list(then["registration"]) if "registration" in then else []:
            add_registration(code, why, source)
        if "document" in then:
            d = then["document"]
            row = documents.setdefault(d["code"], {"code": d["code"], "name": d["name"], "why": [], "sources": []})
            if why and why not in row["why"]:
                row["why"].append(why)
            if source and source not in row["sources"]:
                row["sources"].append(source)
        if "block" in then and then["block"] not in blocks:
            # a layer that is only approximate never refuses: the licensing section looks instead
            if _on_approximate_layer(rule.get("when") or {}, site):
                desk.append(f"{then['block']} The map layer this rests on is only approximate, so the licensing section checks it.")
            else:
                blocks.append(then["block"])
        if "desk" in then and then["desk"] not in desk:
            desk.append(then["desk"])
        if "check" in then:
            ck = then["check"]
            checks.append({"state": ck.get("state", "wait"), "what": ck.get("what", "Check"), "text": ck.get("text", ""), "items": []})

    return {
        "blocks": blocks, "desk": desk, "registrations": list(registrations.values()), "documents": list(documents.values()), "checks": checks,
        "facts": None if facts is None else {"storeys": facts["storeys"], "residentialOnly": facts["residentialOnly"], "homeBased": c["home_based"],
                                             "builtSqft": facts["builtSqft"], "overdue": facts["overdue"]},
    }


def business_problem(settings: Dict[str, Any], constitution: Optional[str], pan: Optional[str], gstin: Optional[str]) -> Tuple[str, Optional[str]]:
    """
    Why the kind of business, its PAN and its GST number do not fit together, or an empty string; and the PAN to keep. A PAN is
    10 characters whose fourth letter says what holds it (P a person, F a firm, C a company), so it must agree with the kind of
    business; a GST number carries the PAN in it, so the two must agree. When only a GST number is given, its PAN is the one kept.
    """
    chosen = {k["code"]: k for k in settings.get("constitutions") or []}
    if not constitution or constitution not in chosen:
        return "Choose what kind of business holds the licence.", None
    clean = re.sub(r"\s+", "", pan or "").upper() or None
    if gstin:
        inside = gstin[2:12]
        if clean and clean != inside:
            return "The GST number belongs to a different PAN from the one given.", None
        clean = clean or inside
    if clean:
        if not re.match(PAN_PATTERN, clean):
            return "A PAN has 10 characters: five letters, four digits and a letter, such as ABCPK1234F.", None
        letters = chosen[constitution].get("pan") or []
        if letters and clean[3] not in letters:
            return (f"This PAN is for another kind of business: its fourth letter is {clean[3]}, and for {chosen[constitution]['name'].lower()} "
                    f"it is {' or '.join(letters)}."), None
    return "", clean


def documents_missing(required: List[Dict[str, Any]], given: List[Dict[str, Any]]) -> List[str]:
    """The names of the required papers that have not been attached, by the code each attachment carries."""
    have = {d.get("code") for d in given if d.get("code")}
    return [r["name"] for r in required if r["code"] not in have]
