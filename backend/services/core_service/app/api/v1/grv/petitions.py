"""
Written petitions and the grievance day (SRS GRV-FR-003): a petition is a complaint that came on paper, kept with its scanned
letter and routed like any other. It can be given a turn at a grievance day, where a senior officer hears the person and says what
is to be done; the department then writes an action-taken report, which a senior officer other than its writer accepts or returns.
"""
import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvActionReport, GrvGrievanceDay, GrvPetition, GrvTicket, utcnow
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import AskReportIn, CancelDayIn, GrievanceDayIn, HearingIn, PetitionIn, ReportIn, ReportReviewIn, ScheduleIn

from .common import (
    COMMISSIONER, IST, NODAL, OFFICER, OPEN_STATES, GrvContext, add_event, bad_request, conflict, describe, forbidden, get_setting,
    grv_context, next_number, not_found, notify, page, people, short_name, tell_citizen, tell_staff,
)

router = APIRouter(prefix="/petitions")

WAITING_REPORT = ("DUE", "RETURNED")


def today() -> datetime.date:
    return (utcnow() + IST).date()


def turn_time(day: GrvGrievanceDay, token: int) -> str:
    """About when a turn comes up: the day's start and so many minutes for each before it."""
    start = datetime.datetime.combine(day.held_on, datetime.time.fromisoformat(day.starts_at))
    return (start + datetime.timedelta(minutes=day.minutes_each * (token - 1))).strftime("%I:%M %p").lstrip("0").lower()


def _date(d: datetime.date) -> str:
    return d.strftime("%d %b %Y").lstrip("0")


def day_dict(d: GrvGrievanceDay, booked: int, names: Dict[str, str]) -> Dict:
    return {"id": d.id, "heldOn": d.held_on, "startsAt": d.starts_at, "place": d.place, "presiding": d.presiding,
            "presidingName": short_name(names.get(d.presiding)) or d.presiding, "seats": d.seats, "minutesEach": d.minutes_each, "note": d.note,
            "booked": booked, "left": max(0, d.seats - booked), "cancelled": d.cancelled_at is not None, "cancelReason": d.cancel_reason,
            "past": d.held_on < today()}


async def _booked(db: AsyncSession, day_ids: Iterable[str]) -> Dict[str, int]:
    ids = list(day_ids)
    if not ids:
        return {}
    return dict((await db.execute(select(GrvPetition.day_id, func.count()).where(GrvPetition.day_id.in_(ids)).group_by(GrvPetition.day_id))).all())


async def find_day(db: AsyncSession, tenant_id: str, day_id: str, lock: bool = False) -> GrvGrievanceDay:
    stmt = select(GrvGrievanceDay).where(GrvGrievanceDay.tenant_id == tenant_id, GrvGrievanceDay.id == day_id)
    d = await db.scalar(stmt.with_for_update() if lock else stmt)
    if d is None:
        raise not_found("That grievance day was not found.")
    return d


async def _book(db: AsyncSession, p: GrvPetition, t: GrvTicket, day_id: str) -> GrvGrievanceDay:
    """The next free turn on a day that is still to come."""
    d = await find_day(db, p.tenant_id, day_id, lock=True)
    if d.cancelled_at is not None or d.held_on < today():
        raise bad_request("That grievance day is over or cancelled. Choose one still to come.")
    if p.day_id == d.id and p.hearing is None:
        raise conflict(f"{p.petition_no} already has turn {p.token} on that day.")
    count, last = (await db.execute(select(func.count(), func.max(GrvPetition.token)).where(GrvPetition.day_id == d.id))).one()
    if count >= d.seats:
        raise conflict(f"All {d.seats} turns on {_date(d.held_on)} are taken. Choose another day.")
    p.day_id, p.token = d.id, (last or 0) + 1
    p.hearing = p.heard_at = p.heard_by = None
    when = f"{_date(d.held_on)}, turn {p.token}, about {turn_time(d, p.token)}, at {d.place}"
    await tell_citizen(db, t, "HEARING", f"you will be heard on {when}. Bring your papers.",
                       f"మీ విచారణ {_date(d.held_on)}, వంతు {p.token}, సుమారు {turn_time(d, p.token)}, {d.place}. మీ పత్రాలు తీసుకురండి.")
    return d


