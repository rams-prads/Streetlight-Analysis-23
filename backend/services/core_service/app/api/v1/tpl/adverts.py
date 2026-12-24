"""
Hoardings and event banners (SRS TPL-FR-017): the city's own sites and private ones, no-advertising zones, distance, safety and insurance, a yearly fee with
GST and a deposit, renewal, and taking down what has run out. A banner follows a booking of a User Charges ground or hall and lasts only a few days.
"""
import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, loads, not_found, page, paginate, today
from app.core.tpl_calc import inr, months_after, sqm, worth
from app.core.tpl_charges import advert_fee
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplSite
from app.db.tpl_models import TplCase
from app.db.uch_place_models import UchBooking, UchSpace
from app.schemas.tpl import SiteIn

from .cases import (
    COMMON_ENDS, COMMON_WAITS, FIELD, NONE, OFFICE, OWNER, Act, Flow, charge, close, common_acts, details, inform, issue, keep, move, new_case, pay_or, person_asks, ref_of, refuse_act, register, row, section, send_back_act, verdict,
)
from .check import Spot, find_spot, look_up
from .common import TplContext, audit, balances, day_te, day_text, get_setting, named, new_doc_no, note, tax_for, tpl_context, ward_here, ward_number, wards_of
from .forms import ask, option, options_of
from .jobs import JOBS
from .money import give_back
from .uploads import keep_papers
from .visits import plan_visit, visit_act, waiting_visit

router = APIRouter()
S = TplSite
STANDING = ("CHARGES", "LIVE", "RENEWAL", "EXPIRED")  # a permission that holds its place
MAIN_ROAD_M = 18


# ------------------------------------------------------------------------------------------------
# The city's sites
# ------------------------------------------------------------------------------------------------

async def _taken(db: AsyncSession, tenant_id: str) -> Dict[str, TplCase]:
    """site number -> the application that holds it."""
    out = {}
    for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.kind == "HOARDING", TplCase.state.in_(("OFFICE", "SENT_BACK", *STANDING))))).scalars().all():
        no = details(c).get("siteNo")
        if no and (no not in out or c.state in STANDING):
            out[no] = c
    return out


def site_dict(s: TplSite, adverts: Dict[str, Any], held: Optional[TplCase], wards: Dict[str, Any], show: bool) -> Dict[str, Any]:
    kind, zone = named(adverts["kinds"], s.kind) or {}, named(adverts["zones"], s.zone) or {}
    state = "TAKEN" if held and held.state in STANDING else "ASKED" if held else "FREE" if s.is_open else "CLOSED"
    return {"siteNo": s.site_no, "name": s.name, "kind": s.kind, "kindText": kind.get("name", s.kind), "zone": s.zone, "zoneText": zone.get("name", s.zone), "wardNumber": ward_number(wards, s.ward_id), "latitude": s.latitude, "longitude": s.longitude, "maxSqm": s.max_sqm,
            "yearly": advert_fee(adverts, s.kind, s.zone, s.max_sqm), "isOpen": s.is_open, "note": s.note, "state": state, "stateText": {"TAKEN": "Taken", "ASKED": "Asked for", "FREE": "Free", "CLOSED": "Not offered"}[state],
            "caseNo": held.case_no if held and show else None, "until": held.valid_until if held else None}


@router.get("/sites")
async def list_sites(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view", "portal.use")
    base = select(S).where(S.tenant_id == ctx.tenant_id, ctx.in_scope(S.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(S.site_no.ilike(like), S.name.ilike(like), S.note.ilike(like)))
    adverts, held, wards = await get_setting(db, ctx.tenant_id, "adverts"), await _taken(db, ctx.tenant_id), await wards_of(db, ctx.tenant_id)
    taken, asked = [no for no, c in held.items() if c.state in STANDING], [no for no, c in held.items() if c.state not in STANDING]
    views = {"all": [], "FREE": [S.is_open.is_(True), S.site_no.not_in(taken + asked)], "ASKED": [S.site_no.in_(asked)], "TAKEN": [S.site_no.in_(taken)], "CLOSED": [S.is_open.is_(False), S.site_no.not_in(taken + asked)]}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(*w).subquery())) or 0 for k, w in views.items()}
    rows, total = await paginate(db, base.where(*views.get((state or "all").upper(), [])).order_by(S.site_no), skip, limit)
    return {**page([site_dict(s, adverts, held.get(s.site_no), wards, not ctx.is_citizen) for s, in rows], total, skip, limit), "counts": counts}


async def _site_facts(db: AsyncSession, ctx: TplContext, p: SiteIn) -> Dict[str, Any]:
    adverts = await get_setting(db, ctx.tenant_id, "adverts")
    if named(adverts["kinds"], p.kind) is None or named(adverts["zones"], p.zone) is None:
        raise bad_request("Choose the kind and the zone from the list.")
    ward = await ward_here(db, ctx.tenant_id, p.latitude, p.longitude)
    if ward is None:
        raise bad_request("This place is outside the city's wards.")
    ctx.ensure_scope(ward)
    said = await look_up(db, ctx.tenant_id, Spot({"type": "Point", "coordinates": [p.longitude, p.latitude]}, ward_id=ward), shapes=False)
    if said["noAds"]:
        area = next((a["name"] for a in said["areas"] if a["effect"] == "ADS"), "a no-advertising zone")
        raise bad_request(f"Advertisements are not allowed here: {area}.")
    return {"name": p.name, "kind": p.kind, "zone": p.zone, "ward_id": ward, "latitude": p.latitude, "longitude": p.longitude, "max_sqm": p.max_sqm, "is_open": p.is_open, "note": p.note}


