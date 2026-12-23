"""
Who is billed (SRS UCH-FR-001, 002, 015, 021). Nobody applies: accounts are made from Property Tax's units (I-27), Trade Licences' licensed trades and
street vendors (I-22), and kept in step with them. A place both registers know is billed once: a shop as its trade, a hostel as its declared rooms.
"""
import datetime
import logging
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found, page, paginate, today, utcnow
from app.core.uch_calc import HALF_PAISA, add_months, money, month_charge, month_start, number_text
from app.db.ptx_models import PtxFloor, PtxParty, PtxProperty
from app.db.ptx_parcel_models import PtxAccommodation, PtxListing
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment, TrlMobileUnit, TrlTradeCategory, TrlVendor, TrlVendZone
from app.db.uch_models import UchMismatch, UchUser, UchWaste
from app.schemas.uch import BulkCheckIn, BulkIn, CloseUserIn, SettleMismatchIn, UserChangeIn, UserIn
from .common import (
    UchContext, audit, balances, day_text, get_setting, history, note, owed, owed_by, take_numbers, tell, uch_context, ward_number, ward_or_refuse, wards_of,
)
from .rates import approved_rates, categories, rate_on, rate_values, sizes

router = APIRouter()
log = logging.getLogger(__name__)
SOURCE_TEXT = {"PROPERTY": "Property Tax", "TRADE": "Trade Licences", "VENDOR": "Street vending", "OFFICE": "Added by an officer"}
FIELDS = ("source_no", "property_id", "upin", "licence_no", "name", "mobile", "address", "ward_id", "latitude", "longitude")


# ------------------------------------------------------------------------------------------------
# Accounts from the registers
# ------------------------------------------------------------------------------------------------

def _one_of(column: Any, ids: Optional[Set[str]]) -> Any:
    """These rows only; every row when nothing was asked for."""
    return true() if ids is None else column.in_(ids)


async def _from_property_tax(db: AsyncSession, tenant: str, rules: Dict, stay_codes: set, only: Optional[Set[str]] = None) -> Tuple[Dict[str, Dict], Dict[str, PtxProperty], Dict[str, Dict[str, Any]]]:
    """(units to bill by their id, every property by id, the guest rooms declared by property)."""
    props = {p.id: p for p in (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == tenant, _one_of(PtxProperty.id, only)))).scalars().all()}
    use: Dict[str, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for pid, code, area in (await db.execute(select(PtxFloor.property_id, PtxFloor.usage_code, func.sum(PtxFloor.builtup_sqft)).where(PtxFloor.tenant_id == tenant, PtxFloor.is_current.is_(True), _one_of(PtxFloor.property_id, only))
                                             .group_by(PtxFloor.property_id, PtxFloor.usage_code))).all():
        use[pid][code] += Decimal(str(area or 0))
    owner = {}
    for o in (await db.execute(select(PtxParty).where(PtxParty.tenant_id == tenant, PtxParty.role == "OWNER", PtxParty.is_current.is_(True), _one_of(PtxParty.property_id, only)).order_by(PtxParty.share_percent, PtxParty.id))).scalars().all():
        owner[o.property_id] = o
    rooms: Dict[str, Dict[str, Any]] = {}
    for a in (await db.execute(select(PtxAccommodation).where(PtxAccommodation.tenant_id == tenant, PtxAccommodation.status == "ACCEPTED", _one_of(PtxAccommodation.property_id, only)))).scalars().all():
        r = rooms.setdefault(a.property_id, {"kind": a.kind, "beds": 0, "rooms": 0, "area": Decimal("0")})
        r["beds"], r["rooms"], r["area"] = r["beds"] + (a.beds or 0), r["rooms"] + (a.rooms or 0), r["area"] + Decimal(str(a.area_sqft or 0))
    out = {}
    for p in props.values():
        if p.status != "ACTIVE" or p.property_type != "BUILT" or not use.get(p.id):
            continue
        homes = use[p.id].get("RESIDENTIAL", Decimal("0"))
        main = "RESIDENTIAL" if homes > 0 else max(use[p.id], key=use[p.id].get)
        stay = rooms.get(p.id)
        code = rules["accommodation"].get(stay["kind"], rules["accommodation"]["default"]) if stay else rules["propertyUse"].get(main)
        who = owner.get(p.id)
        if code is None or who is None:
            continue
        out[p.id] = {"source_no": p.upin, "property_id": p.id, "upin": p.upin, "licence_no": None, "name": who.full_name, "mobile": who.mobile_number, "address": p.address, "ward_id": p.ward_id,
                     "latitude": p.latitude, "longitude": p.longitude, "category_code": code, "area_sqft": homes if main == "RESIDENTIAL" and not stay else sum(use[p.id].values(), Decimal("0")),
                     "beds": stay["beds"] if stay else None, "rooms": stay["rooms"] if stay else None, "kg_per_day": None, "home": main == "RESIDENTIAL" and not stay}
    return out, props, rooms


async def _from_trades(db: AsyncSession, tenant: str, rules: Dict, props: Dict[str, PtxProperty], only: Optional[Set[str]] = None) -> List[Tuple[TrlEstablishment, Dict]]:
    kinds = {c.id: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == tenant))).scalars().all()}
    out = []
    for e in (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant, TrlEstablishment.status.in_(["IN_FORCE", "NOT_RENEWED"]), _one_of(TrlEstablishment.id, only)).order_by(TrlEstablishment.licence_no))).scalars().all():
        c, p = kinds.get(e.category_id), props.get(e.ptx_property_id or "")
        code = (rules["trade"].get(c.code) or rules["tradeClass"].get(c.class_code) if c else None) or rules["tradeDefault"]
        area = Decimal(str(e.area_sqft or 0)) or None
        per = rules.get("kgPer100Sqft", {}).get(code)
        out.append((e, {"source_no": e.licence_no, "property_id": e.ptx_property_id, "upin": e.property_upin, "licence_no": e.licence_no, "name": e.name, "mobile": e.owner_mobile,
                        "address": ", ".join(x for x in (e.door_no, e.road_name) if x) or (p.address if p else e.name), "ward_id": e.ward_id, "latitude": p.latitude if p else None,
                        "longitude": p.longitude if p else None, "category_code": code, "area_sqft": area, "beds": e.units if code == "PG_HOSTEL" else None, "rooms": e.units if code in ("HOMESTAY", "HOTEL") else None,
                        "kg_per_day": money(area * Decimal(str(per)) / 100) if per and area else None}))
    return out


