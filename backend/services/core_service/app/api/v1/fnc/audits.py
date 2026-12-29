"""
Third-party audits (SRS FNC-FR-009): agencies on the city's panel look at hospitals, high-risk and crowded buildings at a shorter turn than the fire cell can.
The fire cell asks for one, puts the agency's report on record, and an officer accepts it before its findings count.
"""
import datetime
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, counted, day_text, not_found, page, paginate, today, utcnow
from app.db.fnc_safety_models import FncAudit, FncAuditor, FncBuilding
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .findings import settle, tell_missing
from .register import get_building, note, rate
from .rules import Ctx, fnc_ctx, iso, loads, need_staff, next_number, settings_of
from .visits import DecideIn

router = APIRouter()


def audit_json(x: FncAudit) -> Dict[str, Any]:
    day, waiting = today(), x.state in ("ASKED", "RETURNED")
    return {"auditNo": x.audit_no, "buildingNo": x.building_no, "licenceNo": x.licence_no, "auditor": x.auditor, "why": x.why, "state": x.state, "askedBy": x.asked_by, "askedAt": iso(x.asked_at), "dueOn": x.due_on, "late": waiting and x.due_on < day,
            "daysLeft": (x.due_on - day).days if waiting else None, "visitedOn": x.visited_on, "found": loads(x.found_json, []), "photos": loads(x.photos_json, []), "summary": x.summary, "reportedAt": iso(x.reported_at), "decidedBy": x.decided_by,
            "decidedAt": iso(x.decided_at), "decisionNote": x.decision_note}


def _auditor(x: FncAuditor) -> Dict[str, Any]:
    return {"licenceNo": x.licence_no, "name": x.name, "person": x.person, "mobile": x.mobile, "validTo": x.valid_to, "state": x.state, "note": x.note, "ended": x.valid_to < today(), "usable": x.state == "ACTIVE" and x.valid_to >= today()}


