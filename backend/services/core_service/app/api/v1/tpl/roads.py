"""
Widening a road (SRS TPL-FR-005): the line of the road at its planned width against the land parcels, the land each owner gives up, notices and objections,
the owner's choice of development rights or money, the deed, and at the end the road's new width on the map. Nobody measures by eye: the areas come from the
map and are marked approximate until the deed gives the surveyed figure.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, counted, forbidden, not_found, page, paginate, today, utcnow
from app.core.tpl_calc import document_code, inr, metres, road_takes
from app.db.gis_models import GisGeometry
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplHandoff, TplRoadWork, TplTaking, TplTdr
from app.db.tpl_models import TplNotice, TplObjection, TplPlanFeature
from app.schemas.tpl import ActIn, ObjectionIn, RoadWorkIn

from .cases import OWNER, Act, _fields, row
from .common import TplContext, audit, day_te, day_text, get_setting, history, mask_mobile, new_doc_no, note, tell, tpl_context, ward_here, ward_number, wards_of
from .enforce import owner_of
from .forms import ask, option, read
from .handoff import DELIVER, SQM_PER_SQYD, _robot, after_save, hand_over
from .objections import add_objection, objection_counts, objection_dict, open_objections
from .plans import change_road
from .shapes import on_day
from .tdr import area, propose, told
from .uploads import keep_papers, papers_of

router = APIRouter()
W, K = TplRoadWork, TplTaking
WORK_STATES = {"DRAFT": ("Being drawn up", "సిద్ధమవుతోంది"), "NOTIFIED": ("Owners told, open for objections", "యజమానులకు తెలిపారు, అభ్యంతరాల దశ"), "TAKING": ("Land being given", "భూమి తీసుకుంటున్నారు"), "DONE": ("Road widened on the map", "పూర్తయింది"), "DROPPED": ("Dropped", "విరమించారు")}
TAKING_STATES = {"LISTED": ("Listed", "జాబితాలో"), "TOLD": ("Owner to choose", "యజమాని ఎంచుకోవాలి"), "CHOSEN": ("Deed to be made", "దస్తావేజు చేయాలి"), "GIVEN": ("Given", "ఇచ్చారు"), "LEFT_OUT": ("Left out", "తొలగించారు")}
CHOICES = {"TDR": ("Development rights (TDR)", "అభివృద్ధి హక్కులు (TDR)"), "MONEY": ("Money", "డబ్బు")}


# ------------------------------------------------------------------------------------------------
# What the line touches
# ------------------------------------------------------------------------------------------------

async def touched(db: AsyncSession, tenant_id: str, line: Dict[str, Any], width: Optional[float], planned: float) -> List[Dict[str, Any]]:
    """Every parcel the road takes land from at its planned width, the largest part first."""
    wide = geo.strip(line, planned / 2)
    box = geo.shape_bbox(wide)
    G, road = GisGeometry, {"geometry": line, "width_m": width, "planned_width_m": planned}
    out = []
    for g in (await db.execute(select(G).where(G.tenant_id == tenant_id, G.kind == "PARCEL", G.min_lng <= box[2], G.max_lng >= box[0], G.min_lat <= box[3], G.max_lat >= box[1]))).scalars().all():
        deep, size = road_takes(road, g.geometry)
        if size < 0.5:
            continue
        prop = await db.get(PtxProperty, g.ref_id)
        if prop is None or prop.status != "ACTIVE":
            continue
        gap = (prop.measured_setback_ft or 0) * 0.3048
        out.append({"property": prop, "area": round(size, 2), "deep": round(deep, 1), "plot": round(geo.area_m2(g.geometry), 2), "shape": g.geometry, "approximate": bool(g.is_approximate), "hit": prop.property_type != "VACANT_LAND" and deep > gap})
    return sorted(out, key=lambda x: -x["area"])


async def _list_takings(db: AsyncSession, ctx: TplContext, w: TplRoadWork) -> int:
    for k in await takings_of(db, ctx.tenant_id, w.work_no):
        await db.delete(k)
    await db.flush()
    found = await touched(db, ctx.tenant_id, w.geometry, w.width_m, w.planned_width_m)
    for x in found:
        p = x["property"]
        name, mobile, user = await owner_of(db, ctx.tenant_id, p.id)
        db.add(TplTaking(tenant_id=ctx.tenant_id, taking_no=await new_doc_no(db, ctx.tenant_id, "TTK", "taking"), work_no=w.work_no, property_id=p.id, upin=p.upin, owner=name, mobile=mobile, username=user, address=p.address, ward_id=p.ward_id, plot_sqm=x["plot"], area_sqm=x["area"],
                         building_hit=x["hit"], geometry=x["shape"], is_approximate=x["approximate"] or w.is_approximate))
    await db.flush()
    return len(found)


async def takings_of(db: AsyncSession, tenant_id: str, work_no: str) -> List[TplTaking]:
    return list((await db.execute(select(K).where(K.tenant_id == tenant_id, K.work_no == work_no).order_by(K.state == "LEFT_OUT", K.taking_no))).scalars().all())


def _taking_lines(k: TplTaking) -> str:
    return f"{told(k.given_sqm or k.area_sqm)} of {k.upin}"


def taking_dict(k: TplTaking, work: Optional[TplRoadWork] = None, citizen: bool = False) -> Dict[str, Any]:
    out = {"takingNo": k.taking_no, "workNo": k.work_no, "upin": k.upin, "owner": k.owner, "mobile": mask_mobile(k.mobile) if citizen else k.mobile, "address": k.address, "plotSqm": k.plot_sqm, "areaSqm": k.area_sqm, "givenSqm": k.given_sqm, "buildingHit": k.building_hit, "geometry": k.geometry,
           "approximate": k.is_approximate, "state": k.state, "stateText": TAKING_STATES[k.state][0], "stateTextTe": TAKING_STATES[k.state][1], "choice": k.choice, "choiceText": CHOICES[k.choice][0] if k.choice else None, "choiceTextTe": CHOICES[k.choice][1] if k.choice else None, "amount": k.amount,
           "deedNo": k.deed_no, "deedOn": k.deed_on, "tdrNo": k.tdr_no, "note": k.note}
    if work is not None:
        out.update(road=work.name, plannedWidthM=work.planned_width_m, workState=work.state, objectionsUntil=work.objections_until)
    return out


def work_dict(w: TplRoadWork, wards: Dict[str, Any], takings: Sequence[TplTaking] = ()) -> Dict[str, Any]:
    live = [k for k in takings if k.state != "LEFT_OUT"]
    return {"workNo": w.work_no, "name": w.name, "roadKey": w.road_key, "wardNumber": ward_number(wards, w.ward_id), "widthM": w.width_m, "plannedWidthM": w.planned_width_m, "approximate": w.is_approximate, "reason": w.reason, "state": w.state, "stateText": WORK_STATES[w.state][0],
            "stateTextTe": WORK_STATES[w.state][1], "resolutionNo": w.resolution_no, "approvedOn": w.approved_on, "objectionsUntil": w.objections_until, "closedOn": w.closed_on, "plots": len(live), "given": sum(1 for k in live if k.state == "GIVEN"),
            "areaSqm": sum((area(k.given_sqm or k.area_sqm) for k in live), Decimal("0")), "buildings": sum(1 for k in live if k.building_hit)}


async def the_work(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplRoadWork:
    stmt = select(W).where(W.tenant_id == ctx.tenant_id, W.work_no == no.strip().upper())
    w = await db.scalar(stmt.with_for_update() if lock else stmt)
    if w is None:
        raise not_found("This road widening was not found.")
    return w


@router.get("/road-works")
async def list_works(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view")
    base = select(W).where(W.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(W.work_no.ilike(like), W.name.ilike(like), W.reason.ilike(like), W.work_no.in_(select(K.work_no).where(K.tenant_id == ctx.tenant_id, or_(K.upin.ilike(like), K.owner.ilike(like), K.taking_no.ilike(like))))))
    counts = {"all": 0, **{s: 0 for s in WORK_STATES}}
    for s, n in (await db.execute(base.with_only_columns(W.state, func.count()).group_by(W.state))).all():
        counts[s] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(W.state == state.upper()) if state else base).order_by(W.closed_on.is_not(None), W.created_at.desc(), W.work_no.desc()), skip, limit)
    works, per = [w for w, in rows], {}
    for k in (await db.execute(select(K).where(K.tenant_id == ctx.tenant_id, K.work_no.in_([w.work_no for w in works])))).scalars().all():
        per.setdefault(k.work_no, []).append(k)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([work_dict(w, wards, per.get(w.work_no, ())) for w in works], total, skip, limit), "counts": counts}


async def _line(db: AsyncSession, ctx: TplContext, p: RoadWorkIn) -> Dict[str, Any]:
    """The road's line: one on the plan, or one drawn."""
    if p.road_key:
        F = TplPlanFeature
        f = await db.scalar(select(F).where(F.tenant_id == ctx.tenant_id, F.layer == "ROAD", F.feature_key == p.road_key, *on_day(F, today())).limit(1))
        if f is None:
            raise not_found("This road is not in the plan in force.")
        line, width, name, rough = f.geometry, f.width_m, p.name or f.name, f.is_approximate
        if p.geometry is not None:  # only a stretch of it
            if geo.shape_gap_m(p.geometry, f.geometry) > 5 or any(geo.distance_from(f.geometry, x, y) > 25 for x, y in geo.corners(p.geometry)):
                raise bad_request("The stretch drawn does not follow this road.")
            line, rough = p.geometry, True
    elif p.geometry is not None:
        line, width, name, rough = p.geometry, p.width_m, p.name, True
    else:
        raise bad_request("Choose the road, or draw its line on the map.")
    if not name:
        raise bad_request("Give the road a name.")
    if p.planned_width_m <= (width or 0):
        raise bad_request(f"The road is {metres(width)} wide today. Give a larger width.")
    return {"line": line, "width": width, "name": name, "rough": rough}


