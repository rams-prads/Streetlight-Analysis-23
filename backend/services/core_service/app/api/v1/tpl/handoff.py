"""
What planning sends to other modules (SRS I-37, I-28, I-38, I-17): plots, splits, joined plots, towers and door numbers to Property Tax, open spaces to
Parks and Municipal Property. Each is kept as a row, so it is sent once, its answer has a place, and one that could not be taken is tried again.

A row is written with the decision it follows and delivered after that decision is saved: a problem in the other module never undoes a permission.
"""
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, counted, dumps, loads, not_found, page, paginate, today, utcnow
from app.db.ptx_models import PtxApplication, PtxProperty
from app.db.session import AsyncSessionLocal, get_read_db, get_write_db
from app.db.tpl_land_models import TplHandoff, TplPlot
from app.db.tpl_models import TplCase

from .common import TplContext, audit, get_setting, note, system_context, tpl_context, ward_number, wards_of

logger = logging.getLogger(__name__)
router = APIRouter()
H = TplHandoff
SQM_PER_SQYD = 0.83612736
SQFT_PER_SQM = 10.7639
MODULES = {"PTX": ("Property Tax", "I-37"), "PRK": ("Parks", "I-38"), "MPM": ("Municipal Property", "I-38"), "ENG": ("Engineering", "I-32"), "LGL": ("Legal Cases", "I-17"), "UCH": ("User Charges", "I-37"), "TRL": ("Trade Licences", None), "BPM": ("Building Permissions", "I-01")}
LINKS = {("PTX", "SETBACK"): "I-28", ("PTX", "DUES"): "I-28"}  # where one module has more than one link
KINDS = {"PLOTS": "New plots", "SPLIT": "Split plot", "MERGE": "Joined plots", "TOWER": "Rooftop tower", "DOOR": "Door numbers", "SETBACK": "Setback answer", "OPEN_SPACE": "Open spaces", "LEGAL": "Case for court", "ROAD": "Widened road", "VENDOR": "Street vendor", "DUES": "Enforcement cost", "RIGHTS": "Development rights", "STATUS": "Regularised building"}
STATE_TEXT = {"SENT": "To be taken", "DONE": "Taken", "WAITING": "Waiting for the module"}

#: (module, kind) -> deliver(db, ctx, row) returning what the other module did. It may save as it goes; what is done is kept in the row's details.
DELIVER: Dict[Tuple[str, str], Callable[[AsyncSession, TplContext, TplHandoff], Awaitable[str]]] = {}


async def hand_over(db: AsyncSession, ctx: TplContext, module: str, kind: str, ref_no: str, title: str, *, case_no: Optional[str] = None, ward_id: Optional[str] = None, details: Optional[Dict[str, Any]] = None) -> TplHandoff:
    """Notes something for another module, once. A module that does not exist yet finds it waiting."""
    await db.flush()
    row = await db.scalar(select(H).where(H.tenant_id == ctx.tenant_id, H.module == module, H.kind == kind, H.ref_no == ref_no))
    if row is not None:
        return row
    known = (module, kind) in DELIVER
    row = TplHandoff(tenant_id=ctx.tenant_id, module=module, kind=kind, ref_no=ref_no, case_no=case_no, title=title[:300], ward_id=ward_id, details_json=dumps(details or {}), state="SENT" if known else "WAITING")
    db.add(row)
    await db.flush()
    if known:
        ctx.extra.setdefault("later", []).append(row.id)
    return row


async def run_later(db: AsyncSession, ctx: TplContext) -> None:
    """Delivers what this request handed over, once its own work is saved. In a session of its own: a delivery that fails is undone there, and what the request
    still has to show (a receipt, a case) is left alone."""
    waiting = ctx.extra.pop("later", [])
    if waiting:
        async with AsyncSessionLocal() as own:
            for row_id in waiting:
                await deliver(own, ctx.tenant_id, row_id)


async def after_save(db: AsyncSession, ctx: TplContext) -> None:
    """What waits until the work of a request is saved: the map's old pictures are dropped and other modules are told."""
    if ctx.extra.pop("forget", False):
        from .plans import forget_shapes
        await forget_shapes(ctx.tenant_id)
    await run_later(db, ctx)


async def deliver(db: AsyncSession, tenant_id: str, row_id: str) -> bool:
    ctx = system_context(tenant_id, "town-planning-link")
    row = await db.scalar(select(H).where(H.id == row_id, H.tenant_id == tenant_id).with_for_update())
    run = DELIVER.get((row.module, row.kind)) if row else None
    if run is None or row.state != "SENT":
        return False
    name, link = MODULES[row.module]
    link = LINKS.get((row.module, row.kind), link)
    if link and not (await get_setting(db, tenant_id, "integrationLinks")).get(link, {}).get("enabled"):
        row.result = f"The link to {name} is switched off in Settings."
        await db.commit()
        return False
    problem = None
    try:
        said = await run(db, ctx, row)
        row.state, row.result, row.done_by, row.done_at = "DONE", said, ctx.username, utcnow()
        if row.case_no:
            note(db, ctx, "CASE", row.case_no, f"{name}: {said}", public=False)
        await db.commit()
        return True
    except HTTPException as exc:
        problem = str(exc.detail)
    except Exception:
        logger.exception("Town Planning could not hand %s %s to %s", row.kind, row.ref_no, name)
        problem = "Something went wrong. Try again, and tell support if it goes on."
    await db.rollback()
    row = await db.get(H, row_id, populate_existing=True)
    row.result = f"{name} could not take it: {problem}"
    await db.commit()
    return False


