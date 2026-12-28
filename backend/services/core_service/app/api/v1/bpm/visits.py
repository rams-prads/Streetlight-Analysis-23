"""
Being at the site (SRS BPM-FR-008, BPM-FR-012): every visit carries where it was made, how far that is from the plot, and photos. The owner tells the city
of the start of work and of each stage with a licensed professional's certificate; the risk of the building decides whether someone from the city, or an
inspection agency on the city's panel, has to look too.

An application without a place on the map, or from before these rules, is never held up for a position it cannot be measured against.
"""
import datetime
import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, commas, conflict, page, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmRain, BpmStageNotice, BpmVisit
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .money import impose_penalty
from .more import More, loads, more_of
from .people import BUILDERS, need_pro
from .rules import Ctx, add_event, bpm_ctx, describe, get_app, iso, measured_row, need_staff, need_visitor, next_number, plan_check, settings_of, tell_all
from .site import STAGE_COMMENCE, name_of, risk_of

router = APIRouter()


class SpotIn(CamelModel):
    """Where the phone says it is, and how sure it is of that."""
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(0, ge=0, le=100_000)


class SiteIn(CamelModel):
    """What was found on the plot before anything is built."""
    boundary_ok: bool
    road_width_m: float = Field(gt=0, le=200)
    structures: Optional[str] = Field(None, max_length=300)  # what stands there already
    trees: int = Field(0, ge=0, le=5000)
    in_limit: bool = False  # something stands in the part of the plot a protected area keeps free


class ShapeIn(CamelModel):
    """What else a stage can be measured for, once it can be seen."""
    height_m: Optional[float] = Field(None, gt=0, le=300)
    front_m: Optional[float] = Field(None, ge=0, le=200)
    rear_m: Optional[float] = Field(None, ge=0, le=200)
    side_m: Optional[float] = Field(None, ge=0, le=200)


def apart(m: float) -> str:
    """12 m, or 2.9 km once metres say little."""
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{m:.0f} m"


def how_far(s: Dict[str, Any], place: Optional[Tuple[float, float]], spot: Optional[SpotIn]) -> Tuple[Optional[float], bool]:
    """(metres from the plot, too far). A phone that is unsure of itself gets some slack, not any amount of it."""
    if place is None or spot is None:
        return None, False
    rule = s["visits"]
    away = round(geo.distance_m((spot.lng, spot.lat), place), 1)
    return away, away > float(rule["radiusM"]) + min(spot.accuracy_m, float(rule["gpsSlackM"]))


def place_of(a: Any) -> Optional[Tuple[float, float]]:
    return (a.lng, a.lat) if a.lat is not None and a.lng is not None else None


async def record_visit(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More, purpose: str, spot: Optional[SpotIn], photos: List[str], *, facts: Optional[Dict[str, Any]] = None, party: str = "OFFICE",
                       person: Optional[str] = None, ref: Optional[str] = None) -> Tuple[Optional[BpmVisit], bool]:
    """Puts a visit on the application: (the visit, whether it was made too far away). Refuses one without a position or a photo where they can be asked for."""
    place = place_of(a)
    if x.detail is not None and place is not None:
        if spot is None:
            raise bad_request("Your position is missing. Turn on location at the site and try again.")
        if not photos:
            raise bad_request("Take at least one photo at the site.")
    if spot is None and not photos and not facts:
        return None, False
    away, far = how_far(s, place, spot)
    v = BpmVisit(tenant_id=a.tenant_id, app_no=a.app_no, purpose=purpose, ref=ref, party=party, person=person or ctx.name, lat=spot.lat if spot else None, lng=spot.lng if spot else None, away_m=away,
                 facts_json=json.dumps({**(facts or {}), **({"far": True} if far else {})}), photos_json=json.dumps(await need_files(db, a.tenant_id, a.app_no, photos)), at=utcnow())
    db.add(v)
    return v, far


# ------------------------------------------------------------------------------------------------
# Before the permit
# ------------------------------------------------------------------------------------------------

