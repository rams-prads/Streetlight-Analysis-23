"""
Audit and compliance (FIN-F26). Pre-audit happens on bills as they are passed; here internal audit draws vouchers of a period
for checking, and internal queries and statutory objections (paras) are tied to vouchers, answered by the accounts section or
the department, and closed by someone other than whoever answered.
"""
import datetime
import secrets
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import draw_sample
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import FinAuditPara, FinAuditParaVoucher, FinAuditReply, FinAuditSample, FinAuditSampleItem, FinVoucher
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import ParaCloseIn, ParaIn, ParaReplyIn, ParaVoucherIn, ReasonBody, SampleCheckIn, SampleIn
from .common import FinContext, audit, csv_response, fin_context, next_number
from .links import ZERO, named, voucher_ref

router = APIRouter()
OPEN = ("OPEN", "REPLIED")
SOURCES = {"INTERNAL": "Internal audit", "STATUTORY": "Statutory audit", "CAG": "Audit of the Comptroller and Auditor General"}
CATEGORIES = {"PAYMENT": "Payment", "RECEIPT": "Receipt or demand", "PROCEDURE": "Procedure", "RECORDS": "Records", "LOSS": "Loss or excess"}


def _own_only(ctx: FinContext) -> bool:
    """A department sees only what is addressed to it."""
    return not ctx.can("audit.viewAll")


def _visible(ctx: FinContext):
    conditions = [FinAuditPara.tenant_id == ctx.tenant_id]
    if _own_only(ctx):
        conditions.append(FinAuditPara.assigned_to == ctx.username)
    return conditions


def _row(p: FinAuditPara) -> Dict:
    return {"id": p.id, "number": p.number, "source": p.source, "sourceName": SOURCES[p.source], "auditYear": p.audit_year,
            "reference": p.reference, "title": p.title, "category": p.category, "categoryName": CATEGORIES[p.category],
            "amount": float(p.amount), "recovered": float(p.recovered), "raisedOn": p.raised_on, "replyDue": p.reply_due,
            "assignedTo": p.assigned_to, "status": p.status, "overdue": bool(p.status == "OPEN" and p.reply_due and p.reply_due < today())}


async def _para(db: AsyncSession, ctx: FinContext, para_id: str, lock: bool = False) -> FinAuditPara:
    stmt = select(FinAuditPara).where(FinAuditPara.id == para_id, *_visible(ctx))
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This audit query was not found.")
    return row


async def _replies(db: AsyncSession, para_id: str) -> List[FinAuditReply]:
    return list((await db.execute(select(FinAuditReply).where(FinAuditReply.para_id == para_id).order_by(FinAuditReply.created_at)))
                .scalars().all())


def _may_close(ctx: FinContext, p: FinAuditPara) -> bool:
    # an internal query is closed by internal audit; an outside auditor's objection is recorded closed on their letter
    return ctx.can("audit.close") or (p.source != "INTERNAL" and ctx.can("audit.record"))


async def para_detail(db: AsyncSession, ctx: FinContext, p: FinAuditPara) -> Dict:
    links = (await db.execute(select(FinVoucher).join(FinAuditParaVoucher, FinAuditParaVoucher.voucher_id == FinVoucher.id)
                              .where(FinAuditParaVoucher.para_id == p.id).order_by(FinVoucher.voucher_date))).scalars().all()
    replies = await _replies(db, p.id)
    answered = {r.created_by for r in replies if r.kind == "REPLY"}
    live = p.status in OPEN
    return {**_row(p), "details": p.details, "raisedBy": p.raised_by, "closedBy": p.closed_by, "closedOn": p.closed_on,
            "closureRef": p.closure_ref,
            "vouchers": [{**voucher_ref(v), "date": v.voucher_date, "amount": float(v.total), "narration": v.narration} for v in links],
            "history": [{"kind": r.kind, "text": r.text, "by": r.created_by, "at": r.created_at} for r in replies],
            "can": {"reply": live and ctx.can("audit.reply"), "remark": live and ctx.can("audit.close"),
                    "close": live and _may_close(ctx, p) and ctx.username not in answered,
                    "link": live and ctx.can("audit.record"), "reopen": not live and _may_close(ctx, p)}}


