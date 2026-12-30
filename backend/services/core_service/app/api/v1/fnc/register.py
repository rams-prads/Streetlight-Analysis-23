"""
The register of buildings: one record for each building that needs a Fire NOC, with what covers it today and how risky it is now (SRS FNC-FR-005, 008, 016).

A building comes here from its application, or is put here by an officer who finds one without a NOC. Its rating starts from what it is (height, use, people)
and gains points for what is found there: measures missing, a NOC that has ended, fires. The points go again once things are put right.
"""
import datetime
import json
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.trl.siting import _around
from app.core import geo
from app.core.module_kit import bad_request, conflict, local_day, page, paginate, today, utcnow
from app.core.ptx_calc import add_months
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncAudit, FncBuilding, FncCase, FncFinding, FncFire, FncHistory, FncMessage, FncVisit
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .more import finding_json, more_of, visit_json
from .rules import GRADES, LASTING, Ctx, applicability, checklist_for, fnc_ctx, grade, iso, loads, need_staff, next_number, settings_of

router = APIRouter()
ROAD_WITHIN_M = 60
FT = 0.3048


def note(db: AsyncSession, tenant_id: str, building_no: Optional[str], kind: str, text: str, by: str) -> None:
    """One line in a building's history."""
    if building_no:
        db.add(FncHistory(tenant_id=tenant_id, building_no=building_no, kind=kind, text=text[:600], by=by, at=utcnow()))


async def tell_owner(db: AsyncSession, b: Any, template: str, en: str, te: str, once: Optional[str] = None) -> bool:
    """An SMS through the stand-in sender. `b`: a building or an application. False when the same message has gone already."""
    if once and await db.scalar(select(FncMessage.id).where(FncMessage.tenant_id == b.tenant_id, FncMessage.once == once)):
        return False
    mobile, ref = (b.owner_mobile, b.building_no) if isinstance(b, FncBuilding) else (b.applicant_mobile, b.app_no)
    db.add(FncMessage(tenant_id=b.tenant_id, mobile=mobile, template=template, text_en=en, text_te=te, ref_no=ref, once=once, status="LOGGED_STAND_IN" if mobile else "NO_RECIPIENT", at=utcnow()))
    return True


def noc_state(s: Dict[str, Any], b: FncBuilding, a: Optional[FncApplication]) -> str:
    """What covers a building today: VALID, ENDED, WITHDRAWN, ASKED (an application is being decided), NONE, or NOT_NEEDED."""
    if a is not None and a.status == "ISSUED":
        return "VALID" if a.valid_until and a.valid_until >= utcnow() else "ENDED"
    if a is not None and a.status == "WITHDRAWN":
        return "WITHDRAWN"
    if a is not None and a.status != "REJECTED":
        return "ASKED"
    return "NONE" if applicability(s, b.occupancy, b.height_m)[0] else "NOT_NEEDED"


async def noc_of(db: AsyncSession, b: FncBuilding) -> Optional[FncApplication]:
    return await db.scalar(select(FncApplication).where(FncApplication.tenant_id == b.tenant_id, FncApplication.app_no == b.app_no)) if b.app_no else None


# ------------------------------------------------------------------------------------------------
# The rating, and what follows from it
# ------------------------------------------------------------------------------------------------

def audit_months(s: Dict[str, Any], b: FncBuilding) -> Optional[int]:
    """How often this building needs a third-party audit; nothing when it needs none (SRS FNC-FR-009)."""
    r = s["audits"]
    if b.grade not in r["grades"] and b.occupancy not in r["occupancies"]:
        return None
    return min([int(r["everyMonths"])] + [int(x["months"]) for x in r["shorter"] if x.get("grade") == b.grade or x.get("occupancy") == b.occupancy or ("occupantsFrom" in x and b.occupants >= x["occupantsFrom"])])


