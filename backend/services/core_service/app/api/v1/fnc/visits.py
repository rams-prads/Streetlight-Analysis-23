"""
Visits by the fire cell (SRS FNC-FR-005, 007): for an application, at the turn the risk asks for, to look again at what was missing, and after a fire. Each one
is recorded at the place with photos, every measure marked and figures taken where the rule needs one. The report of a visit outside an application is
accepted by someone else before it counts.
"""
import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, counted, day_text, forbidden, local_day, not_found, page, paginate, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncFinding, FncFire, FncVisit
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .findings import settle, tell_missing, undecided
from .more import finding_json, visit_json
from .register import get_building, look_at, note, rate, tell_owner
from .rules import Ctx, fnc_ctx, need_staff, next_number, settings_of

router = APIRouter()
PURPOSES = {"APPLICATION": "For the application", "PERIODIC": "Regular visit", "RECHECK": "Looking again", "AFTER_FIRE": "After a fire"}


class SpotIn(CamelModel):
    """Where the phone says it is, and how sure it is of that."""
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(0, ge=0, le=100_000)


class FoundIn(CamelModel):
    ok: Optional[bool] = None
    note: Optional[str] = Field(None, max_length=1000)
    reading: Optional[float] = Field(None, ge=0, le=100_000)
    photo: Optional[str] = Field(None, max_length=60)


def apart(m: float) -> str:
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{m:.0f} m"


def at_place(s: Dict[str, Any], lat: Optional[float], lng: Optional[float], spot: Optional[SpotIn], photos: List[str], remark: str) -> Tuple[Optional[float], bool]:
    """(metres from the building, too far). A place not on the map cannot be measured against, so nothing is refused for it."""
    if lat is None or lng is None:
        return None, False
    if spot is None:
        raise bad_request("Your position is missing. Turn on location at the building and try again.")
    if not photos:
        raise bad_request("Take at least one photo at the building.")
    rule, away = s["visits"], round(geo.distance_m((spot.lng, spot.lat), (lng, lat)), 1)
    far = away > float(rule["radiusM"]) + min(spot.accuracy_m, float(rule["gpsSlackM"]))
    if far and not remark:
        raise bad_request(f"You are {apart(away)} from the building. Go closer, or write why the visit is recorded from here.")
    return away, far


def read_found(items: List[Dict[str, Any]], given: Dict[str, FoundIn]) -> Dict[str, Dict[str, Any]]:
    """Every measure answered, and a figure deciding where the rule sets one."""
    out: Dict[str, Dict[str, Any]] = {}
    for c in items:
        g, m = given.get(c["code"]), c.get("measure")
        if g is None or g.ok is None:
            raise bad_request(f"Mark whether this is in place: {c['en']}.")
        ok, note_ = g.ok, (g.note or "").strip() or None
        if m:
            if g.reading is None and ok:
                raise bad_request(f"Give the figure you measured: {m['en'].lower()}, in {m['unit']}.")
            if g.reading is not None and ("least" in m and g.reading < m["least"] or "most" in m and g.reading > m["most"]):
                ok = False
                note_ = note_ or f"{m['en']} {g.reading:g} {m['unit']}, and " + (f"at least {m['least']:g}" if "least" in m else f"at most {m['most']:g}") + " is needed"
        out[c["code"]] = {"en": c["en"], "ok": ok, "note": note_, "reading": g.reading if m else None, "unit": m["unit"] if m else None, "photo": g.photo}
    return out


async def new_visit(db: AsyncSession, tenant_id: str, purpose: str, due: datetime.date, *, building_no: Optional[str] = None, app_no: Optional[str] = None, fire_no: Optional[str] = None, why: Optional[str] = None,
                    set_for: Optional[datetime.datetime] = None) -> FncVisit:
    v = FncVisit(tenant_id=tenant_id, visit_no=f"{tenant_id}-FV-{await next_number(db, tenant_id, 'visit'):06d}", building_no=building_no, app_no=app_no, fire_no=fire_no, purpose=purpose, state="DUE", why=why, due_on=due, set_for=set_for,
                 found_json="{}", photos_json="[]", far=False)
    db.add(v)
    await db.flush()
    return v


async def waiting(db: AsyncSession, tenant_id: str, purpose: str, building_no: Optional[str] = None, app_no: Optional[str] = None) -> Optional[FncVisit]:
    """The visit of this kind that has still to be made."""
    V = FncVisit
    return await db.scalar(select(V).where(V.tenant_id == tenant_id, V.purpose == purpose, V.state.in_(("DUE", "RETURNED")), V.app_no == app_no if app_no else V.building_no == building_no).limit(1))


