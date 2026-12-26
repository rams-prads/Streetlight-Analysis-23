"""
Pension and leave liabilities (FIN-FR-015): what the city already owes its staff for service given. Each scheme (pension and
gratuity, leave encashment) has a liability account. A valuation on a date brings the books to the figure an actuary or Payroll
gave, through a voucher a second person approves. When someone retires or encashes leave, the claim is approved by a second
person against what has been set aside, and paid through a payment order like any salary.
"""
import datetime
import re
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinFund, FinPaymentItem, FinVoucher, FinVoucherLine
from app.db.fin_office_models import FinStaffClaim, FinStaffScheme, FinStaffValuation
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import OptionalRemark, ReasonBody, StaffClaimIn, StaffSchemeIn, StaffValuationIn
from .common import FinContext, audit, fin_context, next_number
from .links import ZERO, entry, fund_of, function_of, head_of, named, propose, state_of, voucher_ref, vouchers_by_id
from .payments import STILL_PAYABLE, WAITING, _like, _taken
from .payroll import _paid
from .vendors import IFSC_PATTERN, mask
from .vouchers import REVERSAL_GUARDS, limit_blocker

router = APIRouter()
BASES = {"ACTUARY": "Actuary's report", "PAYROLL": "Payroll records", "ESTIMATE": "Own estimate"}


async def _scheme(db: AsyncSession, ctx: FinContext, scheme_id: str) -> FinStaffScheme:
    row = await db.scalar(select(FinStaffScheme).where(FinStaffScheme.tenant_id == ctx.tenant_id, FinStaffScheme.id == scheme_id))
    if row is None:
        raise not_found("This scheme was not found.")
    return row


async def _held(db: AsyncSession, tenant_id: str, head_id: str, fund_id: Optional[str] = None, up_to: Optional[datetime.date] = None) -> Decimal:
    """What the books have set aside in a liability account."""
    stmt = (select(func.coalesce(func.sum(FinVoucherLine.credit - FinVoucherLine.debit), 0)).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .where(FinVoucherLine.tenant_id == tenant_id, FinVoucherLine.account_head_id == head_id, FinVoucher.status == "POSTED"))
    if fund_id:
        stmt = stmt.where(FinVoucher.fund_id == fund_id)
    if up_to:
        stmt = stmt.where(FinVoucher.voucher_date <= up_to)
    return money(await db.scalar(stmt) or 0)


async def _promised(db: AsyncSession, tenant_id: str, scheme_id: str, fund_id: Optional[str] = None) -> Decimal:
    """Claims approved and not yet paid: that much of what is set aside is spoken for."""
    paid = select(FinPaymentItem.ref_id).where(FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind == "STAFFDUE", FinPaymentItem.status == "PAID")
    stmt = select(func.coalesce(func.sum(FinStaffClaim.amount), 0)).where(
        FinStaffClaim.tenant_id == tenant_id, FinStaffClaim.scheme_id == scheme_id, FinStaffClaim.status == "APPROVED", FinStaffClaim.id.notin_(paid))
    if fund_id:
        stmt = stmt.where(FinStaffClaim.fund_id == fund_id)
    return money(await db.scalar(stmt) or 0)


# ------------------------------------------------------------------------------------------------
# Schemes
# ------------------------------------------------------------------------------------------------

async def _scheme_view(db: AsyncSession, ctx: FinContext, rows: List[FinStaffScheme]) -> List[Dict]:
    heads = await named(db, FinAccountHead, [x for r in rows for x in (r.liability_head_id, r.expense_head_id)])
    out = []
    for r in rows:
        held, promised = await _held(db, ctx.tenant_id, r.liability_head_id), await _promised(db, ctx.tenant_id, r.id)
        last = None
        for v in (await db.execute(select(FinStaffValuation).where(FinStaffValuation.scheme_id == r.id)
                                   .order_by(FinStaffValuation.as_on.desc(), FinStaffValuation.created_at.desc()).limit(20))).scalars().all():
            voucher = (await vouchers_by_id(db, [v.voucher_id])).get(v.voucher_id)
            if state_of(voucher) != "gone":
                last = {"asOn": v.as_on, "amount": float(v.amount), "basis": BASES[v.basis], "state": state_of(voucher)}
                break
        out.append({"id": r.id, "code": r.code, "name": r.name, "isActive": r.is_active, "held": float(held), "promised": float(promised),
                    "free": float(held - promised), "lastValued": last,
                    "liabilityHead": {"id": r.liability_head_id, "code": heads[r.liability_head_id].code, "name": heads[r.liability_head_id].name},
                    "expenseHead": {"id": r.expense_head_id, "code": heads[r.expense_head_id].code, "name": heads[r.expense_head_id].name}})
    return out


