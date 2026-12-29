"""
The trader's side (TRL-T01 to T04, T19, T21): apply for a licence, see the fee worked out as you type, pay, and print the
licence. A general trade's licence is issued the moment it is paid, on the trader's self-certification; other trades go to
the licensing desk and are paid for once approved. A trader sees only their own applications and licences.
"""
import datetime
import re
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.trl_calc import band_labels, due_date, licence_year_of, temporary_days, udyam_problem, year_end, year_label
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (
    TrlBusinessProfile,
    TrlApplication, TrlCase, TrlCitizenLink, TrlEstablishment, TrlLicenceYear, TrlRegistration, TrlTradeCategory, TrlTradeClass,
)
from app.schemas.trl import ApplicationIn, GstIn, LicenceClaim, PayIn, RegistrationIn, ResendIn

from . import siting
from .common import TrlContext, audit, get_setting, gst_on_fee, new_application_no, person_name, trl_context
from .fees import schedule_on
from .requirements import business_problem, documents_missing, evaluate
from .licensing import (
    GST, add_note, application_detail, application_row, certificate_of, clean_gstin, due_on, find_property, gstin_problem_here, issue_on_payment,
    limit_days_of, needed_kinds, needs_of, property_facts, quote_fee, registration_kinds, road_from_address, working_of,
)
from app.db.trl_more_models import TrlEnterprise, TrlSpot
from .ahead import ahead_view
from .enterprise import _years_on, lets_of, read_enterprise
from .publish import check_spot, floors_of, spot_of, spot_view
from .uploads import document_path, store_upload, upload_exists

router = APIRouter(prefix="/portal")


def _digits(mobile: Optional[str]) -> str:
    return "".join(ch for ch in (mobile or "") if ch.isdigit())[-10:]


async def _own_property_links(db: AsyncSession, ctx: TrlContext):
    """The trader's own properties, as they proved them in Property Tax (property number and the owner's mobile)."""
    from app.db.ptx_models import PtxCitizenLink, PtxProperty
    return (await db.execute(select(PtxProperty, PtxCitizenLink).join(PtxCitizenLink, PtxCitizenLink.property_id == PtxProperty.id)
                             .where(PtxCitizenLink.tenant_id == ctx.tenant_id, func.lower(PtxCitizenLink.username) == ctx.username.lower(),
                                    PtxCitizenLink.relation == "OWN", PtxProperty.status == "ACTIVE")
                             .order_by(PtxProperty.upin))).all()


async def _mine(db: AsyncSession, ctx: TrlContext, number: str, *, lock: bool = False) -> TrlApplication:
    stmt = select(TrlApplication).where(TrlApplication.tenant_id == ctx.tenant_id, func.upper(TrlApplication.application_no) == number.strip().upper(),
                                        func.lower(TrlApplication.submitted_by) == ctx.username.lower())
    if lock:
        stmt = stmt.with_for_update()
    app = await db.scalar(stmt)
    if app is None:
        raise not_found(f"You have no application {number}.")
    return app


