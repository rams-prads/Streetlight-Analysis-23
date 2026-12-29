"""
A trader's own licence after it is issued (TRL-T07 to T09, T11, T15): renew it online, ask to change its trade, area, partners
or owner, move it, or close it, and petition against a late fee. Changes go to the licensing desk; a change that costs more
this year asks only the difference, and the licence keeps its number.
"""
import datetime
import uuid
from decimal import Decimal
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, today
from app.core.trl_calc import FeeError, concession_applies, due_date, extra_fee, licence_year_of, rupees, work_out, working_json, year_label
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (
    TrlApplication, TrlCase, TrlChangeRequest, TrlCitizenLink, TrlEstablishment, TrlLicenceYear, TrlTradeCategory, TrlTradeClass,
)
from app.db.trl_more_models import TrlSpot
from app.schemas.trl import ChangeIn, PayIn, PetitionIn

from .common import TrlContext, audit, get_setting, new_application_no, new_case_no, trl_context
from .fees import schedule_on
from .licensing import (
    CHANGE_KINDS, add_note, application_detail, certificate_of, find_property, limit_days_of, property_facts, road_from_address,
)
from .publish import check_spot, spot_of
from .renewals import renew, renewal_quote
from .uploads import upload_exists

router = APIRouter(prefix="/portal")


async def own_licence(db: AsyncSession, ctx: TrlContext, licence_no: str, *, lock: bool = False) -> TrlEstablishment:
    """One of the trader's own licences: issued from their application or claimed with the licence number and mobile."""
    stmt = (select(TrlEstablishment).join(TrlCitizenLink, TrlCitizenLink.establishment_id == TrlEstablishment.id)
            .where(TrlEstablishment.tenant_id == ctx.tenant_id, func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper(),
                   func.lower(TrlCitizenLink.username) == ctx.username.lower()))
    if lock:
        stmt = stmt.with_for_update()
    est = await db.scalar(stmt)
    if est is None:
        raise not_found(f"You have no licence {licence_no}.")
    return est


# ------------------------------------------------------------------------------------------------
# Renewing online
# ------------------------------------------------------------------------------------------------

@router.get("/licences/{licence_no}/renewal")
async def my_renewal(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What renewing costs today: the year's fee as a sum, and the late fee if the year has started."""
    ctx.require("portal.use")
    return await renewal_quote(db, await own_licence(db, ctx, licence_no))


@router.post("/licences/{licence_no}/renew")
async def renew_online(licence_no: str, payload: PayIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Renews the licence the moment it is paid, on the trader's word that nothing has changed. Until the city's gateway is
    connected the payment is a stand-in and moves no money.
    """
    ctx.require("portal.use")
    est = await own_licence(db, ctx, licence_no, lock=True)
    result = await renew(db, est, actor=ctx.username, mode=payload.mode, channel="PORTAL", idempotency_key=payload.idempotency_key,
                         gateway_txn_id=f"SAMPLE-{uuid.uuid4().hex[:12].upper()}", years=payload.years)
    audit(db, ctx, "RENEW", "establishment", est.id, None, result)
    await db.commit()
    return {**result, "certificate": await certificate_of(db, ctx.tenant_id, est=est)}


# ------------------------------------------------------------------------------------------------
# Change, move or close
# ------------------------------------------------------------------------------------------------

async def _snapshot(db: AsyncSession, est: TrlEstablishment) -> Dict:
    cat = await db.get(TrlTradeCategory, est.category_id)
    ward = await db.get(Ward, est.ward_id)
    return {"tradeName": est.name, "categoryId": est.category_id, "trade": cat.name if cat else "", "areaSqft": est.area_sqft, "units": est.units,
            "roadWidthFt": est.road_width_ft, "ownerName": est.owner_name, "propertyUpin": est.property_upin,
            "place": ", ".join(x for x in (est.door_no, est.road_name, f"Ward {ward.ward_number}, {ward.ward_name}" if ward else None) if x)}


async def _quote(db: AsyncSession, est: TrlEstablishment, *, category_id: Optional[str], area: Optional[int], units: Optional[int],
                 width: Optional[float]):
    """The year's fee if the licence were as asked, and what has been paid for this year already."""
    cat = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == est.tenant_id, TrlTradeCategory.id == (category_id or est.category_id)))
    if cat is None or not cat.is_active:
        raise bad_request("Choose a trade from the list.")
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == est.tenant_id, TrlTradeClass.code == cat.class_code))
    now = today()
    year = licence_year_of(now)
    schedule = await schedule_on(db, est.tenant_id, now)
    if schedule is None or cls is None:
        raise bad_request("No fee schedule is in force.")
    rules = loads(schedule.rules_json, {})
    try:
        w = work_out(rules, cls.basis, cls.code, area=area or est.area_sqft, width=width or est.road_width_ft, units=units or est.units,
                     concession=concession_applies(rules, est.is_msme, est.first_year, year))
    except FeeError as e:
        raise bad_request(str(e))
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year))
    paid = rupees(row.fee) if row is not None and row.paid and row.fee else Decimal("0")
    return cat, cls, w, schedule, paid, extra_fee(w["total"], paid)


