"""
What a PIO asks other departments for, to answer an RTI application (Section 5(4), SRS GRV-FR-022, interface I-34). The question
goes to the department's officer with a date; they answer in words and with documents, or say they do not hold it, and the PIO puts
the documents into the reply. The department sees the subject and the question, never who applied.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvDepartment, GrvRtiApplication, GrvRtiInput, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import RtiInputAnswerIn, RtiInputIn
from .common import GrvContext, bad_request, conflict, dumps, get_setting, grv_context, loads, not_found, notify, page, people, short_name

router = APIRouter(prefix="/rti")
I, A = GrvRtiInput, GrvRtiApplication
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def _mine(ctx: GrvContext):
    """The questions this person may see: all of them for the RTI cell, their department's for an officer."""
    if ctx.can("rti.view_all"):
        return true()
    if not ctx.can("rti.input"):
        return false()
    return or_(I.asked_to == ctx.username, I.department_code.in_(sorted(ctx.officer_of) or ["-"]))


def _may_answer(ctx: GrvContext, i: GrvRtiInput) -> bool:
    return ctx.can("rti.input") and (i.asked_to == ctx.username or i.department_code in ctx.officer_of)


async def _dicts(db: AsyncSession, ctx: GrvContext, rows: List[Any]) -> List[Dict]:
    """rows are (input, rti_no, subject, application status)."""
    depts = {d.code: d for d in (await db.execute(select(GrvDepartment).where(GrvDepartment.tenant_id == ctx.tenant_id))).scalars().all()}
    names = await people(db, [x for i, *_ in rows for x in (i.asked_to, i.asked_by, i.answered_by)])
    now = utcnow()
    out = []
    for i, rti_no, subject, _status in rows:
        d = depts.get(i.department_code)
        out.append({
            "id": i.id, "rtiNo": rti_no, "subject": subject, "departmentCode": i.department_code,
            "departmentEn": d.name_en if d else i.department_code, "departmentTe": d.name_te if d else None,
            "askedToName": short_name(names.get(i.asked_to)) or i.asked_to, "askedByName": short_name(names.get(i.asked_by)) or i.asked_by,
            "question": i.question, "askedAt": i.asked_at, "dueAt": i.due_at, "status": i.status, "late": i.status == "ASKED" and now > i.due_at,
            "answer": i.answer, "documents": loads(i.documents_json, []), "answeredAt": i.answered_at,
            "answeredByName": short_name(names.get(i.answered_by)) or i.answered_by, "answeredLate": bool(i.answered_at and i.answered_at > i.due_at),
            "canAnswer": i.status == "ASKED" and _may_answer(ctx, i),
        })
    return out


async def listed(db: AsyncSession, ctx: GrvContext, a: GrvRtiApplication) -> List[Dict]:
    rows = (await db.execute(select(I).where(I.application_id == a.id).order_by(I.asked_at, I.id))).scalars().all()
    return await _dicts(db, ctx, [(i, a.rti_no, a.subject, a.status) for i in rows])