async def remember(db: AsyncSession, row: TplHandoff, **more: Any) -> None:
    """Keeps what is already done, so that trying again goes on from there."""
    row.details_json = dumps({**loads(row.details_json, {}), **more})
    await db.commit()


# ------------------------------------------------------------------------------------------------
# To Property Tax
# ------------------------------------------------------------------------------------------------

def _robot(tenant_id: str) -> Any:
    from app.api.v1.ptx.common import PtxContext
    return PtxContext(tenant_id=tenant_id, sub_tenant_id=None, user={}, username="town-planning-link", roles={"super_admin"}, ip=None)


def _part(plot: TplPlot, case: TplCase, name: str) -> Dict[str, Any]:
    lng, lat = geo.middle(plot.geometry) if plot.geometry else (case.longitude, case.latitude)
    return {"propertyType": "VACANT_LAND", "wardId": case.ward_id, "address": f"Plot {plot.plot_no}, {name}"[:300], "latitude": lat, "longitude": lng, "siteAreaSqyd": round(float(plot.area_sqm) / SQM_PER_SQYD, 2), "outline": plot.geometry}


async def _case(db: AsyncSession, tenant_id: str, case_no: str) -> TplCase:
    return await db.scalar(select(TplCase).where(TplCase.tenant_id == tenant_id, TplCase.case_no == case_no))


async def plots_of(db: AsyncSession, tenant_id: str, case_no: str, kind: Optional[str] = None) -> List[TplPlot]:
    stmt = select(TplPlot).where(TplPlot.tenant_id == tenant_id, TplPlot.case_no == case_no)
    if kind:
        stmt = stmt.where(TplPlot.kind == kind)
    rows = list((await db.execute(stmt)).scalars().all())
    return sorted(rows, key=lambda p: (["PLOT", "OPEN_SPACE", "AMENITY", "UTILITY", "ROAD"].index(p.kind), len(p.plot_no), p.plot_no))


async def _file(db: AsyncSession, tenant_id: str, case: TplCase, app_type: str, **what: Any) -> str:
    """Opens an application in Property Tax by its own door, so that all its checks apply. It saves by itself."""
    from app.api.v1.ptx.cases import file_case
    from app.schemas.ptx import ApplicationCreate
    said = await file_case(ApplicationCreate.model_validate({"appType": app_type, "channel": "COUNTER", "consent": True, "applicantName": case.person or case.firm or "Owner", "mobileNumber": case.mobile, "reason": f"Town Planning {case.document_no or case.case_no}", **what}),
                           _robot(tenant_id), db)
    return said["applicationNo"]


async def _built(db: AsyncSession, tenant_id: str, upins: List[str]) -> Optional[str]:
    return await db.scalar(select(PtxProperty.upin).where(PtxProperty.tenant_id == tenant_id, PtxProperty.upin.in_(upins), PtxProperty.property_type != "VACANT_LAND").limit(1))


async def _split(db: AsyncSession, ctx: TplContext, row: TplHandoff) -> str:
    """A property cut into plots: Property Tax opens a sub-division with every part's outline, size and address filled in."""
    case, d = await _case(db, ctx.tenant_id, row.case_no), loads(row.details_json, {})
    upin, plots = d["upin"], await plots_of(db, ctx.tenant_id, case.case_no, "PLOT")
    if await _built(db, ctx.tenant_id, [upin]):
        raise bad_request(f"{upin} has a building. Property Tax opens the split itself and says which floors go with which part.")
    now = utcnow()
    no = await _file(db, ctx.tenant_id, case, "SUBDIVISION", upin=upin, parts=[{"property": _part(p, case, d.get("name") or case.address or upin)} for p in plots])
    for p in plots:
        p.sent_at = now
    row.details_json = dumps({**d, "apps": [no]})
    return f"sub-division {no} opened for {counted(len(plots), 'plot')}"


async def _merge(db: AsyncSession, ctx: TplContext, row: TplHandoff) -> str:
    case, d = await _case(db, ctx.tenant_id, row.case_no), loads(row.details_json, {})
    plot = (await plots_of(db, ctx.tenant_id, case.case_no, "PLOT"))[0]
    if await _built(db, ctx.tenant_id, d["upins"]):
        raise bad_request("One of the plots has a building. Property Tax opens the joining itself and enters the floors.")
    part = _part(plot, case, "")
    no = await _file(db, ctx.tenant_id, case, "AMALGAMATION", upins=d["upins"], property={**part, "address": case.address or f"Joined plots {', '.join(d['upins'])}"[:300]})
    plot.sent_at, row.details_json = utcnow(), dumps({**d, "apps": [no]})
    return f"joining {no} opened"


