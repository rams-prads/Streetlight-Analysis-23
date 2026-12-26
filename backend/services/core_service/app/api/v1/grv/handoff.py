"""
Complaints handed to the module that owns the work (SRS GRV-FR-011 and 014, WTR-FR-028, PTX-FR-031, UCH-FR-013; I-08).

A complaint is made once and worked on once. Its kind says which module does the work, and as what; that module gets a record of its
own, with its number, and works on it with its own people and rules. What happens there comes back here (relay), and the citizen
hears of it from this desk alone. What this desk changes (a new date, another kind, a reopening) goes there. The two always share
one time limit: the earlier of the two.

The rules are data, kept by the grievance cell. Solid Waste, Engineering, Street Lights and the others join the table MODULES once
they have something to receive a complaint with; until then their departments work on complaints here.
"""
import datetime
import shutil
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_handoff_models import GrvHandoff, GrvHandoffRule
from app.db.grv_models import GrvCategory, GrvEvidence, GrvTicket, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import HandoffRulesIn
from .common import (
    OPEN_STATES, PRIORITY_RANK, GrvContext, add_event, bad_request, categories, departments, get_setting, grv_context, ist_text, not_found, page,
    tell_citizen, tell_staff, ward_at,
)
from .fixing import mark_fixed
from .taxonomy import module_names, subcategories, topics

router = APIRouter()

WITH_MODULE, NEEDS_NUMBER, DONE, RETURNED, WITHDRAWN = "WITH_MODULE", "NEEDS_NUMBER", "DONE", "RETURNED", "WITHDRAWN"
MODULES = ("WTR", "PTX", "UCH", "TPL")
NUMBER_NAME = {"WTR": "consumer number", "PTX": "property number", "UCH": "account, fine, booking or ticket number", "TPL": "place on the map or property number"}


# ------------------------------------------------------------------------------------------------
# The rules
# ------------------------------------------------------------------------------------------------

async def _rules(db: AsyncSession, tenant_id: str, category_code: Optional[str] = None) -> Dict[Tuple[str, str], GrvHandoffRule]:
    stmt = select(GrvHandoffRule).where(GrvHandoffRule.tenant_id == tenant_id, GrvHandoffRule.is_active.is_(True))
    if category_code:
        stmt = stmt.where(GrvHandoffRule.category_code == category_code)
    return {(r.category_code, r.subcategory_code): r for r in (await db.execute(stmt)).scalars().all()}


async def rule_for(db: AsyncSession, t: GrvTicket) -> Optional[GrvHandoffRule]:
    """The rule of its sub-category, else of its kind; none where hand-over to that module is switched off."""
    rules = await _rules(db, t.tenant_id, t.category_code)
    if not rules:
        return None
    topic = (await topics(db, [t.id])).get(t.id)
    rule = rules.get((t.category_code, topic.subcategory_code or "" if topic else "")) or rules.get((t.category_code, ""))
    on = await get_setting(db, t.tenant_id, "handoff.modules")
    return rule if rule and on.get(rule.module_code, rule.module_code not in on) else None  # a module added after the city saved this is on


async def handoffs_of(db: AsyncSession, ticket_ids: Iterable[str]) -> Dict[str, GrvHandoff]:
    wanted = list(ticket_ids)
    if not wanted:
        return {}
    return {h.ticket_id: h for h in (await db.execute(select(GrvHandoff).where(GrvHandoff.ticket_id.in_(wanted)))).scalars().all()}


async def handoff_of(db: AsyncSession, t: GrvTicket) -> Optional[GrvHandoff]:
    return (await handoffs_of(db, [t.id])).get(t.id)


async def with_module(db: AsyncSession, t: GrvTicket) -> Optional[GrvHandoff]:
    """The hand-over in force: another module is working on this complaint."""
    h = await handoff_of(db, t)
    return h if h and h.status == WITH_MODULE else None