async def rate(db: AsyncSession, s: Dict[str, Any], b: FncBuilding, by: str = "Fire NOC") -> None:
    """Works the rating out again from what is on record, and moves the next visit and audit with it. Does not commit."""
    await db.flush()
    r, day, F, X = s["risk.found"], today(), FncFinding, FncFire
    dues = (await db.execute(select(F.due_on).where(F.tenant_id == b.tenant_id, F.building_no == b.building_no, F.state != "CLOSED"))).scalars().all()
    since = datetime.datetime.combine(add_months(day, -int(r["fireMonths"])), datetime.time.min)
    fires = (await db.execute(select(X.at).where(X.tenant_id == b.tenant_id, X.building_no == b.building_no, X.at >= since).order_by(X.at.desc()))).scalars().all()
    base, _, reasons = grade(s, b.occupancy, b.height_m, b.occupants, b.built_up_sqm, bool(b.hazardous))
    late = sum(d < day for d in dues)
    more: List[Tuple[str, int]] = []
    if dues:
        more.append((f"{len(dues)} safety measure{'' if len(dues) == 1 else 's'} missing" + (f", {late} past the time given" if late else ""), min(int(r["most"]), len(dues) * int(r["open"]) + late * int(r["late"]))))
    if fires:
        more.append((f"{len(fires)} fire{'' if len(fires) == 1 else 's'} in the last {r['fireMonths']} months", len(fires) * int(r["fire"])))
    state = noc_state(s, b, await noc_of(db, b))
    without = {"NONE": "No Fire NOC", "ENDED": "The Fire NOC has ended", "WITHDRAWN": "The Fire NOC was withdrawn"}
    if state in without:
        more.append((without[state], int(r["noNoc"])))
    b.base_score, b.score = base, base + sum(p for _, p in more)
    new = GRADES[sum(1 for x in s["risk.bands"] if b.score >= x)]
    b.reasons_json = json.dumps(reasons + [{"text": t, "points": p, "found": True} for t, p in more], ensure_ascii=False)
    if b.grade != new:
        note(db, b.tenant_id, b.building_no, "RATING", f"Risk rating changed from {b.grade.lower()} to {new.lower()} ({b.score} points)", by)
    b.grade = new
    if b.state == "GONE":
        b.visit_due = b.audit_due = None
        return
    b.visit_due = add_months(b.visited_on or local_day(b.added_at), int(s["visits"]["everyMonths"][new]))
    months, repeat = audit_months(s, b), len(fires) >= int(s["fires"]["repeat"])
    if repeat and (b.audited_on is None or b.audited_on < fires[0].date()):
        b.audit_due = min(b.audit_due or day, day)  # it has burnt again: an audit now, not at the next turn (SRS FNC-FR-016)
    elif months is None:
        b.audit_due = None
    else:
        b.audit_due = add_months(b.audited_on or local_day(b.added_at), months)


async def find_road(db: AsyncSession, b: FncBuilding) -> None:
    """The road a fire engine would come by: the nearest on the City Map, a surveyed one before one that is only about right (SRS FNC-FR-015)."""
    if b.lat is None or b.lng is None:
        return
    near = [(r, geo.line_distance_m(r.geometry, b.lng, b.lat)) for r in await _around(db, b.tenant_id, "ROAD", b.lng, b.lat, ROAD_WITHIN_M)]
    near = sorted((x for x in near if x[1] <= ROAD_WITHIN_M and x[0].width_ft), key=lambda x: (x[0].is_approximate, x[1]))
    if near:
        r = near[0][0]
        b.road_name, b.road_width_m, b.road_approx = r.name, round(r.width_ft * FT, 1), bool(r.is_approximate)


# ------------------------------------------------------------------------------------------------
# From an application to the register
# ------------------------------------------------------------------------------------------------

SAME_PLACE_M = 200  # how far two marks on the map can be and still mean one building


async def _same(db: AsyncSession, a: FncApplication, licence_no: Optional[str], part: Optional[str], renews: Optional[str]) -> Optional[FncBuilding]:
    B = FncBuilding
    q = select(B).where(B.tenant_id == a.tenant_id)
    b = await db.scalar(q.where(B.app_no.in_([x for x in (a.app_no, renews) if x])).limit(1))
    if b is None and licence_no:
        b = await db.scalar(q.where(B.licence_no == licence_no).limit(1))
    if b is None and a.property_upin:  # a whole building and an establishment inside it are two records
        b = await db.scalar(q.where(B.upin == a.property_upin, func.lower(B.name) == a.building_name.lower() if part else B.part.is_(None)).limit(1))
    if b is None:
        for x in (await db.execute(q.where(func.lower(B.name) == a.building_name.lower(), func.lower(B.address) == a.address.lower()).order_by(B.building_no))).scalars().all():
            if a.property_upin and x.upin and a.property_upin != x.upin:
                continue  # the same words, on another property
            if None not in (a.lat, a.lng, x.lat, x.lng) and geo.distance_m((a.lng, a.lat), (x.lng, x.lat)) > SAME_PLACE_M:
                continue  # or somewhere else in the city
            return x
    return b