@router.get("/staff-liabilities/schemes")
async def list_schemes(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0),
                       limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    stmt = select(FinStaffScheme).where(FinStaffScheme.tenant_id == ctx.tenant_id)
    if _like(search):
        stmt = stmt.where(or_(FinStaffScheme.code.ilike(_like(search)), FinStaffScheme.name.ilike(_like(search))))
    if active_only:
        stmt = stmt.where(FinStaffScheme.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinStaffScheme.code), skip, limit)
    return page(await _scheme_view(db, ctx, [r[0] for r in rows]), total, skip, limit)


async def save_scheme(db: AsyncSession, ctx: FinContext, p: StaffSchemeIn, row: Optional[FinStaffScheme] = None) -> FinStaffScheme:
    code = p.code.upper()
    liability = await head_of(db, ctx, p.liability_head_id, "the account the liability is held in", "LIABILITY")
    expense = await head_of(db, ctx, p.expense_head_id, "the expenditure account it is charged to", "EXPENSE")
    twin = await db.scalar(select(FinStaffScheme).where(
        FinStaffScheme.tenant_id == ctx.tenant_id, or_(FinStaffScheme.code == code, FinStaffScheme.liability_head_id == liability.id),
        FinStaffScheme.id != (row.id if row else "")).limit(1))
    if twin:
        raise conflict(f"Code {code} is already used." if twin.code == code else f"{liability.code} already holds {twin.name}. Each scheme needs its own account.")
    if row is None:
        row = FinStaffScheme(tenant_id=ctx.tenant_id, code=code, name=p.name, liability_head_id=liability.id, expense_head_id=expense.id)
        db.add(row)
    else:
        used = await db.scalar(select(FinStaffValuation.id).where(FinStaffValuation.scheme_id == row.id).limit(1)) or await db.scalar(
            select(FinStaffClaim.id).where(FinStaffClaim.scheme_id == row.id).limit(1))
        if used and row.liability_head_id != liability.id:
            raise conflict("This scheme already has entries, so its liability account cannot change.")
        row.name, row.liability_head_id, row.expense_head_id = p.name, liability.id, expense.id
    row.is_active = p.is_active
    await db.flush()
    audit(db, ctx, "STAFF_SCHEME_SAVED", "staff-scheme", row.id, None, {"code": code, "name": p.name})
    return row