async def _from_vending(db: AsyncSession, tenant: str, only: Optional[Set[str]] = None) -> List[Tuple[str, Dict, str]]:
    zones = {z.id: z for z in (await db.execute(select(TrlVendZone).where(TrlVendZone.tenant_id == tenant))).scalars().all()}
    out = []
    for v in (await db.execute(select(TrlVendor).where(TrlVendor.tenant_id == tenant, TrlVendor.status == "CERTIFIED", _one_of(TrlVendor.id, only)).order_by(TrlVendor.survey_no))).scalars().all():
        z = zones.get(v.zone_id)
        if z is None:
            continue
        out.append((v.id, {"source_no": v.cov_no or v.survey_no, "name": v.name, "mobile": v.mobile, "address": f"{z.name}{f', spot {v.spot_no}' if v.spot_no else ''}", "ward_id": z.ward_id,
                           "category_code": "VENDOR"}, "DAILY" if v.kind == "TIME_SHARED" else "MONTHLY"))
    for m in (await db.execute(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == tenant, _one_of(TrlMobileUnit.id, only)).order_by(TrlMobileUnit.licence_no))).scalars().all():
        z = zones.get(m.zone_id)
        if z is None or (m.valid_to and m.valid_to < today()):
            continue
        out.append((m.id, {"source_no": m.licence_no, "name": m.name, "mobile": None, "address": f"{m.place or z.name}, {z.name}" if m.place else z.name, "ward_id": z.ward_id, "category_code": "VENDOR"}, "MONTHLY"))
    return out