async def _find_vouchers(db: AsyncSession, ctx: FinContext, numbers: Optional[str]) -> List[FinVoucher]:
    out = []
    for number in [n.strip() for n in (numbers or "").split(",") if n.strip()]:
        found = await db.scalar(select(FinVoucher).where(FinVoucher.tenant_id == ctx.tenant_id,
                                                         or_(FinVoucher.voucher_no == number, FinVoucher.draft_no == number)))
        if found is None:
            raise bad_request(f"There is no voucher numbered {number}.")
        out.append(found)
    return out


async def _link(db: AsyncSession, ctx: FinContext, para: FinAuditPara, vouchers: List[FinVoucher]) -> None:
    have = set((await db.execute(select(FinAuditParaVoucher.voucher_id).where(FinAuditParaVoucher.para_id == para.id))).scalars().all())
    for v in vouchers:
        if v.id not in have:
            have.add(v.id)
            db.add(FinAuditParaVoucher(tenant_id=ctx.tenant_id, para_id=para.id, voucher_id=v.id))


async def raise_para(db: AsyncSession, ctx: FinContext, p: ParaIn, vouchers: Optional[List[FinVoucher]] = None,
                     sample_item_id: Optional[str] = None) -> FinAuditPara:
    ctx.require("audit.sample" if p.source == "INTERNAL" else "audit.record")
    if p.raised_on > today():
        raise bad_request("A query cannot be dated in the future.")
    if p.reply_due and p.reply_due < p.raised_on:
        raise bad_request("The reply cannot be due before the query was raised.")
    if p.source != "INTERNAL" and not (p.reference or "").strip():
        raise bad_request("Give the para number in the audit report.")
    found = vouchers if vouchers is not None else await _find_vouchers(db, ctx, p.voucher_numbers)
    prefix = {"INTERNAL": "IAQ", "STATUTORY": "SAP", "CAG": "CAG"}[p.source]
    row = FinAuditPara(tenant_id=ctx.tenant_id, number=f"{prefix}-{await next_number(db, ctx.tenant_id, f'audit-{prefix}'):04d}",
                       raised_by=ctx.username, sample_item_id=sample_item_id, **p.model_dump(exclude={"voucher_numbers"}))
    db.add(row)
    await db.flush()
    await _link(db, ctx, row, found)
    audit(db, ctx, "AUDIT_QUERY_RAISED", "audit_para", row.id, None, {"number": row.number, "amount": float(row.amount)})
    await db.flush()
    return row


@router.get("/audit/summary")
async def audit_summary(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.view")
    rows = (await db.execute(select(FinAuditPara).where(*_visible(ctx), FinAuditPara.status.in_(OPEN)))).scalars().all()
    return {"open": sum(1 for r in rows if r.status == "OPEN"), "replied": sum(1 for r in rows if r.status == "REPLIED"),
            "overdue": sum(1 for r in rows if _row(r)["overdue"]), "statutory": sum(1 for r in rows if r.source != "INTERNAL"),
            "amount": float(sum((r.amount - r.recovered for r in rows), ZERO))}


def _paras(ctx: FinContext, search: Optional[str], source: Optional[str], status: Optional[str]):
    stmt = select(FinAuditPara).where(*_visible(ctx))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAuditPara.number.ilike(like), FinAuditPara.title.ilike(like), FinAuditPara.reference.ilike(like),
                              FinAuditPara.assigned_to.ilike(like)))
    if source:
        stmt = stmt.where(FinAuditPara.source == source)
    if status == "PENDING":
        stmt = stmt.where(FinAuditPara.status.in_(OPEN))
    elif status:
        stmt = stmt.where(FinAuditPara.status == status)
    return stmt.order_by(FinAuditPara.raised_on.desc(), FinAuditPara.number.desc())


