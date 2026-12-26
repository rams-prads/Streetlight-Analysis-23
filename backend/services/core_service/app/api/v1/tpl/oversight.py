"""The home page (SRS TPL-FR-022), what every form needs, and the city's settings."""
import datetime
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, dumps, loads, not_found, page, today
from app.core.tpl_calc import ZERO, money
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplDrive, TplGoods, TplRoadWork, TplTdr
from app.db.tpl_models import TplCase, TplObjection, TplPlan, TplRecheck, TplRuleSet, TplSetting, TplVisit
from app.db.tpl_money_models import TplAdjustment, TplDayClose, TplReceipt
from app.schemas.tpl import SettingIn

from .cases import FLOWS, WAITS_TEXT, case_dict, waits_for_me
from .common import DEFAULT_SETTINGS, PERMISSIONS, TplContext, audit, day_text, get_setting, tpl_context, wards_of
from .settings import OPEN_MAPS, SETTING_TEXT

router = APIRouter()
ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@router.get("/options")
async def options(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What this person may do, the wards, and the kinds of application, in the order of the menu."""
    ctx.require("check.use", "cases.view", "portal.use")
    flows = [f for f in FLOWS.values() if not ctx.is_citizen or "portal.use" in f.open_by]
    return {
        "can": sorted(p for p in PERMISSIONS if ctx.can(p)), "username": ctx.username, "collect": (await get_setting(db, ctx.tenant_id, "collect"))["counter"],
        "wards": [{"id": w.id, "number": w.ward_number, "name": w.ward_name} for w in (await wards_of(db, ctx.tenant_id)).values() if ctx.ward_ids is None or w.id in ctx.ward_ids],
        "kinds": [{"kind": f.kind, "name": f.label, "nameTe": f.label_te, "group": f.group, "about": f.about, "aboutTe": f.about_te, "open": any(ctx.can(p) for p in f.open_by)} for f in flows],
        "adverts": {k: (await get_setting(db, ctx.tenant_id, "adverts"))[k] for k in ("kinds", "zones", "apartM")},
    }


# ------------------------------------------------------------------------------------------------
# Home
# ------------------------------------------------------------------------------------------------

async def _count(db: AsyncSession, column: Any, *where: Any) -> int:
    return await db.scalar(select(func.count(column)).where(*where)) or 0


def _waiting(page_name: str, view: str, text: str, count: int, late: int = 0, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    return [{"page": page_name, "view": view, "kind": kind, "text": text, "count": count, "late": late}] if count else []


async def _queues(db: AsyncSession, ctx: TplContext) -> List[Dict[str, Any]]:
    """What waits for this person, each with the page that shows it."""
    t, day, C, V = ctx.tenant_id, today(), TplCase, TplVisit
    out: List[Dict[str, Any]] = []
    mine = waits_for_me(ctx)
    if mine:
        rows = (await db.execute(select(C.kind, C.due_on).where(C.tenant_id == t, C.closed_on.is_(None), C.waits_for.in_(mine), ctx.in_scope(C.ward_id)))).all()
        counted: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
        for kind, due in rows:
            counted[kind][0] += 1
            counted[kind][1] += int(due is not None and due < day)
        for kind, (count, late) in counted.items():
            out += _waiting("enforcement" if FLOWS[kind].group == "ENFORCE" else "applications", "mine", FLOWS[kind].label, count, late, kind)
    if ctx.can("visits.do"):
        own = [V.tenant_id == t, V.state == "PLANNED", V.planned_on <= day, ctx.in_scope(V.ward_id)]
        if not ctx.can("visits.plan"):
            own.append((V.assigned_to.is_(None)) | (V.assigned_to == ctx.username))
        out += _waiting("visits", "today", "Site visits due", await _count(db, V.id, *own), await _count(db, V.id, *own, V.planned_on < day))
        D = TplDrive
        due = [D.tenant_id == t, D.state == "PLANNED", D.planned_on <= day, (D.ward_id.is_(None)) | ctx.in_scope(D.ward_id)]
        out += _waiting("drives", "PLANNED", "Removal drives to report", await _count(db, D.id, *due), await _count(db, D.id, *due, D.planned_on < day))
    if ctx.can("cases.work"):
        out += _waiting("goods", "KEPT", "Goods kept past their day", await _count(db, TplGoods.id, TplGoods.tenant_id == t, TplGoods.state == "KEPT", TplGoods.keep_until < day))
    if ctx.can("roads.approve"):
        out += _waiting("road-works", "DRAFT", "Roads to approve for widening", await _count(db, TplRoadWork.id, TplRoadWork.tenant_id == t, TplRoadWork.state == "DRAFT"))
    if ctx.can("tdr.approve"):
        out += _waiting("tdrs", "PROPOSED", "Development rights to approve", await _count(db, TplTdr.id, TplTdr.tenant_id == t, TplTdr.state == "PROPOSED"))
    if ctx.can("plans.manage"):
        out += _waiting("objections", "OPEN", "Objections to answer", await _count(db, TplObjection.id, TplObjection.tenant_id == t, TplObjection.state == "OPEN"))
        out += _waiting("rechecks", "OPEN", "Applications a change of the map touched", await _count(db, TplRecheck.id, TplRecheck.tenant_id == t, TplRecheck.state == "OPEN"))
    if ctx.can("plans.approve"):
        out += _waiting("plans", "OBJECTIONS", "Plans past their objection days", await _count(db, TplPlan.id, TplPlan.tenant_id == t, TplPlan.state == "OBJECTIONS", TplPlan.objections_until < day))
    if ctx.can("rules.approve"):
        out += _waiting("rules", "PROPOSED", "Building rules to decide", await _count(db, TplRuleSet.id, TplRuleSet.tenant_id == t, TplRuleSet.state == "PROPOSED"))
    if ctx.can("adjust.approve"):
        out += _waiting("changes", "ASKED", "Write-offs and refunds to decide", await _count(db, TplAdjustment.id, TplAdjustment.tenant_id == t, TplAdjustment.state == "ASKED"))
    if ctx.can("dayclose.verify"):
        out += _waiting("day-close", "SUBMITTED", "Cashiers' days to check", await _count(db, TplDayClose.id, TplDayClose.tenant_id == t, TplDayClose.status == "SUBMITTED"))
    return sorted(out, key=lambda q: (-q["late"], -q["count"]))


@router.get("/home")
async def home(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What is late first, what waits for this person, and where the open cases are."""
    ctx.require("home.view")
    t, day, C = ctx.tenant_id, today(), TplCase
    wards = await wards_of(db, t)
    mine = [C.tenant_id == t, ctx.in_scope(C.ward_id)]
    is_open = [*mine, C.closed_on.is_(None)]
    late = [*is_open, C.due_on < day, C.waits_for != "PERSON"]
    month = day.replace(day=1)
    first = (await db.execute(select(C).where(*late).order_by(C.due_on, C.case_no).limit(6))).scalars().all()
    placed = (await db.execute(select(C).where(*is_open, C.latitude.is_not(None)).order_by(C.due_on.is_(None), C.due_on, C.case_no).limit(500))).scalars().all()
    plan = await db.scalar(select(TplPlan).where(TplPlan.tenant_id == t, TplPlan.state == "IN_FORCE", TplPlan.kind == "MASTER").order_by(TplPlan.effective_from.desc()).limit(1))
    draft = await db.scalar(select(TplPlan).where(TplPlan.tenant_id == t, TplPlan.state == "OBJECTIONS").order_by(TplPlan.objections_until).limit(1))
    out = {
        "queues": await _queues(db, ctx),
        "open": await _count(db, C.id, *is_open), "late": await _count(db, C.id, *late), "withApplicant": await _count(db, C.id, *is_open, C.waits_for == "PERSON"),
        "finished": await _count(db, C.id, *mine, C.closed_on >= month), "receivedCases": await _count(db, C.id, *mine, C.opened_on >= month),
        "lateFirst": [case_dict(c, wards) for c in first],
        "marks": [{"caseNo": c.case_no, "title": c.title, "group": FLOWS[c.kind].group, "kindText": FLOWS[c.kind].label, "stateText": FLOWS[c.kind].state_text(c.state)[0], "waitsText": WAITS_TEXT[c.waits_for], "latitude": c.latitude,
                   "longitude": c.longitude, "late": bool(c.due_on and c.due_on < day and c.waits_for != "PERSON")} for c in placed],
        "plan": {"planNo": plan.plan_no, "name": plan.name, "since": plan.effective_from} if plan else None,
        "draft": {"planNo": draft.plan_no, "name": draft.name, "until": draft.objections_until,
                  "objections": await _count(db, TplObjection.id, TplObjection.tenant_id == t, TplObjection.ref_type == "PLAN", TplObjection.ref_no == draft.plan_no)} if draft else None,
    }
    if ctx.can("money.view"):
        n, amount = (await db.execute(select(func.count(), func.sum(TplReceipt.amount)).where(TplReceipt.tenant_id == t, TplReceipt.status == "VALID", TplReceipt.receipt_date >= month))).one()
        out["received"] = {"amount": money(amount or ZERO), "receipts": n}
    return out


# ------------------------------------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------------------------------------

def _check_days(like: Any, value: Any, at: str) -> None:
    """A day stays a day: the shape check only sees that it is text."""
    if isinstance(like, str) and ISO_DAY.match(like):
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise bad_request(f"{at}: give a day, as 2026-08-26.")
    elif isinstance(like, dict) and isinstance(value, dict):
        for k, sub in like.items():
            if k in value:
                _check_days(sub, value[k], f"{at}, {k}")
    elif isinstance(like, list) and isinstance(value, list) and like:
        for i, x in enumerate(value):
            _check_days(like[0], x, f"{at}, row {i + 1}")


@router.get("/settings")
async def list_settings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("settings.view")
    word = (search or "").strip().lower()
    keys = [k for k in DEFAULT_SETTINGS if word in f"{k} {' '.join(SETTING_TEXT[k])}".lower()]
    rows = (await db.execute(select(TplSetting).where(TplSetting.tenant_id == ctx.tenant_id).order_by(TplSetting.effective_from.desc(), TplSetting.created_at.desc()))).scalars().all()
    past: Dict[str, List[TplSetting]] = defaultdict(list)
    for r in rows:
        past[r.key].append(r)
    items = [{"key": k, "name": SETTING_TEXT[k][0], "about": SETTING_TEXT[k][1], "value": await get_setting(db, ctx.tenant_id, k), "isDefault": not past[k],
              "versions": [{"value": loads(r.value_json, None), "effectiveFrom": r.effective_from, "reason": r.reason, "createdBy": r.created_by, "createdAt": r.created_at} for r in past[k][:10]]} for k in keys[skip:skip + limit]]
    return page(items, len(keys), skip, limit)


@router.put("/settings/{key}")
async def change_setting(key: str, p: SettingIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """A new version from a day; older ones are kept, so a past charge can still be explained."""
    from app.api.v1.uch.oversight import _same_shape  # that module reads others that read this one
    ctx.require("settings.manage")
    if key not in DEFAULT_SETTINGS:
        raise not_found("This setting was not found.")
    start = p.effective_from or today()
    if start < today():
        raise bad_request("A setting changes from today or later.")
    _same_shape(DEFAULT_SETTINGS[key], p.value, SETTING_TEXT[key][0], key in OPEN_MAPS)
    _check_days(DEFAULT_SETTINGS[key], p.value, SETTING_TEXT[key][0])
    old = await get_setting(db, ctx.tenant_id, key, start)
    if old == p.value:
        raise bad_request("Nothing was changed.")
    db.add(TplSetting(tenant_id=ctx.tenant_id, key=key, value_json=dumps(p.value), effective_from=start, reason=p.reason, created_by=ctx.username))
    audit(db, ctx, "SETTING_CHANGED", "setting", key, old, {"value": p.value, "effectiveFrom": start, "reason": p.reason})
    await db.commit()
    return {"message": f"{SETTING_TEXT[key][0]} saved, from {day_text(start)}."}
