"""Building Permissions' pages: applying, the desk, the officer's decisions, the dashboard and the public check of a permit."""
import datetime
import json
import math
from collections import Counter
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.occupancy import open_by_link
from app.api.v1.tpl.link import plan_at, remember, remembered, rights_of
from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, commas
from app.core.tpl_calc import document_code
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmDetail, BpmRain
from app.db.bpm_work_models import BpmAppeal, BpmCompletion, BpmMortgage
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .drawings import attach, drawing_for, drawings_of, drawn_rows, fill, size_doubt
from .more import loads, more_of, penalty_due, running
from .money import book
from .people import after_permit, facts_for
from .replies import cancel, close_shortfall, give_back, refer
from .rules import (DEEMED_BY, OPEN, Ctx, _issue_permit, _plan_view, _seen_by_officer, _stopped, add_event, bpm_ctx, describe, fees_for, get_app, iso, need_staff, need_visitor, next_number, nocs_for, on_plan, slots_needed, plan_check,
                    route_for, seal_of, settings_of, tell_all, utcnow)
from .site import far_visit, rain_need_m3, rain_needed, rain_recharge_m3, rera_why, start_waits, waste_needed, waste_tonnes
from .visits import ShapeIn, SiteIn, SpotIn, inspect_stage, site_visit, start_work
from .works import issue

router = APIRouter()
VISIT_ACTIONS = ("SCHEDULE", "INSPECT", "STAGE")  # what an inspector does too