async def sync_users(db: AsyncSession, ctx: UchContext, since: Optional[datetime.date] = None, only: Optional[Dict[str, Set[str]]] = None) -> Dict[str, int]:
    """
    Opens an account for each new unit, trade and vendor, brings the others up to date and closes those that are gone. Does not commit. `only`: just these
    register ids by source, for one approval; no other account is looked at.
    """
    part = only or {}
    links, rules = await get_setting(db, ctx.tenant_id, "integrationLinks"), await get_setting(db, ctx.tenant_id, "categoryRules")
    names = await categories(db, ctx.tenant_id)
    stay = {c.code for c in names.values() if c.grp == "STAY"}
    billing = await get_setting(db, ctx.tenant_id, "billing")
    wanted: Dict[Tuple[str, str], Dict] = {}
    cycles: Dict[Tuple[str, str], str] = {}
    props, rooms = {}, {}
    units: Dict[str, Dict] = {}
    if (links.get("I-27") or {}).get("enabled"):
        units, props, rooms = await _from_property_tax(db, ctx.tenant_id, rules, stay, part.get("PROPERTY"))
    trades = await _from_trades(db, ctx.tenant_id, rules, props, part.get("TRADE")) if (links.get("I-22") or {}).get("enabled") else []
    trading = set()
    for e, values in trades:
        unit = units.get(e.ptx_property_id or "")
        if unit is not None and unit["category_code"] in stay and values["category_code"] in stay:
            unit["licence_no"] = e.licence_no  # declared rooms: billed as the property, once
            continue
        trading.add(e.ptx_property_id)
        wanted[("TRADE", e.id)] = values
    for pid, values in units.items():
        if values.pop("home") or values["category_code"] in stay or pid not in trading:  # a shop building whose trades are billed is not billed again
            wanted[("PROPERTY", pid)] = values
            cycles[("PROPERTY", pid)] = billing.get("homeCycle", "MONTHLY")
    if trades or (links.get("I-22") or {}).get("enabled"):
        for sid, values, cycle in await _from_vending(db, ctx.tenant_id, part.get("VENDOR")):
            wanted[("VENDOR", sid)], cycles[("VENDOR", sid)] = values, cycle

    known = {(u.source, u.source_id): u for u in (await db.execute(select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.source != "OFFICE",
                                                                                       *([or_(*[(UchUser.source == source) & _one_of(UchUser.source_id, ids) for source, ids in only.items()])] if only else [])))).scalars().all()}
    start = since or today()
    fresh = [k for k in wanted if k not in known]
    number = await take_numbers(db, ctx.tenant_id, "user", len(fresh)) if fresh else 0
    opened = changed = closed = again = 0
    for key, v in wanted.items():
        u = known.get(key)
        if u is None:
            u = UchUser(tenant_id=ctx.tenant_id, user_no=f"UC{number + opened:07d}", source=key[0], source_id=key[1], cycle=cycles.get(key, "MONTHLY"), start_on=start, created_by=ctx.username, **v)
            db.add(u)
            note(db, ctx, "USER", u.user_no, f"Account opened from {SOURCE_TEXT[key[0]]}")
            opened += 1
            known[key] = u
            continue
        if u.status == "CLOSED":
            u.status, u.closed_on, u.close_reason, u.start_on = "ACTIVE", None, None, start
            note(db, ctx, "USER", u.user_no, f"Account opened again: it is back in {SOURCE_TEXT[key[0]]}")
            again += 1
        before = (u.name, u.mobile, u.category_code)
        for f in FIELDS:
            if f in v:
                setattr(u, f, v[f])
        if u.category_by == "SYSTEM":
            for f in ("category_code", "area_sqft", "beds", "rooms", "kg_per_day"):
                if f in v and not (f == "kg_per_day" and u.kg_per_day):
                    setattr(u, f, v[f])
        if u.source == "VENDOR":
            u.cycle = cycles[key]
        if (u.name, u.mobile, u.category_code) != before:
            changed += 1
            note(db, ctx, "USER", u.user_no, f"Brought up to date from {SOURCE_TEXT[key[0]]}: {u.name}, {names[u.category_code].name_en if u.category_code in names else u.category_code}", public=False)
    on = {"PROPERTY": (links.get("I-27") or {}).get("enabled"), "TRADE": (links.get("I-22") or {}).get("enabled"), "VENDOR": (links.get("I-22") or {}).get("enabled")}
    for key, u in known.items():
        if u.status == "ACTIVE" and key not in wanted and on.get(key[0]):
            u.status, u.closed_on, u.close_reason = "CLOSED", today(), f"No longer in {SOURCE_TEXT[key[0]]}"
            note(db, ctx, "USER", u.user_no, f"Account closed: {u.close_reason.lower()}")
            closed += 1
    await db.flush()
    users = [u for u in known.values() if u.status == "ACTIVE"]
    found = await find_bulk(db, ctx, users)
    odd = await find_mismatches(db, ctx, known, trades, rooms, stay, rules) if units else 0
    return {"opened": opened, "changed": changed, "closed": closed, "openedAgain": again, "bulkFound": found, "mismatches": odd}


async def registers_changed(db: AsyncSession, tenant_id: str, actor: str, *, properties: Iterable[Optional[str]] = (), trades: Iterable[Optional[str]] = (), vendors: Iterable[Optional[str]] = ()) -> None:
    """
    Called by Property Tax and Trade Licences as they approve, issue, change or close something, so that its account is right the same minute (SRS UCH-FR-001).
    What a building is billed as depends on the trades in it, so these are looked at together. Never stops the approval: if this fails, it is undone on its
    own, logged, and the nightly run does it. Does not commit.
    """
    props, shops, stalls = {x for x in properties if x}, {x for x in trades if x}, {x for x in vendors if x}
    if not (props or shops or stalls):
        return
    try:
        async with db.begin_nested():
            if not await categories(db, tenant_id):  # this city does not use the module yet
                return
            E = TrlEstablishment
            if shops:  # their building, and the one they were in before
                props |= set((await db.execute(select(E.ptx_property_id).where(E.tenant_id == tenant_id, E.id.in_(shops), E.ptx_property_id.isnot(None)))).scalars().all())
                props |= set((await db.execute(select(UchUser.property_id).where(UchUser.tenant_id == tenant_id, UchUser.source == "TRADE", UchUser.source_id.in_(shops), UchUser.property_id.isnot(None)))).scalars().all())
            if props:
                shops |= set((await db.execute(select(E.id).where(E.tenant_id == tenant_id, E.ptx_property_id.in_(props)))).scalars().all())
            await sync_users(db, UchContext(tenant_id=tenant_id, user={}, username=actor, roles={"super_admin"}), only={"PROPERTY": props, "TRADE": shops, "VENDOR": stalls})
    except Exception:  # noqa: BLE001
        log.exception("User charge accounts were not brought up to date with the registers; the nightly run will do it")