async def _plots(db: AsyncSession, ctx: TplContext, row: TplHandoff) -> str:
    """The plots of a layout on land with no property number: each opens as a vacant site in the developer's name."""
    case, d = await _case(db, ctx.tenant_id, row.case_no), loads(row.details_json, {})
    if d.get("upin"):
        return await _split(db, ctx, row)
    apps: Dict[str, str] = d.get("byPlot") or {}
    owner = {"fullName": case.firm or case.person or "Owner", "mobileNumber": case.mobile, "sharePercent": 100}
    for p in await plots_of(db, ctx.tenant_id, case.case_no, "PLOT"):
        if p.plot_no in apps:
            continue
        apps[p.plot_no] = await _file(db, ctx.tenant_id, case, "NEW_ASSESSMENT", property=_part(p, case, d.get("name") or case.title), owners=[owner])
        p.sent_at = utcnow()
        await remember(db, row, byPlot=apps, apps=list(apps.values()))
    return f"{counted(len(apps), 'plot')} opened as new sites"


DELIVER.update({("PTX", "PLOTS"): _plots, ("PTX", "SPLIT"): _split, ("PTX", "MERGE"): _merge})


async def note_new_numbers(db: AsyncSession, ctx: TplContext) -> int:
    """Once Property Tax has decided, each plot gets the property number it was given (nightly)."""
    found = 0
    for row in (await db.execute(select(H).where(H.tenant_id == ctx.tenant_id, H.module == "PTX", H.kind.in_(("PLOTS", "SPLIT", "MERGE")), H.state == "DONE"))).scalars().all():
        d = loads(row.details_json, {})
        if d.get("numbered") or not d.get("apps"):
            continue
        plots, by_plot = await plots_of(db, ctx.tenant_id, row.case_no, "PLOT"), d.get("byPlot")
        results = {no: loads(res, {}) for no, res in (await db.execute(select(PtxApplication.application_no, PtxApplication.result_json).where(PtxApplication.tenant_id == ctx.tenant_id, PtxApplication.application_no.in_(d["apps"])))).all()}
        for i, p in enumerate(plots):
            res = results.get(by_plot.get(p.plot_no) if by_plot else d["apps"][0]) or {}
            several = res.get("newUpins") or []  # in the order the parts were sent
            upin = res.get("newUpin") or (several[i] if i < len(several) else res.get("upin") if by_plot else None)
            if upin and p.upin is None:
                p.upin, found = upin, found + 1
        if all(p.upin for p in plots):
            row.details_json = dumps({**d, "numbered": today().isoformat()})
    return found


async def try_again(db: AsyncSession, ctx: TplContext) -> int:
    """Nightly: what could not be delivered is tried once more."""
    ids = (await db.execute(select(H.id).where(H.tenant_id == ctx.tenant_id, H.state == "SENT").order_by(H.created_at).limit(200))).scalars().all()
    return sum([await deliver(db, ctx.tenant_id, i) for i in ids])


# ------------------------------------------------------------------------------------------------
# The list
# ------------------------------------------------------------------------------------------------

@router.get("/handoffs")
async def list_handoffs(search: Optional[str] = Query(None), state: Optional[str] = Query(None), module: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    base = select(H).where(H.tenant_id == ctx.tenant_id, ctx.in_scope(H.ward_id))
    if module:
        base = base.where(H.module == module.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(H.ref_no.ilike(like), H.case_no.ilike(like), H.title.ilike(like), H.result.ilike(like)))
    counts = {"all": 0, **{s: 0 for s in STATE_TEXT}}
    for s, n in (await db.execute(base.with_only_columns(H.state, func.count()).group_by(H.state))).all():
        counts[s] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(H.state == state.upper()) if state else base).order_by(H.state != "SENT", H.created_at.desc(), H.ref_no), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([{"id": h.id, "module": h.module, "moduleName": MODULES[h.module][0], "kind": h.kind, "kindText": KINDS[h.kind], "refNo": h.ref_no, "caseNo": h.case_no, "title": h.title, "wardNumber": ward_number(wards, h.ward_id), "state": h.state,
                     "stateText": STATE_TEXT[h.state], "result": h.result, "createdAt": h.created_at, "doneAt": h.done_at} for h, in rows], total, skip, limit), "counts": counts}


@router.post("/handoffs/{row_id}/again")
async def again(row_id: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("cases.work")
    row = await db.scalar(select(H).where(H.id == row_id, H.tenant_id == ctx.tenant_id))
    if row is None:
        raise not_found("This was not found.")
    if row.state != "SENT":
        raise bad_request("This was taken already." if row.state == "DONE" else f"{MODULES[row.module][0]} is not part of the system yet. It waits here until then.")
    audit(db, ctx, "HANDOFF_AGAIN", "handoff", row.id, None, {"module": row.module, "refNo": row.ref_no})
    await db.commit()
    if not await deliver(db, ctx.tenant_id, row_id):
        raise bad_request((await db.get(H, row_id, populate_existing=True)).result)
    return {"message": f"{MODULES[row.module][0]} has taken it."}
