"""
Risk-based inspection (TRL-T14) and the inspector's field app: the schedule by risk, the checklist on the phone, and the report
that sets the next visit. High-risk trades are visited every six months and medium-risk trades every year (settings); low-risk
trades are checked on a random sample in the monthly drive (TRL-T12), whose visits arrive here as well.
"""
import datetime
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.trl_calc import add_months, checklist_for, next_inspection
from app.db.models import User, Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (TrlDrive, TrlEstablishment, TrlInspection, TrlRegistration, TrlSuspect, TrlTradeCategory, TrlTradeClass)
from app.schemas.trl import InspectionAssignIn, InspectionReportIn

from . import siting
from .common import TrlContext, audit, get_setting, person_name, trl_context
from .proof import directions_url, proof_dict, proof_of, prove, shops_of
from .uploads import ALLOWED_TYPES, REF_PATTERN, STORAGE_DIR, store_upload, upload_exists

router = APIRouter()

KIND_TEXT = {"ROUTINE": "Routine inspection", "DRIVE_SAMPLE": "Drive: a licence picked at random", "DRIVE_PLACE": "Drive: a place that may be unlicensed",
             "DRIVE_LAPSED": "Drive: a licence not renewed"}
RESULT_TEXT = {"CLEAR": "All clear", "FINDINGS": "Findings", "TRADING": "Trading without a licence", "NOT_A_TRADE": "Not a trade",
               "NOT_FOUND": "Nothing found at the place"}
ACTIVE = ("IN_FORCE", "NOT_RENEWED", "SUSPENDED")
#: what a visit to a licence not renewed can find
LAPSED_RESULT_TEXT = {"TRADING": "Still trading without renewing", "NOT_FOUND": "No longer trading there"}


def result_text(v: TrlInspection) -> str:
    texts = LAPSED_RESULT_TEXT if v.kind == "DRIVE_LAPSED" else RESULT_TEXT
    return texts.get(v.result or "", "")


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


# ------------------------------------------------------------------------------------------------
# Who inspects where, and when a trade is next visited
# ------------------------------------------------------------------------------------------------

async def inspectors(db: AsyncSession, tenant_id: str) -> List[Tuple[str, str]]:
    """The city's licensing inspectors, as (username, name), in a fixed order."""
    rows = (await db.execute(select(User.username, User.full_name).where(User.tenant_id == tenant_id, User.role == "licensing_inspector",
                                                                       User.is_active.is_(True)).order_by(User.username))).all()
    out = []
    for username, _ in rows:
        out.append((username, await person_name(db, username)))
    return out


async def inspector_for(db: AsyncSession, tenant_id: str, ward_id: str, *, team: Optional[List[Tuple[str, str]]] = None,
                        beats: Optional[Dict] = None) -> Optional[str]:
    """The inspector whose beat the ward is in; a ward with no one named is shared among the inspectors by ward number."""
    beats = beats if beats is not None else (await get_setting(db, tenant_id, "inspection.beats") or {})
    team = team if team is not None else await inspectors(db, tenant_id)
    named = beats.get(ward_id)
    if named and named in {u for u, _ in team}:
        return named
    if not team:
        return None
    number = await db.scalar(select(Ward.ward_number).where(Ward.id == ward_id)) or 0
    return team[int(number) % len(team)][0]


async def schedule_routine(db: AsyncSession, est: TrlEstablishment, risk: str, *, after: datetime.date, actor: str) -> Optional[TrlInspection]:
    """Sets the trade's next routine visit by its risk, unless one is already set. Nothing for a risk with no routine visits."""
    settings = await get_setting(db, est.tenant_id, "inspection")
    due = next_inspection(after, risk, settings.get("everyMonths") or {})
    if due is None:
        return None
    if await db.scalar(select(TrlInspection.id).where(TrlInspection.establishment_id == est.id, TrlInspection.status == "DUE",
                                                      TrlInspection.kind == "ROUTINE")):
        return None
    who = await inspector_for(db, est.tenant_id, est.ward_id)
    if who is None:
        return None
    visit = TrlInspection(tenant_id=est.tenant_id, kind="ROUTINE", establishment_id=est.id, ward_id=est.ward_id, risk=risk, due_on=due,
                          inspector=who, status="DUE", created_by=actor)
    db.add(visit)
    return visit


