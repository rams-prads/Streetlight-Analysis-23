"""
Applying for, deciding and issuing a licence (TRL-T01 to T04, T16, T17, T19, T21): what the licensing desk and the trader's
portal share. A general trade pays and gets its licence at once, on self-certification; other trades wait with the desk
for the service time and are issued when the approved fee is paid. Every payment is a receipt and two ledger entries
(the fee billed and the fee paid, on the day it is paid), which Finance posts (I-09). An application nobody pays for never
sits in the books as money owed.
"""
import datetime
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, local_day, today
from app.core.ptx_calc import document_code
from app.core.trl_calc import (
    FeeError, concession_applies, licence_year_of, registration_needed, temporary_days, temporary_fee, udyam_problem, work_out,
    working_json, year_end, year_label, year_start,
)
from app.db.models import Tenant, Ward
from app.db.trl_models import (
    TrlApplication, TrlApplicationNote, TrlCategoryNeed, TrlChangeRequest, TrlCitizenLink, TrlEstablishment, TrlFeeSchedule, TrlLedger,
    TrlLicenceYear, TrlReceipt, TrlRegistration, TrlTradeCategory, TrlTradeClass, TrlBusinessProfile)

from app.db.trl_more_models import TrlEnterprise
from .common import DEFAULT_SETTINGS, account_head, get_setting, gst_on_fee, new_receipt_no, new_temporary_no, next_number, person_label
from .fees import schedule_on

KIND_TEXT = {"NEW": "New licence", "PART_AREA": "Part of a building", "TEMPORARY": "Temporary licence",
             "CHANGE": "Change of trade, area or owner", "SHIFT": "Shifting to new premises", "SURRENDER": "Surrender and closure"}
CHANGE_KINDS = ("CHANGE", "SHIFT", "SURRENDER")
STATUS_TEXT = {"PAYMENT_DUE": "Fee to pay", "WITH_DESK": "With the desk", "RETURNED": "Sent back", "REJECTED": "Rejected",
               "ISSUED": "Licence issued"}
PAY_MODES = {"UPI": "by UPI", "CARD": "by card", "NETBANKING": "by net banking", "CASH": "in cash at the counter"}
CHECK_STATES = ("ok", "wait", "bad", "na", "info")


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


def _rs(amount: Any) -> str:
    return f"₹{int(Decimal(str(amount or 0))):,}"


def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


# ------------------------------------------------------------------------------------------------
# Trades and what they need
# ------------------------------------------------------------------------------------------------

async def registration_kinds(db: AsyncSession, tenant_id: str) -> Dict[str, Dict]:
    kinds = {k["code"]: k for k in await get_setting(db, tenant_id, "registrationKinds")}
    # a kind added since the city stored its own list
    return {**{k["code"]: k for k in DEFAULT_SETTINGS["registrationKinds"] if k["code"] == "HAZARDOUS_WASTE"}, **kinds}


#: The registration kind that holds a business's GST number.
GST = "GST"


def clean_gstin(value: Optional[str]) -> str:
    """A GST number as the certificate prints it: capitals, no spaces."""
    return re.sub(r"\s+", "", value or "").upper()


async def city_gst_state(db: AsyncSession, tenant_id: str) -> Optional[str]:
    """The two-digit state code of the city's own GST registration, from Finance's GST set-up, when it has one."""
    from app.api.v1.fin.common import get_setting as fin_setting
    try:
        gstin = clean_gstin((await fin_setting(db, tenant_id, "gst.setup") or {}).get("gstin"))
    except KeyError:
        return None
    return gstin[:2] if len(gstin) == 15 else None


async def gstin_problem_here(db: AsyncSession, tenant_id: str, gstin: str) -> str:
    """
    Why this GST number cannot belong to a business trading in this city, or an empty string: its shape and check character,
    and its state, which must be the city's own. The GST network itself is not asked.
    """
    from app.core.fin_calc import gstin_problem
    problem = gstin_problem(gstin)
    if problem:
        return problem.replace("a GSTIN", "a GST number").replace("The GSTIN", "The GST number").replace("of the GSTIN", "of the GST number")
    state = await city_gst_state(db, tenant_id)
    if state and gstin[:2] != state:
        return (f"This GST number is registered in another state (it starts {gstin[:2]}). A business trading here has a GST number "
                f"for this state, starting {state}.")
    return ""


async def needs_of(db: AsyncSession, tenant_id: str, category_ids: List[str]) -> Dict[str, List[Dict]]:
    """category id -> the registrations it needs, with the size above which each applies."""
    out: Dict[str, List[Dict]] = {cid: [] for cid in category_ids}
    if not category_ids:
        return out
    rows = (await db.execute(select(TrlCategoryNeed).where(TrlCategoryNeed.tenant_id == tenant_id, TrlCategoryNeed.category_id.in_(category_ids))
                             .order_by(TrlCategoryNeed.kind))).scalars().all()
    for r in rows:
        out.setdefault(r.category_id, []).append({"kind": r.kind, "aboveArea": r.above_area, "aboveUnits": r.above_units})
    return out


def needed_kinds(needs: List[Dict], area: float, units: int) -> List[str]:
    return [n["kind"] for n in needs if registration_needed(n, area=area, units=units)]


async def quote_fee(db: AsyncSession, tenant_id: str, *, kind: str, cls: Optional[TrlTradeClass], area: float = 0, width: float = 0,
                    units: int = 0, msme: bool = False, temp_from: Optional[datetime.date] = None, temp_to: Optional[datetime.date] = None,
                    on: Optional[datetime.date] = None) -> Tuple[Dict, TrlFeeSchedule]:
    """The fee for a new licence on the rules in force, as a working (Decimal money) and the schedule it came from."""
    on = on or today()
    schedule = await schedule_on(db, tenant_id, on)
    if schedule is None:
        raise bad_request("No fee schedule is in force yet. The licensing section adds the council's rates first.")
    rules = loads(schedule.rules_json, {})
    try:
        if kind == "TEMPORARY":
            if not temp_from or not temp_to:
                raise FeeError("Give the first and the last day of trading.")
            w = temporary_fee(rules, temporary_days(temp_from, temp_to))
        else:
            if cls is None:
                raise FeeError("This trade has no fee class.")
            year = licence_year_of(on)
            w = work_out(rules, cls.basis, cls.code, area=area, width=width, units=units, concession=concession_applies(rules, msme, year, year))
    except FeeError as e:
        raise bad_request(str(e))
    return w, schedule