@router.post("/road-works/preview")
async def preview_work(p: RoadWorkIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What a width would take, before anything is saved."""
    ctx.require("roads.manage")
    x = await _line(db, ctx, p)
    found = await touched(db, ctx.tenant_id, x["line"], x["width"], p.planned_width_m)
    return {"name": x["name"], "widthM": x["width"], "line": x["line"], "strip": geo.strip(x["line"], p.planned_width_m / 2), "plots": [{"upin": t["property"].upin, "areaSqm": t["area"], "deepM": t["deep"], "buildingHit": t["hit"], "geometry": t["shape"], "approximate": t["approximate"]} for t in found],
            "areaSqm": round(sum(t["area"] for t in found), 2), "buildings": sum(1 for t in found if t["hit"])}


@router.post("/road-works", status_code=201)
async def new_work(p: RoadWorkIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("roads.manage")
    x = await _line(db, ctx, p)
    if len(p.reason or "") < 10:
        raise bad_request("Say why the road is to be widened.")
    if p.road_key and await db.scalar(select(W.id).where(W.tenant_id == ctx.tenant_id, W.road_key == p.road_key, W.closed_on.is_(None)).limit(1)) and p.geometry is None:
        raise bad_request("A widening of this road is already open.")
    lng, lat = geo.middle(x["line"])
    w = TplRoadWork(tenant_id=ctx.tenant_id, work_no=await new_doc_no(db, ctx.tenant_id, "TRW", "road-work"), name=x["name"][:200], road_key=p.road_key, ward_id=await ward_here(db, ctx.tenant_id, lat, lng), width_m=x["width"], planned_width_m=p.planned_width_m, geometry=x["line"], is_approximate=x["rough"],
                    reason=p.reason, created_by=ctx.username)
    db.add(w)
    await db.flush()
    n = await _list_takings(db, ctx, w)
    note(db, ctx, "ROAD", w.work_no, f"Drawn up: from {metres(w.width_m) if w.width_m else 'an unknown width'} to {metres(w.planned_width_m)}, {counted(n, 'plot')} touched")
    audit(db, ctx, "ROAD_WORK_OPENED", "road", w.work_no, None, {"plannedWidthM": w.planned_width_m, "plots": n})
    await db.commit()
    return {"workNo": w.work_no, "message": f"{w.work_no} opened. {n} {'plot gives' if n == 1 else 'plots give'} up land."}


# ------------------------------------------------------------------------------------------------
# Steps of the work
# ------------------------------------------------------------------------------------------------

async def _recount(db: AsyncSession, ctx: TplContext, w: TplRoadWork, _: Dict[str, Any]) -> str:
    n = await _list_takings(db, ctx, w)
    return f"Listed again from today's map: {counted(n, 'plot')}."


async def _approve(db: AsyncSession, ctx: TplContext, w: TplRoadWork, v: Dict[str, Any]) -> str:
    days = int((await get_setting(db, ctx.tenant_id, "objections"))["days"])
    w.state, w.approved_by, w.approved_on, w.resolution_no, w.objections_until = "NOTIFIED", ctx.username, today(), v["resolutionNo"], today() + datetime.timedelta(days=days)
    await change_road(db, ctx, w, planned=w.planned_width_m, resolution_no=v["resolutionNo"], resolution_on=v["resolutionOn"], title=f"{w.name} to be {metres(w.planned_width_m)} wide")
    ctx.extra["forget"] = True
    told_ = 0
    for k in await takings_of(db, ctx.tenant_id, w.work_no):
        if k.state != "LISTED":
            continue
        k.state = "TOLD"
        n = TplNotice(tenant_id=ctx.tenant_id, notice_no=await new_doc_no(db, ctx.tenant_id, "TNT", "notice"), ref_type="ROAD", ref_no=k.taking_no, code="ROAD", title="Notice of land needed for a road", text=(
            f"{w.name} is to be {metres(w.planned_width_m)} wide by resolution {w.resolution_no}. About {told(k.area_sqm)} of your plot {k.upin} is needed" + (", and a part of the building stands on it" if k.building_hit else "") + f". You may object until {day_text(w.objections_until)}, and choose "
            "development rights or money for the land."), answer_days=days, code_check="-", issued_by=ctx.username, issued_on=today(), answer_by=w.objections_until)
        n.code_check = document_code("NOTICE", n.notice_no, n.issued_on.isoformat())
        db.add(n)
        told_ += 1
        await tell(db, ctx.tenant_id, k.mobile, "ROAD_NOTICE", f"{w.name} is to be widened. About {told(k.area_sqm)} of {k.upin} is needed. Object by {day_text(w.objections_until)}. Notice {n.notice_no}, code {n.code_check}.",
                   f"{w.name} వెడల్పు చేస్తున్నారు. మీ {k.upin} నుండి సుమారు {area(k.area_sqm):,.2f} చ.మీ. అవసరం. {day_te(w.objections_until)} లోపు అభ్యంతరం తెలపండి. నోటీసు {n.notice_no}.", ref=("ROAD", w.work_no))
    note(db, ctx, "ROAD", w.work_no, f"Approved by resolution {w.resolution_no}. {told_} owners told, objections until {day_text(w.objections_until)}")
    return f"Approved. Notices are ready for {told_} owners."


async def _until(db: AsyncSession, ctx: TplContext, w: TplRoadWork) -> Optional[str]:
    if w.objections_until and today() <= w.objections_until:
        return f"Owners may object until {day_text(w.objections_until)}."
    n = await open_objections(db, ctx.tenant_id, "ROAD", w.work_no)
    return f"{n} {'objection is' if n == 1 else 'objections are'} not answered yet." if n else None


async def _begin(db: AsyncSession, ctx: TplContext, w: TplRoadWork, _: Dict[str, Any]) -> str:
    w.state = "TAKING"
    note(db, ctx, "ROAD", w.work_no, "Objections are answered. Land is taken by deed from now on")
    return "Deeds can be recorded now."


async def _not_all(db: AsyncSession, ctx: TplContext, w: TplRoadWork) -> Optional[str]:
    rows = [k for k in await takings_of(db, ctx.tenant_id, w.work_no) if k.state != "LEFT_OUT"]
    n = sum(1 for k in rows if k.state != "GIVEN")
    if n:
        return f"{n} {'plot has' if n == 1 else 'plots have'} not given the land yet."
    waiting = len([k for k in rows if k.choice == "TDR" and not await _issued(db, k)])
    return f"{waiting} {'certificate' if waiting == 1 else 'certificates'} of development rights must be issued first." if waiting else None


async def _issued(db: AsyncSession, k: TplTaking) -> bool:
    return bool(k.tdr_no and await db.scalar(select(TplTdr.id).where(TplTdr.tenant_id == k.tenant_id, TplTdr.tdr_no == k.tdr_no, TplTdr.state.in_(("ACTIVE", "USED", "STOPPED")))))


async def _finish(db: AsyncSession, ctx: TplContext, w: TplRoadWork, v: Dict[str, Any]) -> str:
    w.state, w.closed_on = "DONE", today()
    await change_road(db, ctx, w, width=w.planned_width_m, resolution_no=w.resolution_no, resolution_on=w.approved_on, title=f"{w.name} is now {metres(w.planned_width_m)} wide")
    ctx.extra["forget"] = True
    await hand_over(db, ctx, "ENG", "ROAD", w.work_no, f"{w.name}: {metres(w.planned_width_m)} wide from {day_text(today())}", ward_id=w.ward_id, details={"widthM": w.planned_width_m, "roadKey": w.road_key})
    note(db, ctx, "ROAD", w.work_no, f"Done. The map shows the road {metres(w.planned_width_m)} wide")
    return f"Done. The map now shows {w.name} {metres(w.planned_width_m)} wide."


async def _drop(db: AsyncSession, ctx: TplContext, w: TplRoadWork, v: Dict[str, Any]) -> str:
    was, w.state, w.closed_on = w.state, "DROPPED", today()
    if was == "NOTIFIED":
        await change_road(db, ctx, w, planned=0, resolution_no=w.resolution_no, resolution_on=w.approved_on, title=f"{w.name} is not to be widened")
        ctx.extra["forget"] = True
    for k in await takings_of(db, ctx.tenant_id, w.work_no):
        if k.state in ("TOLD", "CHOSEN"):
            await tell(db, ctx.tenant_id, k.mobile, "ROAD_DROPPED", f"{w.name} is not being widened. No land of {k.upin} is needed.", f"{w.name} వెడల్పు చేయడం లేదు. మీ {k.upin} భూమి అవసరం లేదు.", ref=("ROAD", w.work_no))
        k.state, k.note = "LEFT_OUT", "The widening was dropped"
    note(db, ctx, "ROAD", w.work_no, f"Dropped: {v['reason']}")
    return "Dropped."


WORK_ACTS = [
    Act("APPROVE", "Approve and tell the owners", ("DRAFT",), "roads.approve", _approve, (ask("resolutionNo", "Council resolution number", min=2, max=80), ask("resolutionOn", "Date of the resolution", "date", max="today")), "main", intro="The planned width goes on the map, and every owner on the list gets a notice."),
    Act("RECOUNT", "List the plots again", ("DRAFT",), "roads.manage", _recount, (), intro="Reads today's land parcels again. The present list is replaced."),
    Act("BEGIN", "Start taking the land", ("NOTIFIED",), "roads.manage", _begin, (), "main", locked=_until),
    Act("FINISH", "Finish and put it on the map", ("TAKING",), "roads.manage", _finish, (), "main", locked=_not_all, intro="The road's new width counts from today for every plot check and permission."),
    Act("DROP", "Drop the widening", ("DRAFT", "NOTIFIED"), "roads.approve", _drop, (ask("reason", "Why", "long", min=10, max=1000),), "danger"),
]


# ------------------------------------------------------------------------------------------------
# Steps of one plot
# ------------------------------------------------------------------------------------------------

async def _offer(db: AsyncSession, ctx: TplContext, k: TplTaking) -> List[Dict[str, Any]]:
    times = (await get_setting(db, ctx.tenant_id, "tdr"))["times"]["ROAD"]
    rights = told(area(k.area_sqm) * Decimal(str(times)))
    return [ask("choice", "What you want for the land" if ctx.is_citizen else "What the owner chose", "choice", te="భూమికి బదులుగా ఏమి కావాలి", options=[option("TDR", *CHOICES["TDR"], help=f"About {rights} of extra building area, {times:g} times the land. Use it, or sell it."), option("MONEY", *CHOICES["MONEY"], help="Paid by the city after the deed.")],
                value=k.choice), *([] if ctx.is_citizen else [ask("letter", "The owner's letter", "files", optional=True)])]


async def _choose(db: AsyncSession, ctx: TplContext, k: TplTaking, v: Dict[str, Any]) -> str:
    k.state, k.choice, k.choice_at = "CHOSEN", v["choice"], utcnow()
    keep_papers(db, ctx, "ROAD", k.work_no, v.get("letter"), "LETTER", f"Choice of {k.owner or k.upin}")
    note(db, ctx, "ROAD", k.work_no, f"{k.upin}: the owner chose {CHOICES[k.choice][0][0].lower() + CHOICES[k.choice][0][1:]}", public=False)
    return "Your choice is with the planning office. They will ask you to sign the deed." if ctx.is_citizen else "Recorded."


async def _deed_asks(db: AsyncSession, ctx: TplContext, k: TplTaking) -> List[Dict[str, Any]]:
    out = [ask("givenSqm", "Land given, as in the deed (sq m)", "number", min=0.01, max=float(k.plot_sqm or 1_000_000), value=float(k.area_sqm)), ask("deedNo", "Registered deed number", min=3, max=80), ask("deedOn", "Registered on", "date", max="today"), ask("papers", "The deed", "files")]
    return out + ([ask("landValue", "Value of the land for 1 sq m (₹)", "money", min=1, max=10_000_000, hint="From the registration department's list")] if k.choice == "TDR" else [ask("amount", "Money awarded (₹)", "money", min=1, max=1_000_000_000)])


async def _give(db: AsyncSession, ctx: TplContext, k: TplTaking, v: Dict[str, Any]) -> str:
    w = await the_work(db, ctx, k.work_no)
    k.state, k.given_sqm, k.deed_no, k.deed_on, k.is_approximate = "GIVEN", area(v["givenSqm"]), v["deedNo"], v["deedOn"], False
    keep_papers(db, ctx, "ROAD", k.work_no, v.get("papers"), "DEED", f"Deed {v['deedNo']} for {k.upin}")
    if k.choice == "TDR":
        t = await propose(db, ctx, holder=k.owner or k.upin, mobile=k.mobile, username=k.username, why="ROAD", land=k.given_sqm, value=v["landValue"], ward_id=k.ward_id, from_no=k.taking_no, text=f"{w.name}, deed {k.deed_no}")
        k.tdr_no = t.tdr_no
        said = f"Recorded. {t.tdr_no} for {told(t.rights_sqm)} waits for the Commissioner."
    else:
        k.amount = v["amount"]
        await _to_tax(db, ctx, k)
        said = f"Recorded. {inr(k.amount)} is to be paid to the owner."
    note(db, ctx, "ROAD", k.work_no, f"{k.upin} gave {told(k.given_sqm)} by deed {k.deed_no}")
    return said


async def _to_tax(db: AsyncSession, ctx: TplContext, k: TplTaking) -> None:
    await hand_over(db, ctx, "PTX", "ROAD", k.taking_no, f"{_taking_lines(k)} given for a road", ward_id=k.ward_id)


async def rights_decided(db: AsyncSession, ctx: TplContext, k: TplTaking, t: TplTdr) -> None:
    """The Commissioner issued the certificate, so Property Tax can record the land as given; or refused it, and the owner chooses again."""
    if t.state == "ACTIVE":
        await _to_tax(db, ctx, k)
        return
    k.state, k.tdr_no, k.given_sqm, k.deed_no, k.deed_on = "CHOSEN", None, None, None, None
    note(db, ctx, "ROAD", k.work_no, f"{k.upin}: {t.tdr_no} was refused, so the deed has to be looked at again", public=False)


async def _money_paid(db: AsyncSession, ctx: TplContext, k: TplTaking, v: Dict[str, Any]) -> str:
    k.note = f"Paid by {v['reference']} on {day_text(v['on'])}"
    note(db, ctx, "ROAD", k.work_no, f"{k.upin}: {inr(k.amount)} paid by {v['reference']}")
    await tell(db, ctx.tenant_id, k.mobile, "ROAD_PAID", f"{inr(k.amount)} is paid for the land you gave from {k.upin}: {v['reference']}.", f"మీ {k.upin} నుండి ఇచ్చిన భూమికి {inr(k.amount)} చెల్లించారు: {v['reference']}.", ref=("ROAD", k.work_no))
    return "Recorded."


async def _owes_money(db: AsyncSession, ctx: TplContext, k: TplTaking) -> bool:
    return k.choice == "MONEY" and not k.note


async def _leave(db: AsyncSession, ctx: TplContext, k: TplTaking, v: Dict[str, Any]) -> str:
    was, k.state, k.note = k.state, "LEFT_OUT", v["reason"]
    if was != "LISTED":
        await tell(db, ctx.tenant_id, k.mobile, "ROAD_LEFT_OUT", f"No land of {k.upin} is needed for the road any more.", f"మీ {k.upin} భూమి ఇక రోడ్డుకు అవసరం లేదు.", ref=("ROAD", k.work_no))
    note(db, ctx, "ROAD", k.work_no, f"{k.upin} left out: {v['reason']}", public=False)
    return "Left out."


async def _owner_known(db: AsyncSession, ctx: TplContext, k: TplTaking) -> Optional[str]:
    w = await the_work(db, ctx, k.work_no)
    return "The objections have to be answered first." if w.state != "TAKING" else None


TAKING_ACTS = [
    Act("CHOOSE", "Choose rights or money", ("TOLD", "CHOSEN"), OWNER, _choose, _offer, "main", te="హక్కులు లేదా డబ్బు ఎంచుకోండి"), Act("GIVE", "Record the deed", ("CHOSEN",), "roads.manage", _give, _deed_asks, "main", locked=_owner_known),
    Act("PAID", "Record the payment", ("GIVEN",), "roads.manage", _money_paid, (ask("reference", "Finance voucher or payment number", min=3, max=80), ask("on", "Paid on", "date", max="today", value="today")), "main", show=_owes_money),
    Act("LEAVE_OUT", "Leave this plot out", ("LISTED", "TOLD", "CHOSEN"), "roads.manage", _leave, (ask("reason", "Why", "long", min=5, max=500),), "danger"),
]


def _may(ctx: TplContext, a: Act, obj: Any) -> bool:
    if a.who == OWNER:  # the owner, or the office with the owner's letter
        return (ctx.is_citizen and obj.username == ctx.username) or ctx.can("roads.manage")
    return ctx.can(a.who)


async def acts_for(db: AsyncSession, ctx: TplContext, acts: Sequence[Act], obj: Any) -> List[Dict[str, Any]]:
    out = []
    for a in acts:
        if obj.state not in a.states or not _may(ctx, a, obj) or (a.show and not await a.show(db, ctx, obj)):
            continue
        why = await a.locked(db, ctx, obj) if a.locked else None
        out.append({"code": a.code, "label": a.label, "labelTe": a.te, "tone": a.tone, "locked": why, "intro": a.intro, "fields": [] if why else await _fields(db, ctx, a.fields, obj)})
    return out


async def _take_step(db: AsyncSession, ctx: TplContext, acts: Sequence[Act], obj: Any, code: str, p: ActIn, what: str, no: str) -> Dict[str, Any]:
    a = next((a for a in acts if a.code == code.upper()), None)
    if a is None:
        raise not_found("This step is not known.")
    if obj.state not in a.states or (a.show and not await a.show(db, ctx, obj)):
        raise bad_request("This step is not open now. Someone may have moved it on: open the page again.")
    if not _may(ctx, a, obj):
        raise forbidden("Your role does not allow this step.")
    why = await a.locked(db, ctx, obj) if a.locked else None
    if why:
        raise bad_request(why)
    was = obj.state
    said = await a.run(db, ctx, obj, read(await _fields(db, ctx, a.fields, obj), p.values, ctx.tenant_id))
    audit(db, ctx, f"ROAD_{a.code}", what, no, {"state": was}, {"state": obj.state})
    state = obj.state
    await db.commit()
    await after_save(db, ctx)
    return {"state": state, "message": said}


@router.get("/road-works/{work_no}")
async def one_work(work_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view")
    w = await the_work(db, ctx, work_no)
    takings = await takings_of(db, ctx.tenant_id, w.work_no)
    O = TplObjection
    said = (await db.execute(select(O).where(O.tenant_id == ctx.tenant_id, O.ref_type == "ROAD", O.ref_no == w.work_no).order_by(O.state != "OPEN", O.created_at.desc()))).scalars().all()
    notices = {n.ref_no: n for n in (await db.execute(select(TplNotice).where(TplNotice.tenant_id == ctx.tenant_id, TplNotice.ref_type == "ROAD", TplNotice.ref_no.in_([k.taking_no for k in takings])))).scalars().all()}
    return {**work_dict(w, await wards_of(db, ctx.tenant_id), takings), "line": w.geometry, "strip": geo.strip(w.geometry, w.planned_width_m / 2), "today": geo.strip(w.geometry, w.width_m / 2) if w.width_m else None,
            "steps": [{"code": s, "label": WORK_STATES[s][0], "labelTe": WORK_STATES[s][1], "done": list(WORK_STATES).index(w.state) > i or w.state == "DONE", "now": s == w.state and w.state != "DONE"} for i, s in enumerate(["DRAFT", "NOTIFIED", "TAKING", "DONE"])] if w.state != "DROPPED" else [],
            "takings": [{**taking_dict(k), "noticeNo": notices[k.taking_no].notice_no if k.taking_no in notices else None, "actions": await acts_for(db, ctx, TAKING_ACTS, k)} for k in takings], "objections": [objection_dict(o) for o in said],
            "objectionCount": (await objection_counts(db, ctx.tenant_id, "ROAD", [w.work_no]))[w.work_no], "papers": await papers_of(db, ctx.tenant_id, "ROAD", w.work_no), "actions": await acts_for(db, ctx, WORK_ACTS, w), "history": await history(db, ctx.tenant_id, "ROAD", w.work_no)}


@router.post("/road-works/{work_no}/act/{code}")
async def act_on_work(work_no: str, code: str, p: ActIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("roads.manage", "roads.approve")
    w = await the_work(db, ctx, work_no, lock=True)
    return await _take_step(db, ctx, WORK_ACTS, w, code, p, "road", w.work_no)


async def _taking(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplTaking:
    stmt = select(K).where(K.tenant_id == ctx.tenant_id, K.taking_no == no.strip().upper())
    k = await db.scalar(stmt.with_for_update() if lock else stmt)
    if k is None or (ctx.is_citizen and k.username != ctx.username):
        raise not_found("This was not found.")
    return k


@router.post("/takings/{taking_no}/act/{code}")
async def act_on_taking(taking_no: str, code: str, p: ActIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("roads.manage", "portal.use")
    k = await _taking(db, ctx, taking_no, lock=True)
    return await _take_step(db, ctx, TAKING_ACTS, k, code, p, "taking", k.taking_no)


@router.get("/my-land")
async def my_land(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Land of this person a road needs, with what they may do about it."""
    ctx.require("portal.use")
    rows = (await db.execute(select(K, W).join(W, (W.work_no == K.work_no) & (W.tenant_id == K.tenant_id)).where(K.tenant_id == ctx.tenant_id, K.username == ctx.username, K.state.not_in(("LISTED", "LEFT_OUT"))).order_by(K.created_at.desc()))).all()
    return [{**taking_dict(k, w, ctx.is_citizen), "strip": geo.strip(w.geometry, w.planned_width_m / 2), "canObject": w.state == "NOTIFIED" and bool(w.objections_until and today() <= w.objections_until), "actions": await acts_for(db, ctx, TAKING_ACTS, k)} for k, w in rows]


@router.get("/takings/{taking_no}/paper")
async def taking_paper(taking_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The notice to the owner, to print."""
    ctx.require("plans.view", "portal.use")
    k = await _taking(db, ctx, taking_no)
    n = await db.scalar(select(TplNotice).where(TplNotice.tenant_id == ctx.tenant_id, TplNotice.ref_type == "ROAD", TplNotice.ref_no == k.taking_no).order_by(TplNotice.created_at.desc()).limit(1))
    if n is None:
        raise bad_request("There is nothing to print yet.")
    w = await the_work(db, ctx, k.work_no)
    return {"documentNo": n.notice_no, "code": n.code_check, "issuedOn": n.issued_on, "validUntil": None, "caseNo": w.work_no, "person": k.owner, "firm": None, "address": k.address, "wardNumber": ward_number(await wards_of(db, ctx.tenant_id), k.ward_id), "surveyNo": None, "upin": k.upin, "areaSqm": k.plot_sqm,
            "plot": k.geometry, "title": n.title, "titleTe": "రోడ్డుకు భూమి అవసరమని నోటీసు", "says": n.text, "rows": [row("Road", w.name, "రోడ్డు"), row("Width today", metres(w.width_m) if w.width_m else None, "ప్రస్తుత వెడల్పు"), row("Planned width", metres(w.planned_width_m), "ప్రణాళిక వెడల్పు"),
                                                                                                                                row("Land needed", f"About {told(k.area_sqm)}", "అవసరమైన భూమి"), row("Object until", day_text(w.objections_until), "అభ్యంతరాల గడువు")],
            "signedBy": n.issued_by, "notes": ["The area is read from the map. The deed gives the surveyed figure.", "You may answer at the planning office, or online if the property is in your sign-in."]}


# ------------------------------------------------------------------------------------------------
# Objections, and Property Tax
# ------------------------------------------------------------------------------------------------

@router.post("/road-works/{work_no}/object", status_code=201)
async def object_to_road(work_no: str, p: ObjectionIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("portal.use", "plans.manage")
    w = await the_work(db, ctx, work_no)
    if w.state != "NOTIFIED":
        raise bad_request("This is not open for objections.")
    o = await add_objection(db, ctx, "ROAD", w.work_no, w.objections_until, p, f"the widening of {w.name}")
    await db.commit()
    return {"objectionNo": o.objection_no, "message": f"Objection {o.objection_no} received."}


async def open_roads(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    """Roads to be widened that people may object to now, in the shape of a draft plan. No owner's name is shown."""
    out, O = [], TplObjection
    for w in (await db.execute(select(W).where(W.tenant_id == ctx.tenant_id, W.state == "NOTIFIED", W.objections_until >= today()).order_by(W.objections_until))).scalars().all():
        mine = (await db.execute(select(O).where(O.tenant_id == ctx.tenant_id, O.ref_no == w.work_no, O.username == ctx.username).order_by(O.created_at.desc()))).scalars().all() if ctx.is_citizen else []
        n = sum(1 for k in await takings_of(db, ctx.tenant_id, w.work_no) if k.state != "LEFT_OUT")
        out.append({"refType": "ROAD", "planNo": w.work_no, "name": f"{w.name} to be {metres(w.planned_width_m)} wide", "nameTe": f"{w.name}: {w.planned_width_m:g} మీ. వెడల్పు", "kind": "ROAD", "state": "OBJECTIONS", "about": f"{w.reason} {counted(n, 'plot')} give up land along it.", "aboutTe": None,
                    "publishedOn": w.approved_on, "objectionsUntil": w.objections_until, "pieces": 1, "papers": [], "mine": [objection_dict(o) for o in mine],
                    "features": [{"id": w.work_no, "layer": "ROAD", "key": w.work_no, "name": w.name, "kind": None, "kindName": None, "widthM": w.width_m, "plannedWidthM": w.planned_width_m, "change": f"From {metres(w.width_m) if w.width_m else 'an unknown width'} to {metres(w.planned_width_m)}",
                                  "changeTe": f"{w.planned_width_m:g} మీ. వెడల్పునకు", "geometry": w.geometry, "approximate": w.is_approximate}]})
    return out


async def _tell_property_tax(db: AsyncSession, ctx: TplContext, h: TplHandoff) -> str:
    """The land given leaves the site area Property Tax charges on."""
    from app.api.v1.ptx.setbacks import record_surrender
    from app.db.ptx_dispute_models import PtxSurrender
    from app.schemas.ptx_disputes import SurrenderIn
    k = await db.scalar(select(K).where(K.tenant_id == ctx.tenant_id, K.taking_no == h.ref_no))
    ref = k.tdr_no or k.taking_no
    done = await db.scalar(select(PtxSurrender).where(PtxSurrender.tenant_id == ctx.tenant_id, PtxSurrender.reference_no == ref))
    if done is not None:
        return f"recorded as {done.surrender_no}"
    w = await the_work(db, ctx, k.work_no)
    papers = [p["ref"] for p in await papers_of(db, ctx.tenant_id, "ROAD", k.work_no) if p["title"] == f"Deed {k.deed_no} for {k.upin}"]
    s = await record_surrender(SurrenderIn(upin=k.upin, road_name=w.name[:150], area_sqyd=(Decimal(str(k.given_sqm)) / Decimal(str(SQM_PER_SQYD))).quantize(Decimal("0.01")), surrendered_on=k.deed_on, compensation="TDR" if k.choice == "TDR" else "CASH", reference_no=ref, documents=papers[:10] or [k.deed_no]),
                               _robot(ctx.tenant_id), db)
    return f"recorded as {s['surrenderNo']}"


DELIVER[("PTX", "ROAD")] = _tell_property_tax