@router.get("/input-departments")
async def input_departments(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The departments a PIO can ask, with who answers for each: only those with an officer."""
    ctx.require("rti.reply")
    rows = (await db.execute(select(GrvDepartment).where(GrvDepartment.tenant_id == ctx.tenant_id, GrvDepartment.officer_username.is_not(None))
                             .order_by(GrvDepartment.name_en))).scalars().all()
    names = await people(db, [d.officer_username for d in rows])
    return [{"code": d.code, "nameEn": d.name_en, "nameTe": d.name_te, "officerName": short_name(names.get(d.officer_username)) or d.officer_username}
            for d in rows if d.officer_username and d.officer_username != ctx.username]


@router.post("/applications/{rti_no}/inputs", status_code=201)
async def ask_department(rti_no: str, payload: RtiInputIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    from .rti import add_event, get_application, is_pio, ist_date, load_application
    a = await load_application(db, ctx, rti_no, for_update=True)
    if not (ctx.can("rti.reply") and is_pio(ctx, a)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only this application's PIO can ask a department.")
    if a.status not in ("WITH_PIO", "COPY_FEE_DUE"):
        raise conflict("Only while the application waits for a reply can a department be asked.")
    d = await db.scalar(select(GrvDepartment).where(GrvDepartment.tenant_id == ctx.tenant_id, GrvDepartment.code == payload.department_code.upper()))
    if d is None:
        raise not_found("That department was not found.")
    if not d.officer_username:
        raise bad_request(f"{d.name_en} has no officer to ask. The grievance cell names one under Departments.")
    if d.officer_username == ctx.username:
        raise bad_request("You are that department's officer: the information is with you.")
    if await db.scalar(select(I.id).where(I.application_id == a.id, I.department_code == d.code, I.status == "ASKED")):
        raise conflict(f"{d.name_en} has already been asked and has not answered yet.")
    now = utcnow()
    if payload.due_on:
        due = datetime.datetime.combine(payload.due_on, datetime.time(17, 30), IST).astimezone(datetime.timezone.utc).replace(tzinfo=None)
        if due <= now:
            raise bad_request("Choose a date that is still to come.")
        if a.due_at and now < a.due_at < due:
            raise bad_request(f"The reply itself is due by {ist_date(a.due_at)}. Choose an earlier date.")
    else:
        due = now + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "rti.time"))["departmentDays"]))
        if a.due_at and now < a.due_at < due:  # little time left: half of it for the department, half for the PIO
            due = now + (a.due_at - now) / 2
    i = I(tenant_id=ctx.tenant_id, application_id=a.id, department_code=d.code, asked_to=d.officer_username, question=payload.question.strip(),
          asked_by=ctx.username, asked_at=now, due_at=due)
    db.add(i)
    add_event(db, ctx, a, "INPUT_ASKED", f"Asked {d.name_en} for information, by {ist_date(due)}: {i.question}", internal=True)
    await notify(db, ctx.tenant_id, recipient=i.asked_to, template="RTI_INPUT_ASKED", ticket_no=a.rti_no, channel="IN_APP",
                 message_en=f"RTI {a.rti_no}: the PIO asks your department for information, by {ist_date(due)} (Section 5(4))")
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


@router.get("/inputs")
async def list_inputs(view: str = Query("open", pattern="^(all|open|late|answered)$"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rti.input")
    conds = [I.tenant_id == ctx.tenant_id, _mine(ctx)]
    if view in ("open", "late"):
        conds.append(I.status == "ASKED")
    if view == "late":
        conds.append(I.due_at < utcnow())
    if view == "answered":
        conds.append(I.status.in_(("ANSWERED", "NOT_HELD")))
    if search and search.strip():
        like = f"%{search.strip()}%"
        conds.append(or_(A.rti_no.ilike(like), A.subject.ilike(like), I.question.ilike(like), I.answer.ilike(like)))
    q = select(I, A.rti_no, A.subject, A.status).join(A, A.id == I.application_id).where(*conds)
    total = await db.scalar(select(func.count()).select_from(q.subquery())) or 0
    order = [I.due_at.asc(), I.id] if view in ("open", "late") else [I.asked_at.desc(), I.id]
    rows = (await db.execute(q.order_by(*order).offset(skip).limit(limit))).all()
    return page(await _dicts(db, ctx, rows), total, skip, limit)


@router.post("/inputs/{input_id}/answer")
async def answer_input(input_id: str, payload: RtiInputAnswerIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    from .rti import add_event
    ctx.require("rti.input")
    i = await db.scalar(select(I).where(I.id == input_id, I.tenant_id == ctx.tenant_id, _mine(ctx)).with_for_update())
    if i is None:
        raise not_found("That question was not found, or is not your department's.")
    if not _may_answer(ctx, i):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the department that was asked can answer.")
    if i.status != "ASKED":
        raise conflict("The reply has already gone to the applicant." if i.status == "CLOSED" else "This has already been answered.")
    a = await db.scalar(select(A).where(A.id == i.application_id))
    i.status, i.answer = "ANSWERED" if payload.held else "NOT_HELD", payload.answer.strip()
    i.documents_json = dumps([d.model_dump() for d in payload.documents] if payload.held else [])
    i.answered_by, i.answered_at = ctx.username, utcnow()
    dept = await db.scalar(select(GrvDepartment.name_en).where(GrvDepartment.tenant_id == ctx.tenant_id, GrvDepartment.code == i.department_code))
    n = len(payload.documents) if payload.held else 0
    said = "answered" if payload.held else "does not hold the information"
    add_event(db, ctx, a, "INPUT_ANSWERED", f"{dept or i.department_code} {said}" + (f", with {n} document{'s' if n != 1 else ''}" if n else "") + f": {i.answer}", internal=True)
    for who in {i.asked_by, a.pio_username} - {None, ctx.username}:
        await notify(db, ctx.tenant_id, recipient=who, template="RTI_INPUT_ANSWERED", ticket_no=a.rti_no, channel="IN_APP",
                     message_en=f"RTI {a.rti_no}: {dept or i.department_code} {said}")
    await db.commit()
    return (await _dicts(db, ctx, [(i, a.rti_no, a.subject, a.status)]))[0]


async def close_open(db: AsyncSession, a: GrvRtiApplication) -> None:
    """The application was answered or sent elsewhere: nobody needs to answer the PIO any more."""
    for i in (await db.execute(select(I).where(I.application_id == a.id, I.status == "ASKED"))).scalars().all():
        i.status = "CLOSED"


async def waiting(db: AsyncSession, ctx: GrvContext, now: datetime.datetime) -> Dict[str, int]:
    conds = [I.tenant_id == ctx.tenant_id, I.status == "ASKED", or_(I.asked_to == ctx.username, I.department_code.in_(sorted(ctx.officer_of)))]
    return {"count": await db.scalar(select(func.count()).select_from(I).where(*conds)) or 0,
            "late": await db.scalar(select(func.count()).select_from(I).where(*conds, I.due_at < now)) or 0}


async def remind_departments(db: AsyncSession, tenant_id: str, now: datetime.datetime) -> int:
    """A day before the date the officer is reminded; past it, the officer and the PIO are both told, once each."""
    from .rti import ist_date
    late = 0
    rows = (await db.execute(select(I, A).join(A, A.id == I.application_id).where(
        I.tenant_id == tenant_id, I.status == "ASKED", I.due_at < now + datetime.timedelta(days=1)))).all()
    for i, a in rows:
        over = i.due_at < now
        text = f"RTI {a.rti_no}: the PIO's question to your department " + ("is past its date" if over else f"is to be answered by {ist_date(i.due_at)}")
        await notify(db, tenant_id, recipient=i.asked_to, template="RTI_INPUT_LATE" if over else "RTI_INPUT_DUE", ticket_no=a.rti_no, channel="IN_APP",
                     message_en=text, dedupe_key=f"rti-input-{'late' if over else 'due'}-{i.id}")
        if over and await notify(db, tenant_id, recipient=i.asked_by, template="RTI_INPUT_LATE", ticket_no=a.rti_no, channel="IN_APP",
                                 message_en=f"RTI {a.rti_no}: a department has not answered your question in time", dedupe_key=f"rti-input-late-pio-{i.id}"):
            late += 1
    return late
