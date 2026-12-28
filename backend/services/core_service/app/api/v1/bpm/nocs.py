"""NOCs from other departments (SRS BPM-FR-006): all asked on the day the fee is paid, each with its own deadline, reminded when late, taken as given where
the law says silence is a yes. The Fire NOC is asked inside this system and its answer comes back by itself (I-02)."""
import datetime
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, page, paginate, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmCompletion, BpmNocRequest
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .more import loads, more_of
from .site import rain_recharge_m3, rain_short
from .rules import Ctx, add_event, bpm_ctx, get_app, need_staff, request_view, settings_of, tell_all

router = APIRouter()
LIVE = ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION")


def rule_of(s: Dict[str, Any], code: str) -> Dict[str, Any]:
    rules = s["nocRules"]
    return {**rules["default"], **(rules.get(code) or {})}


async def _ask(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], code: str, name: str, *, phase: str = "PERMIT", completion: Optional[BpmCompletion] = None,
               built_up: Optional[float] = None, height: Optional[float] = None, authority: Optional[str] = None) -> BpmNocRequest:
    """`authority`: whose NOC it is by the city's map, where the city has not named the department itself."""
    rule, now = rule_of(s, code), utcnow()
    r = BpmNocRequest(tenant_id=a.tenant_id, app_no=a.app_no, code=code, name=name, authority=(authority if authority and code not in s["nocRules"] else rule["authority"])[:150], phase=phase, completion_id=completion.id if completion else None, asked_at=now,
                      due_at=now + datetime.timedelta(days=int(rule["days"])), state="ASKED")
    db.add(r)
    if rule.get("module") == "FNC":  # the fire cell works in this system: its application is opened, not asked for on paper
        from app.api.v1.fnc.link import open_for_permit
        r.link_no = await open_for_permit(db, a, "FINAL" if phase == "OCCUPANCY" else "PROVISIONAL", part=completion.part_name if completion else None, built_up=completion.declared_sqm if completion else built_up,
                                          height=completion.height_m if completion else height)
    await db.flush()
    return r


async def ask_departments(db: AsyncSession, a: BpmApplication, s: Dict[str, Any]) -> List[BpmNocRequest]:
    """Asks every department that has not been asked yet, all at once."""
    x = (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no]
    asked = [await _ask(db, a, s, n["code"], n["en"], authority=n.get("authority")) for n in loads(a.nocs_json, []) if not n.get("ref") and x.request(n["code"]) is None]
    if asked:
        add_event(a, "Single window", "NOCS_ASKED", f"Asked together for {len(asked)} NOC{'s' if len(asked) > 1 else ''}: " + ", ".join(f"{r.name} by {r.due_at:%d %b}" for r in asked))
    return asked


