"""
Missing safety measures, from the day they are found to the day an officer has seen them put right (SRS FNC-FR-008). Visits, audits and applications all put them
here, so a building has one list whatever they came from. The owner sends proof; the measure closes only when someone from the fire cell has looked again.
"""
import datetime
import json
from collections import Counter
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import conflict, counted, day_text, not_found, page, paginate, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncFinding
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .more import finding_json
from .register import get_building, note, rate, tell_owner
from .rules import Ctx, add_event, fnc_ctx, get_app, items_of, loads, need_staff, settings_of

router = APIRouter()


def undecided():
    """Findings of an application still being decided: they are looked at again with the application, not on a visit of their own."""
    return exists().where(and_(FncApplication.tenant_id == FncFinding.tenant_id, FncApplication.app_no == FncFinding.app_no, FncApplication.status == "INSPECTION"))


async def settle(db: AsyncSession, found: Dict[str, Dict[str, Any]], *, tenant_id: str, building_no: Optional[str], app_no: Optional[str], source: str, source_no: Optional[str], due: datetime.date, by: str, on: Optional[datetime.date] = None) -> Counter:
    """
    Puts what was found beside what was open: a measure in place closes, one still missing stays with the days it had (so a visit never gives more time), and a
    new one opens, found `on` that day. `found`: code -> {ok, en, note, photo}. Does not commit.
    """
    F, now, n = FncFinding, utcnow(), Counter()
    where = [F.building_no == building_no] if building_no else [F.app_no == app_no]
    rows: Dict[str, FncFinding] = {}
    for f in (await db.execute(select(F).where(F.tenant_id == tenant_id, F.state != "CLOSED", *where).with_for_update())).scalars().all():
        rows[f.code] = f
    for code, x in found.items():
        f = rows.get(code)
        if x["ok"]:
            if f is not None:
                f.state, f.closed_by, f.closed_at, f.closed_visit = "CLOSED", by, now, source_no
                n["closed"] += 1
        elif f is not None:
            f.state, f.note, f.photo = "OPEN", x.get("note") or f.note, x.get("photo") or f.photo
            f.app_no = app_no or f.app_no
            n["still"] += 1
        else:
            db.add(F(tenant_id=tenant_id, building_no=building_no, app_no=app_no, source=source, source_no=source_no, code=code, en=x["en"][:200], note=x.get("note"), photo=x.get("photo"), found_on=on or today(), due_on=due, state="OPEN"))
            n["new"] += 1
    await db.flush()
    return n


async def from_application(db: AsyncSession, s: Dict[str, Any], a: FncApplication, b: Optional[FncBuilding], by: str, source_no: Optional[str] = None, extra: Optional[Dict[str, Dict[str, Any]]] = None) -> Counter:
    """What an application's inspection found. `extra`: notes and photos by code, and the systems that failed their test."""
    checks, extra = loads(a.checklist_json, {}), dict(extra or {})
    found = {c["code"]: {"en": c["en"], "ok": bool(checks.get(c["code"])), **{k: v for k, v in extra.pop(c["code"], {}).items() if k in ("note", "photo")}} for c in items_of(s, a)}
    due = a.deficiency_due_at.date() if a.deficiency_due_at else today()
    return await settle(db, {**found, **{k: v for k, v in extra.items() if "en" in v}}, tenant_id=a.tenant_id, building_no=b.building_no if b else None, app_no=a.app_no, source="APPLICATION", source_no=source_no, due=due, by=by, on=a.inspected_at.date() if a.inspected_at else None)


async def tell_missing(db: AsyncSession, b: FncBuilding, n: int, due: datetime.date) -> None:
    """The owner hears what has to be put right, and by when."""
    await tell_owner(db, b, "MEASURES_MISSING", f"{b.name}: {counted(n, 'safety measure')} missing. Put this right by {day_text(due)} and send photos from your Fire NOC page.",
                     f"{b.name}: {n} అగ్నిమాపక భద్రతా ఏర్పాట్లు లేవు. {due:%d-%m-%Y} లోపు సరిచేసి, మీ ఫైర్ ఎన్ఓసి పేజీ నుండి ఫోటోలు పంపండి.")