# ------------------------------------------------------------------------------------------------
# The property a trade sits in (I-27, read from Property Tax)
# ------------------------------------------------------------------------------------------------

async def find_property(db: AsyncSession, tenant_id: str, number: str):
    from app.db.ptx_models import PtxProperty
    key = (number or "").strip()
    if not key:
        return None
    return await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE",
                                                     (PtxProperty.upin == key.upper()) | (PtxProperty.old_assessment_no == key)))


def _mask_name(name: str) -> str:
    """'Venkatesh G.': enough for a tenant to know it is the right building, not the owner's full name."""
    parts = [p for p in (name or "").split() if p]
    if len(parts) < 2:
        return name
    return " ".join(parts[:-1]) + f" {parts[-1][0]}."


async def property_facts(db: AsyncSession, prop, *, masked: bool = False) -> Dict:
    from app.api.v1.ptx.common import balances, dues_summary
    from app.db.ptx_models import PtxCode, PtxFloor, PtxParty
    floors = (await db.execute(select(PtxFloor).where(PtxFloor.property_id == prop.id, PtxFloor.is_current.is_(True)))).scalars().all()
    built = int(sum(float(f.builtup_sqft or 0) for f in floors))
    usages = sorted({f.usage_code for f in floors})
    names = {c.code: c.name_en for c in (await db.execute(select(PtxCode).where(PtxCode.tenant_id == prop.tenant_id, PtxCode.list_name == "USAGE",
                                                                                  PtxCode.code.in_(usages or [""])))).scalars().all()}
    owners = list((await db.execute(select(PtxParty.full_name).where(PtxParty.property_id == prop.id, PtxParty.role == "OWNER",
                                                                      PtxParty.is_current.is_(True)))).scalars().all())
    ward = await db.get(Ward, prop.ward_id)
    dues = dues_summary(await balances(db, prop.tenant_id, prop.id))
    storeys = max((f.floor_no for f in floors if f.floor_no is not None and f.floor_no >= 0), default=-1) + 1
    return {
        "id": prop.id, "upin": prop.upin, "oldAssessmentNo": prop.old_assessment_no, "doorNo": prop.door_no, "address": prop.address,
        "ward": {"id": ward.id, "number": ward.ward_number, "name": ward.ward_name} if ward else None,
        "builtSqft": built, "usage": [names.get(u, u.capitalize()) for u in usages], "residentialOnly": usages == ["RESIDENTIAL"],
        "owners": [_mask_name(o) for o in owners] if masked else owners, "totalDue": float(dues["totalDue"]),
        # what the rules in "requirements" look at: the uses and storeys built, past dues (arrears, interest and fees, not the
        # year's demand), and whether a building permission or occupancy certificate is recorded
        "usageCodes": usages, "storeys": storeys, "status": prop.status, "overdue": round(dues["arrears"] + dues["interest"] + dues["fees"], 2),
        "buildingApproved": bool(prop.building_permission_no or prop.occupancy_certificate_no),
    }


def road_from_address(prop) -> str:
    """The road part of a property's address: the first part that is not the door number."""
    for part in (prop.address or "").split(","):
        text = part.strip()
        # "H.No 3-8-45" and "Plot 45" are the door, not the road
        if text and text != (prop.door_no or "") and not text[0].isdigit() and not re.match(r"^(H\.?\s*No|D\.?\s*No|Plot)\b", text, re.I):
            return text[:150]
    return ""


# ------------------------------------------------------------------------------------------------
# Checks against other records, for the desk
# ------------------------------------------------------------------------------------------------

def _check(state: str, what: str, text: str, items: Optional[List[str]] = None) -> Dict:
    return {"state": state, "what": what, "text": text, "items": items or []}


FIRE_NOC = "FIRE_NOC"


async def fire_of(db: AsyncSession, app: TrlApplication, number: Optional[str]) -> Dict[str, Any]:
    """What the Fire NOC register has on the number given with this application, and on its place."""
    from app.api.v1.fnc import fire_state
    from app.db.ptx_models import PtxProperty
    upin = await db.scalar(select(PtxProperty.upin).where(PtxProperty.id == app.ptx_property_id)) if app.ptx_property_id else None
    return await fire_state(db, app.tenant_id, number, upin=upin, licence_no=app.licence_no)


async def _fire_check(db: AsyncSession, app: TrlApplication, reg: Optional[TrlRegistration], name: str, why: str, needed: bool, ends: datetime.date) -> Dict:
    """The Fire NOC against the fire cell's own register (I-04). A number it does not have is matched with the copy, as before."""
    x = await fire_of(db, app, reg.number if reg else None)
    instead = f" The register has {x['newer']} in force for this property." if x["newer"] else ""
    if reg is None and x["state"] != "SEALED":
        return _check("wait" if instead else "bad", name, (f"Needed ({why[:1].lower() + why[1:]}), and not given." if why else "Needed for this trade at this size, and not given.") + instead)
    if x["state"] == "UNKNOWN":
        ended = reg.valid_to is not None and reg.valid_to < today()
        valid = f", {'ended' if ended else 'valid to'} {_day(reg.valid_to)}" if reg.valid_to else ""
        return _check("bad" if ended else "wait" if needed else "info", name, f"{reg.number}{valid}. The city's Fire NOC register does not have this number, so match it with the copy.{instead}" + ("" if needed else " Not needed for this trade; kept with the licence."))
    if x["state"] == "VALID":
        soon = x["validUntil"] is not None and x["validUntil"] < ends
        return _check("wait" if soon else "ok", name, x["why"] + (": it ends before the licence year does. A reminder goes before it ends." if soon else "."))
    return _check("bad", name, x["why"] + "." + instead)


