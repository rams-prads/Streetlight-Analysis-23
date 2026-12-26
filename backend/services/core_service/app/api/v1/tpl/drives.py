"""
Removal drives (SRS TPL-FR-014, 017): a day, a team, the police told, and the cases whose notices have run out. What is taken away is listed on the spot,
goes back to its owner on payment, and may be disposed of only when the time the city keeps it is over.
"""
import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.tpl_calc import HALF_PAISA, ZERO, inr, money
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplDrive, TplGoods
from app.db.tpl_models import TplCase
from app.schemas.tpl import DriveIn, DriveReportIn, GoodsDoneIn, ReasonIn

from .cases import FIELD, OFFICE, due_of, keep
from .common import TplContext, audit, day_te, day_text, get_setting, new_doc_no, note, owed_by, tpl_context, ward_number, wards_of
from .enforce import removed
from .handoff import after_save
from .uploads import need_file
from .visits import waiting_visit

router = APIRouter()
D, G = TplDrive, TplGoods


def drive_dict(d: TplDrive, wards: Dict[str, Any]) -> Dict[str, Any]:
    cases = loads(d.cases_json, [])
    return {"driveNo": d.drive_no, "title": d.title, "wardNumber": ward_number(wards, d.ward_id), "plannedOn": d.planned_on, "police": d.police_note, "team": d.team, "state": d.state, "cases": len(cases), "cleared": sum(1 for c in cases if c.get("result") in ("REMOVED", "OWNER")),
            "note": d.note, "photos": loads(d.photos_json, []), "cost": d.cost, "late": d.state == "PLANNED" and d.planned_on < today()}


def goods_dict(g: TplGoods, case: Optional[TplCase] = None, due: Any = ZERO) -> Dict[str, Any]:
    out = {"goodsNo": g.goods_no, "caseNo": g.case_no, "item": g.item, "quantity": g.quantity, "photo": g.photo_ref, "keptAt": g.kept_at, "takenOn": g.taken_on, "keepUntil": g.keep_until, "state": g.state, "doneOn": g.done_on, "note": g.note,
           "over": g.state == "KEPT" and g.keep_until < today()}
    if case is not None:
        out.update(person=case.person, mobile=case.mobile, address=case.address, due=max(due, ZERO))
    return out


async def _drive(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplDrive:
    stmt = select(D).where(D.tenant_id == ctx.tenant_id, D.drive_no == no.strip().upper())
    d = await db.scalar(stmt.with_for_update() if lock else stmt)
    if d is None:
        raise not_found("This drive was not found.")
    if d.ward_id:
        ctx.ensure_scope(d.ward_id)
    return d


@router.get("/drives")
async def list_drives(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    base = select(D).where(D.tenant_id == ctx.tenant_id, or_(D.ward_id.is_(None), ctx.in_scope(D.ward_id)))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(D.drive_no.ilike(like), D.title.ilike(like), D.cases_json.ilike(like)))
    counts = {"all": 0, "PLANNED": 0, "DONE": 0, "CALLED_OFF": 0}
    for s, n in (await db.execute(base.with_only_columns(D.state, func.count()).group_by(D.state))).all():
        counts[s] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(D.state == state.upper()) if state else base).order_by(D.state != "PLANNED", D.planned_on.desc(), D.drive_no.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    ready = await db.scalar(select(func.count()).select_from(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.state == "READY", TplCase.waits_for == OFFICE, ctx.in_scope(TplCase.ward_id))) or 0
    return {**page([drive_dict(d, wards) for d, in rows], total, skip, limit), "counts": counts, "ready": ready}


@router.post("/drives", status_code=201)
async def plan_drive(p: DriveIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Puts cases on one day's list. A case is on one list at a time."""
    ctx.require("visits.plan")
    if p.planned_on < today():
        raise bad_request("Choose today or a later day.")
    numbers = list(dict.fromkeys(n.strip().upper() for n in p.cases))
    cases = (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no.in_(numbers)).order_by(TplCase.case_no).with_for_update())).scalars().all()
    if len(cases) != len(numbers):
        raise not_found("One of the cases was not found.")
    for c in cases:
        if c.state != "READY":
            raise bad_request(f"{c.case_no} is not on the removal list.")
        if details_drive(c) or await waiting_visit(db, ctx.tenant_id, c.case_no):
            raise conflict(f"{c.case_no} is already planned for another day.")
    wards = {c.ward_id for c in cases}
    d = TplDrive(tenant_id=ctx.tenant_id, drive_no=await new_doc_no(db, ctx.tenant_id, "TDV", "drive"), title=p.title, ward_id=wards.pop() if len(wards) == 1 else None, planned_on=p.planned_on, police_note=p.police, team=p.team,
                 cases_json=dumps([{"caseNo": c.case_no} for c in cases]), created_by=ctx.username)
    db.add(d)
    for c in cases:
        keep(c, driveNo=d.drive_no)
        c.waits_for, c.due_on = FIELD, p.planned_on
        note(db, ctx, "CASE", c.case_no, f"On the removal drive of {day_text(p.planned_on)} ({d.drive_no})", te=f"{day_te(p.planned_on)}న తొలగింపు కార్యక్రమంలో ఉంది ({d.drive_no})")
    audit(db, ctx, "DRIVE_PLANNED", "drive", d.drive_no, None, {"on": p.planned_on, "cases": numbers})
    await db.commit()
    return {"driveNo": d.drive_no, "message": f"Drive {d.drive_no} planned for {day_text(p.planned_on)} with {len(cases)} {'case' if len(cases) == 1 else 'cases'}."}