async def tickets_of(db: AsyncSession, tenant_id: str, module_code: str, refs: Iterable[str]) -> Dict[str, List[str]]:
    """The complaints behind each of a module's records."""
    wanted = list(refs)
    if not wanted:
        return {}
    out: Dict[str, List[str]] = {}
    for ref, no in (await db.execute(select(GrvHandoff.module_ref, GrvTicket.ticket_no).join(GrvTicket, GrvTicket.id == GrvHandoff.ticket_id).where(
            GrvHandoff.tenant_id == tenant_id, GrvHandoff.module_code == module_code, GrvHandoff.module_ref.in_(wanted),
            GrvHandoff.status.in_([WITH_MODULE, DONE])).order_by(GrvTicket.created_at))).all():
        out.setdefault(ref, []).append(no)
    return out


# ------------------------------------------------------------------------------------------------
# From this desk to the module
# ------------------------------------------------------------------------------------------------

def share_photo(tenant_id: str, ref: Optional[str], source: str, target: str) -> None:
    """Each module keeps its own files, so a photo that goes along is copied. A missing file is left missing."""
    if not ref:
        return
    from app.api.v1.ptx.admin import STORAGE_DIR as ptx
    from app.api.v1.tpl.uploads import STORAGE_DIR as tpl
    from app.api.v1.uch.uploads import STORAGE_DIR as uch
    from app.api.v1.water.admin import STORAGE_DIR as wtr
    from .admin import REF_PATTERN, STORAGE_DIR as grv
    places = {"GRV": grv, "WTR": wtr, "PTX": ptx, "UCH": uch, "TPL": tpl}
    old, new = places[source] / tenant_id / ref, places[target] / tenant_id / ref
    if REF_PATTERN.match(ref) and old.is_file() and not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(old, new)


async def hand_over(db: AsyncSession, t: GrvTicket, number: Optional[str] = None) -> Optional[GrvHandoff]:
    """Gives the complaint to the module that owns it, if a rule says so. Takes over that module's officer and the earlier date.
    Without enough to go on (whose property?) it stays here, marked, until someone adds the number."""
    rule = await rule_for(db, t)
    h = await handoff_of(db, t)
    if rule is None or (h and h.status == WITH_MODULE):
        return h if h and h.status == WITH_MODULE else None
    if h is None:
        h = GrvHandoff(tenant_id=t.tenant_id, ticket_id=t.id)
        db.add(h)
    h.module_code, h.work_code, h.subject_no = rule.module_code, rule.work_code, (number or "").strip().upper() or h.subject_no
    h.module_ref, h.incident_no, h.note, h.status = None, None, None, NEEDS_NUMBER
    share_photo(t.tenant_id, t.photo_ref, "GRV", rule.module_code)
    names = await module_names(db)
    module = names.get(rule.module_code, rule.module_code)
    if rule.module_code == "WTR":
        person = await _to_water(db, t, h)
    elif rule.module_code == "UCH":
        person = await _to_user_charges(db, t, h)
    elif rule.module_code == "TPL":
        person = await _to_town_planning(db, t, h)
    else:
        person = await _to_property_tax(db, t, h)
    if h.status == NEEDS_NUMBER:
        h.note = f"Needs the {NUMBER_NAME[h.module_code]} before {module} can take it"
        add_event(db, "system", t, "NUMBER_NEEDED", h.note, internal=True)
        await db.flush()
        return h
    h.handed_at = utcnow()
    if person:
        t.assigned_to, t.assigned_at = person, utcnow()
        t.status = "ASSIGNED" if t.status == "OPEN" else t.status
    add_event(db, "system", t, "HANDED_OVER", f"With {module}, their number {h.module_ref}", data={"module": h.module_code, "ref": h.module_ref, "dueNow": t.sla_due_at})
    await db.flush()
    return h


