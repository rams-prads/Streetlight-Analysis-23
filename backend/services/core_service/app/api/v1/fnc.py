"""
Fire NOC (module FNC), first slice:
  FNC-N02 risk grading, N03 provisional / N04 final / N05 renewal / N06 event applications, N07 safety checklist,
  N08 inspection, N09 fee (stand-in gateway), N10 certificate with a QR anyone can check, N11 expiry reminders (expiring list),
  N15 risk map with hydrants, N17 dashboard.

Occupancy kinds, risk points and bands, fees, validity, the checklist and the hydrant register are data in fnc_settings,
seeded per city (DEFAULT_SETTINGS below is only the first-run default) and kept by the fire cell.
"""
import datetime
import json
import secrets
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.db.fnc_models import FncApplication, FncCounter, FncSetting
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

router = APIRouter(prefix="/fnc", tags=["Fire NOC"])

STAFF_ROLES = {"fire_officer", "super_admin", "system_admin", "commissioner"}
KINDS = {"PROVISIONAL", "FINAL", "RENEWAL", "EVENT"}
GRADES = ["LOW", "MODERATE", "HIGH", "SEVERE"]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "occupancies": [
        {"code": "RESIDENTIAL_HIGHRISE", "en": "Residential high-rise", "te": "నివాస బహుళ అంతస్తు", "points": 20},
        {"code": "COMMERCIAL", "en": "Shops, offices and malls", "te": "దుకాణాలు, కార్యాలయాలు, మాల్స్", "points": 30},
        {"code": "EDUCATIONAL", "en": "Schools and colleges", "te": "పాఠశాలలు, కళాశాలలు", "points": 30},
        {"code": "HOTEL", "en": "Hotels and lodges", "te": "హోటళ్లు, లాడ్జీలు", "points": 35},
        {"code": "STORAGE", "en": "Godowns and storage", "te": "గోదాములు", "points": 35},
        {"code": "ASSEMBLY", "en": "Cinemas, function halls, places of worship", "te": "సినిమా హాళ్లు, ఫంక్షన్ హాళ్లు", "points": 40},
        {"code": "INDUSTRIAL", "en": "Factories and workshops", "te": "కర్మాగారాలు", "points": 40},
        {"code": "HOSPITAL", "en": "Hospitals and nursing homes", "te": "ఆసుపత్రులు", "points": 45},
        {"code": "EVENT", "en": "Event or temporary structure", "te": "కార్యక్రమం / తాత్కాలిక నిర్మాణం", "points": 30},
    ],
    # points added when a measure is over a threshold (the highest band that applies counts)
    "risk.points": {
        "heightM": [[15, 10], [24, 20], [45, 30]],
        "occupants": [[50, 5], [300, 10], [1000, 20]],
        "builtUpSqm": [[2000, 5], [10000, 10]],
        "hazardousStorage": 20,
    },
    # a score below the first number is LOW, below the second MODERATE, below the third HIGH, otherwise SEVERE
    "risk.bands": [40, 60, 80],
    # Fire precaution fee as published by the Telangana State Disaster Response & Fire Services Department (TS-iPASS guidelines,
    # page last updated 30-10-2025; Telangana Fire Service Act 1999 s.25 allows Rs 5-10 per sq m on high-rise buildings).
    # Above highRiseFromM: perSqmHighRise on the total built-up area, parking cellars included. Below it: a flat fee, "medium"
    # for the uses listed in mediumOccupancies (factories, godowns), "small" otherwise. An occupancy (final) NOC after a
    # provisional one, and a second inspection, cost inspectionShare of that fee, at most inspectionCap (G.O.Ms.No. 71 Home,
    # 1-4-2010). The department publishes no renewal or event fee: renewal is charged as an inspection, event stays a sample.
    "fees": {
        "version": 2, "source": "TSDRFS TS-iPASS guidelines (last updated 30-10-2025)",
        "highRiseFromM": 15, "perSqmHighRise": 10,
        "flatBelowHighRise": {"small": 500, "medium": 5000}, "mediumOccupancies": ["INDUSTRIAL", "STORAGE"],
        "inspectionShare": 0.10, "inspectionCap": 50000,
        "event": 3000, "eventIsSample": True,
    },
    "validityYears": {"LOW": 3, "MODERATE": 2, "HIGH": 1, "SEVERE": 1},
    "checklist": [
        {"code": "EXTINGUISHERS", "en": "Fire extinguishers, serviced and tagged", "from": "LOW"},
        {"code": "EXIT_SIGNS", "en": "Exit signs and emergency lights", "from": "LOW"},
        {"code": "ELECTRICAL", "en": "Electrical safety audit within a year", "from": "LOW"},
        {"code": "DETECTION", "en": "Smoke detection and manual call points", "from": "MODERATE"},
        {"code": "HOSE_REEL", "en": "Hose reels on every floor", "from": "MODERATE"},
        {"code": "TWO_STAIRS", "en": "Two separate staircases", "from": "MODERATE"},
        {"code": "SPRINKLERS", "en": "Automatic sprinklers", "from": "HIGH"},
        {"code": "WATER_TANK", "en": "Fire water tank and pump", "from": "HIGH"},
        {"code": "PA_SYSTEM", "en": "Public address system", "from": "HIGH"},
        {"code": "REFUGE", "en": "Refuge area and fire lift", "from": "SEVERE"},
    ],
    "reminderDays": 60,
    "hydrants": [
        {"id": "H-01", "name": "Hanamkonda chowrasta", "lat": 18.0089, "lng": 79.5627},
        {"id": "H-02", "name": "Kazipet junction", "lat": 17.9790, "lng": 79.5020},
        {"id": "H-03", "name": "Warangal fort road", "lat": 17.9580, "lng": 79.6120},
        {"id": "H-04", "name": "MGM hospital", "lat": 17.9740, "lng": 79.6000},
        {"id": "H-05", "name": "Subedari", "lat": 18.0020, "lng": 79.5560},
        {"id": "H-06", "name": "Station road, Warangal", "lat": 17.9690, "lng": 79.5940},
        {"id": "H-07", "name": "NIT campus gate", "lat": 17.9840, "lng": 79.5310},
        {"id": "H-08", "name": "Hanamkonda bus stand", "lat": 18.0050, "lng": 79.5710},
    ],
}


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def iso(d: Optional[datetime.datetime]) -> Optional[str]:
    return d.isoformat() + "Z" if d else None


