"""
Building rules as dated sets (SRS TPL-FR-002): the planner proposes a whole set, the Commissioner approves it, and it applies from its day. Older sets are
kept, so an answer given earlier can still be explained. The distances around protected areas (TPL-FR-023) are part of the same set.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.tpl_calc import check_rules, limit_text, rule_changes
from app.core.tpl_rules import DEFAULT_RULES
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplRuleSet
from app.schemas.tpl import DecideIn, ReasonIn, RulesIn

from .common import TplContext, audit, day_text, note, tpl_context

router = APIRouter()


async def set_on(db: AsyncSession, tenant_id: str, on: Optional[datetime.date] = None) -> Optional[TplRuleSet]:
    return await db.scalar(select(TplRuleSet).where(TplRuleSet.tenant_id == tenant_id, TplRuleSet.state == "IN_FORCE", TplRuleSet.effective_from <= (on or today()))
                           .order_by(TplRuleSet.effective_from.desc(), TplRuleSet.version_no.desc()).limit(1))


async def rules_on(db: AsyncSession, tenant_id: str, on: Optional[datetime.date] = None) -> Dict[str, Any]:
    """The rules in force on a day; the shipped samples until a city has its own."""
    row = await set_on(db, tenant_id, on)
    return {**loads(row.rules_json, {}), "version": row.version_no, "from": row.effective_from} if row else {**DEFAULT_RULES, "version": 0, "from": None}


def bpm_settings(rules: Dict[str, Any]) -> Dict[str, Any]:
    """The same rules in the form Building Permissions reads them (I-01)."""
    return {
        "zones": [{"code": z["code"], "en": z["name"], "uses": [u for u, v in z["uses"].items() if v == "YES"], "ask": [u for u, v in z["uses"].items() if v == "ASK"]} for z in rules["zones"]],
        "uses": [{"code": u["code"], "en": u["name"], "parkingPer100Sqm": u["parkingPer100Sqm"]} for u in rules["uses"]],
        "rules": {"isSample": bool(rules.get("isSample")), "source": rules.get("source"), "setbacks": rules["gaps"], "maxHeightByRoad": rules["heightByRoad"], "maxCoverage": rules["cover"],
                  "maxFloorArea": rules.get("floorAreaByRoad") or [], "version": rules.get("version")},
    }


def _state(row: TplRuleSet, current: Optional[TplRuleSet]) -> str:
    if row.state != "IN_FORCE":
        return row.state
    if current is not None and row.id == current.id:
        return "IN_FORCE"
    return "COMING" if row.effective_from > today() else "REPLACED"


def _dict(row: TplRuleSet, current: Optional[TplRuleSet]) -> Dict[str, Any]:
    return {"versionNo": row.version_no, "state": _state(row, current), "orderNo": row.order_no, "reason": row.reason, "effectiveFrom": row.effective_from, "proposedBy": row.proposed_by, "proposedAt": row.proposed_at,
            "decidedBy": row.decided_by, "decidedAt": row.decided_at, "decisionNote": row.decision_note}


@router.get("/rules")
async def list_sets(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("plans.view")
    stmt = select(TplRuleSet).where(TplRuleSet.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(TplRuleSet.reason.ilike(like) | TplRuleSet.order_no.ilike(like) | TplRuleSet.proposed_by.ilike(like))
    rows, total = await paginate(db, stmt.order_by(TplRuleSet.version_no.desc()), skip, limit)
    current = await set_on(db, ctx.tenant_id)
    return page([_dict(r, current) for r, in rows], total, skip, limit)


@router.get("/rules/now")
async def rules_now(on: Optional[datetime.date] = Query(None), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The rules in force, for the page that shows them and for the form that proposes new ones."""
    ctx.require("plans.view", "check.use")
    rules = await rules_on(db, ctx.tenant_id, on)
    waiting = await db.scalar(select(TplRuleSet.version_no).where(TplRuleSet.tenant_id == ctx.tenant_id, TplRuleSet.state == "PROPOSED").limit(1)) if ctx.can("plans.view") else None
    return {**rules, "protected": [{**k, "limitText": limit_text(k)} for k in rules["protected"]], "waiting": waiting}


