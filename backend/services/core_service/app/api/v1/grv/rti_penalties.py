"""
After a second appeal (SRS GRV-FR-023): the penalty the Information Commission puts on an officer under Section 20, as its order
says, and whether it has been recovered, stayed or set aside; and a reminder before each hearing. The Commission decides; the RTI
cell records. Penalties are paid by the officer, not the corporation. Only the RTI cell and the officer see them.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvRtiAppeal, GrvRtiApplication, GrvRtiInput, GrvRtiPenalty, utcnow
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import RtiPenaltyIn, RtiPenaltyStatusIn
from .common import GrvContext, bad_request, conflict, get_setting, grv_context, not_found, notify, page, people, short_name

router = APIRouter(prefix="/rti")
N, P, A = GrvRtiPenalty, GrvRtiAppeal, GrvRtiApplication
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
STATUS_TEXT = {"IMPOSED": "to be recovered", "RECOVERED": "recovered", "STAYED": "stayed", "SET_ASIDE": "set aside"}


def _today() -> datetime.date:
    return datetime.datetime.now(IST).date()


async def _dicts(db: AsyncSession, ctx: GrvContext, rows: List[Any]) -> List[Dict]:
    """rows are (penalty, appeal_no, rti_no, subject)."""
    names = await people(db, [x for n, *_ in rows for x in (n.officer_username, n.recorded_by, n.status_by)])
    return [{
        "id": n.id, "appealNo": appeal_no, "rtiNo": rti_no, "subject": subject, "officerUsername": n.officer_username,
        "officerName": short_name(names.get(n.officer_username)) or n.officer_username, "days": n.days, "amount": n.amount,
        "disciplinary": n.disciplinary, "orderRef": n.order_ref, "orderDate": n.order_date, "reason": n.reason, "status": n.status,
        "statusDate": n.status_date, "statusRef": n.status_ref, "recordedByName": short_name(names.get(n.recorded_by)) or n.recorded_by,
        "recordedAt": n.recorded_at, "canUpdate": ctx.can("rti.sic_record") and n.status in ("IMPOSED", "STAYED") and n.amount > 0,
    } for n, appeal_no, rti_no, subject in rows]


def _visible(ctx: GrvContext) -> List[Any]:
    conds = [N.tenant_id == ctx.tenant_id]
    if not ctx.can("rti.view_all"):
        conds.append(N.officer_username == ctx.username)
    return conds


def _rows():
    return select(N, P.appeal_no, A.rti_no, A.subject).join(P, P.id == N.appeal_id).join(A, A.id == N.application_id)


async def listed(db: AsyncSession, ctx: GrvContext, a: GrvRtiApplication) -> List[Dict]:
    return await _dicts(db, ctx, (await db.execute(_rows().where(N.application_id == a.id, *_visible(ctx)).order_by(N.recorded_at))).all())


async def _answerable(db: AsyncSession, a: GrvRtiApplication) -> List[str]:
    """Who the Commission can hold to account: the PIO, whoever replied, and officers a PIO asked for help (Section 5(5))."""
    asked = (await db.execute(select(GrvRtiInput.asked_to).where(GrvRtiInput.application_id == a.id))).scalars().all()
    return list(dict.fromkeys(x for x in (a.pio_username, a.replied_by, *asked) if x))


async def _second_appeal(db: AsyncSession, ctx: GrvContext, appeal_no: str, lock: bool = False):
    if not ctx.can("rti.sic_record"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the RTI cell records the Commission's penalties.")
    q = select(P).where(P.tenant_id == ctx.tenant_id, P.appeal_no == appeal_no.strip().upper(), P.level == 2)
    ap = await db.scalar(q.with_for_update() if lock else q)
    if ap is None:
        raise not_found("That second appeal was not found. Only the Information Commission puts penalties on officers.")
    return ap, await db.scalar(select(A).where(A.id == ap.application_id))


@router.get("/appeals/{appeal_no}/officers")
async def officers(appeal_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """The officers a penalty in this appeal can be recorded against, and the most the Act allows."""
    _, a = await _second_appeal(db, ctx, appeal_no)
    who = await _answerable(db, a)
    names = await people(db, who)
    rule = await get_setting(db, ctx.tenant_id, "rti.penalty")
    return {"officers": [{"username": u, "name": short_name(names.get(u)) or u} for u in who], "perDay": rule["perDay"], "maximum": rule["maximum"]}


@router.post("/appeals/{appeal_no}/penalties", status_code=201)
async def record_penalty(appeal_no: str, payload: RtiPenaltyIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    from .rti import add_event, get_application
    ap, a = await _second_appeal(db, ctx, appeal_no, lock=True)
    if payload.officer_username not in await _answerable(db, a):
        raise bad_request("Choose the PIO of this application, or an officer the PIO asked for the information.")
    rule = await get_setting(db, ctx.tenant_id, "rti.penalty")
    per_day, maximum = Decimal(str(rule["perDay"])), Decimal(str(rule["maximum"]))
    if payload.amount > maximum:
        raise bad_request(f"The most the Act allows is Rs {maximum:,}. Check the order.")
    if payload.amount and payload.days and payload.amount > per_day * payload.days:
        raise bad_request(f"{payload.days} days at Rs {per_day:,} a day is Rs {per_day * payload.days:,}. Check the amount and the days.")
    if not payload.amount and not payload.disciplinary:
        raise bad_request("Enter the penalty, or say that disciplinary action was recommended.")
    if not ap.filed_at.replace(tzinfo=datetime.timezone.utc).astimezone(IST).date() <= payload.order_date <= _today():
        raise bad_request("The order is dated between the day the appeal was filed and today.")
    if await db.scalar(select(N.id).where(N.appeal_id == ap.id, N.officer_username == payload.officer_username)):
        raise conflict("A penalty on this officer is already recorded for this appeal.")
    n = N(tenant_id=ctx.tenant_id, application_id=a.id, appeal_id=ap.id, officer_username=payload.officer_username, days=payload.days,
          amount=payload.amount, disciplinary=payload.disciplinary, order_ref=payload.order_ref.strip(), order_date=payload.order_date,
          reason=payload.reason.strip(), recorded_by=ctx.username)
    db.add(n)
    name = short_name((await people(db, [n.officer_username])).get(n.officer_username)) or n.officer_username
    what = " and ".join(x for x in (f"a penalty of Rs {n.amount:,}" if n.amount else "", "disciplinary action recommended" if n.disciplinary else "") if x)
    add_event(db, ctx, a, "PENALTY", f"Commission's order {n.order_ref} on {name}: {what}", appeal=ap, internal=True)
    await notify(db, ctx.tenant_id, recipient=n.officer_username, template="RTI_PENALTY", ticket_no=a.rti_no, channel="IN_APP",
                 message_en=f"RTI {a.rti_no}: the Information Commission's order {n.order_ref} on you: {what} (Section 20)")
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


@router.get("/penalties")
async def list_penalties(view: str = Query("all", pattern="^(all|imposed|recovered|stayed|set_aside)$"), search: Optional[str] = Query(None),
                         skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context),
                         db: AsyncSession = Depends(get_read_db)):
    ctx.require("rti.view")
    conds = _visible(ctx)
    if view != "all":
        conds.append(N.status == view.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        conds.append(or_(A.rti_no.ilike(like), P.appeal_no.ilike(like), A.subject.ilike(like), N.order_ref.ilike(like), N.officer_username.ilike(like)))
    q = _rows().where(*conds)
    total = await db.scalar(select(func.count()).select_from(q.with_only_columns(N.id).subquery())) or 0
    rows = (await db.execute(q.order_by(N.order_date.desc(), N.id).offset(skip).limit(limit))).all()
    return page(await _dicts(db, ctx, rows), total, skip, limit)


@router.post("/penalties/{penalty_id}/status")
async def update_penalty(penalty_id: str, payload: RtiPenaltyStatusIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    from .rti import add_event
    ctx.require("rti.sic_record")
    n = await db.scalar(select(N).where(N.id == penalty_id, N.tenant_id == ctx.tenant_id).with_for_update())
    if n is None:
        raise not_found("That penalty was not found.")
    if n.status not in ("IMPOSED", "STAYED") or not n.amount:
        raise conflict(f"This penalty is already {STATUS_TEXT[n.status]}." if n.amount else "There is no money to recover in this order.")
    if payload.status == n.status:
        raise bad_request("Choose what has changed.")
    if not n.order_date <= payload.on <= _today():
        raise bad_request("Choose a date between the Commission's order and today.")
    n.status, n.status_date, n.status_ref, n.status_by = payload.status, payload.on, payload.reference.strip(), ctx.username
    ap, a = await db.scalar(select(P).where(P.id == n.appeal_id)), await db.scalar(select(A).where(A.id == n.application_id))
    add_event(db, ctx, a, "PENALTY", f"Penalty of Rs {n.amount:,} under order {n.order_ref} {STATUS_TEXT[n.status]} ({n.status_ref})", appeal=ap, internal=True)
    await notify(db, ctx.tenant_id, recipient=n.officer_username, template="RTI_PENALTY", ticket_no=a.rti_no, channel="IN_APP",
                 message_en=f"RTI {a.rti_no}: the penalty of Rs {n.amount:,} on you is {STATUS_TEXT[n.status]} ({n.status_ref})")
    await db.commit()
    return (await _dicts(db, ctx, [(n, ap.appeal_no, a.rti_no, a.subject)]))[0]


async def remind_hearings(db: AsyncSession, tenant_id: str, now: datetime.datetime) -> int:
    """Three days before a hearing, of a first appeal or at the Commission: the PIO and, for the Commission, the RTI cell."""
    from .tickets import nodal_officers
    n = 0
    rows = (await db.execute(select(P, A).join(A, A.id == P.application_id).where(
        P.tenant_id == tenant_id, P.status.in_(("HEARING", "WITH_SIC")), P.hearing_at > now, P.hearing_at <= now + datetime.timedelta(days=3)))).all()
    cell = (await nodal_officers(db, tenant_id))[:1] if any(p.level == 2 for p, _ in rows) else []
    for p, a in rows:
        when = p.hearing_at.replace(tzinfo=datetime.timezone.utc).astimezone(IST)
        where = "the Information Commission" if p.level == 2 else "the appellate authority"
        for who in dict.fromkeys(x for x in ([a.pio_username, *cell] if p.level == 2 else [a.pio_username]) if x):
            if await notify(db, tenant_id, recipient=who, template="RTI_HEARING_SOON", ticket_no=a.rti_no, channel="IN_APP",
                            message_en=f"RTI {a.rti_no}: hearing of appeal {p.appeal_no} before {where} on {when:%d %b %Y, %I:%M %p}. Keep the records ready.",
                            dedupe_key=f"rti-hear-{p.id[:18]}-{p.hearing_at:%Y%m%d%H%M}-{who}"[:120]):
                n += 1
    return n
