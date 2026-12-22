"""
What a complaint is about, in full (SRS GRV-FR-009): each kind of complaint has sub-categories, a request type (complaint, service
request, information, suggestion), the module that owns the work, its own chain to move up when late, and whether it is proved on
the spot. A sub-category may have its own time limit and request type; whatever is left empty follows the kind, and whatever the kind
leaves empty follows its department. All of it is data, kept by the grievance cell.
"""
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import (
    GrvCategory, GrvCategoryRule, GrvDepartment, GrvSetting, GrvSubcategory, GrvTicket, GrvTicketTopic,
)
from app.db.models import ModuleModel, User
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import KindCreate, KindRuleIn, SubcategoryIn
from .common import (
    GrvContext, bad_request, categories, conflict, departments, dumps, get_setting, grv_context, loads, not_found, page, people,
    short_name, sla_hours_for,
)

router = APIRouter(prefix="/taxonomy")

COMPLAINT = "COMPLAINT"
OFFICE_KINDS = "evidence.officeKinds"


# ------------------------------------------------------------------------------------------------
# Reading the rules (used when a complaint is filed, worked, moved up and reopened)
# ------------------------------------------------------------------------------------------------

async def kind_rules(db: AsyncSession, tenant_id: str) -> Dict[str, GrvCategoryRule]:
    rows = (await db.execute(select(GrvCategoryRule).where(GrvCategoryRule.tenant_id == tenant_id))).scalars().all()
    return {r.category_code: r for r in rows}


async def subcategories(db: AsyncSession, tenant_id: str, category_code: Optional[str] = None) -> Dict[Tuple[str, str], GrvSubcategory]:
    stmt = select(GrvSubcategory).where(GrvSubcategory.tenant_id == tenant_id)
    if category_code:
        stmt = stmt.where(GrvSubcategory.category_code == category_code)
    rows = (await db.execute(stmt.order_by(GrvSubcategory.sort_order, GrvSubcategory.name_en))).scalars().all()
    return {(s.category_code, s.code): s for s in rows}


async def topics(db: AsyncSession, ticket_ids: Iterable[str]) -> Dict[str, GrvTicketTopic]:
    wanted = list(ticket_ids)
    if not wanted:
        return {}
    rows = (await db.execute(select(GrvTicketTopic).where(GrvTicketTopic.ticket_id.in_(wanted)))).scalars().all()
    return {r.ticket_id: r for r in rows}


def chain_of(dept: Optional[GrvDepartment], rule: Optional[GrvCategoryRule]) -> List[str]:
    """Who a late complaint moves up to: the kind's own chain, else its department's."""
    own = [u for u in loads(rule.escalation_json, []) if u] if rule else []
    return own or ([u for u in loads(dept.escalation_json, []) if u] if dept else [])


async def ticket_chain(db: AsyncSession, t: GrvTicket, dept: Optional[GrvDepartment]) -> List[str]:
    rule = await db.scalar(select(GrvCategoryRule).where(GrvCategoryRule.tenant_id == t.tenant_id, GrvCategoryRule.category_code == t.category_code))
    return chain_of(dept, rule)


async def ticket_hours(db: AsyncSession, t: GrvTicket, cat: GrvCategory, priority: str) -> float:
    """The time limit of a complaint already filed: its sub-category's own, else the kind's, by priority."""
    topic = (await topics(db, [t.id])).get(t.id)
    sub = (await subcategories(db, t.tenant_id, cat.code)).get((cat.code, topic.subcategory_code)) if topic and topic.subcategory_code else None
    return await sla_hours_for(db, t.tenant_id, cat, priority, base=sub.sla_hours if sub else None)


def sort_words(text: str, subs: Iterable[GrvSubcategory]) -> Optional[GrvSubcategory]:
    """The sub-category whose words appear most in what was written; none when nothing points to one."""
    words = f" {' '.join(text.lower().split())} "
    best, best_score = None, 0
    for s in subs:
        score = sum(len(k.split()) for k in loads(s.keywords_json, []) if k and k.lower() in words)
        if s.is_active and score > best_score:
            best, best_score = s, score
    return best


