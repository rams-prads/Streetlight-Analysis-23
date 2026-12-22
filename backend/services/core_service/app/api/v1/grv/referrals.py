"""
Referrals from public representatives (SRS GRV-FR-008): the register of councillors, MLAs, MPs and others who send people's
complaints to the city, which complaint came from whom with their letter, and the periodic status letter that tells each of them
how everything they sent is going. The complaint's own VIP mark and "referred by" line keep working as before; this adds who.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvReferral, GrvRepresentative, GrvStatusLetter, GrvTicket, utcnow
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import LetterIn, ReferralIn, RepresentativeIn

from .common import (
    IST, OPEN_STATES, PRIORITY_RANK, GrvContext, add_event, bad_request, categories, conflict, describe, dumps, get_setting, grv_context,
    loads, next_number, not_found, notify, page, people, short_name, ward_maps,
)

router = APIRouter(prefix="/referrals")

OFFICES = {"COUNCILLOR": "Ward Councillor", "MAYOR": "Mayor", "MLA": "MLA", "MLC": "MLC", "MP": "MP", "MINISTER": "Minister", "OTHER": "Public representative"}


def title(r: GrvRepresentative) -> str:
    """'K. Sudha Rani, Ward Councillor (Ward 14)': what the complaint's "referred by" line says."""
    return f"{r.name}, {OFFICES.get(r.office, r.office)}{f' ({r.area})' if r.area else ''}"


async def find_representative(db: AsyncSession, tenant_id: str, rep_id: str, active: bool = True) -> GrvRepresentative:
    r = await db.scalar(select(GrvRepresentative).where(GrvRepresentative.tenant_id == tenant_id, GrvRepresentative.id == rep_id))
    if r is None:
        raise not_found("That representative is not in the register.")
    if active and not r.is_active:
        raise bad_request(f"{r.name} is no longer in office. Choose another, or put them back in office first.")
    return r


async def refer(db: AsyncSession, tenant_id: str, ticket: GrvTicket, rep: GrvRepresentative, letter, username: str) -> GrvReferral:
    """Ties a complaint to who sent it. One complaint has one representative; choosing another replaces it."""
    row = await db.scalar(select(GrvReferral).where(GrvReferral.tenant_id == tenant_id, GrvReferral.ticket_id == ticket.id))
    if row is None:
        row = GrvReferral(tenant_id=tenant_id, ticket_id=ticket.id, created_by=username)
        db.add(row)
    row.representative_id = rep.id
    row.letter_no, row.letter_date, row.letter_ref = (letter.letter_no or "").strip() or None, letter.letter_date, letter.letter_ref
    ticket.is_vip, ticket.vip_reference = True, title(rep)[:200]
    return row


async def unrefer(db: AsyncSession, tenant_id: str, ticket_id: str) -> None:
    row = await db.scalar(select(GrvReferral).where(GrvReferral.tenant_id == tenant_id, GrvReferral.ticket_id == ticket_id))
    if row is not None:
        await db.delete(row)


def check_letter_date(value: Optional[datetime.date]) -> None:
    if value and value > (utcnow() + IST).date():
        raise bad_request("The letter's date is in the future.")


# ------------------------------------------------------------------------------------------------
# The register, with how each one's complaints are going
# ------------------------------------------------------------------------------------------------

async def _figures(db: AsyncSession, tenant_id: str) -> Dict[str, Dict[str, Any]]:
    now = utcnow()
    is_open = GrvTicket.status.in_(OPEN_STATES)
    rows = (await db.execute(
        select(GrvReferral.representative_id, func.count(), func.sum(case((is_open, 1), else_=0)),
               func.sum(case((and_(is_open, GrvTicket.sla_due_at < now), 1), else_=0)), func.min(case((is_open, GrvReferral.created_at))))
        .join(GrvTicket, GrvTicket.id == GrvReferral.ticket_id).where(GrvReferral.tenant_id == tenant_id)
        .group_by(GrvReferral.representative_id))).all()
    letters = dict((await db.execute(select(GrvStatusLetter.representative_id, func.max(GrvStatusLetter.issued_at)).where(
        GrvStatusLetter.tenant_id == tenant_id).group_by(GrvStatusLetter.representative_id))).all())
    out = {r[0]: {"all": r[1], "open": int(r[2] or 0), "late": int(r[3] or 0), "waitingSince": r[4]} for r in rows}
    for rep_id, at in letters.items():
        out.setdefault(rep_id, {"all": 0, "open": 0, "late": 0, "waitingSince": None})["lastLetterAt"] = at
    return out