def details_drive(c: TplCase) -> Optional[str]:
    return loads(c.details_json, {}).get("driveNo")


@router.get("/drives/{drive_no}")
async def one_drive(drive_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    from .cases import case_dict
    d = await _drive(db, ctx, drive_no)
    wards, listed = await wards_of(db, ctx.tenant_id), loads(d.cases_json, [])
    cases = {c.case_no: c for c in (await db.execute(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no.in_([x["caseNo"] for x in listed])))).scalars().all()}
    due = await owed_by(db, ctx.tenant_id, "CASE", list(cases))
    goods = (await db.execute(select(G).where(G.tenant_id == ctx.tenant_id, G.case_no.in_(list(cases))).order_by(G.goods_no))).scalars().all()
    usual = {"ENCROACH": (await get_setting(db, ctx.tenant_id, "encroach"))["removalCost"], "ADVERT_OUT": (await get_setting(db, ctx.tenant_id, "adverts"))["removalCost"]}
    rows = [{**case_dict(cases[x["caseNo"]], wards, due.get(x["caseNo"], ZERO)), "result": x.get("result"), "cost": x.get("cost"), "said": x.get("note"), "usualCost": usual.get(cases[x["caseNo"]].kind, 0),
             "goods": [goods_dict(g) for g in goods if g.case_no == x["caseNo"]]} for x in listed if x["caseNo"] in cases]
    waiting = d.state == "PLANNED"
    return {**drive_dict(d, wards), "list": rows, "can": {"report": waiting and ctx.can("visits.do") and d.planned_on <= today(), "callOff": waiting and ctx.can("visits.plan")}}


@router.post("/drives/{drive_no}/report")
async def report_drive(drive_no: str, p: DriveReportIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """What happened at each case. The cost and what was taken are written down there and then."""
    ctx.require("visits.do")
    d = await _drive(db, ctx, drive_no, lock=True)
    if d.state != "PLANNED":
        raise bad_request("This drive is already reported.")
    if d.planned_on > today():
        raise bad_request(f"This drive is on {day_text(d.planned_on)}.")
    for ref in [*p.photos, *(g.photo_ref for r in p.results for g in r.goods if g.photo_ref)]:
        need_file(ctx.tenant_id, ref)
    listed, said = [x["caseNo"] for x in loads(d.cases_json, [])], {r.case_no.strip().upper(): r for r in p.results}
    if set(said) != set(listed):
        raise bad_request("Say what happened at every case on the list.")
    if any(r.goods for r in p.results) and not p.kept_at:
        raise bad_request("Say where the goods are kept.")
    days, rows, spent = int((await get_setting(db, ctx.tenant_id, "encroach"))["keepDays"]), [], ZERO
    for no in listed:
        r = said[no]
        case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == no).with_for_update())
        keep(case, driveNo=None)
        cost = money(r.cost or 0) if r.result == "REMOVED" else ZERO
        if case.state == "READY":  # a court may have stopped it, or the owner cleared it, since the list was made
            for g in r.goods if r.result == "REMOVED" else []:
                db.add(TplGoods(tenant_id=ctx.tenant_id, goods_no=await new_doc_no(db, ctx.tenant_id, "TGD", "goods"), case_no=no, item=g.item, quantity=g.quantity, photo_ref=g.photo_ref, kept_at=p.kept_at or "Municipal store", taken_on=today(),
                                keep_until=today() + datetime.timedelta(days=days)))
            if r.note:
                note(db, ctx, "CASE", no, r.note)
            await removed(db, ctx, case, r.result, cost, goods=len(r.goods))
            spent += cost
        rows.append({"caseNo": no, "result": r.result, "cost": cost, "note": r.note})
    d.state, d.note, d.photos_json, d.cases_json, d.cost = "DONE", p.note, dumps(p.photos), dumps(rows), spent
    audit(db, ctx, "DRIVE_REPORTED", "drive", d.drive_no, None, {"results": rows, "cost": spent})
    await db.commit()
    await after_save(db, ctx)
    done = sum(1 for r in rows if r["result"] != "NOT_DONE")
    return {"message": f"Reported: {done} of {len(rows)} cleared" + (f", at a cost of {inr(spent)}." if spent else ".")}