@router.get("/setup")
async def portal_setup(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What the apply form needs: the licence year, road-width bands, registration kinds, the statements to confirm, and wards."""
    ctx.require("portal.use")
    now = today()
    year = licence_year_of(now)
    schedule = await schedule_on(db, ctx.tenant_id, now)
    rules = loads(schedule.rules_json, {}) if schedule else {}
    wards = (await db.execute(select(Ward).where(Ward.tenant_id == ctx.tenant_id).order_by(Ward.ward_number))).scalars().all()
    return {
        "name": await person_name(db, ctx.username), "today": now, "yearLabel": year_label(year), "yearEnds": year_end(year),
        "feeSource": schedule.source if schedule else "NONE", "roadBands": band_labels(rules) if rules.get("roadBands") else [],
        "minimumFee": rules.get("minimumFee", 0), "temporaryPerDay": rules.get("temporaryPerDay", 0), "msmePercent": rules.get("msmePercent", 0),
        "msmeYears": rules.get("msmeYears", 0), "registrationKinds": list((await registration_kinds(db, ctx.tenant_id)).values()),
        "spotKinds": await get_setting(db, ctx.tenant_id, "spotKinds"), "enterprise": await get_setting(db, ctx.tenant_id, "enterprise"),
        "declarations": await get_setting(db, ctx.tenant_id, "declarations"), "temporary": await get_setting(db, ctx.tenant_id, "temporary"),
        "partArea": await get_setting(db, ctx.tenant_id, "partArea"),
        "constitutions": [{"code": k["code"], "name": k["name"]} for k in (await get_setting(db, ctx.tenant_id, "requirements")).get("constitutions") or []],
        "wards": [{"id": w.id, "number": w.ward_number, "name": w.ward_name} for w in wards],
    }


@router.get("/properties")
async def my_properties(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The trader's own properties from Property Tax (I-27), so the place is chosen with one click."""
    ctx.require("portal.use")
    rows = await _own_property_links(db, ctx)
    if search and search.strip():
        term = search.strip().lower()
        rows = [r for r in rows if term in (r[0].upin or "").lower() or term in (r[0].address or "").lower()]
    items = []
    for prop, link in rows[skip:skip + limit]:
        facts = await property_facts(db, prop)
        items.append({**facts, "yours": True, "mobile": link.mobile_number, "roadName": road_from_address(prop)})
    return page(items, len(rows), skip, limit)


@router.get("/property")
async def find_place(number: str = Query(..., min_length=3, max_length=60), ctx: TrlContext = Depends(trl_context),
                     db: AsyncSession = Depends(get_read_db)):
    """A property by its number, for a trader who rents: its address and built area, and the owner's name shortened."""
    ctx.require("portal.use")
    prop = await find_property(db, ctx.tenant_id, number)
    if prop is None:
        raise not_found("No property with that number. Check the number on the property tax bill.")
    own = {p.id: link for p, link in await _own_property_links(db, ctx)}
    facts = await property_facts(db, prop, masked=prop.id not in own)
    if prop.id not in own:
        facts["totalDue"] = None  # the owner's dues are the owner's business
    site = await siting.site_of_property(db, ctx.tenant_id, prop, road_from_address(prop))
    return {**facts, "yours": prop.id in own, "mobile": own[prop.id].mobile_number if prop.id in own else None, "roadName": road_from_address(prop), "floorNos": await floors_of(db, prop.id),
            "site": {"road": site["road"], "landUse": site["landUse"]} if site else None}


@router.get("/trades")
async def portal_trades(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Trades a licence can be applied for, with how each is decided and what registrations it needs."""
    ctx.require("portal.use")
    C, K = TrlTradeCategory, TrlTradeClass
    stmt = select(C, K).join(K, (K.tenant_id == C.tenant_id) & (K.code == C.class_code)).where(
        C.tenant_id == ctx.tenant_id, C.is_active.is_(True), K.is_active.is_(True))
    order = [C.name]
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.name.ilike(like), C.code.ilike(like), K.name.ilike(like), K.examples.ilike(like)))
        # trades named for the word first, then those whose class lists it as an example
        order = [case((C.name.ilike(like), 0), else_=1), C.name]
    rows, total = await paginate(db, stmt.order_by(*order), skip, limit)
    kinds = await registration_kinds(db, ctx.tenant_id)
    needs = await needs_of(db, ctx.tenant_id, [c.id for c, _ in rows])
    return page([{
        "id": c.id, "code": c.code, "name": c.name, "classCode": k.code, "className": k.name, "basis": k.basis, "unit": k.unit,
        "isGeneral": c.is_general, "decideDays": c.decide_days, "risk": c.risk,
        "needs": [{**n, "name": kinds.get(n["kind"], {}).get("name", n["kind"])} for n in needs.get(c.id, [])],
    } for c, k in rows], total, skip, limit)


@router.get("/quote")
async def quote(kind: str = Query("NEW"), category_id: Optional[str] = Query(None, alias="categoryId"), area: int = Query(0, ge=0, le=10000000),
                width: float = Query(0, ge=0, le=1000), units: int = Query(0, ge=0, le=10000), msme: bool = Query(False),
                temp_from: Optional[datetime.date] = Query(None, alias="tempFrom"), temp_to: Optional[datetime.date] = Query(None, alias="tempTo"),
                property_number: Optional[str] = Query(None, alias="propertyNumber", max_length=60), tenure: Optional[str] = Query(None),
                constitution: Optional[str] = Query(None, max_length=20), spot: Optional[str] = Query(None, max_length=20),
                enterprise: Optional[str] = Query(None, max_length=20), scale: Optional[str] = Query(None, max_length=10), proved: bool = Query(False),
                ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """
    The fee as the trader fills in the form, shown as the sum, with what the application must satisfy at this size, on this
    property and for this kind of business (registrations, papers, reasons it cannot be sent, reasons the desk must decide it),
    and when it is issued.
    """
    ctx.require("portal.use")
    kind = kind.upper()
    cat = cls = None
    if kind != "TEMPORARY":
        cat = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.id == (category_id or "")))
        if cat is None:
            raise not_found("Choose a trade.")
        cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == cat.class_code))
    lets = lets_of(await get_setting(db, ctx.tenant_id, "enterprise"), enterprise, scale, cat.risk if cat else None, proved)
    msme = lets["concession"] if enterprise else msme
    w, schedule = await quote_fee(db, ctx.tenant_id, kind=kind, cls=cls, area=area, width=width, units=units, msme=msme,
                                  temp_from=temp_from, temp_to=temp_to)
    prop = await find_property(db, ctx.tenant_id, property_number or "") if property_number and kind != "TEMPORARY" else None
    site = await siting.site_of_property(db, ctx.tenant_id, prop, road_from_address(prop)) if prop else None
    req = await evaluate(db, ctx.tenant_id, kind=kind, cat=cat, cls=cls, area=area, units=units, tenure=tenure if tenure in ("OWN", "RENT") else None,
                         constitution=constitution if kind != "TEMPORARY" else None, prop=prop, site=site)
    reason = await siting.width_reason(db, ctx.tenant_id, cls, area, units, msme, width, site)
    if reason:
        req["desk"].append(reason)
    probe = TrlApplication(tenant_id=ctx.tenant_id, kind=kind)
    days = await limit_days_of(db, probe, cat)
    instant = kind == "NEW" and bool(cat and (cat.is_general or lets["ownWord"])) and not req["desk"]
    year = licence_year_of(today())
    percent, gst = await gst_on_fee(db, ctx.tenant_id, "TEMPORARY_FEE" if kind == "TEMPORARY" else "LICENCE_FEE", w["total"], spot)
    return {"working": working_of(w), "fee": float(w["total"]), "gstPercent": float(percent), "gst": float(gst), "toPay": float(w["total"] + gst), "lets": lets, "instant": instant, "decideDays": days,
            "needs": req["registrations"], "documents": req["documents"], "blocks": req["blocks"], "deskReasons": req["desk"],
            "yearLabel": year_label(year), "validTo": temp_to if kind == "TEMPORARY" else year_end(year),
            "schedule": {"reference": schedule.reference, "source": schedule.source}}


@router.post("/uploads", status_code=201)
async def upload(file: UploadFile = File(...), ctx: TrlContext = Depends(trl_context)):
    ctx.require("portal.use")
    return await store_upload(ctx.tenant_id, file)


@router.post("/applications", status_code=201)
async def apply(payload: ApplicationIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    A general trade's application is ready to pay, and its licence is issued when it is paid. Every other application goes to
    the licensing desk, which decides within the service time.
    """
    ctx.require("portal.use")
    now = today()
    kinds = await registration_kinds(db, ctx.tenant_id)
    cat = cls = prop = facts = spot = enterprise = None
    lets = {"ownWord": False, "noVisitYears": 0, "concession": False}
    msme = payload.is_msme
    if payload.kind == "TEMPORARY":
        if not (payload.activity or "").strip():
            raise bad_request("Say what the stall will sell.")
        ward = await db.scalar(select(Ward).where(Ward.tenant_id == ctx.tenant_id, Ward.id == (payload.ward_id or "")))
        if ward is None:
            raise bad_request("Choose the ward the stall will be in.")
        if not (payload.place_note or "").strip():
            raise bad_request("Say where the stall will be, such as the ground or the open plot.")
        settings = await get_setting(db, ctx.tenant_id, "temporary")
        if not payload.temp_from or not payload.temp_to or payload.temp_to < payload.temp_from:
            raise bad_request("Give the first and the last day of trading.")
        if payload.temp_from < now:
            raise bad_request("A temporary licence cannot start in the past.")
        if temporary_days(payload.temp_from, payload.temp_to) > int(settings.get("maxDays") or 60):
            raise bad_request(f"A temporary licence is for at most {settings.get('maxDays')} days. Apply for a yearly licence instead.")
        ward_id, door, road, width = ward.id, None, None, 0.0
    else:
        cat = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.id == (payload.category_id or ""),
                                                             TrlTradeCategory.is_active.is_(True)))
        if cat is None:
            raise bad_request("Choose a trade from the list.")
        cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == cat.class_code,
                                                          TrlTradeClass.is_active.is_(True)))
        if cls is None:
            raise bad_request("This trade cannot be licensed at the moment. Ask at the licensing counter.")
        prop = await find_property(db, ctx.tenant_id, payload.property_number or "")
        if prop is None:
            raise bad_request("Choose the property, or give its number from the property tax bill.")
        own = {p.id for p, _ in await _own_property_links(db, ctx)}
        if payload.tenure == "OWN" and prop.id not in own:
            raise bad_request("This property is not listed as yours in Property Tax. Choose 'I rent it', or add the property there first.")
        if payload.tenure not in ("OWN", "RENT"):
            raise bad_request("Say whether you own the place or rent it.")
        facts = await property_facts(db, prop)
        if cls.basis != "PER_UNIT":
            if payload.area_sqft < 1:
                raise bad_request("Give the area used for the trade, in sq ft.")
            if facts["builtSqft"] and payload.area_sqft > facts["builtSqft"]:
                raise bad_request(f"The area cannot be more than the {facts['builtSqft']:,} sq ft built on this property.")
        elif payload.units < 1:
            raise bad_request(f"Give the number of {cls.unit or 'unit'}s.")
        if cls.basis == "AREA_ROAD" and payload.road_width_ft <= 0:
            raise bad_request("Give the width of the road in front, in feet.")
        if payload.enterprise:
            enterprise, lets = await read_enterprise(db, ctx.tenant_id, payload.enterprise, payload.udyam_no, cat.risk)
            msme = lets["concession"]
        elif payload.is_msme:
            problem = udyam_problem(payload.udyam_no)
            if problem:
                raise bad_request(problem)
        if payload.spot:
            spot = await check_spot(db, ctx.tenant_id, prop.id, payload.spot)
        if payload.kind == "PART_AREA" and spot is None:
            raise bad_request("Say which part of the building the licence is for, and the floor it is on.")
        ward_id, door, road, width = prop.ward_id, prop.door_no, road_from_address(prop), float(payload.road_width_ft or 0)

    for doc in payload.documents:
        if not upload_exists(ctx.tenant_id, doc.ref):
            raise bad_request(f"The file for '{doc.name}' did not arrive. Attach it again.")
    given = {}
    for r in payload.registrations:
        if r.kind not in kinds:
            raise bad_request(f"Unknown registration {r.kind}.")
        if r.valid_to and r.valid_to < now:
            raise bad_request(f"The {kinds[r.kind]['name']} given ended on {r.valid_to:%d %b %Y}.")
        pattern = kinds[r.kind].get("pattern")
        if pattern and not re.match(pattern, r.number.strip()):
            raise bad_request(kinds[r.kind].get("patternHint") or f"The {kinds[r.kind]['name']} number is not in the right form.")
        given[r.kind] = r
    gstin = clean_gstin(payload.gstin)
    if gstin:
        problem = await gstin_problem_here(db, ctx.tenant_id, gstin)
        if problem:
            raise bad_request(problem)
        given[GST] = RegistrationIn(kind=GST, number=gstin)
    elif GST in given:
        gstin = clean_gstin(given[GST].number)
        problem = await gstin_problem_here(db, ctx.tenant_id, gstin)
        if problem:
            raise bad_request(problem)
        given[GST] = RegistrationIn(kind=GST, number=gstin)
    # the kind of business and its PAN, which must agree with each other and with the GST number
    requirements = await get_setting(db, ctx.tenant_id, "requirements")
    pan = None
    if payload.kind != "TEMPORARY":
        problem, pan = business_problem(requirements, payload.constitution, payload.pan, gstin or None)
        if problem:
            raise bad_request(problem)
    # what this application must satisfy: the same list the trader saw while filling in the form
    site = await siting.site_of_property(db, ctx.tenant_id, prop, road) if prop else None
    req = await evaluate(db, ctx.tenant_id, kind=payload.kind, cat=cat, cls=cls, area=payload.area_sqft, units=payload.units,
                         tenure=payload.tenure if prop else None, constitution=payload.constitution if payload.kind != "TEMPORARY" else None,
                         prop=prop, facts=facts, site=site)
    reason = await siting.width_reason(db, ctx.tenant_id, cls, payload.area_sqft, payload.units, msme, width, site)
    if reason:
        req["desk"].append(reason)
    if req["blocks"]:
        raise bad_request(" ".join(req["blocks"]))
    absent = documents_missing(req["documents"], [{"code": d.code} for d in payload.documents])
    if absent:
        raise bad_request("Attach " + (", ".join(absent[:-1]) + " and " + absent[-1] if len(absent) > 1 else absent[0]) + ".")
    instant = payload.kind == "NEW" and bool(cat and cat.is_general) and not req["desk"]
    missing = [r["name"] for r in req["registrations"] if r["kind"] not in given]
    # a small enterprise or startup may be licensed on its own word; one that has not given every number goes to the desk instead
    own_word = payload.kind == "NEW" and not instant and lets["ownWord"] and not req["desk"] and not missing
    instant = instant or own_word
    if instant and missing:
        raise bad_request(f"This trade needs the {' and the '.join(missing)} before the licence can be issued. Give the number and end date.")

    statements = [s.replace("{trade}", (cat.name if cat else payload.activity or "the stall").lower())
                  for s in await get_setting(db, ctx.tenant_id, "declarations")]
    if len(payload.declarations) != len(statements):
        raise bad_request("Confirm each statement before sending the application.")

    w, schedule = await quote_fee(db, ctx.tenant_id, kind=payload.kind, cls=cls, area=payload.area_sqft, width=width, units=payload.units,
                                  msme=msme, temp_from=payload.temp_from, temp_to=payload.temp_to)
    from .unlicensed import penalty_for
    penalty = await penalty_for(db, ctx.tenant_id, ward_id, door, road, prop.upin, w["total"]) if payload.kind == "NEW" and prop else None
    app = TrlApplication(
        tenant_id=ctx.tenant_id, application_no=await new_application_no(db, ctx.tenant_id), kind=payload.kind,
        status="PAYMENT_DUE" if instant else "WITH_DESK", channel="PORTAL", category_id=cat.id if cat else None,
        trade_name=payload.trade_name.strip(), activity=(payload.activity or "").strip() or None,
        applicant_name=await person_name(db, ctx.username), applicant_mobile=_digits(payload.mobile), ward_id=ward_id, door_no=door,
        road_name=road, road_width_ft=width, area_sqft=payload.area_sqft if cls is None or cls.basis != "PER_UNIT" else 0,
        units=payload.units if cls is not None and cls.basis == "PER_UNIT" else 0, place_note=(payload.place_note or "").strip() or None,
        ptx_property_id=prop.id if prop else None, property_upin=prop.upin if prop else None, tenure=payload.tenure if prop else None,
        is_msme=msme, udyam_no=(enterprise["udyam_no"] if enterprise else (payload.udyam_no or "").strip().upper() or None if msme else None),
        temp_from=payload.temp_from if payload.kind == "TEMPORARY" else None, temp_to=payload.temp_to if payload.kind == "TEMPORARY" else None,
        fee=w["total"] + (penalty["amount"] if penalty else 0), working_json=dumps(working_of(w)), schedule_id=schedule.id,
        documents_json=dumps([{"name": d.name.strip(), "ref": d.ref, **({"code": d.code} if d.code else {})} for d in payload.documents]), declarations_json=dumps(statements),
        received_on=now, submitted_by=ctx.username)
    db.add(app)
    await db.flush()
    if spot:
        db.add(TrlSpot(tenant_id=ctx.tenant_id, application_id=app.id, **spot))
    if enterprise:
        db.add(TrlEnterprise(tenant_id=ctx.tenant_id, application_id=app.id, **enterprise, self_certified=own_word, no_visits_until=_years_on(now, lets["noVisitYears"]) if lets["noVisitYears"] else None))
    if cls is not None and cls.basis == "AREA_ROAD":
        await siting.keep_road(db, ctx.tenant_id, "APPLICATION", app.id, app.application_no, app.ward_id, road, width, site)
    if penalty:
        case = penalty["suspect"]
        case.application_id, case.penalty_percent, case.penalty = app.id, penalty["percent"], penalty["amount"]
    if not instant:
        app.due_on = due_date(now, await limit_days_of(db, app, cat))
    for r in given.values():
        db.add(TrlRegistration(tenant_id=ctx.tenant_id, application_id=app.id, kind=r.kind, number=r.number.strip(), valid_to=r.valid_to))
    if payload.kind != "TEMPORARY":
        db.add(TrlBusinessProfile(tenant_id=ctx.tenant_id, application_id=app.id, constitution=payload.constitution, pan=pan))
    if (payload.note or "").strip():
        await add_note(db, app, kind="APPLICANT", username=ctx.username, text=payload.note, role="applicant")
    if not instant:
        await add_note(db, app, kind="SYSTEM", username="system", label="System",
                       text=f"Received through the portal. A decision is due by {app.due_on:%d %b %Y}.")
    audit(db, ctx, "APPLY", "application", app.id, None, {"no": app.application_no, "kind": app.kind, "status": app.status, "fee": float(app.fee)})
    await db.commit()
    to_pay = (await due_on(db, app))["toPay"]
    fee = f"₹{to_pay:,.0f}" if to_pay == to_pay.to_integral_value() else f"₹{to_pay:,.2f}"
    extra = (f"The fee includes a one-time penalty of ₹{int(penalty['amount']):,}, {penalty['percent']}% of the year's fee, for trading here "
             f"without a licence. " if penalty else "")
    message = extra + (f"Pay {fee} and your licence is issued at once." if instant
               else f"The licensing section decides within {(app.due_on - now).days} days. When it is approved you pay {fee}, "
                    f"and the licence is issued the moment you pay.")
    return {"application": await application_detail(db, app, for_trader=True), "message": message}


