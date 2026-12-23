"""Kinds of user and what each is charged (SRS UCH-FR-003, 004): rates are data, set by council resolution, proposed by one person and approved by another."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.uch_calc import MEASURES, check_slabs, month_charge, money
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchCategory, UchRate, UchUser
from app.schemas.uch import CategoryIn, DecideIn, RateIn
from .common import UchContext, audit, uch_context

router = APIRouter()
BASIS_TEXT = {"FLAT": "One amount", "SLAB": "By size step", "AREA": "Per 100 sq ft", "BED": "Per bed", "ROOM": "Per room", "KG": "Per kg a day"}


def rate_values(r: UchRate) -> Dict[str, Any]:
    return {"basis": r.basis, "amount": r.amount, "slab_by": r.slab_by, "slabs": loads(r.slabs_json, []), "minimum": r.minimum}


def rate_dict(r: UchRate, names: Dict[str, UchCategory]) -> Dict:
    cat = names.get(r.category_code)
    return {"id": r.id, "categoryCode": r.category_code, "categoryName": cat.name_en if cat else r.category_code, "basis": r.basis, "basisText": BASIS_TEXT[r.basis], "amount": r.amount, "slabBy": r.slab_by,
            "slabs": [{"upTo": s["upTo"], "amount": money(s["amount"])} for s in loads(r.slabs_json, [])], "minimum": r.minimum, "resolutionNo": r.resolution_no, "effectiveFrom": r.effective_from,
            "status": r.status, "proposedBy": r.proposed_by, "proposedAt": r.proposed_at, "decidedBy": r.decided_by, "decidedAt": r.decided_at, "decisionNote": r.decision_note}


async def categories(db: AsyncSession, tenant_id: str) -> Dict[str, UchCategory]:
    return {c.code: c for c in (await db.execute(select(UchCategory).where(UchCategory.tenant_id == tenant_id).order_by(UchCategory.sort_order, UchCategory.name_en))).scalars().all()}


async def approved_rates(db: AsyncSession, tenant_id: str) -> Dict[str, List[UchRate]]:
    """category -> its approved rates, the latest first."""
    out: Dict[str, List[UchRate]] = {}
    for r in (await db.execute(select(UchRate).where(UchRate.tenant_id == tenant_id, UchRate.status == "APPROVED").order_by(UchRate.effective_from.desc(), UchRate.decided_at.desc()))).scalars().all():
        out.setdefault(r.category_code, []).append(r)
    return out


def rate_on(rates: Dict[str, List[UchRate]], code: str, day: datetime.date) -> Optional[UchRate]:
    return next((r for r in rates.get(code, []) if r.effective_from <= day), None)


def sizes(u: UchUser) -> Dict[str, Any]:
    return {key: getattr(u, column) for key, column in MEASURES.items()}


@router.get("/categories")
async def list_categories(ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Every kind of user, its rate today and one that is coming, and how many are billed as it."""
    ctx.require("rates.view", "users.view")
    rates, day = await approved_rates(db, ctx.tenant_id), today()
    count = dict((await db.execute(select(UchUser.category_code, func.count()).where(UchUser.tenant_id == ctx.tenant_id, UchUser.status == "ACTIVE").group_by(UchUser.category_code))).all())
    names = await categories(db, ctx.tenant_id)
    out = []
    for c in names.values():
        now = rate_on(rates, c.code, day)
        later = next((r for r in reversed(rates.get(c.code, [])) if r.effective_from > day), None)
        out.append({"code": c.code, "nameEn": c.name_en, "nameTe": c.name_te, "grp": c.grp, "isActive": c.is_active, "users": count.get(c.code, 0),
                    "rate": rate_dict(now, names) if now else None, "nextRate": rate_dict(later, names) if later else None})
    return out


@router.put("/categories/{code}")
async def save_category(code: str, p: CategoryIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rates.propose")
    if code != p.code:
        raise bad_request("The code cannot be changed.")
    c = (await categories(db, ctx.tenant_id)).get(code)
    if c is None:
        c = UchCategory(tenant_id=ctx.tenant_id, code=code, name_en=p.name_en, name_te=p.name_te, grp=p.grp, sort_order=99)
        db.add(c)
    elif not p.is_active and await db.scalar(select(func.count()).select_from(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.category_code == code, UchUser.status == "ACTIVE")):
        raise bad_request("People are still billed as this. Move them first.")
    c.name_en, c.name_te, c.grp, c.is_active = p.name_en, p.name_te, p.grp, p.is_active
    audit(db, ctx, "CATEGORY_SAVED", "category", code, None, p.model_dump())
    await db.commit()
    return {"message": f"{p.name_en} saved."}


def _check(p: RateIn) -> None:
    if p.basis == "SLAB":
        wrong = check_slabs([{"upTo": s.up_to, "amount": s.amount} for s in p.slabs])
        if wrong:
            raise bad_request(wrong)
    if p.effective_from.day != 1:
        raise bad_request("A rate starts on the first day of a month.")


async def _effect(db: AsyncSession, ctx: UchContext, code: str, values: Dict[str, Any], from_day: datetime.date) -> Dict:
    """What a rate does to the people billed as this kind: a month before and after."""
    old = rate_on(await approved_rates(db, ctx.tenant_id), code, from_day)
    before = after = Decimal("0")
    up = down = unknown = 0
    for u in (await db.execute(select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.category_code == code, UchUser.status == "ACTIVE"))).scalars().all():
        new, _ = month_charge(values, sizes(u))
        was, _ = month_charge(rate_values(old), sizes(u)) if old else (Decimal("0"), "")
        if new is None:
            unknown += 1
            continue
        before, after = before + (was or 0), after + new
        up, down = up + (new > (was or 0)), down + (new < (was or 0))
    return {"monthBefore": money(before), "monthAfter": money(after), "payMore": up, "payLess": down, "sizeNotKnown": unknown}