@router.post("/drives/{drive_no}/call-off")
async def call_off_drive(drive_no: str, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("visits.plan")
    d = await _drive(db, ctx, drive_no, lock=True)
    if d.state != "PLANNED":
        raise bad_request("Only a drive still to come can be called off.")
    for x in loads(d.cases_json, []):
        case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == x["caseNo"]).with_for_update())
        keep(case, driveNo=None)
        if case.state == "READY":
            case.waits_for = OFFICE
        note(db, ctx, "CASE", case.case_no, f"Drive {d.drive_no} called off: {p.reason}", public=False)
    d.state, d.note = "CALLED_OFF", p.reason
    audit(db, ctx, "DRIVE_CALLED_OFF", "drive", d.drive_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": "Drive called off. Its cases are back on the removal list."}


# ------------------------------------------------------------------------------------------------
# What was taken away
# ------------------------------------------------------------------------------------------------

@router.get("/goods")
async def list_goods(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cases.view")
    base = select(G, TplCase).join(TplCase, (TplCase.case_no == G.case_no) & (TplCase.tenant_id == G.tenant_id)).where(G.tenant_id == ctx.tenant_id, ctx.in_scope(TplCase.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(G.goods_no.ilike(like), G.case_no.ilike(like), G.item.ilike(like), G.kept_at.ilike(like), TplCase.person.ilike(like)))
    counts = {"all": 0, "KEPT": 0, "RETURNED": 0, "DISPOSED": 0}
    for s, n in (await db.execute(base.with_only_columns(G.state, func.count()).group_by(G.state))).all():
        counts[s] += n
        counts["all"] += n
    rows, total = await paginate(db, (base.where(G.state == state.upper()) if state else base).order_by(G.state != "KEPT", G.keep_until, G.goods_no), skip, limit)
    due = await owed_by(db, ctx.tenant_id, "CASE", [c.case_no for _, c in rows])
    return {**page([goods_dict(g, c, due.get(c.case_no, ZERO)) for g, c in rows], total, skip, limit), "counts": counts}


@router.post("/goods/{goods_no}/done")
async def goods_done(goods_no: str, p: GoodsDoneIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Given back once the case is paid, or disposed of once its time is over."""
    ctx.require("cases.work", "visits.do")
    g = await db.scalar(select(G).where(G.tenant_id == ctx.tenant_id, G.goods_no == goods_no.strip().upper()).with_for_update())
    if g is None:
        raise not_found("This was not found.")
    if g.state != "KEPT":
        raise bad_request(f"This was already {'given back' if g.state == 'RETURNED' else 'disposed of'} on {day_text(g.done_on)}.")
    case = await db.scalar(select(TplCase).where(TplCase.tenant_id == ctx.tenant_id, TplCase.case_no == g.case_no))
    ctx.ensure_scope(case.ward_id)
    if p.how == "RETURNED":
        due = await due_of(db, case)
        if due > HALF_PAISA:
            raise bad_request(f"{inr(due)} is still to be paid on {case.case_no}. The goods go back after that.")
    else:
        ctx.require("cases.work")
        if today() <= g.keep_until:
            raise bad_request(f"The owner may still collect it until {day_text(g.keep_until)}.")
    g.state, g.done_on, g.note = p.how, today(), p.note
    word = "given back" if p.how == "RETURNED" else "disposed of"
    note(db, ctx, "CASE", g.case_no, f"{g.quantity} x {g.item} {word}: {p.note}", te=f"{g.item}: {'తిరిగి ఇచ్చారు' if p.how == 'RETURNED' else 'విక్రయించారు లేదా పారవేశారు'}")
    audit(db, ctx, "GOODS_DONE", "goods", g.goods_no, None, {"how": p.how, "note": p.note})
    await db.commit()
    return {"message": f"Recorded: {word}."}
