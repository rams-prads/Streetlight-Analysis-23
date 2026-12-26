"""
The public planning pages (SRS TPL-FR-021), open to anyone without signing in: check a plot, plan documents, drafts open for objections, approved layouts, how an
application stands, and whether a paper is genuine. Nothing here names a person: the same readers as the citizen's own pages are used, as a citizen who owns nothing.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.module_kit import not_found, page, paginate, today
from app.core.tpl_calc import sqm
from app.db.gis_models import GisGeometry
from app.db.models import Tenant
from app.db.session import get_read_db
from app.db.tpl_land_models import TplPlot, TplTdr
from app.db.tpl_models import TplCase, TplNotice, TplPlan
from app.schemas.tpl import CheckIn

from . import check, plans, protected
from .cases import FLOWS, NONE, PERSON, details
from .common import TplContext, wards_of, ward_number
from .layouts import PUBLIC_STATES, _mark, held, layout_list, piece_dict
from .money import _mask, verify_receipt
from .uploads import papers_of, public_file

router = APIRouter(prefix="/public")
PLAN_STATES = {"IN_FORCE": "In force", "APPROVED": "Approved, not in force yet", "OBJECTIONS": "Draft, open for objections", "REPLACED": "Replaced by a later plan"}
PLAN_STATES_TE = {"IN_FORCE": "అమలులో ఉంది", "APPROVED": "ఆమోదం పొందింది, ఇంకా అమలు కాలేదు", "OBJECTIONS": "ముసాయిదా, అభ్యంతరాలకు అవకాశం ఉంది", "REPLACED": "తర్వాతి ప్రణాళికతో మారింది"}
#: a paper that no longer stands although it was once given
FALLEN = {"EXPIRED": "It has run out.", "REMOVED": "What it permitted has been taken down.", "WITHDRAWN": "It was withdrawn.", "REFUSED": "It was refused later.", "CHARGES": "A payment for it came back, so it does not stand until that is paid."}
WHY_TE = {FALLEN["EXPIRED"]: "గడువు ముగిసింది.", FALLEN["REMOVED"]: "అనుమతించినది తొలగించారు.", FALLEN["WITHDRAWN"]: "వెనక్కి తీసుకున్నారు.", FALLEN["REFUSED"]: "తర్వాత తిరస్కరించారు.", FALLEN["CHARGES"]: "దీని చెల్లింపు తిరిగి వచ్చింది. అది చెల్లించే వరకు చెల్లదు.",
          "All its rights have been used or sold.": "హక్కులన్నీ వాడారు లేదా అమ్మారు.", "The city has stopped it for now.": "నగరపాలక సంస్థ ప్రస్తుతానికి నిలిపివేసింది.", "It does not stand.": "ఇది చెల్లదు.", "The payment was cancelled or its cheque came back.": "చెల్లింపు రద్దయింది లేదా చెక్కు తిరిగి వచ్చింది."}


def anyone(tenant: str = Query(..., min_length=2, max_length=50)) -> TplContext:
    """Someone who has not signed in: what a citizen may read, and no application is theirs. The link names the city."""
    return TplContext(tenant_id=tenant.strip().upper(), user={}, username="(anyone)", roles={"citizen"})


@router.get("/start")
async def start(ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    """The city's name, and the numbers the front page shows."""
    P, C, t = TplPlan, TplCase, ctx.tenant_id
    city = await db.scalar(select(Tenant.name).where(Tenant.tenant_id == t))
    if city is None:
        raise not_found("This city was not found. Check the link.")
    plan = await db.scalar(select(P).where(P.tenant_id == t, P.kind == "MASTER", P.state == "IN_FORCE").order_by(P.effective_from.desc()).limit(1))
    return {"cityName": city, "plan": {"name": plan.name, "nameTe": plan.name_te, "since": plan.effective_from, "preparedBy": plan.prepared_by} if plan else None,
            "openForObjections": len(await plans.open_plans(ctx, db)), "layouts": await db.scalar(select(func.count()).select_from(C).where(C.tenant_id == t, C.kind == "LAYOUT", C.state.in_(("WORKS", "FINAL", "DONE")))) or 0}