def _take_date(t: GrvTicket, due: datetime.datetime) -> None:
    if due < t.sla_due_at:
        t.sla_hours = max(round((due - t.created_at).total_seconds() / 3600, 1), 1) if not t.reopen_count else t.sla_hours
        t.sla_due_at = due


async def _to_water(db: AsyncSession, t: GrvTicket, h: GrvHandoff) -> Optional[str]:
    from app.api.v1.water.calls import call_of, receive
    from app.db.water_call_models import WaterIncident
    c = await receive(db, t.tenant_id, ticket_no=t.ticket_no, work_code=h.work_code, ward_id=t.ward_id, number=h.subject_no, text=t.description, name=t.complainant_name,
                      mobile=t.mobile, address=", ".join(x for x in (t.address, t.landmark) if x) or None, lat=t.latitude, lng=t.longitude, photo_ref=t.photo_ref,
                      due_at=t.sla_due_at)
    if c is None:
        return None
    call = await call_of(db, c)
    h.module_ref, h.status = c.complaint_no, WITH_MODULE
    if call.incident_id:
        incident = await db.get(WaterIncident, call.incident_id)
        h.incident_no = incident.incident_no
        add_event(db, "Water", t, "AREA_PROBLEM", _area_text(incident.incident_no, incident.title, incident.eta_at))
    if call.emergency and PRIORITY_RANK.get("URGENT", 0) > PRIORITY_RANK.get(t.priority, 0):
        t.priority = "URGENT"
    _take_date(t, c.sla_due_at)
    return c.assigned_to


async def _to_property_tax(db: AsyncSession, t: GrvTicket, h: GrvHandoff) -> Optional[str]:
    from app.api.v1.ptx.complaints import receive
    c, how, upin = await receive(db, t.tenant_id, ticket_no=t.ticket_no, category=h.work_code, number=h.subject_no, text=t.description, mobile=t.mobile,
                                 citizen=t.citizen_username, due_at=t.sla_due_at)
    if c is None:
        return None
    h.module_ref, h.status, h.subject_no = c.complaint_no, WITH_MODULE, upin
    add_event(db, "system", t, "PROPERTY_FOUND", f"Property {upin}, {how}", internal=True)
    _take_date(t, c.due_at)
    return None


async def _to_user_charges(db: AsyncSession, t: GrvTicket, h: GrvHandoff) -> Optional[str]:
    from app.api.v1.uch.recovery import receive
    d, how, number = await receive(db, t.tenant_id, ticket_no=t.ticket_no, category=h.work_code, number=h.subject_no, text=t.description, mobile=t.mobile,
                                   citizen=t.citizen_username, due_at=t.sla_due_at)
    if d is None:
        return None
    h.module_ref, h.status, h.subject_no = d.dispute_no, WITH_MODULE, number
    add_event(db, "system", t, "ACCOUNT_FOUND", f"About {number}, {how}", internal=True)
    _take_date(t, d.due_at)
    return None


async def _to_town_planning(db: AsyncSession, t: GrvTicket, h: GrvHandoff) -> Optional[str]:
    from app.api.v1.tpl.enforce import receive
    c = await receive(db, t.tenant_id, ticket_no=t.ticket_no, work_code=h.work_code, number=h.subject_no, text=t.description, lat=t.latitude, lng=t.longitude, ward_id=t.ward_id,
                      address=", ".join(x for x in (t.address, t.landmark) if x) or None, photo_ref=t.photo_ref)
    if c is None:
        return None
    h.module_ref, h.status = c.case_no, WITH_MODULE
    return None


def _module_desk(module_code: str) -> Any:
    """What the module that has the complaint listens to: withdrawn, changed, opened again."""
    from app.api.v1.ptx import complaints as ptx
    from app.api.v1.tpl import enforce as tpl
    from app.api.v1.uch import recovery as uch
    return {"UCH": uch, "TPL": tpl}.get(module_code, ptx)


