"""
The establishment register (TRL-T18): every trade the city has licensed, its licence year by year, and the one record that
Property Tax, Water, User Charges and Fire NOC read. Licences are issued, renewed, changed and closed by later phases; this
phase lists them, opens one, and shows the fee each was charged and why.
"""
import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import loads, not_found, page, paginate, today
from app.core.trl_calc import (
    FeeError, concession_applies, late_percent, licence_year_of, rupees, work_out, working_json, year_end, year_label,
)
from app.db.models import Ward
from app.db.session import get_read_db
from app.db.trl_models import TrlApplication, TrlEstablishment, TrlFeeSchedule, TrlLicenceYear, TrlRegistration, TrlTradeCategory

from .common import PERMISSIONS, TrlContext, channel_text, get_setting, trl_context
from .fees import class_map, schedule_on

router = APIRouter()

STATUSES = ("IN_FORCE", "NOT_RENEWED", "CLOSED", "SUSPENDED", "CANCELLED")
# what this year's licence row says about the trade: renewed on time, renewed late, or licensed for the first time this year
RENEWALS = ("ON_TIME", "LATE", "NEW")


@router.get("/access")
async def access(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What this person may do in Trade Licences, the licence year, and whether the fee rules are the sample ones."""
    now = today()
    schedule = await schedule_on(db, ctx.tenant_id, now)
    year = licence_year_of(now)
    return {"permissions": sorted(k for k in PERMISSIONS if ctx.can(k)), "username": ctx.username, "tenantId": ctx.tenant_id,
            "today": now, "licenceYear": year, "yearLabel": year_label(year), "yearEnds": year_end(year),
            "feeSource": schedule.source if schedule else "NONE"}


@router.get("/wards")
async def list_wards(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100),
                     ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The city's wards, to narrow the register."""
    ctx.require("register.view")
    stmt = select(Ward).where(Ward.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(Ward.ward_name.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(Ward.ward_number), skip, limit)
    return page([{"id": w.id, "number": w.ward_number, "name": w.ward_name} for (w,) in rows], total, skip, limit)


async def _wards(db: AsyncSession, tenant_id: str) -> Dict[str, Ward]:
    return {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id))).scalars().all()}


def _year_dict(y: Optional[TrlLicenceYear]) -> Optional[Dict]:
    if y is None:
        return None
    return {"year": y.year, "label": year_label(y.year), "outcome": y.outcome, "fee": float(y.fee), "latePercent": y.late_percent,
            "lateFee": float(y.late_fee), "paid": float(y.paid), "paidOn": y.paid_on, "receiptNo": y.receipt_no, "payMode": y.pay_mode,
            "working": loads(y.working_json, None)}