@router.post("/rates/preview")
async def preview_rate(p: RateIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rates.propose")
    _check(p)
    values = {"basis": p.basis, "amount": p.amount, "slab_by": p.slab_by, "slabs": [{"upTo": s.up_to, "amount": s.amount} for s in p.slabs], "minimum": p.minimum}
    return await _effect(db, ctx, p.category_code, values, p.effective_from)


@router.post("/rates", status_code=201)
async def propose_rate(p: RateIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rates.propose")
    _check(p)
    if p.category_code not in await categories(db, ctx.tenant_id):
        raise bad_request("Choose a kind of user from the list.")
    if p.category_code == "VENDOR":
        raise bad_request("Vendors pay the fees under Street vending fees in Settings.")
    if p.effective_from < today().replace(day=1):
        raise bad_request("A new rate cannot start in a month that has gone: those bills are already raised.")
    if await db.scalar(select(UchRate.id).where(UchRate.tenant_id == ctx.tenant_id, UchRate.category_code == p.category_code, UchRate.status == "PROPOSED")):
        raise conflict("A rate for this kind of user is already waiting for the Commissioner.")
    r = UchRate(tenant_id=ctx.tenant_id, category_code=p.category_code, basis=p.basis, amount=p.amount if p.basis != "SLAB" else 0, slab_by=p.slab_by if p.basis == "SLAB" else None,
                slabs_json=dumps([{"upTo": None if s.up_to is None else float(s.up_to), "amount": str(s.amount)} for s in p.slabs] if p.basis == "SLAB" else []), minimum=p.minimum,
                resolution_no=p.resolution_no, effective_from=p.effective_from, proposed_by=ctx.username)
    db.add(r)
    await db.flush()
    audit(db, ctx, "RATE_PROPOSED", "rate", r.id, None, p.model_dump())
    await db.commit()
    return {"id": r.id, "message": "Rate sent to the Commissioner."}


@router.get("/rates")
async def list_rates(status: Optional[str] = Query(None), category: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rates.view")
    base = select(UchRate).where(UchRate.tenant_id == ctx.tenant_id)
    if category:
        base = base.where(UchRate.category_code == category)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(UchRate.resolution_no.ilike(like), UchRate.category_code.in_(select(UchCategory.code).where(UchCategory.tenant_id == ctx.tenant_id, UchCategory.name_en.ilike(like)))))
    counts = dict((await db.execute(select(UchRate.status, func.count()).where(UchRate.id.in_(base.with_only_columns(UchRate.id))).group_by(UchRate.status))).all())
    rows, total = await paginate(db, (base.where(UchRate.status == status.upper()) if status else base).order_by(UchRate.effective_from.desc(), UchRate.category_code), skip, limit)
    names = await categories(db, ctx.tenant_id)
    return {**page([rate_dict(r, names) for r, in rows], total, skip, limit), "counts": counts}


@router.get("/rates/{rate_id}")
async def one_rate(rate_id: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """A rate and, while it waits, what it would do."""
    ctx.require("rates.view")
    r = await db.scalar(select(UchRate).where(UchRate.tenant_id == ctx.tenant_id, UchRate.id == rate_id))
    if r is None:
        raise not_found("This rate was not found.")
    effect = await _effect(db, ctx, r.category_code, rate_values(r), r.effective_from) if r.status == "PROPOSED" else None
    return {**rate_dict(r, await categories(db, ctx.tenant_id)), "effect": effect}


@router.post("/rates/{rate_id}/decide")
async def decide_rate(rate_id: str, p: DecideIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rates.approve")
    r = await db.scalar(select(UchRate).where(UchRate.tenant_id == ctx.tenant_id, UchRate.id == rate_id).with_for_update())
    if r is None:
        raise not_found("This rate was not found.")
    if r.status != "PROPOSED":
        raise bad_request("This rate is already decided.")
    if r.proposed_by == ctx.username:
        raise bad_request("Somebody else has to approve what you proposed.")
    if not p.approve and not (p.note or "").strip():
        raise bad_request("Write why it is refused.")
    if p.approve and r.effective_from < today().replace(day=1):
        raise bad_request("Its first month has gone. Refuse it and have it proposed again with a later month.")
    r.status, r.decided_by, r.decided_at, r.decision_note = "APPROVED" if p.approve else "REFUSED", ctx.username, utcnow(), p.note
    audit(db, ctx, f"RATE_{r.status}", "rate", r.id, None, {"note": p.note})
    await db.commit()
    return {"message": f"Rate {'approved. It applies from ' + r.effective_from.strftime('%B %Y') if p.approve else 'refused'}."}