def _area_text(no: str, title: str, eta: datetime.datetime) -> str:
    return f"Part of a known problem in the area ({no}): {title.rstrip('. ')}. Expected to be fixed by {ist_text(eta)}"


async def withdraw(db: AsyncSession, t: GrvTicket, reason: str) -> None:
    """The module need not work on it any more."""
    h = await handoff_of(db, t)
    if h is None or h.status in (DONE, WITHDRAWN):
        return
    if h.status == WITH_MODULE:
        text = f"{t.ticket_no}: {reason}"
        if h.module_code == "WTR":
            from app.api.v1.water.calls import desk_withdrew
            await desk_withdrew(db, t.tenant_id, h.module_ref, text)
        elif await _alone(db, h):
            await _module_desk(h.module_code).desk_withdrew(db, t.tenant_id, h.module_ref, text)
    h.status, h.note = WITHDRAWN, reason
    await db.flush()


async def _alone(db: AsyncSession, h: GrvHandoff) -> bool:
    """Is this the only complaint behind the module's record?"""
    return not await db.scalar(select(GrvHandoff.id).where(GrvHandoff.tenant_id == h.tenant_id, GrvHandoff.module_code == h.module_code, GrvHandoff.id != h.id,
                                                           GrvHandoff.module_ref == h.module_ref, GrvHandoff.status == WITH_MODULE))


async def follow_topic(db: AsyncSession, t: GrvTicket, reason: str) -> None:
    """The kind of complaint changed: the module is told, or it goes to another one."""
    h, rule = await handoff_of(db, t), await rule_for(db, t)
    if h and h.status == WITH_MODULE and rule and rule.module_code == h.module_code == "WTR":
        from app.api.v1.water.calls import desk_changed
        h.work_code = rule.work_code
        await desk_changed(db, t.tenant_id, h.module_ref, work_code=rule.work_code, due_at=t.sla_due_at, note=f"The grievance desk changed the kind: {reason}")
        return
    if h and h.status == WITH_MODULE and rule and (rule.module_code, rule.work_code) == (h.module_code, h.work_code):
        await send_change(db, t)
        return
    await withdraw(db, t, reason)
    await hand_over(db, t)


async def send_change(db: AsyncSession, t: GrvTicket, note: Optional[str] = None, *, place: bool = False, answer: Optional[str] = None, level: Optional[int] = None) -> None:
    """A new date or place, the citizen's answer, or how far up it has gone."""
    h = await handoff_of(db, t)
    if h is None or h.status not in (WITH_MODULE, DONE):
        return
    due = t.sla_due_at if h.status == WITH_MODULE else None
    if h.module_code == "WTR":
        from app.api.v1.water.calls import desk_changed
        await desk_changed(db, t.tenant_id, h.module_ref, due_at=due, lat=t.latitude if place else None, lng=t.longitude if place else None,
                           ward_id=t.ward_id if place else None, answer_=answer, level=level, note=note)
    else:
        await _module_desk(h.module_code).desk_changed(db, t.tenant_id, h.module_ref, due_at=due, level=level, note=note)


async def reopened(db: AsyncSession, t: GrvTicket, reason: str) -> None:
    """Not fixed after all: the module works on it again."""
    h = await handoff_of(db, t)
    if h is None or h.status == RETURNED:
        return
    if h.status == DONE:
        h.status = WITH_MODULE
        if h.module_code == "WTR":
            from app.api.v1.water.calls import desk_reopened
            await desk_reopened(db, t.tenant_id, h.module_ref, reason, t.sla_due_at)
        else:
            await _module_desk(h.module_code).desk_reopened(db, t.tenant_id, h.module_ref, reason, t.sla_due_at)
        await db.flush()
    elif h.status == WITHDRAWN:
        await hand_over(db, t)


# ------------------------------------------------------------------------------------------------
# From the module back to the citizen
# ------------------------------------------------------------------------------------------------