async def plan_visit(db: AsyncSession, b: FncBuilding, purpose: str, due: datetime.date, why: str, fire_no: Optional[str] = None) -> FncVisit:
    """Puts a visit on the list, or brings forward the one that is there. Does not commit."""
    v = await waiting(db, b.tenant_id, purpose, building_no=b.building_no) if fire_no is None else None
    if v is not None:
        v.due_on = min(v.due_on, due)
        return v
    return await new_visit(db, b.tenant_id, purpose, due, building_no=b.building_no, fire_no=fire_no, why=why)


async def of_application(db: AsyncSession, ctx: Ctx, a: FncApplication, building_no: Optional[str], away: Optional[float], far: bool, spot: Optional[SpotIn], photos: List[str], found: Dict[str, Dict[str, Any]], remark: str) -> FncVisit:
    """The inspection of an application, on the visit that was set for it."""
    day = (a.inspection_at or utcnow()).date()
    v = await waiting(db, a.tenant_id, "APPLICATION", app_no=a.app_no) or await new_visit(db, a.tenant_id, "APPLICATION", day, app_no=a.app_no, set_for=a.inspection_at)
    v.building_no = building_no
    await _write(db, ctx, v, away, far, spot, photos, found, remark, [a.app_no, building_no])
    return v


async def _write(db: AsyncSession, ctx: Ctx, v: FncVisit, away: Optional[float], far: bool, spot: Optional[SpotIn], photos: List[str], found: Dict[str, Dict[str, Any]], remark: str, subjects: List[Optional[str]]) -> None:
    await need_files(db, ctx.tenant_id, subjects, photos + [f.get("photo") for f in found.values()])
    v.state, v.username, v.person, v.at, v.away_m, v.far, v.remark = "REPORTED", ctx.username, ctx.name, utcnow(), away, far, remark or None
    v.lat, v.lng = (spot.lat, spot.lng) if spot else (None, None)
    v.found_json, v.photos_json = json.dumps(found, ensure_ascii=False), json.dumps(photos)


async def _get(db: AsyncSession, ctx: Ctx, no: str, lock: bool = False) -> FncVisit:
    need_staff(ctx)
    stmt = select(FncVisit).where(FncVisit.tenant_id == ctx.tenant_id, FncVisit.visit_no == no)
    v = await db.scalar(stmt.with_for_update() if lock else stmt)
    if v is None:
        raise not_found("No such visit.")
    return v


async def to_look_at(db: AsyncSession, s: Dict[str, Any], v: FncVisit, b: FncBuilding) -> List[Dict[str, Any]]:
    """What this visit has to answer: a second look only what was missing, any other the building's whole list and whatever else is open."""
    F = FncFinding
    open_ = (await db.execute(select(F).where(F.tenant_id == v.tenant_id, F.building_no == b.building_no, F.state != "CLOSED", ~undecided()).order_by(F.due_on))).scalars().all()
    rules = {c["code"]: c for c in s["checklist"] + s["checklist.more"]}
    items = [] if v.purpose == "RECHECK" else look_at(s, b)
    items += [{"code": f.code, "en": f.en, **({"measure": rules[f.code]["measure"]} if rules.get(f.code, {}).get("measure") else {})} for f in open_ if f.code not in {c["code"] for c in items}]
    was = {f.code: finding_json(f) for f in open_}
    return [{"code": c["code"], "en": c["en"], "measure": c.get("measure"), "was": was.get(c["code"])} for c in items]


async def told(db: AsyncSession, s: Dict[str, Any], ctx: Ctx, v: FncVisit) -> Dict[str, Any]:
    b = await db.scalar(select(FncBuilding).where(FncBuilding.tenant_id == v.tenant_id, FncBuilding.building_no == v.building_no)) if v.building_no else None
    a = await db.scalar(select(FncApplication).where(FncApplication.tenant_id == v.tenant_id, FncApplication.app_no == v.app_no)) if v.app_no else None
    out = _row(ctx, v, b, a)
    if b is not None and v.purpose != "APPLICATION" and v.state in ("DUE", "RETURNED"):
        out["items"] = await to_look_at(db, s, v, b)
    return out