@router.get("/licences/{licence_no}/change-quote")
async def change_quote(licence_no: str, kind: str = Query("CHANGE"), category_id: Optional[str] = Query(None, alias="categoryId"),
                       area: Optional[int] = Query(None, ge=1, le=10000000), units: Optional[int] = Query(None, ge=1, le=10000),
                       width: Optional[float] = Query(None, gt=0, le=1000), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What a change or a move would cost this year: the new year's fee, less what is paid already."""
    ctx.require("portal.use")
    est = await own_licence(db, ctx, licence_no)
    if kind.upper() == "SURRENDER":
        return {"extra": 0.0, "paidThisYear": 0.0, "working": None, "decideDays": int((await get_setting(db, ctx.tenant_id, "surrender")).get("decideDays") or 0)}
    cat, cls, w, schedule, paid, extra = await _quote(db, est, category_id=category_id, area=area, units=units, width=width)
    return {"working": working_json(w), "newFee": float(w["total"]), "paidThisYear": float(paid), "extra": float(extra), "basis": cls.basis, "unit": cls.unit,
            "decideDays": int((await get_setting(db, ctx.tenant_id, "change")).get("decideDays") or 0), "yearLabel": year_label(licence_year_of(today()))}


@router.post("/licences/{licence_no}/changes", status_code=201)
async def ask_change(licence_no: str, payload: ChangeIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Asks the licensing section to change, move or close a licence. It decides within the service time; a change that costs
    more this year is paid for once approved, and a closing takes effect when approved.
    """
    ctx.require("portal.use")
    est = await own_licence(db, ctx, licence_no, lock=True)
    if est.status != "IN_FORCE":
        raise conflict("Only a licence in force can be changed, moved or closed. Renew it first.")
    open_change = await db.scalar(select(TrlApplication.application_no).where(
        TrlApplication.establishment_id == est.id, TrlApplication.kind.in_(CHANGE_KINDS), TrlApplication.status.in_(["WITH_DESK", "RETURNED", "PAYMENT_DUE"])))
    if open_change:
        raise conflict(f"Application {open_change} for this licence is still open. Wait for it, or answer it first.")
    for doc in payload.documents:
        if not upload_exists(ctx.tenant_id, doc.ref):
            raise bad_request(f"The file for '{doc.name}' did not arrive. Attach it again.")
    now = today()
    before = await _snapshot(db, est)
    place = {"ward_id": est.ward_id, "door_no": est.door_no, "road_name": est.road_name, "road_width_ft": est.road_width_ft,
             "ptx_property_id": est.ptx_property_id, "property_upin": est.property_upin, "tenure": None}
    close_from = spot = None
    if payload.kind == "SURRENDER":
        close_from = payload.close_from or now
        if close_from > now or close_from < now - datetime.timedelta(days=30):
            raise bad_request("Give the day the trade closed, from 30 days ago to today.")
        cat, working, schedule_id, fee, paid = await db.get(TrlTradeCategory, est.category_id), None, None, Decimal("0"), Decimal("0")
        after = {**before, "closeFrom": close_from.isoformat()}
        trade_name, owner = est.name, est.owner_name
    else:
        if payload.kind == "SHIFT":
            prop = await find_property(db, ctx.tenant_id, payload.property_number or "")
            if prop is None:
                raise bad_request("Give the property number of the new place, from its property tax bill.")
            if prop.id == est.ptx_property_id:
                raise bad_request("That is the place the licence is for now.")
            if payload.tenure not in ("OWN", "RENT"):
                raise bad_request("Say whether you own the new place or rent it.")
            if payload.tenure == "RENT" and not payload.documents:
                raise bad_request("Attach the rent agreement and the owner's consent for the new place.")
            facts = await property_facts(db, prop)
            place = {"ward_id": prop.ward_id, "door_no": prop.door_no, "road_name": road_from_address(prop),
                     "road_width_ft": payload.road_width_ft or est.road_width_ft, "ptx_property_id": prop.id, "property_upin": prop.upin,
                     "tenure": payload.tenure}
            spot = await check_spot(db, ctx.tenant_id, prop.id, payload.spot) if payload.spot else None
            if payload.area_sqft and facts["builtSqft"] and payload.area_sqft > facts["builtSqft"]:
                raise bad_request(f"The area cannot be more than the {facts['builtSqft']:,} sq ft built at the new place.")
        elif payload.spot:
            spot = await check_spot(db, ctx.tenant_id, est.ptx_property_id, payload.spot)
            here = await spot_of(db, est.id)
            if here is not None and (here.kind, here.on_roof, here.floor_no) == (spot["kind"], spot["on_roof"], spot["floor_no"]):
                spot = None
        cat, cls, w, schedule, paid, fee = await _quote(db, est, category_id=payload.category_id, area=payload.area_sqft, units=payload.units,
                                                        width=place["road_width_ft"])
        trade_name, owner = (payload.trade_name or est.name).strip(), (payload.owner_name or est.owner_name).strip()
        after = {"tradeName": trade_name, "categoryId": cat.id, "trade": cat.name, "areaSqft": w["quantity"] if cls.basis != "PER_UNIT" else est.area_sqft,
                 "units": w["quantity"] if cls.basis == "PER_UNIT" else est.units, "roadWidthFt": place["road_width_ft"], "ownerName": owner,
                 "propertyUpin": place["property_upin"], "place": before["place"] if payload.kind == "CHANGE" else None}
        if payload.kind == "CHANGE" and spot is None and all(after[k] == before[k] for k in ("tradeName", "categoryId", "areaSqft", "units", "ownerName")):
            raise bad_request("Nothing is different from the licence as it is. Change the trade, the area, the name or the owner.")
        working, schedule_id = dumps(working_json(w)), schedule.id
    app = TrlApplication(
        tenant_id=ctx.tenant_id, application_no=await new_application_no(db, ctx.tenant_id), kind=payload.kind, status="WITH_DESK", channel="PORTAL",
        category_id=cat.id if cat else est.category_id, trade_name=trade_name, applicant_name=owner, applicant_mobile=est.owner_mobile,
        ward_id=place["ward_id"], door_no=place["door_no"], road_name=place["road_name"], road_width_ft=place["road_width_ft"] or 0,
        area_sqft=(after.get("areaSqft") or 0) if payload.kind != "SURRENDER" else est.area_sqft, units=(after.get("units") or 0) if payload.kind != "SURRENDER" else est.units,
        ptx_property_id=place["ptx_property_id"], property_upin=place["property_upin"], tenure=place["tenure"], is_msme=est.is_msme,
        fee=fee, working_json=working, schedule_id=schedule_id, documents_json=dumps([{"name": d.name.strip(), "ref": d.ref} for d in payload.documents]),
        received_on=now, establishment_id=est.id, licence_no=est.licence_no, submitted_by=ctx.username)
    db.add(app)
    await db.flush()
    app.due_on = due_date(now, await limit_days_of(db, app, cat))
    if spot is not None:
        db.add(TrlSpot(tenant_id=ctx.tenant_id, application_id=app.id, **spot))
    if payload.kind == "SHIFT":
        after["place"] = ", ".join(x for x in (app.door_no, app.road_name) if x)
    db.add(TrlChangeRequest(tenant_id=ctx.tenant_id, application_id=app.id, establishment_id=est.id, before_json=dumps(before),
                            after_json=dumps(after), paid_this_year=paid, close_from=close_from))
    await add_note(db, app, kind="APPLICANT", username=ctx.username, text=payload.note, role="licensee")
    await add_note(db, app, kind="SYSTEM", username="system", label="System",
                   text=f"Received through the portal for licence {est.licence_no}. A decision is due by {app.due_on:%d %b %Y}.")
    audit(db, ctx, "ASK_CHANGE", "application", app.id, None, {"kind": payload.kind, "licenceNo": est.licence_no, "extra": float(fee)})
    await db.commit()
    days = (app.due_on - now).days
    message = (f"The licensing section decides within {days} days. The licence stays in force until then." if payload.kind == "SURRENDER"
               else f"The licensing section decides within {days} days. Once approved you pay ₹{int(fee):,} more, and the licence shows the change."
               if fee else f"The licensing section decides within {days} days. It costs nothing more this year.")
    return {"application": await application_detail(db, app, for_trader=True), "message": message}


# ------------------------------------------------------------------------------------------------
# A petition against a late fee (TRL-T15)
# ------------------------------------------------------------------------------------------------

@router.post("/licences/{licence_no}/petitions", status_code=201)
async def petition(licence_no: str, payload: PetitionIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Asks the Commissioner to revise the late fee paid for a licence year. The licensing officer advises; the Commissioner
    decides within the days the city has set, and any refund is paid by Finance.
    """
    ctx.require("portal.use")
    est = await own_licence(db, ctx, licence_no, lock=True)
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == payload.year))
    if row is None or not row.late_fee or not row.paid:
        raise bad_request(f"No late fee was paid for {year_label(payload.year)}.")
    if await db.scalar(select(TrlCase.case_no).where(TrlCase.establishment_id == est.id, TrlCase.kind == "REVISION", TrlCase.year == payload.year)):
        raise conflict(f"A petition about {year_label(payload.year)} has already been filed.")
    now = today()
    settings = await get_setting(db, ctx.tenant_id, "revision")
    case = TrlCase(tenant_id=ctx.tenant_id, case_no=await new_case_no(db, ctx.tenant_id), kind="REVISION", establishment_id=est.id, status="OPEN",
                   reason=payload.text.strip(), year=payload.year, amount=row.late_fee, filed_on=now,
                   hearing_on=now + datetime.timedelta(days=int(settings.get("decideDays") or 30)), filed_by=ctx.username, notes_json="[]")
    db.add(case)
    audit(db, ctx, "PETITION", "case", None, None, {"licenceNo": est.licence_no, "year": payload.year, "lateFee": float(row.late_fee)})
    await db.commit()
    return {"caseNo": case.case_no, "decideBy": case.hearing_on,
            "message": f"Petition {case.case_no} is filed. The Commissioner decides by {case.hearing_on:%d %b %Y}; any refund is paid to you."}