async def relay(db: AsyncSession, tenant_id: str, module_code: str, ref: str, step: str, actor: str, **m: Any) -> None:
    """One step the module took, put on every complaint behind its record, and told to the citizen. Does not commit."""
    rows = (await db.execute(select(GrvHandoff, GrvTicket).join(GrvTicket, GrvTicket.id == GrvHandoff.ticket_id).where(
        GrvHandoff.tenant_id == tenant_id, GrvHandoff.module_code == module_code, GrvHandoff.module_ref == ref, GrvHandoff.status == WITH_MODULE)
        .with_for_update())).all()
    ctx = GrvContext(tenant_id=tenant_id, sub_tenant_id=None, user={}, username=actor, roles=set(), ip=None)
    for h, t in rows:
        if t.status in OPEN_STATES:
            await _step(db, ctx, h, t, step, m)
    await db.flush()


async def _step(db: AsyncSession, ctx: GrvContext, h: GrvHandoff, t: GrvTicket, step: str, m: Dict[str, Any]) -> None:
    before, remark = t.status, (m.get("remark") or "").strip()
    if step == "ASSIGNED":
        t.assigned_to, t.assigned_at = m["person"], utcnow()
        t.status = "ASSIGNED" if t.status == "OPEN" else t.status
        add_event(db, ctx, t, "ASSIGNED", f"Given to {remark}" if remark else None, from_status=before, to_status=t.status, data={"assignedTo": m["person"]}, internal=True)
    elif step == "STARTED":
        _keep_photo(db, ctx, h, t, "BEFORE", m)
        if t.status != "IN_PROGRESS":
            t.status = "IN_PROGRESS"
            add_event(db, ctx, t, "STARTED", remark or None, from_status=before, to_status="IN_PROGRESS")
            await tell_citizen(db, t, "STARTED", "the work has started.", "పని ప్రారంభమైంది.")
    elif step == "RESOLVED":
        _keep_photo(db, ctx, h, t, "AFTER", m)
        h.status = DONE
        await mark_fixed(db, ctx, t, remark, m.get("photo_ref"), m.get("lat"), m.get("lng"), m.get("distance"))
    elif step == "RETURNED":
        h.status, h.note = RETURNED, remark
        dept = (await departments(db, t.tenant_id)).get(t.department_code)
        t.assigned_to = dept.officer_username if dept else None
        t.assigned_at = utcnow() if t.assigned_to else None
        t.status = "ASSIGNED" if t.assigned_to else "OPEN"
        module = (await module_names(db)).get(h.module_code, h.module_code)
        add_event(db, ctx, t, "SENT_BACK", f"{module} says it is not theirs: {remark}", from_status=before, to_status=t.status, internal=True, data={"ref": h.module_ref})
        await tell_staff(db, t, t.assigned_to, "SENT_BACK", f"sent back by {module}: {remark}. Send it to the right department.")
    elif step == "PLACE":
        t.latitude, t.longitude = m["lat"], m["lng"]
        ward_id, source = await ward_at(db, t.tenant_id, t.latitude, t.longitude)
        if ward_id and ward_id != t.ward_id:
            t.ward_id, t.ward_source = ward_id, source
        add_event(db, ctx, t, "PLACE_CORRECTED", remark, internal=True)
    elif step == "DUE":
        if m["due_at"] < t.sla_due_at:
            _take_date(t, m["due_at"])
            add_event(db, ctx, t, "SORTED", f"To be fixed sooner, by {ist_text(t.sla_due_at)}", internal=True)
    elif step == "INCIDENT":
        h.incident_no = m.get("incident_no")
        if h.incident_no:  # the area is told by the module; here it goes on the complaint's own history
            add_event(db, ctx, t, "AREA_PROBLEM", _area_text(h.incident_no, m["title"], m["eta_at"]))