async def register(db: AsyncSession, ctx: GrvContext, t: GrvTicket, payload: PetitionIn) -> GrvPetition:
    """Makes a complaint a petition: a number, the scanned letter, and a turn at a grievance day if one was chosen."""
    if payload.letter_date and payload.letter_date > today():
        raise bad_request("The petition's date is in the future.")
    if await db.scalar(select(GrvPetition.id).where(GrvPetition.ticket_id == t.id)):
        raise conflict("This complaint already has its petition.")
    p = GrvPetition(tenant_id=t.tenant_id, petition_no=f"{t.tenant_id}-P-{await next_number(db, t.tenant_id, 'petition'):06d}", ticket_id=t.id,
                    letter_ref=payload.letter_ref, letter_date=payload.letter_date, created_by=ctx.username)
    db.add(p)
    day = await _book(db, p, t, payload.day_id) if payload.day_id else None
    add_event(db, ctx, t, "PETITION", f"Written petition {p.petition_no}" + (f"; to be heard on {_date(day.held_on)}, turn {p.token}" if day else ""))
    return p


# ------------------------------------------------------------------------------------------------
# How a petition is shown, and who may do what to it
# ------------------------------------------------------------------------------------------------

def _hears(ctx: GrvContext, day: Optional[GrvGrievanceDay]) -> bool:
    return ctx.can("petition.review") or bool(day and day.presiding == ctx.username)


def _writes(ctx: GrvContext, t: GrvTicket) -> bool:
    return ctx.username == t.assigned_to or ctx.manages(t.department_code)


async def petition_dicts(db: AsyncSession, ctx: GrvContext, rows: List[Tuple[GrvPetition, GrvTicket]], public: bool = False) -> List[Dict]:
    days = {d.id: d for d in (await db.execute(select(GrvGrievanceDay).where(GrvGrievanceDay.id.in_({p.day_id for p, _ in rows if p.day_id})))).scalars().all()}
    reports: Dict[str, List[GrvActionReport]] = {}
    for r in (await db.execute(select(GrvActionReport).where(GrvActionReport.petition_id.in_([p.id for p, _ in rows]))
                               .order_by(GrvActionReport.submitted_at))).scalars().all():
        reports.setdefault(r.petition_id, []).append(r)
    names = await people(db, [x for p, _ in rows for x in (p.heard_by,)] + [d.presiding for d in days.values()]
                         + [x for rs in reports.values() for r in rs for x in (r.submitted_by, r.reviewed_by)])
    now = today()
    out = []
    for p, t in rows:
        d = days.get(p.day_id or "")
        item: Dict[str, Any] = {
            "petitionNo": p.petition_no, "letterDate": p.letter_date, "hearing": p.hearing, "heardAt": p.heard_at, "direction": p.direction,
            "day": {"id": d.id, "heldOn": d.held_on, "place": d.place, "time": turn_time(d, p.token), "token": p.token,
                    "presidingName": short_name(names.get(d.presiding)) or d.presiding} if d else None}
        if not public:
            rs = reports.get(p.id, [])
            late = p.report_status in WAITING_REPORT and p.report_due is not None and p.report_due < now
            last_writer = rs[-1].submitted_by if rs else None
            item.update({
                "letterRef": p.letter_ref, "heardByName": short_name(names.get(p.heard_by)), "reportStatus": p.report_status, "reportDue": p.report_due, "reportLate": late,
                "reports": [{"report": r.report, "fileRef": r.file_ref, "byName": short_name(names.get(r.submitted_by)) or r.submitted_by, "at": r.submitted_at,
                             "result": r.result, "note": r.review_note, "reviewedByName": short_name(names.get(r.reviewed_by)), "reviewedAt": r.reviewed_at} for r in rs],
                "can": {"schedule": ctx.can("petition.register") and t.status in OPEN_STATES and (p.hearing != "HEARD"),
                        "hear": bool(d) and p.hearing is None and d.held_on <= now and _hears(ctx, d),
                        "ask": ctx.can("petition.review") and p.report_status in (None, "ACCEPTED") and t.status in OPEN_STATES,
                        "report": p.report_status in WAITING_REPORT and _writes(ctx, t),
                        "review": p.report_status == "SUBMITTED" and _hears(ctx, d) and last_writer != ctx.username}})
        out.append(item)
    return out