@router.get("/auditors")
async def list_auditors(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    X = FncAuditor
    q = select(X).where(X.tenant_id == ctx.tenant_id)
    if search and search.strip():
        q = q.where(or_(*[c.ilike(f"%{search.strip()}%") for c in (X.name, X.licence_no, X.person)]))
    rows, total = await paginate(db, q.order_by(X.name), skip, limit)
    return page([_auditor(x) for x, in rows], total, skip, limit)


class AuditorIn(CamelModel):
    licence_no: str = Field(min_length=3, max_length=60)
    name: str = Field(min_length=3, max_length=150)
    person: str = Field(min_length=3, max_length=150)
    mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    valid_to: datetime.date
    active: bool = True
    note: Optional[str] = Field(None, max_length=500)


@router.post("/auditors")
async def save_auditor(p: AuditorIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """Puts an agency on the panel, or changes the one with this licence. Taking one off the panel needs a reason."""
    need_staff(ctx)
    X, no, said = FncAuditor, p.licence_no.strip().upper(), (p.note or "").strip()
    if not p.active and len(said) < 5:
        raise bad_request("Write why this agency is taken off the panel.")
    x = await db.scalar(select(X).where(X.tenant_id == ctx.tenant_id, X.licence_no == no).with_for_update())
    if x is None:
        x = X(tenant_id=ctx.tenant_id, licence_no=no)
        db.add(x)
    x.name, x.person, x.mobile, x.valid_to, x.state, x.note, x.changed_by, x.changed_at = p.name.strip(), p.person.strip(), p.mobile, p.valid_to, "ACTIVE" if p.active else "SUSPENDED", said or None, ctx.name, utcnow()
    await db.commit()
    return _auditor(x)


@router.get("/audits")
async def list_audits(search: Optional[str] = Query(None), view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """`view`: WAITING (for the agency's report), LATE, LOOK (reports to accept) or DONE."""
    need_staff(ctx)
    X, B, day = FncAudit, FncBuilding, today()
    base = select(X, B).join(B, and_(B.tenant_id == X.tenant_id, B.building_no == X.building_no)).where(X.tenant_id == ctx.tenant_id)
    if search and search.strip():
        base = base.where(or_(*[c.ilike(f"%{search.strip()}%") for c in (X.audit_no, X.building_no, X.auditor, B.name, B.address)]))
    waiting = X.state.in_(("ASKED", "RETURNED"))
    views = {"WAITING": [waiting], "LATE": [waiting, X.due_on < day], "LOOK": [X.state == "REPORTED"], "DONE": [X.state == "ACCEPTED"]}
    counts = {"ALL": (await paginate(db, base, 0, 1))[1], **{k: (await paginate(db, base.where(*v), 0, 1))[1] for k, v in views.items()}}
    rows, total = await paginate(db, base.where(*views.get(view or "", [])).order_by(X.asked_at.desc(), X.audit_no.desc()), skip, limit)
    return {**page([{**audit_json(x), "name": b.name, "address": b.address, "grade": b.grade} for x, b in rows], total, skip, limit), "counts": counts}


class AuditAskIn(CamelModel):
    licence_no: str = Field(min_length=3, max_length=60)
    due_on: Optional[datetime.date] = None
    why: Optional[str] = Field(None, max_length=300)


@router.post("/buildings/{no}/audits", status_code=201)
async def ask_audit(no: str, p: AuditAskIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    s, b = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, no, lock=True)
    X = FncAudit
    if b.state == "GONE":
        raise conflict("This building is off the register.")
    if await db.scalar(select(X.id).where(X.tenant_id == ctx.tenant_id, X.building_no == no, X.state != "ACCEPTED").limit(1)):
        raise conflict("An audit of this building has been asked for already.")
    who = await db.scalar(select(FncAuditor).where(FncAuditor.tenant_id == ctx.tenant_id, FncAuditor.licence_no == p.licence_no.strip().upper()))
    if who is None or not _auditor(who)["usable"]:
        raise bad_request("Choose an agency that is on the panel and whose licence has not ended.")
    due = p.due_on or today() + datetime.timedelta(days=int(s["audits"]["reportDays"]))
    if due < today():
        raise bad_request("Choose today or a later day for the report.")
    x = X(tenant_id=ctx.tenant_id, audit_no=f"{ctx.tenant_id}-FA-{await next_number(db, ctx.tenant_id, 'audit'):05d}", building_no=no, licence_no=who.licence_no, auditor=who.name, why=(p.why or "").strip() or None, state="ASKED", asked_by=ctx.name,
          asked_at=utcnow(), due_on=due, found_json="[]", photos_json="[]")
    db.add(x)
    note(db, ctx.tenant_id, no, "AUDIT", f"Audit asked of {who.name}, report by {day_text(due)}", ctx.name)
    await db.commit()
    return audit_json(x)


async def _get(db: AsyncSession, ctx: Ctx, no: str) -> FncAudit:
    need_staff(ctx)
    x = await db.scalar(select(FncAudit).where(FncAudit.tenant_id == ctx.tenant_id, FncAudit.audit_no == no).with_for_update())
    if x is None:
        raise not_found("No such audit.")
    return x


class MissingIn(CamelModel):
    code: str = Field(min_length=2, max_length=30)
    note: Optional[str] = Field(None, max_length=1000)


class AuditReportIn(CamelModel):
    visited_on: datetime.date
    summary: str = Field(min_length=10, max_length=2000)
    missing: List[MissingIn] = Field(default_factory=list, max_length=60)
    papers: List[str] = Field(min_length=1, max_length=20)


@router.post("/audits/{no}/report")
async def audit_report(no: str, p: AuditReportIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The agency's report, put on record with its photos. `missing`: what it found not in place."""
    x = await _get(db, ctx, no)
    if x.state not in ("ASKED", "RETURNED"):
        raise conflict("This audit has its report already.")
    if p.visited_on > today() or p.visited_on < x.asked_at.date() - datetime.timedelta(days=1):
        raise bad_request("The agency's visit lies between the day the audit was asked for and today.")
    s, b = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, x.building_no)
    names = {c["code"]: c["en"] for c in s["checklist"] + s["checklist.more"]}
    if any(m.code not in names for m in p.missing):
        raise bad_request("Choose the missing measures from the list.")
    x.photos_json = json.dumps(await need_files(db, ctx.tenant_id, [b.building_no], p.papers))
    x.found_json = json.dumps([{"code": m.code, "en": names[m.code], "note": (m.note or "").strip() or None} for m in {m.code: m for m in p.missing}.values()], ensure_ascii=False)
    x.state, x.visited_on, x.summary, x.reported_by, x.reported_at, x.decision_note = "REPORTED", p.visited_on, p.summary.strip(), ctx.username, utcnow(), None
    note(db, ctx.tenant_id, b.building_no, "AUDIT", f"Report of {x.auditor} received: " + (counted(len(p.missing), "measure") + " missing" if p.missing else "every measure in place"), ctx.name)
    await db.commit()
    return audit_json(x)


@router.post("/audits/{no}/decide")
async def audit_decide(no: str, p: DecideIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """An officer accepts the report, and what it found becomes the owner's to put right; or it goes back to the agency."""
    x, said = await _get(db, ctx, no), (p.note or "").strip()
    if x.state != "REPORTED":
        raise conflict("There is no report to accept here.")
    s, b = await settings_of(db, ctx.tenant_id), await get_building(db, ctx, x.building_no, lock=True)
    if not p.accept and len(said) < 5:
        raise bad_request("Write what the agency has to look at again.")
    x.decided_by, x.decided_at, x.decision_note, x.state = ctx.name, utcnow(), said or None, "ACCEPTED" if p.accept else "RETURNED"
    if not p.accept:
        x.due_on = max(x.due_on, today() + datetime.timedelta(days=7))
        note(db, ctx.tenant_id, b.building_no, "AUDIT", f"Report {x.audit_no} sent back to {x.auditor}: {said}", ctx.name)
    else:
        due = today() + datetime.timedelta(days=int(s["deficiencyDays"].get(b.grade, 30)))
        n = await settle(db, {f["code"]: {"ok": False, "en": f["en"], "note": f["note"]} for f in loads(x.found_json, [])}, tenant_id=ctx.tenant_id, building_no=b.building_no, app_no=None, source="AUDIT", source_no=x.audit_no, due=due, by=ctx.name)
        b.audited_on = x.visited_on
        note(db, ctx.tenant_id, b.building_no, "AUDIT", f"Report {x.audit_no} of {x.auditor} accepted" + (f": {counted(n['new'], 'measure')} to put right by {day_text(due)}" if n["new"] else ""), ctx.name)
        if n["new"]:
            await tell_missing(db, b, n["new"], due)
        await rate(db, s, b, ctx.name)
    await db.commit()
    return audit_json(x)