@router.get("/setup")
async def setup(ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    s = await settings_of(db, ctx.tenant_id)
    return {"zones": s["zones"], "uses": s["uses"], "routes": s["routes"], "rules": s["rules"], "nocs": s["nocs"], "fees": s["fees"],
            "deviation": s["deviation"], "checklist": s["checklist"], "stages": s["stages"], "validityYears": s["validityYears"], "sources": s.get("sources", []), "staff": ctx.sees, "field": ctx.field,
            "cashier": ctx.cashier, "chief": ctx.chief, "nocRules": s["nocRules"], "shortfall": s["shortfall"], "objections": s["objections"], "appeal": s["appeal"], "mortgage": s["mortgage"], "completion": s["completion"],
            **{k: s[k] for k in ("visits", "undertakings", "rera", "changes", "green", "rain", "trees", "groundWater", "waste", "drawing", "survey")}}


class GreenIn(CamelModel):
    way: Literal["REBATE", "FLOOR_AREA"]
    features: List[str] = Field(min_length=1, max_length=10)


class ApplyIn(CamelModel):
    project_name: str = Field(min_length=3, max_length=200)
    address: str = Field(min_length=5, max_length=300)
    ward_no: Optional[int] = None
    survey_no: Optional[str] = Field(None, max_length=60)
    lat: Optional[float] = None
    lng: Optional[float] = None
    zone: str
    building_use: str
    plot_sqm: float = Field(gt=0, le=1_000_000)
    road_width_m: float = Field(gt=0, le=200)
    near_water_body: bool = False
    height_m: float = Field(gt=0, le=300)
    floors: int = Field(ge=1, le=120)
    cellars: int = Field(0, ge=0, le=10)
    built_up_sqm: float = Field(gt=0, le=5_000_000)
    ground_cover_sqm: float = Field(gt=0, le=1_000_000)
    setback_front_m: float = Field(ge=0, le=200)
    setback_rear_m: float = Field(ge=0, le=200)
    setback_side_m: float = Field(ge=0, le=200)
    parking_slots: int = Field(0, ge=0, le=100_000)
    applicant_name: str = Field(min_length=2, max_length=150)
    applicant_mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    architect_name: Optional[str] = Field(None, max_length=150)
    architect_licence: Optional[str] = Field(None, max_length=60)
    self_certified: bool = False
    approved_layout: bool = True  # a plot outside an approved layout pays the open space charge
    land_no: Optional[str] = Field(None, max_length=60)  # property, land (ULPIN) or survey number, to look the owner up
    homes: Optional[int] = Field(None, ge=1, le=5000)
    for_sale: bool = False
    ground_water_m3: Optional[float] = Field(None, ge=0, le=100_000)  # drawn a day
    green: Optional[GreenIn] = None
    drawing_id: Optional[str] = Field(None, max_length=36)  # the plan as a drawing: what is measured on it counts, not what was typed


def _sane(b: ApplyIn) -> None:
    if b.ground_cover_sqm > b.plot_sqm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The footprint cannot be bigger than the plot.")
    if b.built_up_sqm < b.ground_cover_sqm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The built-up area cannot be smaller than the footprint.")


def _plan_of(body: ApplyIn, s: Dict[str, Any]) -> Any:
    """The form as the rules read it."""
    if body.green is not None and any(c not in {f["code"] for f in s["green"]["features"]} for c in body.green.features):
        raise bad_request("One of the green features is not on the city's list.")
    return SimpleNamespace(**{**{k: getattr(body, k) for k in ApplyIn.model_fields}, "green": {"way": body.green.way, "features": sorted(set(body.green.features))} if body.green is not None else None})


async def _facts(db: AsyncSession, ctx: Ctx, body: ApplyIn, route: str) -> Dict[str, Any]:
    return await facts_for(db, ctx.tenant_id, land_no=body.land_no, survey_no=body.survey_no, name=body.applicant_name, plot_sqm=body.plot_sqm, lat=body.lat, lng=body.lng, licence=body.architect_licence, professional=route == "SINGLE_WINDOW")


async def _work_out(db: AsyncSession, ctx: Ctx, body: ApplyIn) -> Any:
    """The plan as it is drawn and as the city's map knows its place, with the way it goes and every check."""
    s = await settings_of(db, ctx.tenant_id)
    drawing = await drawing_for(db, ctx, body.drawing_id)
    fill(body, drawing)
    _sane(body)
    plan = await plan_at(db, ctx.tenant_id, body.lat, body.lng, use=body.building_use, height_m=body.height_m)
    form = _plan_of(body, s)
    site, rows, doubts = on_plan(s, form, plan)
    doubts += size_doubt(drawing, plan)
    route, why = _seen_by_officer(*route_for(s, body.plot_sqm, body.height_m, body.building_use), doubts)
    return SimpleNamespace(s=s, drawing=drawing, plan=plan, form=form, site=site, doubts=doubts, route=route, why=why, checks=plan_check(s, site) + rows + drawn_rows(s, drawing, body.building_use, body.ground_water_m3))


@router.post("/preview")
async def preview(body: ApplyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """The route, plan check, NOCs, fees and documents the application would get, before it is sent."""
    w = await _work_out(db, ctx, body)
    s, plan, form, site, doubts, route, checks = w.s, w.plan, w.form, w.site, w.doubts, w.route, w.checks
    fee, lines = fees_for(s, route, form)
    return {"route": route, "routeWhy": w.why, "scrutiny": checks, "scrutinyOk": all(c["ok"] for c in checks), "nocs": nocs_for(s, site, plan), "planning": _plan_view(plan, doubts),
            "fee": fee, "feeLines": lines, "feesAreSample": bool(s["fees"].get("isSample")) and route != "EXEMPT",
            "rulesAreSample": bool(s["rules"].get("isSample")), "checklist": s["checklist"] if route == "SINGLE_WINDOW" else [], "facts": (await _facts(db, ctx, body, route))["facts"],
            "rain": {"needed": rain_needed(s, body.built_up_sqm, body.ground_water_m3), "needM3": rain_need_m3(s, body.ground_cover_sqm), "rechargeM3": rain_recharge_m3(s, body.ground_cover_sqm)},
            "waste": {"needed": waste_needed(s, body.built_up_sqm), "tonnes": waste_tonnes(s, body.built_up_sqm, 0)}, "rera": rera_why(s, body.building_use, body.plot_sqm, body.homes, body.for_sale)}


@router.post("/applications")
async def apply(body: ApplyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    w = await _work_out(db, ctx, body)
    s, plan, form, site, doubts, route, checks = w.s, w.plan, w.form, w.site, w.doubts, w.route, w.checks
    failed = [c["en"] for c in checks if not c["ok"]]
    if failed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The plan breaks these building rules: " + "; ".join(failed) + ". Fix the plan and send it again.")
    if route == "INSTANT" and not body.self_certified:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Instant approval needs the owner's self-certification.")
    fee, lines = fees_for(s, route, form)
    known = await _facts(db, ctx, body, route)
    no_ = [f["text"] for f in known["facts"] if f["state"] == "NO"]
    if no_:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This cannot be sent: " + "; ".join(no_) + ".")
    n = await next_number(db, ctx.tenant_id, "application")
    now = utcnow()
    a = BpmApplication(
        tenant_id=ctx.tenant_id, sub_tenant_id=ctx.sub_tenant_id, app_no=f"{ctx.tenant_id}-BPM-{n:07d}", route=route,
        project_name=body.project_name.strip(), address=body.address.strip(), ward_no=body.ward_no, survey_no=(body.survey_no or "").strip() or None,
        lat=body.lat, lng=body.lng, zone=site.zone, building_use=body.building_use, plot_sqm=body.plot_sqm, road_width_m=site.road_width_m,
        near_water_body=1 if site.near_water_body else 0, height_m=body.height_m, floors=body.floors, cellars=body.cellars,
        built_up_sqm=body.built_up_sqm, ground_cover_sqm=body.ground_cover_sqm, setback_front_m=body.setback_front_m,
        setback_rear_m=body.setback_rear_m, setback_side_m=body.setback_side_m, parking_slots=body.parking_slots,
        applicant_name=body.applicant_name.strip(), applicant_mobile=body.applicant_mobile,
        applicant_username=None if ctx.staff else ctx.username, architect_name=(body.architect_name or "").strip() or None,
        architect_licence=(body.architect_licence or "").strip() or None, channel="COUNTER" if ctx.staff else "PORTAL",
        scrutiny_json=json.dumps(checks), nocs_json=json.dumps(nocs_for(s, site, plan)), fee=fee, fee_lines_json=json.dumps(lines),
        status="FEE_DUE", checklist_json="{}", stages_json="[]", events_json="[]", created_at=now, updated_at=now)
    word = {"EXEMPT": "registration only", "INSTANT": "instant approval", "SINGLE_WINDOW": "single window"}[route]
    add_event(a, ctx.name, "RECEIVED", f"Plan check passed all {len(checks)} rules; {word}; fee Rs {commas(fee)}"
              + (" (self-certified by the owner)" if route == "INSTANT" else ""))
    if doubts:
        add_event(a, "Town Planning", "TO_CONFIRM", "To confirm on site: " + " ".join(doubts))
    if form.green:
        names = {f["code"]: f["en"] for f in s["green"]["features"]}
        add_event(a, ctx.name, "GREEN_PROMISED", ("For a lower fee: " if form.green["way"] == "REBATE" else "For more floor area: ") + ", ".join(names[c] for c in form.green["features"]))
    if w.drawing is not None:
        attach(w.drawing, a.app_no, checks)
        add_event(a, ctx.name, "DRAWING_READ", f"The drawing was measured: {body.built_up_sqm:g} sq m on {body.floors} floor{'' if body.floors == 1 else 's'}, {body.height_m:g} m tall")
    db.add(a)
    db.add(BpmDetail(tenant_id=ctx.tenant_id, app_no=a.app_no, land_no=(body.land_no or "").strip() or None, upin=known["upin"], parcel_no=known["parcelNo"], facts_json=json.dumps(known["facts"]), checked_at=now, homes=body.homes, for_sale=body.for_sale,
                     ground_water_m3=body.ground_water_m3, green_json=json.dumps(form.green) if form.green else None))
    if plan is not None:
        await remember(db, ctx.tenant_id, "BPM", a.app_no, plan)
    await db.commit()
    return {**await tell_all(db, a, s, ctx), "planning": _plan_view(plan, doubts)}


def _largest(s: Dict[str, Any], plan: Dict[str, Any], use: str, plot_sqm: float) -> Optional[Dict[str, Any]]:
    """About the largest building of a use the tables allow on a plot, and what it would cost to apply for. None where they allow none of that use."""
    zone, road = plan["zone"], (plan["road"] or {}).get("widthM")
    if zone is None or not road or use not in next((z["uses"] for z in s["zones"] if z["code"] == zone["code"]), []) or plan["verdict"] == "NO":
        return None
    limits, tall = plan["limits"], float(s["drawing"]["floorHeightM"])
    top = min(limits["maxHeightM"], limits.get("heightCapM") or limits["maxHeightM"])
    floors = int(top // tall)
    lost = sum(a["share"] for a in plan["areas"] if a["effect"] == "NO") * plot_sqm + sum(t["areaSqm"] or 0 for t in plan["takes"])
    cover = math.floor(max(0.0, min(plot_sqm * limits["coverPercent"] / 100, plot_sqm - lost))) if limits["coverPercent"] else 0
    if floors < 1 or cover < 10:
        return None
    built = cover * floors
    if limits["floorArea"]:
        built = min(built, math.floor(plot_sqm * limits["floorArea"]))
    height = floors * tall
    gap = next((g for g in limits["gaps"] if height <= g["upToM"]), limits["gaps"][-1])
    b = SimpleNamespace(zone=zone["code"], building_use=use, plot_sqm=plot_sqm, height_m=height, built_up_sqm=built, ground_cover_sqm=cover, road_width_m=road, near_water_body=any(a["group"] == "WATER" and a["effect"] != "NOTE" for a in plan["areas"]))
    route = route_for(s, plot_sqm, height, use)[0]
    fee, lines = fees_for(s, route, b)
    outside = fees_for(s, route, SimpleNamespace(**vars(b), approved_layout=False))[0] - fee
    slots = slots_needed(next(u for u in s["uses"] if u["code"] == use), built)
    return {"use": use, "plotSqm": plot_sqm, "floors": floors, "heightM": height, "groundCoverSqm": cover, "builtUpSqm": built, "front": gap["front"], "back": gap["back"], "side": gap["side"], "parking": slots, "route": route, "fee": fee, "outsideLayout": outside, "feeLines": lines,
            "feesAreSample": bool(s["fees"].get("isSample")), "nocs": [n["en"] for n in nocs_for(s, b, plan)]}


@router.get("/place")
async def place(lat: Optional[float] = Query(None, ge=-90, le=90), lng: Optional[float] = Query(None, ge=-180, le=180), number: Optional[str] = Query(None, max_length=80), use: Optional[str] = Query(None),
                plot_sqm: Optional[float] = Query(None, alias="plotSqm", gt=0, le=1_000_000), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """What may be built at a place (SRS BPM-FR-002), found on the map or by a property, land (ULPIN) or survey number, with the shapes to draw. `known` is false in a city that has not set the map up."""
    number = (number or "").strip() or None
    if number is None and (lat is None or lng is None):
        raise bad_request("Give a number, or click the plot on the map.")
    plan = await plan_at(db, ctx.tenant_id, lat, lng, use=use, shapes=True, number=number)
    if plan is None:
        return {"known": False, "plan": None, "largest": None, "rights": []}
    size = plot_sqm or plan["place"]["areaSqm"]
    s = await settings_of(db, ctx.tenant_id)
    uses = [u["code"] for u in plan["uses"] if u["answer"] == "YES"]
    kind = use or ("HOUSE" if "HOUSE" in uses else uses[0] if uses else None)
    return {"known": True, "plan": plan, "largest": _largest(s, plan, kind, size) if kind and size else None, "rights": await rights_of(db, ctx.tenant_id, ctx.username)}


@router.post("/applications/{no}/pay")
async def pay(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """Pays online what is due now: the fees, or a charge for building more than the plan."""
    a = await get_app(db, ctx, no, lock=True)
    receipt = await book.pay_online(db, ctx, a)
    await db.commit()
    return {**await tell_all(db, a, await settings_of(db, ctx.tenant_id), ctx), "receiptNo": receipt.receipt_no}


async def _last_week(db: AsyncSession, tenant_id: str, s: Dict) -> list:
    """Single window applications in their last week before they are approved by law. Days with the applicant do not count."""
    limit, now = datetime.timedelta(days=int(s["routes"]["singleWindowDays"]) - 7), utcnow()
    rows = (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.route == "SINGLE_WINDOW", BpmApplication.status.in_(("SCRUTINY", "INSPECTION")),
                                                          BpmApplication.fee_paid_at <= now - limit).order_by(BpmApplication.fee_paid_at))).scalars().all()
    more = await more_of(db, tenant_id, [a.app_no for a in rows])
    return [a for a in rows if running(a, more[a.app_no], now) >= limit]


@router.get("/applications")
async def list_applications(
    search: Optional[str] = Query(None), status_: Optional[str] = Query(None, alias="status"), route: Optional[str] = Query(None),
    view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
    ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db),
):
    q = select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id)
    if not ctx.sees:
        q = q.where(BpmApplication.applicant_username == ctx.username)
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(BpmApplication.app_no.ilike(like), BpmApplication.project_name.ilike(like), BpmApplication.address.ilike(like),
                        BpmApplication.applicant_name.ilike(like), BpmApplication.permit_no.ilike(like), BpmApplication.survey_no.ilike(like)))
    if status_:
        q = q.where(BpmApplication.status == status_)
    if route:
        q = q.where(BpmApplication.route == route)
    s = await settings_of(db, ctx.tenant_id)
    if view == "due":
        q = q.where(BpmApplication.app_no.in_([a.app_no for a in await _last_week(db, ctx.tenant_id, s)]))
    elif view == "deemed":
        q = q.where(BpmApplication.approved_by_name == DEEMED_BY)
    elif view == "postcheck":
        q = q.where(BpmApplication.route == "INSTANT", BpmApplication.status.in_(("APPROVED", "CONSTRUCTION")),
                    ~BpmApplication.events_json.contains('"POST_CHECKED"'))
    elif view == "construction":
        q = q.where(BpmApplication.status.in_(("APPROVED", "CONSTRUCTION")))
    elif view == "appeals":
        q = q.where(BpmApplication.app_no.in_(select(BpmAppeal.app_no).where(BpmAppeal.tenant_id == ctx.tenant_id, BpmAppeal.state == "FILED")))
    elif view == "mortgage":
        q = q.where(BpmApplication.app_no.in_(select(BpmMortgage.app_no).where(BpmMortgage.tenant_id == ctx.tenant_id, BpmMortgage.state == "GIVEN")))
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.execute(q.order_by(BpmApplication.created_at.desc()).offset(skip).limit(limit))).scalars().all()
    more = await more_of(db, ctx.tenant_id, [a.app_no for a in rows])
    return {"items": [describe(a, s, ctx, more[a.app_no]) for a in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/applications/{no}")
async def get_application(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    a, s = await get_app(db, ctx, no), await settings_of(db, ctx.tenant_id)
    plan = await remembered(db, ctx.tenant_id, "BPM", a.app_no)
    return {**await tell_all(db, a, s, ctx), "planning": _plan_view(plan, on_plan(s, a, plan)[2]), "money": await book.money_of(db, ctx.tenant_id, a.app_no), "drawings": await drawings_of(db, ctx.tenant_id, a.app_no),
            "keepFree": [x["text"] for x in (plan or {}).get("areas", []) if x["effect"] == "NO"]}


class ActionIn(CamelModel):
    action: str  # SCHEDULE, INSPECT, NOC, APPROVE, REJECT, COMMENCE, STAGE, OC, POSTCHECK, REVOKE
    inspection_at: Optional[datetime.datetime] = None
    checklist: Optional[Dict[str, bool]] = None
    noc_code: Optional[str] = None
    noc_ref: Optional[str] = Field(None, max_length=80)
    measured_sqm: Optional[float] = Field(None, gt=0)
    remark: Optional[str] = Field(None, max_length=2000)
    spot: Optional[SpotIn] = None          # INSPECT, COMMENCE and STAGE: where it was recorded
    photos: List[str] = Field(default_factory=list, max_length=10)
    site: Optional[SiteIn] = None          # INSPECT: what was found on the plot
    licence_no: Optional[str] = Field(None, max_length=60)  # COMMENCE: the professional who signs for the works
    signed_by: Optional[str] = Field(None, max_length=150)
    encroach_on: Optional[str] = Field(None, max_length=20)  # INSPECT: the public land something stands on
    shape: Optional[ShapeIn] = None        # STAGE: the height and the gaps, once they can be measured
    agency: bool = False                   # STAGE: the report of the inspection agency it was given to
    false_word: bool = False  # POSTCHECK and REVOKE: what the owner declared was not true


@router.post("/applications/{no}/actions")
async def act(no: str, body: ActionIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a = await get_app(db, ctx, no, lock=True, visit=body.action in VISIT_ACTIONS)
    s = await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [a.app_no]))[a.app_no]
    can = describe(a, s, ctx, x)["can"]
    if body.action in VISIT_ACTIONS:
        need_visitor(ctx)
    elif body.action != "COMMENCE":
        need_staff(ctx)
    remark, for_tax = (body.remark or "").strip(), None
    now = utcnow()
    if body.action == "SCHEDULE":
        if not can["schedule"] or not body.inspection_at:
            raise HTTPException(status.HTTP_409_CONFLICT, "A site inspection cannot be set now.")
        a.inspection_at = body.inspection_at.replace(tzinfo=None)
        a.inspector_username, a.inspector_name, a.status = ctx.username, ctx.name, "INSPECTION"
        add_event(a, ctx.name, "INSPECTION_SET", f"Site inspection on {a.inspection_at:%d %b %Y}" + (f". {remark}" if remark else ""))
    elif body.action == "INSPECT":
        if not can["inspect"] or body.checklist is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "The inspection cannot be recorded now.")
        found = await site_visit(db, ctx, a, s, x, body.spot, body.photos, body.site, remark)
        codes = {c["code"] for c in s["checklist"]}
        a.checklist_json = json.dumps({k: bool(v) for k, v in body.checklist.items() if k in codes})
        missing = [c["en"] for c in s["checklist"] if not body.checklist.get(c["code"])]
        a.inspected_at, a.inspection_remark = now, remark or None
        add_event(a, ctx.name, "INSPECTED", ("Site and documents in order" if not missing else f"{len(missing)} not in order: " + "; ".join(missing)) + (f". {found[0].upper() + found[1:]}" if found else ""))
        inside = body.site is not None and body.site.in_limit
        if inside or ("ENCROACH" in codes and not body.checklist.get("ENCROACH")):  # Town Planning clears public land and protected strips (SRS BPM-FR-021)
            areas = [z for z in (await remembered(db, ctx.tenant_id, "BPM", a.app_no) or {}).get("areas", []) if z["effect"] == "NO"]
            what = f"Something stands inside the limit of {areas[0]['name']}" if inside and areas else "Something stands on public land or a drain"
            on = body.encroach_on or ("DRAIN" if a.near_water_body or any(z["group"] == "WATER" for z in areas) else "LAND")
            await refer(db, a, ctx.name, f"{what}, found at the site inspection" + (f": {remark}" if remark else ""), "ENCROACH", on)
    elif body.action == "NOC":
        nocs = loads(a.nocs_json, [])
        hit = next((n for n in nocs if n["code"] == body.noc_code and not n.get("ref")), None)
        ref = (body.noc_ref or "").strip()
        revised = x.request(body.noc_code or "", "REVISED")
        if hit is None and revised is not None and revised.state == "ASKED":  # it covers the revised plan, not the first one
            hit = {"code": revised.code, "en": revised.name}
        else:
            revised = None
        if not can["noc"] or hit is None or not ref:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reference number of the NOC.")
        asked = revised or x.request(hit["code"])
        if asked is not None and asked.state != "RECEIVED":
            asked.state, asked.ref, asked.answered_at = "RECEIVED", ref, now
        hit["ref"], hit["at"] = ref, iso(now)
        a.nocs_json = json.dumps(nocs)
        add_event(a, ctx.name, "NOC_RECEIVED", f"{hit['en']}{' for the revised plan' if revised is not None else ''} received ({ref})")
    elif body.action == "APPROVE":
        if _stopped(a):
            raise HTTPException(status.HTTP_409_CONFLICT, "Town Planning allows no building here. " + "; ".join(_stopped(a)) + ". Reject it, or have the map corrected first.")
        if not can["approve"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "The site was not visited at the plot, so the Commissioner has to approve this." if far_visit(x) is not None and not ctx.chief and not describe(a, s, ctx, x)["waits"]
                                else "The site, documents and every NOC must be in order before approval." + "".join(f" {w}." for w in describe(a, s, ctx, x)["waits"][:3]))
        _issue_permit(a, s, await next_number(db, ctx.tenant_id, "permit"), ctx.name, ctx.tenant_id)
        a.decision_remark = remark or None
        add_event(a, ctx.name, "APPROVED", f"Building permit {a.permit_no} issued, valid until {a.valid_until:%d %b %Y}")
        await after_permit(db, a, s)
    elif body.action == "REJECT":
        if not can["reject"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for rejecting.")
        await close_shortfall(db, a)
        a.status, a.decision_remark = "REJECTED", remark
        add_event(a, ctx.name, "REJECTED", remark, ctx.username)
        await give_back(db, ctx, a, s, f"{a.app_no} was refused")
    elif body.action == "COMMENCE":
        if not can["commence"]:
            waits = start_waits(a, s, x)
            raise HTTPException(status.HTTP_409_CONFLICT, ". ".join(waits) + "." if waits else "The mortgage deed has to be given and checked before work starts." if a.status == "APPROVED" else "Work can be started only on an approved permit.")
        said = await start_work(db, ctx, a, s, x, body.spot, body.photos, body.licence_no, body.signed_by)
        a.commenced_at, a.status = now, "CONSTRUCTION"
        add_event(a, ctx.name, "COMMENCED", said + (f". {remark}" if remark else ""))
    elif body.action == "STAGE":
        stage = describe(a, s, ctx, x)["nextStage"]
        if not can["stage"] or stage is None or not body.measured_sqm:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the area measured on site.")
        await inspect_stage(db, ctx, a, s, x, stage, body.measured_sqm, remark, body.spot, body.photos, body.agency, body.shape)
    elif body.action == "OC":
        for_tax = await issue(db, ctx, a, s, x)  # Property Tax starts or adds to the assessment from it (SRS PTX-FR-002)
    elif body.action == "POSTCHECK":
        if not can["postcheck"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Answer the objections to this permit first." if any(o.state == "OPEN" for o in x.objections) else "This permit has no self-certification to verify.")
        if body.false_word:
            if not remark:
                raise HTTPException(status.HTTP_409_CONFLICT, "Write what was not true.")
            add_event(a, ctx.name, "POST_CHECKED", f"Self-certified plan checked on site: it does not match. {remark}")
            await cancel(db, ctx, a, remark, false_word=True)
        else:
            add_event(a, ctx.name, "POST_CHECKED", "Self-certified plan verified on site: it matches" + (f". {remark}" if remark else ""))
    elif body.action == "REVOKE":
        if not can["revoke"] or not remark:
            raise HTTPException(status.HTTP_409_CONFLICT, "Give the reason for revoking the permit.")
        await cancel(db, ctx, a, remark, body.false_word)
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown action.")
    await db.commit()
    result = await tell_all(db, a, s, ctx)
    if for_tax:
        await open_by_link(db, ctx.tenant_id, ctx.sub_tenant_id, for_tax)
    return result


@router.get("/dashboard")
async def dashboard(ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    s = await settings_of(db, ctx.tenant_id)
    rows = (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id))).scalars().all()
    now = utcnow()
    by_status = Counter(a.status for a in rows)
    limit_days = s["routes"]["singleWindowDays"]
    more = await more_of(db, ctx.tenant_id, [a.app_no for a in rows])
    due = await _last_week(db, ctx.tenant_id, s)
    deemed = [a for a in rows if a.approved_by_name == DEEMED_BY]
    post_checks = [a for a in rows if a.route == "INSTANT" and a.status in ("APPROVED", "CONSTRUCTION") and '"POST_CHECKED"' not in (a.events_json or "")]
    approved = [a for a in rows if a.approved_at]
    sw_days = [(a.approved_at - a.fee_paid_at).total_seconds() / 86400 for a in approved if a.route == "SINGLE_WINDOW" and a.fee_paid_at]
    months, local = [], lambda at: at + BUSINESS_UTC_OFFSET
    for i in range(5, -1, -1):
        y, m = local(now).year, local(now).month - i
        while m <= 0:
            m, y = m + 12, y - 1
        months.append({"month": f"{y}-{m:02d}", "received": sum(1 for a in rows if (local(a.created_at).year, local(a.created_at).month) == (y, m)),
                       "approved": sum(1 for a in approved if (local(a.approved_at).year, local(a.approved_at).month) == (y, m))})
    noc_names = {n["code"]: n["en"] for n in s["nocs"]} | {n["code"]: n["en"] for a in rows for n in loads(a.nocs_json, [])}
    asked = [(a, r) for a in rows if a.status in ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION") for r in more[a.app_no].requests if r.state == "ASKED"]
    stages = [n for a in rows if a.status == "CONSTRUCTION" for n in more[a.app_no].notices if n.state == "WAITING"]
    changes = [c for x in more.values() for c in x.changes if c.state == "OFFICE"]
    rain = (await db.execute(select(BpmRain).where(BpmRain.tenant_id == ctx.tenant_id, BpmRain.state.in_(("ASKED", "CERTIFIED"))))).scalars().all()
    good = [r for r in rain if r.state == "CERTIFIED" and r.valid_to >= now.date()]
    notices = sorted([(more[a.app_no].notice, a) for a in rows if a.status == "CONSTRUCTION" and more[a.app_no].notice], key=lambda n: n[0].due_at)
    owed = sum((penalty_due(a, more[a.app_no]) for a in rows), Decimal("0"))
    paid = sum((Decimal(str(a.fee)) for a in rows if a.fee_paid_at), Decimal("0")) + sum((Decimal(str(a.penalty or 0)) for a in rows), Decimal("0")) - owed
    paid += sum((c.fee for x in more.values() for c in x.changes if c.paid_at), Decimal("0"))
    pending_nocs = Counter(n["code"] for a in rows if a.status not in ("REJECTED", "REVOKED") for n in loads(a.nocs_json, []) if not n.get("ref"))
    deviations = [a for a in rows if any(not x["ok"] for x in loads(a.stages_json, []))]
    return {
        "figures": {
            "total": len(rows), "inProgress": sum(by_status[k] for k in OPEN), "inspections": by_status["INSPECTION"],
            "construction": by_status["APPROVED"] + by_status["CONSTRUCTION"], "ocIssued": by_status["OC_ISSUED"], "due": len(due),
            "deemed": len(deemed), "postChecks": len(post_checks),
            "feesCollected": paid, "penaltiesDue": owed,
            "nocsAsked": len(asked), "nocsLate": sum(1 for _, r in asked if r.due_at < now), "withApplicant": sum(1 for a in rows if a.status in ("SCRUTINY", "INSPECTION") and more[a.app_no].asked),
            "certificates": len(notices), "certificatesLate": sum(1 for c, _ in notices if c.due_at < now), "appeals": sum(1 for a in rows for p in more[a.app_no].appeals if p.state == "FILED"),
            "objections": sum(1 for a in rows for o in more[a.app_no].objections if o.state == "OPEN"), "mortgages": sum(1 for a in rows if more[a.app_no].mortgage and more[a.app_no].mortgage.state == "GIVEN"),
            "stagesWaiting": len(stages), "stagesLate": sum(1 for n in stages if n.due_at < now), "changes": len(changes), "changesLate": sum(1 for c in changes if c.due_at < now), "treesAsked": sum(1 for x in more.values() for t in x.trees if t.state == "ASKED"),
            "rainWaiting": sum(r.state == "ASKED" for r in rain), "rainCertified": len(good), "rechargeM3": round(sum(r.recharge_m3 for r in good), 1),
            "avgDaysSingleWindow": round(sum(sw_days) / len(sw_days), 1) if sw_days else None, "singleWindowDays": limit_days,
        },
        "pipeline": [{"status": k, "count": by_status[k]} for k in ("FEE_DUE", "SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION", "OC_ISSUED")],
        "routes": [{"route": r, "count": sum(1 for a in rows if a.route == r)} for r in ("EXEMPT", "INSTANT", "SINGLE_WINDOW")],
        "nocs": [{"code": k, "en": noc_names.get(k, k), "count": v} for k, v in pending_nocs.most_common()],
        "months": months,
        "due": [describe(a, s, None, more[a.app_no]) for a in due[:5]],
        "deemedList": [describe(a, s, None, more[a.app_no]) for a in sorted(deemed, key=lambda a: a.approved_at, reverse=True)[:5]],
        "upcoming": [describe(a, s, None, more[a.app_no]) for a in sorted([a for a in rows if a.status == "INSPECTION" and not a.inspected_at and a.inspection_at],
                                                     key=lambda a: a.inspection_at)[:5]],
        "certificates": [{"appNo": a.app_no, "projectName": a.project_name, "partName": c.part_name, "state": c.state, "dueAt": iso(c.due_at), "daysLeft": (c.due_at - now).days} for c, a in notices[:5]],
        "deviations": [describe(a, s, None, more[a.app_no]) for a in deviations[:5]],
        "map": [{"appNo": a.app_no, "name": a.project_name, "lat": a.lat, "lng": a.lng, "route": a.route, "status": a.status}
                for a in rows if a.lat and a.lng],
    }


@router.get("/verify/{code}")
async def verify(code: str, db: AsyncSession = Depends(get_read_db)):
    """What the QR on a permit or an occupancy certificate opens: anyone can check it is genuine. No sign-in. The seal here has to be the one on the paper."""
    code = code.strip().upper()
    c = await db.scalar(select(BpmCompletion).where(BpmCompletion.verify_code == code))
    a = await db.scalar(select(BpmApplication).where(BpmApplication.verify_code == code) if c is None else select(BpmApplication).where(BpmApplication.tenant_id == c.tenant_id, BpmApplication.app_no == c.app_no))
    if a is None or not a.permit_no:
        r = await db.scalar(select(BpmRain).where(BpmRain.verify_code == code)) if code else None
        if r is None or not r.certificate_no:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No building permit has this code.")
        return {"rain": {"certificateNo": r.certificate_no, "address": r.address, "holdsM3": r.holds_m3, "rechargeM3": r.recharge_m3, "issuedAt": iso(r.issued_at), "validTo": r.valid_to, "valid": r.state == "CERTIFIED" and r.valid_to >= utcnow().date(),
                         "seal": document_code("RAINWATER", r.certificate_no, f"{r.holds_m3:g}|{r.valid_to}")}}
    return {"permitNo": a.permit_no, "projectName": a.project_name, "address": a.address, "floors": a.floors, "heightM": a.height_m,
            "builtUpSqm": a.built_up_sqm, "status": a.status, "approvedAt": iso(a.approved_at), "validUntil": iso(a.valid_until), "seal": seal_of(a),
            "ocNo": a.oc_no, "valid": a.status in ("APPROVED", "CONSTRUCTION", "OC_ISSUED"),
            "certificate": {"certificateNo": c.certificate_no, "partName": c.part_name, "issuedAt": iso(c.issued_at), "conditions": c.conditions, "areaSqm": c.declared_sqm} if c is not None else None}
