"""
Money reaching the bank (FIN-F02 banks, F08 realisation, F10 remittance): the city's bank accounts; verified day-end closings of
Property Tax and Water banked and then confirmed by a second person; online collections settled by the gateway; and which
receipts' money has really arrived (I-24).
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBankAccount, FinFund, FinRealisation, FinRemittanceBank, FinSettlement, FinSourceLink, FinVoucher,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import BankAccountIn, BankDepositIn, DepositConfirmIn, SettlementIn
from .common import FinContext, audit, fin_context
from .posting import begin_date, head_map, module_setup, run_postings
from .sources import Module, close_ids_of, module_of
from .vouchers import POSTED_HOOKS, new_voucher, submit_voucher

router = APIRouter()
ZERO = Decimal("0.00")


def _mask(number: str) -> str:
    return f"····{number[-4:]}" if len(number) > 4 else number


def bank_dict(b: FinBankAccount, head: FinAccountHead, fund: FinFund) -> Dict:
    return {"id": b.id, "bankName": b.bank_name, "branch": b.branch, "accountNumber": _mask(b.account_number), "ifsc": b.ifsc,
            "accountHeadId": b.account_head_id, "accountCode": head.code, "accountName": head.name, "fundId": b.fund_id, "fundName": fund.name,
            "isActive": b.is_active, "label": f"{b.bank_name} {_mask(b.account_number)} · {head.name}"}


async def _bank(db: AsyncSession, ctx: FinContext, bank_id: str, active: bool = True) -> FinBankAccount:
    b = await db.scalar(select(FinBankAccount).where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id == bank_id))
    if b is None or (active and not b.is_active):
        raise bad_request("Choose a bank account that is in use.")
    return b


# ------------------------------------------------------------------------------------------------
# Bank accounts
# ------------------------------------------------------------------------------------------------

@router.get("/bank-accounts")
async def list_bank_accounts(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"),
                             skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                             ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    stmt = (select(FinBankAccount, FinAccountHead, FinFund).join(FinAccountHead, FinAccountHead.id == FinBankAccount.account_head_id)
            .join(FinFund, FinFund.id == FinBankAccount.fund_id).where(FinBankAccount.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBankAccount.bank_name.ilike(like), FinBankAccount.branch.ilike(like), FinAccountHead.name.ilike(like),
                              FinBankAccount.ifsc.ilike(like), FinBankAccount.account_number.ilike(like)))
    if active_only:
        stmt = stmt.where(FinBankAccount.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinAccountHead.code), skip, limit)
    return page([bank_dict(b, h, f) for b, h, f in rows], total, skip, limit)


async def _check_bank(db: AsyncSession, ctx: FinContext, payload: BankAccountIn, own_id: Optional[str]):
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.account_head_id))
    if head is None or head.kind != "BANK" or not head.is_active or not head.is_posting:
        raise bad_request("Choose a ledger account marked as a bank account in the chart.")
    fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == payload.fund_id))
    if fund is None:
        raise bad_request("Choose a fund.")
    clash = await db.scalar(select(FinBankAccount.id).where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id != (own_id or ""),
                                                            or_(FinBankAccount.account_head_id == head.id,
                                                                (FinBankAccount.ifsc == payload.ifsc) & (FinBankAccount.account_number == payload.account_number))))
    if clash:
        raise conflict("That ledger account or bank account number is already registered.")
    return head, fund


@router.post("/bank-accounts", status_code=201)
async def add_bank_account(payload: BankAccountIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bankaccounts.manage")
    head, fund = await _check_bank(db, ctx, payload, None)
    b = FinBankAccount(tenant_id=ctx.tenant_id, **payload.model_dump())
    db.add(b)
    await db.flush()
    audit(db, ctx, "BANK_ACCOUNT_ADDED", "bank", b.id, None, {"bank": b.bank_name, "account": _mask(b.account_number)})
    await db.commit()
    return bank_dict(b, head, fund)


@router.put("/bank-accounts/{bank_id}")
async def change_bank_account(bank_id: str, payload: BankAccountIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bankaccounts.manage")
    b = await _bank(db, ctx, bank_id, active=False)
    head, fund = await _check_bank(db, ctx, payload, bank_id)
    if payload.account_head_id != b.account_head_id and await db.scalar(
            select(FinRealisation.id).where(FinRealisation.tenant_id == ctx.tenant_id, FinRealisation.bank_head_id == b.account_head_id).limit(1)):
        raise conflict("Money has been received into this account, so its ledger account cannot change.")
    before = {"bank": b.bank_name, "account": _mask(b.account_number), "active": b.is_active}
    for key, value in payload.model_dump().items():
        setattr(b, key, value)
    audit(db, ctx, "BANK_ACCOUNT_CHANGED", "bank", b.id, before, {"bank": b.bank_name, "account": _mask(b.account_number), "active": b.is_active})
    await db.commit()
    return bank_dict(b, head, fund)


# ------------------------------------------------------------------------------------------------
# Day-end closings to the bank
# ------------------------------------------------------------------------------------------------

async def _close_dict(db: AsyncSession, ctx: FinContext, module: Module, c) -> Dict:
    receipts = await module.receipts_of_closes(db, ctx.tenant_id, [c.id])
    cheques = sum((money(r.amount) for r in receipts if r.payment_mode in ("CHEQUE", "DD")), ZERO)
    online = sum((money(r.amount) for r in receipts if r.payment_mode not in ("CASH", "CHEQUE", "DD")), ZERO)
    return {"id": c.id, "module": module.code, "collector": c.collector, "closeDate": c.close_date, "receiptCount": c.receipt_count,
            "cash": float(c.received_cash or 0), "cheques": float(cheques), "online": float(online),
            "cashShort": float(money((c.received_cash or 0) - c.system_cash))}


@router.get("/banking/closes")
async def closes_to_bank(module: str = Query(...), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                         limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Day-end closings the cashier has counted that are not yet banked."""
    ctx.require("banking.view")
    m = module_of(module)
    D = m.day_close
    stmt = select(D).where(D.tenant_id == ctx.tenant_id, D.status == "VERIFIED", D.remittance_id.is_(None))
    if search and search.strip():
        stmt = stmt.where(D.collector.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(D.close_date), skip, limit)
    waiting = await db.scalar(select(func.count(D.id)).where(D.tenant_id == ctx.tenant_id, D.status != "VERIFIED")) or 0
    return {**page([await _close_dict(db, ctx, m, c) for (c,) in rows], total, skip, limit), "notYetCounted": waiting}