async def site_visit(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More, spot: Optional[SpotIn], photos: List[str], site: Optional[SiteIn], remark: str) -> str:
    """The inspection of the plot. Returns what to add to the history."""
    facts: Dict[str, Any] = {}
    if site is not None:
        facts = {"boundaryOk": site.boundary_ok, "roadWidthM": site.road_width_m, "structures": (site.structures or "").strip() or None, "trees": site.trees, "inLimit": site.in_limit}
        if site.road_width_m + 0.05 < a.road_width_m:  # a narrower road can allow less than the plan asks for
            measured = SimpleNamespace(**{c.name: getattr(a, c.name) for c in BpmApplication.__table__.columns}, green=loads(x.detail.green_json, None) if x.detail is not None else None)
            measured.road_width_m = site.road_width_m
            facts["breaks"] = [c["en"] for c in plan_check(s, measured) if not c["ok"]]
    v, far = await record_visit(db, ctx, a, s, x, "SITE", spot, photos, facts=facts)
    if far and not remark:
        raise bad_request(f"You are {apart(v.away_m)} from the plot. Go closer, or write why the visit is recorded from here.")
    said = [f"recorded {apart(v.away_m)} from the plot, so the Commissioner has to approve" if far else f"at the plot ({apart(v.away_m)})"] if v is not None and v.away_m is not None else []
    if site is not None:
        said += [f"road {site.road_width_m:g} m" + (f", not {a.road_width_m:g}" if site.road_width_m + 0.05 < a.road_width_m else ""), "boundary as on the plan" if site.boundary_ok else "boundary not as on the plan"]
        said += ["something stands in the part to be kept free"] if site.in_limit else []
        said += [f"{site.trees} tree{'' if site.trees == 1 else 's'} on the plot"] if site.trees else []
    return "; ".join(said)


# ------------------------------------------------------------------------------------------------
# The start of work, and each stage
# ------------------------------------------------------------------------------------------------

async def start_work(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More, spot: Optional[SpotIn], photos: List[str], licence: Optional[str], name: Optional[str]) -> str:
    """The commencement notice. A building an officer approved starts on a professional's certificate."""
    certified = x.detail is not None and a.route in s["visits"]["certificateRoutes"]
    if not certified:
        await record_visit(db, ctx, a, s, More(), "COMMENCE", spot, photos, party="OFFICE" if ctx.staff else "OWNER")
        return "Work commencement notice given"
    licence_no, who = await need_pro(db, a.tenant_id, licence, BUILDERS, name)
    await record_visit(db, ctx, a, s, x, "COMMENCE", spot, photos, party="OWNER", person=who, ref=licence_no)
    now = utcnow()
    n = BpmStageNotice(tenant_id=a.tenant_id, app_no=a.app_no, stage=STAGE_COMMENCE, licence_no=licence_no, signed_by=who, given_by=ctx.name, given_at=now, due_at=now, risk="LOW", state="DONE", done_at=now, done_by=who,
                       certificate_no=f"{a.tenant_id}/CC/{now:%Y}/{await next_number(db, a.tenant_id, 'commencement'):05d}")
    db.add(n)
    return f"Work commencement notice given; {who} ({licence_no}) signs for the works, certificate {n.certificate_no}"


async def stage_checked(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], stage: Dict[str, Any], measured: float, by: str, username: str, remark: Optional[str], shape: Optional[ShapeIn] = None) -> bool:
    """
    What a stage measured, against the plan. Over the tolerance it is charged; past what a charge can put right it goes to Town Planning at once and is not
    charged (SRS BPM-FR-013). True when it is within the plan.
    """
    from .replies import refer
    approved = a.ground_cover_sqm if stage["measures"] == "groundCover" else a.built_up_sqm
    dev_pct, tol = round((measured - approved) / approved * 100, 1), float(s["deviation"]["tolerancePct"])
    ok, stages = dev_pct <= tol, loads(a.stages_json, [])
    entry = {"stage": stage["code"], "en": stage["en"], "at": iso(utcnow()), "by": by, "approvedSqm": approved, "measuredSqm": measured, "deviationPct": dev_pct, "ok": ok, "remark": remark or None, "penalty": 0}
    rows = [measured_row(s, "AREA", "Ground covered" if stage["measures"] == "groundCover" else "Built-up area", approved, measured)]
    if shape is not None:
        rows += [measured_row(s, code, en, was, now, least=code != "HEIGHT") for code, en, was, now in (("HEIGHT", "Height", a.height_m, shape.height_m), ("FRONT", "Front setback", a.setback_front_m, shape.front_m),
                                                                                                          ("REAR", "Rear setback", a.setback_rear_m, shape.rear_m), ("SIDE", "Side setbacks", a.setback_side_m, shape.side_m)) if now is not None]
    beyond, wrong = [r for r in rows if r["state"] == "BEYOND"], [r for r in rows if r["state"] != "OK"]
    ok = entry["ok"] = not wrong
    if len(rows) > 1:
        entry["rows"] = rows
    if beyond:
        entry["beyond"] = True
    elif wrong:
        entry["penalty"] = sum(r["charge"] for r in wrong)
        await impose_penalty(db, a, username, entry["penalty"], f"{stage['en']}: built more than the plan")
    others = "; ".join(f"{r['en'].lower()} {r['measured']:g} m, not {r['approved']:g}" for r in wrong if r["code"] != "AREA")
    said = (f"within the plan ({dev_pct:+g}%)" if rows[0]["state"] == "OK" else f"{dev_pct:+g}% over the plan, beyond the {tol:g}% allowed") + (f"; {others}" if others else "")
    if beyond:
        said += "; too much to be put right by a charge"
    elif wrong:
        said += f"; compounding penalty Rs {commas(entry['penalty'])}"
    add_event(a, by, "STAGE_CHECKED", f"{stage['en']}: {said}")
    if beyond:
        entry["caseNo"] = await refer(db, a, by, f"{stage['en']} checked: " + "; ".join(f"{r['en'].lower()} {r['measured']:g} against {r['approved']:g} permitted ({r['pct']:g}%)" for r in beyond))
    a.stages_json = json.dumps(stages + [entry])
    return ok