async def cancel_visits(db: AsyncSession, est_id: str) -> int:
    """A licence that closes or is cancelled has no more visits."""
    rows = (await db.execute(select(TrlInspection).where(TrlInspection.establishment_id == est_id, TrlInspection.status == "DUE"))).scalars().all()
    for r in rows:
        r.status = "CANCELLED"
    return len(rows)


async def _needs(db: AsyncSession, est: TrlEstablishment) -> List[str]:
    """The registrations the trade holds or must hold: each adds its question to the checklist."""
    from .licensing import needed_kinds, needs_of
    held = set((await db.execute(select(TrlRegistration.kind).where(TrlRegistration.establishment_id == est.id))).scalars().all())
    needed = needed_kinds((await needs_of(db, est.tenant_id, [est.category_id])).get(est.category_id, []), est.area_sqft, est.units)
    return sorted(held | set(needed))


# ------------------------------------------------------------------------------------------------
# Reading the schedule
# ------------------------------------------------------------------------------------------------

def _week_end(now: datetime.date, settings: Dict) -> datetime.date:
    return now + datetime.timedelta(days=int(settings.get("weekDays") or 7) - 1)


@router.get("/inspections/setup")
async def inspections_setup(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What the inspection screens need: the inspectors, how often each risk is visited, and the trades a place may turn out to be."""
    ctx.require("inspections.view")
    settings = await get_setting(db, ctx.tenant_id, "inspection")
    cats = (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.is_active.is_(True))
                             .order_by(TrlTradeCategory.name))).scalars().all()
    return {"inspectors": [{"username": u, "name": n} for u, n in await inspectors(db, ctx.tenant_id)],
            "everyMonths": settings.get("everyMonths") or {}, "atPlaceMetres": int(settings.get("atPlaceMetres") or 75),
            "trades": [{"id": c.id, "name": c.name, "risk": c.risk} for c in cats], "me": ctx.username, "today": today()}


@router.get("/inspections/summary")
async def inspections_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The week's visits in one sentence: how many are due, how many are high risk, overdue, and what last month found."""
    ctx.require("inspections.view")
    now = today()
    settings = await get_setting(db, ctx.tenant_id, "inspection")
    week_end = _week_end(now, settings)
    I = TrlInspection
    due = (await db.execute(select(I.inspector, I.risk, I.due_on, I.kind).where(I.tenant_id == ctx.tenant_id, I.status == "DUE", I.due_on <= week_end))).all()
    month_start = now.replace(day=1)
    done = (await db.execute(select(I.findings, I.result).where(I.tenant_id == ctx.tenant_id, I.status == "DONE", I.done_on >= month_start))).all()
    names = {u: n for u, n in await inspectors(db, ctx.tenant_id)}
    by: Dict[str, int] = {}
    for who, *_ in due:
        by[who] = by.get(who, 0) + 1
    team = [{"username": u, "name": names.get(u) or await person_name(db, u), "due": by.get(u, 0)} for u in sorted(set(names) | set(by))]
    return {"week": len(due), "high": sum(1 for _, r, _, _ in due if r == "HIGH"), "overdue": sum(1 for _, _, d, _ in due if d < now),
            "drive": sum(1 for *_, k in due if k != "ROUTINE"), "doneThisMonth": len(done),
            "findingsThisMonth": sum(1 for f, r in done if f or r == "TRADING"), "weekEnds": week_end, "today": now,
            "everyMonths": settings.get("everyMonths") or {}, "byInspector": team,
            "mine": by.get(ctx.username, 0) if ctx.can("inspections.report") else None}


async def _row(db: AsyncSession, v: TrlInspection, cache: Dict) -> Dict:
    async def name_of(u: str) -> str:
        if u not in cache:
            cache[u] = await person_name(db, u)
        return cache[u]
    ward = cache.get(("w", v.ward_id))
    if ward is None:
        ward = cache[("w", v.ward_id)] = await db.get(Ward, v.ward_id)
    proof = await proof_of(db, v.id) if v.status == "DONE" else None
    row = {"id": v.id, "proofStatus": proof.status if proof else None, "awayM": proof.distance_m if proof else None, "kind": v.kind, "kindText": KIND_TEXT.get(v.kind, v.kind), "dueOn": v.due_on, "status": v.status, "result": v.result,
           "resultText": result_text(v), "findings": v.findings, "risk": v.risk, "inspector": v.inspector,
           "inspectorName": await name_of(v.inspector), "doneOn": v.done_on,
           "ward": {"id": ward.id, "number": ward.ward_number, "name": ward.ward_name} if ward else None}
    if v.establishment_id:
        est = await db.get(TrlEstablishment, v.establishment_id)
        cat = await db.get(TrlTradeCategory, est.category_id)
        row.update({"name": est.name, "licenceNo": est.licence_no, "trade": cat.name if cat else "",
                    "place": ", ".join(x for x in (est.door_no, est.road_name) if x)})
    else:
        s = await db.get(TrlSuspect, v.suspect_id)
        cat = await db.get(TrlTradeCategory, s.category_id) if s and s.category_id else None
        row.update({"name": f"{s.door_no or ''} {s.road_name or ''}".strip() if s else "", "suspectRef": s.ref_no if s else None,
                    "trade": f"Looks like {cat.name.lower()}" if cat else "Trade not known", "place": s.sign_text and f"Board says “{s.sign_text}”" or ""})
    return row


@router.get("/inspections")
async def list_inspections(view: str = Query("week"), inspector: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                           search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                           ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """
    The visits: `view` week (due by the end of the week, overdue first), overdue, later, or done (newest first). `inspector`
    narrows to one person, or `me`. Search a trade, licence number, road or place reference.
    """
    ctx.require("inspections.view")
    now = today()
    settings = await get_setting(db, ctx.tenant_id, "inspection")
    I, E, S = TrlInspection, TrlEstablishment, TrlSuspect
    stmt = select(I).outerjoin(E, E.id == I.establishment_id).outerjoin(S, S.id == I.suspect_id).where(I.tenant_id == ctx.tenant_id)
    if view == "done":
        stmt = stmt.where(I.status == "DONE")
    else:
        stmt = stmt.where(I.status == "DUE")
        if view == "overdue":
            stmt = stmt.where(I.due_on < now)
        elif view == "later":
            stmt = stmt.where(I.due_on > _week_end(now, settings))
        elif view != "all":
            stmt = stmt.where(I.due_on <= _week_end(now, settings))
    if inspector:
        stmt = stmt.where(I.inspector == (ctx.username if inspector == "me" else inspector))
    if kind in ("ROUTINE", "DRIVE"):
        stmt = stmt.where(I.kind == "ROUTINE" if kind == "ROUTINE" else I.kind != "ROUTINE")
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(E.name.ilike(q), E.licence_no.ilike(q), E.road_name.ilike(q), S.ref_no.ilike(q), S.road_name.ilike(q), S.sign_text.ilike(q)))
    order = (I.done_at.desc(),) if view == "done" else (I.due_on, I.risk, I.id)
    rows, total = await paginate(db, stmt.order_by(*order), skip, limit)
    cache: Dict = {}
    return page([await _row(db, v, cache) for (v,) in rows], total, skip, limit)


async def _visit(db: AsyncSession, tenant_id: str, visit_id: str, *, lock: bool = False) -> TrlInspection:
    stmt = select(TrlInspection).where(TrlInspection.tenant_id == tenant_id, TrlInspection.id == visit_id)
    if lock:
        stmt = stmt.with_for_update()
    v = await db.scalar(stmt)
    if v is None:
        raise not_found("No such inspection.")
    return v


async def _charged_by_road(db: AsyncSession, est: TrlEstablishment) -> bool:
    """Whether the trade's fee class sets the fee by area and the road's width."""
    basis = await db.scalar(select(TrlTradeClass.basis).join(TrlTradeCategory, (TrlTradeCategory.class_code == TrlTradeClass.code) &
                                                              (TrlTradeCategory.tenant_id == TrlTradeClass.tenant_id))
                            .where(TrlTradeCategory.id == est.category_id))
    return basis == "AREA_ROAD"


async def questions_for(db: AsyncSession, v: TrlInspection) -> List[str]:
    settings = await get_setting(db, v.tenant_id, "inspection")
    if not v.establishment_id or v.kind == "DRIVE_LAPSED":
        return []
    est = await db.get(TrlEstablishment, v.establishment_id)
    return checklist_for(v.risk, await _needs(db, est), settings)


async def visit_detail(db: AsyncSession, v: TrlInspection) -> Dict:
    cache: Dict = {}
    out = await _row(db, v, cache)
    settings = await get_setting(db, v.tenant_id, "inspection")
    upin = None
    if v.establishment_id:
        est = await db.get(TrlEstablishment, v.establishment_id)
        upin = est.property_upin
        last = await db.scalar(select(TrlInspection).where(TrlInspection.establishment_id == est.id, TrlInspection.status == "DONE",
                                                           TrlInspection.id != v.id).order_by(TrlInspection.done_on.desc()).limit(1))
        out.update({"roadWidthFt": est.road_width_ft, "asksRoadWidth": await _charged_by_road(db, est),
                    "owner": est.owner_name, "licenceStatus": est.status, "areaSqft": est.area_sqft, "units": est.units,
                    "lastVisit": {"on": last.done_on, "result": last.result, "resultText": result_text(last),
                                  "findings": last.findings, "by": await person_name(db, last.inspector)} if last else None})
    else:
        s = await db.get(TrlSuspect, v.suspect_id)
        upin = s.property_upin if s else None
        names = (await get_setting(db, v.tenant_id, "unlicensed")).get("sources") or {}
        out.update({"suspect": {"ref": s.ref_no, "score": s.score, "sources": [names.get(c, {}).get("name", c) for c in s.sources.split(",") if c],
                                "status": s.status, "categoryId": s.category_id, "signText": s.sign_text} if s else None})
    shop = (await shops_of(db, v.tenant_id, [v])).get(v.id)
    spot = shop.spot if shop else None
    every = (settings.get("everyMonths") or {}).get(v.risk)
    out.update({"propertyUpin": upin, "hasPoint": spot is not None and not spot.approximate,
                "atPlaceMetres": int(settings.get("atPlaceMetres") or 75), "proof": proof_dict(await proof_of(db, v.id)),
                "shop": {"lat": spot.lat, "lng": spot.lng, "approximate": spot.approximate,
                         "directions": await directions_url(db, v.tenant_id, spot.lat, spot.lng)} if spot else None,
                "every": f"every {every} months" if every else "on a sample in the monthly drive",
                "questions": await questions_for(db, v) if v.status == "DUE" else [],
                "answers": loads(v.answers_json, []), "note": v.note, "photos": loads(v.photos_json, []), "distanceM": v.distance_m,
                "doneAt": v.done_at.replace(tzinfo=datetime.timezone.utc) if v.done_at else None,
                "drive": (await db.get(TrlDrive, v.drive_id)).drive_no if v.drive_id else None})
    return out


@router.get("/inspections/{visit_id}")
async def get_inspection(visit_id: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("inspections.view")
    return await visit_detail(db, await _visit(db, ctx.tenant_id, visit_id))


@router.post("/inspections/uploads", status_code=201)
async def upload_photo(file: UploadFile = File(...), ctx: TrlContext = Depends(trl_context)):
    """A photo taken at the place, kept with the report it is sent with."""
    ctx.require("inspections.report")
    return await store_upload(ctx.tenant_id, file)


@router.get("/inspections/{visit_id}/photos/{ref}")
async def inspection_photo(visit_id: str, ref: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("inspections.view")
    v = await _visit(db, ctx.tenant_id, visit_id)
    if not REF_PATTERN.match(ref or "") or ref not in {p.get("ref") for p in loads(v.photos_json, [])}:
        raise not_found("This report has no such photo.")
    path = STORAGE_DIR / ctx.tenant_id / ref
    if not path.is_file():
        raise not_found("The photo's file is missing.")
    return FileResponse(path, media_type={v_: k for k, v_ in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])


# ------------------------------------------------------------------------------------------------
# The report from the place, and moving a visit
# ------------------------------------------------------------------------------------------------

@router.post("/inspections/{visit_id}/report")
async def report_inspection(visit_id: str, payload: InspectionReportIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    The inspector's report. For a licensed trade: an answer to every question; each "no" is a finding and needs a note. The next
    routine visit is set by the trade's risk. For a place that may be unlicensed: what was found. A trade found running is told
    to apply within the days set, with the one-time penalty; a place with no trade is closed.
    """
    ctx.require("inspections.report")
    v = await _visit(db, ctx.tenant_id, visit_id, lock=True)
    if v.status != "DUE":
        raise conflict("This visit is already reported." if v.status == "DONE" else "This visit was called off.")
    if v.inspector != ctx.username and not ctx.can("inspections.assign"):
        raise conflict(f"This visit is {await person_name(db, v.inspector)}'s. Ask the licensing officer to move it to you first.")
    now = today()
    for p in payload.photos:
        if not upload_exists(ctx.tenant_id, p.ref):
            raise bad_request("A photo did not arrive. Add it again.")
    note = (payload.note or "").strip() or None
    message = ""
    if v.kind == "DRIVE_LAPSED":
        if payload.result not in LAPSED_RESULT_TEXT:
            raise bad_request("Say whether the trade is still running there.")
        if payload.result == "NOT_FOUND" and not note:
            raise bad_request("Say what you saw at the place.")
        v.result, v.findings = payload.result, 1 if payload.result == "TRADING" else 0
        message = ("Recorded as still trading without renewing. Send the renewal notice from Renewals." if v.findings
                   else "Recorded as no longer trading. The licensing officer reads your note on the licence record.")
    elif v.establishment_id:
        questions = await questions_for(db, v)
        given = {a.question: a.ok for a in payload.answers}
        missing = [q for q in questions if q not in given]
        if missing:
            raise bad_request(f"Answer every question first: {missing[0]}.")
        answers = [{"question": q, "ok": given[q]} for q in questions]
        findings = sum(1 for a in answers if not a["ok"])
        if findings and not note:
            raise bad_request("Say what was wrong: it goes to the licensing officer with the report.")
        v.answers_json, v.findings, v.result = dumps(answers), findings, "FINDINGS" if findings else "CLEAR"
        est = await db.get(TrlEstablishment, v.establishment_id)
        nxt = None
        v.status = "DONE"  # before the next one is set, so this visit no longer counts as the one due
        await db.flush()
        if est.status in ACTIVE:
            nxt = await schedule_routine(db, est, v.risk, after=now, actor=ctx.username)
        message = (f"{findings} {'finding' if findings == 1 else 'findings'} sent to the licensing officer" if findings else "All checks passed")
        message += f". The next visit is due {_day(nxt.due_on)}." if nxt else "."
        if payload.road_width_ft and await _charged_by_road(db, est):
            message += " " + await siting.measured_at_trade(db, ctx, est, payload.road_width_ft)
    else:
        if payload.result is None:
            raise bad_request("Say what you found at the place.")
        s = await db.scalar(select(TrlSuspect).where(TrlSuspect.id == v.suspect_id).with_for_update())
        unl = await get_setting(db, ctx.tenant_id, "unlicensed")
        if payload.result == "TRADING":
            cat = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id, TrlTradeCategory.id == (payload.category_id or "")))
            if cat is None:
                raise bad_request("Choose the trade you found.")
            reply = now + datetime.timedelta(days=int(unl.get("replyDays") or 15))
            s.status, s.category_id, s.notice_on, s.reply_by = "NOTICE", cat.id, now, reply
            if (payload.sign_text or "").strip():
                s.sign_text = payload.sign_text.strip()
            steps = unl.get("penaltySteps") or []
            first = steps[0] if steps else {}
            s.outcome = (f"Found trading as {cat.name.lower()} on {_day(now)}; told to apply by {_day(reply)}."
                         + (f" Applying by then costs a one-time penalty of {first.get('percent')}% of the year's fee; later, more." if first else ""))
            message = f"Notice to apply by {_day(reply)} given. The place stays on the list until a licence is issued."
        else:
            if not note:
                raise bad_request("Say what you saw, so the case can be closed.")
            s.status, s.closed_on = "CLOSED", now
            s.outcome = ("No trade at the place: " if payload.result == "NOT_A_TRADE" else "Nothing found at the place: ") + note
            message = "The case is closed."
        v.result, v.findings = payload.result, 1 if payload.result == "TRADING" else 0
    v.note = note
    v.photos_json = dumps([{"name": p.name, "ref": p.ref, "takenAt": p.taken_at.isoformat() if p.taken_at else None,
                            "lat": p.latitude, "lng": p.longitude} for p in payload.photos])
    # where the report was sent from, against where the shop stands; an away report needs a reason
    check, placed = await prove(db, ctx, v, payload.latitude, payload.longitude, payload.accuracy_m, payload.away_reason, payload.move_shop)
    if check.status == "AWAY":
        message += " Sent from away, with your reason for the licensing officer."
    elif placed:
        message += " The shop's position on the map is set from this visit."
    v.status, v.done_on, v.done_at = "DONE", now, utcnow()
    audit(db, ctx, "INSPECT", "inspection", v.id, None, {"result": v.result, "findings": v.findings})
    await db.commit()
    return {"inspection": await visit_detail(db, v), "message": message}


@router.post("/inspections/{visit_id}/assign")
async def assign_inspection(visit_id: str, payload: InspectionAssignIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Moves a visit to another day or another inspector, such as when someone is on leave."""
    ctx.require("inspections.assign")
    v = await _visit(db, ctx.tenant_id, visit_id, lock=True)
    if v.status != "DUE":
        raise conflict("Only a visit still to be made can be moved.")
    team = {u: n for u, n in await inspectors(db, ctx.tenant_id)}
    if payload.inspector not in team:
        raise bad_request("Choose one of the city's licensing inspectors.")
    if payload.due_on < today():
        raise bad_request("Choose today or a later day.")
    if payload.due_on > add_months(today(), 12):
        raise bad_request("Choose a day within the next twelve months.")
    old = {"inspector": v.inspector, "dueOn": str(v.due_on)}
    v.inspector, v.due_on = payload.inspector, payload.due_on
    audit(db, ctx, "ASSIGN", "inspection", v.id, old, {"inspector": v.inspector, "dueOn": str(v.due_on)})
    await db.commit()
    return {"inspection": await visit_detail(db, v), "message": f"Moved to {team[v.inspector]} on {_day(v.due_on)}."}


async def record_inspections(db: AsyncSession, est: TrlEstablishment) -> Dict:
    """For a trade's record: the last visit, the next one, and every visit as a line of history."""
    rows = (await db.execute(select(TrlInspection).where(TrlInspection.establishment_id == est.id, TrlInspection.status != "CANCELLED")
                             .order_by(TrlInspection.due_on.desc()))).scalars().all()
    nxt = next((r for r in rows if r.status == "DUE"), None)
    events = []
    for r in rows:
        if r.status != "DONE":
            continue
        who = await person_name(db, r.inspector)
        what = KIND_TEXT.get(r.kind, "Inspection").split(":")[0]
        proof = await proof_of(db, r.id)
        if r.kind == "DRIVE_LAPSED":
            text = f"{what} by {who}: {result_text(r).lower()}" + (f" ({r.note})" if r.note else "")
        else:
            text = (f"{what} by {who}: " + ("all clear" if r.result == "CLEAR" else f"{r.findings} {'finding' if r.findings == 1 else 'findings'}")
                    + (f" ({r.note})" if r.note and r.findings else ""))
        if proof is not None and proof.status == "AWAY":
            how_far = f"{proof.distance_m:,} m from the shop" if proof.distance_m is not None else "outside the ward"
            text += f". Reported from {how_far}: {proof.away_reason}"
        events.append({"type": "INSPECTION", "on": r.done_on, "tone": "pending" if r.findings else "neutral", "open": False, "ref": r.id, "text": text})
    return {"next": {"id": nxt.id, "dueOn": nxt.due_on, "inspector": await person_name(db, nxt.inspector), "risk": nxt.risk} if nxt else None,
            "events": events}
