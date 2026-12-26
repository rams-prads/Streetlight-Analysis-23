"""
Double-entry vouchers with maker and checker (FIN-F06 books core): draft, send for approval, approve (posts), reject, reverse.
A posted voucher is never changed. The person who prepared a voucher can never approve it, whatever their role.
"""
import datetime
import uuid
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import VoucherError, check_lines, reversed_lines, voucher_number
from app.core.module_kit import bad_request, conflict, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAuditLog, FinFunction, FinFund, FinPeriod, FinSourceLink, FinVoucher, FinVoucherLine, FinYear,
)
from app.db.fin_office_models import FinFunctionary, FinLineCode
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import OpeningIn, OptionalRemark, ReasonBody, ReversalIn, VoucherIn
from .codes import check_rules, line_code, offices, settle_codes
from .common import FinContext, audit, fin_context, get_setting, next_number, read_csv

router = APIRouter()

EDITABLE = ("DRAFT", "REJECTED")
# vouchers written by the module postings: a mistake is corrected in the module, which posts the correction
MODULE_SOURCES = ("PTX", "WTR", "TRL", "UCH", "TPL", "BPM", "FNC")
# called with (db, ctx, voucher) after a voucher is posted by approval, so other parts of Finance can act on it
POSTED_HOOKS: list = []
# called with (db, ctx, voucher) before a reversal is prepared; each returns why it may not be reversed, or None
REVERSAL_GUARDS: list = []


# ------------------------------------------------------------------------------------------------
# Checks
# ------------------------------------------------------------------------------------------------

async def period_for(db: AsyncSession, tenant_id: str, day: datetime.date) -> FinPeriod:
    """The accounting month a voucher dated `day` falls in; refuses a closed month or a day outside every year."""
    if day > today():
        raise bad_request("A voucher cannot be dated in the future.")
    period = await db.scalar(select(FinPeriod).where(FinPeriod.tenant_id == tenant_id, FinPeriod.start_date <= day,
                                                     FinPeriod.end_date >= day).with_for_update())
    if period is None:
        raise bad_request(f"No financial year covers {day.strftime('%d %b %Y')}. Open the year under Setup, Financial years.")
    if period.status == "CLOSED":
        raise conflict(f"{day.strftime('%B %Y')} is closed. Date the voucher in an open month.")
    return period


async def _fund(db: AsyncSession, tenant_id: str, fund_id: str) -> FinFund:
    fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == tenant_id, FinFund.id == fund_id))
    if fund is None or not fund.is_active:
        raise bad_request("Choose a fund that is in use.")
    return fund


async def prepare_lines(db: AsyncSession, tenant_id: str, voucher_type: str, lines: Sequence[Dict], when: datetime.date):
    """Looks up every account and code on the lines and applies the voucher rules. Returns (lines, total)."""
    head_ids = {line["account_head_id"] for line in lines}
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(
        FinAccountHead.tenant_id == tenant_id, FinAccountHead.id.in_(head_ids)))).scalars().all()}
    functions = {f.id: f for f in (await db.execute(select(FinFunction).where(
        FinFunction.tenant_id == tenant_id, FinFunction.id.in_({line["function_id"] for line in lines})))).scalars().all()}
    ward_ids = {line.get("ward_id") for line in lines if line.get("ward_id")}
    wards = set((await db.execute(select(Ward.id).where(Ward.tenant_id == tenant_id, Ward.id.in_(ward_ids or {""})))).scalars().all())
    prepared = []
    for number, line in enumerate(lines, start=1):
        head = heads.get(line["account_head_id"])
        if head is None or not head.is_active or not head.is_posting:
            raise bad_request(f"Line {number}: choose an account that is in use and takes entries.")
        function = functions.get(line["function_id"])
        if function is None or not function.is_active:
            raise bad_request(f"Line {number}: choose a function that is in use.")
        if line.get("ward_id") and line["ward_id"] not in wards:
            raise bad_request(f"Line {number}: that ward was not found in this city.")
        prepared.append({**line, "kind": head.kind})
    try:
        total = check_lines(voucher_type, prepared)
    except VoucherError as exc:
        raise bad_request(str(exc))
    return await settle_codes(db, tenant_id, prepared, when), total