async def choose_sub(db: AsyncSession, cat: GrvCategory, code: Optional[str], text: str) -> Optional[GrvSubcategory]:
    """The sub-category asked for, checked; or, left empty, the one the words point to."""
    subs = await subcategories(db, cat.tenant_id, cat.code)
    if code:
        sub = subs.get((cat.code, code.strip().upper()))
        if sub is None or not sub.is_active:
            raise bad_request(f"Choose from the list under \u201c{cat.name_en}\u201d.")
        return sub
    return sort_words(text, subs.values())


async def set_topic(db: AsyncSession, t: GrvTicket, sub: Optional[GrvSubcategory], chosen: bool) -> GrvTicketTopic:
    """Keeps what this complaint is about, with the request type and owning module as they are today."""
    rule = (await kind_rules(db, t.tenant_id)).get(t.category_code)
    row = (await topics(db, [t.id])).get(t.id)
    if row is None:
        row = GrvTicketTopic(tenant_id=t.tenant_id, ticket_id=t.id)
        db.add(row)
    row.subcategory_code = sub.code if sub else None
    row.request_type = (sub.request_type if sub else None) or (rule.request_type if rule else None) or COMPLAINT
    row.module_code = rule.module_code if rule else None
    row.chosen = chosen
    await db.flush()
    return row


async def add_topics(db: AsyncSession, tenant_id: str, tickets: List[GrvTicket], items: List[Dict]) -> None:
    """Adds the sub-category, request type and owning module to complaints on their way to a screen."""
    known, rules, subs = await topics(db, [t.id for t in tickets]), await kind_rules(db, tenant_id), await subcategories(db, tenant_id)
    names = await module_names(db)
    for t, item in zip(tickets, items):
        topic, rule = known.get(t.id), rules.get(t.category_code)
        sub = subs.get((t.category_code, topic.subcategory_code)) if topic and topic.subcategory_code else None
        module = topic.module_code if topic else (rule.module_code if rule else None)
        item.update({"subcategoryCode": sub.code if sub else None, "subcategoryEn": sub.name_en if sub else None,
                     "subcategoryTe": sub.name_te if sub else None,
                     "requestType": topic.request_type if topic else (rule.request_type if rule else COMPLAINT),
                     "moduleCode": module, "moduleName": names.get(module or "")})


async def request_type_is(db: AsyncSession, tenant_id: str, request_type: str):
    """SQL condition: complaints of this request type. Ones filed before request types were kept follow their kind."""
    rules = await kind_rules(db, tenant_id)
    kinds = [c for c in await categories(db, tenant_id) if (rules[c].request_type if c in rules else COMPLAINT) == request_type]
    mine = select(GrvTicketTopic.ticket_id).where(GrvTicketTopic.tenant_id == tenant_id)
    return or_(GrvTicket.id.in_(mine.where(GrvTicketTopic.request_type == request_type)),
               and_(GrvTicket.category_code.in_(kinds or ["-"]), GrvTicket.id.not_in(mine)))


async def module_names(db: AsyncSession) -> Dict[str, str]:
    return {c: n for c, n in (await db.execute(select(ModuleModel.code, ModuleModel.name).order_by(ModuleModel.display_order))).all()}


def sub_dict(s: GrvSubcategory) -> Dict[str, Any]:
    return {"code": s.code, "nameEn": s.name_en, "nameTe": s.name_te, "requestType": s.request_type, "slaHours": s.sla_hours,
            "keywords": loads(s.keywords_json, []), "isActive": s.is_active}


# ------------------------------------------------------------------------------------------------
# Keeping the list (the grievance cell)
# ------------------------------------------------------------------------------------------------

async def describe_kinds(db: AsyncSession, tenant_id: str, cats: List[GrvCategory]) -> List[Dict]:
    depts, rules, subs = await departments(db, tenant_id), await kind_rules(db, tenant_id), await subcategories(db, tenant_id)
    names, office = await module_names(db), set(await get_setting(db, tenant_id, OFFICE_KINDS))
    chains = {c.code: [u for u in loads(rules[c.code].escalation_json, []) if u] if c.code in rules else [] for c in cats}
    who = await people(db, [u for d in depts.values() for u in loads(d.escalation_json, [])] + [u for chain in chains.values() for u in chain])
    out = []
    for c in cats:
        r, d = rules.get(c.code), depts.get(c.department_code)
        own = chains[c.code]
        out.append({
            "code": c.code, "nameEn": c.name_en, "nameTe": c.name_te, "icon": c.icon, "isActive": c.is_active,
            "departmentCode": c.department_code, "departmentEn": d.name_en if d else c.department_code, "departmentTe": d.name_te if d else None,
            "slaHours": c.sla_hours, "defaultPriority": c.default_priority, "keywords": loads(c.keywords_json, []),
            "requestType": r.request_type if r else COMPLAINT, "moduleCode": r.module_code if r else None,
            "moduleName": names.get(r.module_code or "") if r else None, "onSite": c.code not in office,
            "escalation": own, "ownEscalation": bool(own),
            "movesUpTo": [short_name(who.get(u)) or u for u in chain_of(d, r)],
            "subcategories": [sub_dict(s) for (cat, _), s in subs.items() if cat == c.code],
        })
    return out