def _moment(value: Any) -> Optional[datetime.datetime]:
    """SQLite gives an aggregate over a CASE back as text."""
    return datetime.datetime.fromisoformat(value) if isinstance(value, str) else value


def _letter_due(f: Dict[str, Any], days: float) -> Optional[datetime.datetime]:
    """While anything is open, a letter is due so many days after the last one, or after the first complaint if none was sent."""
    since = _moment(f.get("waitingSince"))
    if not f.get("open") or since is None:
        return None
    last = _moment(f.get("lastLetterAt"))
    return max(since, last) + datetime.timedelta(days=float(days)) if last else since + datetime.timedelta(days=float(days))


def _rep_dict(r: GrvRepresentative, f: Dict[str, Any], days: float, wards: Dict[str, Dict]) -> Dict:
    due = _letter_due(f, days)
    ward = wards.get(r.ward_id or "", {})
    return {"id": r.id, "name": r.name, "office": r.office, "officeText": OFFICES.get(r.office, r.office), "area": r.area, "wardId": r.ward_id,
            "wardNumber": ward.get("wardNumber"), "address": r.address, "mobile": r.mobile, "email": r.email, "isActive": r.is_active,
            "title": title(r), "open": f.get("open", 0), "late": f.get("late", 0), "all": f.get("all", 0),
            "lastLetterAt": _moment(f.get("lastLetterAt")), "letterDueAt": due, "letterDue": bool(due and due <= utcnow())}


@router.get("/representatives")
async def list_representatives(search: Optional[str] = Query(None), office: Optional[str] = Query(None),
                               letter_due: bool = Query(False, alias="letterDue"), active: bool = Query(False),
                               skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                               ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("referral.view")
    figures = await _figures(db, ctx.tenant_id)
    days = (await get_setting(db, ctx.tenant_id, "referral"))["letterDays"]
    stmt = select(GrvRepresentative).where(GrvRepresentative.tenant_id == ctx.tenant_id)
    if office:
        stmt = stmt.where(GrvRepresentative.office == office.upper())
    if active:
        stmt = stmt.where(GrvRepresentative.is_active.is_(True))
    if letter_due:
        now = utcnow()
        stmt = stmt.where(GrvRepresentative.id.in_([k for k, f in figures.items() if (d := _letter_due(f, days)) and d <= now]))
    text = (search or "").strip()
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(GrvRepresentative.name.ilike(like), GrvRepresentative.area.ilike(like), GrvRepresentative.mobile.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvRepresentative.is_active.desc(), GrvRepresentative.name).offset(skip).limit(limit))).scalars().all()
    wards = await ward_maps(db, ctx.tenant_id)
    return page([_rep_dict(r, figures.get(r.id, {}), days, wards) for r in rows], total, skip, limit)


async def _save(db: AsyncSession, ctx: GrvContext, r: GrvRepresentative, p: RepresentativeIn) -> Dict:
    if p.ward_id and not await db.scalar(select(Ward.id).where(Ward.id == p.ward_id, Ward.tenant_id == ctx.tenant_id)):
        raise bad_request("That ward was not found. Choose it from the list.")
    twin = await db.scalar(select(GrvRepresentative.id).where(
        GrvRepresentative.tenant_id == ctx.tenant_id, func.lower(GrvRepresentative.name) == p.name.lower(), GrvRepresentative.office == p.office,
        GrvRepresentative.id != (r.id or "")))
    if twin:
        raise conflict(f"{p.name} is already in the register as {OFFICES[p.office]}.")
    r.name, r.office, r.area, r.ward_id = p.name, p.office, (p.area or "").strip() or None, p.ward_id
    r.address, r.mobile, r.email, r.is_active, r.updated_by = p.address, p.mobile, p.email, p.is_active, ctx.username
    db.add(r)
    await db.commit()
    days = (await get_setting(db, ctx.tenant_id, "referral"))["letterDays"]
    return _rep_dict(r, (await _figures(db, ctx.tenant_id)).get(r.id, {}), days, await ward_maps(db, ctx.tenant_id))