def _register_query(ctx: TrlContext, year: int, search: Optional[str], status: Optional[str], renewal: Optional[str], ward_id: Optional[str],
                    class_code: Optional[str], category_id: Optional[str], upin: Optional[str]):
    this_year = and_(TrlLicenceYear.establishment_id == TrlEstablishment.id, TrlLicenceYear.year == year)
    stmt = (select(TrlEstablishment, TrlTradeCategory, TrlLicenceYear)
            .join(TrlTradeCategory, TrlTradeCategory.id == TrlEstablishment.category_id)
            .outerjoin(TrlLicenceYear, this_year)
            .where(TrlEstablishment.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        # a GST number finds every licence of that business
        gst = select(TrlRegistration.establishment_id).where(TrlRegistration.tenant_id == ctx.tenant_id, TrlRegistration.kind == "GST",
                                                             TrlRegistration.number.ilike(like.replace(" ", "")))
        stmt = stmt.where(or_(TrlEstablishment.name.ilike(like), TrlEstablishment.owner_name.ilike(like), TrlEstablishment.licence_no.ilike(like),
                              TrlEstablishment.road_name.ilike(like), TrlEstablishment.door_no.ilike(like), TrlTradeCategory.name.ilike(like),
                              TrlEstablishment.id.in_(gst)))
    if status in STATUSES:
        stmt = stmt.where(TrlEstablishment.status == status)
    if renewal in RENEWALS:
        stmt = stmt.where(TrlLicenceYear.outcome == renewal)
    if ward_id:
        stmt = stmt.where(TrlEstablishment.ward_id == ward_id)
    if class_code:
        stmt = stmt.where(TrlTradeCategory.class_code == class_code.upper())
    if category_id:
        stmt = stmt.where(TrlEstablishment.category_id == category_id)
    if upin:
        stmt = stmt.where(TrlEstablishment.property_upin == upin.strip())
    return stmt


@router.get("/establishments")
async def list_establishments(search: Optional[str] = Query(None), status: Optional[str] = Query(None), renewal: Optional[str] = Query(None),
                              ward_id: Optional[str] = Query(None, alias="wardId"), class_code: Optional[str] = Query(None, alias="classCode"),
                              category_id: Optional[str] = Query(None, alias="categoryId"), upin: Optional[str] = Query(None),
                              skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                              ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """
    The register. Search a name, owner, licence number, road, door number, trade or GST number; narrow by status, this year's renewal,
    ward, class or trade; or find what is licensed at a property (upin), as Property Tax and Water do. Trades not renewed are
    listed largest fee first, the rest by licence number.
    """
    ctx.require("register.view")
    now = today()
    year = licence_year_of(now)
    stmt = _register_query(ctx, year, search, status, renewal, ward_id, class_code, category_id, upin)
    order = [TrlLicenceYear.fee.desc(), TrlEstablishment.licence_no] if status == "NOT_RENEWED" else [TrlEstablishment.licence_no]
    rows, total = await paginate(db, stmt.order_by(*order), skip, limit)
    wards = await _wards(db, ctx.tenant_id)
    classes = await class_map(db, ctx.tenant_id)
    schedule = await schedule_on(db, ctx.tenant_id, now)
    late = late_percent(loads(schedule.rules_json, {}), year, now) if schedule else 0
    items = []
    for est, cat, y in rows:
        ward = wards.get(est.ward_id)
        cls = classes.get(cat.class_code)
        owes = None
        if est.status == "NOT_RENEWED" and y is not None:
            owes = float(y.fee + rupees(y.fee * late / 100))
        items.append({
            "id": est.id, "licenceNo": est.licence_no, "name": est.name, "owner": est.owner_name, "categoryId": cat.id, "categoryName": cat.name,
            "classCode": cat.class_code, "className": cls.name if cls else None, "wardId": est.ward_id,
            "wardNumber": ward.ward_number if ward else None, "wardName": ward.ward_name if ward else None, "roadName": est.road_name,
            "status": est.status, "validTo": est.valid_to, "firstYear": est.first_year, "risk": cat.risk,
            "thisYear": _year_dict(y) if y is not None else None, "owes": owes,
        })
    return page(items, total, skip, limit)


@router.get("/establishments/summary")
async def register_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Counts for the register's opening sentence and its quick filters."""
    ctx.require("register.view")
    year = licence_year_of(today())
    by_status = dict((await db.execute(select(TrlEstablishment.status, func.count(TrlEstablishment.id))
                                       .where(TrlEstablishment.tenant_id == ctx.tenant_id).group_by(TrlEstablishment.status))).all())
    by_outcome = dict((await db.execute(select(TrlLicenceYear.outcome, func.count(TrlLicenceYear.id))
                                        .where(TrlLicenceYear.tenant_id == ctx.tenant_id, TrlLicenceYear.year == year)
                                        .group_by(TrlLicenceYear.outcome))).all())
    paid = await db.scalar(select(func.coalesce(func.sum(TrlLicenceYear.paid), 0))
                           .where(TrlLicenceYear.tenant_id == ctx.tenant_id, TrlLicenceYear.year == year)) or 0
    return {"total": sum(by_status.values()), "inForce": by_status.get("IN_FORCE", 0), "notRenewed": by_status.get("NOT_RENEWED", 0),
            "closed": by_status.get("CLOSED", 0), "newThisYear": by_outcome.get("NEW", 0), "renewedOnTime": by_outcome.get("ON_TIME", 0),
            "renewedLate": by_outcome.get("LATE", 0), "paidThisYear": float(paid), "yearLabel": year_label(year)}


async def _property_link(db: AsyncSession, est: TrlEstablishment) -> Optional[Dict]:
    """The property tax record the trade sits in, with its owners and dues, when the two are linked."""
    if not est.ptx_property_id:
        return None
    from app.api.v1.ptx.common import balances, dues_summary
    from app.db.ptx_models import PtxParty, PtxProperty
    prop = await db.scalar(select(PtxProperty).where(PtxProperty.id == est.ptx_property_id, PtxProperty.tenant_id == est.tenant_id))
    if prop is None:
        return None
    owners = (await db.execute(select(PtxParty.full_name).where(PtxParty.property_id == prop.id, PtxParty.role == "OWNER",
                                                                PtxParty.is_current.is_(True)))).scalars().all()
    dues = dues_summary(await balances(db, prop.tenant_id, prop.id))
    return {"upin": prop.upin, "address": prop.address, "status": prop.status, "owners": list(owners), "totalDue": dues["totalDue"]}


async def _water_links(db: AsyncSession, est: TrlEstablishment) -> List[Dict]:
    if not est.property_upin:
        return []
    from app.db.water_models import WaterConnection
    rows = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == est.tenant_id, WaterConnection.upin == est.property_upin)
                             .order_by(WaterConnection.consumer_no))).scalars().all()
    return [{"consumerNo": c.consumer_no, "category": c.category_code, "status": c.status} for c in rows]