async def _deposit_dict(db: AsyncSession, ctx: FinContext, m: Module, r) -> Dict:
    link = await db.scalar(select(FinSourceLink).where(FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.source_type == m.remit_type,
                                                       FinSourceLink.source_id == r.id))
    voucher = await db.scalar(select(FinVoucher).where(FinVoucher.id == link.voucher_id)) if link and link.voucher_id else None
    return {"id": r.id, "module": m.code, "remittanceNo": r.remittance_no, "challanNo": r.challan_no, "bankName": r.bank_name,
            "depositDate": r.deposit_date, "cash": float(r.deposited_cash), "instruments": float(r.deposited_instruments),
            "total": float(money(r.deposited_cash + r.deposited_instruments)), "variance": float(r.deposit_variance), "status": r.status,
            "preparedBy": r.prepared_by, "creditDate": r.credit_date, "credited": float(r.credited_amount) if r.credited_amount is not None else None,
            "confirmedBy": r.confirmed_by, "remark": r.remark, "closes": len(close_ids_of(r)),
            "voucherId": voucher.id if voucher else None, "voucherNo": voucher.voucher_no if voucher else None,
            "canConfirm": r.status == "SUBMITTED" and ctx.can("banking.confirm") and r.prepared_by != ctx.username}


@router.get("/banking/deposits")
async def list_deposits(module: str = Query(...), status: Optional[str] = Query(None), search: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("banking.view")
    m = module_of(module)
    M = m.remittance
    stmt = select(M).where(M.tenant_id == ctx.tenant_id)
    if status:
        stmt = stmt.where(M.status == status)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(M.remittance_no.ilike(like), M.challan_no.ilike(like), M.bank_name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(M.prepared_at.desc()), skip, limit)
    return page([await _deposit_dict(db, ctx, m, r) for (r,) in rows], total, skip, limit)


@router.post("/banking/deposits", status_code=201)
async def prepare_deposit(payload: BankDepositIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The cashier takes counted closings to the bank: the challan number, and what was handed over."""
    ctx.require("banking.prepare")
    m = module_of(payload.module)
    bank = await _bank(db, ctx, payload.bank_account_id)
    D, M = m.day_close, m.remittance
    ids = list(dict.fromkeys(payload.close_ids))
    closes = (await db.execute(select(D).where(D.tenant_id == ctx.tenant_id, D.id.in_(ids)).with_for_update())).scalars().all()
    if len(closes) != len(ids):
        raise not_found("One of the day-end closings was not found.")
    for c in closes:
        if c.status != "VERIFIED":
            raise bad_request(f"The closing of {c.collector} has not been counted by the cashier yet.")
        if c.remittance_id:
            raise conflict(f"The closing of {c.collector} is already in a bank deposit.")
    if payload.deposit_date > today() or payload.deposit_date < max(c.close_date for c in closes):
        raise bad_request("The money is deposited on or after the day it was collected, and not in the future.")
    if await db.scalar(select(M.id).where(M.tenant_id == ctx.tenant_id, M.challan_no == payload.challan_no)):
        raise conflict("This challan number has already been used.")
    receipts = await m.receipts_of_closes(db, ctx.tenant_id, ids)
    expected_cash = money(sum((c.received_cash or 0 for c in closes), ZERO))
    expected_cheques = money(sum((r.amount for r in receipts if r.payment_mode in ("CHEQUE", "DD")), ZERO))
    cash, cheques = money(payload.deposited_cash), money(payload.deposited_cheques)
    if cash + cheques <= 0:
        raise bad_request("Enter the cash or cheques being deposited.")
    variance = money(cash + cheques - expected_cash - expected_cheques)
    if variance != 0 and not payload.remark:
        raise bad_request(f"The amount differs from what was counted by ₹{variance}. Say why in the remark.")
    r = M(tenant_id=ctx.tenant_id, remittance_no=await m.next_remittance_no(db, ctx.tenant_id), deposit_date=payload.deposit_date,
          bank_name=f"{bank.bank_name} {_mask(bank.account_number)}", challan_no=payload.challan_no, close_ids_json=dumps(ids),
          expected_cash=expected_cash, expected_instruments=expected_cheques, deposited_cash=cash, deposited_instruments=cheques,
          deposit_variance=variance, prepared_by=ctx.username, remark=payload.remark)
    db.add(r)
    await db.flush()
    for c in closes:
        c.remittance_id = r.id
    db.add(FinRemittanceBank(tenant_id=ctx.tenant_id, module=m.code, remittance_id=r.id, bank_account_id=bank.id))
    audit(db, ctx, "BANK_DEPOSIT_PREPARED", "deposit", r.id, None, {"module": m.code, "remittanceNo": r.remittance_no, "total": float(cash + cheques)})
    await db.commit()
    return await _deposit_dict(db, ctx, m, r)


@router.post("/banking/deposits/{module}/{remittance_id}/confirm")
async def confirm_deposit(module: str, remittance_id: str, payload: DepositConfirmIn, ctx: FinContext = Depends(fin_context),
                          db: AsyncSession = Depends(get_write_db)):
    """A second person checks the bank credit. The money then posts from cash in hand to the bank and the receipts are realised."""
    ctx.require("banking.confirm")
    m = module_of(module)
    r = await m.remittance_row(db, ctx.tenant_id, remittance_id)
    if r.status != "SUBMITTED":
        raise conflict(f"This deposit is already {r.status.lower()}.")
    if r.prepared_by == ctx.username:
        raise forbidden("You prepared this deposit, so someone else must confirm it.")
    if payload.credit_date < r.deposit_date or payload.credit_date > today():
        raise bad_request("The bank credits the money on or after the day it was deposited, and not in the future.")
    credited, banked = money(payload.credited_amount), money(r.deposited_cash + r.deposited_instruments)
    if credited != banked and not payload.remark:
        raise bad_request(f"The bank credited ₹{credited} but ₹{banked} was deposited. Say what is being done about the difference.")
    r.status = "CONFIRMED" if credited == banked else "MISMATCH"
    r.credit_date, r.credited_amount, r.confirmed_by, r.confirmed_at = payload.credit_date, credited, ctx.username, utcnow()
    if payload.remark:
        r.remark = ((r.remark + " | ") if r.remark else "") + payload.remark
    audit(db, ctx, "BANK_DEPOSIT_CONFIRMED", "deposit", r.id, {"status": "SUBMITTED"}, {"status": r.status, "credited": float(credited)})
    await db.flush()
    run = await run_postings(db, ctx) if await m.linked(db, ctx.tenant_id) else None
    await db.commit()
    return {**await _deposit_dict(db, ctx, m, r), "problems": run["problems"] if run else []}


# ------------------------------------------------------------------------------------------------
# Online collections settled by the payment gateway
# ------------------------------------------------------------------------------------------------

async def _awaiting_settlement(db: AsyncSession, ctx: FinContext, m: Module, upto: datetime.date):
    """Online receipts that are in the books, not realised, and not in a settlement waiting for approval."""
    held: List[str] = []
    for (text,) in (await db.execute(select(FinSettlement.receipts_json).join(FinVoucher, FinVoucher.id == FinSettlement.voucher_id)
                                     .where(FinSettlement.tenant_id == ctx.tenant_id, FinSettlement.module == m.code,
                                            FinVoucher.status != "DISCARDED", FinVoucher.reversed_by_id.is_(None)))).all():
        held += [x["id"] for x in loads(text, [])]
    R, L = m.receipt, m.ledger
    posted = exists().where(L.receipt_id == R.id, exists().where(FinSourceLink.tenant_id == ctx.tenant_id,
                                                                 FinSourceLink.source_type == m.ledger_type, FinSourceLink.source_id == L.id))
    done = exists().where(FinRealisation.tenant_id == ctx.tenant_id, FinRealisation.module == m.code, FinRealisation.receipt_id == R.id)
    stmt = m.online_receipts(ctx.tenant_id).where(R.receipt_date <= upto, posted, ~done)
    return stmt.where(R.id.notin_(held)) if held else stmt


def _receipt(m: Module, r) -> Dict:
    return {"id": r.id, "module": m.code, "receiptNo": r.receipt_no, "receiptDate": r.receipt_date, "amount": float(r.amount),
            "paymentMode": r.payment_mode, "channel": r.channel, "payer": r.payer_name, "gatewayRef": r.gateway_txn_id}


@router.get("/banking/online")
async def online_money(module: str = Query(...), upto: Optional[datetime.date] = Query(None), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("banking.view")
    m = module_of(module)
    upto = upto or today()
    stmt = await _awaiting_settlement(db, ctx, m, upto)
    everything = stmt.subquery()
    total_amount = await db.scalar(select(func.coalesce(func.sum(everything.c.amount), 0)))
    if search and search.strip():
        like = f"%{search.strip()}%"
        R = m.receipt
        stmt = stmt.where(or_(R.receipt_no.ilike(like), R.payer_name.ilike(like), R.gateway_txn_id.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(m.receipt.receipt_date, m.receipt.receipt_no), skip, limit)
    return {**page([_receipt(m, r) for (r,) in rows], total, skip, limit), "upto": upto, "totalAmount": float(money(total_amount or 0))}


@router.post("/banking/settlements", status_code=201)
async def record_settlement(payload: SettlementIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The gateway paid into the bank: every online receipt up to a date, as one voucher for approval."""
    ctx.require("banking.prepare")
    m = module_of(payload.module)
    bank = await _bank(db, ctx, payload.bank_account_id)
    if payload.upto > payload.settlement_date:
        raise bad_request("The gateway cannot settle receipts dated after the settlement.")
    if await db.scalar(select(FinSettlement.id).where(FinSettlement.tenant_id == ctx.tenant_id, FinSettlement.bank_reference == payload.bank_reference)):
        raise conflict("A settlement with this bank reference is already recorded.")
    receipts = [r for (r,) in (await db.execute(await _awaiting_settlement(db, ctx, m, payload.upto))).all()]
    if not receipts:
        raise bad_request("No online receipts are waiting for settlement up to that date.")
    total = money(sum((r.amount for r in receipts), ZERO))
    if money(payload.amount) != total:
        raise bad_request(f"The {len(receipts)} receipts up to that date come to ₹{total}, but ₹{money(payload.amount)} was settled. "
                          "Choose the date the settlement covers; gateway charges are entered as a separate voucher.")
    setup = await module_setup(db, ctx.tenant_id, m.code)
    clearing = (await head_map(db, ctx.tenant_id, m.code)).get("MODE:ONLINE")
    begin = await begin_date(db, ctx.tenant_id)
    if begin is None or clearing is None or not setup.get("functionId"):
        raise bad_request("Finish the posting setup of this module first.")
    line = lambda head, dr, cr: {"account_head_id": head, "function_id": setup["functionId"], "ward_id": None, "debit": dr, "credit": cr,  # noqa: E731
                                 "narration": None}
    voucher = await new_voucher(db, ctx, voucher_type="CONTRA", fund_id=bank.fund_id, voucher_date=payload.settlement_date,
                                narration=f"{m.name}: online collections up to {payload.upto.strftime('%d %b %Y')} settled ({len(receipts)} receipts)",
                                reference=payload.bank_reference, source_module="BANK", source_key=f"SETTLE:{payload.bank_reference}",
                                lines=[line(bank.account_head_id, total, 0), line(clearing.id, 0, total)])
    db.add(FinSettlement(tenant_id=ctx.tenant_id, module=m.code, settlement_date=payload.settlement_date, bank_account_id=bank.id,
                         bank_reference=payload.bank_reference, amount=total, voucher_id=voucher.id, created_by=ctx.username,
                         receipts_json=dumps([{"id": r.id, "receiptNo": r.receipt_no, "amount": str(r.amount)} for r in receipts])))
    await submit_voucher(db, ctx, voucher)
    await db.commit()
    return {"voucherId": voucher.id, "draftNo": voucher.draft_no, "receipts": len(receipts), "amount": float(total)}


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    """A settlement realises its receipts once approved; reversing it takes the realisation away."""
    if voucher.reversal_of_id:
        for row in (await db.execute(select(FinRealisation).where(FinRealisation.tenant_id == ctx.tenant_id,
                                                                  FinRealisation.voucher_id == voucher.reversal_of_id))).scalars().all():
            await db.delete(row)
        return
    s = await db.scalar(select(FinSettlement).where(FinSettlement.tenant_id == ctx.tenant_id, FinSettlement.voucher_id == voucher.id))
    if s is None:
        return
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == s.bank_account_id))
    for x in loads(s.receipts_json, []):
        db.add(FinRealisation(tenant_id=ctx.tenant_id, module=s.module, receipt_id=x["id"], receipt_no=x["receiptNo"], amount=Decimal(x["amount"]),
                              realised_on=s.settlement_date, via="SETTLEMENT", bank_head_id=bank.account_head_id, voucher_id=voucher.id))


POSTED_HOOKS.append(_on_posted)


async def realised_on(db: AsyncSession, tenant_id: str, module: str, receipt_id: str) -> Optional[datetime.date]:
    """The day a module receipt's money reached the bank, told back to the module (I-24)."""
    return await db.scalar(select(FinRealisation.realised_on).where(FinRealisation.tenant_id == tenant_id, FinRealisation.module == module,
                                                                    FinRealisation.receipt_id == receipt_id))