@router.post("/representatives", status_code=201)
async def add_representative(payload: RepresentativeIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("referral.manage")
    return await _save(db, ctx, GrvRepresentative(tenant_id=ctx.tenant_id), payload)


@router.put("/representatives/{rep_id}")
async def change_representative(rep_id: str, payload: RepresentativeIn, ctx: GrvContext = Depends(grv_context),
                                db: AsyncSession = Depends(get_write_db)):
    ctx.require("referral.manage")
    return await _save(db, ctx, await find_representative(db, ctx.tenant_id, rep_id, active=False), payload)


# ------------------------------------------------------------------------------------------------
# The complaints they sent
# ------------------------------------------------------------------------------------------------

@router.get("")
async def list_referrals(representative_id: Optional[str] = Query(None, alias="representativeId"), office: Optional[str] = Query(None),
                         state: Optional[str] = Query(None, description="open, late or done"), search: Optional[str] = Query(None),
                         skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("referral.view")
    stmt = (select(GrvReferral, GrvRepresentative, GrvTicket).join(GrvRepresentative, GrvRepresentative.id == GrvReferral.representative_id)
            .join(GrvTicket, GrvTicket.id == GrvReferral.ticket_id).where(GrvReferral.tenant_id == ctx.tenant_id))
    if representative_id:
        stmt = stmt.where(GrvReferral.representative_id == representative_id)
    if office:
        stmt = stmt.where(GrvRepresentative.office == office.upper())
    if state in ("open", "late"):
        stmt = stmt.where(GrvTicket.status.in_(OPEN_STATES))
    if state == "late":
        stmt = stmt.where(GrvTicket.sla_due_at < utcnow())
    if state == "done":
        stmt = stmt.where(GrvTicket.status.not_in(OPEN_STATES))
    text = (search or "").strip()
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(GrvTicket.ticket_no.ilike(like), GrvRepresentative.name.ilike(like), GrvReferral.letter_no.ilike(like),
                              GrvTicket.description.ilike(like), GrvTicket.complainant_name.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(GrvReferral.id).order_by(None).subquery())) or 0
    is_open = case((GrvTicket.status.in_(OPEN_STATES), 0), else_=1)
    rows = (await db.execute(stmt.order_by(is_open, GrvTicket.sla_due_at, GrvTicket.id).offset(skip).limit(limit))).all()
    items = await describe(db, ctx.tenant_id, [t for _, _, t in rows])
    for item, (ref, rep, _) in zip(items, rows):
        item["referral"] = referral_dict(ref, rep)
    return page(items, total, skip, limit)


def referral_dict(ref: GrvReferral, rep: GrvRepresentative) -> Dict:
    return {"representativeId": rep.id, "name": rep.name, "office": rep.office, "officeText": OFFICES.get(rep.office, rep.office), "title": title(rep),
            "letterNo": ref.letter_no, "letterDate": ref.letter_date, "letterRef": ref.letter_ref, "at": ref.created_at}


async def ticket_referral(db: AsyncSession, t: GrvTicket) -> Optional[Dict]:
    row = (await db.execute(select(GrvReferral, GrvRepresentative).join(GrvRepresentative, GrvRepresentative.id == GrvReferral.representative_id)
                            .where(GrvReferral.tenant_id == t.tenant_id, GrvReferral.ticket_id == t.id))).first()
    return referral_dict(*row) if row else None


@router.post("/tickets/{ticket_no}")
async def refer_ticket(ticket_no: str, payload: ReferralIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """A complaint already in the register turns out to have come through a representative, or its letter arrives later."""
    from .tickets import _rebase_due, load_ticket, ticket_hours
    ctx.require("referral.manage")
    t = await load_ticket(db, ctx, ticket_no, for_update=True)
    if t.status not in OPEN_STATES:
        raise bad_request("This complaint is already finished.")
    check_letter_date(payload.letter_date)
    rep = await find_representative(db, ctx.tenant_id, payload.representative_id)
    await refer(db, ctx.tenant_id, t, rep, payload, ctx.username)
    vip = await get_setting(db, ctx.tenant_id, "vip.priority")
    if PRIORITY_RANK.get(vip, 0) > PRIORITY_RANK.get(t.priority, 0):
        cat = (await categories(db, ctx.tenant_id)).get(t.category_code)
        t.priority = vip
        if cat:
            _rebase_due(t, await ticket_hours(db, t, cat, vip))
    add_event(db, ctx, t, "REFERRED", f"Referred by {title(rep)}{f', letter {payload.letter_no}' if payload.letter_no else ''}", internal=True)
    await db.commit()
    return {"message": f"Referred by {rep.name}", "ticketNo": t.ticket_no, "referral": await ticket_referral(db, t)}


# ------------------------------------------------------------------------------------------------
# The periodic status letter
# ------------------------------------------------------------------------------------------------

def _state(item: Dict) -> str:
    """How the letter puts it, in words a councillor would use."""
    s = item["status"]
    if s in ("RESOLVED", "CLOSED"):
        done = item.get("resolvedAt") or item.get("closedAt")
        return f"Fixed on {(done + IST):%d %b %Y}" if done else "Closed"
    if s == "REJECTED":
        return "Not taken up"
    if s == "MERGED":
        return f"Joined to {item['mergedInto']}, for the same work" if item.get("mergedInto") else "Joined to another complaint"
    doing = {"OPEN": "Received", "ASSIGNED": "Given to the department", "IN_PROGRESS": "Work has started", "REOPENED": "Opened again"}[s]
    due = f"{(item['slaDueAt'] + IST):%d %b %Y}"
    return f"{doing}; it was to be fixed by {due} and is late" if item["late"] else f"{doing}; to be fixed by {due}"


async def _content(db: AsyncSession, tenant_id: str, rep: GrvRepresentative) -> Dict:
    """Everything still open, and what finished since the last letter (or ever, in the first one)."""
    last = await db.scalar(select(func.max(GrvStatusLetter.issued_at)).where(GrvStatusLetter.tenant_id == tenant_id, GrvStatusLetter.representative_id == rep.id))
    finished = func.coalesce(GrvTicket.closed_at, GrvTicket.resolved_at, GrvTicket.updated_at)
    stmt = select(GrvReferral, GrvTicket).join(GrvTicket, GrvTicket.id == GrvReferral.ticket_id).where(
        GrvReferral.tenant_id == tenant_id, GrvReferral.representative_id == rep.id)
    if last:
        # fixed then, closed since: it was already told as fixed
        stmt = stmt.where(or_(GrvTicket.status.in_(OPEN_STATES), func.coalesce(GrvTicket.resolved_at, finished) > last))
    rows = (await db.execute(stmt.order_by(GrvTicket.created_at))).all()
    items = await describe(db, tenant_id, [t for _, t in rows], public=True)
    lines = [{"ticketNo": i["ticketNo"], "about": i["categoryEn"], "place": ", ".join(x for x in (i["address"], f"ward {i['wardNumber']}" if i["wardNumber"] else None) if x),
              "receivedAt": i["createdAt"].isoformat(), "letterNo": ref.letter_no, "letterDate": ref.letter_date.isoformat() if ref.letter_date else None, "department": i["departmentEn"],
              "open": i["status"] in OPEN_STATES, "late": i["late"], "state": _state(i)} for i, (ref, _) in zip(items, rows)]
    return {"to": {"name": rep.name, "office": OFFICES.get(rep.office, rep.office), "area": rep.area, "address": rep.address},
            "since": last.isoformat() if last else None,
            "lines": [x for x in lines if x["open"]] + [x for x in lines if not x["open"]],
            "open": sum(x["open"] for x in lines), "late": sum(x["late"] for x in lines), "done": sum(not x["open"] for x in lines)}


@router.get("/representatives/{rep_id}/letter")
async def preview_letter(rep_id: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("referral.view")
    return {"letterNo": None, "issuedAt": None, "issuedByName": None, "note": None, "sentBy": None,
            **await _content(db, ctx.tenant_id, await find_representative(db, ctx.tenant_id, rep_id, active=False))}


@router.post("/representatives/{rep_id}/letter", status_code=201)
async def issue_letter(rep_id: str, payload: LetterIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """Numbers the letter and keeps it exactly as sent; the next one starts from here."""
    ctx.require("referral.manage")
    rep = await find_representative(db, ctx.tenant_id, rep_id, active=False)
    content = await _content(db, ctx.tenant_id, rep)
    if not content["lines"]:
        raise bad_request(f"There is nothing new to tell {rep.name}: nothing is open, and nothing has finished since the last letter.")
    if payload.sent_by == "EMAIL" and not rep.email:
        raise bad_request(f"{rep.name} has no e-mail address in the register. Add it, or send the letter by hand or post.")
    letter = GrvStatusLetter(tenant_id=ctx.tenant_id, representative_id=rep.id, letter_no=f"{ctx.tenant_id}-SL-{await next_number(db, ctx.tenant_id, 'status_letter'):05d}",
                             note=payload.note, sent_by=payload.sent_by, content_json=dumps(content), issued_by=ctx.username, issued_at=utcnow())
    db.add(letter)
    if payload.sent_by == "EMAIL":
        await notify(db, ctx.tenant_id, recipient=rep.email, template="STATUS_LETTER", channel="EMAIL", dedupe_key=f"status-letter-{letter.letter_no}",
                     message_en=f"Status letter {letter.letter_no}: {content['open']} open and {content['done']} finished of the complaints you sent.")
    await db.commit()
    return await _letter_dict(db, letter)


async def _letter_dict(db: AsyncSession, x: GrvStatusLetter) -> Dict:
    names = await people(db, [x.issued_by])
    return {"letterNo": x.letter_no, "issuedAt": x.issued_at, "issuedByName": short_name(names.get(x.issued_by)) or x.issued_by, "note": x.note,
            "sentBy": x.sent_by, **loads(x.content_json, {})}


@router.get("/letters")
async def list_letters(representative_id: Optional[str] = Query(None, alias="representativeId"), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("referral.view")
    stmt = select(GrvStatusLetter, GrvRepresentative.name).join(GrvRepresentative, GrvRepresentative.id == GrvStatusLetter.representative_id).where(
        GrvStatusLetter.tenant_id == ctx.tenant_id)
    if representative_id:
        stmt = stmt.where(GrvStatusLetter.representative_id == representative_id)
    if (search or "").strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvStatusLetter.letter_no.ilike(like), GrvRepresentative.name.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.with_only_columns(GrvStatusLetter.id).subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvStatusLetter.issued_at.desc()).offset(skip).limit(limit))).all()
    items: List[Dict] = []
    for x, name in rows:
        c = loads(x.content_json, {})
        items.append({"letterNo": x.letter_no, "name": name, "issuedAt": x.issued_at, "sentBy": x.sent_by, "open": c.get("open", 0), "done": c.get("done", 0)})
    return page(items, total, skip, limit)


@router.get("/letters/{letter_no}")
async def read_letter(letter_no: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("referral.view")
    x = await db.scalar(select(GrvStatusLetter).where(GrvStatusLetter.tenant_id == ctx.tenant_id, GrvStatusLetter.letter_no == letter_no.strip().upper()))
    if x is None:
        raise not_found("That letter was not found.")
    return await _letter_dict(db, x)


async def letters_due(db: AsyncSession, tenant_id: str) -> List[GrvRepresentative]:
    days = (await get_setting(db, tenant_id, "referral"))["letterDays"]
    now = utcnow()
    ids = [k for k, f in (await _figures(db, tenant_id)).items() if (d := _letter_due(f, days)) and d <= now]
    return list((await db.execute(select(GrvRepresentative).where(GrvRepresentative.id.in_(ids)).order_by(GrvRepresentative.name))).scalars().all()) if ids else []


async def remind(db: AsyncSession, tenant_id: str) -> int:
    """The grievance cell hears once when each status letter falls due."""
    from .tickets import nodal_officers
    n = 0
    due = await letters_due(db, tenant_id)
    figures = await _figures(db, tenant_id) if due else {}
    for who in (await nodal_officers(db, tenant_id))[:1] if due else []:
        for r in due:
            last = _moment(figures[r.id].get("lastLetterAt"))
            if await notify(db, tenant_id, recipient=who, template="STATUS_LETTER_DUE", channel="IN_APP",
                            message_en=f"A status letter is due to {title(r)}: {figures[r.id]['open']} of the complaints they sent are open.",
                            dedupe_key=f"status-letter-due-{r.id}-{f'{last:%Y%m%d%H%M%S}' if last else 'first'}"):
                n += 1
    return n