async def find_bulk(db: AsyncSession, ctx: UchContext, users: List[UchUser]) -> int:
    """Marks those above the city's threshold, who then have some days to be registered (UCH-FR-002)."""
    rule = await get_setting(db, ctx.tenant_id, "bulk")
    known = set((await db.execute(select(UchWaste.user_id).where(UchWaste.tenant_id == ctx.tenant_id))).scalars().all())
    found = 0
    for u in users:
        if u.id in known or u.source == "VENDOR":
            continue
        why = f"{number_text(u.kg_per_day)} kg of waste a day" if (u.kg_per_day or 0) >= rule["kgPerDay"] else f"{number_text(u.area_sqft)} sq ft built up" if (u.area_sqft or 0) >= rule["areaSqft"] else f"{u.beds} beds" if (u.beds or 0) >= rule["beds"] else ""
        if not why:
            continue
        by = today() + datetime.timedelta(days=int(rule["registerDays"]))
        db.add(UchWaste(user_id=u.id, tenant_id=ctx.tenant_id, is_bulk=True, state="FOUND", found_why=why, register_by=by, daily_kg=u.kg_per_day or 0, updated_by=ctx.username))
        note(db, ctx, "USER", u.user_no, f"Found to make a large amount of waste ({why}); to be registered by {day_text(by)}")
        await tell(db, ctx.tenant_id, u.mobile, "BULK_FOUND", f"Your premises ({u.user_no}) make a large amount of waste. Register how you handle it by {day_text(by)}.",
                   f"మీ ప్రాంగణం ({u.user_no}) ఎక్కువ చెత్తను ఉత్పత్తి చేస్తోంది. {day_text(by)} లోగా నమోదు చేసుకోండి.", ref=("USER", u.user_no), once=f"bulk:{u.user_no}")
        found += 1
    return found


async def find_mismatches(db: AsyncSession, ctx: UchContext, known: Dict[Tuple[str, str], UchUser], trades: List[Tuple[TrlEstablishment, Dict]], rooms: Dict[str, Dict[str, Any]], stay: set, rules: Dict) -> int:
    """Compares the guest rooms owners declared with their licences and with what is offered online (UCH-FR-015)."""
    seen = {(m.user_id, m.kind, m.found_ref): m for m in (await db.execute(select(UchMismatch).where(UchMismatch.tenant_id == ctx.tenant_id))).scalars().all()}
    found = 0

    def add(u: UchUser, kind: str, ref: str, declared: str, what: str) -> int:
        m = seen.get((u.id, kind, ref))
        if m is not None and (m.state == "OPEN" or m.found == what):
            m.declared, m.found = declared, what
            return 0
        if m is not None:
            m.state, m.declared, m.found, m.outcome, m.settled_by, m.settled_at = "OPEN", declared, what, None, None, None
        else:
            db.add(UchMismatch(tenant_id=ctx.tenant_id, user_id=u.id, ward_id=u.ward_id, kind=kind, found_ref=ref, declared=declared, found=what))
        return 1

    for e, v in trades:
        if v["category_code"] not in stay:
            continue
        u = known.get(("PROPERTY", e.ptx_property_id or ""))
        said = rooms.get(e.ptx_property_id or "")
        unit = "rooms" if v["category_code"] == "HOMESTAY" else "beds"
        if said and u and e.units and said[unit] and said[unit] != e.units:
            found += add(u, "LICENCE", e.licence_no, f"{said[unit]} {unit}", f"{e.units} {unit} on licence {e.licence_no}")
        elif not said and e.ptx_property_id and u and v["category_code"] != "HOTEL":
            found += add(u, "UNDECLARED", e.licence_no, "No guest rooms declared", f"Licence {e.licence_no} is for {e.name}{f', {e.units} {unit}' if e.units else ''}")
    for x in (await db.execute(select(PtxListing).where(PtxListing.tenant_id == ctx.tenant_id, PtxListing.status == "OPEN", PtxListing.property_id.isnot(None)))).scalars().all():
        u, said = known.get(("PROPERTY", x.property_id)), rooms.get(x.property_id)
        if u is None or (said and (not x.rooms or x.rooms <= (said["rooms"] or 0))):
            continue
        found += add(u, "LISTING", f"{x.platform} {x.listing_ref}", f"{said['rooms']} rooms" if said else "No guest rooms declared", f"{x.title}, on {x.platform}{f', {x.rooms} rooms' if x.rooms else ''}")
    return found