@router.post("/staff-liabilities/schemes", status_code=201)
async def add_scheme(payload: StaffSchemeIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.setup")
    row = await save_scheme(db, ctx, payload)
    await db.commit()
    return (await _scheme_view(db, ctx, [row]))[0]


@router.put("/staff-liabilities/schemes/{scheme_id}")
async def change_scheme(scheme_id: str, payload: StaffSchemeIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.setup")
    row = await save_scheme(db, ctx, payload, await _scheme(db, ctx, scheme_id))
    await db.commit()
    return (await _scheme_view(db, ctx, [row]))[0]


# ------------------------------------------------------------------------------------------------
# Valuations
# ------------------------------------------------------------------------------------------------

async def value_scheme(db: AsyncSession, ctx: FinContext, p: StaffValuationIn) -> FinStaffValuation:
    scheme = await _scheme(db, ctx, p.scheme_id)
    if not scheme.is_active:
        raise bad_request("This scheme is closed.")
    fund, function = await fund_of(db, ctx, p.fund_id), await function_of(db, ctx, p.function_id)
    if p.as_on > today():
        raise bad_request("A valuation cannot be dated in the future.")
    for older in (await db.execute(select(FinStaffValuation).where(FinStaffValuation.scheme_id == scheme.id, FinStaffValuation.fund_id == fund.id)
                                   .with_for_update())).scalars().all():
        state = state_of((await vouchers_by_id(db, [older.voucher_id])).get(older.voucher_id))
        if state == "waiting":
            raise conflict(f"The valuation of {older.as_on.strftime('%d %b %Y')} is still waiting for approval.")
        if state == "posted" and older.as_on > p.as_on:
            raise conflict(f"{scheme.name} was already valued on {older.as_on.strftime('%d %b %Y')}. Value it on that day or later.")
    held = await _held(db, ctx.tenant_id, scheme.liability_head_id, fund.id, p.as_on)
    change, voucher = money(p.amount) - held, None
    if change:
        voucher = await propose(
            db, ctx, source="STAFF", kind="JOURNAL", fund_id=fund.id, when=p.as_on, reference=p.reference,
            narration=f"{scheme.name}: liability valued at ₹{money(p.amount):,.2f} on {p.as_on.strftime('%d %b %Y')} ({BASES[p.basis]})",
            lines=[entry(scheme.expense_head_id, function.id, debit=change), entry(scheme.liability_head_id, function.id, credit=change)])
    row = FinStaffValuation(tenant_id=ctx.tenant_id, scheme_id=scheme.id, fund_id=fund.id, function_id=function.id, as_on=p.as_on, amount=money(p.amount),
                            held=held, basis=p.basis, reference=p.reference, voucher_id=voucher.id if voucher else None, created_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "STAFF_LIABILITY_VALUED", "staff-scheme", scheme.id, None, {"asOn": p.as_on.isoformat(), "amount": float(row.amount), "change": float(change)})
    return row


async def _valuation_view(db: AsyncSession, rows) -> List[Dict]:
    vouchers = await vouchers_by_id(db, [v.voucher_id for v, _, _ in rows])
    return [{"id": v.id, "schemeId": s.id, "schemeName": s.name, "fundCode": f.code, "asOn": v.as_on, "amount": float(v.amount), "held": float(v.held),
             "change": float(v.amount - v.held), "basis": v.basis, "basisName": BASES[v.basis], "reference": v.reference, "createdBy": v.created_by,
             "voucher": voucher_ref(vouchers.get(v.voucher_id)), "state": state_of(vouchers.get(v.voucher_id))} for v, s, f in rows]


def _valuations(ctx: FinContext):
    return (select(FinStaffValuation, FinStaffScheme, FinFund).join(FinStaffScheme, FinStaffScheme.id == FinStaffValuation.scheme_id)
            .join(FinFund, FinFund.id == FinStaffValuation.fund_id).where(FinStaffValuation.tenant_id == ctx.tenant_id))


@router.get("/staff-liabilities/valuations")
async def list_valuations(search: Optional[str] = Query(None), scheme_id: Optional[str] = Query(None, alias="schemeId"), skip: int = Query(0, ge=0),
                          limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    stmt = _valuations(ctx)
    if _like(search):
        stmt = stmt.where(or_(FinStaffValuation.reference.ilike(_like(search)), FinStaffScheme.name.ilike(_like(search))))
    if scheme_id:
        stmt = stmt.where(FinStaffValuation.scheme_id == scheme_id)
    rows, total = await paginate(db, stmt.order_by(FinStaffValuation.as_on.desc(), FinStaffValuation.created_at.desc()), skip, limit)
    return page(await _valuation_view(db, rows), total, skip, limit)


@router.post("/staff-liabilities/valuations", status_code=201)
async def add_valuation(payload: StaffValuationIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.load")
    row = await value_scheme(db, ctx, payload)
    await db.commit()
    return (await _valuation_view(db, (await db.execute(_valuations(ctx).where(FinStaffValuation.id == row.id))).all()))[0]


async def not_valued(db: AsyncSession, tenant_id: str, end: datetime.date) -> List[str]:
    """Schemes in use without a valuation dated at the year end, posted or waiting: a year-end check."""
    out = []
    for scheme in (await db.execute(select(FinStaffScheme).where(FinStaffScheme.tenant_id == tenant_id, FinStaffScheme.is_active.is_(True))
                                    .order_by(FinStaffScheme.code))).scalars().all():
        rows = (await db.execute(select(FinStaffValuation).where(FinStaffValuation.scheme_id == scheme.id, FinStaffValuation.as_on == end))).scalars().all()
        vouchers = await vouchers_by_id(db, [r.voucher_id for r in rows])
        if not any(state_of(vouchers.get(r.voucher_id)) != "gone" for r in rows):
            out.append(scheme.name)
    return out


# ------------------------------------------------------------------------------------------------
# Claims
# ------------------------------------------------------------------------------------------------

async def _claim(db: AsyncSession, ctx: FinContext, claim_id: str) -> FinStaffClaim:
    row = await db.scalar(select(FinStaffClaim).where(FinStaffClaim.tenant_id == ctx.tenant_id, FinStaffClaim.id == claim_id).with_for_update())
    if row is None:
        raise not_found("This claim was not found.")
    return row


async def _blocker(db: AsyncSession, ctx: FinContext, c: FinStaffClaim) -> Optional[str]:
    if c.status != "REQUESTED" or not ctx.can("payroll.pass"):
        return None
    if c.requested_by == ctx.username:
        return "You entered this claim, so someone else must approve it."
    scheme = await _scheme(db, ctx, c.scheme_id)
    free = await _held(db, ctx.tenant_id, scheme.liability_head_id, c.fund_id) - await _promised(db, ctx.tenant_id, scheme.id, c.fund_id)
    if c.amount > free:
        return f"Only ₹{max(free, ZERO):,.2f} is set aside for {scheme.name.lower()} in this fund. Value the liability again first."
    return await limit_blocker(db, ctx, c.amount, "claim")


async def _claim_view(db: AsyncSession, ctx: FinContext, rows) -> List[Dict]:
    paid = await _paid(db, ctx.tenant_id, "STAFFDUE", [c.id for c, _, _ in rows])
    full = ctx.can("payments.approve") or ctx.can("payments.record")
    out = []
    for c, s, f in rows:
        payment, blocker = paid.get(c.id), await _blocker(db, ctx, c)
        stage = "PAID" if payment and payment["status"] == "PAID" else "PAYING" if payment and payment["status"] == "PENDING" else c.status
        out.append({"id": c.id, "claimNo": c.claim_no, "schemeName": s.name, "fundCode": f.code, "employeeNo": c.employee_no, "name": c.name,
                    "reason": c.reason, "orderRef": c.order_ref, "amount": float(c.amount), "account": c.account_number if full else mask(c.account_number),
                    "ifsc": c.ifsc, "status": c.status, "stage": stage, "requestedBy": c.requested_by, "requestedAt": c.requested_at,
                    "decidedBy": c.decided_by, "decidedAt": c.decided_at, "remark": c.remark, "payment": payment, "blocker": blocker,
                    "can": {"approve": c.status == "REQUESTED" and ctx.can("payroll.pass") and blocker is None,
                            "refuse": c.status == "REQUESTED" and (ctx.can("payroll.pass") or c.requested_by == ctx.username)}})
    return out


def _claims(ctx: FinContext):
    return (select(FinStaffClaim, FinStaffScheme, FinFund).join(FinStaffScheme, FinStaffScheme.id == FinStaffClaim.scheme_id)
            .join(FinFund, FinFund.id == FinStaffClaim.fund_id).where(FinStaffClaim.tenant_id == ctx.tenant_id))


@router.get("/staff-liabilities/claims")
async def list_claims(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    stmt = _claims(ctx)
    if _like(search):
        stmt = stmt.where(or_(FinStaffClaim.claim_no.ilike(_like(search)), FinStaffClaim.name.ilike(_like(search)), FinStaffClaim.employee_no.ilike(_like(search))))
    if status:
        stmt = stmt.where(FinStaffClaim.status == status)
    rows, total = await paginate(db, stmt.order_by(FinStaffClaim.requested_at.desc()), skip, limit)
    return page(await _claim_view(db, ctx, rows), total, skip, limit)


async def make_claim(db: AsyncSession, ctx: FinContext, p: StaffClaimIn) -> FinStaffClaim:
    scheme = await _scheme(db, ctx, p.scheme_id)
    if not scheme.is_active:
        raise bad_request("This scheme is closed.")
    fund, function = await fund_of(db, ctx, p.fund_id), await function_of(db, ctx, p.function_id)
    if not re.match(IFSC_PATTERN, p.ifsc.upper()):
        raise bad_request("That is not the shape of an IFSC.")
    twin = await db.scalar(select(FinStaffClaim.claim_no).where(
        FinStaffClaim.tenant_id == ctx.tenant_id, FinStaffClaim.scheme_id == scheme.id, FinStaffClaim.employee_no == p.employee_no,
        func.lower(FinStaffClaim.order_ref) == p.order_ref.lower(), FinStaffClaim.status != "REFUSED").limit(1))
    if twin:
        raise conflict(f"Order {p.order_ref} for this employee is already claim {twin}.")
    row = FinStaffClaim(tenant_id=ctx.tenant_id, claim_no=f"STF-{await next_number(db, ctx.tenant_id, 'staff-claim'):05d}", scheme_id=scheme.id,
                        fund_id=fund.id, function_id=function.id, employee_no=p.employee_no, name=p.name, reason=p.reason, order_ref=p.order_ref,
                        amount=money(p.amount), account_number=p.account_number, ifsc=p.ifsc.upper(), requested_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "STAFF_CLAIM_ENTERED", "staff-claim", row.id, None, {"claimNo": row.claim_no, "amount": float(row.amount)})
    return row


async def _one(db: AsyncSession, ctx: FinContext, claim_id: str) -> Dict:
    rows = (await db.execute(_claims(ctx).where(FinStaffClaim.id == claim_id))).all()
    if not rows:
        raise not_found("This claim was not found.")
    return (await _claim_view(db, ctx, rows))[0]


@router.get("/staff-liabilities/claims/{claim_id}")
async def get_claim(claim_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    return await _one(db, ctx, claim_id)


@router.post("/staff-liabilities/claims", status_code=201)
async def add_claim(payload: StaffClaimIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.load")
    row = await make_claim(db, ctx, payload)
    await db.commit()
    return await _one(db, ctx, row.id)


async def approve_claim(db: AsyncSession, ctx: FinContext, c: FinStaffClaim, remark: Optional[str] = None) -> None:
    if c.status != "REQUESTED":
        raise conflict("This claim is not waiting for approval.")
    # two claims decided at the same moment must not both take the last of what is set aside
    await db.execute(select(FinStaffScheme.id).where(FinStaffScheme.id == c.scheme_id).with_for_update())
    blocker = await _blocker(db, ctx, c)
    if blocker:
        raise conflict(blocker) if blocker.startswith("Only") else forbidden(blocker)
    c.status, c.decided_by, c.decided_at, c.remark = "APPROVED", ctx.username, utcnow(), remark
    audit(db, ctx, "STAFF_CLAIM_APPROVED", "staff-claim", c.id)
    await db.flush()


@router.post("/staff-liabilities/claims/{claim_id}/approve")
async def approve(claim_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.pass")
    await approve_claim(db, ctx, await _claim(db, ctx, claim_id), payload.remark)
    await db.commit()
    return await _one(db, ctx, claim_id)


@router.post("/staff-liabilities/claims/{claim_id}/refuse")
async def refuse(claim_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    c = await _claim(db, ctx, claim_id)
    if c.status != "REQUESTED":
        raise conflict("This claim is not waiting for approval.")
    if c.requested_by != ctx.username:
        ctx.require("payroll.pass")
    c.status, c.decided_by, c.decided_at, c.remark = "REFUSED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "STAFF_CLAIM_REFUSED", "staff-claim", c.id, None, {"reason": payload.reason})
    await db.commit()
    return await _one(db, ctx, claim_id)


async def _claims_waiting(db, ctx, search, ids, skip, limit):
    stmt = _claims(ctx).where(FinStaffClaim.status == "APPROVED", FinStaffClaim.id.notin_(_taken(ctx, "STAFFDUE")))
    if ids is not None:
        stmt = stmt.where(FinStaffClaim.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinStaffClaim.name.ilike(_like(search)), FinStaffClaim.claim_no.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinStaffClaim.decided_at, FinStaffClaim.claim_no), skip, limit)
    return [{"kind": "STAFFDUE", "refId": c.id, "reference": f"{c.claim_no} {c.employee_no}", "payee": c.name, "detail": f"{s.name}: {c.reason}",
             "amount": float(c.amount), "date": c.decided_at.date(), "fund": f, "headId": s.liability_head_id, "functionId": c.function_id,
             "vendor": None, "named": True, "account": c.account_number, "ifsc": c.ifsc} for c, s, f in rows], total


async def _still(db, ctx, item) -> Optional[str]:
    c = await db.scalar(select(FinStaffClaim).where(FinStaffClaim.id == item.ref_id))
    return None if c is not None and c.status == "APPROVED" else f"{item.reference}: the claim is no longer approved."


async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    """What was set aside may not be taken back once claims have used it."""
    v = await db.scalar(select(FinStaffValuation).where(FinStaffValuation.tenant_id == ctx.tenant_id, FinStaffValuation.voucher_id == voucher.id))
    if v is None:
        return None
    scheme = await db.scalar(select(FinStaffScheme).where(FinStaffScheme.id == v.scheme_id))
    left = (await _held(db, ctx.tenant_id, scheme.liability_head_id, v.fund_id) - (v.amount - v.held)
            - await _promised(db, ctx.tenant_id, scheme.id, v.fund_id))
    return f"Claims on {scheme.name.lower()} have been approved or paid from this money. Enter a new valuation instead." if left < 0 else None


WAITING["STAFFDUE"], STILL_PAYABLE["STAFFDUE"] = _claims_waiting, _still
REVERSAL_GUARDS.append(_reversal_guard)