@router.get("")
async def list_kinds(search: Optional[str] = Query(None), department_code: Optional[str] = Query(None, alias="departmentCode"),
                     request_type: Optional[str] = Query(None, alias="requestType"), module_code: Optional[str] = Query(None, alias="moduleCode"),
                     skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Every kind of complaint with its rules and sub-categories. A search also finds a kind by one of its sub-categories."""
    ctx.require("ticket.view")
    K, R, S = GrvCategory, GrvCategoryRule, GrvSubcategory
    stmt = select(K).outerjoin(R, (R.tenant_id == K.tenant_id) & (R.category_code == K.code)).where(K.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        within = select(S.category_code).where(S.tenant_id == ctx.tenant_id, or_(S.name_en.ilike(like), S.name_te.ilike(like)))
        stmt = stmt.where(or_(K.name_en.ilike(like), K.name_te.ilike(like), K.code.ilike(like), K.code.in_(within)))
    if department_code:
        stmt = stmt.where(K.department_code == department_code.upper())
    if request_type:
        stmt = stmt.where(func.coalesce(R.request_type, COMPLAINT) == request_type.upper())
    if module_code:
        stmt = stmt.where(R.module_code == module_code.upper())
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(K.id).order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.order_by(K.sort_order, K.code).offset(skip).limit(limit))).scalars().all()
    return page(await describe_kinds(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.get("/modules")
async def list_modules(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The platform's modules, to name the one that owns a kind of work."""
    ctx.require("ticket.view")
    return [{"code": c, "name": n} for c, n in (await module_names(db)).items()]


def _code(name: str, taken: Iterable[str]) -> str:
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:32] or "KIND"
    code, n, used = base, 2, set(taken)
    while code in used:
        code, n = f"{base}_{n}", n + 1
    return code


async def _kind(db: AsyncSession, tenant_id: str, code: str) -> GrvCategory:
    c = await db.scalar(select(GrvCategory).where(GrvCategory.tenant_id == tenant_id, GrvCategory.code == code.upper()).with_for_update())
    if c is None:
        raise not_found("That kind of complaint was not found.")
    return c


async def _save_rule(db: AsyncSession, ctx: GrvContext, c: GrvCategory, payload: KindRuleIn) -> None:
    if payload.module_code and payload.module_code.upper() not in await module_names(db):
        raise bad_request("Choose the owning module from the list.")
    chain = list(dict.fromkeys(u.strip() for u in payload.escalation if u and u.strip()))
    if chain:
        found = set((await db.execute(select(User.username).where(User.tenant_id == ctx.tenant_id, User.username.in_(chain),
                                                                  User.is_active.is_(True)))).scalars().all())
        missing = [u for u in chain if u not in found]
        if missing:
            raise bad_request("No active account for: " + ", ".join(missing) + ".")
    r = await db.scalar(select(GrvCategoryRule).where(GrvCategoryRule.tenant_id == ctx.tenant_id, GrvCategoryRule.category_code == c.code))
    if r is None:
        r = GrvCategoryRule(tenant_id=ctx.tenant_id, category_code=c.code)
        db.add(r)
    r.request_type, r.module_code = payload.request_type, (payload.module_code or "").upper() or None
    r.escalation_json, r.updated_by = dumps(chain), ctx.username
    if payload.keywords:
        c.keywords_json = dumps([k.strip().lower() for k in payload.keywords if k and k.strip()])
    elif payload.keywords is not None and loads(c.keywords_json, []):
        raise bad_request("Give at least one word. A kind with none is where unsorted complaints go.")
    c.sla_hours, c.default_priority, c.is_active = payload.sla_hours, payload.default_priority, payload.is_active
    # proof of the work has one home, the rule on the Rules screen; this only adds or takes out this kind
    office = list(await get_setting(db, ctx.tenant_id, OFFICE_KINDS))
    wanted = [k for k in office if k != c.code] + ([] if payload.on_site else [c.code])
    if set(wanted) != set(office):
        row = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == ctx.tenant_id, GrvSetting.key == OFFICE_KINDS))
        if row is None:
            row = GrvSetting(tenant_id=ctx.tenant_id, key=OFFICE_KINDS)
            db.add(row)
        row.value_json, row.updated_by = dumps(wanted), ctx.username