async def checks_for(db: AsyncSession, app: TrlApplication, cat: Optional[TrlTradeCategory], cls: Optional[TrlTradeClass]) -> List[Dict]:
    """What Property Tax, other authorities and the licence register say about this application, marked Clear or Look at this."""
    out: List[Dict] = []
    if app.kind in CHANGE_KINDS and app.establishment_id:
        est = await db.get(TrlEstablishment, app.establishment_id)
        if est is not None:
            ok = est.status == "IN_FORCE"
            out.append(_check("ok" if ok else "bad", "Licence", f"{est.licence_no} " + (f"in force to {_day(est.valid_to)}." if ok else
                                                                                       f"is {est.status.replace('_', ' ').lower()}.")))
    if app.kind == "TEMPORARY":
        out.append(_check("na", "Property", f"An open place: {app.place_note or 'not named'}. A temporary stall needs no property tax record."))
    elif app.ptx_property_id:
        from app.db.ptx_models import PtxProperty
        prop = await db.get(PtxProperty, app.ptx_property_id)
        if prop is None:
            out.append(_check("bad", "Property", "The property this application named is no longer in Property Tax."))
        else:
            f = await property_facts(db, prop)
            owners = ", ".join(f["owners"]) or "no owner on record"
            text = f"{f['upin']}, {f['address']}: owned by {owners}; {f['builtSqft']:,} sq ft built, used as {', '.join(f['usage']).lower() or 'not recorded'}."
            if app.tenure == "RENT":
                text += " Rented: the owner's consent came with the application."
            state = "ok"
            if cls is not None and cls.basis != "PER_UNIT" and f["builtSqft"] and app.area_sqft > f["builtSqft"]:
                state, text = "bad", text + f" The trade asks for {app.area_sqft:,} sq ft, more than is built."
            elif f["residentialOnly"] and (cls is None or cls.basis != "PER_UNIT"):
                state, text = "wait", text + " It is a home in Property Tax; its use is changed to commercial when the licence is issued."
            out.append(_check(state, "Property", text))
            if f["totalDue"] > 0:
                text = f"{_rs(f['totalDue'])} of property tax is due on this property."
                if app.tenure == "RENT":
                    text += " The dues are the owner's, not the trader's."
                out.append(_check("wait", "Property tax", text))
            else:
                out.append(_check("ok", "Property tax", "No property tax due."))
            others = (await db.execute(select(TrlEstablishment.name, TrlEstablishment.licence_no).where(
                TrlEstablishment.tenant_id == app.tenant_id, TrlEstablishment.ptx_property_id == prop.id, TrlEstablishment.status == "IN_FORCE",
                TrlEstablishment.id != (app.establishment_id or "")))).all()
            if others:
                out.append(_check("info", "Other licences", f"{_plural(len(others), 'licence')} in force at this property.",
                                  [f"{name}, {no}" for name, no in others]))
            else:
                out.append(_check("ok", "Other licences", "None at this property."))
    else:
        out.append(_check("wait", "Property", "Not matched to a property tax record. Check the address at the inspection."))

    if app.kind == "SURRENDER":
        return out
    # registrations from other authorities (TRL-T16, T17), and everything else the city's rules ask of this application
    kinds = await registration_kinds(db, app.tenant_id)
    from .requirements import evaluate
    from app.db.ptx_models import PtxProperty as _Prop
    rule_prop = await db.get(_Prop, app.ptx_property_id) if app.ptx_property_id else None
    profile = await db.scalar(select(TrlBusinessProfile).where(TrlBusinessProfile.application_id == app.id).limit(1))
    from . import siting
    site = await siting.site_of_property(db, app.tenant_id, rule_prop, app.road_name) if rule_prop is not None else None
    req = await evaluate(db, app.tenant_id, kind=app.kind, cat=cat, cls=cls, area=app.area_sqft, units=app.units, tenure=app.tenure,
                         constitution=profile.constitution if profile else None, prop=rule_prop, site=site)
    out.extend(await siting.desk_checks(db, app, cls, site))
    needs = [r["kind"] for r in req["registrations"]]
    why_of = {r["kind"]: "; ".join(r["why"]) for r in req["registrations"]}
    given = {r.kind: r for r in (await db.execute(select(TrlRegistration).where(TrlRegistration.application_id == app.id))).scalars().all()}
    now, ends = today(), year_end(licence_year_of(today()))
    for kind in needs + [k for k in given if k not in needs]:
        meta = kinds.get(kind, {"name": kind.replace("_", " ").capitalize(), "issuedBy": "the issuing authority"})
        reg = given.get(kind)
        if kind == FIRE_NOC and (reg is not None or kind in needs):
            out.append(await _fire_check(db, app, reg, meta["name"], why_of.get(kind, ""), kind in needs, ends))
            continue
        if kind == GST and reg is not None and kind not in needs:
            out.append(await _gst_check(db, app, reg.number, meta["name"]))
            continue
        if reg is None:
            reason = why_of.get(kind, "")
            out.append(_check("bad", meta["name"], f"Needed ({reason[:1].lower() + reason[1:]}), and not given." if reason else "Needed for this trade at this size, and not given."))
            continue
        valid = f", valid to {_day(reg.valid_to)}" if reg.valid_to else ""
        if reg.valid_to and reg.valid_to < now:
            out.append(_check("bad", meta["name"], f"{reg.number} ended on {_day(reg.valid_to)}."))
        elif reg.valid_to and reg.valid_to < ends:
            out.append(_check("wait", meta["name"], f"{reg.number}{valid}: it ends before the licence year does. A reminder goes before it ends."))
        else:
            note = "" if kind in needs else " Not needed for this trade; kept with the licence."
            out.append(_check("ok" if kind in needs else "info", meta["name"],
                              f"{reg.number}{valid}. Match it with the copy: the {meta['issuedBy'].lower()}'s register is not linked yet.{note}"))
    if not needs and app.kind != "TEMPORARY":
        out.append(_check("na", "Fire NOC", "Not needed for this trade at this size."))

    out.extend(await _rule_checks(db, app, req, profile))

    from .enterprise import desk_checks as enterprise_checks
    said = await enterprise_checks(db, app)
    out.extend(said)
    if app.is_msme and not said:
        problem = udyam_problem(app.udyam_no)
        out.append(_check("bad" if problem else "ok", "Udyam registration",
                          problem or f"{app.udyam_no}: in the right form. The Udyam portal is not linked yet."))

    if app.status in ("WITH_DESK", "RETURNED") and app.kind != "TEMPORARY":
        visit = await db.scalar(select(TrlApplicationNote).where(TrlApplicationNote.application_id == app.id, TrlApplicationNote.kind == "INSPECTION")
                                .order_by(TrlApplicationNote.created_at.desc()).limit(1))
        if visit is not None:
            out.append(_check("ok", "Inspection", f"Inspected: see the note of {_day(local_day(visit.created_at))} by {visit.author_label}."))
        else:
            out.append(_check("wait", "Inspection", "No inspection note yet."))
    return out