# ------------------------------------------------------------------------------------------------
# What the screens show
# ------------------------------------------------------------------------------------------------

def size_text(u: UchUser) -> str:
    parts = [f"{u.beds} beds" if u.beds else "", f"{u.rooms} rooms" if u.rooms else "", f"{u.area_sqft:,.0f} sq ft" if u.area_sqft else "", f"{number_text(u.kg_per_day)} kg a day" if u.kg_per_day else ""]
    return ", ".join(x for x in parts if x)


def user_dict(u: UchUser, names: Dict, wards: Dict, due: Any = None) -> Dict:
    c = names.get(u.category_code)
    return {"userNo": u.user_no, "source": u.source, "sourceText": SOURCE_TEXT[u.source], "sourceNo": u.source_no, "upin": u.upin, "licenceNo": u.licence_no, "name": u.name, "mobile": u.mobile, "address": u.address,
            "wardId": u.ward_id, "wardNumber": ward_number(wards, u.ward_id), "latitude": u.latitude, "longitude": u.longitude, "categoryCode": u.category_code, "categoryName": c.name_en if c else u.category_code,
            "categoryNameTe": c.name_te if c else u.category_code, "categoryBy": u.category_by, "sizeText": size_text(u), "areaSqft": u.area_sqft, "beds": u.beds, "rooms": u.rooms, "kgPerDay": u.kg_per_day,
            "cycle": u.cycle, "startOn": u.start_on, "billedTo": u.billed_to, "status": u.status, "closedOn": u.closed_on, "closeReason": u.close_reason, "due": due}


def waste_dict(w: UchWaste) -> Dict:
    return {"isBulk": w.is_bulk, "state": w.state, "foundWhy": w.found_why, "registerBy": w.register_by, "dailyKg": w.daily_kg, "processing": w.processing, "processedKg": w.processed_kg, "method": w.method,
            "segregates": w.segregates, "checkBy": w.check_by, "checkedOn": w.checked_on, "complies": w.complies, "checkNote": w.check_note, "wasteKind": w.waste_kind, "isHazardous": w.is_hazardous,
            "authorisationNo": w.authorisation_no, "authorisedTo": w.authorised_to, "operator": w.operator}


async def find_user(db: AsyncSession, ctx: UchContext, no: str, lock: bool = False) -> UchUser:
    stmt = select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.user_no == (no or "").strip().upper())
    u = await db.scalar(stmt.with_for_update() if lock else stmt)
    if u is None:
        raise not_found(f"Account {no} was not found.")
    ctx.ensure_scope(u.ward_id)
    return u


async def month_now(db: AsyncSession, tenant_id: str, u: UchUser) -> Dict:
    """What this account is charged a month today, and how it is worked out."""
    if u.source == "VENDOR":
        from .vendors import vendor_fee
        fee = await vendor_fee(db, tenant_id, u)
        return {"amount": fee["amount"], "working": fee["working"], "missing": None}
    rate = rate_on(await approved_rates(db, tenant_id), u.category_code, today())
    if rate is None:
        return {"amount": None, "working": None, "missing": "No rate is approved for this kind of user."}
    amount, words = month_charge(rate_values(rate), sizes(u))
    return {"amount": amount, "working": words if amount is not None else None, "missing": None if amount is not None else f"We need to know {words}."}