async def _stage_done(db: AsyncSession, a: BpmApplication, n: BpmStageNotice, by: str, ok: bool) -> None:
    n.state, n.done_at, n.done_by = "DONE", utcnow(), by
    if ok:
        n.certificate_no = f"{a.tenant_id}/SC/{n.done_at:%Y}/{await next_number(db, a.tenant_id, 'stage'):05d}"


async def inspect_stage(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More, stage: Dict[str, Any], measured: float, remark: str, spot: Optional[SpotIn], photos: List[str], agency: bool,
                        shape: Optional[ShapeIn] = None) -> None:
    """An officer looked at a stage, or enters the report of the agency it was given to."""
    n = next((n for n in x.notices if n.state == "WAITING" and n.stage == stage["code"]), None)
    if agency and (n is None or n.third_party is None):
        raise conflict("This stage was not given to an inspection agency.")
    who = n.third_name if agency else ctx.name
    v, far = await record_visit(db, ctx, a, s, x, "STAGE", spot, photos, facts={"measuredSqm": measured}, party="THIRD" if agency else "OFFICE", person=who, ref=stage["code"])
    if far and not remark:
        raise bad_request(f"This was recorded {apart(v.away_m)} from the plot. Go closer, or write why.")
    ok = await stage_checked(db, a, s, stage, measured, who, ctx.username, remark, shape)
    if n is not None:
        await _stage_done(db, a, n, who, ok)


class StageNoticeIn(CamelModel):
    measured_sqm: float = Field(gt=0, le=5_000_000)
    licence_no: str = Field(min_length=3, max_length=60)
    signed_by: Optional[str] = Field(None, max_length=150)  # used only by a city that keeps no register
    spot: Optional[SpotIn] = None
    photos: List[str] = Field(default_factory=list, max_length=10)


class AssignIn(CamelModel):
    licence_no: Optional[str] = Field(None, max_length=60)  # empty: back to the office