async def business_view(db: AsyncSession, tenant_id: str, *, application_id: Optional[str] = None, establishment_id: Optional[str] = None) -> Optional[Dict]:
    """The kind of business and PAN of an application or a trade, when they were given."""
    stmt = select(TrlBusinessProfile).where(TrlBusinessProfile.tenant_id == tenant_id)
    stmt = stmt.where(TrlBusinessProfile.establishment_id == establishment_id) if establishment_id else stmt.where(TrlBusinessProfile.application_id == application_id)
    row = await db.scalar(stmt.order_by(TrlBusinessProfile.created_at.desc()).limit(1))
    if row is None:
        return None
    names = {k["code"]: k["name"] for k in (await get_setting(db, tenant_id, "requirements")).get("constitutions") or []}
    return {"constitution": row.constitution, "name": names.get(row.constitution, row.constitution), "pan": row.pan}


async def _rule_checks(db: AsyncSession, app: TrlApplication, req: Dict, profile) -> List[Dict]:
    """What the city's rules ask of the application, as the desk sees it: conditions, why it is with the desk, the papers, the business."""
    out: List[Dict] = []
    for text in req["blocks"]:
        out.append(_check("bad", "Condition", text))
    for text in req["desk"]:
        out.append(_check("wait", "Why the desk decides", text))
    out.extend(req["checks"])
    attached = loads(app.documents_json, [])
    # an application made before the rules asked for coded papers is not marked down for lacking them
    if req["documents"] and any(d.get("code") for d in attached):
        for r in req["documents"]:
            have = [d["name"] for d in attached if d.get("code") == r["code"]]
            if have:
                out.append(_check("ok", r["name"], "Attached. Read it against the application."))
            else:
                out.append(_check("bad", r["name"], f"Not attached. {'; '.join(r['why'])}."))
    if profile is not None:
        from .common import get_setting as _gs
        names = {k["code"]: k["name"] for k in (await _gs(db, app.tenant_id, "requirements")).get("constitutions") or []}
        text = f"{names.get(profile.constitution, profile.constitution)}" + (f", PAN {profile.pan}" if profile.pan else ", no PAN given")
        out.append(_check("ok" if profile.pan else "info", "Business", text + ". Match the name with the papers; the tax department's records are not linked yet."))
    return out


async def _gst_check(db: AsyncSession, app: TrlApplication, number: str, name: str) -> Dict:
    """The business's GST number: in the right form for this state, and which other licences carry the same number."""
    problem = await gstin_problem_here(db, app.tenant_id, number)
    if problem:
        return _check("bad", name, f"{number}: {problem}")
    others = (await db.execute(
        select(TrlEstablishment.name, TrlEstablishment.licence_no).join(TrlRegistration, TrlRegistration.establishment_id == TrlEstablishment.id)
        .where(TrlRegistration.tenant_id == app.tenant_id, TrlRegistration.kind == GST, TrlRegistration.number == number,
               TrlEstablishment.status == "IN_FORCE", TrlEstablishment.id != (app.establishment_id or "")))).all()
    text = (f"{number}: in the right form, for PAN {number[2:12]}. The GST network is not linked yet: match the legal name with the GST "
            "certificate.")
    if others:
        return _check("info", name, text + f" The same number is on {_plural(len(others), 'other licence')}, as one business may trade in several places.",
                      [f"{n}, {no}" for n, no in others])
    return _check("ok", name, text)


# ------------------------------------------------------------------------------------------------
# An application, as the desk and the trader see it
# ------------------------------------------------------------------------------------------------

def quantity_line(working: Optional[Dict], cls_unit: Optional[str]) -> str:
    if not working:
        return ""
    q = working.get("quantity") or 0
    basis = working.get("basis")
    if basis == "TEMPORARY":
        return _plural(int(q), "day")
    if basis == "PER_UNIT":
        return _plural(int(q), cls_unit or "unit")
    return f"{int(q):,} sq ft"


def title_of(app: TrlApplication) -> str:
    if app.kind == "TEMPORARY":
        return f"{app.trade_name}, {_day(app.temp_from)} to {_day(app.temp_to)}"
    if app.kind == "SURRENDER":
        return f"{app.trade_name} is closing"
    if app.kind == "SHIFT":
        return f"{app.trade_name} moves to {app.road_name or 'a new place'}"
    return app.trade_name


def kind_text(app: TrlApplication, cat: Optional[TrlTradeCategory]) -> str:
    if app.kind == "NEW" and cat is not None:
        return f"New licence, {cat.name.lower()}"
    return KIND_TEXT.get(app.kind, app.kind)


def clock(app: TrlApplication, limit_days: int) -> Optional[Dict]:
    """The service-time clock of an application with the desk: days left (negative when late) and how much of the time is used."""
    if app.status != "WITH_DESK" or app.due_on is None:
        return None
    left = (app.due_on - today()).days
    used = (today() - app.received_on).days / max(limit_days, 1)
    return {"dueOn": app.due_on, "limitDays": limit_days, "daysLeft": left, "used": round(min(1.0, max(0.04, used)), 2),
            "state": "late" if left < 0 else "soon" if left <= 2 else "ok"}


async def limit_days_of(db: AsyncSession, app: TrlApplication, cat: Optional[TrlTradeCategory]) -> int:
    """The service time in days: the trade's own, a temporary stall's, or at least the part-of-a-building time."""
    if app.kind == "TEMPORARY":
        return int((await get_setting(db, app.tenant_id, "temporary")).get("decideDays") or 0)
    if app.kind in ("CHANGE", "SHIFT"):
        return int((await get_setting(db, app.tenant_id, "change")).get("decideDays") or 0)
    if app.kind == "SURRENDER":
        return int((await get_setting(db, app.tenant_id, "surrender")).get("decideDays") or 0)
    own = int(cat.decide_days or 0) if cat else 0
    if app.kind == "PART_AREA":
        return max(own, int((await get_setting(db, app.tenant_id, "partArea")).get("decideDays") or 0))
    if own == 0:
        # a general trade is issued at once; when the city's rules send it to the desk (a shop in a home, say), it has this time
        return int((await get_setting(db, app.tenant_id, "requirements")).get("deskDecideDays") or 0)
    return own


