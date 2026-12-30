"""
Bills (FIN-F11) and the deductions taken from them (FIN-F12). A bill is entered, sent for pre-audit and passed by someone
else. Passing checks the budget, works the bill into the books in one journal voucher (expense, deductions, advance recovered,
what is owed) and holds retention money as a deposit. Payment follows through a payment order.
"""
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import deduction_amount
from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAdvanceRecovery, FinAuditLog, FinBill, FinBillDeduction, FinBillLine, FinCommitment,
    FinDeductionRule, FinDeposit, FinDepositEntry, FinFunction, FinFund, FinHeadMap, FinPayment, FinPaymentItem, FinVendor, FinVoucher,
)
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import BillFigures, BillIn, BillPassIn, BillSetupIn, ReasonBody, RuleIn
from .advances import amounts as advance_amounts
from .budget import billed_against, enforce, shortfalls, year_of
from .common import FinContext, audit, fin_context, get_setting, next_number, set_setting
from .masters import module_balance_heads, spendable_heads
from .vendors import active_vendor, load_vendor, vendor_dict
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS, limit_blocker, new_voucher, post_voucher, submit_voucher

router = APIRouter()
ZERO = Decimal("0.00")
BILL_TYPES = {"WORKS": "Works running-account bill", "SUPPLY": "Supply bill", "LEGAL": "Legal fees", "ENERGY": "Electricity and energy",
              "SCHEME": "Scheme disbursement", "IMPREST": "Imprest recoupment", "OTHER": "Other expense"}
NEEDS_ORDER = {"WORKS": "a work order", "SUPPLY": "a purchase order"}
REMITTABLE = ("INCOME_TAX", "GST_TDS", "LABOUR_CESS")
CATEGORIES = {"INCOME_TAX": "Income tax deducted at source", "GST_TDS": "GST deducted at source", "LABOUR_CESS": "Labour welfare cess",
              "RETENTION": "Retention money", "OTHER": "Other recovery"}
EDITABLE = ("DRAFT", "RETURNED")


# ------------------------------------------------------------------------------------------------
# Deduction rules and bill settings
# ------------------------------------------------------------------------------------------------

def _rule_dict(r: FinDeductionRule, head: FinAccountHead) -> Dict:
    return {"id": r.id, "code": r.code, "name": r.name, "category": r.category, "categoryName": CATEGORIES[r.category], "section": r.section,
            "basis": r.basis, "rate": float(r.rate), "threshold": float(r.threshold),
            "billTypes": [x for x in r.bill_types.split(",") if x], "headId": r.head_id, "accountCode": head.code, "accountName": head.name,
            "isActive": r.is_active}


@router.get("/deduction-rules")
async def list_rules(search: Optional[str] = Query(None), category: Optional[str] = Query(None),
                     active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vendors.view")
    stmt = (select(FinDeductionRule, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinDeductionRule.head_id)
            .where(FinDeductionRule.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinDeductionRule.code.ilike(like), FinDeductionRule.name.ilike(like), FinDeductionRule.section.ilike(like)))
    if category:
        stmt = stmt.where(FinDeductionRule.category == category)
    if active_only:
        stmt = stmt.where(FinDeductionRule.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinDeductionRule.category, FinDeductionRule.code), skip, limit)
    return page([_rule_dict(*r) for r in rows], total, skip, limit)


async def check_rule(db: AsyncSession, ctx: FinContext, payload: RuleIn) -> FinAccountHead:
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.head_id))
    if head is None or not head.is_posting or not head.is_active:
        raise bad_request("Choose the account the deducted money goes to.")
    if payload.category == "RETENTION":
        held = await db.scalar(module_balance_heads(ctx.tenant_id).where(FinHeadMap.account_head_id == head.id).limit(1))
        if head.kind != "DEPOSIT" or held:
            raise bad_request("Retention money is held in a deposit account kept in Finance.")
    elif payload.category in REMITTABLE:
        if head.head_type != "LIABILITY" or head.kind != "PAYABLE":
            raise bad_request("Tax and cess deducted are owed to government: choose a payable account.")
    elif not (head.head_type == "INCOME" or head.kind == "PAYABLE"):
        raise bad_request("Choose an income account or a payable account.")
    bad = [t for t in payload.bill_types if t not in BILL_TYPES]
    if bad:
        raise bad_request(f"'{bad[0]}' is not a kind of bill.")
    return head


async def _save_rule(db: AsyncSession, ctx: FinContext, payload: RuleIn, rule: Optional[FinDeductionRule]) -> Dict:
    head = await check_rule(db, ctx, payload)
    code = payload.code.upper()
    stmt = select(FinDeductionRule.id).where(FinDeductionRule.tenant_id == ctx.tenant_id, FinDeductionRule.code == code)
    if rule:
        stmt = stmt.where(FinDeductionRule.id != rule.id)
    if await db.scalar(stmt):
        raise conflict(f"Deduction code {code} is already used.")
    old = _rule_dict(rule, head) if rule else None
    if rule is None:
        rule = FinDeductionRule(tenant_id=ctx.tenant_id)
        db.add(rule)
    data = payload.model_dump()
    data["code"], data["bill_types"], data["section"] = code, ",".join(payload.bill_types), payload.section or None
    for key, value in data.items():
        setattr(rule, key, value)
    await db.flush()
    audit(db, ctx, "DEDUCTION_RULE", "deduction_rule", rule.id, old, _rule_dict(rule, head))
    await db.commit()
    return _rule_dict(rule, head)


