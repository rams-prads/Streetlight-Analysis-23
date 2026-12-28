"""
What goes back and forth on an application: the one consolidated shortfall that stops the clock, and appeals (SRS BPM-FR-011); permits given on the owner's
own word, open for objections, and what happens when that word was false (BPM-FR-010).
"""
import datetime
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, commas, conflict, forbidden, not_found, page, paginate, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmAppeal, BpmObjection, BpmShortfall
from app.db.models import Tenant
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .more import loads, more_of
from .money import book
from .rules import Ctx, add_event, bpm_ctx, describe, get_app, iso, need_staff, next_number, settings_of, tell_all

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# The shortfall
# ------------------------------------------------------------------------------------------------

class AskIn(CamelModel):
    items: List[str] = Field(min_length=1, max_length=20)


class ReplyItem(CamelModel):
    answer: str = Field(min_length=2, max_length=1000)
    files: List[str] = Field(default_factory=list, max_length=5)


class ReplyIn(CamelModel):
    items: List[ReplyItem] = Field(min_length=1, max_length=20)


@router.post("/applications/{no}/shortfall")
async def ask(no: str, p: AskIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """Everything that is missing, in one letter. There is no second one."""
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    rule = s["shortfall"]
    if not describe(a, s, ctx, x)["can"]["ask"]:
        raise conflict("The applicant was already asked once. Decide on what is in the file." if x.shortfalls else f"Missing papers can be asked for only in the first {rule['askWithinDays']} days, before the decision.")
    items = [t.strip() for t in p.items if t.strip()]
    if not items or any(len(t) > 500 for t in items):
        raise bad_request("Write each missing thing in a line of its own, up to 500 letters.")
    now = utcnow()
    f = BpmShortfall(tenant_id=ctx.tenant_id, app_no=no, items_json=json.dumps([{"text": t} for t in items]), raised_by=ctx.name, raised_at=now, reply_by=now + datetime.timedelta(days=int(rule["replyDays"])), state="OPEN")
    db.add(f)
    add_event(a, ctx.name, "SHORTFALL", f"Asked the applicant once for everything missing ({len(items)}), reply by {f.reply_by:%d %b %Y}. The 21 days stand still until then: " + "; ".join(items))
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/shortfall/reply")
async def reply(no: str, p: ReplyIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    f = (await more_of(db, ctx.tenant_id, [no]))[no].asked
    if f is None:
        raise conflict("Nothing is asked for on this application.")
    items = loads(f.items_json, [])
    if len(items) != len(p.items):
        raise bad_request("Answer every point that was asked.")
    for item, given in zip(items, p.items):
        item["answer"], item["files"] = given.answer.strip(), await need_files(db, ctx.tenant_id, no, given.files)
    f.items_json, f.replied_at, f.replied_by, f.state = json.dumps(items), utcnow(), ctx.name, "REPLIED"
    days = (f.replied_at - f.raised_at).days
    add_event(a, ctx.name, "SHORTFALL_REPLIED", f"Every point answered after {days} day{'' if days == 1 else 's'}. The clock runs again")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# Appeals
# ------------------------------------------------------------------------------------------------

class AppealIn(CamelModel):
    grounds: str = Field(min_length=10, max_length=3000)
    files: List[str] = Field(default_factory=list, max_length=5)


class AppealDecideIn(CamelModel):
    allow: bool
    decision: str = Field(min_length=5, max_length=3000)


@router.post("/applications/{no}/appeal", status_code=201)
async def appeal(no: str, p: AppealIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    rule = s["appeal"]
    if not describe(a, s, ctx, x)["can"]["appeal"]:
        why = "The fees were already given back, so apply again instead." if any(f.state == "APPROVED" for f in x.refunds) else f"An appeal can be filed once, within {rule['withinDays']} days of the decision."
        raise conflict(why)
    ended = next(e for e in reversed(loads(a.events_json, [])) if e["action"] == a.status)
    now = utcnow()
    row = BpmAppeal(tenant_id=ctx.tenant_id, appeal_no=f"{ctx.tenant_id}/BPA/{now:%Y}/{await next_number(db, ctx.tenant_id, 'appeal'):05d}", app_no=no, against=a.status, against_by=ended.get("user"),
                    against_at=datetime.datetime.fromisoformat(ended["at"].rstrip("Z")), grounds=p.grounds.strip(), papers_json=json.dumps(await need_files(db, ctx.tenant_id, no, p.files)), filed_by=ctx.name, filed_at=now,
                    due_at=now + datetime.timedelta(days=int(rule["decideDays"])), state="FILED")
    db.add(row)
    add_event(a, ctx.name, "APPEALED", f"Appeal {row.appeal_no} to the {rule['to']}, to be decided by {row.due_at:%d %b %Y}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/accept")
async def accept(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The applicant will not appeal, so what is given back need not wait for the last day."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if not describe(a, s, ctx, x)["can"]["accept"]:
        raise conflict("There is no decision to accept on this application.")
    add_event(a, ctx.name, "DECISION_ACCEPTED", "The decision is accepted and will not be appealed")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/appeal/decide")
async def decide_appeal(no: str, p: AppealDecideIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    if not ctx.chief:
        raise forbidden("The Commissioner decides appeals.")
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    row = x.appeals[-1] if x.appeals else None
    if row is None or row.state != "FILED":
        raise conflict("No appeal is waiting on this application.")
    if row.against_by == ctx.username:
        raise forbidden("You took the decision appealed against, so someone else must decide this.")
    row.state, row.decision, row.decided_by, row.decided_at = "ALLOWED" if p.allow else "DISMISSED", p.decision.strip(), ctx.name, utcnow()
    if p.allow:
        a.decision_remark = None
        if row.against == "REJECTED":
            a.status = "INSPECTION" if a.inspection_at else "SCRUTINY"
        else:
            a.status = "CONSTRUCTION" if a.commenced_at else "APPROVED"
        for f in x.refunds:
            if f.state == "ASKED":
                f.state, f.decided_by, f.decided_at, f.decision_note = "DROPPED", ctx.username, utcnow(), "The appeal was allowed"
        add_event(a, ctx.name, "APPEAL_ALLOWED", f"{row.appeal_no} allowed: {row.decision}. " + ("The application goes on from where it was" if row.against == "REJECTED" else "The permit stands again"))
    else:
        add_event(a, ctx.name, "APPEAL_DISMISSED", f"{row.appeal_no} dismissed: {row.decision}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# When it goes to Town Planning, and what is given back
# ------------------------------------------------------------------------------------------------

async def refer(db: AsyncSession, a: BpmApplication, by: str, what: str, kind: str = "ILLEGAL", on: Optional[str] = None) -> Optional[str]:
    """Hands a building that breaks its permit, or an encroachment (`kind` ENCROACH, `on` what), to Town Planning's enforcement (I-21). Returns the case, or None when nothing says where it is."""
    from app.api.v1.tpl.enforce import from_permit
    case_no = await from_permit(db, a.tenant_id, app_no=a.app_no, permit_no=a.permit_no, text=what, lat=a.lat, lng=a.lng, address=a.address, person=a.applicant_name, mobile=a.applicant_mobile, kind=kind, what=on)
    add_event(a, by, "SENT_TO_PLANNING", f"Sent to Town Planning as case {case_no}" if case_no else "To be sent to Town Planning by hand: the application has no place on the map")
    return case_no


async def give_back(db: AsyncSession, ctx: Ctx, a: BpmApplication, s, why: str) -> None:
    """The part of the fees the city returns when it refuses, put before the Commissioner. Cess already sent to the welfare board is not the city's to return."""
    from .works import cess_sent
    r = await book.ask_refund(db, ctx, a, s["refund"].get("onReject", {}), why, leave=("LABOUR_CESS",) if await cess_sent(db, a) else ())
    if r is not None:
        add_event(a, ctx.name, "REFUND_ASKED", f"Rs {commas(r.amount)} to be given back, {r.refund_no}")


async def close_shortfall(db: AsyncSession, a: BpmApplication) -> None:
    f = (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no].asked
    if f is not None:
        f.state, f.replied_at = "CLOSED", utcnow()


# ------------------------------------------------------------------------------------------------
# Permits given on the owner's own word: the public list and objections
# ------------------------------------------------------------------------------------------------

class ObjectIn(CamelModel):
    name: str = Field(min_length=2, max_length=150)
    mobile: str = Field(pattern=r"^[6-9]\d{9}$")
    text: str = Field(min_length=10, max_length=2000)


class AnswerObjectionIn(CamelModel):
    upheld: bool
    answer: str = Field(min_length=5, max_length=2000)


def _public(a: BpmApplication, s) -> dict:
    until = a.approved_at + datetime.timedelta(days=int(s["objections"]["days"]))
    use = next((u["en"] for u in s["uses"] if u["code"] == a.building_use), a.building_use)
    return {"permitNo": a.permit_no, "appNo": a.app_no, "projectName": a.project_name, "address": a.address, "wardNo": a.ward_no, "useEn": use, "plotSqm": a.plot_sqm, "floors": a.floors, "heightM": a.height_m,
            "builtUpSqm": a.built_up_sqm, "lat": a.lat, "lng": a.lng, "approvedAt": iso(a.approved_at), "until": iso(until), "daysLeft": max(0, (until - utcnow()).days)}


def _open_for_objections(tenant_id: str, s):
    return select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.route == "INSTANT", BpmApplication.status.in_(("APPROVED", "CONSTRUCTION")),
                                        BpmApplication.approved_at > utcnow() - datetime.timedelta(days=int(s["objections"]["days"])))


@router.get("/public/permits")
async def public_permits(tenant: str = Query(..., min_length=2, max_length=50), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_read_db)):
    """Permits anyone may object to now. No sign-in; it never says who the owner is."""
    tenant = tenant.strip().upper()
    city = await db.scalar(select(Tenant.name).where(Tenant.tenant_id == tenant))
    if city is None:
        raise not_found("This city was not found. Check the link.")
    s, A = await settings_of(db, tenant), BpmApplication
    stmt = _open_for_objections(tenant, s)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.permit_no.ilike(like), A.project_name.ilike(like), A.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(A.approved_at.desc()), skip, limit)
    return {**page([_public(a, s) for a, in rows], total, skip, limit), "cityName": city, "days": s["objections"]["days"]}


@router.post("/public/permits/{app_no}/objections", status_code=201)
async def object_to(app_no: str, p: ObjectIn, tenant: str = Query(..., min_length=2, max_length=50), db: AsyncSession = Depends(get_write_db)):
    tenant = tenant.strip().upper()
    s = await settings_of(db, tenant)
    a = await db.scalar(_open_for_objections(tenant, s).where(BpmApplication.app_no == app_no).with_for_update())
    if a is None:
        raise not_found("This permit is not open for objections.")
    O = BpmObjection
    if await db.scalar(select(O.id).where(O.tenant_id == tenant, O.app_no == app_no, O.mobile == p.mobile, O.state == "OPEN")):
        raise conflict("You have already objected to this permit. The office will answer it.")
    now = utcnow()
    row = O(tenant_id=tenant, objection_no=f"{tenant}/BPO/{now:%Y}/{await next_number(db, tenant, 'objection'):05d}", app_no=app_no, name=p.name.strip(), mobile=p.mobile, text=p.text.strip(), filed_at=now, state="OPEN")
    db.add(row)
    add_event(a, "Public list", "OBJECTION", f"Objection {row.objection_no} came in")
    await db.commit()
    return {"objectionNo": row.objection_no, "message": f"Your objection is in. Its number is {row.objection_no}. An officer checks it on site."}


@router.get("/objections")
async def objections(search: Optional[str] = Query(None), state: Optional[str] = Query(None), app_no: Optional[str] = Query(None, alias="appNo"), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    O, A = BpmObjection, BpmApplication
    base = select(O, A.project_name, A.permit_no, A.status).join(A, A.app_no == O.app_no).where(O.tenant_id == ctx.tenant_id, A.tenant_id == ctx.tenant_id)
    if app_no:
        base = base.where(O.app_no == app_no)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(O.objection_no.ilike(like), O.app_no.ilike(like), O.name.ilike(like), O.text.ilike(like), A.project_name.ilike(like), A.permit_no.ilike(like)))
    waiting = (await paginate(db, base.where(O.state == "OPEN"), 0, 1))[1]
    rows, total = await paginate(db, (base.where(O.state == state) if state else base).order_by(O.filed_at.desc()), skip, limit)
    return {**page([{"objectionNo": o.objection_no, "appNo": o.app_no, "projectName": name, "permitNo": permit, "permitStatus": st, "name": o.name, "mobile": o.mobile, "text": o.text, "filedAt": iso(o.filed_at), "state": o.state,
                     "answer": o.answer, "answeredBy": o.answered_by, "answeredAt": iso(o.answered_at)} for o, name, permit, st in rows], total, skip, limit), "counts": {"OPEN": waiting}}


@router.post("/objections/answer")
async def answer_objection(p: AnswerObjectionIn, no: str = Query(..., min_length=5), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The officer's finding. Upheld means the owner's word was false: the permit is cancelled and Town Planning takes the building."""
    need_staff(ctx)
    o = await db.scalar(select(BpmObjection).where(BpmObjection.tenant_id == ctx.tenant_id, BpmObjection.objection_no == no).with_for_update())
    if o is None:
        raise not_found("This objection was not found.")
    if o.state != "OPEN":
        raise conflict("This objection has already been answered.")
    a, s = await get_app(db, ctx, o.app_no, lock=True), await settings_of(db, ctx.tenant_id)
    o.state, o.answer, o.answered_by, o.answered_at = "UPHELD" if p.upheld else "SET_ASIDE", p.answer.strip(), ctx.name, utcnow()
    add_event(a, ctx.name, "OBJECTION_ANSWERED", f"{o.objection_no} {'upheld' if p.upheld else 'set aside'}: {o.answer}")
    if p.upheld and a.status in ("APPROVED", "CONSTRUCTION"):
        await cancel(db, ctx, a, f"An objection was found true: {o.answer}", false_word=True)
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def cancel(db: AsyncSession, ctx: Ctx, a: BpmApplication, why: str, false_word: bool) -> None:
    """Cancels a permit. A false statement, or a building already begun, is also Town Planning's to deal with (BPM-FR-010)."""
    a.status, a.decision_remark = "REVOKED", why
    add_event(a, ctx.name, "REVOKED", why, ctx.username)
    if false_word or a.commenced_at:
        await refer(db, a, ctx.name, ("Permit cancelled because what the owner declared was false: " if false_word else "Permit cancelled after work began: ") + why)