async def _add_lines(db: AsyncSession, voucher: FinVoucher, lines: Sequence[Dict]) -> None:
    codes = []
    for number, line in enumerate(lines, start=1):
        row = FinVoucherLine(id=str(uuid.uuid4()), tenant_id=voucher.tenant_id, voucher_id=voucher.id, line_no=number,
                             account_head_id=line["account_head_id"], function_id=line["function_id"], ward_id=line.get("ward_id") or None,
                             debit=money(line["debit"] or 0), credit=money(line["credit"] or 0), narration=line.get("narration") or None)
        db.add(row)
        code = line_code(voucher.tenant_id, voucher.id, row.id, line)
        if code is not None:
            codes.append(code)
    if codes:
        await db.flush()
        db.add_all(codes)


async def _lines_of(db: AsyncSession, voucher_id: str) -> List[Dict]:
    rows = (await db.execute(select(FinVoucherLine, FinLineCode).outerjoin(FinLineCode, FinLineCode.voucher_line_id == FinVoucherLine.id)
                             .where(FinVoucherLine.voucher_id == voucher_id).order_by(FinVoucherLine.line_no))).all()
    # "coded": the office was settled when the line was written, and a copy (a reversal) keeps it
    return [{"account_head_id": r.account_head_id, "function_id": r.function_id, "ward_id": r.ward_id, "debit": r.debit, "credit": r.credit,
             "narration": r.narration, "functionary_id": c.functionary_id if c else None, "office_id": c.office_id if c else None, "coded": True}
            for r, c in rows]


async def new_voucher(db: AsyncSession, ctx: FinContext, *, voucher_type: str, fund_id: str, voucher_date: datetime.date, narration: str,
                      lines: Sequence[Dict], reference: Optional[str] = None, reversal_of_id: Optional[str] = None,
                      source_module: str = "MANUAL", source_key: Optional[str] = None) -> FinVoucher:
    """Saves a draft after checking it. The caller commits."""
    await period_for(db, ctx.tenant_id, voucher_date)
    await _fund(db, ctx.tenant_id, fund_id)
    prepared, total = await prepare_lines(db, ctx.tenant_id, voucher_type, lines, voucher_date)
    voucher = FinVoucher(tenant_id=ctx.tenant_id, draft_no=f"D-{await next_number(db, ctx.tenant_id, 'draft'):06d}", voucher_type=voucher_type,
                         fund_id=fund_id, voucher_date=voucher_date, narration=narration, reference=reference or None, total=total,
                         status="DRAFT", reversal_of_id=reversal_of_id, source_module=source_module, source_key=source_key,
                         prepared_by=ctx.username)
    db.add(voucher)
    await db.flush()
    await _add_lines(db, voucher, prepared)
    audit(db, ctx, "VOUCHER_PREPARED", "voucher", voucher.id, None, {"draftNo": voucher.draft_no, "total": float(total)})
    await db.flush()
    return voucher


