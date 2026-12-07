"""
A suggested entry for a bank statement line the books do not have yet (charges, interest, a direct credit), so it can be sent
with one OK. It learns from the city's own earlier entries: a line that reads like one entered before is charged the same
way. Otherwise the account whose name shares a word with the statement is suggested (an expense for money taken, income for
money credited). Nothing is entered here; the person still chooses and sends it.
"""
import re
from typing import Dict, Optional, Set

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import not_found
from app.db.fin_models import FinAccountHead, FinBankAccount, FinStatementLine, FinVoucher, FinVoucherLine
from app.db.session import get_read_db
from .common import FinContext, fin_context
from .masters import module_balance_heads

router = APIRouter()
QUIET = {"the", "and", "for", "from", "with", "bank", "neft", "rtgs", "imps", "upi", "ref", "txn", "chq", "cheque", "account", "acct"}


def words(text: Optional[str]) -> Set[str]:
    """The words of a statement or account name that say what it is: letters only, three or more, without bank jargon."""
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in QUIET}


@router.get("/recon/lines/{line_id}/suggest")
async def suggest_entry(line_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("voucher.prepare")
    line = await db.scalar(select(FinStatementLine).where(FinStatementLine.tenant_id == ctx.tenant_id, FinStatementLine.id == line_id))
    if line is None:
        raise not_found("Statement line not found.")
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == line.bank_account_id))
    said = words(line.description)
    taken = line.amount < 0

    # 1. an earlier line like this one, entered in the books from the statement
    earlier = (await db.execute(
        select(FinVoucher, FinStatementLine.description, FinStatementLine.amount)
        .join(FinStatementLine, FinVoucher.source_key.like("BANKLINE:" + FinStatementLine.id + ":%"))
        .where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.source_module == "BANK", FinVoucher.status.in_(("SUBMITTED", "POSTED")),
               FinVoucher.reversed_by_id.is_(None), FinStatementLine.id != line.id)
        .order_by(FinVoucher.voucher_date.desc()).limit(200))).all()
    best: Optional[Dict] = None
    for voucher, description, amount in earlier:
        if (amount < 0) != taken:
            continue
        overlap = len(said & words(description))
        if overlap and (best is None or overlap > best["score"]):
            best = {"score": overlap, "voucher": voucher}
    if best:
        other = (await db.execute(select(FinVoucherLine, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
                                  .where(FinVoucherLine.voucher_id == best["voucher"].id,
                                         FinVoucherLine.account_head_id != (bank.account_head_id if bank else "")))).first()
        if other:
            v = best["voucher"]
            return {"headId": other[1].id, "headCode": other[1].code, "headName": other[1].name, "headKind": other[1].kind,
                    "functionId": other[0].function_id, "narration": v.narration,
                    "because": f"Entered this way before: {v.voucher_no or v.draft_no} on {v.voucher_date.day} {v.voucher_date:%b %Y}."}

    # 2. an account whose name says the same thing
    held = set((await db.execute(module_balance_heads(ctx.tenant_id))).scalars().all())
    heads = (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.is_posting.is_(True),
                                                           FinAccountHead.is_active.is_(True), FinAccountHead.kind.notin_(CASH_KINDS)))).scalars().all()
    # money taken is never income, and money credited is never an expense
    wanted, never = ("EXPENSE", "INCOME") if taken else ("INCOME", "EXPENSE")
    scored = sorted(((len(said & words(h.name)), h.head_type == wanted, h) for h in heads if h.id not in held and h.head_type != never),
                    key=lambda x: (not x[1], -x[0], x[2].code))
    scored = [s for s in scored if s[0] > 0]
    if scored:
        h = scored[0][2]
        shared = sorted(said & words(h.name))[0]
        return {"headId": h.id, "headCode": h.code, "headName": h.name, "headKind": h.kind, "functionId": None, "narration": None,
                "because": f"The statement says “{shared}”."}
    return {"headId": None, "because": None}