@router.get("/rules/{version_no}")
async def one_set(version_no: int, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """A set of rules, with what it changed from the one it followed."""
    ctx.require("plans.view")
    row = await _set(db, ctx, version_no)
    current = await set_on(db, ctx.tenant_id)
    before = await _before(db, ctx.tenant_id, row)
    rules = loads(row.rules_json, {})
    return {**_dict(row, current), "rules": rules, "changes": rule_changes(before, rules) if before else []}


async def _set(db: AsyncSession, ctx: TplContext, version_no: int, lock: bool = False) -> TplRuleSet:
    stmt = select(TplRuleSet).where(TplRuleSet.tenant_id == ctx.tenant_id, TplRuleSet.version_no == version_no)
    row = await db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise not_found("This set of rules was not found.")
    return row


async def _before(db: AsyncSession, tenant_id: str, row: TplRuleSet) -> Optional[Dict[str, Any]]:
    """The rules a set takes over from."""
    prev = await db.scalar(select(TplRuleSet).where(TplRuleSet.tenant_id == tenant_id, TplRuleSet.state == "IN_FORCE", TplRuleSet.id != row.id, TplRuleSet.effective_from <= row.effective_from, TplRuleSet.version_no < row.version_no)
                           .order_by(TplRuleSet.effective_from.desc(), TplRuleSet.version_no.desc()).limit(1))
    return loads(prev.rules_json, {}) if prev else None


@router.post("/rules/compare")
async def compare(p: RulesIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """What a set being written would change, before it is sent."""
    ctx.require("rules.propose")
    return {"changes": rule_changes(await rules_on(db, ctx.tenant_id, p.effective_from), _checked(p.rules))}


def _checked(rules: Dict[str, Any]) -> Dict[str, Any]:
    rules = {k: v for k, v in rules.items() if k not in ("version", "from", "waiting")}
    rules["protected"] = [{k: v for k, v in x.items() if k != "limitText"} for x in rules.get("protected") or []]
    try:
        check_rules(rules)
    except ValueError as e:
        raise bad_request(str(e))
    except (AttributeError, TypeError, KeyError):
        raise bad_request("Some of the rules are missing. Open the page again.")
    return rules


@router.post("/rules", status_code=201)
async def propose(p: RulesIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rules.propose")
    if p.effective_from < today():
        raise bad_request("New rules apply from today or later.")
    if await db.scalar(select(TplRuleSet.id).where(TplRuleSet.tenant_id == ctx.tenant_id, TplRuleSet.state == "PROPOSED")):
        raise conflict("A set of rules is already waiting for the Commissioner. Take it back first.")
    rules, now = _checked(p.rules), await rules_on(db, ctx.tenant_id, p.effective_from)
    missing = {k["code"] for k in now["protected"]} - {k["code"] for k in rules["protected"]}
    if missing:
        raise bad_request("A kind of protected area cannot be left out: areas on the map still use it.")
    changes = rule_changes(now, rules)
    if not changes:
        raise bad_request("Nothing was changed.")
    n = (await db.scalar(select(func.max(TplRuleSet.version_no)).where(TplRuleSet.tenant_id == ctx.tenant_id)) or 0) + 1
    row = TplRuleSet(tenant_id=ctx.tenant_id, version_no=n, rules_json=dumps(rules), order_no=p.order_no, reason=p.reason, effective_from=p.effective_from, proposed_by=ctx.username)
    db.add(row)
    note(db, ctx, "RULES", str(n), f"Proposed, to apply from {day_text(p.effective_from)}: {p.reason}")
    audit(db, ctx, "RULES_PROPOSED", "rules", str(n), None, {"changes": len(changes), "effectiveFrom": p.effective_from, "reason": p.reason})
    await db.commit()
    return {"versionNo": n, "changes": changes, "message": f"{len(changes)} {'change' if len(changes) == 1 else 'changes'} sent to the Commissioner."}


@router.post("/rules/{version_no}/take-back")
async def take_back(version_no: int, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rules.propose")
    row = await _set(db, ctx, version_no, lock=True)
    if row.state != "PROPOSED":
        raise bad_request("Only rules still waiting for approval can be taken back.")
    row.state, row.decided_by, row.decided_at, row.decision_note = "WITHDRAWN", ctx.username, utcnow(), p.reason
    audit(db, ctx, "RULES_TAKEN_BACK", "rules", str(version_no), None, {"reason": p.reason})
    await db.commit()
    return {"message": "Taken back."}


@router.post("/rules/{version_no}/decide")
async def decide(version_no: int, p: DecideIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rules.approve")
    row = await _set(db, ctx, version_no, lock=True)
    if row.state != "PROPOSED":
        raise bad_request("This is already decided.")
    if row.proposed_by == ctx.username:
        raise bad_request("Somebody else has to approve what you proposed.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    if p.approve and row.effective_from < today():
        row.effective_from = today()  # its day went by while it waited: rules never reach back
    row.state, row.decided_by, row.decided_at, row.decision_note = "IN_FORCE" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    note(db, ctx, "RULES", str(version_no), f"Approved, from {day_text(row.effective_from)}" if p.approve else f"Refused: {p.note}")
    audit(db, ctx, "RULES_APPROVED" if p.approve else "RULES_REFUSED", "rules", str(version_no), None, {"note": p.note, "effectiveFrom": row.effective_from})
    changed = 0
    if p.approve and row.effective_from <= today():
        from .recheck import recheck_all
        await db.flush()
        changed = await recheck_all(db, ctx, f"New building rules, set {version_no}")
    await db.commit()
    return {"message": (f"Approved. The rules apply from {day_text(row.effective_from)}." + (f" {changed} waiting applications have a new answer." if changed else "")) if p.approve else "Refused."}


async def rules_due(db: AsyncSession, ctx: TplContext) -> List[int]:
    """Approved sets whose day is today: the waiting applications are asked again."""
    from .recheck import recheck_all
    rows = (await db.execute(select(TplRuleSet).where(TplRuleSet.tenant_id == ctx.tenant_id, TplRuleSet.state == "IN_FORCE", TplRuleSet.effective_from == today()))).scalars().all()
    for row in rows:
        await recheck_all(db, ctx, f"New building rules, set {row.version_no}")
    return [r.version_no for r in rows]