@router.post("/applications/{no}/stage-notice", status_code=201)
async def give_stage_notice(no: str, p: StageNoticeIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The next stage is reached. A low-risk one is done with the professional's certificate; the rest wait for an inspection."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    now = describe(a, s, ctx, x)
    stage = now["nextStage"]
    if not now["can"]["stageNotice"]:
        raise conflict("The last stage is still waiting for its inspection." if any(n.state == "WAITING" for n in x.notices) else "The charge for building more than the plan has to be paid first." if now["penaltyDue"] > 0
                       else "Every stage is done. Give the completion notice." if stage is None else "Work has not started on this permit.")
    licence_no, who = await need_pro(db, ctx.tenant_id, p.licence_no, BUILDERS, p.signed_by)
    v, far = await record_visit(db, ctx, a, s, x, "STAGE", p.spot, p.photos, facts={"measuredSqm": p.measured_sqm, "certificate": True}, party="OWNER", person=who, ref=stage["code"])
    why = risk_of(s, a, stage["code"], p.measured_sqm, a.ground_cover_sqm if stage["measures"] == "groundCover" else a.built_up_sqm)
    if far:
        why.append(f"the photos were taken {apart(v.away_m)} from the plot")
    at = utcnow()
    n = BpmStageNotice(tenant_id=ctx.tenant_id, app_no=no, stage=stage["code"], measured_sqm=p.measured_sqm, licence_no=licence_no, signed_by=who, given_by=ctx.name, given_at=at, due_at=at + datetime.timedelta(days=int(s["visits"]["stageDays"])),
                       risk="HIGH" if why else "LOW", why=("; ".join(why)[:1].upper() + "; ".join(why)[1:])[:300] or None, state="WAITING")
    db.add(n)
    await db.flush()
    if why:
        add_event(a, ctx.name, "STAGE_NOTICE", f"{stage['en']} reached, certified by {who}. To be inspected by {n.due_at:%d %b %Y}: {n.why}")
    else:
        add_event(a, ctx.name, "STAGE_NOTICE", f"{stage['en']} reached, certified by {who}. Low risk, so the certificate is enough")
        await _stage_done(db, a, n, who, await stage_checked(db, a, s, stage, p.measured_sqm, who, ctx.username, None))
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/stage-notice/assign")
async def assign_stage(no: str, p: AssignIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    n = next((n for n in (await more_of(db, ctx.tenant_id, [no]))[no].notices if n.state == "WAITING"), None)
    if n is None:
        raise conflict("No stage is waiting for an inspection.")
    en = name_of(s["stages"], n.stage)
    if (p.licence_no or "").strip():
        n.third_party, n.third_name = await need_pro(db, ctx.tenant_id, p.licence_no, ("INSPECTOR",))
        add_event(a, ctx.name, "STAGE_GIVEN", f"{en}: inspection given to {n.third_name}, by {n.due_at:%d %b %Y}")
    else:
        n.third_party = n.third_name = None
        add_event(a, ctx.name, "STAGE_GIVEN", f"{en}: the office inspects it itself")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# Everything that waits for someone to go there
# ------------------------------------------------------------------------------------------------

KINDS = {"SITE": "Before the permit", "STAGE": "Stage of the works", "FINISHED": "Finished building", "RAIN": "Rainwater structure"}


@router.get("/visits")
async def visits(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """One list of the visits to make, the one due first on top, with places for the map."""
    need_visitor(ctx)
    s, now, A, R = await settings_of(db, ctx.tenant_id), utcnow(), BpmApplication, BpmRain
    apps = (await db.execute(select(A).where(A.tenant_id == ctx.tenant_id, A.status.in_(("SCRUTINY", "INSPECTION", "CONSTRUCTION"))))).scalars().all()
    more = await more_of(db, ctx.tenant_id, [a.app_no for a in apps])
    rows: List[Dict[str, Any]] = []

    def add(code: str, a: Any, name: str, due: datetime.datetime, what: str, **extra: Any) -> None:
        rows.append({"kind": code, "kindEn": KINDS[code], "appNo": a.app_no, "name": name, "address": a.address, "wardNo": a.ward_no, "lat": a.lat, "lng": a.lng, "what": what, "dueAt": iso(due), "late": due < now, "daysLeft": (due - now).days, **extra})

    for a in apps:
        x = more[a.app_no]
        if a.route == "SINGLE_WINDOW" and a.status != "CONSTRUCTION" and a.inspected_at is None and a.fee_paid_at is not None:
            add("SITE", a, a.project_name, a.fee_paid_at + datetime.timedelta(days=int(s["visits"]["siteDays"])), "Boundary, road, what stands there and trees", setFor=iso(a.inspection_at), with_=a.inspector_name)
        for n in x.notices:
            if n.state == "WAITING" and a.status == "CONSTRUCTION":
                add("STAGE", a, a.project_name, n.due_at, f"{name_of(s['stages'], n.stage)}. {n.why}", with_=n.third_name)
        if a.status == "CONSTRUCTION" and x.notice is not None and x.notice.state in ("NOTICE", "FIX"):
            add("FINISHED", a, a.project_name, x.notice.due_at, "Measure the building against the permit" if x.notice.state == "NOTICE" else "Look again at what had to be put right")
    for r in (await db.execute(select(R).where(R.tenant_id == ctx.tenant_id, R.state == "ASKED"))).scalars().all():
        place = next((a for a in apps if a.app_no == r.app_no), None)
        add("RAIN", SimpleNamespace(app_no=r.app_no, address=r.address, ward_no=r.ward_no, lat=r.lat, lng=r.lng), place.project_name if place else r.owner_name, r.due_at, f"Needs to hold {r.need_m3:g} cubic metres", rainNo=r.rain_no)
    for row in rows:
        row["with"] = row.pop("with_", None)
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if any(q in str(r.get(k) or "").lower() for k in ("appNo", "rainNo", "name", "address"))]
    counts = {"ALL": len(rows), "LATE": sum(r["late"] for r in rows), **{k: sum(r["kind"] == k for r in rows) for k in KINDS}}
    if kind in KINDS:
        rows = [r for r in rows if r["kind"] == kind]
    elif kind == "LATE":
        rows = [r for r in rows if r["late"]]
    rows.sort(key=lambda r: r["dueAt"])
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "counts": counts, "kinds": [{"code": k, "en": v} for k, v in KINDS.items()],
            "map": [{"kind": r["kind"], "appNo": r["appNo"], "rainNo": r.get("rainNo"), "name": r["name"], "lat": r["lat"], "lng": r["lng"], "late": r["late"]} for r in rows if r["lat"] is not None and r["lng"] is not None]}