async def submit_voucher(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if voucher.status not in EDITABLE:
        raise conflict("Only a draft or a rejected voucher can be sent for approval.")
    await period_for(db, ctx.tenant_id, voucher.voucher_date)
    await prepare_lines(db, ctx.tenant_id, voucher.voucher_type, await _lines_of(db, voucher.id), voucher.voucher_date)
    voucher.status, voucher.submitted_at = "SUBMITTED", utcnow()
    voucher.decided_by = voucher.decided_at = voucher.decision_remark = None
    audit(db, ctx, "VOUCHER_SENT", "voucher", voucher.id)


async def limit_blocker(db: AsyncSession, ctx: FinContext, total, what: str) -> Optional[str]:
    """Why this amount is above what this person's role may approve, or None."""
    if ctx.roles & {"super_admin", "system_admin"}:
        return None
    limits = await get_setting(db, ctx.tenant_id, "approval.limits")
    allowed = [limits.get(role, 0) for role in ctx.roles if role in limits]
    if allowed and None not in allowed and money(total) > Decimal(str(max(allowed))):
        return f"This {what} is above your approval limit of ₹{max(allowed):,.0f}. It needs a higher authority."
    return None


async def approve_blocker(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    """Why this person may not approve this voucher, or None when they may."""
    if voucher.status != "SUBMITTED":
        return "This voucher is not waiting for approval."
    if not ctx.can("voucher.approve"):
        return "Your role does not approve vouchers."
    if voucher.prepared_by == ctx.username:
        return "You prepared this voucher, so someone else must approve it."
    return await limit_blocker(db, ctx, voucher.total, "voucher")


async def post_voucher(db: AsyncSession, ctx: FinContext, voucher: FinVoucher, remark: Optional[str] = None) -> None:
    blocker = await approve_blocker(db, ctx, voucher)
    if blocker:
        raise forbidden(blocker) if voucher.status == "SUBMITTED" else conflict(blocker)
    await write_to_books(db, ctx, voucher, ctx.username, remark)


async def write_to_books(db: AsyncSession, ctx: FinContext, voucher: FinVoucher, decided_by: str, remark: Optional[str] = None) -> None:
    """Numbers and posts a voucher that has been approved: either just now, or earlier on the thing it records (a payment)."""
    period = await period_for(db, ctx.tenant_id, voucher.voucher_date)
    await prepare_lines(db, ctx.tenant_id, voucher.voucher_type, await _lines_of(db, voucher.id), voucher.voucher_date)
    fund = await _fund(db, ctx.tenant_id, voucher.fund_id)
    year = await db.scalar(select(FinYear).where(FinYear.id == period.year_id))
    sequence = await next_number(db, ctx.tenant_id, f"v:{voucher.voucher_type}:{fund.code}:{year.code}")
    voucher.voucher_no = voucher_number(voucher.voucher_type, fund.code, year.code, sequence)
    voucher.status, voucher.decided_by, voucher.decided_at, voucher.decision_remark = "POSTED", decided_by, utcnow(), remark
    if voucher.reversal_of_id:
        original = await _voucher(db, ctx, voucher.reversal_of_id, lock=True)
        if original.reversed_by_id:
            raise conflict("The original voucher has already been reversed.")
        original.reversed_by_id = voucher.id
    audit(db, ctx, "VOUCHER_POSTED", "voucher", voucher.id, None, {"voucherNo": voucher.voucher_no, "total": float(voucher.total)})
    await db.flush()
    for hook in POSTED_HOOKS:
        await hook(db, ctx, voucher)
    await db.flush()


async def _voucher(db: AsyncSession, ctx: FinContext, voucher_id: str, lock: bool = False) -> FinVoucher:
    stmt = select(FinVoucher).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.id == voucher_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This voucher was not found.")
    return row


def _may_edit(ctx: FinContext, voucher: FinVoucher) -> bool:
    return voucher.status in EDITABLE and ctx.can("voucher.prepare") and (voucher.prepared_by == ctx.username or ctx.can("voucher.approve"))


async def _open_reversal(db: AsyncSession, voucher: FinVoucher) -> Optional[FinVoucher]:
    return await db.scalar(select(FinVoucher).where(FinVoucher.tenant_id == voucher.tenant_id, FinVoucher.reversal_of_id == voucher.id,
                                                    FinVoucher.status.in_(("DRAFT", "SUBMITTED", "POSTED"))).limit(1))


# ------------------------------------------------------------------------------------------------
# Reading
# ------------------------------------------------------------------------------------------------

def voucher_row(v: FinVoucher, fund: FinFund) -> Dict:
    return {"id": v.id, "draftNo": v.draft_no, "voucherNo": v.voucher_no, "voucherType": v.voucher_type, "fundId": v.fund_id,
            "fundCode": fund.code, "fundName": fund.name, "voucherDate": v.voucher_date, "narration": v.narration, "reference": v.reference,
            "total": float(v.total), "status": v.status, "isReversal": bool(v.reversal_of_id), "isReversed": bool(v.reversed_by_id),
            "sourceModule": v.source_module, "preparedBy": v.prepared_by, "submittedAt": v.submitted_at, "decidedBy": v.decided_by,
            "decidedAt": v.decided_at, "decisionRemark": v.decision_remark}


@router.get("/vouchers")
async def list_vouchers(search: Optional[str] = Query(None), status: Optional[str] = Query(None),
                        voucher_type: Optional[str] = Query(None, alias="type"), fund_id: Optional[str] = Query(None, alias="fundId"),
                        date_from: Optional[datetime.date] = Query(None, alias="from"), date_to: Optional[datetime.date] = Query(None, alias="to"),
                        source: Optional[str] = Query(None, description="MANUAL, PTX, WTR, BANK, DEPOSIT, BILL, PAYMENT or ADVANCE"),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("voucher.view")
    # every filter but the status: the status tabs show how many vouchers each status holds under the same search
    where = [FinVoucher.tenant_id == ctx.tenant_id]
    if search and search.strip():
        like = f"%{search.strip()}%"
        where.append(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.draft_no.ilike(like), FinVoucher.narration.ilike(like),
                         FinVoucher.reference.ilike(like), FinVoucher.prepared_by.ilike(like)))
    if voucher_type:
        where.append(FinVoucher.voucher_type == voucher_type)
    if source:
        where.append(FinVoucher.source_module == source)
    if fund_id:
        where.append(FinVoucher.fund_id == fund_id)
    if date_from:
        where.append(FinVoucher.voucher_date >= date_from)
    if date_to:
        where.append(FinVoucher.voucher_date <= date_to)
    counts = dict((await db.execute(select(FinVoucher.status, func.count(FinVoucher.id)).where(*where).group_by(FinVoucher.status))).all())
    stmt = select(FinVoucher, FinFund).join(FinFund, FinFund.id == FinVoucher.fund_id).where(*where)
    stmt = stmt.where(FinVoucher.status == status) if status else stmt.where(FinVoucher.status != "DISCARDED")
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date.desc(), FinVoucher.prepared_at.desc()), skip, limit)
    items = []
    for v, fund in rows:
        item = voucher_row(v, fund)
        if v.status == "SUBMITTED":
            item["blocker"] = await approve_blocker(db, ctx, v)
        items.append(item)
    counts["ALL"] = sum(n for s, n in counts.items() if s != "DISCARDED")
    return {**page(items, total, skip, limit), "counts": counts}