def loads(s: Optional[str], default):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


# ------------------------------------------------------------------------------------------------
# Context
# ------------------------------------------------------------------------------------------------

class Ctx:
    def __init__(self, tenant_id: str, sub: Optional[str], user: Dict):
        roles = set(user.get("realm_access", {}).get("roles", []) or [])
        if user.get("role"):
            roles.add(user["role"])
        self.tenant_id = tenant_id
        self.sub_tenant_id = sub
        self.username = user.get("preferred_username") or user.get("email") or "unknown"
        self.name = user.get("name") or self.username
        self.staff = bool(roles & STAFF_ROLES)


async def fnc_ctx(tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                  x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID")) -> Ctx:
    return Ctx(tenant_id, (x_sub_tenant_id or "").strip().upper() or None, user)


def need_staff(ctx: Ctx) -> None:
    if not ctx.staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the fire cell can do this.")


async def settings_of(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    rows = (await db.execute(select(FncSetting).where(FncSetting.tenant_id == tenant_id))).scalars().all()
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        out[r.key] = loads(r.value_json, out.get(r.key))
    return out


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.get(FncCounter, (tenant_id, name))
    if row is None:
        row = FncCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
    row.value += 1
    return row.value


# ------------------------------------------------------------------------------------------------
# Rules: risk grade, fee, checklist, validity
# ------------------------------------------------------------------------------------------------

def _band(value: float, steps: List[List[float]]) -> int:
    pts = 0
    for limit, p in steps:
        if value > limit:
            pts = p
    return pts


def grade(s: Dict[str, Any], occupancy: str, height_m: float, occupants: int, built_up: float, hazardous: bool):
    occ = next((o for o in s["occupancies"] if o["code"] == occupancy), None)
    if occ is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown kind of building.")
    rp = s["risk.points"]
    parts = [(occ["en"], occ["points"]), (f"Height {height_m:g} m", _band(height_m, rp["heightM"])),
             (f"{occupants} people at a time", _band(occupants, rp["occupants"])),
             (f"{built_up:,.0f} sq m built up", _band(built_up, rp["builtUpSqm"]))]
    if hazardous:
        parts.append(("Stores hazardous material", rp["hazardousStorage"]))
    score = sum(p for _, p in parts)
    bands = s["risk.bands"]
    g = GRADES[sum(1 for b in bands if score >= b)]
    reasons = [{"text": t, "points": p} for t, p in parts if p]
    return score, g, reasons


def statutory_fee(s: Dict[str, Any], height_m: float, built_up: float, occupancy: str) -> Tuple[float, str]:
    """The fire precaution fee for a building, and how it was worked out, in words."""
    f = s["fees"]
    if float(height_m or 0) > float(f["highRiseFromM"]):
        rate = float(f["perSqmHighRise"])
        return round(rate * float(built_up or 0)), f"Rs {rate:g} per sq m on {float(built_up or 0):,.0f} sq m (above {f['highRiseFromM']} m)"
    size = "medium" if occupancy in f.get("mediumOccupancies", []) else "small"
    return float(f["flatBelowHighRise"][size]), f"Flat fee for a {size} building up to {f['highRiseFromM']} m"


def fee_detail(s: Dict[str, Any], kind: str, height_m: float, built_up: float, occupancy: str) -> Tuple[float, str]:
    f = s["fees"]
    if kind == "EVENT":
        return float(f["event"]), "Flat event fee (sample; the department publishes none)"
    base, how = statutory_fee(s, height_m, built_up, occupancy)
    if kind in ("FINAL", "RENEWAL"):
        share, cap = float(f["inspectionShare"]), float(f["inspectionCap"])
        amount = min(cap, round(base * share))
        word = "Occupancy inspection" if kind == "FINAL" else "Renewal inspection"
        return amount, f"{word}: {share:.0%} of the fire precaution fee ({how}), at most Rs {cap:,.0f}"
    return base, how


def fee_for(s: Dict[str, Any], kind: str, height_m: float, built_up: float, occupancy: str) -> float:
    return fee_detail(s, kind, height_m, built_up, occupancy)[0]


def checklist_for(s: Dict[str, Any], g: str) -> List[Dict[str, Any]]:
    level = GRADES.index(g)
    return [c for c in s["checklist"] if GRADES.index(c["from"]) <= level]


def add_event(a: FncApplication, by: str, action: str, remark: str) -> None:
    ev = loads(a.events_json, [])
    ev.append({"at": iso(utcnow()), "by": by, "action": action, "remark": remark})
    a.events_json = json.dumps(ev)
    a.updated_at = utcnow()


def describe(a: FncApplication, s: Dict[str, Any], ctx: Optional[Ctx] = None) -> Dict[str, Any]:
    occ = next((o for o in s["occupancies"] if o["code"] == a.occupancy), {"en": a.occupancy, "te": a.occupancy})
    checks = loads(a.checklist_json, {})
    items = [{"code": c["code"], "en": c["en"], "ok": checks.get(c["code"])} for c in checklist_for(s, a.risk_grade)]
    now = utcnow()
    out = {
        "id": a.id, "appNo": a.app_no, "kind": a.kind, "buildingName": a.building_name, "address": a.address, "wardNo": a.ward_no,
        "lat": a.lat, "lng": a.lng, "occupancy": a.occupancy, "occupancyEn": occ["en"], "occupancyTe": occ.get("te"),
        "heightM": a.height_m, "floors": a.floors, "builtUpSqm": a.built_up_sqm, "occupants": a.occupants,
        "hazardousStorage": a.hazardous_storage, "eventFrom": iso(a.event_from), "eventTo": iso(a.event_to),
        "applicantName": a.applicant_name, "applicantMobile": a.applicant_mobile, "channel": a.channel,
        "riskScore": a.risk_score, "riskGrade": a.risk_grade, "riskReasons": loads(a.risk_reasons_json, []),
        "fee": a.fee, "feePaidAt": iso(a.fee_paid_at), "feeRef": a.fee_ref, "status": a.status,
        "inspectionAt": iso(a.inspection_at), "inspectorName": a.inspector_name, "inspectedAt": iso(a.inspected_at),
        "inspectionRemark": a.inspection_remark, "checklist": items, "decisionRemark": a.decision_remark,
        "certificateNo": a.certificate_no, "verifyCode": a.verify_code, "issuedAt": iso(a.issued_at),
        "issuedByName": a.issued_by_name, "validUntil": iso(a.valid_until),
        "expiresInDays": (a.valid_until - now).days if a.valid_until else None,
        "events": loads(a.events_json, []), "createdAt": iso(a.created_at),
    }
    if ctx is not None:
        allok = bool(items) and all(i["ok"] for i in items)
        out["can"] = {
            "pay": a.status == "FEE_DUE",
            "schedule": ctx.staff and a.status in ("SCRUTINY", "INSPECTION") and not a.inspected_at,
            "inspect": ctx.staff and a.status == "INSPECTION",
            "issue": ctx.staff and a.status == "INSPECTION" and a.inspected_at is not None and allok,
            "reject": ctx.staff and a.status in ("SCRUTINY", "INSPECTION"),
        }
    return out


async def get_app(db: AsyncSession, ctx: Ctx, no: str) -> FncApplication:
    a = await db.scalar(select(FncApplication).where(FncApplication.tenant_id == ctx.tenant_id, FncApplication.app_no == no))
    if a is None or (not ctx.staff and a.applicant_username != ctx.username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such application.")
    return a


# ------------------------------------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------------------------------------

@router.get("/setup")
async def setup(ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    s = await settings_of(db, ctx.tenant_id)
    return {"occupancies": s["occupancies"], "checklist": s["checklist"], "fees": s["fees"], "riskBands": s["risk.bands"],
            "validityYears": s["validityYears"], "staff": ctx.staff}


class ApplyIn(CamelModel):
    kind: str
    building_name: str = Field(min_length=3, max_length=200)
    address: str = Field(min_length=5, max_length=300)
    ward_no: Optional[int] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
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


@router.post("/preview")
async def preview(body: ApplyIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """The grade, fee and checklist the application would get, before it is sent."""
    s = await settings_of(db, ctx.tenant_id)
    score, g, reasons = grade(s, body.occupancy, body.height_m, body.occupants, body.built_up_sqm, bool(body.hazardous_storage))
    return {"riskScore": score, "riskGrade": g, "riskReasons": reasons, "fee": fee_for(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy),
            "feeBasis": fee_detail(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy)[1],
            "checklist": checklist_for(s, g), "validityYears": s["validityYears"][g]}


@router.post("/applications")
async def apply(body: ApplyIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    if body.kind not in KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown kind of application.")
    if body.kind == "EVENT" and not (body.event_from and body.event_to and body.event_to > body.event_from):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give when the event starts and ends.")
    s = await settings_of(db, ctx.tenant_id)
    score, g, reasons = grade(s, body.occupancy, body.height_m, body.occupants, body.built_up_sqm, bool(body.hazardous_storage))
    n = await next_number(db, ctx.tenant_id, "application")
    now = utcnow()
    a = FncApplication(
        tenant_id=ctx.tenant_id, sub_tenant_id=ctx.sub_tenant_id, app_no=f"{ctx.tenant_id}-FNC-{n:07d}", kind=body.kind,
        building_name=body.building_name.strip(), address=body.address.strip(), ward_no=body.ward_no, lat=body.lat, lng=body.lng,
        occupancy=body.occupancy, height_m=body.height_m, floors=body.floors, built_up_sqm=body.built_up_sqm, occupants=body.occupants,
        hazardous_storage=(body.hazardous_storage or "").strip() or None, event_from=body.event_from, event_to=body.event_to,
        applicant_name=body.applicant_name.strip(), applicant_mobile=body.applicant_mobile,
        applicant_username=None if ctx.staff else ctx.username, channel="COUNTER" if ctx.staff else "PORTAL",
        risk_score=score, risk_grade=g, risk_reasons_json=json.dumps(reasons), fee=fee_for(s, body.kind, body.height_m, body.built_up_sqm, body.occupancy),
        status="FEE_DUE", checklist_json="{}", events_json="[]", created_at=now, updated_at=now)
    add_event(a, ctx.name, "RECEIVED", f"Graded {g.lower()} risk ({score} points); fee Rs {a.fee:,.0f}")
    db.add(a)
    await db.commit()
    return describe(a, s, ctx)


@router.post("/applications/{no}/pay")
async def pay(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    a = await get_app(db, ctx, no)
    if a.status != "FEE_DUE":
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to pay on this application.")
    a.fee_paid_at = utcnow()
    a.fee_ref = "SIM-PG-" + secrets.token_hex(4).upper()  # stand-in gateway: no money moves
    a.status = "SCRUTINY"
    add_event(a, ctx.name, "FEE_PAID", f"Fee of Rs {a.fee:,.0f} paid ({a.fee_ref})")
    await db.commit()
    return describe(a, await settings_of(db, ctx.tenant_id), ctx)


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
                        FncApplication.applicant_name.ilike(like), FncApplication.certificate_no.ilike(like)))
    if status_:
        q = q.where(FncApplication.status == status_)
    if grade_:
        q = q.where(FncApplication.risk_grade == grade_)
    if kind:
        q = q.where(FncApplication.kind == kind)
    if view == "expiring":
        s = await settings_of(db, ctx.tenant_id)
        q = q.where(FncApplication.status == "ISSUED", FncApplication.valid_until <= utcnow() + datetime.timedelta(days=s["reminderDays"]))
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(FncApplication.created_at.desc()).offset(skip).limit(limit))).scalars().all()
    s = await settings_of(db, ctx.tenant_id)
    return {"items": [describe(a, s) for a in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/applications/{no}")
async def get_application(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    return describe(await get_app(db, ctx, no), await settings_of(db, ctx.tenant_id), ctx)


class ActionIn(CamelModel):
    action: str  # SCHEDULE, INSPECT, ISSUE, REJECT
    inspection_at: Optional[datetime.datetime] = None
    checklist: Optional[Dict[str, bool]] = None
    remark: Optional[str] = Field(None, max_length=2000)


@router.post("/applications/{no}/actions")
async def act(no: str, body: ActionIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a = await get_app(db, ctx, no)
    s = await settings_of(db, ctx.tenant_id)
    can = describe(a, s, ctx)["can"]
    remark = (body.remark or "").strip()
    if body.action == "SCHEDULE":
        if not can["schedule"] or not body.inspection_at:
            raise HTTPException(status.HTTP_409_CONFLICT, "An inspection cannot be set now.")
        a.inspection_at = body.inspection_at.replace(tzinfo=None)
        a.inspector_username, a.inspector_name, a.status = ctx.username, ctx.name, "INSPECTION"
        add_event(a, ctx.name, "INSPECTION_SET", f"Joint inspection on {a.inspection_at:%d %b %Y, %I:%M %p}" + (f". {remark}" if remark else ""))
    elif body.action == "INSPECT":
        if not can["inspect"] or body.checklist is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "The inspection cannot be recorded now.")
        codes = {c["code"] for c in checklist_for(s, a.risk_grade)}
        a.checklist_json = json.dumps({k: bool(v) for k, v in body.checklist.items() if k in codes})
        missing = [c["en"] for c in checklist_for(s, a.risk_grade) if not body.checklist.get(c["code"])]
        a.inspected_at, a.inspection_remark = utcnow(), remark or None
        add_event(a, ctx.name, "INSPECTED", "All safety measures in place" if not missing else f"{len(missing)} not in place: " + "; ".join(missing))
    elif body.action == "ISSUE":
        if not can["issue"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Every safety measure must be in place before the NOC is issued.")
        n = await next_number(db, ctx.tenant_id, "certificate")
        now = utcnow()
        a.certificate_no = f"{ctx.tenant_id}/FNOC/{now:%Y}/{n:05d}"
        a.verify_code = secrets.token_hex(5).upper()
        a.issued_at, a.issued_by_name, a.status, a.decision_remark = now, ctx.name, "ISSUED", remark or None
        a.valid_until = a.event_to if a.kind == "EVENT" and a.event_to else now + datetime.timedelta(days=365 * s["validityYears"][a.risk_grade])
        add_event(a, ctx.name, "ISSUED", f"Fire NOC {a.certificate_no} issued, valid until {a.valid_until:%d %b %Y}")
    elif body.action == "REJECT":
        if not can["reject"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for rejecting.")
        a.status, a.decision_remark = "REJECTED", remark
        add_event(a, ctx.name, "REJECTED", remark)
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown action.")
    await db.commit()
    return describe(a, s, ctx)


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
    occ = {o["code"]: o for o in s["occupancies"]}
    by_occ = Counter(a.occupancy for a in rows)
    return {
        "figures": {
            "total": len(rows), "pending": sum(by_status[k] for k in ("FEE_DUE", "SCRUTINY", "INSPECTION")),
            "inspections": by_status["INSPECTION"], "live": len(live), "expiring": len(expiring), "rejected": by_status["REJECTED"],
            "feesCollected": sum(a.fee for a in rows if a.fee_paid_at), "avgDaysToIssue": round(sum(days) / len(days), 1) if days else None,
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
        "hydrants": s["hydrants"],
    }


@router.get("/verify/{code}")
async def verify(code: str, db: AsyncSession = Depends(get_read_db)):
    """What the QR on a certificate opens: anyone can check a Fire NOC is genuine and still valid. No sign-in."""
    a = await db.scalar(select(FncApplication).where(FncApplication.verify_code == code.strip().upper()))
    if a is None or not a.certificate_no:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Fire NOC has this code.")
    return {"certificateNo": a.certificate_no, "buildingName": a.building_name, "address": a.address, "riskGrade": a.risk_grade,
            "issuedAt": iso(a.issued_at), "validUntil": iso(a.valid_until), "valid": bool(a.valid_until and a.valid_until >= utcnow())}