def _mask(mobile: Optional[str]) -> Optional[str]:
    digits = "".join(ch for ch in (mobile or "") if ch.isdigit())
    return f"{digits[:2]}••••••{digits[-2:]}" if len(digits) >= 6 else None


@router.get("/establishments/{licence_no}")
async def establishment_record(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """One trade: its licence now, the fee and why, each licence year, and what other departments read."""
    ctx.require("register.view")
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == ctx.tenant_id,
                                                         func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper()))
    if est is None:
        raise not_found(f"No trade holds licence {licence_no}.")
    cat = await db.get(TrlTradeCategory, est.category_id)
    cls = (await class_map(db, ctx.tenant_id)).get(cat.class_code)
    ward = await db.get(Ward, est.ward_id)
    now = today()
    year = licence_year_of(now)
    years = (await db.execute(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id)
                              .order_by(TrlLicenceYear.year.desc()))).scalars().all()
    this_year = next((y for y in years if y.year == year), None)

    # the year's fee: as charged when this year's licence was paid for; otherwise worked out on today's rules
    fee = None
    schedule = await schedule_on(db, ctx.tenant_id, now)
    if this_year is not None and this_year.paid and this_year.working_json:
        sched = await db.get(TrlFeeSchedule, this_year.schedule_id) if this_year.schedule_id else None
        fee = {"working": loads(this_year.working_json, {}), "charged": True, "scheduleRef": sched.reference if sched else None,
               "scheduleSource": sched.source if sched else None}
    elif schedule is not None and cls is not None and est.status != "CLOSED":
        rules = loads(schedule.rules_json, {})
        try:
            w = work_out(rules, cls.basis, cls.code, area=est.area_sqft, width=est.road_width_ft, units=est.units,
                         concession=concession_applies(rules, est.is_msme, est.first_year, year))
            fee = {"working": working_json(w), "charged": False, "scheduleRef": schedule.reference, "scheduleSource": schedule.source}
        except FeeError as e:
            fee = {"working": None, "charged": False, "problem": str(e)}

    owes = None
    if est.status == "NOT_RENEWED" and this_year is not None and schedule is not None:
        percent = late_percent(loads(schedule.rules_json, {}), year, now)
        late = rupees(this_year.fee * percent / 100)
        owes = {"fee": float(this_year.fee), "latePercent": percent, "lateFee": float(late), "total": float(this_year.fee + late)}

    from .licensing import business_view, registration_kinds
    kinds = await registration_kinds(db, ctx.tenant_id)
    reminder = int(await get_setting(db, ctx.tenant_id, "registrations.reminderDays") or 0)
    registrations = []
    for r in (await db.execute(select(TrlRegistration).where(TrlRegistration.establishment_id == est.id).order_by(TrlRegistration.kind))).scalars().all():
        remind_on = r.valid_to - datetime.timedelta(days=reminder) if r.valid_to else None
        state = "ENDED" if r.valid_to and r.valid_to < now else "ENDING" if remind_on and remind_on <= now else "IN_FORCE"
        registrations.append({"kind": r.kind, "name": kinds.get(r.kind, {}).get("name", r.kind), "number": r.number, "validTo": r.valid_to,
                              "remindOn": remind_on, "state": state})
    issuing = await db.scalar(select(TrlApplication).where(TrlApplication.establishment_id == est.id, TrlApplication.status == "ISSUED",
                                                           TrlApplication.kind.in_(["NEW", "PART_AREA"]))
                              .order_by(TrlApplication.created_at.desc()).limit(1))
    events = await _events(db, est)
    from .ahead import ahead_view
    from .enterprise import enterprise_view
    from .field import record_inspections
    visits = await record_inspections(db, est)
    events = sorted(events + visits["events"], key=lambda e: e["on"], reverse=True)
    return {
        "id": est.id, "licenceNo": est.licence_no, "name": est.name, "owner": est.owner_name, "ownerMobile": _mask(est.owner_mobile),
        "category": {"id": cat.id, "code": cat.code, "name": cat.name, "risk": cat.risk, "isGeneral": cat.is_general, "decideDays": cat.decide_days},
        "tradeClass": {"code": cls.code, "name": cls.name, "basis": cls.basis, "unit": cls.unit} if cls else None,
        "ward": {"id": ward.id, "number": ward.ward_number, "name": ward.ward_name} if ward else None,
        "doorNo": est.door_no, "roadName": est.road_name, "roadWidthFt": est.road_width_ft, "areaSqft": est.area_sqft, "units": est.units,
        "isMsme": est.is_msme, "status": est.status, "firstYear": est.first_year, "firstYearLabel": year_label(est.first_year),
        "validTo": est.valid_to, "closedOn": est.closed_on, "yearLabel": year_label(year), "fee": fee, "owes": owes,
        "years": [_year_dict(y) for y in years],
        "property": await _property_link(db, est), "propertyUpin": est.property_upin, "water": await _water_links(db, est),
        "registrations": registrations,
        # the business's GST number, for the departments that read the register (TRL-T18) and for Finance's GST invoices
        "gstin": next((g["number"] for g in registrations if g["kind"] == "GST"), None),
        "business": await business_view(db, ctx.tenant_id, establishment_id=est.id),
        "application": {"applicationNo": issuing.application_no, "kind": issuing.kind, "channel": issuing.channel, "receivedOn": issuing.received_on,
                        "decidedBy": issuing.decided_by, "conditions": loads(issuing.conditions_json, [])} if issuing else None,
        "events": events,
        "enterprise": await enterprise_view(db, ctx.tenant_id, establishment_id=est.id), **await ahead_view(db, est),
        "openCase": next((e for e in events if e["type"] == "CASE" and e["open"]), None),
        "nextInspection": visits["next"],
    }