def _row(ctx: Ctx, v: FncVisit, b: Optional[FncBuilding], a: Optional[FncApplication]) -> Dict[str, Any]:
    day = today()
    place = {"name": b.name, "part": b.part, "address": b.address, "wardNo": b.ward_no, "grade": b.grade, "latitude": b.lat, "longitude": b.lng, "ownerName": b.owner_name, "ownerMobile": b.owner_mobile, "buildingState": b.state} if b else {
        "name": a.building_name, "part": None, "address": a.address, "wardNo": a.ward_no, "grade": a.risk_grade, "latitude": a.lat, "longitude": a.lng, "ownerName": a.applicant_name, "ownerMobile": a.applicant_mobile, "buildingState": None} if a else {}
    other = v.purpose != "APPLICATION"
    return {**visit_json(v), **place, "purposeEn": PURPOSES[v.purpose], "late": v.state in ("DUE", "RETURNED") and v.due_on < day, "daysLeft": (v.due_on - day).days,
            "can": {"report": other and v.state in ("DUE", "RETURNED"), "decide": other and v.state == "REPORTED" and v.username != ctx.username, "cancel": other and v.state == "DUE" and v.purpose != "AFTER_FIRE"},
            "needsAnother": other and v.state == "REPORTED" and v.username == ctx.username}


@router.get("/visits")
async def list_visits(search: Optional[str] = Query(None), view: Optional[str] = Query(None), purpose: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx),
                      db: AsyncSession = Depends(get_read_db)):
    """Visits to make, soonest first, with their places for the map. `view`: TODO (the default), LATE, LOOK (reports to accept) or DONE."""
    need_staff(ctx)
    V, B, A, day = FncVisit, FncBuilding, FncApplication, today()
    base = select(V, B, A).outerjoin(B, and_(B.tenant_id == V.tenant_id, B.building_no == V.building_no)).outerjoin(A, and_(A.tenant_id == V.tenant_id, A.app_no == V.app_no)).where(V.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (V.visit_no, V.building_no, V.app_no, B.name, B.address, A.building_name, A.address)]))
    if purpose in PURPOSES:
        base = base.where(V.purpose == purpose)
    todo = V.state.in_(("DUE", "RETURNED"))
    views = {"TODO": [todo], "LATE": [todo, V.due_on < day], "LOOK": [V.state == "REPORTED", V.purpose != "APPLICATION"], "DONE": [or_(V.state == "ACCEPTED", and_(V.state == "REPORTED", V.purpose == "APPLICATION"))]}
    counts = {k: (await paginate(db, base.where(*v), 0, 1))[1] for k, v in views.items()}
    view = view if view in views else "TODO"
    q = base.where(*views[view]).order_by(V.at.desc() if view == "DONE" else V.due_on, V.visit_no)
    rows, total = await paginate(db, q, skip, limit)
    pins = [_row(ctx, *r) for r in (await db.execute(q.limit(500))).all()]
    return {**page([_row(ctx, *r) for r in rows], total, skip, limit), "counts": counts, "purposes": [{"code": k, "en": v} for k, v in PURPOSES.items()],
            "map": [{k: p.get(k) for k in ("visitNo", "appNo", "buildingNo", "name", "grade", "latitude", "longitude", "dueOn", "late", "purpose", "purposeEn")} for p in pins if p.get("latitude") is not None and p.get("longitude") is not None]}