@router.get("/applications")
async def my_applications(search: Optional[str] = Query(None), state: Optional[str] = Query(None, pattern="^(open|done)$"),
                          skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                          ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The trader's applications; `state` keeps only those still open (with the desk, a fee to pay, sent back) or only decided ones."""
    ctx.require("portal.use")
    A = TrlApplication
    stmt = select(A, TrlTradeCategory, TrlTradeClass, Ward).outerjoin(TrlTradeCategory, TrlTradeCategory.id == A.category_id) \
        .outerjoin(TrlTradeClass, (TrlTradeClass.tenant_id == A.tenant_id) & (TrlTradeClass.code == TrlTradeCategory.class_code)) \
        .outerjoin(Ward, Ward.id == A.ward_id) \
        .where(A.tenant_id == ctx.tenant_id, func.lower(A.submitted_by) == ctx.username.lower())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.application_no.ilike(like), A.trade_name.ilike(like), A.licence_no.ilike(like)))
    open_states = ["WITH_DESK", "PAYMENT_DUE", "RETURNED"]
    if state == "open":
        stmt = stmt.where(A.status.in_(open_states))
    elif state == "done":
        stmt = stmt.where(A.status.notin_(open_states))
    rows, total = await paginate(db, stmt.order_by(A.created_at.desc()), skip, limit)
    return page([await application_row(db, a, cat, cls, ward) for a, cat, cls, ward in rows], total, skip, limit)