async def ticket_petition(db: AsyncSession, ctx: GrvContext, t: GrvTicket, public: bool) -> Optional[Dict]:
    p = await db.scalar(select(GrvPetition).where(GrvPetition.ticket_id == t.id))
    return (await petition_dicts(db, ctx, [(p, t)], public))[0] if p else None


async def _load(db: AsyncSession, ctx: GrvContext, petition_no: str, lock: bool = True) -> Tuple[GrvPetition, GrvTicket]:
    stmt = select(GrvPetition, GrvTicket).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id).where(
        GrvPetition.tenant_id == ctx.tenant_id, GrvPetition.petition_no == petition_no.strip().upper())
    row = (await db.execute(stmt.with_for_update() if lock else stmt)).first()
    if row is None or not (ctx.may_see(row[1]) or await _presides(db, ctx, row[0])):
        raise not_found(f"No petition {petition_no} was found. Check the number and try again.")
    return row[0], row[1]


async def _presides(db: AsyncSession, ctx: GrvContext, p: GrvPetition) -> bool:
    return bool(p.day_id and await db.scalar(select(GrvGrievanceDay.id).where(GrvGrievanceDay.id == p.day_id, GrvGrievanceDay.presiding == ctx.username)))


async def _shown(db: AsyncSession, ctx: GrvContext, p: GrvPetition, t: GrvTicket) -> Dict:
    item = (await describe(db, ctx.tenant_id, [t]))[0]
    item["petition"] = (await petition_dicts(db, ctx, [(p, t)]))[0]
    return item


# ------------------------------------------------------------------------------------------------
# Grievance days
# ------------------------------------------------------------------------------------------------

