"""Fire NOC's pages: applying, the desk, the officer's decisions, the dashboard and the public check of a NOC."""
import datetime
import json
import secrets
from collections import Counter
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.water.network import fire_hydrants
from app.core.module_kit import clock_text, commas, day_text, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding
from app.db.fnc_work_models import FncDetail
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .findings import from_application
from .link import tell_permit
from .money import book, give_back
from .more import more_of
from .oversight import standing
from .plan import detail_row, read_tests
from .register import keep_building
from .renewals import EstablishmentIn, notified, take_establishment, valid_until
from .rules import (GRADES, KINDS, Ctx, add_event, applicability, checklist_for, describe, details_of, fee_detail, fee_for, fnc_ctx, get_app, grade, iso, issuing_authority, loads, need_staff, next_number, settings_of,
                    tell_all)
from .visits import FoundIn, SpotIn, apart, at_place, new_visit, of_application, read_found, waiting

router = APIRouter()


@router.get("/setup")
async def setup(ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    s = await settings_of(db, ctx.tenant_id)
    return {"occupancies": s["occupancies"], "checklist": s["checklist"], "fees": s["fees"], "riskBands": s["risk.bands"],
            "validityYears": s["validityYears"], "staff": ctx.staff, "applicability": s.get("applicability"),
            "deficiencyDays": s.get("deficiencyDays"), "nbc": s["nbc"], "decisionDays": s["decisionDays"], "liveTests": s["liveTests"],
            "checklistMore": s["checklist.more"], "establishments": s["establishments"], "decisionDaysMore": s["decisionDays.more"], "reminderDays": s["reminderDays"], "visits": s["visits"], "causes": s["fires"]["causes"], "enforce": s["enforce"],
            "refund": s["refund"], "cashier": ctx.cashier, "chief": ctx.chief}


class ApplyIn(CamelModel):
    kind: str
    building_name: str = Field(min_length=3, max_length=200)
    address: str = Field(min_length=5, max_length=300)
    ward_no: Optional[int] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    property_upin: Optional[str] = Field(None, max_length=40)
    occupancy: str
    height_m: float = Field(ge=0, le=300)
    floors: int = Field(ge=1, le=120)
    built_up_sqm: float = Field(gt=0, le=1_000_000)
    occupants: int = Field(ge=0, le=200_000)
    hazardous_storage: Optional[str] = None
    event_from: Optional[datetime.datetime] = None
    event_to: Optional[datetime.datetime] = None
    applicant_name: str = Field(min_length=2, max_length=150)
    applicant_mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    establishment: Optional[EstablishmentIn] = None  # a hotel, school or godown inside a property


@router.post("/preview")
async def preview(body: ApplyIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """The grade, fee and checklist the application would get, before it is sent."""
    s = await settings_of(db, ctx.tenant_id)
    needed, why = applicability(s, body.occupancy, body.height_m)
    if body.kind == "ESTABLISHMENT" and body.establishment is not None:
        k, needed, why = notified(s, body.establishment.kind, body.establishment.beds, body.height_m, body.built_up_sqm)
        body.occupancy = k["occupancy"]
    score, g, reasons = grade(s, body.occupancy, body.height_m, body.occupants, body.built_up_sqm, bool(body.hazardous_storage))
    return {"riskScore": score, "riskGrade": g, "riskReasons": reasons, "fee": fee_for(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy),
            "feeBasis": fee_detail(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy)[1],
            "checklist": checklist_for(s, g, body.height_m, body.occupancy), "validityYears": s["validityYears"][g],
            "nocRequired": needed, "applicabilityReason": why, "issuingAuthority": issuing_authority(s, body.height_m)}


@router.post("/applications")
async def apply(body: ApplyIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    if body.kind not in KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown kind of application.")
    if body.kind == "EVENT" and not (body.event_from and body.event_to and body.event_to > body.event_from):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give when the event starts and ends.")
    s = await settings_of(db, ctx.tenant_id)
    if body.kind == "ESTABLISHMENT" and body.establishment is not None:
        body.occupancy = notified(s, body.establishment.kind, body.establishment.beds, body.height_m, body.built_up_sqm)[0]["occupancy"]
    score, g, reasons = grade(s, body.occupancy, body.height_m, body.occupants, body.built_up_sqm, bool(body.hazardous_storage))
    n = await next_number(db, ctx.tenant_id, "application")
    now = utcnow()
    a = FncApplication(
        tenant_id=ctx.tenant_id, sub_tenant_id=ctx.sub_tenant_id, app_no=f"{ctx.tenant_id}-FNC-{n:07d}", kind=body.kind,
        building_name=body.building_name.strip(), address=body.address.strip(), ward_no=body.ward_no, lat=body.lat, lng=body.lng,
        property_upin=(body.property_upin or "").strip().upper() or None, occupancy=body.occupancy, height_m=body.height_m, floors=body.floors, built_up_sqm=body.built_up_sqm, occupants=body.occupants,
        hazardous_storage=(body.hazardous_storage or "").strip() or None, event_from=body.event_from, event_to=body.event_to,
        applicant_name=body.applicant_name.strip(), applicant_mobile=body.applicant_mobile,
        applicant_username=None if ctx.staff else ctx.username, channel="COUNTER" if ctx.staff else "PORTAL",
        risk_score=score, risk_grade=g, risk_reasons_json=json.dumps(reasons), fee=fee_for(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy),
        status="FEE_DUE", checklist_json="{}", events_json="[]", created_at=now, updated_at=now)
    add_event(a, ctx.name, "RECEIVED", f"Graded {g.lower()} risk ({score} points); fee Rs {commas(a.fee)}")
    db.add(a)
    if body.kind == "ESTABLISHMENT":
        db.add(await take_establishment(db, s, a, body.establishment))
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/pay")
async def pay(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Pays the fee online."""
    a = await get_app(db, ctx, no, lock=True)
    receipt = await book.pay_online(db, ctx, a)
    await db.commit()
    return {**await tell_all(db, a, await settings_of(db, ctx.tenant_id), ctx), "receiptNo": receipt.receipt_no}


@router.get("/applications")
async def list_applications(
    search: Optional[str] = Query(None), status_: Optional[str] = Query(None, alias="status"), grade_: Optional[str] = Query(None, alias="grade"),
    kind: Optional[str] = Query(None), view: Optional[str] = Query(None),
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
    ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db),
):
    q = select(FncApplication).where(FncApplication.tenant_id == ctx.tenant_id)
    if not ctx.staff:
        q = q.where(FncApplication.applicant_username == ctx.username)
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(FncApplication.app_no.ilike(like), FncApplication.building_name.ilike(like), FncApplication.address.ilike(like),
                        FncApplication.applicant_name.ilike(like), FncApplication.certificate_no.ilike(like),
                        FncApplication.property_upin.ilike(like)))
    if status_:
        q = q.where(FncApplication.status == status_)
    if grade_:
        q = q.where(FncApplication.risk_grade == grade_)
    if kind:
        q = q.where(FncApplication.kind == kind)
    if view == "expiring":
        s = await settings_of(db, ctx.tenant_id)
        q = q.where(FncApplication.status == "ISSUED", FncApplication.valid_until <= utcnow() + datetime.timedelta(days=s["reminderDays"]))
    elif view == "permits":
        q = q.where(FncApplication.app_no.in_(select(FncDetail.app_no).where(FncDetail.tenant_id == ctx.tenant_id, FncDetail.permit_app_no.isnot(None))))
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(FncApplication.created_at.desc()).offset(skip).limit(limit))).scalars().all()
    s = await settings_of(db, ctx.tenant_id)
    numbers = [a.app_no for a in rows]
    details, more = await details_of(db, ctx.tenant_id, numbers), await more_of(db, ctx.tenant_id, numbers)
    return {"items": [describe(a, s, ctx, details.get(a.app_no), more[a.app_no]) for a in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/applications/{no}")
async def get_application(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    a = await get_app(db, ctx, no)
    return {**await tell_all(db, a, await settings_of(db, ctx.tenant_id), ctx), "money": await book.money_of(db, ctx.tenant_id, a.app_no)}


class TestIn(CamelModel):
    ok: bool = False
    reading: Optional[float] = Field(None, ge=0, le=100_000)


class ActionIn(CamelModel):
    action: str  # SCHEDULE, INSPECT, ISSUE, REJECT, REINSPECT
    inspection_at: Optional[datetime.datetime] = None
    checklist: Optional[Dict[str, bool]] = None
    tests: Optional[Dict[str, TestIn]] = None  # a final NOC: each system tried in front of the inspector
    remark: Optional[str] = Field(None, max_length=2000)
    spot: Optional[SpotIn] = None
    photos: List[str] = Field(default_factory=list, max_length=12)
    found: Dict[str, FoundIn] = Field(default_factory=dict)  # notes, figures and photos, by measure


@router.post("/applications/{no}/actions")
async def act(no: str, body: ActionIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a = await get_app(db, ctx, no, lock=True)
    s = await settings_of(db, ctx.tenant_id)
    said = await tell_all(db, a, s, ctx)
    can = said["can"]
    remark = (body.remark or "").strip()
    if body.action == "SCHEDULE":
        if not can["schedule"] or not body.inspection_at:
            raise HTTPException(status.HTTP_409_CONFLICT, "An inspection cannot be set now.")
        a.inspection_at = body.inspection_at.replace(tzinfo=None)
        a.inspector_username, a.inspector_name, a.status = ctx.username, ctx.name, "INSPECTION"
        await set_visit(db, a)
        add_event(a, ctx.name, "INSPECTION_SET", f"Joint inspection on {clock_text(a.inspection_at)}" + (f". {remark}" if remark else ""))
    elif body.action == "INSPECT":
        if not can["inspect"] or body.checklist is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "The inspection cannot be recorded now.")
        items = checklist_for(s, a.risk_grade, a.height_m, a.occupancy)
        away, far = at_place(s, a.lat, a.lng, body.spot, body.photos, remark)
        for c in items:  # one not marked is one not in place
            body.found.setdefault(c["code"], FoundIn()).ok = bool(body.checklist.get(c["code"]))
        found = read_found(items, body.found)
        tried = {}
        if a.kind == "FINAL":
            tried, d = read_tests(s, a, body.tests or {}), await detail_row(db, a)
            d.tests_json, d.tests_at, d.tests_by = json.dumps(tried), utcnow(), ctx.name
        a.checklist_json = json.dumps({k: f["ok"] for k, f in found.items()})
        failed = {f"TEST_{t['code']}": {"en": f"{t['en']} (test failed)", "ok": tried[t["code"]]["ok"]} for t in s["liveTests"] if t["code"] in tried}
        missing = [f["en"] for f in {**found, **failed}.values() if not f["ok"]]
        a.inspected_at, a.inspection_remark = utcnow(), remark or None
        a.inspector_username, a.inspector_name = ctx.username, ctx.name  # who actually recorded it (for the second check)
        where = "" if away is None else f". Recorded {apart(away)} from the building" if far else f". Recorded at the building ({apart(away)})"
        add_event(a, ctx.name, "INSPECTED", ("All safety measures in place" + (f", {len(tried)} systems tried and working" if tried else "") if not missing else f"{len(missing)} not in place: " + "; ".join(missing)) + where)
        if missing:
            # FNC-N08: a deficiency notice with a deadline by risk grade; the fire cell inspects again once they are fixed
            days = int((s.get("deficiencyDays") or {}).get(a.risk_grade, 30))
            a.deficiency_due_at = a.inspected_at + datetime.timedelta(days=days)
            add_event(a, ctx.name, "DEFICIENCY_NOTICE", f"Put the {len(missing)} missing measures in place by {day_text(a.deficiency_due_at)}")
        else:
            a.deficiency_due_at = None
        await db.flush()
        b = await keep_building(db, s, a, ctx.name)
        v = await of_application(db, ctx, a, b.building_no if b else None, away, far, body.spot, body.photos, found, remark)
        await from_application(db, s, a, b, ctx.name, v.visit_no, {**found, **failed})
        await keep_building(db, s, a, ctx.name)  # the rating, with what was found
    elif body.action == "REINSPECT":
        # FNC-N08 re-inspection: the owner reports the measures fixed; a new inspection is booked (needs a date)
        if not can["reinspect"] or not body.inspection_at:
            raise HTTPException(status.HTTP_409_CONFLICT, "A re-inspection can be booked only after an inspection found measures missing.")
        a.inspection_at = body.inspection_at.replace(tzinfo=None)
        a.inspected_at = None
        await set_visit(db, a)
        add_event(a, ctx.name, "REINSPECTION_SET", f"Re-inspection on {clock_text(a.inspection_at)}" + (f". {remark}" if remark else ""))
    elif body.action == "ISSUE":
        if not can["issue"]:
            if said.get("issueNeedsAnotherOfficer"):
                raise HTTPException(status.HTTP_409_CONFLICT, "You recorded this inspection, so another fire officer or the Commissioner issues the NOC.")
            if a.kind == "PROVISIONAL" and a.status != "FEE_DUE" and not said["planOk"]:
                raise HTTPException(status.HTTP_409_CONFLICT, "The fire plan still has points to put right." if said["plan"] else "The owner has to give the fire plan first.")
            raise HTTPException(status.HTTP_409_CONFLICT, "Every safety measure must be in place before the NOC is issued.")
        covers = [x for x in (a.app_no, (said["renewal"] or {}).get("fromAppNo")) if x]
        if await db.scalar(select(FncBuilding.id).where(FncBuilding.tenant_id == ctx.tenant_id, FncBuilding.state == "SEALED", FncBuilding.app_no.in_(covers))):
            raise HTTPException(status.HTTP_409_CONFLICT, "This building is sealed. The Commissioner lifts the order first.")
        n = await next_number(db, ctx.tenant_id, "certificate")
        now = utcnow()
        a.certificate_no = f"{ctx.tenant_id}/FNOC/{now:%Y}/{n:05d}"
        a.verify_code = secrets.token_hex(5).upper()
        a.issued_at, a.issued_by_name, a.status, a.decision_remark = now, ctx.name, "ISSUED", remark or None
        a.deficiency_due_at = None
        a.valid_until = await valid_until(db, s, a, now)
        add_event(a, ctx.name, "ISSUED", f"Fire NOC {a.certificate_no} issued, valid until {day_text(a.valid_until)}")
        await tell_permit(db, a, True)
        await visits_done(db, ctx, a)
        await keep_building(db, s, a, ctx.name)
    elif body.action == "REJECT":
        if not can["reject"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for rejecting.")
        a.status, a.decision_remark = "REJECTED", remark
        add_event(a, ctx.name, "REJECTED", remark)
        await give_back(db, ctx, a, s)
        await tell_permit(db, a, False, remark)
        await visits_done(db, ctx, a)
        await keep_building(db, s, a, ctx.name)
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown action.")
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def set_visit(db: AsyncSession, a: FncApplication) -> None:
    """The inspection goes on the list of visits, or moves to its new day there."""
    v = await waiting(db, a.tenant_id, "APPLICATION", app_no=a.app_no) or await new_visit(db, a.tenant_id, "APPLICATION", a.inspection_at.date(), app_no=a.app_no)
    v.due_on, v.set_for = a.inspection_at.date(), a.inspection_at


async def visits_done(db: AsyncSession, ctx: Ctx, a: FncApplication) -> None:
    """The application is decided: its reports count, and one still to be made falls away."""
    for v in (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no].visits:
        if v.purpose == "APPLICATION" and v.state in ("DUE", "REPORTED"):
            v.state, v.decided_by, v.decided_at = "ACCEPTED" if v.state == "REPORTED" else "CANCELLED", ctx.name, utcnow()


@router.get("/dashboard")
async def dashboard(ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    s = await settings_of(db, ctx.tenant_id)
    rows = (await db.execute(select(FncApplication).where(FncApplication.tenant_id == ctx.tenant_id))).scalars().all()
    now = utcnow()
    by_status = Counter(a.status for a in rows)
    issued = [a for a in rows if a.status == "ISSUED"]
    live = [a for a in issued if a.valid_until and a.valid_until >= now]
    expiring = sorted([a for a in live if (a.valid_until - now).days <= s["reminderDays"]], key=lambda a: a.valid_until)
    days = [(a.issued_at - a.created_at).total_seconds() / 86400 for a in issued if a.issued_at]
    months = []
    for i in range(5, -1, -1):
        y, m = now.year, now.month - i
        while m <= 0:
            m, y = m + 12, y - 1
        rec = sum(1 for a in rows if a.created_at.year == y and a.created_at.month == m)
        iss = sum(1 for a in issued if a.issued_at and a.issued_at.year == y and a.issued_at.month == m)
        months.append({"month": f"{y}-{m:02d}", "received": rec, "issued": iss})
    details = await details_of(db, ctx.tenant_id, [a.app_no for a in rows])
    more = await more_of(db, ctx.tenant_id, [a.app_no for a in rows if a.status in ("SCRUTINY", "INSPECTION")])
    told = {a.app_no: describe(a, s, None, details.get(a.app_no), more.get(a.app_no)) for a in rows if a.status in ("SCRUTINY", "INSPECTION")}
    late = [x for x in told.values() if x["daysLeft"] is not None and x["daysLeft"] < 0 and not x["deficiencyDueAt"]]
    occ = {o["code"]: o for o in s["occupancies"]}
    by_occ = Counter(a.occupancy for a in rows)
    return {
        "figures": {
            "total": len(rows), "pending": sum(by_status[k] for k in ("FEE_DUE", "SCRUTINY", "INSPECTION")),
            "inspections": by_status["INSPECTION"], "live": len(live), "expiring": len(expiring), "rejected": by_status["REJECTED"],
            "feesCollected": float(sum((Decimal(str(a.fee or 0)) for a in rows if a.fee_paid_at), Decimal("0"))),
            "deficient": sum(1 for a in rows if a.status == "INSPECTION" and a.deficiency_due_at is not None),
            "deficientOverdue": sum(1 for a in rows if a.status == "INSPECTION" and a.deficiency_due_at is not None and a.deficiency_due_at < now), "avgDaysToIssue": round(sum(days) / len(days), 1) if days else None,
            "late": len(late), "fromPermits": sum(1 for d in details.values() if d.permit_app_no),
            "highRiskLive": sum(1 for a in live if a.risk_grade in ("HIGH", "SEVERE")),
        },
        "pipeline": [{"status": k, "count": by_status[k]} for k in ("FEE_DUE", "SCRUTINY", "INSPECTION", "ISSUED", "REJECTED")],
        "grades": [{"grade": g, "count": sum(1 for a in rows if a.risk_grade == g)} for g in GRADES],
        "occupancies": [{"code": k, "en": occ.get(k, {}).get("en", k), "count": v} for k, v in by_occ.most_common()],
        "months": months,
        "expiring": [describe(a, s) for a in expiring[:6]],
        "upcoming": [describe(a, s) for a in sorted([a for a in rows if a.status == "INSPECTION" and not a.inspected_at and a.inspection_at],
                                                     key=lambda a: a.inspection_at)[:5]],
        "map": [{"appNo": a.app_no, "name": a.building_name, "lat": a.lat, "lng": a.lng, "grade": a.risk_grade, "status": a.status}
                for a in rows if a.lat and a.lng],
        "hydrants": await fire_hydrants(db, ctx.tenant_id, s["hydrants"]), "standing": await standing(db, s, ctx.tenant_id, list(rows)),
    }


@router.get("/applicability")
async def check_applicability(occupancy: str = Query(...), height_m: float = Query(0, alias="heightM", ge=0, le=300),
                              ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """FNC-FR-002: whether a building needs a Fire NOC and who issues it, for applicants, Building Permission and Trade Licences."""
    s = await settings_of(db, ctx.tenant_id)
    if not any(o["code"] == occupancy for o in s["occupancies"]):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown kind of building.")
    needed, why = applicability(s, occupancy, height_m)
    return {"occupancy": occupancy, "heightM": height_m, "nocRequired": needed, "reason": why,
            "issuingAuthority": issuing_authority(s, height_m)}


@router.get("/register/property/{upin}")
async def property_noc(upin: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """FNC-FR-006 / FR-014, TRL-T16: the newest Fire NOC on a property (by its UPIN) and whether it is valid today, so Trade
    Licences and Building Permission can check it. Only what a check needs is returned (the QR check shows the same)."""
    now = utcnow()
    a = await db.scalar(select(FncApplication).where(
        FncApplication.tenant_id == ctx.tenant_id, FncApplication.property_upin == upin.strip().upper(),
        FncApplication.status == "ISSUED").order_by(FncApplication.valid_until.desc()).limit(1))
    if a is None:
        return {"upin": upin.strip().upper(), "valid": False, "noc": None}
    return {"upin": a.property_upin, "valid": bool(a.valid_until and a.valid_until >= now),
            "noc": {"certificateNo": a.certificate_no, "buildingName": a.building_name, "kind": a.kind, "occupancy": a.occupancy,
                    "riskGrade": a.risk_grade, "issuedAt": iso(a.issued_at), "validUntil": iso(a.valid_until)}}


@router.get("/verify/{code}")
async def verify(code: str, db: AsyncSession = Depends(get_read_db)):
    """What the QR on a certificate opens: anyone can check a Fire NOC is genuine and still valid. No sign-in."""
    a = await db.scalar(select(FncApplication).where(FncApplication.verify_code == code.strip().upper()))
    if a is None or not a.certificate_no:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Fire NOC has this code.")
    plan = loads(((await details_of(db, a.tenant_id, [a.app_no])).get(a.app_no) or FncDetail()).plan_json, None)
    return {"certificateNo": a.certificate_no, "buildingName": a.building_name, "address": a.address, "riskGrade": a.risk_grade, "kind": a.kind, "blocks": [b["name"] for b in plan["blocks"]] if plan else [],
            "issuedAt": iso(a.issued_at), "validUntil": iso(a.valid_until), "valid": bool(a.status == "ISSUED" and a.valid_until and a.valid_until >= utcnow()), "withdrawn": a.status == "WITHDRAWN"}