async def keep_building(db: AsyncSession, s: Dict[str, Any], a: FncApplication, by: str = "Fire NOC") -> Optional[FncBuilding]:
    """Puts the building of an application on the register, or brings its record up to date. Does not commit."""
    if a.kind not in LASTING or a.status == "FEE_DUE":
        return None
    x = (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no]
    e = x.establishment
    b = await _same(db, a, e.licence_no if e else None, e.part if e else None, x.renewal.from_app_no if x.renewal else None)
    if b is None:
        if a.status == "REJECTED":
            return None
        b = FncBuilding(tenant_id=a.tenant_id, building_no=f"{a.tenant_id}-FB-{await next_number(db, a.tenant_id, 'building'):05d}", grade=a.risk_grade, added_by=by, added_at=a.issued_at or a.created_at, name=a.building_name, address=a.address,
                        occupancy=a.occupancy, state="OK")
        db.add(b)
        note(db, a.tenant_id, b.building_no, "RECORD", f"On the register from {a.app_no}", by)
    now = await noc_of(db, b)
    # a renewal still being decided does not replace the NOC that is there, and an older NOC never comes back
    newer = now is None or now.app_no == a.app_no or (a.issued_at is not None and (now.issued_at is None or a.issued_at > now.issued_at)) or (now.issued_at is None and a.created_at > now.created_at)
    if newer and a.status != "REJECTED":
        b.app_no = a.app_no
        b.name, b.address, b.ward_no = a.building_name, a.address, a.ward_no
        if a.lat is not None and a.lng is not None:
            b.lat, b.lng = a.lat, a.lng
        b.upin, b.occupancy, b.height_m, b.floors, b.built_up_sqm, b.occupants, b.hazardous = a.property_upin or b.upin, a.occupancy, a.height_m, a.floors, a.built_up_sqm, a.occupants, a.hazardous_storage
        b.owner_name, b.owner_mobile, b.owner_username = a.applicant_name, a.applicant_mobile or b.owner_mobile, a.applicant_username or b.owner_username
        if e is not None:
            b.part, b.beds, b.licence_no = e.part, e.beds, e.licence_no or b.licence_no
        if a.inspected_at is not None and (b.visited_on is None or local_day(a.inspected_at) > b.visited_on):
            b.visited_on = local_day(a.inspected_at)
        if b.road_width_m is None:
            await find_road(db, b)
    await rate(db, s, b, by)
    return b


async def take_in(db: AsyncSession, s: Dict[str, Any], tenant_id: str) -> int:
    """Applications from before the register, whose building is not on it yet."""
    from .findings import from_application
    A, B = FncApplication, FncBuilding
    known = exists().where(and_(B.tenant_id == A.tenant_id, or_(B.app_no == A.app_no, and_(func.lower(B.name) == func.lower(A.building_name), func.lower(B.address) == func.lower(A.address)))))
    rows = (await db.execute(select(A).where(A.tenant_id == tenant_id, A.kind.in_(LASTING), A.status.in_(("ISSUED", "INSPECTION")), ~known).order_by(A.created_at))).scalars().all()
    for a in rows:
        b = await keep_building(db, s, a)
        if b is not None and a.status == "INSPECTION" and a.deficiency_due_at is not None:
            await from_application(db, s, a, b, "Fire NOC")
            await rate(db, s, b)
    return len(rows)


# ------------------------------------------------------------------------------------------------
# Pages
# ------------------------------------------------------------------------------------------------