async def application_row(db: AsyncSession, app: TrlApplication, cat: Optional[TrlTradeCategory], cls: Optional[TrlTradeClass],
                          ward: Optional[Ward]) -> Dict:
    working = loads(app.working_json, None)
    size = quantity_line(working, cls.unit if cls else None)
    trade = cat.name if cat else (app.activity or "Temporary stall")
    return {
        "id": app.id, "applicationNo": app.application_no, "kind": app.kind, "kindText": kind_text(app, cat), "title": title_of(app),
        "line": f"{trade}, {size}" if size else trade, "applicant": app.applicant_name, "status": app.status,
        "statusText": "Done" if app.kind in CHANGE_KINDS and app.status == "ISSUED" else STATUS_TEXT.get(app.status, app.status),
        "receivedOn": app.received_on, "decidedOn": app.decided_on,
        "fee": float(app.fee or 0), "toPay": float((await due_on(db, app))["toPay"]) if app.status == "PAYMENT_DUE" else None, "licenceNo": app.licence_no, "isGeneral": bool(cat.is_general) if cat else False,
        "wardNumber": ward.ward_number if ward else None, "wardName": ward.ward_name if ward else None,
        "clock": clock(app, await limit_days_of(db, app, cat)),
    }


async def _parts(db: AsyncSession, app: TrlApplication):
    cat = await db.get(TrlTradeCategory, app.category_id) if app.category_id else None
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == app.tenant_id, TrlTradeClass.code == cat.class_code)) if cat else None
    ward = await db.get(Ward, app.ward_id)
    return cat, cls, ward


async def application_detail(db: AsyncSession, app: TrlApplication, *, for_trader: bool = False) -> Dict:
    cat, cls, ward = await _parts(db, app)
    row = await application_row(db, app, cat, cls, ward)
    schedule = await db.get(TrlFeeSchedule, app.schedule_id) if app.schedule_id else None
    kinds = await registration_kinds(db, app.tenant_id)
    regs = (await db.execute(select(TrlRegistration).where(TrlRegistration.application_id == app.id).order_by(TrlRegistration.kind))).scalars().all()
    notes = (await db.execute(select(TrlApplicationNote).where(TrlApplicationNote.application_id == app.id)
                              .order_by(TrlApplicationNote.created_at, TrlApplicationNote.id))).scalars().all()
    if for_trader:  # the trader sees their own notes and the desk's decisions, not the desk's working notes
        notes = [n for n in notes if n.kind in ("APPLICANT", "DECISION", "SYSTEM")]
    where = [app.door_no, app.road_name or app.place_note, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None]
    from .enterprise import enterprise_view, window_view
    from .publish import spot_of, spot_view
    row.update({
        **{k: float(v) for k, v in (await due_on(db, app)).items()}, "spot": await spot_view(db, app.tenant_id, await spot_of(db, app_id=app.id)),
        "enterprise": await enterprise_view(db, app.tenant_id, application_id=app.id), "window": await window_view(db, app),
        "who": app.applicant_name, "mobile": app.applicant_mobile if for_trader else _mask(app.applicant_mobile),
        "where": ", ".join(x for x in where if x), "activity": app.activity, "placeNote": app.place_note,
        "category": {"id": cat.id, "code": cat.code, "name": cat.name, "risk": cat.risk, "isGeneral": cat.is_general, "decideDays": cat.decide_days} if cat else None,
        "tradeClass": {"code": cls.code, "name": cls.name, "basis": cls.basis, "unit": cls.unit} if cls else None,
        "areaSqft": app.area_sqft, "roadWidthFt": app.road_width_ft, "units": app.units, "tenure": app.tenure, "propertyUpin": app.property_upin,
        "isMsme": app.is_msme, "udyamNo": app.udyam_no, "tempFrom": app.temp_from, "tempTo": app.temp_to,
        "working": loads(app.working_json, None), "schedule": {"reference": schedule.reference, "source": schedule.source} if schedule else None,
        "registrations": [{"kind": r.kind, "name": kinds.get(r.kind, {}).get("name", r.kind), "number": r.number, "validTo": r.valid_to} for r in regs],
        "business": await business_view(db, app.tenant_id, application_id=app.id),
        "documents": loads(app.documents_json, []), "declarations": loads(app.declarations_json, []), "conditions": loads(app.conditions_json, []),
        # stored in UTC; marked so, so the browser shows the local time
        "notes": [{"id": n.id, "kind": n.kind, "by": n.author_label, "at": n.created_at.replace(tzinfo=datetime.timezone.utc), "text": n.text}
                  for n in notes],
        "decidedBy": app.decided_by, "paidOn": app.paid_on, "receiptNo": app.receipt_no, "channel": app.channel,
        "checks": [] if for_trader else await checks_for(db, app, cat, cls),
        "change": await change_view(db, app),
        "penalty": await penalty_view(db, app),
    })
    return row


async def penalty_view(db: AsyncSession, app: TrlApplication) -> Optional[Dict]:
    """The one-time penalty in this application's fee, for a place found trading without a licence (TRL-T13)."""
    from app.db.trl_models import TrlSuspect
    s = await db.scalar(select(TrlSuspect).where(TrlSuspect.application_id == app.id))
    if s is None or not s.penalty:
        return None
    return {"percent": s.penalty_percent, "amount": float(s.penalty), "fee": float(Decimal(str(app.fee)) - Decimal(str(s.penalty))),
            "caseRef": s.ref_no, "noticeOn": s.notice_on}


async def change_view(db: AsyncSession, app: TrlApplication) -> Optional[Dict]:
    """For a change, a move or a closing: the licence as it is and as asked, and the fee already paid this year."""
    if app.kind not in CHANGE_KINDS:
        return None
    req = await db.scalar(select(TrlChangeRequest).where(TrlChangeRequest.application_id == app.id))
    if req is None:
        return None
    return {"before": loads(req.before_json, {}), "after": loads(req.after_json, {}), "paidThisYear": float(req.paid_this_year or 0),
            "extra": float(app.fee or 0), "closeFrom": req.close_from}


