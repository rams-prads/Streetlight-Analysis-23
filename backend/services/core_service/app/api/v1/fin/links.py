"""
What the registers of phase 5 share: proposing a voucher for approval, and reading whether the voucher behind a figure is in
the books, still waiting, or gone.
"""
import datetime
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinBankAccount, FinFunction, FinFund, FinVoucher
from .common import FinContext, get_setting, next_number
from .vouchers import new_voucher, submit_voucher

ZERO = Decimal("0.00")


def entry(head_id: str, function_id: str, debit=ZERO, credit=ZERO, note: Optional[str] = None, **codes) -> Dict:
    return {"account_head_id": head_id, "function_id": function_id, "ward_id": None, "debit": money(debit), "credit": money(credit),
            "narration": note, **codes}


def both_sides(entries: Sequence[Dict]) -> List[Dict]:
    """Drops empty lines; a negative debit becomes a credit and the other way round."""
    out = []
    for x in entries:
        net = money(x["debit"]) - money(x["credit"])
        if net:
            out.append({**x, "debit": net if net > 0 else ZERO, "credit": -net if net < 0 else ZERO})
    return out


async def propose(db: AsyncSession, ctx: FinContext, *, source: str, kind: str, fund_id: str, when: datetime.date, narration: str,
                  lines: Sequence[Dict], reference: Optional[str] = None, send: bool = True) -> FinVoucher:
    """A voucher made by a register and sent for approval. The caller commits."""
    voucher = await new_voucher(db, ctx, voucher_type=kind, fund_id=fund_id, voucher_date=when, narration=narration[:1000],
                                reference=(reference or "")[:80] or None, source_module=source,
                                source_key=f"{source}:{await next_number(db, ctx.tenant_id, 'register-voucher')}", lines=both_sides(lines))
    if send:
        await submit_voucher(db, ctx, voucher)
    return voucher


async def vouchers_by_id(db: AsyncSession, ids: Iterable[Optional[str]]) -> Dict[str, FinVoucher]:
    wanted = [i for i in set(ids) if i]
    if not wanted:
        return {}
    return {v.id: v for v in (await db.execute(select(FinVoucher).where(FinVoucher.id.in_(wanted)))).scalars().all()}


def state_of(voucher: Optional[FinVoucher]) -> str:
    """posted: counts. waiting: not yet. gone: discarded or reversed, as if never made. No voucher: it was already in the books."""
    if voucher is None:
        return "posted"
    if voucher.status == "POSTED":
        return "gone" if voucher.reversed_by_id else "posted"
    return "gone" if voucher.status == "DISCARDED" else "waiting"


def voucher_ref(voucher: Optional[FinVoucher]) -> Optional[Dict]:
    return None if voucher is None else {"id": voucher.id, "number": voucher.voucher_no or voucher.draft_no, "state": state_of(voucher)}


async def head_of(db: AsyncSession, ctx: FinContext, head_id: Optional[str], what: str, *types: str) -> FinAccountHead:
    """An account of one of the given types that is in use and takes entries."""
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == (head_id or "")))
    if head is None or not head.is_posting or not head.is_active or (types and head.head_type not in types):
        raise bad_request(f"Choose {what}.")
    return head


async def fund_of(db: AsyncSession, ctx: FinContext, fund_id: Optional[str]) -> FinFund:
    fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == (fund_id or ""), FinFund.is_active.is_(True)))
    if fund is None:
        raise bad_request("Choose a fund that is in use.")
    return fund


async def function_of(db: AsyncSession, ctx: FinContext, function_id: Optional[str]) -> FinFunction:
    row = await db.scalar(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id, FinFunction.id == (function_id or ""),
                                                    FinFunction.is_active.is_(True)))
    if row is None:
        raise bad_request("Choose a function that is in use.")
    return row


async def bank_of(db: AsyncSession, ctx: FinContext, bank_id: Optional[str], fund_id: Optional[str] = None) -> FinBankAccount:
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id == (bank_id or ""),
                                                        FinBankAccount.is_active.is_(True)))
    if bank is None:
        raise bad_request("Choose a bank account that is in use.")
    if fund_id and bank.fund_id != fund_id:
        raise bad_request("That bank account belongs to another fund.")
    return bank


async def named(db: AsyncSession, model, ids: Iterable[Optional[str]]) -> Dict[str, object]:
    wanted = [i for i in set(ids) if i]
    if not wanted:
        return {}
    return {r.id: r for r in (await db.execute(select(model).where(model.id.in_(wanted)))).scalars().all()}


async def setup_head(db: AsyncSession, ctx: FinContext, setting: str, key: str, what: str, where: str) -> str:
    value = (await get_setting(db, ctx.tenant_id, setting) or {}).get(key)
    if not value:
        raise bad_request(f"Choose {what} first, under {where}.")
    return value


def month_name(code: str) -> str:
    """'2026-10' as people read it: October 2026."""
    return datetime.datetime.strptime(code, "%Y-%m").strftime("%B %Y")


async def setup_view(db: AsyncSession, ctx: FinContext, setting: str, head_keys: Sequence[str]) -> Dict:
    """A settings block with each account id also given as its code and name."""
    value = dict(await get_setting(db, ctx.tenant_id, setting) or {})
    heads = await named(db, FinAccountHead, [value.get(k) for k in head_keys])
    for key in head_keys:
        head = heads.get(value.get(key))
        value[key.replace("HeadId", "Head")] = {"id": head.id, "code": head.code, "name": head.name} if head else None
    return value