# ------------------------------------------------------------------------------------------------
# Pages
# ------------------------------------------------------------------------------------------------

@router.get("/findings")
async def list_findings(search: Optional[str] = Query(None), view: Optional[str] = Query(None), source: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx),
                        db: AsyncSession = Depends(get_read_db)):
    """Every missing measure, the longest overdue first. `view`: LATE, OPEN, FIXED (the owner says so) or CLOSED; without one, all that is not closed."""
    need_staff(ctx)
    F, B, A, day = FncFinding, FncBuilding, FncApplication, today()
    base = select(F, B, A).outerjoin(B, and_(B.tenant_id == F.tenant_id, B.building_no == F.building_no)).outerjoin(A, and_(A.tenant_id == F.tenant_id, A.app_no == F.app_no)).where(F.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (F.en, F.building_no, F.app_no, B.name, B.address, A.building_name)]))
    if source:
        base = base.where(F.source == source)
    views = {"LATE": [F.state == "OPEN", F.due_on < day], "OPEN": [F.state == "OPEN"], "FIXED": [F.state == "FIXED"], "CLOSED": [F.state == "CLOSED"]}
    counts = {"ALL": (await paginate(db, base.where(F.state != "CLOSED"), 0, 1))[1], **{k: (await paginate(db, base.where(*v), 0, 1))[1] for k, v in views.items()}}
    rows, total = await paginate(db, base.where(*views.get(view or "", [F.state != "CLOSED"])).order_by(F.closed_at.desc() if view == "CLOSED" else F.due_on, F.id), skip, limit)
    return {**page([{**finding_json(f), "name": b.name if b else a.building_name if a else None, "address": b.address if b else a.address if a else None, "grade": b.grade if b else a.risk_grade if a else None} for f, b, a in rows], total, skip, limit),
            "counts": counts}


class FixedIn(CamelModel):
    note: str = Field(min_length=3, max_length=1000)
    papers: List[str] = Field(min_length=1, max_length=8)


@router.post("/findings/{fid}/fixed")
async def say_fixed(fid: str, p: FixedIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The owner sends proof that a measure is in place now."""
    f = await db.scalar(select(FncFinding).where(FncFinding.tenant_id == ctx.tenant_id, FncFinding.id == fid).with_for_update())
    if f is None:
        raise not_found("No such measure.")
    b = await get_building(db, ctx, f.building_no) if f.building_no else None
    a = await get_app(db, ctx, f.app_no, lock=True) if f.app_no and b is None else await db.scalar(select(FncApplication).where(FncApplication.tenant_id == ctx.tenant_id, FncApplication.app_no == f.app_no)) if f.app_no else None
    if f.state == "CLOSED":
        raise conflict("The fire cell has closed this one already.")
    f.fixed_json = json.dumps(await need_files(db, ctx.tenant_id, [f.building_no, f.app_no], p.papers))
    f.state, f.fixed_note, f.fixed_by, f.fixed_at = "FIXED", p.note.strip(), ctx.name, utcnow()
    note(db, ctx.tenant_id, f.building_no, "MEASURE", f"The owner says this is in place: {f.en}", ctx.name)
    s = await settings_of(db, ctx.tenant_id)
    await db.flush()
    with_app = a is not None and a.status == "INSPECTION"
    F = FncFinding
    left = select(F.id).where(F.tenant_id == ctx.tenant_id, F.state == "OPEN", *([F.app_no == f.app_no] if with_app else [F.building_no == f.building_no, ~undecided()]))
    if await db.scalar(left.limit(1)) is None:
        if with_app:
            add_event(a, ctx.name, "MEASURES_FIXED", "The owner says every missing measure is in place now; the fire cell looks again")
        else:
            from .visits import plan_visit
            await plan_visit(db, b, "RECHECK", today() + datetime.timedelta(days=int(s["visits"]["recheckDays"])), "The owner says every missing measure is in place")
            await rate(db, s, b, ctx.name)
    await db.commit()
    return finding_json(f)