@router.get("/audit/paras")
async def list_paras(search: Optional[str] = Query(None), source: Optional[str] = Query(None), status: Optional[str] = Query(None),
                     skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.view")
    rows, total = await paginate(db, _paras(ctx, search, source, status), skip, limit)
    return page([_row(p) for p, in rows], total, skip, limit)


@router.get("/audit/paras/export")
async def export_paras(source: Optional[str] = Query(None), status: Optional[str] = Query(None),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.view")
    rows = (await db.execute(_paras(ctx, None, source, status))).scalars().all()
    body = [[r.number, SOURCES[r.source], r.audit_year, r.reference or "", r.title, CATEGORIES[r.category], f"{r.amount:.2f}",
             f"{r.recovered:.2f}", r.raised_on, r.reply_due or "", r.assigned_to or "", r.status, r.closure_ref or ""] for r in rows]
    return csv_response("audit-queries.csv", ["number", "audit", "year", "reference", "title", "category", "amount", "recovered",
                                              "raised", "replyDue", "assignedTo", "status", "closedOn"], body)


@router.post("/audit/paras", status_code=201)
async def add_para(payload: ParaIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    row = await raise_para(db, ctx, payload)
    await db.commit()
    return await para_detail(db, ctx, row)


@router.get("/audit/paras/{para_id}")
async def get_para(para_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.view")
    return await para_detail(db, ctx, await _para(db, ctx, para_id))


async def add_reply(db: AsyncSession, ctx: FinContext, p: FinAuditPara, text: str) -> None:
    """A reply from the office waits for audit; a further remark from audit sends it back."""
    if p.status not in OPEN:
        raise conflict("This query is closed.")
    replying = ctx.can("audit.reply")
    if not replying and not ctx.can("audit.close"):
        raise forbidden("Your role does not answer audit queries.")
    db.add(FinAuditReply(tenant_id=ctx.tenant_id, para_id=p.id, kind="REPLY" if replying else "REMARK", text=text, created_by=ctx.username))
    p.status = "REPLIED" if replying else "OPEN"
    audit(db, ctx, "AUDIT_QUERY_REPLY" if replying else "AUDIT_QUERY_REMARK", "audit_para", p.id)
    await db.flush()


@router.post("/audit/paras/{para_id}/replies", status_code=201)
async def reply(para_id: str, payload: ParaReplyIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    p = await _para(db, ctx, para_id, lock=True)
    await add_reply(db, ctx, p, payload.text)
    await db.commit()
    return await para_detail(db, ctx, p)


async def close_para(db: AsyncSession, ctx: FinContext, p: FinAuditPara, c: ParaCloseIn) -> None:
    if p.status not in OPEN:
        raise conflict("This query is already closed.")
    if not _may_close(ctx, p):
        raise forbidden("Only audit closes this query.")
    if any(r.kind == "REPLY" and r.created_by == ctx.username for r in await _replies(db, p.id)):
        raise forbidden("Someone who answered the query cannot close it.")
    if p.source != "INTERNAL" and not (c.reference or "").strip():
        raise bad_request("Give the audit's letter or minute that closes the objection.")
    if money(c.recovered) > p.amount:
        raise bad_request("More cannot be recovered than the amount in the query.")
    p.status = "DROPPED" if c.dropped else "CLOSED"
    p.recovered, p.closure_ref, p.closed_by, p.closed_on = money(c.recovered), c.reference, ctx.username, today()
    db.add(FinAuditReply(tenant_id=ctx.tenant_id, para_id=p.id, kind=p.status, text=c.text, created_by=ctx.username))
    audit(db, ctx, f"AUDIT_QUERY_{p.status}", "audit_para", p.id, None, {"recovered": float(p.recovered)})
    await db.flush()


@router.post("/audit/paras/{para_id}/close")
async def close(para_id: str, payload: ParaCloseIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    p = await _para(db, ctx, para_id, lock=True)
    await close_para(db, ctx, p, payload)
    await db.commit()
    return await para_detail(db, ctx, p)


@router.post("/audit/paras/{para_id}/reopen")
async def reopen(para_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    p = await _para(db, ctx, para_id, lock=True)
    if p.status in OPEN:
        raise conflict("This query is open.")
    if not _may_close(ctx, p):
        raise forbidden("Only audit reopens this query.")
    p.status, p.closed_by, p.closed_on, p.closure_ref = "OPEN", None, None, None
    db.add(FinAuditReply(tenant_id=ctx.tenant_id, para_id=p.id, kind="REOPENED", text=payload.reason, created_by=ctx.username))
    audit(db, ctx, "AUDIT_QUERY_REOPENED", "audit_para", p.id)
    await db.commit()
    return await para_detail(db, ctx, p)


@router.post("/audit/paras/{para_id}/vouchers")
async def link_vouchers(para_id: str, payload: ParaVoucherIn, ctx: FinContext = Depends(fin_context),
                        db: AsyncSession = Depends(get_write_db)):
    ctx.require("audit.record")
    p = await _para(db, ctx, para_id, lock=True)
    if p.status not in OPEN:
        raise conflict("This query is closed.")
    await _link(db, ctx, p, await _find_vouchers(db, ctx, payload.voucher_numbers))
    audit(db, ctx, "AUDIT_QUERY_VOUCHERS", "audit_para", p.id, None, {"vouchers": payload.voucher_numbers})
    await db.commit()
    return await para_detail(db, ctx, p)


# ------------------------------------------------------------------------------------------------
# Internal audit sampling
# ------------------------------------------------------------------------------------------------

def _sample_row(s: FinAuditSample, items: List[FinAuditSampleItem]) -> Dict:
    mine = [i for i in items if i.sample_id == s.id]
    return {"id": s.id, "number": s.number, "from": s.date_from, "to": s.date_to, "above": float(s.above), "population": s.population,
            "populationValue": float(s.population_value), "size": len(mine), "checked": sum(1 for i in mine if i.status != "PENDING"),
            "queries": sum(1 for i in mine if i.status == "QUERY"), "createdBy": s.created_by, "createdAt": s.created_at}


async def _items(db: AsyncSession, sample_ids: List[str]) -> List[FinAuditSampleItem]:
    return list((await db.execute(select(FinAuditSampleItem).where(FinAuditSampleItem.sample_id.in_(sample_ids or [""])))).scalars().all())


async def sample_detail(db: AsyncSession, ctx: FinContext, s: FinAuditSample) -> Dict:
    items = await _items(db, [s.id])
    vouchers = await named(db, FinVoucher, [i.voucher_id for i in items])
    paras = {p.sample_item_id: p for p in (await db.execute(select(FinAuditPara).where(
        FinAuditPara.sample_item_id.in_([i.id for i in items] or [""])))).scalars().all()}
    rows = []
    for i in sorted(items, key=lambda x: (vouchers[x.voucher_id].voucher_date, vouchers[x.voucher_id].voucher_no or "")):
        v = vouchers[i.voucher_id]
        rows.append({"id": i.id, "voucher": voucher_ref(v), "date": v.voucher_date, "amount": float(v.total), "narration": v.narration,
                     "preparedBy": v.prepared_by, "why": i.why, "status": i.status, "remark": i.remark, "checkedBy": i.checked_by,
                     "para": paras[i.id].number if i.id in paras else None})
    return {**_sample_row(s, items), "items": rows, "can": {"check": ctx.can("audit.sample")}}


@router.get("/audit/samples")
async def list_samples(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.viewAll")
    stmt = select(FinAuditSample).where(FinAuditSample.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(FinAuditSample.number.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(FinAuditSample.created_at.desc()), skip, limit)
    items = await _items(db, [s.id for s, in rows])
    return page([_sample_row(s, items) for s, in rows], total, skip, limit)


async def make_sample(db: AsyncSession, ctx: FinContext, p: SampleIn) -> FinAuditSample:
    if p.date_to < p.date_from or p.date_to > today():
        raise bad_request("Choose a period that has begun, up to today.")
    if not p.above and not p.random_count:
        raise bad_request("Give an amount to take whole, or a number to draw.")
    population = [{"id": i, "amount": money(t)} for i, t in (await db.execute(
        select(FinVoucher.id, FinVoucher.total).where(
            FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.voucher_date >= p.date_from,
            FinVoucher.voucher_date <= p.date_to, FinVoucher.voucher_type.notin_(("OPENING", "CLOSING"))))).all()]
    if not population:
        raise bad_request("No voucher was posted in that period.")
    seed = secrets.token_hex(8)
    chosen = draw_sample(population, p.above, p.random_count, seed)
    if len(chosen) > 300:
        raise bad_request(f"That takes {len(chosen)} vouchers. Raise the amount or shorten the period to keep it under 300.")
    row = FinAuditSample(tenant_id=ctx.tenant_id, number=f"SMP-{await next_number(db, ctx.tenant_id, 'audit-sample'):04d}",
                         date_from=p.date_from, date_to=p.date_to, above=money(p.above), random_count=p.random_count, seed=seed,
                         population=len(population), population_value=sum((x["amount"] for x in population), ZERO), created_by=ctx.username)
    db.add(row)
    await db.flush()
    for x in chosen:
        db.add(FinAuditSampleItem(tenant_id=ctx.tenant_id, sample_id=row.id, voucher_id=x["id"], why=x["why"]))
    audit(db, ctx, "AUDIT_SAMPLE", "audit_sample", row.id, None, {"number": row.number, "size": len(chosen), "seed": seed})
    await db.flush()
    return row


@router.post("/audit/samples", status_code=201)
async def add_sample(payload: SampleIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("audit.sample")
    row = await make_sample(db, ctx, payload)
    await db.commit()
    return await sample_detail(db, ctx, row)


@router.get("/audit/samples/{sample_id}")
async def get_sample(sample_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("audit.viewAll")
    s = await db.scalar(select(FinAuditSample).where(FinAuditSample.tenant_id == ctx.tenant_id, FinAuditSample.id == sample_id))
    if s is None:
        raise not_found("This sample was not found.")
    return await sample_detail(db, ctx, s)


async def check_item(db: AsyncSession, ctx: FinContext, item: FinAuditSampleItem, c: SampleCheckIn) -> None:
    if item.status != "PENDING":
        raise conflict("This voucher has already been checked.")
    voucher = await db.scalar(select(FinVoucher).where(FinVoucher.id == item.voucher_id))
    if voucher.prepared_by == ctx.username:
        raise forbidden("Nobody audits a voucher they prepared.")
    if not c.in_order and len((c.remark or "").strip()) < 10:
        raise bad_request("Say what is wrong, in a sentence.")
    item.status, item.remark, item.checked_by, item.checked_at = "IN_ORDER" if c.in_order else "QUERY", c.remark, ctx.username, utcnow()
    if not c.in_order:
        year = voucher.voucher_date.year if voucher.voucher_date.month >= 4 else voucher.voucher_date.year - 1
        await raise_para(db, ctx, ParaIn(
            source="INTERNAL", audit_year=f"{year}-{(year + 1) % 100:02d}", title=c.title or f"Voucher {voucher.voucher_no}",
            details=c.remark, category="PAYMENT" if voucher.voucher_type == "PAYMENT" else "PROCEDURE", amount=voucher.total,
            raised_on=today(), reply_due=today() + datetime.timedelta(days=30),
            assigned_to=voucher.prepared_by if "@" in voucher.prepared_by else None), [voucher], item.id)  # nobody answers for the system
    await db.flush()


@router.post("/audit/sample-items/{item_id}")
async def check(item_id: str, payload: SampleCheckIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("audit.sample")
    item = await db.scalar(select(FinAuditSampleItem).where(FinAuditSampleItem.tenant_id == ctx.tenant_id,
                                                            FinAuditSampleItem.id == item_id).with_for_update())
    if item is None:
        raise not_found("This sample entry was not found.")
    await check_item(db, ctx, item, payload)
    await db.commit()
    sample = await db.scalar(select(FinAuditSample).where(FinAuditSample.id == item.sample_id))
    return await sample_detail(db, ctx, sample)