@router.post("/deduction-rules", status_code=201)
async def add_rule(payload: RuleIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.setup")
    return await _save_rule(db, ctx, payload, None)


@router.put("/deduction-rules/{rule_id}")
async def change_rule(rule_id: str, payload: RuleIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """A change applies to bills entered from now on; bills already entered keep what they deducted."""
    ctx.require("bills.setup")
    rule = await db.scalar(select(FinDeductionRule).where(FinDeductionRule.tenant_id == ctx.tenant_id, FinDeductionRule.id == rule_id))
    if rule is None:
        raise not_found("This deduction was not found.")
    return await _save_rule(db, ctx, payload, rule)


async def checklist_for(db: AsyncSession, tenant_id: str, bill_type: str) -> List[str]:
    lists = await get_setting(db, tenant_id, "bills.checklist") or {}
    return list(lists.get("ALL", [])) + list(lists.get(bill_type, []))


@router.get("/bills/setup")
async def bill_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    head_id = await get_setting(db, ctx.tenant_id, "bills.creditorHeadId")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.id == (head_id or "")))
    return {"overspend": await get_setting(db, ctx.tenant_id, "budget.overspend"),
            "creditorHead": {"id": head.id, "code": head.code, "name": head.name} if head else None,
            "checklist": await get_setting(db, ctx.tenant_id, "bills.checklist") or {},
            "billTypes": [{"id": k, "name": v} for k, v in BILL_TYPES.items()]}