@router.get("/visits/{no}")
async def one_visit(no: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    return await told(db, await settings_of(db, ctx.tenant_id), ctx, await _get(db, ctx, no))


class PlanIn(CamelModel):
    due_on: datetime.date
    why: str = Field(min_length=5, max_length=300)


@router.post("/buildings/{no}/visits", status_code=201)
async def ask_visit(no: str, p: PlanIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """A visit before its turn: a complaint, or something seen in passing."""
    need_staff(ctx)
    b = await get_building(db, ctx, no, lock=True)
    if b.state == "GONE":
        raise conflict("This building is off the register.")
    if p.due_on < today():
        raise bad_request("Choose today or a later day.")
    v = await plan_visit(db, b, "PERIODIC", p.due_on, p.why.strip())
    v.why, v.due_on = p.why.strip(), p.due_on
    note(db, ctx.tenant_id, no, "VISIT", f"Visit by {day_text(p.due_on)}: {p.why.strip()}", ctx.name)
    await db.commit()
    return await told(db, await settings_of(db, ctx.tenant_id), ctx, v)


class ReportIn(CamelModel):
    spot: Optional[SpotIn] = None
    photos: List[str] = Field(default_factory=list, max_length=12)
    found: Dict[str, FoundIn] = Field(default_factory=dict)
    remark: Optional[str] = Field(None, max_length=2000)


@router.post("/visits/{no}/report")
async def report(no: str, p: ReportIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    v = await _get(db, ctx, no, lock=True)
    if v.purpose == "APPLICATION":
        raise conflict("Record this inspection on its application.")
    if v.state not in ("DUE", "RETURNED"):
        raise conflict("This visit has been reported already.")
    s, b, remark = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, v.building_no), (p.remark or "").strip()
    if v.purpose == "AFTER_FIRE" and len(remark) < 10:
        raise bad_request("Write what you found after the fire: what burnt, and which safety measures worked.")
    away, far = at_place(s, b.lat, b.lng, p.spot, p.photos, remark)
    found = read_found(await to_look_at(db, s, v, b), p.found)
    await _write(db, ctx, v, away, far, p.spot, p.photos, found, remark, [b.building_no])
    v.decision_note = None
    missing = sum(not f["ok"] for f in found.values())
    note(db, ctx.tenant_id, b.building_no, "VISIT", f"{PURPOSES[v.purpose]}: " + (f"{counted(missing, 'measure')} not in place" if missing else "every measure in place") + (f", recorded {apart(away)} away" if far else ""), ctx.name)
    await db.commit()
    return await told(db, s, ctx, v)


class DecideIn(CamelModel):
    accept: bool
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/visits/{no}/decide")
async def decide(no: str, p: DecideIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Another officer accepts the report, and only then does the owner hear what is missing; or it goes back to whoever wrote it."""
    v = await _get(db, ctx, no, lock=True)
    if v.purpose == "APPLICATION" or v.state != "REPORTED":
        raise conflict("There is no report to accept here.")
    if v.username == ctx.username:
        raise forbidden("You wrote this report, so another fire officer or the Commissioner looks at it.")
    said = (p.note or "").strip()
    s, b = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, v.building_no, lock=True)
    v.decided_by, v.decided_at, v.decision_note = ctx.name, utcnow(), said or None
    if not p.accept:
        if len(said) < 5:
            raise bad_request("Write what has to be looked at again.")
        v.state = "RETURNED"
        note(db, ctx.tenant_id, b.building_no, "VISIT", f"Report {v.visit_no} sent back: {said}", ctx.name)
        await db.commit()
        return await told(db, s, ctx, v)
    v.state = "ACCEPTED"
    found = json.loads(v.found_json)
    due = today() + datetime.timedelta(days=int(s["deficiencyDays"].get(b.grade, 30)))
    n = await settle(db, found, tenant_id=ctx.tenant_id, building_no=b.building_no, app_no=None, source="VISIT", source_no=v.visit_no, due=due, by=v.person or ctx.name)
    if v.purpose != "RECHECK":
        b.visited_on = local_day(v.at)
        for x in (await db.execute(select(FncVisit).where(FncVisit.tenant_id == ctx.tenant_id, FncVisit.building_no == b.building_no, FncVisit.purpose == "PERIODIC", FncVisit.state == "DUE", FncVisit.id != v.id))).scalars().all():
            x.state = "CANCELLED"  # it has just been looked at from top to bottom
    if v.purpose == "AFTER_FIRE" and v.fire_no:
        x = await db.scalar(select(FncFire).where(FncFire.tenant_id == ctx.tenant_id, FncFire.fire_no == v.fire_no))
        x.state, x.review_text, x.reviewed_by, x.reviewed_at = "DONE", v.remark, v.person, v.at
    said = [counted(n["closed"], "measure") + " put right"] if n["closed"] else []
    said += [counted(n["still"], "measure") + " still missing"] if n["still"] else []
    said += [counted(n["new"], "measure") + f" missing, to be in place by {day_text(due)}"] if n["new"] else []
    note(db, ctx.tenant_id, b.building_no, "MEASURE" if said else "VISIT", f"Report {v.visit_no} accepted: " + ("; ".join(said) or "every measure in place"), ctx.name)
    if n["new"]:
        await tell_missing(db, b, n["new"], due)
    if n["still"]:
        await tell_owner(db, b, "STILL_MISSING", f"{b.name}: {counted(n['still'], 'safety measure')} still missing after our visit. The days given earlier are not extended.", f"{b.name}: మా తనిఖీ తర్వాత కూడా {n['still']} భద్రతా ఏర్పాట్లు లేవు. ముందు ఇచ్చిన గడువు పొడిగించబడదు.")
    await rate(db, s, b, ctx.name)
    await db.commit()
    return await told(db, s, ctx, v)


class CancelIn(CamelModel):
    why: str = Field(min_length=5, max_length=300)


@router.post("/visits/{no}/cancel")
async def cancel(no: str, p: CancelIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    v = await _get(db, ctx, no, lock=True)
    if v.purpose in ("APPLICATION", "AFTER_FIRE") or v.state != "DUE":
        raise conflict("This visit cannot be taken off the list.")
    v.state, v.decision_note, v.decided_by, v.decided_at = "CANCELLED", p.why.strip(), ctx.name, utcnow()
    note(db, ctx.tenant_id, v.building_no, "VISIT", f"Visit {v.visit_no} taken off the list: {p.why.strip()}", ctx.name)
    await db.commit()
    return {"message": "The visit is off the list."}