async def get_building(db: AsyncSession, ctx: Ctx, no: str, lock: bool = False) -> FncBuilding:
    stmt = select(FncBuilding).where(FncBuilding.tenant_id == ctx.tenant_id, FncBuilding.building_no == no)
    b = await db.scalar(stmt.with_for_update() if lock else stmt)
    if b is None or (not ctx.staff and b.owner_username != ctx.username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such building on the register.")
    return b


def building_json(s: Dict[str, Any], b: FncBuilding, a: Optional[FncApplication], open_: Counter, case: Optional[FncCase] = None) -> Dict[str, Any]:
    occ = next((o for o in s["occupancies"] if o["code"] == b.occupancy), {"en": b.occupancy, "te": b.occupancy})
    day = today()
    return {"buildingNo": b.building_no, "name": b.name, "part": b.part, "address": b.address, "wardNo": b.ward_no, "latitude": b.lat, "longitude": b.lng, "upin": b.upin, "licenceNo": b.licence_no, "occupancy": b.occupancy, "occupancyEn": occ["en"],
            "occupancyTe": occ.get("te"), "heightM": b.height_m, "floors": b.floors, "builtUpSqm": b.built_up_sqm, "occupants": b.occupants, "beds": b.beds, "hazardous": b.hazardous, "ownerName": b.owner_name, "ownerMobile": b.owner_mobile,
            "score": b.score, "baseScore": b.base_score, "grade": b.grade, "reasons": loads(b.reasons_json, []), "state": b.state, "noc": noc_state(s, b, a), "appNo": b.app_no, "certificateNo": a.certificate_no if a else None,
            "validUntil": iso(a.valid_until) if a else None, "expiresInDays": (a.valid_until - utcnow()).days if a and a.valid_until else None, "openFindings": open_["OPEN"] + open_["FIXED"], "fixedFindings": open_["FIXED"], "lateFindings": open_["LATE"],
            "visitedOn": b.visited_on, "visitDue": b.visit_due, "visitLate": bool(b.visit_due and b.visit_due < day), "auditedOn": b.audited_on, "auditDue": b.audit_due, "auditLate": bool(b.audit_due and b.audit_due <= day),
            "roadName": b.road_name, "roadWidthM": b.road_width_m, "roadApprox": b.road_approx, "caseNo": case.case_no if case else None}


async def open_counts(db: AsyncSession, tenant_id: str, numbers: Iterable[str]) -> Dict[str, Counter]:
    F, out, day, numbers = FncFinding, defaultdict(Counter), today(), list(numbers)
    for no, state, due in (await db.execute(select(F.building_no, F.state, F.due_on).where(F.tenant_id == tenant_id, F.building_no.in_(numbers), F.state != "CLOSED"))).all() if numbers else []:
        out[no][state] += 1
        out[no]["LATE"] += state == "OPEN" and due < day
    return out


async def buildings_json(db: AsyncSession, s: Dict[str, Any], tenant_id: str, rows: List[FncBuilding]) -> List[Dict[str, Any]]:
    if not rows:
        return []
    A, C, numbers = FncApplication, FncCase, [b.building_no for b in rows]
    apps = {a.app_no: a for a in (await db.execute(select(A).where(A.tenant_id == tenant_id, A.app_no.in_([b.app_no for b in rows if b.app_no])))).scalars().all()}
    cases = {c.building_no: c for c in (await db.execute(select(C).where(C.tenant_id == tenant_id, C.state != "CLOSED", C.building_no.in_(numbers)))).scalars().all()}
    counts = await open_counts(db, tenant_id, numbers)
    return [building_json(s, b, apps.get(b.app_no), counts[b.building_no], cases.get(b.building_no)) for b in rows]


@router.get("/buildings")
async def list_buildings(search: Optional[str] = Query(None), grade_: Optional[str] = Query(None, alias="grade"), occupancy: Optional[str] = Query(None), view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                         ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """The register, the riskiest first. `view`: NO_NOC, MISSING, AUDIT or UNSAFE."""
    need_staff(ctx)
    s, B, A, F = await settings_of(db, ctx.tenant_id), FncBuilding, FncApplication, FncFinding
    base = select(B).where(B.tenant_id == ctx.tenant_id, B.state != "GONE")
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (B.building_no, B.name, B.address, B.upin, B.licence_no, B.app_no, B.owner_name)]))
    if grade_ in GRADES:
        base = base.where(B.grade == grade_)
    if occupancy:
        base = base.where(B.occupancy == occupancy)
    covered = exists().where(and_(A.tenant_id == B.tenant_id, A.app_no == B.app_no, A.status == "ISSUED", A.valid_until >= utcnow()))
    views = {"NO_NOC": ~covered, "MISSING": exists().where(and_(F.tenant_id == B.tenant_id, F.building_no == B.building_no, F.state != "CLOSED")), "AUDIT": B.audit_due <= today(), "UNSAFE": B.state.in_(("UNSAFE", "SEALED"))}
    counts = {"ALL": (await paginate(db, base, 0, 1))[1], **{k: (await paginate(db, base.where(v), 0, 1))[1] for k, v in views.items()}}
    rows, total = await paginate(db, (base.where(views[view]) if view in views else base).order_by(B.score.desc(), B.name), skip, limit)
    return {**page(await buildings_json(db, s, ctx.tenant_id, [b for b, in rows]), total, skip, limit), "counts": counts}