@router.get("/users")
async def list_users(search: Optional[str] = Query(None), source: Optional[str] = Query(None), category: Optional[str] = Query(None), grp: Optional[str] = Query(None), ward: Optional[str] = Query(None),
                     status: Optional[str] = Query("ACTIVE"), owing: bool = Query(False), standing: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`standing`: OWES, CLEAR (nothing owed), CLOSED or ALL; it takes the place of `status` and `owing`. `standings` counts each, and `owedInAll` is what those listed owe together."""
    ctx.require("users.view")
    names = await categories(db, ctx.tenant_id)
    base = select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, ctx.in_scope(UchUser.ward_id))
    if category:
        base = base.where(UchUser.category_code == category)
    if grp:
        base = base.where(UchUser.category_code.in_([c.code for c in names.values() if c.grp == grp.upper()] or [""]))
    if ward:
        base = base.where(UchUser.ward_id == ward)
    from app.db.uch_models import UchLedger
    sums = select(UchLedger.user_id, func.sum(UchLedger.amount).label("owed")).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT").group_by(UchLedger.user_id).having(func.sum(UchLedger.amount) > HALF_PAISA)
    owes = UchUser.id.in_(select(sums.subquery().c.user_id))
    if status and not standing:
        base = base.where(UchUser.status == status.upper())
    if owing and not standing:
        base = base.where(owes)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchUser.user_no, UchUser.name, UchUser.mobile, UchUser.address, UchUser.upin, UchUser.licence_no, UchUser.source_no)]))
    ways = {"OWES": [UchUser.status == "ACTIVE", owes], "CLEAR": [UchUser.status == "ACTIVE", ~owes], "CLOSED": [UchUser.status != "ACTIVE"], "ALL": []}
    standings = {k: await db.scalar(select(func.count()).select_from(base.where(*w).with_only_columns(UchUser.id).subquery())) or 0 for k, w in ways.items()}
    if standing:
        base = base.where(*ways.get(standing.upper(), []))
    each = sums.subquery()
    owed_in_all = money(await db.scalar(select(func.sum(each.c.owed)).where(each.c.user_id.in_(base.with_only_columns(UchUser.id)))) or 0)
    counts = dict((await db.execute(select(UchUser.source, func.count()).where(UchUser.id.in_(base.with_only_columns(UchUser.id))).group_by(UchUser.source))).all())
    rows, total = await paginate(db, (base.where(UchUser.source == source.upper()) if source else base).order_by(UchUser.user_no), skip, limit)
    wards, due = await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "USER", [u.user_no for u, in rows])
    return {**page([user_dict(u, names, wards, due.get(u.user_no, money(0))) for u, in rows], total, skip, limit), "counts": counts, "standings": standings, "owedInAll": owed_in_all}


@router.get("/users/{no}")
async def one_user(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("users.view")
    u = await find_user(db, ctx, no)
    names, wards = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)
    bal = await balances(db, ctx.tenant_id, "USER", u.user_no)
    w = await db.get(UchWaste, u.id)
    from .recovery import concession_dict, concessions_of
    return {**user_dict(u, names, wards, owed(bal)), "buckets": bal, "month": await month_now(db, ctx.tenant_id, u), "waste": waste_dict(w) if w else None,
            "concessions": [concession_dict(c, u, wards) for c in await concessions_of(db, ctx.tenant_id, [u.id])], "history": await history(db, ctx.tenant_id, "USER", u.user_no)}


@router.post("/users", status_code=201)
async def add_user(p: UserIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """For somebody neither register knows: a government office, a function ground, a camp."""
    ctx.require("users.manage")
    names = await categories(db, ctx.tenant_id)
    if p.category_code not in names or p.category_code == "VENDOR":
        raise bad_request("Choose a kind of user from the list.")
    await ward_or_refuse(db, ctx, p.ward_id)
    if p.start_on < add_months(month_start(today()), -12):
        raise bad_request("An account can start a year back at most.")
    no = f"UC{await take_numbers(db, ctx.tenant_id, 'user', 1):07d}"
    u = UchUser(tenant_id=ctx.tenant_id, user_no=no, source="OFFICE", source_id=no, category_by="OFFICER", created_by=ctx.username, **p.model_dump())
    db.add(u)
    await db.flush()
    note(db, ctx, "USER", no, "Account opened by the revenue section")
    audit(db, ctx, "USER_ADDED", "user", no, None, p.model_dump())
    await find_bulk(db, ctx, [u])
    await db.commit()
    return {"userNo": no, "message": f"Account {no} opened."}


@router.post("/users/refresh")
async def refresh(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("users.manage")
    out = await sync_users(db, ctx)
    audit(db, ctx, "USERS_REFRESHED", "user", None, None, out)
    await db.commit()
    said = [f"{out['opened'] + out['openedAgain']} opened" if out["opened"] + out["openedAgain"] else "", f"{out['changed']} changed" if out["changed"] else "", f"{out['closed']} closed" if out["closed"] else ""]
    return {**out, "message": "Accounts are up to date with the registers" + (f": {', '.join(x for x in said if x)}." if any(said) else ". Nothing had changed.")}


@router.put("/users/{no}")
async def change_user(no: str, p: UserChangeIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """An officer's own choice of kind or size, which the registers do not undo. It counts from the next bill."""
    ctx.require("users.manage")
    u = await find_user(db, ctx, no, lock=True)
    names = await categories(db, ctx.tenant_id)
    if u.source == "VENDOR":
        raise bad_request("A vendor's fee follows the certificate. Change it in Trade Licences.")
    if p.category_code and (p.category_code not in names or p.category_code == "VENDOR"):
        raise bad_request("Choose a kind of user from the list.")
    old = user_dict(u, names, {})
    for f in ("category_code", "area_sqft", "beds", "rooms", "kg_per_day", "cycle", "mobile"):
        value = getattr(p, f)
        if value is not None and value != getattr(u, f):
            setattr(u, f, value)
            if f not in ("cycle", "mobile"):
                u.category_by = "OFFICER"
    note(db, ctx, "USER", no, f"Changed by the revenue section: {p.reason}")
    audit(db, ctx, "USER_CHANGED", "user", no, old, user_dict(u, names, {}))
    await find_bulk(db, ctx, [u])
    await db.commit()
    return {"message": "Saved. It counts from the next bill."}


@router.post("/users/{no}/close")
async def close_user(no: str, p: CloseUserIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("users.manage")
    u = await find_user(db, ctx, no, lock=True)
    if u.source != "OFFICE":
        raise bad_request(f"This account closes by itself when it ends in {SOURCE_TEXT[u.source]}.")
    if u.status == "CLOSED":
        raise bad_request("This account is already closed.")
    if p.closed_on > today():
        raise bad_request("Choose today or an earlier day.")
    u.status, u.closed_on, u.close_reason = "CLOSED", p.closed_on, p.reason
    note(db, ctx, "USER", no, f"Account closed: {p.reason}")
    audit(db, ctx, "USER_CLOSED", "user", no, None, {"reason": p.reason})
    await db.commit()
    return {"message": "Account closed. What is owed stays to be paid."}


# ------------------------------------------------------------------------------------------------
# Large generators and industry (UCH-FR-002, 021)
# ------------------------------------------------------------------------------------------------

@router.get("/bulk")
async def list_bulk(state: Optional[str] = Query(None), search: Optional[str] = Query(None), ward: Optional[str] = Query(None), hazardous: bool = Query(False), skip: int = Query(0, ge=0),
                    limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`state`: FOUND (to be registered), REGISTERED, CHECK (a check is due), FAILING."""
    ctx.require("users.view")
    base = select(UchUser, UchWaste).join(UchWaste, UchWaste.user_id == UchUser.id).where(UchUser.tenant_id == ctx.tenant_id, UchUser.status == "ACTIVE", ctx.in_scope(UchUser.ward_id), UchWaste.state != "NOT_BULK")
    if ward:
        base = base.where(UchUser.ward_id == ward)
    if hazardous:
        base = base.where(UchWaste.is_hazardous.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchUser.user_no, UchUser.name, UchUser.address, UchUser.licence_no, UchUser.upin, UchWaste.operator, UchWaste.authorisation_no)]))
    tests = {"FOUND": UchWaste.state == "FOUND", "REGISTERED": UchWaste.state == "REGISTERED", "CHECK": (UchWaste.state == "REGISTERED") & (UchWaste.check_by <= today()), "FAILING": UchWaste.complies.is_(False)}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[state.upper()]) if state and state.upper() in tests else base).order_by(UchWaste.state, UchWaste.daily_kg.desc(), UchUser.user_no), skip, limit)
    names, wards = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)
    return {**page([{**user_dict(u, names, wards), "waste": waste_dict(w)} for u, w in rows], total, skip, limit), "counts": counts}


@router.put("/users/{no}/waste")
async def register_waste(no: str, p: BulkIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bulk.manage")
    u = await find_user(db, ctx, no, lock=True)
    if u.source == "VENDOR":
        raise bad_request("This is for homes, shops, institutions and industry.")
    return await save_waste(db, ctx, u, p)


async def save_waste(db: AsyncSession, ctx: UchContext, u: UchUser, p: BulkIn) -> Dict:
    rule = await get_setting(db, ctx.tenant_id, "bulk")
    if p.authorised_to and p.authorised_to < today():
        raise bad_request("The authorisation for hazardous waste has run out. Enter the renewed one.")
    w = await db.get(UchWaste, u.id)
    first = w is None or w.state != "REGISTERED"
    if w is None:
        w = UchWaste(user_id=u.id, tenant_id=ctx.tenant_id, updated_by=ctx.username)
        db.add(w)
    for k, v in p.model_dump().items():
        setattr(w, k, v)
    w.is_bulk = p.daily_kg >= Decimal(str(rule["kgPerDay"])) or bool(w.is_bulk)
    w.state, w.updated_by = "REGISTERED", ctx.username
    if first or w.check_by is None:
        w.check_by = add_months(month_start(today()), int(rule["checkEveryMonths"]))
    u.kg_per_day = p.daily_kg
    note(db, ctx, "USER", u.user_no, f"Waste registered: {p.daily_kg:g} kg a day, {p.processed_kg:g} kg of it handled on site" + (f"; hazardous waste goes to {p.operator}" if p.is_hazardous else ""))
    audit(db, ctx, "WASTE_REGISTERED", "user", u.user_no, None, p.model_dump())
    await db.commit()
    return {"message": "Registered. Its next check is due by " + day_text(w.check_by) + "."}


@router.post("/users/{no}/waste/check")
async def check_waste(no: str, p: BulkCheckIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """An inspector looks at whether the waste is sorted and handled as registered."""
    ctx.require("bulk.manage")
    u = await find_user(db, ctx, no, lock=True)
    w = await db.get(UchWaste, u.id)
    if w is None:
        raise bad_request("Register its waste first.")
    if p.not_bulk:
        w.state, w.is_bulk, w.checked_on, w.check_note = "NOT_BULK", False, today(), p.note
    elif w.state != "REGISTERED":
        raise bad_request("Register its waste first.")
    else:
        w.complies, w.checked_on, w.check_note = p.complies, today(), p.note
        months = int((await get_setting(db, ctx.tenant_id, "bulk"))["checkEveryMonths"]) if p.complies else 1
        w.check_by = add_months(month_start(today()), months)
        if not p.complies:
            await tell(db, ctx.tenant_id, u.mobile, "WASTE_CHECK", f"The waste check at {u.name} ({no}) found: {p.note}. Put it right; it is checked again by {day_text(w.check_by)}.",
                       f"{u.name} ({no}) వద్ద తనిఖీలో లోపాలు కనుగొనబడ్డాయి. {day_text(w.check_by)} లోగా మళ్లీ తనిఖీ చేస్తాము.", ref=("USER", no))
    w.updated_by = ctx.username
    note(db, ctx, "USER", no, f"Waste check: {'not a large generator' if p.not_bulk else 'as it should be' if p.complies else 'not as it should be'}. {p.note}")
    audit(db, ctx, "WASTE_CHECKED", "user", no, None, p.model_dump())
    await db.commit()
    return {"message": "Check saved."}


# ------------------------------------------------------------------------------------------------
# Guest rooms that do not match (UCH-FR-015)
# ------------------------------------------------------------------------------------------------

MISMATCH_TEXT = {"LICENCE": "Differs from the licence", "LISTING": "Offered online", "UNDECLARED": "Licensed but not declared"}


@router.get("/mismatches")
async def list_mismatches(state: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("users.view")
    base = select(UchMismatch, UchUser).join(UchUser, UchUser.id == UchMismatch.user_id).where(UchMismatch.tenant_id == ctx.tenant_id, ctx.in_scope(UchUser.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchUser.user_no, UchUser.name, UchUser.address, UchUser.upin, UchMismatch.found, UchMismatch.found_ref)]))
    counts = {s: await db.scalar(select(func.count()).select_from(base.where(UchMismatch.state == s).subquery())) for s in ("OPEN", "SETTLED")}
    rows, total = await paginate(db, (base.where(UchMismatch.state == state.upper()) if state else base).order_by(UchMismatch.created_at.desc(), UchMismatch.id), skip, limit)
    names, wards = await categories(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)
    return {**page([{"id": m.id, "kind": m.kind, "kindText": MISMATCH_TEXT[m.kind], "declared": m.declared, "found": m.found, "state": m.state, "outcome": m.outcome, "settledBy": m.settled_by, "settledAt": m.settled_at,
                     "createdAt": m.created_at, "user": user_dict(u, names, wards), "latitude": u.latitude, "longitude": u.longitude} for m, u in rows], total, skip, limit), "counts": counts}


@router.post("/mismatches/{mismatch_id}/settle")
async def settle_mismatch(mismatch_id: str, p: SettleMismatchIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """After the inspection: the account keeps what was declared, or takes what was found."""
    ctx.require("bulk.manage")
    m = await db.scalar(select(UchMismatch).where(UchMismatch.tenant_id == ctx.tenant_id, UchMismatch.id == mismatch_id).with_for_update())
    if m is None:
        raise not_found("This was not found.")
    if m.state != "OPEN":
        raise bad_request("This is already settled.")
    u = await db.get(UchUser, m.user_id)
    if p.category_code and p.category_code not in await categories(db, ctx.tenant_id):
        raise bad_request("Choose a kind of user from the list.")
    for f in ("beds", "rooms", "category_code"):
        if getattr(p, f):
            setattr(u, f, getattr(p, f))
            u.category_by = "OFFICER"
    m.state, m.outcome, m.settled_by, m.settled_at = "SETTLED", p.outcome, ctx.username, utcnow()
    note(db, ctx, "USER", u.user_no, f"Guest rooms inspected: {p.outcome}")
    audit(db, ctx, "MISMATCH_SETTLED", "mismatch", m.id, None, p.model_dump())
    await db.commit()
    return {"message": "Settled. The next bill uses it."}