async def apply_change(db: AsyncSession, app: TrlApplication) -> str:
    """Makes the change on the licence, which keeps its number, and says what was done."""
    req = await db.scalar(select(TrlChangeRequest).where(TrlChangeRequest.application_id == app.id))
    est = await db.get(TrlEstablishment, app.establishment_id)
    if req is None or est is None:
        raise conflict("This application is not tied to a licence.")
    if app.kind == "SURRENDER":
        est.status, est.closed_on = "CLOSED", req.close_from or today()
        from .field import cancel_visits
        await cancel_visits(db, est.id)
        return f"Licence {est.licence_no} is closed from {_day(est.closed_on)}. "
    after = loads(req.after_json, {})
    est.category_id, est.name = app.category_id or est.category_id, app.trade_name
    est.owner_name = after.get("ownerName") or est.owner_name
    est.area_sqft, est.units, est.road_width_ft = app.area_sqft or est.area_sqft, app.units or est.units, app.road_width_ft or est.road_width_ft
    if app.kind == "SHIFT":
        est.ward_id, est.door_no, est.road_name = app.ward_id, app.door_no, app.road_name or est.road_name
        est.ptx_property_id, est.property_upin = app.ptx_property_id, app.property_upin
    await _take_place(db, app, est, app.kind == "SHIFT")
    # this year's licence carries the new working when it costs more; nothing is refunded for a cheaper change
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == licence_year_of(today())))
    new = loads(app.working_json, None)
    if row is not None and new and Decimal(str(new.get("total") or 0)) >= Decimal(str(row.fee or 0)):
        row.fee, row.working_json, row.schedule_id = Decimal(str(new["total"])), app.working_json, app.schedule_id or row.schedule_id
    for reg in (await db.execute(select(TrlRegistration).where(TrlRegistration.application_id == app.id))).scalars().all():
        reg.establishment_id = est.id
    return (f"Licence {est.licence_no} now shows the change." if app.kind == "CHANGE"
            else f"Licence {est.licence_no} now shows {est.door_no + ', ' if est.door_no else ''}{est.road_name}. The old place is no longer licensed.")


async def due_on(db: AsyncSession, app: TrlApplication) -> Dict[str, Any]:
    """What paying this application takes: its fee, the GST on it (never on a penalty) and both together."""
    from app.db.trl_models import TrlSuspect
    from .publish import spot_of
    fee, spot = Decimal(str(app.fee or 0)), await spot_of(db, app_id=app.id) or (await spot_of(db, app.establishment_id) if app.establishment_id else None)
    penalty = Decimal(str(await db.scalar(select(TrlSuspect.penalty).where(TrlSuspect.application_id == app.id).limit(1)) or 0))
    percent, gst = await gst_on_fee(db, app.tenant_id, "TEMPORARY_FEE" if app.kind == "TEMPORARY" else "LICENCE_FEE", fee - penalty, spot.kind if spot else None)
    return {"gstPercent": percent, "gst": gst, "toPay": fee + gst}


async def _take_place(db: AsyncSession, app: TrlApplication, est: TrlEstablishment, moved: bool = False) -> None:
    """The licence takes the place in the building its application gave; the place it had is kept as past."""
    from .publish import spot_of
    new, old = await spot_of(db, app_id=app.id), await spot_of(db, est.id)
    if old is not None and (new is not None or moved) and old is not new:
        old.is_current = False
    if new is not None:
        new.establishment_id = est.id


def _mask(mobile: Optional[str]) -> Optional[str]:
    digits = "".join(ch for ch in (mobile or "") if ch.isdigit())
    return f"{digits[:2]}••••••{digits[-2:]}" if len(digits) >= 6 else None


async def add_note(db: AsyncSession, app: TrlApplication, *, kind: str, username: str, text: str, label: Optional[str] = None,
                   role: str = "") -> TrlApplicationNote:
    note = TrlApplicationNote(tenant_id=app.tenant_id, application_id=app.id, kind=kind, author=username,
                              author_label=label or await person_label(db, username, role), text=text.strip())
    db.add(note)
    await db.flush()
    return note


# ------------------------------------------------------------------------------------------------
# Paying and issuing (TRL-T19)
# ------------------------------------------------------------------------------------------------