@router.get("/applications/{application_no}")
async def my_application(application_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("portal.use")
    return await application_detail(db, await _mine(db, ctx, application_no), for_trader=True)


@router.get("/applications/{application_no}/documents/{ref}")
async def my_document(application_no: str, ref: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("portal.use")
    path, media = document_path(await _mine(db, ctx, application_no), ref)
    return FileResponse(path, media_type=media)


@router.post("/applications/{application_no}/pay")
async def pay(application_no: str, payload: PayIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Pays the fee through the payment gateway and issues the licence at once. Until the city's gateway is connected this is a
    stand-in: no money moves, and the receipt says so through its gateway reference.
    """
    ctx.require("portal.use")
    app = await _mine(db, ctx, application_no, lock=True)
    result = await issue_on_payment(db, app, actor=ctx.username, mode=payload.mode, idempotency_key=payload.idempotency_key, channel="PORTAL",
                                    gateway_txn_id=f"SAMPLE-{uuid.uuid4().hex[:12].upper()}")
    audit(db, ctx, "PAY", "application", app.id, None, result)
    await db.commit()
    est = await db.get(TrlEstablishment, app.establishment_id) if app.establishment_id else None
    return {**result, "certificate": await certificate_of(db, ctx.tenant_id, est=est, app=None if est else app),
            "application": await application_detail(db, app, for_trader=True)}


@router.post("/applications/{application_no}/resend")
async def resend(application_no: str, payload: ResendIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Answers a returned application; it goes back to the desk with a fresh service time."""
    ctx.require("portal.use")
    app = await _mine(db, ctx, application_no, lock=True)
    if app.status != "RETURNED":
        raise conflict("Only an application sent back to you can be sent again.")
    cat = await db.get(TrlTradeCategory, app.category_id) if app.category_id else None
    app.status, app.decided_on, app.decided_by = "WITH_DESK", None, None
    app.due_on = due_date(today(), await limit_days_of(db, app, cat))
    await add_note(db, app, kind="APPLICANT", username=ctx.username, text=payload.note, role="applicant")
    await add_note(db, app, kind="SYSTEM", username="system", label="System", text=f"Sent again by the trader. A decision is due by {app.due_on:%d %b %Y}.")
    audit(db, ctx, "RESEND", "application", app.id, None, {"dueOn": app.due_on})
    await db.commit()
    return {"application": await application_detail(db, app, for_trader=True), "message": "Sent back to the licensing section with your answer."}


@router.get("/licences")
async def my_licences(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The licences under this sign-in: issued from the trader's applications, or claimed with the licence number."""
    ctx.require("portal.use")
    E = TrlEstablishment
    stmt = select(E, TrlTradeCategory, Ward).join(TrlCitizenLink, TrlCitizenLink.establishment_id == E.id) \
        .join(TrlTradeCategory, TrlTradeCategory.id == E.category_id).outerjoin(Ward, Ward.id == E.ward_id) \
        .where(TrlCitizenLink.tenant_id == ctx.tenant_id, func.lower(TrlCitizenLink.username) == ctx.username.lower())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(E.name.ilike(like), E.licence_no.ilike(like), E.road_name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(E.name), skip, limit)
    year = licence_year_of(today())
    from .renewals import renewal_quote
    gst = dict((await db.execute(select(TrlRegistration.establishment_id, TrlRegistration.number).where(
        TrlRegistration.tenant_id == ctx.tenant_id, TrlRegistration.kind == GST, TrlRegistration.establishment_id.in_([e.id for e, _, _ in rows])))).all())
    items: List[dict] = []
    for est, cat, ward in rows:
        this_year = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year))
        quote = await renewal_quote(db, est)
        petition = await db.scalar(select(TrlCase).where(TrlCase.establishment_id == est.id, TrlCase.kind == "REVISION", TrlCase.year == year))
        open_change = await db.scalar(select(TrlApplication.application_no).where(
            TrlApplication.establishment_id == est.id, TrlApplication.kind.in_(["CHANGE", "SHIFT", "SURRENDER"]),
            TrlApplication.status.in_(["WITH_DESK", "RETURNED", "PAYMENT_DUE"])))
        items.append({"id": est.id, "licenceNo": est.licence_no, "name": est.name, "trade": cat.name, "status": est.status, "validTo": est.valid_to,
                      "place": ", ".join(x for x in (est.door_no, est.road_name, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x),
                      "fee": float(this_year.fee) if this_year else None, "paid": float(this_year.paid) if this_year else 0.0,
                      "lateFee": float(this_year.late_fee) if this_year and this_year.paid else 0.0, "yearLabel": year_label(year), "year": year,
                      "spot": await spot_view(db, ctx.tenant_id, await spot_of(db, est.id)), **await ahead_view(db, est),
                      "renewal": {"canRenew": quote["canRenew"], "total": quote.get("total"), "years": len(quote.get("choices") or []), "latePercent": quote.get("latePercent"),
                                  "yearLabel": quote.get("yearLabel"), "reason": quote.get("reason")},
                      "petition": {"caseNo": petition.case_no, "status": petition.status, "decision": petition.decision} if petition else None,
                      "openChange": open_change,
                      # as the licence stands, so a change starts from it
                      "categoryId": est.category_id, "areaSqft": est.area_sqft, "units": est.units, "roadWidthFt": est.road_width_ft,
                      "ownerName": est.owner_name, "propertyUpin": est.property_upin, "gstin": gst.get(est.id)})
    return page(items, total, skip, limit)


@router.post("/licences/claim", status_code=201)
async def claim_licence(payload: LicenceClaim, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Lists a licence the trader already holds under their sign-in, once the mobile matches the one on the licence."""
    ctx.require("portal.use")
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == ctx.tenant_id,
                                                         func.upper(TrlEstablishment.licence_no) == payload.licence_no.strip().upper()))
    if est is None or _digits(est.owner_mobile) != _digits(payload.mobile):
        raise not_found("We could not match that licence number and mobile. Check both against the licence, or ask at the licensing counter.")
    if await db.scalar(select(TrlCitizenLink.id).where(TrlCitizenLink.tenant_id == ctx.tenant_id, func.lower(TrlCitizenLink.username) == ctx.username.lower(),
                                                       TrlCitizenLink.establishment_id == est.id)) is None:
        db.add(TrlCitizenLink(tenant_id=ctx.tenant_id, username=ctx.username, establishment_id=est.id, how="CLAIMED"))
        audit(db, ctx, "CLAIM", "establishment", est.id, None, {"licenceNo": est.licence_no})
        await db.commit()
    return {"licenceNo": est.licence_no, "name": est.name, "message": f"{est.name} is now listed under your licences."}


@router.post("/licences/{licence_no}/gst")
async def set_gst(licence_no: str, payload: GstIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Adds, changes or takes off the GST number on one of the trader's licences. The number is the trader's own declaration, checked
    for its shape, its check character and its state; the GST network is not asked. The licensing section sees it at once.
    """
    ctx.require("portal.use")
    est = await db.scalar(select(TrlEstablishment).join(TrlCitizenLink, TrlCitizenLink.establishment_id == TrlEstablishment.id)
                          .where(TrlEstablishment.tenant_id == ctx.tenant_id, func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper(),
                                 func.lower(TrlCitizenLink.username) == ctx.username.lower()).with_for_update())
    if est is None:
        raise not_found(f"You have no licence {licence_no}.")
    if est.status in ("CLOSED", "CANCELLED"):
        raise conflict("This licence has ended, so its GST number cannot be changed.")
    number = clean_gstin(payload.gstin)
    if number:
        problem = await gstin_problem_here(db, ctx.tenant_id, number)
        if problem:
            raise bad_request(problem)
    # a GST number carries the PAN, so the kind of business it fits and the PAN kept with the licence move with it
    profile = await db.scalar(select(TrlBusinessProfile).where(TrlBusinessProfile.establishment_id == est.id).limit(1))
    pan = None
    if number and profile is not None:
        problem, pan = business_problem(await get_setting(db, ctx.tenant_id, "requirements"), profile.constitution, None, number)
        if problem:
            raise bad_request(problem)
    reg = await db.scalar(select(TrlRegistration).where(TrlRegistration.establishment_id == est.id, TrlRegistration.kind == GST))
    before = reg.number if reg else None
    if number == (before or ""):
        return {"licenceNo": est.licence_no, "gstin": before, "message": "That is the GST number already on this licence." if before else "This licence has no GST number."}
    if number and reg is not None:
        reg.number = number
    elif number:
        db.add(TrlRegistration(tenant_id=ctx.tenant_id, establishment_id=est.id, kind=GST, number=number))
    else:
        await db.delete(reg)
    if pan and profile is not None:
        profile.pan = pan
    audit(db, ctx, "GST", "establishment", est.id, {"gstin": before}, {"gstin": number or None})
    await db.commit()
    message = (f"{number} is now the GST number on {est.name}." if number else f"The GST number is taken off {est.name}.")
    return {"licenceNo": est.licence_no, "gstin": number or None, "message": message}


@router.get("/licences/{licence_no}/certificate")
async def my_certificate(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The licence to print: one of the trader's licences in force, or a temporary licence issued to them."""
    ctx.require("portal.use")
    number = licence_no.strip().upper()
    est = await db.scalar(select(TrlEstablishment).join(TrlCitizenLink, TrlCitizenLink.establishment_id == TrlEstablishment.id)
                          .where(TrlEstablishment.tenant_id == ctx.tenant_id, func.upper(TrlEstablishment.licence_no) == number,
                                 func.lower(TrlCitizenLink.username) == ctx.username.lower()))
    app = None
    if est is None:
        app = await db.scalar(select(TrlApplication).where(TrlApplication.tenant_id == ctx.tenant_id, func.upper(TrlApplication.licence_no) == number,
                                                           func.lower(TrlApplication.submitted_by) == ctx.username.lower()))
        if app is None:
            raise not_found(f"You have no licence {licence_no}.")
    cert = await certificate_of(db, ctx.tenant_id, est=est, app=app)
    if cert is None:
        raise conflict("This licence is not in force, so there is no licence to print.")
    return cert