def _keep_photo(db: AsyncSession, ctx: GrvContext, h: GrvHandoff, t: GrvTicket, stage: str, m: Dict[str, Any]) -> None:
    if not m.get("photo_ref"):
        return
    share_photo(t.tenant_id, m["photo_ref"], h.module_code, "GRV")
    db.add(GrvEvidence(tenant_id=t.tenant_id, ticket_id=t.id, work_round=t.reopen_count, stage=stage, photo_ref=m["photo_ref"], latitude=m.get("lat"), longitude=m.get("lng"),
                       distance_m=m.get("distance"), taken_at=None, added_by=ctx.username, added_at=utcnow()))


# ------------------------------------------------------------------------------------------------
# What the screens show
# ------------------------------------------------------------------------------------------------

async def add_handoffs(db: AsyncSession, tickets: List[GrvTicket], items: List[Dict], public: bool) -> None:
    known = await handoffs_of(db, [t.id for t in tickets])
    names = await module_names(db) if known else {}
    for t, item in zip(tickets, items):
        h = known.get(t.id)
        if h is None or h.status == WITHDRAWN or (public and h.status not in (WITH_MODULE, DONE)):
            item["handoff"] = None
            continue
        item["handoff"] = {"moduleCode": h.module_code, "moduleName": names.get(h.module_code, h.module_code), "ref": h.module_ref, "status": h.status, "incidentNo": h.incident_no}
        if not public:
            item["handoff"].update({"subjectNo": h.subject_no, "note": h.note, "handedAt": h.handed_at, "numberName": NUMBER_NAME.get(h.module_code)})


async def refuse_if_with_module(db: AsyncSession, t: GrvTicket) -> None:
    h = await with_module(db, t)
    if h:
        module = (await module_names(db)).get(h.module_code, h.module_code)
        raise bad_request(f"{module} is working on this as {h.module_ref}. It is done there, and what they do shows here.")


async def area_notices(db: AsyncSession, tenant_id: str, ward_id: Optional[str], category_code: Optional[str] = None) -> List[Dict]:
    """Known problems other modules have declared, so every caller hears the same (SRS GRV-FR-014)."""
    from app.api.v1.water.incidents import area_notices as water_notices
    codes = None
    if category_code:
        codes = {r.work_code for r in (await _rules(db, tenant_id, category_code)).values() if r.module_code == "WTR"}
        if not codes:
            return []
    return await water_notices(db, tenant_id, ward_id, codes)