async def issue_on_payment(db: AsyncSession, app: TrlApplication, *, actor: str, mode: str, idempotency_key: str, channel: str,
                           gateway_txn_id: Optional[str] = None) -> Dict:
    """
    Takes the fee for an application whose fee is due and issues the licence the same moment: the receipt, the fee billed and
    paid in the ledger (for Finance), the establishment and its licence year, or a temporary licence number. Paying twice with
    the same key gives the first result back.
    """
    earlier = await db.scalar(select(TrlReceipt).where(TrlReceipt.tenant_id == app.tenant_id, TrlReceipt.idempotency_key == idempotency_key))
    if earlier is not None:
        if earlier.application_id != app.id:
            raise conflict("This payment reference belongs to another application.")
        return {"receiptNo": earlier.receipt_no, "licenceNo": app.licence_no, "amount": float(earlier.amount), "paidOn": earlier.receipt_date,
                "mode": earlier.payment_mode}
    if app.status != "PAYMENT_DUE":
        raise conflict("This application has no fee to pay." if app.status != "ISSUED" else "This licence is already paid for and issued.")
    if mode not in PAY_MODES:
        raise bad_request("Pay by UPI, card or net banking.")
    now = today()
    year = licence_year_of(now)
    fee = Decimal(str(app.fee))
    cat, cls, ward = await _parts(db, app)
    from app.db.trl_models import TrlSuspect
    case = await db.scalar(select(TrlSuspect).where(TrlSuspect.application_id == app.id)) if app.kind == "NEW" else None
    penalty = Decimal(str(case.penalty)) if case is not None and case.penalty else Decimal("0")
    licence_fee = fee - penalty
    due = await due_on(db, app)
    gst, total = due["gst"], due["toPay"]
    receipt_no = await new_receipt_no(db, app.tenant_id, year)
    receipt = TrlReceipt(tenant_id=app.tenant_id, receipt_no=receipt_no, application_id=app.id, ward_id=app.ward_id, amount=total,
                         payment_mode=mode, channel=channel, gateway_txn_id=gateway_txn_id, idempotency_key=idempotency_key,
                         payer_name=app.applicant_name, payer_mobile=app.applicant_mobile,
                         allocation_json=dumps({"TEMPORARY_FEE" if app.kind == "TEMPORARY" else "LICENCE_FEE": float(licence_fee),
                                                **({"UNLICENSED_PENALTY": float(penalty)} if penalty else {}), **({"GST": float(gst)} if gst else {})}),
                         verification_code=document_code("TRL_RECEIPT", receipt_no, total), collected_by=actor, receipt_date=now)
    db.add(receipt)
    await db.flush()

    est = None
    done = ""
    if app.kind in ("CHANGE", "SHIFT"):
        est = await db.get(TrlEstablishment, app.establishment_id)
        licence_no, valid_to = est.licence_no, est.valid_to
        receipt.establishment_id = est.id
        done = await apply_change(db, app)
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year))
        if row is not None:
            row.paid = Decimal(str(row.paid or 0)) + fee
    elif app.kind == "TEMPORARY":
        licence_no, valid_to = await new_temporary_no(db, app.tenant_id), app.temp_to
    else:
        licence_no = f"TL-{await next_number(db, app.tenant_id, 'licence')}"
        valid_to = year_end(year)
        est = TrlEstablishment(tenant_id=app.tenant_id, licence_no=licence_no, name=app.trade_name, owner_name=app.applicant_name,
                               owner_mobile=app.applicant_mobile, category_id=app.category_id, ward_id=app.ward_id, door_no=app.door_no,
                               road_name=app.road_name or "", road_width_ft=app.road_width_ft or 0, area_sqft=app.area_sqft or 0,
                               units=app.units or 0, ptx_property_id=app.ptx_property_id, property_upin=app.property_upin, is_msme=app.is_msme,
                               status="IN_FORCE", first_year=year, valid_to=valid_to)
        db.add(est)
        await db.flush()
        db.add(TrlLicenceYear(tenant_id=app.tenant_id, establishment_id=est.id, year=year, outcome="NEW", fee=licence_fee, late_percent=0, late_fee=0,
                              paid=licence_fee, paid_on=now, receipt_no=receipt_no, pay_mode=mode, schedule_id=app.schedule_id, working_json=app.working_json))
        for reg in (await db.execute(select(TrlRegistration).where(TrlRegistration.application_id == app.id))).scalars().all():
            reg.establishment_id = est.id
        for profile in (await db.execute(select(TrlBusinessProfile).where(TrlBusinessProfile.application_id == app.id))).scalars().all():
            profile.establishment_id = est.id
        await _take_place(db, app, est)
        enterprise = await db.scalar(select(TrlEnterprise).where(TrlEnterprise.application_id == app.id))
        if enterprise is not None:
            enterprise.establishment_id = est.id
        receipt.establishment_id = est.id
        if channel == "PORTAL" and await db.scalar(select(TrlCitizenLink.id).where(
                TrlCitizenLink.tenant_id == app.tenant_id, TrlCitizenLink.username == app.submitted_by, TrlCitizenLink.establishment_id == est.id)) is None:
            db.add(TrlCitizenLink(tenant_id=app.tenant_id, username=app.submitted_by, establishment_id=est.id, how="APPLIED"))
        from .field import schedule_routine
        from .unlicensed import licensed_at
        await licensed_at(db, est, app.id)
        if cat is not None:
            free = enterprise.no_visits_until if enterprise is not None else None
            await schedule_routine(db, est, cat.risk, after=max(now, free) if free else now, actor=actor)

    component = "TEMPORARY_FEE" if app.kind == "TEMPORARY" else "LICENCE_FEE"
    head = await account_head(db, app.tenant_id, component)
    what = (f"Temporary licence fee, {title_of(app)}" if app.kind == "TEMPORARY"
            else f"Extra licence fee for {year_label(year)} after a change, {app.trade_name}" if app.kind in CHANGE_KINDS
            else f"Licence fee for {year_label(year)}, {app.trade_name}")
    common = dict(tenant_id=app.tenant_id, establishment_id=est.id if est else None, application_id=app.id, ward_id=app.ward_id, entry_date=now,
                  component=component, bucket="CURRENT", account_head=head, created_by=actor)
    db.add(TrlLedger(**common, txn_type="DEMAND", amount=licence_fee, reference_no=app.application_no, narration=what))
    db.add(TrlLedger(**common, txn_type="PAYMENT", amount=-licence_fee, payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no,
                     narration=f"Paid {PAY_MODES[mode]}, {licence_no}"))
    if gst:
        tax = dict(common, component="GST", account_head=await account_head(db, app.tenant_id, "GST"))
        db.add(TrlLedger(**tax, txn_type="DEMAND", amount=gst, reference_no=app.application_no, narration=f"GST of {due['gstPercent']:g}% on the fee, {app.trade_name}"))
        db.add(TrlLedger(**tax, txn_type="PAYMENT", amount=-gst, payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no, narration=f"GST paid {PAY_MODES[mode]}, {licence_no}"))
    if penalty:
        pen = dict(common, component="UNLICENSED_PENALTY", bucket="PENALTY", account_head=await account_head(db, app.tenant_id, "UNLICENSED_PENALTY"))
        db.add(TrlLedger(**pen, txn_type="PENALTY", amount=penalty, reference_no=case.ref_no,
                         narration=f"One-time penalty of {case.penalty_percent}% for trading without a licence, {app.trade_name}"))
        db.add(TrlLedger(**pen, txn_type="PAYMENT", amount=-penalty, payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no,
                         narration=f"Penalty paid {PAY_MODES[mode]}, {licence_no}"))

    app.status, app.paid_on, app.receipt_no, app.licence_no = "ISSUED", now, receipt_no, licence_no
    app.establishment_id = est.id if est else None
    await add_note(db, app, kind="SYSTEM", username="system", label="System",
                   text=f"Paid {_rs(total)} {PAY_MODES[mode]}, receipt {receipt_no}. " +
                        (done if done else f"Licence {licence_no} issued, in force to {_day(valid_to)}."))
    if est is not None:
        from .publish import publish
        await publish(db, est, actor, {"CHANGE": "CHANGED", "SHIFT": "MOVED"}.get(app.kind, "ISSUED"))
    return {"receiptNo": receipt_no, "licenceNo": licence_no, "amount": float(total), "paidOn": now, "mode": mode, "validTo": valid_to}


# ------------------------------------------------------------------------------------------------
# The licence certificate (TRL-T01) and the public check
# ------------------------------------------------------------------------------------------------

async def city_name(db: AsyncSession, tenant_id: str) -> str:
    return await db.scalar(select(Tenant.name).where(Tenant.tenant_id == tenant_id)) or tenant_id