async def _apart(db: AsyncSession, tenant_id: str, lng: float, lat: float, but: str, metres: float) -> Optional[Tuple[str, int]]:
    """The nearest other site or permitted hoarding closer than the city allows."""
    near = [(f"site {s.site_no}", geo.distance_m((lng, lat), (s.longitude, s.latitude))) for s in (await db.execute(select(S).where(S.tenant_id == tenant_id, S.site_no != but, S.is_open.is_(True)))).scalars().all()]
    for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.kind == "HOARDING", TplCase.state.in_(STANDING), TplCase.case_no != but))).scalars().all():
        if details(c).get("siteNo") is None:
            near.append((c.case_no, geo.distance_m((lng, lat), (c.longitude, c.latitude))))
    name, away = min(near, key=lambda x: x[1], default=("", 1e9))
    return (name, round(away)) if away < metres else None


@router.post("/sites", status_code=201)
async def add_site(p: SiteIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("sites.manage")
    facts, adverts = await _site_facts(db, ctx, p), await get_setting(db, ctx.tenant_id, "adverts")
    near = await _apart(db, ctx.tenant_id, p.longitude, p.latitude, "", adverts["apartM"])
    if near:
        raise bad_request(f"This is only {near[1]} m from {near[0]}. Keep {adverts['apartM']:g} m between them.")
    s = TplSite(tenant_id=ctx.tenant_id, site_no=await new_doc_no(db, ctx.tenant_id, "THS", "ad-site"), created_by=ctx.username, **facts)
    db.add(s)
    audit(db, ctx, "SITE_ADDED", "ad-site", s.site_no, None, facts)
    await db.commit()
    return {"siteNo": s.site_no, "message": f"Site {s.site_no} added."}


@router.put("/sites/{site_no}")
async def change_site(site_no: str, p: SiteIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("sites.manage")
    s = await db.scalar(select(S).where(S.tenant_id == ctx.tenant_id, S.site_no == site_no.upper()).with_for_update())
    if s is None:
        raise not_found("This site was not found.")
    ctx.ensure_scope(s.ward_id)
    facts = await _site_facts(db, ctx, p)
    held = (await _taken(db, ctx.tenant_id)).get(s.site_no)
    if held and any(getattr(s, k) != facts[k] for k in ("kind", "zone", "latitude", "longitude", "max_sqm")):
        raise conflict(f"{held.case_no} holds this site. Its place, kind and size stay until that ends.")
    old = {k: getattr(s, k) for k in facts}
    for k, v in facts.items():
        setattr(s, k, v)
    audit(db, ctx, "SITE_CHANGED", "ad-site", s.site_no, old, facts)
    await db.commit()
    return {"message": f"Site {s.site_no} saved."}


# ------------------------------------------------------------------------------------------------
# Hoardings
# ------------------------------------------------------------------------------------------------

async def _asks(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    adverts, held = await get_setting(db, ctx.tenant_id, "adverts"), await _taken(db, ctx.tenant_id)
    kinds = {k["code"]: k for k in adverts["kinds"]}
    free = [s for s in (await db.execute(select(S).where(S.tenant_id == ctx.tenant_id, S.is_open.is_(True)).order_by(S.name))).scalars().all() if s.site_no not in held]
    own = {"where": "OWN"}
    return [ask("where", "Where it will stand", "choice", te="ఎక్కడ", value="SITE" if free else "OWN", options=[option("SITE", "On one of the city's sites", "నగర స్థలంలో"), option("OWN", "On private land or a building", "ప్రైవేటు స్థలం లేదా భవనంపై")]),
            ask("siteNo", "The site", "select", te="స్థలం", when={"where": "SITE"}, options=[option(s.site_no, f"{s.name}, up to {sqm(s.max_sqm)}", help=f"{kinds.get(s.kind, {}).get('name', s.kind)}, {inr(advert_fee(adverts, s.kind, s.zone, s.max_sqm))} a year") for s in free]),
            ask("adKind", "Kind", "select", te="రకం", when=own, options=options_of(adverts["kinds"])), ask("plot", "The place on the map", "shape", te="మ్యాప్‌లో స్థలం", shape="point", when=own),
            ask("widthM", "Width (m)", "number", te="వెడల్పు (మీ.)", min=0.5, max=40), ask("heightM", "Height (m)", "number", te="ఎత్తు (మీ.)", min=0.5, max=20), ask("faces", "Sides that show", "choice", te="కనిపించే వైపులు", value="1", options=[option("1", "One", "ఒకటి"), option("2", "Two", "రెండు")]),
            *person_asks(not ctx.is_citizen), ask("firm", "Company", te="సంస్థ", optional=True, max=150),
            ask("safeUntil", "Safety certificate valid until", "date", te="భద్రతా ధృవపత్రం గడువు", min=today().isoformat(), hint="From a licensed structural engineer"), ask("safety", "Safety certificate", "files", te="భద్రతా ధృవపత్రం"),
            ask("insuredUntil", "Insurance valid until", "date", te="బీమా గడువు", min=today().isoformat()), ask("insurance", "Insurance papers", "files", te="బీమా పత్రాలు"), ask("consent", "The owner's consent", "files", te="యజమాని సమ్మతి", when=own)]


async def _what(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Tuple[Spot, Dict[str, Any], Optional[TplSite]]:
    """The place, and the kind, zone and size the fee is worked out from."""
    adverts, size, site = await get_setting(db, ctx.tenant_id, "adverts"), round(float(v["widthM"]) * float(v["heightM"]), 2), None
    if v["where"] == "SITE":
        site = await db.scalar(select(S).where(S.tenant_id == ctx.tenant_id, S.site_no == v["siteNo"]).with_for_update())
        if site is None or not site.is_open or site.site_no in await _taken(db, ctx.tenant_id):
            raise conflict("Someone else has just asked for this site. Choose another.")
        if size > site.max_sqm + 0.01:
            raise bad_request(f"This site takes up to {sqm(site.max_sqm)}. Yours is {sqm(size)}.")
        spot = Spot({"type": "Point", "coordinates": [site.longitude, site.latitude]}, True, ward_id=site.ward_id, address=site.name)
        return spot, {"siteNo": site.site_no, "adKind": site.kind, "zone": site.zone, "sizeSqm": size}, site
    spot = await find_spot(db, ctx.tenant_id, geometry=v["plot"])
    if spot.ward_id is None:
        raise bad_request("This place is outside the city's wards.")
    road = (await look_up(db, ctx.tenant_id, spot, shapes=False)).get("road") or {}
    codes = [z["code"] for z in adverts["zones"]]  # the first zone is the main roads
    main = (road.get("plannedWidthM") or road.get("widthM") or 0) >= MAIN_ROAD_M
    return spot, {"siteNo": None, "adKind": v["adKind"], "zone": codes[0] if main else codes[-1], "sizeSqm": size}, None


async def _year(db: AsyncSession, ctx: TplContext, d: Dict[str, Any]) -> Tuple[Any, Any]:
    fee = advert_fee(await get_setting(db, ctx.tenant_id, "adverts"), d["adKind"], d["zone"], d["sizeSqm"] * int(d.get("faces") or 1))
    return fee, (await tax_for(db, ctx, "ADVERT", fee))[1]


async def _preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    _, what, _ = await _what(db, ctx, v)
    fee, tax = await _year(db, ctx, {**what, "faces": v["faces"]})
    deposit = (await get_setting(db, ctx.tenant_id, "adverts"))["deposit"]
    return {"rows": [{"label": "Size", "labelTe": "పరిమాణం", "value": sqm(what["sizeSqm"]) + (", both sides" if v["faces"] == "2" else "")}, {"label": "Fee for a year", "labelTe": "ఏడాది రుసుము", "value": inr(fee)}, {"label": "GST", "labelTe": "జీఎస్టీ", "value": inr(tax)},
                     {"label": "Deposit, returned at the end", "labelTe": "డిపాజిట్ (తిరిగి ఇస్తారు)", "value": inr(deposit)}, {"label": "To pay if it is approved", "labelTe": "ఆమోదిస్తే చెల్లించాలి", "value": inr(fee + tax + worth(deposit, 1)), "strong": True}]}


async def _start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    spot, what, _ = await _what(db, ctx, v)
    kind = named((await get_setting(db, ctx.tenant_id, "adverts"))["kinds"], what["adKind"])
    where = spot.address or "private land"  # a city site gives its name
    case = await new_case(db, ctx, "HOARDING", title=f"{kind['name']} at {where}", title_te=f"{kind.get('nameTe') or kind['name']}: {spot.address or 'ప్రైవేటు స్థలం'}", state="OFFICE", spot=spot, v=v,
                          more={**what, "widthM": float(v["widthM"]), "heightM": float(v["heightM"]), "faces": int(v["faces"]), "safeUntil": v["safeUntil"], "insuredUntil": v["insuredUntil"]})
    for key, code, title in (("safety", "SAFETY", "Safety certificate"), ("insurance", "INSURANCE", "Insurance"), ("consent", "CONSENT", "The owner's consent")):
        keep_papers(db, ctx, "CASE", case.case_no, v.get(key), code, title)
    return case


async def _checks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    if case.state not in ("OFFICE", "SENT_BACK"):
        return []
    d, a, adverts, out = details(case), loads(case.checks_json, {}), await get_setting(db, ctx.tenant_id, "adverts"), []
    zone = next((x["name"] for x in a.get("areas") or [] if x["effect"] == "ADS"), None)
    out.append(verdict("fail", "Where it stands", f"No advertisements are allowed here: {zone}.", "Protected areas", "స్థలం", f"ఇక్కడ ప్రకటనలు అనుమతించరు: {zone}.") if a.get("noAds") else
               verdict("ok", "Where it stands", "Outside every no-advertising zone.", "Protected areas", "స్థలం", "ప్రకటన నిషేధ ప్రాంతాల వెలుపల ఉంది."))
    near = await _apart(db, ctx.tenant_id, case.longitude, case.latitude, d.get("siteNo") or case.case_no, adverts["apartM"])
    out.append(verdict("fail" if not d.get("siteNo") else "warn", "Distance", f"{near[0]} is only {near[1]} m away; {adverts['apartM']:g} m is needed.", "Advertisement rules", "దూరం", f"{near[0]} కేవలం {near[1]} మీ. దూరంలో ఉంది; {adverts['apartM']:g} మీ. కావాలి.") if near else
               verdict("ok", "Distance", f"No other hoarding within {adverts['apartM']:g} m.", "Advertisement rules", "దూరం", f"{adverts['apartM']:g} మీ. లోపు మరో హోర్డింగ్ లేదు."))
    year = months_after(today(), 12)
    for key, what, te in (("safeUntil", "Safety certificate", "భద్రతా ధృవపత్రం"), ("insuredUntil", "Insurance", "బీమా")):
        until = datetime.date.fromisoformat(d[key])
        out.append(verdict("fail" if until < today() else "warn" if until < year else "ok", what, f"Valid until {day_text(until)}" + (", before the year is over: a new one is needed then." if today() <= until < year else "."), "Advertisement rules", te, f"{day_te(until)} వరకు చెల్లుతుంది."))
    return out


async def _blocked(db: AsyncSession, ctx: TplContext, case: TplCase) -> Optional[str]:
    return next((c["text"] for c in await _checks(db, ctx, case) if c["state"] == "fail"), None)


async def _approve_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    return [ask("zone", "Zone for the fee", "select", options=options_of((await get_setting(db, ctx.tenant_id, "adverts"))["zones"]), value=details(case)["zone"]), ask("conditions", "Conditions", "long", optional=True, max=1000)]


async def _charge_year(db: AsyncSession, ctx: TplContext, case: TplCase, deposit: Any = 0) -> Any:
    fee, tax = await _year(db, ctx, details(case))
    await charge(db, ctx, case, "ADVERT_FEE", fee, "Advertisement fee for a year", gst=tax, deposit=deposit)
    return fee + tax + worth(deposit, 1)


async def _approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, zone=v["zone"], conditions=v.get("conditions"), signedBy=ctx.username)
    due = await _charge_year(db, ctx, case, (await get_setting(db, ctx.tenant_id, "adverts"))["deposit"])
    note(db, ctx, "CASE", case.case_no, "Approved by the planning office", te="ప్రణాళికా కార్యాలయం ఆమోదించింది")
    await pay_or(db, ctx, case, "LIVE", at="CHARGES")
    await inform(db, case, "CHARGES", f"Your advertisement {case.case_no} is approved. Pay {inr(due)} and it may be put up.", f"మీ ప్రకటన {case.case_no} ఆమోదం పొందింది. {inr(due)} చెల్లించి ఏర్పాటు చేయవచ్చు.")
    return f"Approved. {inr(due)} is to be paid."


async def _live(db: AsyncSession, ctx: TplContext, case: TplCase, until: datetime.date) -> None:
    case.valid_until, case.state, case.waits_for, case.due_on, case.closed_on = until, "LIVE", NONE, None, today()


async def _paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "CHARGES":
        if case.document_no is None or details(case).get("reissue"):
            issue(case, await new_doc_no(db, ctx.tenant_id, "TAP", "ad-permit"), months_after(today(), 12))
        await _live(db, ctx, case, case.valid_until)
        from .money import hold_deposit
        await hold_deposit(db, ctx, ref_of(case), (await get_setting(db, ctx.tenant_id, "adverts"))["deposit"])
        note(db, ctx, "CASE", case.case_no, f"Permission {case.document_no} until {day_text(case.valid_until)}", te=f"అనుమతి {case.document_no}, {day_te(case.valid_until)} వరకు")
        await inform(db, case, "AD_LIVE", f"Your advertisement may be put up: permission {case.document_no} until {day_text(case.valid_until)}. Show the number on it.", f"మీ ప్రకటన ఏర్పాటు చేయవచ్చు: అనుమతి {case.document_no}, {day_te(case.valid_until)} వరకు. దానిపై ఈ నంబరు చూపండి.")
    elif case.state == "RENEWAL":
        before = case.valid_until
        # a year from the last day, so that renewing early loses nothing; from today when it had already run out
        await _live(db, ctx, case, months_after(max(before, today()), 12))
        keep(case, before=before)
        note(db, ctx, "CASE", case.case_no, f"Renewed until {day_text(case.valid_until)}", te=f"{day_te(case.valid_until)} వరకు పునరుద్ధరించారు")
    elif case.state == "COST":
        await _gone(db, ctx, case, "The city's cost was paid")


async def _unpaid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """A cheque came back: the year it paid for has not begun."""
    if case.state != "LIVE":
        return
    d = details(case)
    if d.get("before"):
        case.valid_until, case.closed_on = datetime.date.fromisoformat(d["before"]), None
        keep(case, before=None)
        await move(db, ctx, case, "RENEWAL")
    else:
        case.closed_on = None
        keep(case, reissue=True)
        case.document_no = case.document_code = case.issued_on = case.valid_until = None
        await move(db, ctx, case, "CHARGES")
    note(db, ctx, "CASE", case.case_no, "The payment did not stand: the permission waits for it again", te="చెల్లింపు చెల్లలేదు: అనుమతి మళ్లీ చెల్లింపు కోసం వేచి ఉంది")


async def _renew_shown(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
    return case.valid_until is not None and (case.valid_until - today()).days <= int((await get_setting(db, ctx.tenant_id, "adverts"))["remindDays"])


RENEW = (ask("safeUntil", "New safety certificate valid until", "date", te="కొత్త భద్రతా ధృవపత్రం గడువు", min="tomorrow"), ask("safety", "Safety certificate", "files", te="భద్రతా ధృవపత్రం"),
         ask("insuredUntil", "Insurance valid until", "date", te="బీమా గడువు", min="tomorrow"), ask("insurance", "Insurance papers", "files", te="బీమా పత్రాలు"))


async def _renew(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, safeUntil=v["safeUntil"], insuredUntil=v["insuredUntil"])
    keep_papers(db, ctx, "CASE", case.case_no, v["safety"], "SAFETY", "Safety certificate for the renewal")
    keep_papers(db, ctx, "CASE", case.case_no, v["insurance"], "INSURANCE", "Insurance for the renewal")
    due = await _charge_year(db, ctx, case)
    case.closed_on = None
    await move(db, ctx, case, "RENEWAL")
    note(db, ctx, "CASE", case.case_no, "Renewal asked for", te="పునరుద్ధరణ కోరారు")
    return f"Pay {inr(due)} and the permission runs a year longer."


# taking down

DOWN = ask("gone", "What happened", "choice", options=[option("OWNER", "The owner has taken it down"), option("CITY", "We took it down now", help="The cost is charged"), option("STILL", "It is still standing")])


async def _visit_asks(db: AsyncSession, ctx: TplContext, case: TplCase, purpose: str) -> List[Dict[str, Any]]:
    return [DOWN] if purpose == "REMOVAL" else []


async def _visited(db: AsyncSession, ctx: TplContext, case: TplCase, visit: Any, found: Dict[str, Any]) -> Optional[str]:
    said = found.get("gone")
    if said == "OWNER":
        await _gone(db, ctx, case, "Taken down by the owner")
        return "Reported. The case is closed."
    if said == "CITY":
        return await _city_removed(db, ctx, case)
    if said == "STILL":
        case.waits_for = OFFICE
        return "Reported. The office will plan its removal."
    return None


async def _city_removed(db: AsyncSession, ctx: TplContext, case: TplCase) -> str:
    """The city took it down: its cost comes out of the deposit first."""
    cost = worth((await get_setting(db, ctx.tenant_id, "adverts"))["removalCost"], 1)
    await charge(db, ctx, case, "REMOVAL_COST", cost, "Taken down by the city")
    note(db, ctx, "CASE", case.case_no, f"Taken down by the city at a cost of {inr(cost)}", te=f"నగరపాలక సంస్థ తొలగించింది, ఖర్చు {inr(cost)}")
    case.closed_on = None
    await pay_or(db, ctx, case, "COST", at="COST")
    await inform(db, case, "TAKEN_DOWN", f"Your advertisement {case.case_no} was taken down by the city. {inr(cost)} is to be paid before the deposit is returned.", f"మీ ప్రకటన {case.case_no}ను నగరపాలక సంస్థ తొలగించింది. డిపాజిట్ తిరిగి ఇచ్చే ముందు {inr(cost)} చెల్లించాలి.")
    return f"Reported. {inr(cost)} is charged for taking it down."


async def _gone(db: AsyncSession, ctx: TplContext, case: TplCase, how: str) -> None:
    close(case, "REMOVED")
    held = -(await balances(db, ctx.tenant_id, "CASE", case.case_no)).get("DEPOSIT", 0)
    if held > 0:
        await give_back(db, ctx, ref_of(case), "DEPOSIT", held, f"Deposit returned: {how}")
    more, more_te = (f". The deposit of {inr(held)} goes back", f". డిపాజిట్ {inr(held)} తిరిగి ఇస్తారు") if held > 0 else ("", "")
    note(db, ctx, "CASE", case.case_no, f"{how}{more}", te=f"తొలగించారు{more_te}")
    if held > 0:
        await inform(db, case, "DEPOSIT_BACK", f"{case.case_no} is closed. The deposit of {inr(held)} will be paid back.", f"{case.case_no} ముగిసింది. డిపాజిట్ {inr(held)} తిరిగి చెల్లిస్తారు.")


async def _taken_down(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep_papers(db, ctx, "CASE", case.case_no, v["photos"], "PHOTO", "The place after it was taken down")
    await _gone(db, ctx, case, "Taken down by the owner")
    return "Closed. The deposit goes to Finance to be paid back."


async def ads_over(db: AsyncSession, ctx: TplContext) -> int:
    """Nightly: reminders before the last day, and what has run out goes on the inspector's list."""
    remind, n = int((await get_setting(db, ctx.tenant_id, "adverts"))["remindDays"]), 0
    for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind.in_(("HOARDING", "BANNER")), TplCase.state.in_(("LIVE", "RENEWAL")), TplCase.valid_until.is_not(None)))).scalars().all():
        left = (c.valid_until - today()).days
        if left < 0:
            c.closed_on = None
            if c.state == "RENEWAL":
                from .cases import undo_unpaid
                await undo_unpaid(db, ctx, c)  # the year it asked for never began
            await move(db, ctx, c, "EXPIRED")
            note(db, ctx, "CASE", c.case_no, f"Permission ran out on {day_text(c.valid_until)}", te=f"{day_te(c.valid_until)}న అనుమతి ముగిసింది")
            if not await waiting_visit(db, ctx.tenant_id, c.case_no):
                await plan_visit(db, ctx, c, "REMOVAL", today() + datetime.timedelta(days=3), None, f"See that it is taken down: {c.title}")
            await inform(db, c, "AD_OVER", f"The permission for {c.case_no} is over. Take it down now, or the city does it at your cost.", f"{c.case_no} అనుమతి ముగిసింది. వెంటనే తొలగించండి, లేదంటే మీ ఖర్చుతో నగరపాలక సంస్థ తొలగిస్తుంది.", once=f"over:{c.case_no}:{c.valid_until}")
            n += 1
        elif c.kind == "HOARDING" and c.state == "LIVE" and left <= remind:
            await inform(db, c, "AD_REMIND", f"The permission for {c.case_no} ends on {day_text(c.valid_until)}. Renew it before then.", f"{c.case_no} అనుమతి {day_te(c.valid_until)}న ముగుస్తుంది. ఆలోపు పునరుద్ధరించుకోండి.", once=f"remind:{c.case_no}:{c.valid_until}")
    return n


JOBS["advertsOver"] = ads_over


async def _facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d, adverts = details(case), await get_setting(db, ctx.tenant_id, "adverts")
    kind, day = named(adverts["kinds"], d["adKind"]) or {}, lambda k: day_text(datetime.date.fromisoformat(d[k])) if d.get(k) else None
    return [section("The advertisement", [row("Kind", kind.get("name"), "రకం"), row("Site", d.get("siteNo") or "Private land or building", "స్థలం"), row("Size", f"{d['widthM']:g} m by {d['heightM']:g} m, {sqm(d['sizeSqm'])}" + (", two sides" if d.get("faces") == 2 else ""), "పరిమాణం"),
                                          row("Zone for the fee", (named(adverts["zones"], d["zone"]) or {}).get("name"), "రుసుము జోన్"), row("Address", case.address, "చిరునామా"), row("Company", case.firm, "సంస్థ")], "ప్రకటన"),
            section("Safety", [row("Certificate valid until", day("safeUntil"), "ధృవపత్రం గడువు"), row("Insured until", day("insuredUntil"), "బీమా గడువు"), row("Conditions", d.get("conditions"), "షరతులు")], "భద్రత")]


async def _paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    kind = named((await get_setting(db, ctx.tenant_id, "adverts"))["kinds"], d["adKind"]) or {}
    return {"title": "Permission for an advertisement", "titleTe": "ప్రకటన అనుమతి", "says": f"The advertisement below may stand until {day_text(case.valid_until)}.",
            "rows": [x for x in (row("Kind", kind.get("name"), "రకం"), row("Site", d.get("siteNo"), "స్థలం"), row("Size", f"{d['widthM']:g} m by {d['heightM']:g} m" + (", two sides" if d.get("faces") == 2 else ""), "పరిమాణం"), row("Conditions", d.get("conditions"))) if x["value"]],
            "signedBy": d.get("signedBy"), "notes": ["Show this number on the advertisement.", "It must come down on the last day unless it is renewed."]}


ENDS = {**COMMON_ENDS, "RENEWAL": ("Renewal to pay", "పునరుద్ధరణ చెల్లించాలి"), "EXPIRED": ("Permission over", "అనుమతి ముగిసింది"), "COST": ("Removal cost to pay", "తొలగింపు ఖర్చు చెల్లించాలి"), "REMOVED": ("Taken down", "తొలగించబడింది")}
WAITS = {**COMMON_WAITS, "OFFICE": (OFFICE, "HOARDING"), "CHARGES": ("PERSON", "PAY"), "RENEWAL": ("PERSON", "PAY"), "COST": ("PERSON", "PAY"), "EXPIRED": (FIELD, "HOARDING")}
PHOTOS = (ask("photos", "Photos of the place", "files"),)

register(Flow(
    "HOARDING", "THO", "Hoarding or sign", "హోర్డింగ్ లేదా బోర్డు", "ADVERTS",
    steps=[("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("CHARGES", "Pay the yearly fee", "వార్షిక రుసుము చెల్లించండి"), ("LIVE", "Permitted", "అనుమతించబడింది")],
    ends=ENDS, waits=WAITS, open_by=("portal.use", "cases.open"), asks=_asks, start=_start, paid=_paid, unpaid=_unpaid, facts=_facts, checks=_checks, paper=_paper, preview=_preview, preview_of=("where", "siteNo", "adKind", "plot", "widthM", "heightM", "faces"), visit_asks=_visit_asks, visited=_visited, reopens=True,
    acts=[Act("APPROVE", "Approve", ("OFFICE",), "cases.work", _approve, _approve_asks, "main", locked=_blocked, intro="The yearly fee, GST and the deposit are charged. The permission starts when they are paid."),
          Act("RENEW", "Renew for a year", ("LIVE", "EXPIRED"), OWNER, _renew, RENEW, "main", show=_renew_shown, te="ఏడాది పునరుద్ధరించండి"),
          Act("TAKEN_DOWN", "It is taken down", ("LIVE", "EXPIRED"), "cases.work", _taken_down, PHOTOS, intro="The deposit goes back to the owner."),
          visit_act("EXPIRED", purpose="REMOVAL", label="Plan its removal", tone="main"), visit_act("OFFICE", "LIVE"), send_back_act("OFFICE"), refuse_act("OFFICE"), *common_acts("OFFICE", "CHARGES")],
    about="A hoarding, digital screen or large sign, on a city site or on private land.", about_te="నగర స్థలంలో లేదా ప్రైవేటు స్థలంలో హోర్డింగ్, డిజిటల్ తెర లేదా పెద్ద బోర్డు."))


# ------------------------------------------------------------------------------------------------
# Banners for an event
# ------------------------------------------------------------------------------------------------

async def _booking(db: AsyncSession, ctx: TplContext, no: str) -> Tuple[UchBooking, UchSpace]:
    b = await db.scalar(select(UchBooking).where(UchBooking.tenant_id == ctx.tenant_id, UchBooking.booking_no == no.strip().upper()))
    if b is None or (ctx.is_citizen and b.username != ctx.username):
        raise not_found("This booking was not found. Give the number on your booking of a ground or hall.")
    if b.state != "BOOKED":
        raise bad_request("The booking is not confirmed and paid yet." if b.state in ("ASKED", "CONFIRMED") else "This booking has ended.")
    if b.ends_at.date() < today():
        raise bad_request("This event is over.")
    return b, await db.get(UchSpace, b.space_id)


BANNER_ASKS = (ask("bookingNo", "Booking number of the ground or hall", te="మైదానం లేదా హాలు బుకింగ్ నంబరు", min=4, max=40, hint="From User Charges"), ask("count", "How many banners", "number", te="ఎన్ని బ్యానర్లు", min=1, max=100, value=1),
               ask("widthM", "Width of each (m)", "number", te="ఒక్కోదాని వెడల్పు (మీ.)", min=0.3, max=12), ask("heightM", "Height of each (m)", "number", te="ఒక్కోదాని ఎత్తు (మీ.)", min=0.3, max=12), ask("says", "What they will say", "long", te="వాటిపై రాసేది", min=3, max=500),
               ask("places", "Where they will hang", "long", te="ఎక్కడ కడతారు", min=3, max=500, hint="Not on trees, traffic signs or electric poles"))


async def _banner(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    b, space = await _booking(db, ctx, v["bookingNo"])
    adverts = await get_setting(db, ctx.tenant_id, "adverts")
    until = b.ends_at.date()
    since = max(today(), until - datetime.timedelta(days=int(adverts["bannerDays"]) - 1))
    days, size = (until - since).days + 1, round(float(v["widthM"]) * float(v["heightM"]) * int(v["count"]), 2)
    fee = worth(adverts["bannerPerSqmDay"], size * days)
    return {"booking": b, "space": space, "since": since, "until": until, "days": days, "size": size, "fee": fee, "tax": (await tax_for(db, ctx, "ADVERT", fee))[1]}


async def _banner_preview(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> Dict[str, Any]:
    x = await _banner(db, ctx, v)
    return {"rows": [{"label": "Event", "labelTe": "కార్యక్రమం", "value": f"{x['booking'].title}, {x['space'].name}"}, {"label": "They may hang", "labelTe": "వ్యవధి", "value": f"{day_text(x['since'])} to {day_text(x['until'])}"}, {"label": "Size of all", "labelTe": "మొత్తం పరిమాణం", "value": sqm(x["size"])},
                     {"label": "Fee with GST", "labelTe": "జీఎస్టీతో రుసుము", "value": inr(x["fee"] + x["tax"]), "strong": True}]}


async def _banner_start(db: AsyncSession, ctx: TplContext, v: Dict[str, Any]) -> TplCase:
    x = await _banner(db, ctx, v)
    b, space = x["booking"], x["space"]
    if await db.scalar(select(TplCase.id).where(TplCase.tenant_id == ctx.tenant_id, TplCase.kind == "BANNER", TplCase.source_no == b.booking_no, TplCase.state.not_in(("REFUSED", "WITHDRAWN")))):
        raise conflict("Banners for this booking are already asked for.")
    spot = Spot({"type": "Point", "coordinates": [space.longitude, space.latitude]}, True, ward_id=b.ward_id, address=space.name) if space.latitude is not None else None
    case = await new_case(db, ctx, "BANNER", title=f"Banners for {b.title}", title_te=f"{b.title}: బ్యానర్లు", state="OFFICE", spot=spot, v={**v, "person": b.organiser, "mobile": b.mobile}, source_no=b.booking_no,
                          more={"bookingNo": b.booking_no, "place": space.name, "count": int(v["count"]), "widthM": float(v["widthM"]), "heightM": float(v["heightM"]), "says": v["says"], "places": v["places"], "since": x["since"], "until": x["until"], "days": x["days"], "sizeSqm": x["size"]})
    case.ward_id = b.ward_id
    return case


async def _banner_approve(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    keep(case, conditions=v.get("conditions"), signedBy=ctx.username)
    note(db, ctx, "CASE", case.case_no, "Approved by the planning office", te="ప్రణాళికా కార్యాలయం ఆమోదించింది")
    d = details(case)
    fee = worth((await get_setting(db, ctx.tenant_id, "adverts"))["bannerPerSqmDay"], d["sizeSqm"] * d["days"])
    await charge(db, ctx, case, "ADVERT_FEE", fee, f"Banners: {sqm(d['sizeSqm'])} for {d['days']} days", gst=(await tax_for(db, ctx, "ADVERT", fee))[1])
    if await pay_or(db, ctx, case, "LIVE", at="CHARGES"):
        await inform(db, case, "CHARGES", f"Your banners {case.case_no} are approved. Pay the fee before they go up.", f"మీ బ్యానర్లు {case.case_no} ఆమోదం పొందాయి. కట్టే ముందు రుసుము చెల్లించండి.")
        return "Approved. The organiser has been told to pay."
    await _banner_live(db, ctx, case)
    return "Approved."


async def _banner_live(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    until = datetime.date.fromisoformat(details(case)["until"])
    issue(case, await new_doc_no(db, ctx.tenant_id, "TBP", "banner-permit"), until)
    case.state, case.waits_for, case.due_on, case.closed_on = "LIVE", NONE, None, today()
    note(db, ctx, "CASE", case.case_no, f"Permission {case.document_no} until {day_text(until)}", te=f"అనుమతి {case.document_no}, {day_te(until)} వరకు")


async def _banner_paid(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    if case.state == "CHARGES":
        await _banner_live(db, ctx, case)
    elif case.state == "COST":
        await _gone(db, ctx, case, "The city's cost was paid")


async def _banner_facts(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    d = details(case)
    return [section("The banners", [row("Event place", d["place"], "కార్యక్రమ స్థలం"), row("Booking", d["bookingNo"], "బుకింగ్"), row("Banners", f"{d['count']}, each {d['widthM']:g} m by {d['heightM']:g} m", "బ్యానర్లు"), row("What they say", d["says"], "వాటిపై రాసేది"), row("Where", d["places"], "ఎక్కడ"),
                                    row("Days", f"{day_text(datetime.date.fromisoformat(d['since']))} to {day_text(datetime.date.fromisoformat(d['until']))}", "రోజులు"), row("Conditions", d.get("conditions"), "షరతులు")], "బ్యానర్లు")]


async def _banner_paper(db: AsyncSession, ctx: TplContext, case: TplCase) -> Dict[str, Any]:
    d = details(case)
    return {"title": "Permission for event banners", "titleTe": "కార్యక్రమ బ్యానర్ల అనుమతి", "says": f"{d['count']} banners may hang until {day_text(case.valid_until)}.", "rows": [row("Event", case.title), row("Place", d["place"]), row("Size of each", f"{d['widthM']:g} m by {d['heightM']:g} m"), row("Where", d["places"])],
            "signedBy": d.get("signedBy"), "notes": ["They must come down on the last day."]}


register(Flow(
    "BANNER", "TBN", "Banners for an event", "కార్యక్రమ బ్యానర్లు", "ADVERTS",
    steps=[("OFFICE", "Checked by the office", "కార్యాలయ పరిశీలన"), ("CHARGES", "Pay the fee", "రుసుము చెల్లించండి"), ("LIVE", "Permitted", "అనుమతించబడింది")],
    ends=ENDS, waits=WAITS, open_by=("portal.use", "cases.open"), asks=BANNER_ASKS, start=_banner_start, paid=_banner_paid, facts=_banner_facts, paper=_banner_paper, preview=_banner_preview, preview_of=("bookingNo", "count", "widthM", "heightM"), visit_asks=_visit_asks, visited=_visited, reopens=True,
    acts=[Act("APPROVE", "Approve", ("OFFICE",), "cases.work", _banner_approve, (ask("conditions", "Conditions", "long", optional=True, max=1000),), "main"), Act("TAKEN_DOWN", "They are taken down", ("EXPIRED",), "cases.work", _taken_down, PHOTOS),
          visit_act("EXPIRED", purpose="REMOVAL", label="Plan their removal", tone="main"), refuse_act("OFFICE"), *common_acts("OFFICE", "CHARGES")],
    about="Banners for a few days around an event in a ground or hall you have booked.", about_te="మీరు బుక్ చేసుకున్న మైదానం లేదా హాలులో కార్యక్రమానికి కొద్ది రోజుల బ్యానర్లు."))