async def whole(db: AsyncSession, s: Dict[str, Any], ctx: Ctx, b: FncBuilding) -> Dict[str, Any]:
    """One building with all that is known about it. An owner sees visits and audits once they are accepted."""
    from .audits import audit_json
    from .enforce import case_json, notices_of
    from .fires import fire_json
    t, no, mine = ctx.tenant_id, b.building_no, not ctx.staff
    out = (await buildings_json(db, s, t, [b]))[0]

    async def rows(model, order, *more):
        return (await db.execute(select(model).where(model.tenant_id == t, model.building_no == no, *more).order_by(order))).scalars().all()
    names = {c["code"]: c["en"] for c in s["checklist"] + s["checklist.more"]}
    cases = await rows(FncCase, FncCase.opened_at.desc())
    notices = await notices_of(db, t, [c.case_no for c in cases])
    out["findings"] = [finding_json(f) for f in await rows(FncFinding, FncFinding.found_on.desc())]
    out["visits"] = [visit_json(v, names) for v in await rows(FncVisit, FncVisit.due_on.desc(), *([FncVisit.state == "ACCEPTED"] if mine else []))]
    out["audits"] = [audit_json(x) for x in await rows(FncAudit, FncAudit.asked_at.desc(), *([FncAudit.state == "ACCEPTED"] if mine else []))]
    out["cases"] = [case_json(s, ctx, c, b, notices[c.case_no], out["openFindings"]) for c in cases]
    out["fires"] = [fire_json(s, f) for f in await rows(FncFire, FncFire.at.desc())]
    out["history"] = [{"kind": h.kind, "text": h.text, "by": h.by, "at": iso(h.at)} for h in await rows(FncHistory, FncHistory.at.desc())]
    a, x = await noc_of(db, b), (await more_of(db, t, [b.app_no]))[b.app_no] if b.app_no else None
    near_end = a is not None and a.status == "ISSUED" and a.valid_until is not None and (a.valid_until - utcnow()).days <= int(s["reminderDays"])
    out["renewedBy"] = x.renewed_by if x else None
    there = ctx.staff and b.state != "GONE"
    out["can"] = {"renew": bool(near_end and x.renewed_by is None), "visit": there, "audit": there, "case": there and not any(c.state != "CLOSED" for c in cases), "gone": there and b.state == "OK" and out["noc"] != "VALID"}
    return out