def licensed_for(working: Optional[Dict], unit: Optional[str], road_width: float) -> str:
    text = quantity_line(working, unit)
    if working and working.get("basis") == "AREA_ROAD" and road_width:
        text += f", on a {int(road_width) if float(road_width).is_integer() else road_width} ft road"
    return text


async def certificate_of(db: AsyncSession, tenant_id: str, *, est: Optional[TrlEstablishment] = None,
                         app: Optional[TrlApplication] = None) -> Optional[Dict]:
    """
    What the licence certificate prints: a licence in force, or a temporary licence that is issued. None when there is no
    licence in force to print.
    """
    certificate = await get_setting(db, tenant_id, "certificate")
    base = {"city": await city_name(db, tenant_id), "tenantId": tenant_id, "signerTitle": certificate.get("signerTitle"),
            "display": certificate.get("display")}
    if est is not None:
        from .publish import spot_of, spot_view
        if est.status != "IN_FORCE":
            return None
        cat = await db.get(TrlTradeCategory, est.category_id)
        cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == tenant_id, TrlTradeClass.code == cat.class_code)) if cat else None
        ward = await db.get(Ward, est.ward_id)
        year_row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.paid > 0)
                                   .order_by(TrlLicenceYear.year.desc()).limit(1))
        if year_row is None:
            return None
        issuing = await db.scalar(select(TrlApplication).where(TrlApplication.establishment_id == est.id, TrlApplication.status == "ISSUED")
                                  .order_by(TrlApplication.created_at.desc()).limit(1))
        schedule = await db.get(TrlFeeSchedule, year_row.schedule_id) if year_row.schedule_id else None
        if year_row.outcome == "NEW":
            how = "issued on self-certification" if cat and cat.is_general else "issued after inspection"
            valid_from = year_row.paid_on or year_start(year_row.year)
        else:
            how, valid_from = "renewed", year_start(year_row.year)
        working = loads(year_row.working_json, None)
        place = ", ".join(x for x in (est.door_no, est.road_name, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)
        return {**base, "kind": "PART_AREA" if issuing and issuing.kind == "PART_AREA" else "YEAR", "licenceNo": est.licence_no,
                "title": f"Trade licence for the year {year_label(year_row.year)}" if not est.valid_to or est.valid_to <= year_end(year_row.year)
                else f"Trade licence for {year_label(year_row.year)} to {year_label(licence_year_of(est.valid_to))}", "spot": await spot_view(db, tenant_id, await spot_of(db, est.id)), "tradeName": est.name, "licensee": est.owner_name,
                "trade": cat.name if cat else "", "place": place, "licensedFor": licensed_for(working, cls.unit if cls else None, est.road_width_ft),
                "partOfBuilding": bool(issuing and issuing.kind == "PART_AREA"),
                "feePaid": float(year_row.paid), "lateFee": float(year_row.late_fee or 0), "receiptNo": year_row.receipt_no,
                "issuedOn": year_row.paid_on, "how": how, "validFrom": valid_from, "validTo": est.valid_to,
                "conditions": loads(issuing.conditions_json, []) if issuing else [], "sample": bool(schedule and schedule.source == "SAMPLE")}
    if app is not None and app.kind == "TEMPORARY" and app.status == "ISSUED":
        ward = await db.get(Ward, app.ward_id)
        schedule = await db.get(TrlFeeSchedule, app.schedule_id) if app.schedule_id else None
        place = ", ".join(x for x in (app.place_note, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)
        return {**base, "kind": "TEMPORARY", "licenceNo": app.licence_no, "title": "Temporary trade licence", "tradeName": app.trade_name,
                "licensee": app.applicant_name, "trade": app.activity or "Temporary stall", "place": place,
                "licensedFor": quantity_line(loads(app.working_json, None), None), "partOfBuilding": False, "feePaid": float(app.fee),
                "lateFee": 0.0, "receiptNo": app.receipt_no, "issuedOn": app.paid_on, "how": "issued after the desk's approval",
                "validFrom": app.temp_from, "validTo": app.temp_to, "conditions": loads(app.conditions_json, []),
                "sample": bool(schedule and schedule.source == "SAMPLE")}
    return None


async def public_check(db: AsyncSession, tenant_id: str, licence_no: str) -> Dict:
    """What anyone may see of a licence by its number: no names, no mobile, no money."""
    number = (licence_no or "").strip().upper()
    city = await db.scalar(select(Tenant.name).where(Tenant.tenant_id == tenant_id))
    if not city or not number:
        return {"found": False}
    now = today()
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, func.upper(TrlEstablishment.licence_no) == number))
    if est is not None:
        cat = await db.get(TrlTradeCategory, est.category_id)
        ward = await db.get(Ward, est.ward_id)
        in_force = est.status == "IN_FORCE" and (est.valid_to is None or est.valid_to >= now)
        state = "IN_FORCE" if in_force else est.status if est.status != "IN_FORCE" else "ENDED"
        place = ", ".join(x for x in (est.door_no, est.road_name, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)
        return {"found": True, "city": city, "licenceNo": est.licence_no, "tradeName": est.name, "trade": cat.name if cat else "",
                "place": place, "state": state, "validTo": est.valid_to, "closedOn": est.closed_on, "temporary": False}
    app = await db.scalar(select(TrlApplication).where(TrlApplication.tenant_id == tenant_id, func.upper(TrlApplication.licence_no) == number,
                                                       TrlApplication.kind == "TEMPORARY", TrlApplication.status == "ISSUED"))
    if app is not None:
        ward = await db.get(Ward, app.ward_id)
        state = "IN_FORCE" if app.temp_from <= now <= app.temp_to else "NOT_STARTED" if now < app.temp_from else "ENDED"
        place = ", ".join(x for x in (app.place_note, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)
        return {"found": True, "city": city, "licenceNo": app.licence_no, "tradeName": app.trade_name, "trade": app.activity or "Temporary stall",
                "place": place, "state": state, "validFrom": app.temp_from, "validTo": app.temp_to, "closedOn": None, "temporary": True}
    # a street vendor's certificate of vending, from the code on the ID card (TRL-T24)
    from .vending import public_certificate
    vendor = await public_certificate(db, tenant_id, number, city)
    if vendor is not None:
        return vendor
    return {"found": False, "city": city}


def working_of(w: Dict) -> Dict:
    return working_json(w)