async def _events(db: AsyncSession, est: TrlEstablishment) -> List[Dict]:
    """What happened to the licence besides its yearly fee: notices, hearings and changes, newest first."""
    from app.db.trl_models import TrlCase, TrlNotice
    out: List[Dict] = []
    for n in (await db.execute(select(TrlNotice).where(TrlNotice.establishment_id == est.id))).scalars().all():
        what = {"RENEWAL": "Renewal notice", "REMINDER": "Reminder"}.get(n.kind, "Show-cause notice")
        out.append({"type": "NOTICE", "on": n.issued_on, "tone": "pending", "open": False, "ref": n.notice_no,
                    "text": f"{what} {n.notice_no} sent by {channel_text(n.channel)}" + (f"; reply by {n.reply_by:%d %b %Y}" if n.reply_by else "")})
    for c in (await db.execute(select(TrlCase).where(TrlCase.establishment_id == est.id))).scalars().all():
        open_ = c.status != "DECIDED"
        if c.kind == "SHOW_CAUSE":
            text = (f"Show-cause case {c.case_no}: proposal to {'suspend' if c.proposal == 'SUSPEND' else 'cancel'} the licence; "
                    + (f"hearing {c.hearing_on:%d %b %Y}" if open_ else f"decided {c.decided_on:%d %b %Y}: {(c.decision or '').lower()}"))
        else:
            text = (f"Revision petition {c.case_no} against the late fee for {year_label(c.year)}; "
                    + ("with the Commissioner" if open_ else f"decided {c.decided_on:%d %b %Y}: {(c.decision or '').lower()}"
                       + (f", ₹{int(c.refund):,} refunded" if c.refund else "")))
        out.append({"type": "CASE", "on": c.filed_on, "tone": "pending" if open_ else "neutral", "open": open_, "ref": c.case_no, "kind": c.kind,
                    "text": text, "suspendUntil": c.suspend_until, "decision": c.decision})
    for a in (await db.execute(select(TrlApplication).where(TrlApplication.establishment_id == est.id,
                                                             TrlApplication.kind.in_(["CHANGE", "SHIFT", "SURRENDER"])))).scalars().all():
        what = {"CHANGE": "change", "SHIFT": "move", "SURRENDER": "closing"}[a.kind]
        state = {"WITH_DESK": "with the desk", "PAYMENT_DUE": "approved, fee to pay", "RETURNED": "sent back", "REJECTED": "rejected",
                 "ISSUED": "done"}[a.status]
        out.append({"type": "CHANGE", "on": a.received_on, "tone": "info", "open": a.status in ("WITH_DESK", "PAYMENT_DUE", "RETURNED"),
                    "ref": a.application_no, "text": f"Asked for a {what}, application {a.application_no}: {state}"})
    return sorted(out, key=lambda e: e["on"], reverse=True)


@router.get("/establishments/{licence_no}/certificate")
async def establishment_certificate(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The licence certificate as it prints, for a licence in force."""
    ctx.require("register.view")
    from .licensing import certificate_of
    est = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == ctx.tenant_id,
                                                         func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper()))
    if est is None:
        raise not_found(f"No trade holds licence {licence_no}.")
    cert = await certificate_of(db, ctx.tenant_id, est=est)
    if cert is None:
        from app.core.module_kit import conflict
        raise conflict("This licence is not in force, so there is no licence to print.")
    return cert