@router.put("/bills/setup")
async def save_bill_setup(payload: BillSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.setup")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.creditor_head_id))
    if head is None or head.kind != "PAYABLE" or not head.is_posting or not head.is_active:
        raise bad_request("Choose a payable account for what is owed on passed bills.")
    lists = {}
    for key, items in payload.checklist.items():
        if key != "ALL" and key not in BILL_TYPES:
            raise bad_request(f"'{key}' is not a kind of bill.")
        lists[key] = [i.strip()[:200] for i in items if i.strip()][:30]
    for setting, value in (("budget.overspend", payload.overspend), ("bills.creditorHeadId", head.id), ("bills.checklist", lists)):
        set_setting(db, ctx.tenant_id, setting, value, ctx.username, payload.reason)
        await db.flush()
    audit(db, ctx, "BILL_SETUP", "bill_setup", None, None, {"overspend": payload.overspend, "reason": payload.reason})
    await db.commit()
    return await bill_setup(ctx, db)


# ------------------------------------------------------------------------------------------------
# Working a bill out
# ------------------------------------------------------------------------------------------------

async def work_out(db: AsyncSession, ctx: FinContext, p: BillFigures, exclude_bill: Optional[str] = None, strict: bool = True) -> Dict:
    """Checks the lines, the order and the imprest, and works out deductions, advance recovery and the net amount."""
    vendor = await load_vendor(db, ctx, p.vendor_id)
    if vendor.status == "BLOCKED":
        raise bad_request(f"{vendor.name} is blocked.")
    if not await db.scalar(select(FinFund.id).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == p.fund_id, FinFund.is_active.is_(True))):
        raise bad_request("Choose a fund that is in use.")
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(
        FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id.in_([x.account_head_id for x in p.lines]), spendable_heads(),
        FinAccountHead.is_posting.is_(True), FinAccountHead.is_active.is_(True)))).scalars().all()}
    functions = {f.id: f for f in (await db.execute(select(FinFunction).where(
        FinFunction.tenant_id == ctx.tenant_id, FinFunction.is_active.is_(True)))).scalars().all()}
    wards = set((await db.execute(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id,
                                                        Ward.id.in_([x.ward_id for x in p.lines if x.ward_id] or [""])))).scalars().all())
    gross = ZERO
    for number, line in enumerate(p.lines, start=1):
        if line.account_head_id not in heads:
            raise bad_request(f"Line {number}: a bill is charged to an expenditure or capital account that is in use.")
        if line.function_id not in functions:
            raise bad_request(f"Line {number}: choose a function that is in use.")
        if line.ward_id and line.ward_id not in wards:
            raise bad_request(f"Line {number}: that ward was not found in this city.")
        gross += money(line.amount)
    gst = money(p.gst_amount)
    if gst > gross:
        raise bad_request("The GST cannot be more than the bill.")

    # goods the stores ordered are paid for as the stores accepted them (SRS INV-FR-007)
    from app.api.v1.inv.matching import match_bill
    goods = await match_bill(db, ctx.tenant_id, bill_type=p.bill_type, commitment_id=p.commitment_id, grn_ref=p.grn_ref, gross=money(gross), exclude=exclude_bill, strict=strict)

    commitment = None
    if p.commitment_id:
        commitment = await db.scalar(select(FinCommitment).where(FinCommitment.tenant_id == ctx.tenant_id, FinCommitment.id == p.commitment_id))
        year = await year_of(db, ctx.tenant_id)
        if commitment is None or commitment.status != "OPEN" or commitment.year_id != year.id:
            raise bad_request("Choose an order of this year that is still open.")
        if commitment.vendor_id != vendor.id or commitment.fund_id != p.fund_id:
            raise bad_request(f"Order {commitment.number} is for another payee or fund.")
        if any((x.account_head_id, x.function_id) != (commitment.account_head_id, commitment.function_id) for x in p.lines):
            raise bad_request(f"Every line of this bill goes to the account and function of order {commitment.number}.")
        left = money(commitment.amount - (await billed_against(db, ctx.tenant_id, exclude_bill)).get(commitment.id, ZERO))
        if gross > left:
            raise bad_request(f"Only ₹{max(left, ZERO):,.2f} of order {commitment.number} is left. Record the extra order first.")
    elif p.bill_type in NEEDS_ORDER:
        raise bad_request(f"This kind of bill is paid against {NEEDS_ORDER[p.bill_type]}. Choose it.")

    imprest = None
    if p.bill_type == "IMPREST":
        imprest = await db.scalar(select(FinAdvance).where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.id == (p.imprest_id or "")))
        if imprest is None or imprest.kind != "IMPREST" or imprest.vendor_id != vendor.id or imprest.status != "APPROVED":
            raise bad_request("Choose the imprest this payee holds.")
        held = (await advance_amounts(db, ctx.tenant_id, [imprest.id]))[imprest.id]
        if held["paid"] - held["recovered"] <= 0:
            raise bad_request("That imprest has not been paid out, or is already closed.")
        if gross > imprest.amount:
            raise bad_request(f"A recoupment cannot be more than the imprest of ₹{imprest.amount:,.2f}.")
        if commitment:
            raise bad_request("An imprest recoupment is not paid against an order.")

    # deductions: the rules propose; the preparer may change a figure (and must say why). Only changed figures need sending.
    rules = {r.id: r for r in (await db.execute(select(FinDeductionRule).where(
        FinDeductionRule.tenant_id == ctx.tenant_id, FinDeductionRule.is_active.is_(True)))).scalars().all()}
    proposed: Dict[str, Dict] = {}
    for rule in rules.values():
        types = [x for x in rule.bill_types.split(",") if x]
        applies = ((rule.category == "INCOME_TAX" and rule.id == vendor.tds_rule_id) or (rule.category == "GST_TDS" and vendor.gst_tds)
                   or (rule.category in ("LABOUR_CESS", "RETENTION") and (not types or p.bill_type in types)))
        if not applies or p.bill_type == "IMPREST":
            continue
        base = gross if rule.basis == "GROSS" else money(gross - gst)
        computed = deduction_amount(rule.rate, base, commitment.amount if commitment else base, rule.threshold)
        if computed > 0:
            proposed[rule.id] = {"rule": rule, "base": base, "computed": computed, "amount": computed}
    if goods and goods["ruleId"] in rules:  # the penalty for goods that came late
        proposed[goods["ruleId"]] = {"rule": rules[goods["ruleId"]], "base": goods["accepted"], "computed": goods["penalty"], "amount": goods["penalty"]}
    changed = False
    if p.deductions is not None:
        given = {}
        for d in p.deductions:
            rule = rules.get(d.rule_id)
            if rule is None or d.rule_id in given:
                raise bad_request("Each deduction is chosen once, from those in use.")
            base = gross if rule.basis == "GROSS" else money(gross - gst)
            computed = proposed.get(d.rule_id, {}).get("computed", ZERO)
            given[d.rule_id] = {"rule": rule, "base": base, "computed": computed, "amount": money(d.amount)}
        for rule_id, item in proposed.items():
            given.setdefault(rule_id, item)  # not mentioned: as the rules work it out
        changed = any(x["amount"] != x["computed"] for x in given.values())
        proposed = given
    deductions = sorted(proposed.values(), key=lambda x: (x["rule"].category, x["rule"].code))

    # advances the payee owes come back out of the bill
    open_advances = (await db.execute(select(FinAdvance).where(
        FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.vendor_id == vendor.id, FinAdvance.fund_id == p.fund_id,
        FinAdvance.status == "APPROVED").order_by(FinAdvance.created_at))).scalars().all()
    figures = await advance_amounts(db, ctx.tenant_id, [a.id for a in open_advances], exclude_bill)
    asked = None if p.recoveries is None else {r.advance_id: money(r.amount) for r in p.recoveries}
    recoveries, room = [], gross - sum((d["amount"] for d in deductions), ZERO)
    for a in open_advances:
        free = money(figures[a.id]["paid"] - figures[a.id]["recovered"] - figures[a.id]["waiting"])
        if free <= 0 or p.bill_type == "IMPREST":
            continue
        suggested = min(free, money(gross * a.recovery_percent / Decimal("100")), max(room, ZERO))
        room -= suggested
        amount = suggested if asked is None else asked.get(a.id, suggested)
        if amount > free:
            raise bad_request(f"Only ₹{free:,.2f} of advance {a.number} is still to come back.")
        changed = changed or amount < suggested
        recoveries.append({"advance": a, "free": free, "suggested": suggested, "amount": amount})
    if asked and set(k for k, v in asked.items() if v > 0) - {r["advance"].id for r in recoveries}:
        raise bad_request("One of the advances chosen cannot be recovered from this bill.")

    deducted = sum((d["amount"] for d in deductions), ZERO)
    recovered = sum((r["amount"] for r in recoveries), ZERO)
    net = money(gross - deducted - recovered)
    if net < 0:
        raise bad_request("The deductions and recoveries are more than the bill.")
    return {"vendor": vendor, "commitment": commitment, "imprest": imprest, "gross": money(gross), "gst": gst, "deductions": deductions,
            "recoveries": recoveries, "deducted": money(deducted), "recovered": money(recovered), "net": net, "changed": changed, "goods": goods}