@router.post("", status_code=201)
async def add_kind(payload: KindCreate, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    if payload.department_code.upper() not in await departments(db, ctx.tenant_id):
        raise bad_request("Choose the department that takes it.")
    cats = await categories(db, ctx.tenant_id)
    if any(c.name_en.lower() == payload.name_en.lower() for c in cats.values()):
        raise conflict("There is already a kind with that name.")
    c = GrvCategory(tenant_id=ctx.tenant_id, code=_code(payload.name_en, cats), department_code=payload.department_code.upper(), name_en=payload.name_en,
                    name_te=payload.name_te or payload.name_en, sla_hours=payload.sla_hours, default_priority=payload.default_priority,
                    # its own name is the first word that points to it: a kind with no words is where unsorted complaints go
                    keywords_json=dumps([payload.name_en.lower()]), sort_order=max([x.sort_order for x in cats.values()], default=0) + 1)
    db.add(c)
    await db.flush()
    payload.keywords = payload.keywords or None
    await _save_rule(db, ctx, c, payload)
    await db.commit()
    return (await describe_kinds(db, ctx.tenant_id, [c]))[0]


@router.put("/{category_code}")
async def save_kind(category_code: str, payload: KindRuleIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The rules of one kind. New complaints follow them at once; an open one keeps its time limit but moves up the new chain."""
    ctx.require("settings.manage")
    c = await _kind(db, ctx.tenant_id, category_code)
    await _save_rule(db, ctx, c, payload)
    await db.commit()
    return (await describe_kinds(db, ctx.tenant_id, [c]))[0]


@router.post("/{category_code}/subcategories", status_code=201)
async def add_subcategory(category_code: str, payload: SubcategoryIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    c = await _kind(db, ctx.tenant_id, category_code)
    subs = [s for s in (await subcategories(db, ctx.tenant_id, c.code)).values()]
    if any(s.name_en.lower() == payload.name_en.lower() for s in subs):
        raise conflict(f"\u201c{payload.name_en}\u201d is already on the list.")
    s = GrvSubcategory(tenant_id=ctx.tenant_id, category_code=c.code, code=_code(payload.name_en, [x.code for x in subs]), sort_order=len(subs))
    _fill(s, payload, ctx)
    db.add(s)
    await db.commit()
    return (await describe_kinds(db, ctx.tenant_id, [c]))[0]


@router.put("/{category_code}/subcategories/{code}")
async def save_subcategory(category_code: str, code: str, payload: SubcategoryIn, ctx: GrvContext = Depends(grv_context),
                           db: AsyncSession = Depends(get_write_db)):
    """A sub-category taken out of use stays on the complaints that already have it."""
    ctx.require("settings.manage")
    c = await _kind(db, ctx.tenant_id, category_code)
    subs = await subcategories(db, ctx.tenant_id, c.code)
    s = subs.get((c.code, code.upper()))
    if s is None:
        raise not_found("That sub-category was not found.")
    if any(x is not s and x.name_en.lower() == payload.name_en.lower() for x in subs.values()):
        raise conflict(f"\u201c{payload.name_en}\u201d is already on the list.")
    _fill(s, payload, ctx)
    await db.commit()
    return (await describe_kinds(db, ctx.tenant_id, [c]))[0]


def _fill(s: GrvSubcategory, p: SubcategoryIn, ctx: GrvContext) -> None:
    s.name_en, s.name_te, s.request_type, s.sla_hours = p.name_en, p.name_te or p.name_en, p.request_type, p.sla_hours
    s.keywords_json, s.is_active, s.updated_by = dumps([k.strip().lower() for k in p.keywords if k and k.strip()]), p.is_active, ctx.username
