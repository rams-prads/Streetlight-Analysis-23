"""
Objections to a draft plan, a change of land use or a road to be widened (SRS TPL-FR-001, 004, 005, 021): anybody may object while the time runs, the
planner answers each, and nothing is approved while one is unanswered.
"""
import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found, page, paginate, today, utcnow
from app.db.session import get_read_db, get_write_db
from app.db.tpl_models import TplObjection
from app.schemas.tpl import AnswerIn, ObjectionIn

from .common import TplContext, audit, day_text, mask_mobile, new_doc_no, note, tell, tpl_context

router = APIRouter()


async def add_objection(db: AsyncSession, ctx: TplContext, ref_type: str, ref_no: str, until: Optional[datetime.date], p: ObjectionIn, title: str) -> TplObjection:
    if until is None or today() > until:
        raise bad_request("The time for objections is over." if until else "This is not open for objections.")
    if p.file_ref:
        from .uploads import need_file
        need_file(ctx.tenant_id, p.file_ref)
    if ctx.is_citizen and await db.scalar(select(func.count()).select_from(TplObjection).where(TplObjection.tenant_id == ctx.tenant_id, TplObjection.ref_no == ref_no, TplObjection.username == ctx.username)) >= 5:
        raise bad_request("You have already sent five objections to this.")
    row = TplObjection(tenant_id=ctx.tenant_id, objection_no=await new_doc_no(db, ctx.tenant_id, "TOB", "objection"), ref_type=ref_type, ref_no=ref_no, person=p.person, mobile=p.mobile,
                       username=ctx.username if ctx.is_citizen else None, text=p.text, latitude=p.latitude, longitude=p.longitude, file_ref=p.file_ref)
    db.add(row)
    note(db, ctx, ref_type, ref_no, f"Objection {row.objection_no} received", public=False)
    await tell(db, ctx.tenant_id, p.mobile, "OBJECTION_IN", f"Your objection {row.objection_no} to {title} was received. You will be told the answer.",
               f"{title}పై మీ అభ్యంతరం {row.objection_no} అందింది. సమాధానం మీకు తెలియజేస్తాము.", ref=(ref_type, ref_no))
    return row


async def open_objections(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> int:
    await db.flush()
    return await db.scalar(select(func.count()).select_from(TplObjection).where(TplObjection.tenant_id == tenant_id, TplObjection.ref_type == ref_type, TplObjection.ref_no == ref_no, TplObjection.state == "OPEN")) or 0


async def objection_counts(db: AsyncSession, tenant_id: str, ref_type: str, numbers: List[str]) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {n: {"all": 0, "open": 0} for n in numbers}
    if numbers:
        for no, state, n in (await db.execute(select(TplObjection.ref_no, TplObjection.state, func.count()).where(TplObjection.tenant_id == tenant_id, TplObjection.ref_type == ref_type, TplObjection.ref_no.in_(numbers))
                                              .group_by(TplObjection.ref_no, TplObjection.state))).all():
            out[no]["all"] += n
            out[no]["open"] += n if state == "OPEN" else 0
    return out


def objection_dict(o: TplObjection, full: bool = True) -> Dict[str, Any]:
    return {"objectionNo": o.objection_no, "refType": o.ref_type, "refNo": o.ref_no, "person": o.person, "mobile": o.mobile if full else mask_mobile(o.mobile), "text": o.text, "latitude": o.latitude, "longitude": o.longitude,
            "fileRef": o.file_ref, "state": o.state, "answer": o.answer, "answeredBy": o.answered_by if full else None, "answeredAt": o.answered_at, "createdAt": o.created_at}


@router.get("/objections")
async def list_objections(search: Optional[str] = Query(None), state: Optional[str] = Query(None), ref_no: Optional[str] = Query(None, alias="refNo"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Objections to answer; a citizen sees the ones they sent."""
    ctx.require("plans.view", "portal.use")
    O = TplObjection
    stmt = select(O).where(O.tenant_id == ctx.tenant_id)
    if ctx.is_citizen:
        stmt = stmt.where(O.username == ctx.username)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(O.objection_no.ilike(like), O.ref_no.ilike(like), O.person.ilike(like), O.text.ilike(like)))
    if state:
        stmt = stmt.where(O.state == state)
    if ref_no:
        stmt = stmt.where(O.ref_no == ref_no)
    rows, total = await paginate(db, stmt.order_by((O.state != "OPEN"), O.created_at.desc()), skip, limit)
    return page([objection_dict(o) for o, in rows], total, skip, limit)


@router.post("/objections/{objection_no}/answer")
async def answer(objection_no: str, p: AnswerIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("plans.manage")
    o = await db.scalar(select(TplObjection).where(TplObjection.tenant_id == ctx.tenant_id, TplObjection.objection_no == objection_no).with_for_update())
    if o is None:
        raise not_found("This objection was not found.")
    if o.state != "OPEN":
        raise bad_request("This is already answered.")
    o.state, o.answer, o.answered_by, o.answered_at = "ACCEPTED" if p.accept else "REJECTED", p.answer, ctx.username, utcnow()
    note(db, ctx, o.ref_type, o.ref_no, f"Objection {o.objection_no} {'accepted' if p.accept else 'answered, not accepted'}: {p.answer}", public=False)
    audit(db, ctx, "OBJECTION_ANSWERED", "objection", o.objection_no, None, {"accepted": p.accept, "answer": p.answer})
    await tell(db, ctx.tenant_id, o.mobile, "OBJECTION_OUT", f"Your objection {o.objection_no} was {'accepted' if p.accept else 'considered but not accepted'} on {day_text(today())}: {p.answer}",
               f"మీ అభ్యంతరం {o.objection_no} {'అంగీకరించబడింది' if p.accept else 'పరిశీలించబడింది, అంగీకరించలేదు'}: {p.answer}", ref=(o.ref_type, o.ref_no))
    await db.commit()
    return {"message": "Answer sent."}