@router.get("/days")
async def list_days(search: Optional[str] = Query(None), when: Optional[str] = Query(None, description="coming or past"),
                    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                    ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("petition.view")
    stmt = select(GrvGrievanceDay).where(GrvGrievanceDay.tenant_id == ctx.tenant_id)
    if when == "coming":
        stmt = stmt.where(GrvGrievanceDay.held_on >= today(), GrvGrievanceDay.cancelled_at.is_(None))
    elif when == "past":
        stmt = stmt.where(GrvGrievanceDay.held_on < today())
    if (search or "").strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvGrievanceDay.place.ilike(like), GrvGrievanceDay.note.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = GrvGrievanceDay.held_on.asc() if when == "coming" else GrvGrievanceDay.held_on.desc()
    rows = (await db.execute(stmt.order_by(order, GrvGrievanceDay.starts_at).offset(skip).limit(limit))).scalars().all()
    booked = await _booked(db, [d.id for d in rows])
    names = await people(db, [d.presiding for d in rows])
    return page([day_dict(d, booked.get(d.id, 0), names) for d in rows], total, skip, limit)


def _senior(tenant_id: str):
    return [User.tenant_id == tenant_id, User.is_active.is_(True), User.role.in_(sorted(r for r in COMMISSIONER | NODAL | OFFICER if not r.startswith("_")))]


@router.get("/officers")
async def senior_officers(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100),
                          ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """Who can be asked to hear people on a grievance day."""
    ctx.require("petition.days")
    stmt = select(User.username, User.full_name).where(*_senior(ctx.tenant_id))
    if (search or "").strip():
        stmt = stmt.where(User.full_name.ilike(f"%{search.strip()}%"))
    rows = (await db.execute(stmt.order_by(User.full_name).offset(skip).limit(limit))).all()
    return [{"username": u, "name": n or u} for u, n in rows]


async def _set_day(db: AsyncSession, ctx: GrvContext, d: GrvGrievanceDay, payload: GrievanceDayIn) -> None:
    if payload.held_on < today():
        raise bad_request("Choose today or a day to come.")
    if not await db.scalar(select(User.username).where(User.username == payload.presiding, *_senior(ctx.tenant_id))):
        raise bad_request("Choose a senior officer to hear people that day.")
    if await db.scalar(select(GrvGrievanceDay.id).where(
            GrvGrievanceDay.tenant_id == ctx.tenant_id, GrvGrievanceDay.held_on == payload.held_on, GrvGrievanceDay.cancelled_at.is_(None),
            func.lower(GrvGrievanceDay.place) == payload.place.lower(), GrvGrievanceDay.id != (d.id or ""))):
        raise conflict("There is already a grievance day at that place on that date.")
    d.held_on, d.starts_at, d.place, d.presiding = payload.held_on, payload.starts_at, payload.place, payload.presiding
    d.seats, d.minutes_each, d.note = payload.seats, payload.minutes_each, payload.note


async def _day_out(db: AsyncSession, d: GrvGrievanceDay) -> Dict:
    return day_dict(d, (await _booked(db, [d.id])).get(d.id, 0), await people(db, [d.presiding]))


@router.post("/days", status_code=201)
async def add_day(payload: GrievanceDayIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("petition.days")
    d = GrvGrievanceDay(tenant_id=ctx.tenant_id, created_by=ctx.username)
    await _set_day(db, ctx, d, payload)
    db.add(d)
    await db.commit()
    return await _day_out(db, d)


async def _on_day(db: AsyncSession, d: GrvGrievanceDay) -> List[Tuple[GrvPetition, GrvTicket]]:
    return [(p, t) for p, t in (await db.execute(select(GrvPetition, GrvTicket).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id)
                                                 .where(GrvPetition.day_id == d.id).order_by(GrvPetition.token))).all()]


@router.put("/days/{day_id}")
async def change_day(day_id: str, payload: GrievanceDayIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Everyone with a turn is told when the date, time or place moves."""
    ctx.require("petition.days")
    d = await find_day(db, ctx.tenant_id, day_id, lock=True)
    if d.cancelled_at is not None or d.held_on < today():
        raise bad_request("That grievance day is over or cancelled, so it cannot be changed.")
    booked = await _on_day(db, d)
    if payload.seats < max([p.token for p, _ in booked], default=0):
        raise bad_request(f"{len(booked)} people already have a turn. Keep at least {max(p.token for p, _ in booked)} turns.")
    before = (d.held_on, d.starts_at, d.place, d.minutes_each)
    await _set_day(db, ctx, d, payload)
    if before != (d.held_on, d.starts_at, d.place, d.minutes_each):
        for p, t in booked:
            if p.hearing is None:
                await tell_citizen(db, t, "HEARING_MOVED", f"your hearing has moved to {_date(d.held_on)}, turn {p.token}, about {turn_time(d, p.token)}, at {d.place}.",
                                   f"మీ విచారణ మారింది: {_date(d.held_on)}, వంతు {p.token}, సుమారు {turn_time(d, p.token)}, {d.place}.")
    await db.commit()
    return await _day_out(db, d)


@router.post("/days/{day_id}/cancel")
async def cancel_day(day_id: str, payload: CancelDayIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The people with a turn are told, and their petitions wait for another day."""
    ctx.require("petition.days")
    d = await find_day(db, ctx.tenant_id, day_id, lock=True)
    if d.cancelled_at is not None or d.held_on < today():
        raise bad_request("That grievance day is already over or cancelled.")
    freed = 0
    for p, t in await _on_day(db, d):
        if p.hearing is not None:
            raise bad_request("People have already been heard that day, so it cannot be cancelled.")
        p.day_id = p.token = None
        freed += 1
        add_event(db, ctx, t, "HEARING_CANCELLED", f"The hearing on {_date(d.held_on)} was cancelled: {payload.reason}")
        await tell_citizen(db, t, "HEARING_CANCELLED", f"the hearing on {_date(d.held_on)} is cancelled. You will be given another day.",
                           f"{_date(d.held_on)} విచారణ రద్దయింది. మీకు మరో రోజు ఇస్తాం.")
    d.cancelled_at, d.cancel_reason = utcnow(), payload.reason
    await db.commit()
    return {**await _day_out(db, d), "freed": freed}


# ------------------------------------------------------------------------------------------------
# Petitions
# ------------------------------------------------------------------------------------------------

@router.get("")
async def list_petitions(view: Optional[str] = Query(None, description="unscheduled, to_hear, report_due, to_review or accepted"),
                         day_id: Optional[str] = Query(None, alias="dayId"), search: Optional[str] = Query(None),
                         skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("petition.view")
    stmt = select(GrvPetition, GrvTicket).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id).where(GrvPetition.tenant_id == ctx.tenant_id, visible(ctx))
    if view == "unscheduled":
        stmt = stmt.where(or_(GrvPetition.day_id.is_(None), GrvPetition.hearing == "ABSENT"), GrvPetition.report_status.is_(None), GrvTicket.status.in_(OPEN_STATES))
    elif view == "to_hear":
        stmt = stmt.where(GrvPetition.day_id.is_not(None), GrvPetition.hearing.is_(None))
    elif view == "report_due":
        stmt = stmt.where(GrvPetition.report_status.in_(WAITING_REPORT))
    elif view == "to_review":
        stmt = stmt.where(GrvPetition.report_status == "SUBMITTED")
    elif view == "accepted":
        stmt = stmt.where(GrvPetition.report_status == "ACCEPTED")
    if day_id:
        stmt = stmt.where(GrvPetition.day_id == day_id)
    if (search or "").strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvPetition.petition_no.ilike(like), GrvTicket.ticket_no.ilike(like), GrvTicket.complainant_name.ilike(like),
                              GrvTicket.description.ilike(like), GrvTicket.mobile.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(GrvPetition.id).order_by(None).subquery())) or 0
    order = [GrvPetition.token] if day_id else [case((GrvPetition.report_due.is_(None), 1), else_=0), GrvPetition.report_due] if view in ("report_due", "to_review") else []
    rows = [(p, t) for p, t in (await db.execute(stmt.order_by(*order, GrvPetition.created_at.desc()).offset(skip).limit(limit))).all()]
    items = await describe(db, ctx.tenant_id, [t for _, t in rows])
    for item, shown in zip(items, await petition_dicts(db, ctx, rows)):
        item["petition"] = shown
    return page(items, total, skip, limit)


