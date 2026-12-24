"""
When a lake's limit, a rule or the plan changes, everything still waiting is asked again (SRS TPL-FR-023, I-29). What now has a different answer is listed
for the planner with the difference in words; an application is never changed or refused behind anybody's back.
"""
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, dumps, loads, not_found, page, paginate, utcnow
from app.core.tpl_calc import sqm
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplAnswer, TplCase, TplRecheck

from .common import TplContext, note, tpl_context, ward_number, wards_of

router = APIRouter()
#: kinds of application whose answer rests on the plan
PLOT_KINDS = ("CERTIFICATE", "LAND_USE", "LAYOUT", "PLOTS", "LRS", "BRS", "HOARDING", "TOWER")


def differences(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """What is different for a plot between two answers, in plain words."""
    out: List[str] = []
    a, b = [z["name"] for z in old.get("zones") or []], [z["name"] for z in new.get("zones") or []]
    if a != b:
        out.append(f"The zone was {' and '.join(a) or 'not known'}; it is now {' and '.join(b) or 'not known'}")
    before, after = {x["areaNo"]: x for x in old.get("areas") or []}, {x["areaNo"]: x for x in new.get("areas") or []}
    for no, x in after.items():
        was = before.get(no)
        if was is None:
            out.append(x["text"])
        elif (was["effect"], was["limitM"], was["ring"]) != (x["effect"], x["limitM"], x["ring"]) or abs(was["share"] - x["share"]) > 0.05:
            out.append(f"Changed for {x['name']}: {x['text']}")
    out += [f"{x['name']} no longer limits this plot" for no, x in before.items() if no not in after]
    roads, now = {t["key"]: t for t in old.get("takes") or []}, {t["key"]: t for t in new.get("takes") or []}
    for key, t in now.items():
        size = sqm(t["areaSqm"]) if t["areaSqm"] else f"{t['deepM']:g} m"
        if key not in roads:
            out.append(f"{t['road']} will take {size} of the plot when it is widened")
        elif abs(roads[key]["deepM"] - t["deepM"]) > 0.1:
            out.append(f"{t['road']} will now take {size} of the plot")
    out += [f"{t['road']} no longer takes any of the plot" for key, t in roads.items() if key not in now]
    ask = {u["code"]: u["answer"] for u in old.get("uses") or []}
    said = {"YES": "allowed", "ASK": "allowed only if the officer agrees", "NO": "not allowed"}
    if a == b and new.get("use"):
        for u in new.get("uses") or []:
            if u["code"] == new["use"] and ask.get(u["code"]) not in (None, u["answer"]):
                out.append(f"{u['name']} is now {said[u['answer']]}")
    p, q = (old.get("limits") or {}).get("maxHeightM"), (new.get("limits") or {}).get("maxHeightM")
    if p and q and p != q:
        out.append(f"The greatest height was {p:g} m; it is now {q:g} m")
    return out


def _near(lat: Optional[float], lng: Optional[float], boxes: Optional[Sequence[Tuple[float, float, float, float]]]) -> bool:
    return boxes is None or (lat is not None and any(b[0] <= lng <= b[2] and b[1] <= lat <= b[3] for b in boxes))


async def recheck_all(db: AsyncSession, ctx: TplContext, why: str, boxes: Optional[Sequence[Tuple[float, float, float, float]]] = None) -> int:
    """Asks again for every waiting application near what changed (anywhere, when no place is given). Returns how many have a new answer."""
    from .cases import spot_of
    from .check import Spot, facts_of, look_up
    from .rules import rules_on
    await db.flush()
    boxes = None if boxes is None else [geo.grow_bbox(b, 1500) for b in boxes]
    rules = await rules_on(db, ctx.tenant_id)
    changed = 0
    for case in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.closed_on.is_(None), TplCase.issued_on.is_(None), TplCase.kind.in_(PLOT_KINDS), TplCase.checks_json.is_not(None)))).scalars().all():
        spot = spot_of(case)
        if spot is None or not _near(case.latitude, case.longitude, boxes):
            continue
        old = loads(case.checks_json, {})
        new = facts_of(await look_up(db, ctx.tenant_id, spot, use=old.get("use"), height_m=old.get("heightM"), shapes=False, rules=rules))
        diff = differences(old, new)
        if diff:
            case.checks_json, case.checked_at = dumps(new), utcnow()
            _list(db, ctx, "TPL", case.case_no, case.title, case.ward_id, why, diff)
            note(db, ctx, "CASE", case.case_no, f"Checked again because {why[0].lower() + why[1:]}: " + ". ".join(diff), te="ప్రణాళిక లేదా రక్షిత ప్రాంతం మారినందున మళ్లీ పరిశీలించారు")
            changed += 1
    for a in (await db.execute(select(TplAnswer).where(TplAnswer.tenant_id == ctx.tenant_id, TplAnswer.is_open.is_(True)))).scalars().all():
        if not _near(a.latitude, a.longitude, boxes):
            continue
        old = loads(a.answer_json, {})
        spot = Spot({"type": "Point", "coordinates": [a.longitude, a.latitude]}, True)
        from .check import find_spot
        spot = await find_spot(db, ctx.tenant_id, lat=a.latitude, lng=a.longitude)
        new = facts_of(await look_up(db, ctx.tenant_id, spot, use=old.get("use"), height_m=old.get("heightM"), shapes=False, rules=rules))
        diff = differences(old, new)
        if diff:
            from app.api.v1.bpm import planning_changed
            title = await planning_changed(db, ctx.tenant_id, a.ref_no, why, diff, new)
            if title is None:  # decided meanwhile: nothing waits on the answer
                a.is_open = False
                continue
            a.answer_json = dumps(new)
            _list(db, ctx, a.module, a.ref_no, title, spot.ward_id, why, diff)
            changed += 1
    await db.flush()
    return changed


def _list(db: AsyncSession, ctx: TplContext, module: str, ref_no: str, title: str, ward_id: Optional[str], why: str, diff: List[str]) -> None:
    db.add(TplRecheck(tenant_id=ctx.tenant_id, module=module, ref_no=ref_no, title=title[:200], ward_id=ward_id, why=why, change=". ".join(diff)))


@router.get("/rechecks")
async def list_rechecks(state: str = Query("OPEN"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Waiting applications whose answer changed."""
    ctx.require("plans.view")
    R = TplRecheck
    stmt = select(R).where(R.tenant_id == ctx.tenant_id, R.state == state.upper(), ctx.in_scope(R.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(R.ref_no.ilike(like), R.title.ilike(like), R.change.ilike(like), R.why.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(R.created_at.desc(), R.ref_no), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return page([{"id": r.id, "module": r.module, "refNo": r.ref_no, "title": r.title, "wardNumber": ward_number(wards, r.ward_id), "why": r.why, "change": r.change, "state": r.state, "seenBy": r.seen_by, "seenAt": r.seen_at, "createdAt": r.created_at}
                 for r, in rows], total, skip, limit)


@router.post("/rechecks/{recheck_id}/seen")
async def seen(recheck_id: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("cases.work")
    r = await db.scalar(select(TplRecheck).where(TplRecheck.tenant_id == ctx.tenant_id, TplRecheck.id == recheck_id).with_for_update())
    if r is None:
        raise not_found("This was not found.")
    if r.state != "OPEN":
        raise bad_request("This is already marked.")
    r.state, r.seen_by, r.seen_at = "SEEN", ctx.username, utcnow()
    await db.commit()
    return {"message": "Marked as dealt with."}