async def voucher_detail(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Dict:
    fund = await db.scalar(select(FinFund).where(FinFund.id == voucher.fund_id))
    rows = (await db.execute(
        select(FinVoucherLine, FinAccountHead, FinFunction, Ward.ward_number, Ward.ward_name, FinLineCode.office_id, FinFunctionary)
        .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
        .join(FinFunction, FinFunction.id == FinVoucherLine.function_id)
        .outerjoin(Ward, Ward.id == FinVoucherLine.ward_id)
        .outerjoin(FinLineCode, FinLineCode.voucher_line_id == FinVoucherLine.id)
        .outerjoin(FinFunctionary, FinFunctionary.id == FinLineCode.functionary_id)
        .where(FinVoucherLine.voucher_id == voucher.id).order_by(FinVoucherLine.line_no))).all()
    known = await offices(db, ctx.tenant_id)
    main = known.head if known.used_on(voucher.voucher_date) else None

    def office(office_id):
        found = known.by_id.get(office_id) if office_id else main
        return {"officeId": found.id if found else None, "officeName": found.name if found else None}

    lines = [{"lineNo": line.line_no, "accountHeadId": head.id, "accountCode": head.code, "accountName": head.name, "accountKind": head.kind,
              "functionId": function.id, "functionName": function.name, "wardId": line.ward_id,
              "wardLabel": f"Ward {number} - {name}" if number is not None else None, "debit": float(line.debit), "credit": float(line.credit),
              "narration": line.narration, "functionaryId": person.id if person else None, "functionaryName": person.name if person else None,
              **office(office_id)} for line, head, function, number, name, office_id, person in rows]
    history = (await db.execute(select(FinAuditLog).where(FinAuditLog.tenant_id == ctx.tenant_id, FinAuditLog.entity_type == "voucher",
                                                          FinAuditLog.entity_id == voucher.id).order_by(FinAuditLog.created_at))).scalars().all()
    related = {}
    for key, other_id in (("reversalOf", voucher.reversal_of_id), ("reversedBy", voucher.reversed_by_id)):
        if other_id:
            other = await db.scalar(select(FinVoucher).where(FinVoucher.id == other_id))
            related[key] = {"id": other.id, "number": other.voucher_no or other.draft_no}
    pending = await _open_reversal(db, voucher) if voucher.status == "POSTED" and not voucher.reversed_by_id else None
    blocker = await approve_blocker(db, ctx, voucher) if voucher.status == "SUBMITTED" else None
    entries = await db.scalar(select(func.count(FinSourceLink.id)).where(FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.voucher_id == voucher.id)) or 0
    return {**voucher_row(voucher, fund), "lines": lines, **related, "sourceEntries": entries,
            "pendingReversal": {"id": pending.id, "number": pending.voucher_no or pending.draft_no} if pending else None,
            "history": [{"action": h.action, "by": h.actor, "at": h.created_at, "detail": loads(h.new_json)} for h in history],
            "approveBlocker": blocker,
            "can": {"edit": _may_edit(ctx, voucher) and voucher.source_module == "MANUAL", "submit": _may_edit(ctx, voucher), "discard": _may_edit(ctx, voucher),
                    "recall": voucher.status == "SUBMITTED" and voucher.prepared_by == ctx.username,
                    "approve": voucher.status == "SUBMITTED" and blocker is None,
                    "reject": voucher.status == "SUBMITTED" and ctx.can("voucher.approve") and voucher.prepared_by != ctx.username,
                    "reverse": voucher.status == "POSTED" and not voucher.reversed_by_id and not voucher.reversal_of_id
                    and pending is None and ctx.can("voucher.prepare") and voucher.source_module not in MODULE_SOURCES}}


@router.get("/vouchers/{voucher_id}")
async def get_voucher(voucher_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("voucher.view")
    return await voucher_detail(db, ctx, await _voucher(db, ctx, voucher_id))


# ------------------------------------------------------------------------------------------------
# Writing
# ------------------------------------------------------------------------------------------------

@router.post("/vouchers", status_code=201)
async def create_voucher(payload: VoucherIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    await check_rules(db, ctx.tenant_id, [line.model_dump() for line in payload.lines])
    voucher = await new_voucher(db, ctx, voucher_type=payload.voucher_type, fund_id=payload.fund_id, voucher_date=payload.voucher_date,
                                narration=payload.narration, reference=payload.reference,
                                lines=[line.model_dump() for line in payload.lines])
    if payload.submit:
        await submit_voucher(db, ctx, voucher)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.put("/vouchers/{voucher_id}")
async def edit_voucher(voucher_id: str, payload: VoucherIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    if not _may_edit(ctx, voucher):
        raise conflict("Only a draft or rejected voucher can be changed, by the person who prepared it or an accounts officer.")
    if voucher.reversal_of_id or voucher.voucher_type == "OPENING" or voucher.source_module != "MANUAL":
        raise conflict("A reversal, an opening balance or a voucher made from another screen cannot be edited. Discard it and make it again.")
    await period_for(db, ctx.tenant_id, payload.voucher_date)
    await _fund(db, ctx.tenant_id, payload.fund_id)
    lines = [line.model_dump() for line in payload.lines]
    await check_rules(db, ctx.tenant_id, lines)
    prepared, total = await prepare_lines(db, ctx.tenant_id, payload.voucher_type, lines, payload.voucher_date)
    await db.execute(delete(FinLineCode).where(FinLineCode.voucher_id == voucher.id))
    await db.execute(delete(FinVoucherLine).where(FinVoucherLine.voucher_id == voucher.id))
    voucher.voucher_type, voucher.fund_id, voucher.voucher_date = payload.voucher_type, payload.fund_id, payload.voucher_date
    voucher.narration, voucher.reference, voucher.total, voucher.status = payload.narration, payload.reference or None, total, "DRAFT"
    await _add_lines(db, voucher, prepared)
    audit(db, ctx, "VOUCHER_CHANGED", "voucher", voucher.id, None, {"total": float(total)})
    await db.flush()
    if payload.submit:
        await submit_voucher(db, ctx, voucher)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/submit")
async def send_voucher(voucher_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    if voucher.status in EDITABLE and not _may_edit(ctx, voucher):
        raise forbidden("Only the person who prepared this voucher, or an accounts officer, can send it.")
    await submit_voucher(db, ctx, voucher)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/recall")
async def recall_voucher(voucher_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    if voucher.status != "SUBMITTED" or voucher.prepared_by != ctx.username:
        raise conflict("Only the person who sent a waiting voucher can take it back.")
    voucher.status, voucher.submitted_at = "DRAFT", None
    audit(db, ctx, "VOUCHER_TAKEN_BACK", "voucher", voucher.id)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/approve")
async def approve_voucher(voucher_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.approve")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    await post_voucher(db, ctx, voucher, payload.remark)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/reject")
async def reject_voucher(voucher_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.approve")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    if voucher.status != "SUBMITTED":
        raise conflict("This voucher is not waiting for approval.")
    if voucher.prepared_by == ctx.username:
        raise forbidden("You prepared this voucher. Take it back instead of rejecting it.")
    voucher.status, voucher.decided_by, voucher.decided_at, voucher.decision_remark = "REJECTED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "VOUCHER_REJECTED", "voucher", voucher.id, None, {"reason": payload.reason})
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/discard")
async def discard_voucher(voucher_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("voucher.prepare")
    voucher = await _voucher(db, ctx, voucher_id, lock=True)
    if not _may_edit(ctx, voucher):
        raise conflict("Only a draft or rejected voucher can be discarded. A posted voucher is reversed instead.")
    voucher.status = "DISCARDED"
    audit(db, ctx, "VOUCHER_DISCARDED", "voucher", voucher.id)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)


@router.post("/vouchers/{voucher_id}/reverse", status_code=201)
async def reverse_voucher(voucher_id: str, payload: ReversalIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Prepares the opposite voucher and sends it for approval. The original stays in the books; the two cancel out."""
    ctx.require("voucher.prepare")
    original = await _voucher(db, ctx, voucher_id, lock=True)
    if original.status != "POSTED" or original.reversed_by_id or original.reversal_of_id:
        raise conflict("Only a posted voucher that has not been reversed (and is not itself a reversal) can be reversed.")
    if original.source_module in MODULE_SOURCES:
        raise conflict("This voucher came from a module. Correct the bill or receipt there; the correction posts by itself.")
    if await _open_reversal(db, original):
        raise conflict("A reversal of this voucher is already being processed.")
    for guard in REVERSAL_GUARDS:
        reason = await guard(db, ctx, original)
        if reason:
            raise conflict(reason)
    if payload.reversal_date < original.voucher_date:
        raise bad_request("A reversal cannot be dated before the voucher it reverses.")
    # reversing opening balances stays an opening entry, so a corrected load still reads as what the year opened with
    kind = "OPENING" if original.voucher_type == "OPENING" else "JOURNAL"
    reversal = await new_voucher(db, ctx, voucher_type=kind, fund_id=original.fund_id, voucher_date=payload.reversal_date,
                                 narration=f"Reversal of {original.voucher_no}: {payload.reason}", reference=original.voucher_no,
                                 lines=reversed_lines(await _lines_of(db, original.id)), reversal_of_id=original.id)
    await submit_voucher(db, ctx, reversal)
    await db.commit()
    return await voucher_detail(db, ctx, reversal)


@router.post("/opening-balances", status_code=201)
async def load_opening(payload: OpeningIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The trial balance the books start from, loaded as one voucher on the first day of the year, for approval."""
    ctx.require("opening.load")
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == payload.year_id))
    if year is None:
        raise bad_request("Choose a financial year.")
    fund = await _fund(db, ctx.tenant_id, payload.fund_id)
    if await db.scalar(select(FinVoucher.id).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.fund_id == fund.id,
                                                   FinVoucher.status == "POSTED", FinVoucher.voucher_date < year.start_date).limit(1)):
        raise conflict(f"The books already hold earlier years of {fund.name}, and their balances carry forward by themselves.")
    existing = await db.scalar(select(FinVoucher).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.voucher_type == "OPENING", FinVoucher.fund_id == fund.id,
        FinVoucher.voucher_date == year.start_date, FinVoucher.status.in_(("DRAFT", "SUBMITTED", "POSTED", "REJECTED")),
        FinVoucher.reversed_by_id.is_(None), FinVoucher.reversal_of_id.is_(None)).limit(1))
    if existing:
        raise conflict(f"Opening balances for {fund.name} {year.code} already exist ({existing.voucher_no or existing.draft_no}). "
                       "Discard or reverse that voucher first.")
    try:
        rows = read_csv(payload.csv, ["code", "debit", "credit"])
    except ValueError as exc:
        raise bad_request(str(exc))
    heads = {h.code: h.id for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id))).scalars().all()}
    own = {o.code: o.id for o in (await offices(db, ctx.tenant_id)).by_id.values()}
    lines, errors = [], []
    for number, r in enumerate(rows, start=2):
        try:
            debit, credit = money(r.get("debit", "").replace(",", "") or 0), money(r.get("credit", "").replace(",", "") or 0)
        except (ArithmeticError, ValueError):
            errors.append(f"Row {number}: the amounts must be numbers.")
            continue
        if debit == 0 and credit == 0:
            continue
        head_id = heads.get(r.get("code", ""))
        function_id = functions.get(r.get("function", "").upper()) if r.get("function") else payload.function_id
        if head_id is None:
            errors.append(f"Row {number}: account {r.get('code') or '(blank)'} is not in the chart.")
        elif function_id is None:
            errors.append(f"Row {number}: function {r.get('function')} was not found.")
        elif r.get("office") and r["office"].upper() not in own:
            errors.append(f"Row {number}: office {r['office']} was not found.")
        else:
            lines.append({"account_head_id": head_id, "function_id": function_id, "ward_id": None, "debit": debit, "credit": credit,
                          "narration": None, "office_id": own.get(r.get("office", "").upper())})
    if errors:
        more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
        raise bad_request("Nothing was loaded. " + " ".join(errors[:10]) + more)
    voucher = await new_voucher(db, ctx, voucher_type="OPENING", fund_id=fund.id, voucher_date=year.start_date,
                                narration=f"Opening balances of {fund.name} for {year.code}", reference=payload.reference, lines=lines)
    await submit_voucher(db, ctx, voucher)
    await db.commit()
    return await voucher_detail(db, ctx, voucher)