def visible(ctx: GrvContext):
    """The complaints this person sees anyway, and the ones they are to hear."""
    return or_(ctx.ticket_filter(), GrvPetition.day_id.in_(select(GrvGrievanceDay.id).where(
        GrvGrievanceDay.tenant_id == ctx.tenant_id, GrvGrievanceDay.presiding == ctx.username)))


@router.get("/{petition_no}")
async def read_petition(petition_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("petition.view")
    p, t = await _load(db, ctx, petition_no, lock=False)
    return await _shown(db, ctx, p, t)


@router.post("/tickets/{ticket_no}", status_code=201)
async def add_petition(ticket_no: str, payload: PetitionIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The person brings a written petition about a complaint already in the register."""
    from .tickets import load_ticket
    ctx.require("petition.register")
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.status not in OPEN_STATES:
        raise bad_request("This complaint is already finished. Reopen it, or register a new one.")
    p = await register(db, ctx, t, payload)
    await db.commit()
    return await _shown(db, ctx, p, t)


@router.post("/{petition_no}/schedule")
async def schedule(petition_no: str, payload: ScheduleIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("petition.register")
    p, t = await _load(db, ctx, petition_no)
    if t.status not in OPEN_STATES:
        raise bad_request("This complaint is already finished.")
    if p.hearing == "HEARD":
        raise bad_request("They have already been heard.")
    d = await _book(db, p, t, payload.day_id)
    add_event(db, ctx, t, "HEARING_SET", f"To be heard on {_date(d.held_on)}, turn {p.token}, at {d.place}")
    await db.commit()
    return await _shown(db, ctx, p, t)


async def _want_report(db: AsyncSession, ctx: GrvContext, p: GrvPetition, t: GrvTicket, due: Optional[datetime.date]) -> None:
    due = due or today() + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "petition"))["reportDays"]))
    if due < today():
        raise bad_request("The report cannot be due before today.")
    p.report_status, p.report_due = "DUE", due
    from .common import departments
    who = t.assigned_to or getattr((await departments(db, ctx.tenant_id)).get(t.department_code), "officer_username", None)
    await tell_staff(db, t, who, "REPORT_ASKED", f"write the action-taken report for petition {p.petition_no} by {_date(due)}: {p.direction}")


@router.post("/{petition_no}/hearing")
async def record_hearing(petition_no: str, payload: HearingIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    p, t = await _load(db, ctx, petition_no)
    d = await find_day(db, ctx.tenant_id, p.day_id) if p.day_id else None
    if not _hears(ctx, d):
        raise forbidden("Only the officer hearing people that day, the commissioner or the grievance cell can record this.")
    if d is None or p.hearing is not None:
        raise bad_request("There is no hearing to record for this petition.")
    if d.held_on > today():
        raise bad_request(f"The hearing is on {_date(d.held_on)}. Record it on the day.")
    p.hearing, p.heard_at, p.heard_by = payload.result, utcnow(), ctx.username
    if payload.result == "ABSENT":
        add_event(db, ctx, t, "NOT_HEARD", f"Did not come to the hearing on {_date(d.held_on)}")
        await tell_citizen(db, t, "NOT_HEARD", "you were not at your hearing. Ask at the counter for another day; work on the complaint goes on.",
                           "మీరు విచారణకు రాలేదు. మరో రోజు కోసం కౌంటర్‌లో అడగండి; పని కొనసాగుతుంది.")
    else:
        p.direction = payload.direction
        add_event(db, ctx, t, "HEARD", f"Heard on {_date(d.held_on)}: {payload.direction}")
        if payload.report_wanted:
            await _want_report(db, ctx, p, t, payload.report_due)
    await db.commit()
    return await _shown(db, ctx, p, t)


@router.post("/{petition_no}/ask-report")
async def ask_report(petition_no: str, payload: AskReportIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """A senior officer wants a report without waiting for a hearing, or another one."""
    ctx.require("petition.review")
    p, t = await _load(db, ctx, petition_no)
    if p.report_status not in (None, "ACCEPTED") or t.status not in OPEN_STATES:
        raise bad_request("A report is already asked for, or the complaint is finished.")
    p.direction = payload.direction
    await _want_report(db, ctx, p, t, payload.report_due)
    add_event(db, ctx, t, "REPORT_ASKED", f"Action-taken report asked by {_date(p.report_due)}: {payload.direction}", internal=True)
    await db.commit()
    return await _shown(db, ctx, p, t)


@router.post("/{petition_no}/report", status_code=201)
async def write_report(petition_no: str, payload: ReportIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    p, t = await _load(db, ctx, petition_no)
    if not _writes(ctx, t):
        raise forbidden("Only whoever has the complaint, or their department's officer, writes its report.")
    if p.report_status not in WAITING_REPORT:
        raise bad_request("No report is asked for now.")
    db.add(GrvActionReport(tenant_id=ctx.tenant_id, petition_id=p.id, report=payload.report, file_ref=payload.file_ref, submitted_by=ctx.username, submitted_at=utcnow()))
    p.report_status = "SUBMITTED"
    add_event(db, ctx, t, "REPORT_SENT", "Action-taken report sent for review", internal=True)
    day = await find_day(db, ctx.tenant_id, p.day_id) if p.day_id else None
    from .tickets import nodal_officers
    reader = day.presiding if day and day.presiding != ctx.username else next((u for u in await nodal_officers(db, ctx.tenant_id) if u != ctx.username), None)
    await tell_staff(db, t, reader, "REPORT_SENT", f"the action-taken report for petition {p.petition_no} is ready for you to review.")
    await db.commit()
    return await _shown(db, ctx, p, t)


@router.post("/{petition_no}/review")
async def review_report(petition_no: str, payload: ReportReviewIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """A senior officer accepts the report, or sends it back with what is missing. Nobody passes their own."""
    p, t = await _load(db, ctx, petition_no)
    day = await find_day(db, ctx.tenant_id, p.day_id) if p.day_id else None
    if not _hears(ctx, day):
        raise forbidden("Only a senior officer reviews action-taken reports.")
    if p.report_status != "SUBMITTED":
        raise bad_request("There is no report to review now.")
    r = await db.scalar(select(GrvActionReport).where(GrvActionReport.petition_id == p.id, GrvActionReport.result.is_(None))
                        .order_by(GrvActionReport.submitted_at.desc()).limit(1))
    if r.submitted_by == ctx.username:
        raise forbidden("Another senior officer has to review a report you wrote.")
    r.result, r.review_note, r.reviewed_by, r.reviewed_at = payload.result, payload.note, ctx.username, utcnow()
    p.report_status = payload.result
    if payload.result == "RETURNED":
        p.report_due = max(p.report_due or today(), today() + datetime.timedelta(days=2))
        add_event(db, ctx, t, "REPORT_RETURNED", f"Action-taken report sent back: {payload.note}", internal=True)
        await tell_staff(db, t, r.submitted_by, "REPORT_RETURNED", f"the action-taken report for petition {p.petition_no} is sent back: {payload.note}. Send it again by {_date(p.report_due)}.")
    else:
        add_event(db, ctx, t, "REPORT_ACCEPTED", "A senior officer has accepted the report on the action taken")
        await tell_citizen(db, t, "REPORT_ACCEPTED", "a senior officer has accepted the report on the action taken on your petition.",
                           "మీ అర్జీపై తీసుకున్న చర్యల నివేదికను సీనియర్ అధికారి ఆమోదించారు.")
    await db.commit()
    return await _shown(db, ctx, p, t)


# ------------------------------------------------------------------------------------------------
# Home page counts and reminders
# ------------------------------------------------------------------------------------------------

async def petition_work(db: AsyncSession, ctx: GrvContext) -> Dict[str, Dict[str, int]]:
    async def count(*conds) -> int:
        return await db.scalar(select(func.count()).select_from(GrvPetition).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id)
                               .where(GrvPetition.tenant_id == ctx.tenant_id, visible(ctx), *conds)) or 0
    work: Dict[str, Dict[str, int]] = {}
    if ctx.can("ticket.work"):
        mine = [GrvPetition.report_status.in_(WAITING_REPORT),
                or_(GrvTicket.assigned_to == ctx.username, GrvTicket.department_code.in_(sorted(ctx.officer_of)))]
        work["petitionReports"] = {"count": await count(*mine), "late": await count(*mine, GrvPetition.report_due < today())}
    if ctx.can("petition.view"):
        presides = GrvPetition.day_id.in_(select(GrvGrievanceDay.id).where(GrvGrievanceDay.tenant_id == ctx.tenant_id, GrvGrievanceDay.presiding == ctx.username))
        mine = [] if ctx.can("petition.review") else [presides]
        work["petitionReviews"] = {"count": await count(GrvPetition.report_status == "SUBMITTED", *mine), "late": 0}
        heard_by_now = GrvPetition.day_id.in_(select(GrvGrievanceDay.id).where(GrvGrievanceDay.tenant_id == ctx.tenant_id, GrvGrievanceDay.held_on <= today()))
        work["hearings"] = {"count": await count(GrvPetition.hearing.is_(None), heard_by_now, *mine), "late": 0}
    return work


async def remind(db: AsyncSession, tenant_id: str) -> int:
    """People are reminded the day before their hearing; a late report is chased once with its writer and the grievance cell."""
    n = 0
    tomorrow = today() + datetime.timedelta(days=1)
    for p, t, d in (await db.execute(
            select(GrvPetition, GrvTicket, GrvGrievanceDay).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id).join(GrvGrievanceDay, GrvGrievanceDay.id == GrvPetition.day_id)
            .where(GrvPetition.tenant_id == tenant_id, GrvPetition.hearing.is_(None), GrvGrievanceDay.held_on == tomorrow))).all():
        if await notify(db, tenant_id, recipient=t.mobile, template="HEARING_TOMORROW", ticket_no=t.ticket_no, dedupe_key=f"hearing-{p.id}-{d.held_on}",
                        message_en=f"Complaint {t.ticket_no}: your hearing is tomorrow, turn {p.token}, about {turn_time(d, p.token)}, at {d.place}.",
                        message_te=f"ఫిర్యాదు {t.ticket_no}: రేపు మీ విచారణ, వంతు {p.token}, సుమారు {turn_time(d, p.token)}, {d.place}."):
            n += 1
    from .tickets import nodal_officers
    late = (await db.execute(select(GrvPetition, GrvTicket).join(GrvTicket, GrvTicket.id == GrvPetition.ticket_id).where(
        GrvPetition.tenant_id == tenant_id, GrvPetition.report_status.in_(WAITING_REPORT), GrvPetition.report_due < today()))).all()
    cell = (await nodal_officers(db, tenant_id))[:1] if late else []
    for p, t in late:
        for who in dict.fromkeys(x for x in [t.assigned_to, *cell] if x):
            if await notify(db, tenant_id, recipient=who, template="REPORT_LATE", ticket_no=t.ticket_no, channel="IN_APP", dedupe_key=f"report-late-{p.id}-{p.report_due}-{who}",
                            message_en=f"The action-taken report for petition {p.petition_no} was due by {_date(p.report_due)}."):
                n += 1
    return n