@router.get("/map")
async def base_map(ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    """What the map is drawn on and where the city is, as the City Map gives it to people who sign in."""
    G = GisGeometry
    box = (await db.execute(select(func.min(G.min_lng), func.min(G.min_lat), func.max(G.max_lng), func.max(G.max_lat)).where(G.tenant_id == ctx.tenant_id, G.kind == "WARD"))).one()
    return {"basemaps": [{"id": "light", "title": "Light", "tiles": [x.strip() for x in settings.GIS_LIGHT_TILES.split(",") if x.strip()], "attribution": settings.GIS_LIGHT_ATTRIBUTION, "maxZoom": 19, "muted": settings.GIS_LIGHT_MUTED}],
            "extent": [round(v, 6) for v in box] if box[0] is not None else None}


# ---- check a plot --------------------------------------------------------------------------------------------------------

@router.get("/check/choices")
async def choices(ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await check.choices_for(db, ctx.tenant_id)


@router.get("/find")
async def find(search: str = Query(..., min_length=2, max_length=80), limit: int = Query(8, ge=1, le=20), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await check.find(search, limit, ctx, db)


@router.post("/check")
async def check_plot(p: CheckIn, ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await check.answer_for(db, ctx.tenant_id, p)


@router.get("/plan-map")
async def plan_map(bbox: str = Query(...), layers: str = Query("LANDUSE,ROAD"), on: Optional[datetime.date] = Query(None), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await plans.plan_map(bbox, layers, on, ctx, db)


@router.get("/area-map")
async def area_map(bbox: str = Query(...), on: Optional[datetime.date] = Query(None), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await protected.area_map(bbox, on, ctx, db)


# ---- plans, their papers, and layouts ------------------------------------------------------------------------------------

@router.get("/plans")
async def plan_list(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    """The master plan and every change people may read, with the papers to open."""
    P = TplPlan
    stmt = select(P).where(P.tenant_id == ctx.tenant_id, P.state.in_(PLAN_STATES), P.kind != "MAP")
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(P.name.ilike(like), P.name_te.ilike(like), P.about.ilike(like), P.resolution_no.ilike(like), P.notification_no.ilike(like)))
    # the master plan first, then what is new
    rows, total = await paginate(db, stmt.order_by(P.kind != "MASTER", func.coalesce(P.effective_from, P.published_on).desc(), P.plan_no.desc()), skip, limit)
    out = []
    for p, in rows:
        out.append({"planNo": p.plan_no, "name": p.name, "nameTe": p.name_te, "about": p.about, "aboutTe": p.about_te, "kind": p.kind, "state": p.state, "stateText": PLAN_STATES[p.state], "stateTextTe": PLAN_STATES_TE[p.state], "preparedBy": p.prepared_by, "resolutionNo": p.resolution_no, "resolutionOn": p.resolution_on,
                    "notificationNo": p.notification_no, "publishedOn": p.published_on, "objectionsUntil": p.objections_until, "since": p.effective_from, "papers": await papers_of(db, ctx.tenant_id, "PLAN", p.plan_no, public_only=True)})
    return page(out, total, skip, limit)


@router.get("/open-plans")
async def open_plans(ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)) -> List[Dict[str, Any]]:
    """What people may object to now. To object, a person signs in."""
    return await plans.open_plans(ctx, db)


@router.get("/files/{ref}")
async def file(ref: str, ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await public_file(db, ctx.tenant_id, ref)


@router.get("/layouts")
async def layouts(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    return await layout_list(db, ctx.tenant_id, search, state, skip, limit)


@router.get("/layouts/{case_no}/plots")
async def layout_plots(case_no: str, ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)) -> List[Dict[str, Any]]:
    """An approved layout's plots on the map; those held as security stand out."""
    P, C, no = TplPlot, TplCase, case_no.strip().upper()
    if await db.scalar(select(C.id).where(C.tenant_id == ctx.tenant_id, C.case_no == no, C.kind == "LAYOUT", C.state.in_(PUBLIC_STATES))) is None:
        raise not_found("This layout was not found among the approved ones.")
    rows = (await db.execute(select(P).where(P.tenant_id == ctx.tenant_id, P.case_no == no).order_by(P.kind, P.plot_no))).scalars().all()
    return [_mark(piece_dict(p), held(p)) for p in rows if p.geometry]


# ---- how an application stands, and whether a paper is genuine -------------------------------------------------------------

@router.get("/status")
async def status(no: str = Query(..., min_length=4, max_length=40), mobile: str = Query(..., pattern=r"^\d{4}$"), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    """Where an application is, for whoever holds its number and the last four digits of its mobile. A wrong number and wrong digits get the same answer."""
    C = TplCase
    case = await db.scalar(select(C).where(C.tenant_id == ctx.tenant_id, C.case_no == no.strip().upper()))
    if case is None or FLOWS[case.kind].group == "ENFORCE" or not (case.mobile or "").endswith(mobile):
        raise not_found("No application has this number with these last four digits. Check both and try again.")
    flow = FLOWS[case.kind]
    order = [s for s, *_ in flow.steps]
    reached = case.state if case.state in order else details(case).get("back", {}).get("to") if case.state == "SENT_BACK" else details(case).get("lastStep")
    at, over = order.index(reached) if reached in order else None, case.closed_on is not None
    en, te = flow.state_text(case.state)
    return {"caseNo": case.case_no, "kindText": flow.label, "kindTextTe": flow.label_te, "stateText": en, "stateTextTe": te, "openedOn": case.opened_on, "closedOn": case.closed_on, "dueOn": case.due_on if case.waits_for not in (PERSON, NONE) else None,
            "yourTurn": case.waits_for == PERSON, "wardNumber": ward_number(await wards_of(db, ctx.tenant_id), case.ward_id), "documentNo": case.document_no, "validUntil": case.valid_until,
            "steps": [{"label": s_en, "labelTe": s_te, "done": at is not None and (i < at or (i == at and over)), "now": i == at and not over} for i, (_, s_en, s_te) in enumerate(flow.steps)]}


def _fact(en: str, te: str, value: Any) -> Dict[str, Any]:
    return {"label": en, "labelTe": te, "value": value}


@router.get("/paper")
async def paper(no: str = Query(..., min_length=4, max_length=60), code: str = Query(..., min_length=4, max_length=20), ctx: TplContext = Depends(anyone), db: AsyncSession = Depends(get_read_db)):
    """Whether a certificate, order, notice, rights certificate or receipt is the city's own, and still stands. Names are shown only in part."""
    out = await _paper(db, ctx.tenant_id, no.strip().upper(), code.strip().upper())
    return {**out, "whyTe": WHY_TE.get(out["why"])}


async def _paper(db: AsyncSession, t: str, no: str, code: str) -> Dict[str, Any]:
    wards = await wards_of(db, t)
    out: Dict[str, Any] = {"genuine": False, "stands": False, "what": None, "whatTe": None, "why": None, "facts": []}
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == t, TplCase.document_no == no, TplCase.document_code == code))
    if case is not None:
        flow, why = FLOWS[case.kind], FALLEN.get(case.state)
        if why is None and case.valid_until and case.valid_until < today():
            why = FALLEN["EXPIRED"]
        facts = [_fact("Given on", "జారీ తేదీ", case.issued_on), _fact("Valid until", "చెల్లుబాటు", case.valid_until), _fact("Given to", "ఎవరికి", case.firm or (_mask(case.person) if case.person else None)), _fact("Ward", "వార్డు", ward_number(wards, case.ward_id)),
                 _fact("Property number", "ఆస్తి సంఖ్య", case.upin), _fact("Survey number", "సర్వే సంఖ్య", case.survey_no), _fact("Land", "స్థలం", sqm(case.area_sqm) if case.area_sqm else None)]
        return {**out, "genuine": True, "stands": why is None, "what": flow.label, "whatTe": flow.label_te, "why": why, "facts": [f for f in facts if f["value"] is not None]}
    notice = await db.scalar(select(TplNotice).where(TplNotice.tenant_id == t, TplNotice.notice_no == no, TplNotice.code_check == code))
    if notice is not None:
        return {**out, "genuine": True, "stands": True, "what": notice.title, "whatTe": "నోటీసు", "facts": [_fact("Given on", "జారీ తేదీ", notice.issued_on)] + ([_fact("Served on", "అందజేసిన తేదీ", notice.served_on)] if notice.served_on else [])}
    tdr = await db.scalar(select(TplTdr).where(TplTdr.tenant_id == t, TplTdr.tdr_no == no, TplTdr.code == code))
    if tdr is not None:
        why = {"ACTIVE": None, "USED": "All its rights have been used or sold.", "STOPPED": "The city has stopped it for now."}.get(tdr.state, "It does not stand.")
        return {**out, "genuine": True, "stands": why is None, "what": "Development rights certificate", "whatTe": "అభివృద్ధి హక్కుల ధృవపత్రం", "why": why,
                "facts": [_fact("Given on", "జారీ తేదీ", tdr.issued_on), _fact("Holder", "హక్కుదారు", _mask(tdr.holder)), _fact("Rights given", "ఇచ్చిన హక్కులు", sqm(tdr.rights_sqm)), _fact("Rights left today", "నేడు మిగిలినవి", sqm(tdr.left_sqm))]}
    receipt = await verify_receipt(db, t, no, code)
    if receipt and receipt["genuine"]:
        good = receipt["status"] == "VALID"
        return {**out, "genuine": True, "stands": good, "what": "Receipt", "whatTe": "రసీదు", "why": None if good else "The payment was cancelled or its cheque came back.", "facts": [_fact("Paid on", "చెల్లించిన తేదీ", receipt["date"]), _fact("Amount", "మొత్తం", receipt["amount"])]}
    return out