def _wanted(fund_id: str, lines, commitment_id: Optional[str]) -> Dict:
    """What a bill takes from the budget. A bill against an order takes nothing new: the order already set it aside."""
    out: Dict = {}
    if commitment_id:
        return out
    for x in lines:
        key = (fund_id, x.account_head_id, x.function_id)
        out[key] = out.get(key, ZERO) + money(x.amount)
    return out


def _deduction_view(d: Dict) -> Dict:
    r = d["rule"]
    return {"ruleId": r.id, "code": r.code, "name": r.name, "category": r.category, "rate": float(r.rate), "base": float(d["base"]),
            "computed": float(d["computed"]), "amount": float(d["amount"])}


@router.post("/bills/preview")
async def preview_bill(payload: BillFigures, bill_id: Optional[str] = Query(None, alias="billId"),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """What the rules would deduct and recover, what would be paid, and how the budget stands."""
    ctx.require("bills.prepare")
    w = await work_out(db, ctx, payload, bill_id, strict=False)
    wanted = _wanted(payload.fund_id, payload.lines, payload.commitment_id)
    mode = await get_setting(db, ctx.tenant_id, "budget.overspend")
    return {"gross": float(w["gross"]), "net": float(w["net"]), "deducted": float(w["deducted"]), "recovered": float(w["recovered"]),
            "deductions": [_deduction_view(d) for d in w["deductions"]],
            "recoveries": [{"advanceId": r["advance"].id, "number": r["advance"].number, "free": float(r["free"]),
                            "suggested": float(r["suggested"]), "amount": float(r["amount"])} for r in w["recoveries"]],
            "changed": w["changed"], "overspend": mode,
            "budget": await shortfalls(db, ctx, wanted, bill_id) if mode != "OFF" and wanted else [],
            "order": w["commitment"].number if w["commitment"] else None, "goods": w["goods"],
            "checklist": await checklist_for(db, ctx.tenant_id, payload.bill_type)}


# ------------------------------------------------------------------------------------------------
# Reading bills
# ------------------------------------------------------------------------------------------------

async def payment_state(db: AsyncSession, tenant_id: str, bill_ids) -> Dict[str, Dict]:
    """bill id -> the payment order that has or had it."""
    if not bill_ids:
        return {}
    rows = (await db.execute(select(FinPaymentItem, FinPayment).join(FinPayment, FinPayment.id == FinPaymentItem.payment_id)
                             .where(FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind == "BILL", FinPaymentItem.ref_id.in_(bill_ids))
                             .order_by(FinPayment.prepared_at))).all()
    out: Dict[str, Dict] = {}
    for item, payment in rows:
        if item.status in ("PAID", "PENDING") or item.ref_id not in out:
            out[item.ref_id] = {"id": payment.id, "number": payment.payment_no, "item": item.status, "status": payment.status,
                                "utr": item.utr, "paidOn": item.paid_on, "failureReason": item.failure_reason}
    return out


def _payment_status(bill: FinBill, payment: Optional[Dict]) -> str:
    if bill.status != "PASSED":
        return "NOT_DUE"
    if bill.net == 0:
        return "SETTLED"
    if payment and payment["item"] == "PAID":
        return "PAID"
    if payment and payment["item"] == "PENDING":
        return "IN_PAYMENT"
    return "TO_PAY"


def _row(bill: FinBill, vendor: FinVendor, fund: FinFund, payment: Optional[Dict]) -> Dict:
    return {"id": bill.id, "billNo": bill.bill_no, "billType": bill.bill_type, "typeName": BILL_TYPES[bill.bill_type], "vendorId": vendor.id,
            "vendorName": vendor.name, "fundId": fund.id, "fundCode": fund.code, "invoiceNo": bill.invoice_no, "invoiceDate": bill.invoice_date,
            "receivedDate": bill.received_date, "narration": bill.narration, "gross": float(bill.gross), "net": float(bill.net),
            "status": bill.status, "paymentStatus": _payment_status(bill, payment), "preparedBy": bill.prepared_by,
            "daysWaiting": (today() - bill.received_date).days}


def _mine_only(ctx: FinContext, stmt):
    """A department sees the bills it sent; the accounts section sees them all."""
    return stmt if ctx.can("bills.viewAll") else stmt.where(FinBill.prepared_by == ctx.username)


@router.get("/bills")
async def list_bills(search: Optional[str] = Query(None), status: Optional[str] = Query(None), bill_type: Optional[str] = Query(None, alias="type"),
                     vendor_id: Optional[str] = Query(None, alias="vendorId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    stmt = _mine_only(ctx, select(FinBill, FinVendor, FinFund).join(FinVendor, FinVendor.id == FinBill.vendor_id)
                      .join(FinFund, FinFund.id == FinBill.fund_id).where(FinBill.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBill.bill_no.ilike(like), FinBill.invoice_no.ilike(like), FinBill.narration.ilike(like), FinVendor.name.ilike(like)))
    if status == "TO_PAY":
        taken = select(FinPaymentItem.ref_id).where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "BILL",
                                                    FinPaymentItem.status.in_(("PENDING", "PAID")))
        stmt = stmt.where(FinBill.status == "PASSED", FinBill.net > 0, FinBill.id.notin_(taken))
    elif status:
        stmt = stmt.where(FinBill.status == status)
    else:
        stmt = stmt.where(FinBill.status != "CANCELLED")
    if bill_type:
        stmt = stmt.where(FinBill.bill_type == bill_type)
    if vendor_id:
        stmt = stmt.where(FinBill.vendor_id == vendor_id)
    rows, total = await paginate(db, stmt.order_by(FinBill.prepared_at.desc()), skip, limit)
    payments = await payment_state(db, ctx.tenant_id, [r[0].id for r in rows])
    return page([_row(b, v, f, payments.get(b.id)) for b, v, f in rows], total, skip, limit)


async def _bill(db: AsyncSession, ctx: FinContext, bill_id: str, lock: bool = False) -> FinBill:
    stmt = _mine_only(ctx, select(FinBill).where(FinBill.tenant_id == ctx.tenant_id, FinBill.id == bill_id))
    if lock:
        stmt = stmt.with_for_update()
    bill = await db.scalar(stmt)
    if bill is None:
        raise not_found("This bill was not found.")
    return bill


def _may_edit(ctx: FinContext, bill: FinBill) -> bool:
    return bill.status in EDITABLE and ctx.can("bills.prepare") and (bill.prepared_by == ctx.username or ctx.can("bills.pass"))


async def _pass_blocker(db: AsyncSession, ctx: FinContext, bill: FinBill) -> Optional[str]:
    if bill.status != "SUBMITTED" or not ctx.can("bills.pass"):
        return None
    if bill.prepared_by == ctx.username:
        return "You entered this bill, so someone else must pass it."
    return await limit_blocker(db, ctx, bill.gross, "bill")


async def detail(db: AsyncSession, ctx: FinContext, bill: FinBill) -> Dict:
    vendor = await db.scalar(select(FinVendor).where(FinVendor.id == bill.vendor_id))
    fund = await db.scalar(select(FinFund).where(FinFund.id == bill.fund_id))
    payment = (await payment_state(db, ctx.tenant_id, [bill.id])).get(bill.id)
    lines = (await db.execute(
        select(FinBillLine, FinAccountHead, FinFunction, Ward.ward_number, Ward.ward_name)
        .join(FinAccountHead, FinAccountHead.id == FinBillLine.account_head_id).join(FinFunction, FinFunction.id == FinBillLine.function_id)
        .outerjoin(Ward, Ward.id == FinBillLine.ward_id).where(FinBillLine.bill_id == bill.id).order_by(FinBillLine.line_no))).all()
    deductions = (await db.execute(select(FinBillDeduction, FinDeductionRule).join(FinDeductionRule, FinDeductionRule.id == FinBillDeduction.rule_id)
                                   .where(FinBillDeduction.bill_id == bill.id).order_by(FinDeductionRule.category))).all()
    recoveries = (await db.execute(select(FinAdvanceRecovery, FinAdvance).join(FinAdvance, FinAdvance.id == FinAdvanceRecovery.advance_id)
                                   .where(FinAdvanceRecovery.bill_id == bill.id))).all()
    commitment = await db.scalar(select(FinCommitment).where(FinCommitment.id == (bill.commitment_id or "")))
    voucher = await db.scalar(select(FinVoucher).where(FinVoucher.id == (bill.voucher_id or "")))
    history = (await db.execute(select(FinAuditLog).where(FinAuditLog.tenant_id == ctx.tenant_id, FinAuditLog.entity_type == "bill",
                                                          FinAuditLog.entity_id == bill.id).order_by(FinAuditLog.created_at))).scalars().all()
    blocker = await _pass_blocker(db, ctx, bill)
    budget, over = [], False
    if bill.status == "SUBMITTED" and ctx.can("bills.pass"):
        wanted = _wanted(bill.fund_id, [r[0] for r in lines], bill.commitment_id)
        if wanted and await get_setting(db, ctx.tenant_id, "budget.overspend") != "OFF":
            budget = await shortfalls(db, ctx, wanted, bill.id)
            over = any(b["short"] > 0 for b in budget)
            if over and blocker is None and not ctx.can("budget.override"):
                blocker = "This bill is beyond the budget. Only the commissioner can pass it."
    return {**_row(bill, vendor, fund, payment), "vendor": vendor_dict(vendor), "grnRef": bill.grn_ref, "documentRef": bill.document_ref,
            "commitmentId": bill.commitment_id, "imprestId": bill.imprest_id,
            "order": {"number": commitment.number, "reference": commitment.reference, "amount": float(commitment.amount)} if commitment else None,
            "fundName": fund.name, "gstAmount": float(bill.gst_amount), "deducted": float(bill.deductions_total), "recovered": float(bill.recovery_total),
            "lines": [{"accountHeadId": h.id, "accountCode": h.code, "accountName": h.name, "functionId": f.id, "functionName": f.name,
                       "wardId": x.ward_id, "wardLabel": f"Ward {n} - {w}" if n is not None else None, "amount": float(x.amount),
                       "description": x.description} for x, h, f, n, w in lines],
            "deductions": [{"ruleId": r.id, "code": r.code, "name": r.name, "category": d.category, "rate": float(d.rate), "base": float(d.base),
                            "computed": float(d.computed), "amount": float(d.amount)} for d, r in deductions],
            "recoveries": [{"advanceId": a.id, "number": a.number, "amount": float(x.amount)} for x, a in recoveries],
            "adjustReason": bill.adjust_reason, "overBudgetReason": bill.over_budget_reason, "returnReason": bill.return_reason,
            "checklist": await checklist_for(db, ctx.tenant_id, bill.bill_type), "confirmed": loads(bill.checklist_json, []),
            "preparedAt": bill.prepared_at, "submittedAt": bill.submitted_at, "passedBy": bill.passed_by, "passedAt": bill.passed_at,
            "voucher": {"id": voucher.id, "number": voucher.voucher_no or voucher.draft_no, "reversed": bool(voucher.reversed_by_id)} if voucher else None,
            "payment": payment, "budget": budget, "overBudget": over,
            "history": [{"action": h.action, "by": h.actor, "at": h.created_at, "detail": loads(h.new_json)} for h in history],
            "blocker": blocker,
            "can": {"edit": _may_edit(ctx, bill), "submit": _may_edit(ctx, bill), "discard": _may_edit(ctx, bill),
                    "pass": bill.status == "SUBMITTED" and ctx.can("bills.pass") and blocker is None,
                    "return": bill.status == "SUBMITTED" and ctx.can("bills.pass") and bill.prepared_by != ctx.username}}


@router.get("/bills/goods")
async def goods_to_pay(commitment_id: str = Query(..., alias="commitmentId"), bill_id: Optional[str] = Query(None, alias="billId"), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """What the stores have accepted on an order and no other bill pays for. `order` is empty when the stores did not place it."""
    from app.api.v1.inv.matching import to_pay
    ctx.require("bills.view")
    return await to_pay(db, ctx.tenant_id, commitment_id, bill_id)


@router.get("/bills/{bill_id}")
async def get_bill(bill_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bills.view")
    return await detail(db, ctx, await _bill(db, ctx, bill_id))


# ------------------------------------------------------------------------------------------------
# Entering, sending, passing
# ------------------------------------------------------------------------------------------------

async def _store(db: AsyncSession, ctx: FinContext, bill: Optional[FinBill], p: BillIn) -> FinBill:
    if p.received_date > today() or p.invoice_date > p.received_date:
        raise bad_request("The invoice is dated on or before the day it was received, and that is no later than today.")
    own = bill.id if bill else None
    from app.api.v1.inv.matching import hold_receipts
    await hold_receipts(db, ctx.tenant_id, p.grn_ref)
    w = await work_out(db, ctx, p, own)
    if w["changed"] and not (p.adjust_reason or "").strip():
        raise bad_request("A deduction or recovery differs from what the rules work out. Say why.")
    if p.bill_type == "SUPPLY" and not (p.grn_ref or "").strip():
        raise bad_request("Give the goods received note: supplies are paid for once they have arrived.")
    stmt = select(FinBill.bill_no).where(FinBill.tenant_id == ctx.tenant_id, FinBill.vendor_id == p.vendor_id,
                                         func.lower(FinBill.invoice_no) == p.invoice_no.lower(), FinBill.status != "CANCELLED")
    if own:
        stmt = stmt.where(FinBill.id != own)
    twin = await db.scalar(stmt.limit(1))
    if twin:
        raise conflict(f"Invoice {p.invoice_no} of this payee is already entered as bill {twin}.")
    if bill is None:
        year = await year_of(db, ctx.tenant_id)
        number = await next_number(db, ctx.tenant_id, f"bill:{year.code}")
        bill = FinBill(tenant_id=ctx.tenant_id, bill_no=f"BILL/{year.code}/{number:05d}", prepared_by=ctx.username)
        db.add(bill)
    else:
        for table in (FinBillLine, FinBillDeduction):
            await db.execute(delete(table).where(table.bill_id == bill.id))
        await db.execute(delete(FinAdvanceRecovery).where(FinAdvanceRecovery.bill_id == bill.id))
    for key in ("bill_type", "vendor_id", "fund_id", "invoice_no", "invoice_date", "received_date", "narration"):
        setattr(bill, key, getattr(p, key))
    bill.commitment_id, bill.imprest_id = p.commitment_id or None, w["imprest"].id if w["imprest"] else None
    bill.grn_ref, bill.document_ref = p.grn_ref or None, p.document_ref or None
    bill.gross, bill.gst_amount, bill.deductions_total, bill.recovery_total, bill.net = w["gross"], w["gst"], w["deducted"], w["recovered"], w["net"]
    bill.adjust_reason = (p.adjust_reason or "").strip() or None if w["changed"] else None
    bill.over_budget_reason, bill.status = (p.over_budget_reason or "").strip() or None, "DRAFT"
    await db.flush()
    for number, line in enumerate(p.lines, start=1):
        db.add(FinBillLine(tenant_id=ctx.tenant_id, bill_id=bill.id, line_no=number, account_head_id=line.account_head_id,
                           function_id=line.function_id, ward_id=line.ward_id or None, amount=money(line.amount), description=line.description))
    for d in w["deductions"]:
        db.add(FinBillDeduction(tenant_id=ctx.tenant_id, bill_id=bill.id, rule_id=d["rule"].id, category=d["rule"].category, base=d["base"],
                                rate=d["rule"].rate, computed=d["computed"], amount=d["amount"], head_id=d["rule"].head_id))
    for r in w["recoveries"]:
        if r["amount"] > 0 or r["amount"] != r["suggested"]:  # a recovery set to nothing is remembered as that
            db.add(FinAdvanceRecovery(tenant_id=ctx.tenant_id, advance_id=r["advance"].id, bill_id=bill.id, amount=r["amount"],
                                      created_by=ctx.username))
    await db.flush()
    return bill


async def _stored(db: AsyncSession, bill: FinBill):
    """The saved bill as the figures it was worked out from, to check it again before it moves on."""
    lines = (await db.execute(select(FinBillLine).where(FinBillLine.bill_id == bill.id).order_by(FinBillLine.line_no))).scalars().all()
    deductions = (await db.execute(select(FinBillDeduction).where(FinBillDeduction.bill_id == bill.id))).scalars().all()
    recoveries = (await db.execute(select(FinAdvanceRecovery).where(FinAdvanceRecovery.bill_id == bill.id))).scalars().all()
    figures = BillFigures(bill_type=bill.bill_type, vendor_id=bill.vendor_id, commitment_id=bill.commitment_id, imprest_id=bill.imprest_id,
                          fund_id=bill.fund_id, gst_amount=bill.gst_amount, grn_ref=bill.grn_ref,
                          lines=[{"account_head_id": x.account_head_id, "function_id": x.function_id, "ward_id": x.ward_id, "amount": x.amount}
                                 for x in lines],
                          deductions=[{"rule_id": d.rule_id, "amount": d.amount} for d in deductions],
                          recoveries=[{"advance_id": r.advance_id, "amount": r.amount} for r in recoveries])
    return figures, lines, deductions, recoveries


async def submit_bill(db: AsyncSession, ctx: FinContext, bill: FinBill) -> None:
    if bill.status not in EDITABLE:
        raise conflict("Only a draft or a returned bill can be sent for pre-audit.")
    await active_vendor(db, ctx, bill.vendor_id)
    figures, lines, _, _ = await _stored(db, bill)
    await work_out(db, ctx, figures, bill.id)
    await enforce(db, ctx, _wanted(bill.fund_id, lines, bill.commitment_id), bill.over_budget_reason, deciding=False, exclude_bill=bill.id)
    bill.status, bill.submitted_at, bill.return_reason = "SUBMITTED", utcnow(), None
    audit(db, ctx, "BILL_SENT", "bill", bill.id)
    await db.flush()


async def pass_bill(db: AsyncSession, ctx: FinContext, bill: FinBill, confirmed: List[str], remark: Optional[str] = None) -> FinVoucher:
    """Pre-audit done: the bill goes into the books."""
    if bill.status != "SUBMITTED":
        raise conflict("This bill is not waiting to be passed.")
    blocker = await _pass_blocker(db, ctx, bill)
    if blocker:
        raise forbidden(blocker)
    vendor = await active_vendor(db, ctx, bill.vendor_id)
    required = await checklist_for(db, ctx.tenant_id, bill.bill_type)
    missing = [item for item in required if item not in confirmed]
    if missing:
        raise bad_request(f"Confirm every pre-audit point before passing. Not yet confirmed: {missing[0]}")
    creditor = await get_setting(db, ctx.tenant_id, "bills.creditorHeadId")
    if not creditor:
        raise bad_request("Choose the account for amounts owed on bills first, under Setup, Bills and deductions.")
    figures, lines, deductions, recoveries = await _stored(db, bill)
    await work_out(db, ctx, figures, bill.id)
    over = await enforce(db, ctx, _wanted(bill.fund_id, lines, bill.commitment_id), bill.over_budget_reason, deciding=True,
                         exclude_bill=bill.id)
    first = lines[0].function_id
    entries = [{"account_head_id": x.account_head_id, "function_id": x.function_id, "ward_id": x.ward_id, "debit": x.amount, "credit": ZERO,
                "narration": x.description} for x in lines]

    def credit(head_id: str, function_id: str, amount, note: str) -> None:
        if amount > 0:
            entries.append({"account_head_id": head_id, "function_id": function_id, "ward_id": None, "debit": ZERO, "credit": amount,
                            "narration": note})

    rules = {r.id: r for r in (await db.execute(select(FinDeductionRule).where(FinDeductionRule.tenant_id == ctx.tenant_id))).scalars().all()}
    for d in deductions:
        credit(d.head_id, first, d.amount, rules[d.rule_id].name)
    for r in recoveries:
        advance = await db.scalar(select(FinAdvance).where(FinAdvance.id == r.advance_id))
        credit(advance.head_id, advance.function_id, r.amount, f"Advance {advance.number} recovered")
    credit(creditor, first, bill.net, f"Owed to {vendor.name}")
    voucher = await new_voucher(db, ctx, voucher_type="JOURNAL", fund_id=bill.fund_id, voucher_date=today(),
                                narration=f"Bill {bill.bill_no} of {vendor.name}: {bill.narration}", reference=bill.invoice_no,
                                source_module="BILL", source_key=f"BILL:{bill.id}", lines=entries)
    voucher.prepared_by = bill.prepared_by  # the passer approves what another person entered
    await submit_voucher(db, ctx, voucher)
    await post_voucher(db, ctx, voucher, remark)
    for r in recoveries:
        r.voucher_id = voucher.id
    for d in deductions:
        if d.category == "RETENTION" and d.amount > 0:
            db.add(FinDeposit(tenant_id=ctx.tenant_id, deposit_no=f"DEP-{await next_number(db, ctx.tenant_id, 'deposit'):06d}", kind="RETENTION",
                              party_name=vendor.name, purpose=f"Retention money from bill {bill.bill_no}", reference=bill.bill_no,
                              amount=d.amount, received_on=voucher.voucher_date, liability_head_id=d.head_id, receipt_voucher_id=voucher.id,
                              created_by=ctx.username))
    bill.status, bill.passed_by, bill.passed_at, bill.voucher_id, bill.creditor_head_id = "PASSED", ctx.username, utcnow(), voucher.id, creditor
    bill.checklist_json = dumps(required)
    audit(db, ctx, "BILL_PASSED", "bill", bill.id, None, {"voucherNo": voucher.voucher_no, "net": float(bill.net), "beyondBudget": over,
                                                         "remark": remark})
    await db.flush()
    return voucher


@router.post("/bills", status_code=201)
async def enter_bill(payload: BillIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.prepare")
    bill = await _store(db, ctx, None, payload)
    audit(db, ctx, "BILL_ENTERED", "bill", bill.id, None, {"billNo": bill.bill_no, "gross": float(bill.gross)})
    if payload.submit:
        await submit_bill(db, ctx, bill)
    await db.commit()
    return await detail(db, ctx, bill)


@router.put("/bills/{bill_id}")
async def change_bill(bill_id: str, payload: BillIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.prepare")
    bill = await _bill(db, ctx, bill_id, lock=True)
    if not _may_edit(ctx, bill):
        raise conflict("Only a draft or returned bill can be changed, by the person who entered it or whoever passes bills.")
    await _store(db, ctx, bill, payload)
    audit(db, ctx, "BILL_CHANGED", "bill", bill.id, None, {"gross": float(bill.gross)})
    if payload.submit:
        await submit_bill(db, ctx, bill)
    await db.commit()
    return await detail(db, ctx, bill)


@router.post("/bills/{bill_id}/submit")
async def send_bill(bill_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.prepare")
    bill = await _bill(db, ctx, bill_id, lock=True)
    if bill.status in EDITABLE and not _may_edit(ctx, bill):
        raise forbidden("Only the person who entered this bill, or whoever passes bills, can send it.")
    await submit_bill(db, ctx, bill)
    await db.commit()
    return await detail(db, ctx, bill)


@router.post("/bills/{bill_id}/pass")
async def approve_bill(bill_id: str, payload: BillPassIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.pass")
    bill = await _bill(db, ctx, bill_id, lock=True)
    await pass_bill(db, ctx, bill, payload.confirmed, payload.remark)
    await db.commit()
    return await detail(db, ctx, bill)


@router.post("/bills/{bill_id}/return")
async def return_bill(bill_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.pass")
    bill = await _bill(db, ctx, bill_id, lock=True)
    if bill.status != "SUBMITTED":
        raise conflict("This bill is not waiting to be passed.")
    if bill.prepared_by == ctx.username:
        raise forbidden("You entered this bill, so someone else must decide it.")
    bill.status, bill.return_reason = "RETURNED", payload.reason
    audit(db, ctx, "BILL_RETURNED", "bill", bill.id, None, {"reason": payload.reason})
    await db.commit()
    return await detail(db, ctx, bill)


@router.post("/bills/{bill_id}/discard")
async def discard_bill(bill_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bills.prepare")
    bill = await _bill(db, ctx, bill_id, lock=True)
    if not _may_edit(ctx, bill):
        raise conflict("Only a draft or returned bill can be discarded. A passed bill is undone by reversing its voucher.")
    bill.status = "CANCELLED"
    audit(db, ctx, "BILL_DISCARDED", "bill", bill.id)
    await db.commit()
    return await detail(db, ctx, bill)


# ------------------------------------------------------------------------------------------------
# A passed bill is undone by reversing its voucher
# ------------------------------------------------------------------------------------------------

async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    if voucher.source_module != "BILL":
        return None
    bill = await db.scalar(select(FinBill).where(FinBill.tenant_id == ctx.tenant_id, FinBill.voucher_id == voucher.id))
    if bill is None:
        return None
    live = ("PENDING", "PAID")
    if await db.scalar(select(FinPaymentItem.id).where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "BILL",
                                                       FinPaymentItem.ref_id == bill.id, FinPaymentItem.status.in_(live)).limit(1)):
        return f"Bill {bill.bill_no} is paid or on a payment order. Cancel the payment or reverse it first."
    mine = select(FinBillDeduction.id).where(FinBillDeduction.bill_id == bill.id)
    if await db.scalar(select(FinPaymentItem.id).where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "DEDUCTION",
                                                       FinPaymentItem.ref_id.in_(mine), FinPaymentItem.status.in_(live)).limit(1)):
        return f"Tax deducted from bill {bill.bill_no} has been remitted or is on a payment order."
    released = await db.scalar(
        select(FinDepositEntry.id).join(FinDeposit, FinDeposit.id == FinDepositEntry.deposit_id)
        .join(FinVoucher, FinVoucher.id == FinDepositEntry.voucher_id)
        .where(FinDeposit.receipt_voucher_id == voucher.id, FinVoucher.status != "DISCARDED", FinVoucher.reversed_by_id.is_(None)).limit(1))
    if released:
        return f"Retention money of bill {bill.bill_no} has been released. Undo that first."
    return None


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if not voucher.reversal_of_id:
        return
    original = await db.scalar(select(FinVoucher).where(FinVoucher.id == voucher.reversal_of_id))
    if original is None or original.source_module != "BILL":
        return
    reason = await _reversal_guard(db, ctx, original)
    if reason:  # something was paid while the reversal waited
        raise conflict(reason)
    bill = await db.scalar(select(FinBill).where(FinBill.tenant_id == ctx.tenant_id, FinBill.voucher_id == original.id))
    if bill is not None:
        bill.status = "CANCELLED"
        audit(db, ctx, "BILL_CANCELLED", "bill", bill.id, None, {"reversedBy": voucher.voucher_no})


REVERSAL_GUARDS.append(_reversal_guard)
POSTED_HOOKS.append(_on_posted)