async def ask_revised(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], nocs: List[Dict[str, Any]], wants: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Departments whose NOC has to cover a revised plan. Returns the list with the question each was asked."""
    out = [{**n, "id": (await _ask(db, a, s, n["code"], n["en"], phase="REVISED", authority=n.get("authority"), built_up=wants["builtUpSqm"], height=wants["heightM"])).id} for n in nocs]
    add_event(a, "Single window", "NOCS_ASKED", "Asked again for the revised plan: " + ", ".join(n["en"] for n in out))
    return out


async def ask_final_fire(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], c: BpmCompletion) -> BpmNocRequest:
    r = await _ask(db, a, s, "FIRE", "Final Fire NOC", phase="OCCUPANCY", completion=c)
    add_event(a, "Single window", "NOCS_ASKED", f"Final Fire NOC asked for: {r.link_no}, by {r.due_at:%d %b}")
    return r


def _settle(a: BpmApplication, r: BpmNocRequest, state: str, ref: Optional[str], remark: Optional[str]) -> None:
    now = utcnow()
    r.state, r.ref, r.remark, r.answered_at = state, ref, remark, now
    if r.phase == "PERMIT" and state in ("RECEIVED", "DEEMED"):
        nocs = loads(a.nocs_json, [])
        for n in nocs:
            if n["code"] == r.code:
                n["ref"], n["at"] = ref, now.isoformat() + "Z"
        a.nocs_json = json.dumps(nocs)


async def fire_answer(db: AsyncSession, tenant_id: str, app_no: str, fire_no: str, ok: bool, ref: Optional[str], why: Optional[str]) -> None:
    """The fire cell decided: the application here gets the answer in the same transaction."""
    r = await db.scalar(select(BpmNocRequest).where(BpmNocRequest.tenant_id == tenant_id, BpmNocRequest.link_no == fire_no, BpmNocRequest.state == "ASKED").with_for_update())
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.app_no == app_no).with_for_update())
    if r is None or a is None:
        return
    _settle(a, r, "RECEIVED" if ok else "REFUSED", ref, why)
    add_event(a, "Fire NOC", "NOC_RECEIVED" if ok else "NOC_REFUSED", f"{r.name} received ({ref})" if ok else f"{r.name} refused: {why}")


async def noc_clock(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    """Run by the background job: silence that counts as a yes, and reminders to departments that are late."""
    s, now, out = await settings_of(db, tenant_id), utcnow(), {"deemed": 0, "reminded": 0}
    every = datetime.timedelta(days=int(s["nocRules"].get("remindEveryDays", 7)))
    R = BpmNocRequest
    rows = (await db.execute(select(R, BpmApplication).join(BpmApplication, BpmApplication.app_no == R.app_no).where(R.tenant_id == tenant_id, BpmApplication.tenant_id == tenant_id, R.state == "ASKED",
                                                                                                                  R.due_at < now, BpmApplication.status.in_(LIVE)).with_for_update())).all()
    for r, a in rows:
        rule = rule_of(s, r.code)
        if rule.get("deemed"):
            _settle(a, r, "DEEMED", f"No reply in {rule['days']} days", "Taken as given: the department did not reply in its time")
            add_event(a, "Single window", "NOC_DEEMED", f"{r.name}: no reply in {rule['days']} days, so it is taken as given")
            out["deemed"] += 1
        elif r.reminded_at is None or now - r.reminded_at >= every:
            r.reminders, r.reminded_at = r.reminders + 1, now
            who = r.authority if r.reminders == 1 else f"the head of {r.authority}"
            add_event(a, "Single window", "NOC_REMINDED", f"{r.name} is {(now - r.due_at).days + 1} days late: reminder {r.reminders} to {who}")
            out["reminded"] += 1
    if rows:
        await db.commit()
    return out


class AnswerIn(CamelModel):
    answer: Literal["RECEIVED", "REFUSED", "ASK_AGAIN"]
    ref: Optional[str] = Field(None, max_length=80)
    remark: Optional[str] = Field(None, max_length=1000)


@router.post("/nocs/{request_id}")
async def answer(request_id: str, p: AnswerIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """An officer writes down what a department said, or asks it again after a refusal."""
    need_staff(ctx)
    r = await db.scalar(select(BpmNocRequest).where(BpmNocRequest.tenant_id == ctx.tenant_id, BpmNocRequest.id == request_id).with_for_update())
    if r is None:
        raise bad_request("This request was not found.")
    a, s = await get_app(db, ctx, r.app_no, lock=True), await settings_of(db, ctx.tenant_id)
    if a.status not in LIVE:
        raise conflict("This application is closed.")
    ref, remark = (p.ref or "").strip(), (p.remark or "").strip()
    if p.answer == "ASK_AGAIN":
        x = (await more_of(db, ctx.tenant_id, [a.app_no]))[a.app_no]
        latest = x.final_fire(r.completion_id) if r.completion_id else x.request(r.code)
        if r.state != "REFUSED" or latest.id != r.id:
            raise conflict("Only a refused NOC can be asked for again.")
        new = await _ask(db, a, s, r.code, r.name, phase=r.phase, authority=r.authority, completion=await db.get(BpmCompletion, r.completion_id) if r.completion_id else None)
        add_event(a, ctx.name, "NOCS_ASKED", f"{r.name} asked for again, by {new.due_at:%d %b}" + (f": {remark}" if remark else ""))
    else:
        if r.state != "ASKED":
            raise conflict("This department has already answered.")
        if p.answer == "RECEIVED" and not ref:
            raise bad_request("Give the reference number of the NOC.")
        if p.answer == "REFUSED" and not remark:
            raise bad_request("Write why the department refused.")
        back = ""
        if r.code == "GROUNDWATER" and p.answer == "RECEIVED":  # the department weighs what is drawn against what the roof puts back
            short = rain_short(a, s, (await more_of(db, ctx.tenant_id, [a.app_no]))[a.app_no])
            if short:
                raise conflict(f"{short}. The groundwater NOC is given on that design, so it comes first.")
            back = f". The rainwater design puts back about {rain_recharge_m3(s, a.ground_cover_sqm):g} cubic metres a year"
        _settle(a, r, p.answer, ref or None, remark or None)
        add_event(a, ctx.name, f"NOC_{p.answer}", f"{r.name} received ({ref}){back}" if p.answer == "RECEIVED" else f"{r.name} refused: {remark}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.get("/nocs")
async def all_requests(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """Every question to every department, the latest one first. `state=LATE` for those past their day."""
    need_staff(ctx)
    R, A, now = BpmNocRequest, BpmApplication, utcnow()
    base = select(R, A.project_name, A.ward_no).join(A, A.app_no == R.app_no).where(R.tenant_id == ctx.tenant_id, A.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(R.app_no.ilike(like), R.name.ilike(like), R.authority.ilike(like), R.link_no.ilike(like), R.ref.ilike(like), A.project_name.ilike(like)))
    waiting = base.where(R.state == "ASKED", A.status.in_(LIVE))
    counts = {"ASKED": (await paginate(db, waiting, 0, 1))[1], "LATE": (await paginate(db, waiting.where(R.due_at < now), 0, 1))[1]}
    stmt = waiting.where(R.due_at < now) if state == "LATE" else waiting if state == "ASKED" else base.where(R.state == state) if state else base
    rows, total = await paginate(db, stmt.order_by(R.due_at if state in ("LATE", "ASKED") else R.asked_at.desc(), R.id), skip, limit)
    return {**page([{**request_view(r, now), "appNo": r.app_no, "name": r.name, "code": r.code, "phase": r.phase, "projectName": name, "wardNo": ward} for r, name, ward in rows], total, skip, limit), "counts": counts}