@router.get("/buildings/{no}")
async def one_building(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    return await whole(db, await settings_of(db, ctx.tenant_id), ctx, await get_building(db, ctx, no))


@router.get("/mine")
async def my_buildings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """An owner's own buildings, with what each asks of them."""
    s, B = await settings_of(db, ctx.tenant_id), FncBuilding
    q = select(B).where(B.tenant_id == ctx.tenant_id, B.owner_username == ctx.username, B.state != "GONE")
    if search and search.strip():
        q = q.where(or_(B.name.ilike(f"%{search.strip()}%"), B.address.ilike(f"%{search.strip()}%")))
    rows, total = await paginate(db, q.order_by(B.score.desc(), B.name), skip, limit)
    return page([await whole(db, s, ctx, b) for b, in rows], total, skip, limit)


class BuildingIn(CamelModel):
    name: str = Field(min_length=3, max_length=200)
    address: str = Field(min_length=5, max_length=300)
    ward_no: Optional[int] = Field(None, ge=1, le=999)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    upin: Optional[str] = Field(None, max_length=40)
    licence_no: Optional[str] = Field(None, max_length=30)
    occupancy: str
    height_m: float = Field(ge=0, le=300)
    floors: int = Field(ge=1, le=120)
    built_up_sqm: float = Field(gt=0, le=1_000_000)
    occupants: int = Field(ge=0, le=200_000)
    hazardous: Optional[str] = Field(None, max_length=200)
    owner_name: Optional[str] = Field(None, max_length=150)
    owner_mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")


@router.post("/buildings", status_code=201)
async def add_building(p: BuildingIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """A building the fire cell came across that has no NOC, so it can be visited and acted on."""
    need_staff(ctx)
    s, B, name, address = await settings_of(db, ctx.tenant_id), FncBuilding, p.name.strip(), p.address.strip()
    upin, licence = (p.upin or "").strip().upper() or None, (p.licence_no or "").strip().upper() or None
    named = func.lower(B.name) == name.lower()
    same = [and_(named, func.lower(B.address) == address.lower())] + ([B.licence_no == licence] if licence else []) + ([and_(B.upin == upin, named)] if upin else [])
    there = await db.scalar(select(B).where(B.tenant_id == ctx.tenant_id, B.state != "GONE", or_(*same)).limit(1))
    if there is not None:
        raise conflict(f"This building is on the register already: {there.building_no}, {there.name}.")
    _, g, _ = grade(s, p.occupancy, p.height_m, p.occupants, p.built_up_sqm, bool(p.hazardous))
    b = B(tenant_id=ctx.tenant_id, building_no=f"{ctx.tenant_id}-FB-{await next_number(db, ctx.tenant_id, 'building'):05d}", name=name, address=address, ward_no=p.ward_no, lat=p.lat, lng=p.lng, upin=upin, licence_no=licence, occupancy=p.occupancy,
          height_m=p.height_m, floors=p.floors, built_up_sqm=p.built_up_sqm, occupants=p.occupants, hazardous=(p.hazardous or "").strip() or None, owner_name=(p.owner_name or "").strip() or None, owner_mobile=p.owner_mobile, grade=g, state="OK",
          added_by=ctx.username, added_at=utcnow())
    db.add(b)
    note(db, ctx.tenant_id, b.building_no, "RECORD", "Put on the register by hand", ctx.name)
    await find_road(db, b)
    await rate(db, s, b, ctx.name)
    await db.commit()
    return await whole(db, s, ctx, b)


class WhyIn(CamelModel):
    why: str = Field(min_length=5, max_length=300)


@router.post("/buildings/{no}/gone")
async def building_gone(no: str, p: WhyIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Pulled down, or put here twice. Its record stays, but nothing more is due on it."""
    need_staff(ctx)
    b = await get_building(db, ctx, no, lock=True)
    if b.state != "OK":
        raise conflict("Close the case on this building first." if b.state != "GONE" else "This building is off the register already.")
    if noc_state(await settings_of(db, ctx.tenant_id), b, await noc_of(db, b)) == "VALID":
        raise bad_request("This building has a Fire NOC in force, so it stays on the register.")
    b.state, b.visit_due, b.audit_due = "GONE", None, None
    for v in (await db.execute(select(FncVisit).where(FncVisit.tenant_id == ctx.tenant_id, FncVisit.building_no == no, FncVisit.state == "DUE"))).scalars().all():
        v.state = "CANCELLED"
    note(db, ctx.tenant_id, no, "RECORD", f"Taken off the register: {p.why.strip()}", ctx.name)
    await db.commit()
    return {"message": f"{b.name} is off the register."}


def look_at(s: Dict[str, Any], b: FncBuilding) -> List[Dict[str, Any]]:
    """What an officer checks at this building."""
    return checklist_for(s, b.grade, b.height_m, b.occupancy)