@router.get("/area-incidents")
async def list_area_incidents(ward_id: Optional[str] = Query(None, alias="wardId"), latitude: Optional[float] = Query(None), longitude: Optional[float] = Query(None),
                              category_code: Optional[str] = Query(None, alias="categoryCode"), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What is already known to be wrong in a ward, and when it should be fixed."""
    ctx.require("ticket.create")
    if not ward_id and latitude is not None and longitude is not None:
        ward_id, _ = await ward_at(db, ctx.tenant_id, latitude, longitude)
    if not ward_id and ctx.is_citizen_only:
        return []
    return await area_notices(db, ctx.tenant_id, ward_id, category_code.upper() if category_code else None)


# ------------------------------------------------------------------------------------------------
# Keeping the rules (the grievance cell)
# ------------------------------------------------------------------------------------------------

async def _work_lists(db: AsyncSession, tenant_id: str) -> Dict[str, List[Dict]]:
    from app.api.v1.ptx.assess import codes
    from app.api.v1.tpl.cases import FLOWS
    from app.api.v1.uch.common import get_setting as uch_setting
    from app.api.v1.water.calls import call_types
    return {"WTR": [{"code": k.code, "nameEn": k.name_en, "nameTe": k.name_te} for k in (await call_types(db, tenant_id)).values() if k.is_active],
            "PTX": [{"code": c, "nameEn": k.name_en, "nameTe": k.name_te} for c, k in (await codes(db, tenant_id, "COMPLAINT_CATEGORY")).items()],
            "UCH": [{"code": k["code"], "nameEn": k["name"], "nameTe": k["nameTe"]} for k in (await uch_setting(db, tenant_id, "disputes"))["kinds"]],
            "TPL": [{"code": f.kind, "nameEn": f.label, "nameTe": f.label_te} for f in FLOWS.values() if f.group == "ENFORCE"]}


@router.get("/handoffs/options")
async def handoff_options(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("settings.manage")
    names, on, work = await module_names(db), await get_setting(db, ctx.tenant_id, "handoff.modules"), await _work_lists(db, ctx.tenant_id)
    return [{"code": m, "name": names.get(m, m), "on": bool(on.get(m)), "work": work[m]} for m in MODULES]


async def _kind_rules_view(db: AsyncSession, tenant_id: str, cats: List[GrvCategory]) -> List[Dict]:
    rules, subs, names, work = await _rules(db, tenant_id), await subcategories(db, tenant_id), await module_names(db), await _work_lists(db, tenant_id)
    label = {(m, w["code"]): w["nameEn"] for m, rows in work.items() for w in rows}
    out = []
    for c in cats:
        lines = [{"subcategoryCode": sub or None, "subcategoryEn": subs[(c.code, sub)].name_en if (c.code, sub) in subs else None, "moduleCode": r.module_code,
                  "moduleName": names.get(r.module_code, r.module_code), "workCode": r.work_code, "workName": label.get((r.module_code, r.work_code), r.work_code)}
                 for (cat, sub), r in sorted(rules.items()) if cat == c.code]
        out.append({"categoryCode": c.code, "nameEn": c.name_en, "nameTe": c.name_te, "rules": lines})
    return out


@router.get("/handoffs/rules")
async def list_rules(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("ticket.view")
    stmt = select(GrvCategory).where(GrvCategory.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvCategory.name_en.ilike(like), GrvCategory.name_te.ilike(like), GrvCategory.code.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvCategory.sort_order, GrvCategory.code).offset(skip).limit(limit))).scalars().all()
    return page(await _kind_rules_view(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.put("/handoffs/rules/{category_code}")
async def save_rules(category_code: str, payload: HandoffRulesIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Who does the work on one kind of complaint: for the whole kind, or for some of its sub-categories. Complaints already handed over stay where they are."""
    ctx.require("settings.manage")
    cat = (await categories(db, ctx.tenant_id)).get(category_code.upper())
    if cat is None:
        raise not_found("That kind of complaint was not found.")
    subs, work = await subcategories(db, ctx.tenant_id, cat.code), await _work_lists(db, ctx.tenant_id)
    seen = set()
    for r in payload.rules:
        sub = (r.subcategory_code or "").upper()
        if sub in seen:
            raise bad_request("Each sub-category can go to one place only.")
        seen.add(sub)
        if sub and (cat.code, sub) not in subs:
            raise bad_request(f"Choose from the list under \u201c{cat.name_en}\u201d.")
        if r.work_code not in {w["code"] for w in work.get(r.module_code, [])}:
            raise bad_request("Choose the module, and what it is there, from the lists.")
    have = {r.subcategory_code: r for r in (await db.execute(select(GrvHandoffRule).where(GrvHandoffRule.tenant_id == ctx.tenant_id, GrvHandoffRule.category_code == cat.code))).scalars().all()}
    for sub, row in have.items():
        row.is_active, row.updated_by = sub in seen, ctx.username
    for r in payload.rules:
        sub = (r.subcategory_code or "").upper()
        row = have.get(sub)
        if row is None:
            row = GrvHandoffRule(tenant_id=ctx.tenant_id, category_code=cat.code, subcategory_code=sub)
            db.add(row)
        row.module_code, row.work_code, row.is_active, row.updated_by = r.module_code, r.work_code, True, ctx.username
    await db.commit()
    return (await _kind_rules_view(db, ctx.tenant_id, [cat]))[0]
